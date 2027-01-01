# license_server/sphinx_days.py
#
# ── SNX_HANDOUT_20261230 ── (TD-427) Sphinx's option history, handed from the admin's Mac to every machine that runs Sphinx.
# ============================================================================
# Sphinx reads the option chains of today against those of the last sessions (20 for the range break, 59 for the evening
# trade). Their contracts have expired, so a new machine cannot get them from the broker. The admin's Mac works the days
# out every evening and puts the last 60 sessions here:
#   POST /sphinx/days                     one index (a part), from an ADMIN licence on its own machine
#   GET  /sphinx/days?rules=<n>           which days there are, per index (small)
#   GET  /sphinx/lines?rules=<n>&ix=<S>   one part, for a licence that may run Sphinx, on its own machine
# One part an index, because Caddy takes 1 MB a request here and 60 days of one index are about 0.7 MB.
# A part holds readings only (four lines of 375 numbers a day and index): no prices of an account, no names, no keys.
# rules = the number of the app's reading rules (sphinx_lines.RULES). Parts of different rules are kept side by side, so
# a machine on another version is told "nothing for you" and never gets numbers worked out another way.
# Layout: DATA_DIR/sphinx_days/rules_<n>_<ix>.json.gz + rules_<n>.meta.json
#
# ── EMBER_F_20270101 ── (TD-438) Ember's option history travels the same way, as a second kind: the same three requests under
# /ember, for a licence that may run EMC_V1. It has seven lines a day, of NIFTY and Sensex. 60 days of one index are over the
# 1 MB, so each index comes in two parts: N1, S1 = the older 30 days, N2, S2 = the newest 30. Each kind has its own folder
# (ember_days/) and so its own rules numbers and its own newest three, and its own count of parts a day.
# ============================================================================

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import math
import os
import re
import struct
import tempfile
import threading
import time
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

DATA_DIR = Path(os.environ.get("LICSRV_DATA_DIR", Path(__file__).resolve().parent / "data"))
STORE = DATA_DIR / "sphinx_days"
MAX_BYTES = 1000 * 1000                # Caddy takes 1 MB
MAX_UNPACKED = 4 * 1024 * 1024
MAX_ROWS = 100
LINE_BYTES = 4 * 375 * 8               # c, g, h, p of 375 minutes
INDEXES = ("S", "N", "B")
KEEP_RULES = 3
PER_DAY = 40                           # parts up, and parts down, per licence and IST day (of each kind)
IST = timezone(timedelta(hours=5, minutes=30))
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_lock = threading.Lock()
_used: dict = {}


class Kind(NamedTuple):                # ── EMBER_F_20270101 ──
    name: str                          # as people know the strategy
    strategy: str                      # the licence that may fetch the days names it
    store: Path
    parts: tuple                       # what "ix" may say
    day_bytes: int                     # one day of one index


SPHINX = Kind("Sphinx", "SNX_V1", STORE, INDEXES, LINE_BYTES)
EMBER = Kind("Ember", "EMC_V1", DATA_DIR / "ember_days", ("N1", "N2", "S1", "S2"), 7 * 375 * 8)
KINDS = {"sphinx": SPHINX, "ember": EMBER}         # by the first word of the address


class Refused(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def may_run(entitlements: dict | None, kind: Kind = SPHINX) -> bool:
    s = (entitlements or {}).get("strategies") or []
    return "*" in s or kind.strategy in s


def count(kind: str, who: str, now: float | None = None) -> None:
    day = datetime.fromtimestamp(time.time() if now is None else now, IST).date().isoformat()
    with _lock:
        for k in [k for k in _used if k[0] != day]:
            del _used[k]
        n = _used.get((day, kind, who), 0)
        if n >= PER_DAY:
            raise Refused(429, f"{PER_DAY} a day; try again tomorrow")
        _used[(day, kind, who)] = n + 1


def _day(x) -> date:
    if not isinstance(x, str) or not DAY_RE.match(x):
        raise ValueError("a day is not a day")
    return date.fromisoformat(x)


def check(blob: bytes, today: date | None = None, kind: Kind = SPHINX) -> dict:
    """The part is exactly what it says it is, or Refused. -> {"rules", "ix", "days": [...]}"""
    today = today or datetime.now(IST).date()
    if len(blob) > MAX_BYTES:
        raise Refused(413, "too large")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as g:
            raw = g.read(MAX_UNPACKED + 1)
        if len(raw) > MAX_UNPACKED:
            raise Refused(413, "too large")
        d = json.loads(raw)
        rules, ix, rows = d["rules"], d["ix"], d["rows"]
        if type(rules) is not int or not 1 <= rules <= 9999 or ix not in kind.parts or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
            raise ValueError("rules, index or number of days")
        days: list = []
        for day, expiry, src, lines in rows:
            a, e = _day(day), _day(expiry)
            if src not in ("history", "live") or not today - timedelta(days=150) <= a <= today or not a <= e <= a + timedelta(days=60):
                raise ValueError(f"the row of {day}")
            b = base64.b64decode(lines, validate=True)
            if day in days or len(b) != kind.day_bytes:
                raise ValueError(f"the lines of {day}")
            if kind is not SPHINX and any(map(math.isinf, struct.unpack(f"<{len(b) // 8}d", b))):      # ── EMBER_F_20270101 ── (NaN = not known)
                raise ValueError(f"the numbers of {day}")
            days.append(day)
    except Refused:
        raise
    except (ValueError, KeyError, TypeError, OSError, EOFError, RecursionError, zlib.error) as e:      # ── EMBER_F_20270101 ── (RecursionError)
        raise Refused(400, f"not a part: {str(e)[:80]}")
    return {"rules": rules, "ix": ix, "days": sorted(days)}


def _write(p: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".in-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _meta_file(rules: int, kind: Kind) -> Path:
    return kind.store / f"rules_{int(rules)}.meta.json"


def _part_file(rules: int, ix: str, kind: Kind) -> Path:
    return kind.store / f"rules_{int(rules)}_{ix}.json.gz"


def store(blob: bytes, now: float | None = None, kind: Kind = SPHINX) -> dict:
    now = time.time() if now is None else now
    got = check(blob, datetime.fromtimestamp(now, IST).date(), kind)
    rules, ix = got["rules"], got["ix"]
    one = {"days": got["days"], "at": int(now), "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
    with _lock:
        kind.store.mkdir(parents=True, exist_ok=True)
        os.chmod(kind.store, 0o700)
        m = meta_of(rules, kind) or {"rules": rules, "parts": {}}
        m["parts"][ix] = one
        _write(_part_file(rules, ix, kind), blob)
        _write(_meta_file(rules, kind), json.dumps(m).encode())
        have = sorted((int(p.name[6:-10]) for p in kind.store.glob("rules_*.meta.json")), reverse=True)
        for n in have[KEEP_RULES:]:
            _meta_file(n, kind).unlink(missing_ok=True)
            for x in kind.parts:
                _part_file(n, x, kind).unlink(missing_ok=True)
    return {"rules": rules, "ix": ix, **one}


def meta_of(rules: int, kind: Kind = SPHINX) -> dict | None:
    try:
        return json.loads(_meta_file(rules, kind).read_text())
    except (OSError, ValueError):
        return None


def part(rules: int, ix: str, kind: Kind = SPHINX) -> tuple[bytes, dict]:
    blob, one = b"", None
    if ix in kind.parts:
        with _lock:                                # part and meta of the same upload
            one = ((meta_of(rules, kind) or {}).get("parts") or {}).get(ix)
            try:
                blob = _part_file(rules, ix, kind).read_bytes() if one else b""
            except OSError:
                pass
    if not one or hashlib.sha256(blob).hexdigest() != one["sha256"]:
        raise Refused(404, "no days for this version")
    return blob, one
