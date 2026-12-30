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
# ============================================================================

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(os.environ.get("LICSRV_DATA_DIR", Path(__file__).resolve().parent / "data"))
STORE = DATA_DIR / "sphinx_days"
MAX_BYTES = 1000 * 1000                # Caddy takes 1 MB
MAX_UNPACKED = 4 * 1024 * 1024
MAX_ROWS = 100
LINE_BYTES = 4 * 375 * 8               # c, g, h, p of 375 minutes
INDEXES = ("S", "N", "B")
KEEP_RULES = 3
PER_DAY = 40                           # parts up, and parts down, per licence and IST day
IST = timezone(timedelta(hours=5, minutes=30))
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_lock = threading.Lock()
_used: dict = {}


class Refused(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def may_run(entitlements: dict | None) -> bool:
    s = (entitlements or {}).get("strategies") or []
    return "*" in s or "SNX_V1" in s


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


def check(blob: bytes, today: date | None = None) -> dict:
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
        if type(rules) is not int or not 1 <= rules <= 9999 or ix not in INDEXES or not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
            raise ValueError("rules, index or number of days")
        days: list = []
        for day, expiry, src, lines in rows:
            a, e = _day(day), _day(expiry)
            if src not in ("history", "live") or not today - timedelta(days=150) <= a <= today or not a <= e <= a + timedelta(days=60):
                raise ValueError(f"the row of {day}")
            if day in days or len(base64.b64decode(lines, validate=True)) != LINE_BYTES:
                raise ValueError(f"the lines of {day}")
            days.append(day)
    except Refused:
        raise
    except (ValueError, KeyError, TypeError, OSError, EOFError, zlib.error) as e:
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


def _meta_file(rules: int) -> Path:
    return STORE / f"rules_{int(rules)}.meta.json"


def _part_file(rules: int, ix: str) -> Path:
    return STORE / f"rules_{int(rules)}_{ix}.json.gz"


def store(blob: bytes, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    got = check(blob, datetime.fromtimestamp(now, IST).date())
    rules, ix = got["rules"], got["ix"]
    one = {"days": got["days"], "at": int(now), "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
    with _lock:
        STORE.mkdir(parents=True, exist_ok=True)
        os.chmod(STORE, 0o700)
        m = meta_of(rules) or {"rules": rules, "parts": {}}
        m["parts"][ix] = one
        _write(_part_file(rules, ix), blob)
        _write(_meta_file(rules), json.dumps(m).encode())
        have = sorted((int(p.name[6:-10]) for p in STORE.glob("rules_*.meta.json")), reverse=True)
        for n in have[KEEP_RULES:]:
            _meta_file(n).unlink(missing_ok=True)
            for x in INDEXES:
                _part_file(n, x).unlink(missing_ok=True)
    return {"rules": rules, "ix": ix, **one}


def meta_of(rules: int) -> dict | None:
    try:
        return json.loads(_meta_file(rules).read_text())
    except (OSError, ValueError):
        return None


def part(rules: int, ix: str) -> tuple[bytes, dict]:
    blob, one = b"", None
    if ix in INDEXES:
        with _lock:                                # part and meta of the same upload
            one = ((meta_of(rules) or {}).get("parts") or {}).get(ix)
            try:
                blob = _part_file(rules, ix).read_bytes() if one else b""
            except OSError:
                pass
    if not one or hashlib.sha256(blob).hexdigest() != one["sha256"]:
        raise Refused(404, "no days for this version")
    return blob, one
