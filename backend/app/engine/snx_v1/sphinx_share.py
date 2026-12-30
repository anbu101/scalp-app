# backend/app/engine/snx_v1/sphinx_share.py
#
# ── SNX_HANDOUT_20261230 ── (TD-427) Sphinx's option history for a machine that has none, by way of the licence server.
"""The range break needs eight earlier days of the Sensex, NIFTY and BankNifty options (20 is the full look back), the
evening trade the Sensex option prices of the last 59. The broker gives candles of contracts that still run, so a new
machine cannot work those days out: it had to trade eight days before its range break judged like the others.

  share()   the one Mac that sends the reports (trust settings, "sender"): the last 60 days of its sphinx_lines.db go to the
            licence server, one part an index, only the parts that changed. After the evening's parity, and once more in
            the morning for an evening the Mac slept through.
  fetch()   every machine that runs Sphinx, before 09:05: the days it lacks, and only those. A day it has is never
            replaced. A fetched day is kept like one the app saw itself ("live"), so the machine's own stored candles, if it
            ever gets them, still take its place.
Neither raises, and without the licence server the day goes on with the days that are there."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Dict, List

import numpy as np

from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1 import sphinx_lines as SL

FENCE = "SNX_HANDOUT_20261230"
DAYS = 60
MAX_PART, MAX_UNPACKED = 1000 * 1000, 4 * 1024 * 1024
LARGEST = 5.0                              # no line of any day since 2021 comes near it: a larger number is not a reading
TIMEOUT_S = 15
BLOB = len(SL.KEEP) * core.NB * 8


class ShareError(Exception):
    pass


# ---------------------------------------------------------------- the licence server (HTTPS only; test seams)
def _call(method: str, path: str, **kw):
    import httpx
    from app.trust import trust_mirror as TM
    head = {**TM._creds(), "User-Agent": "scalp-sphinx-days"}
    return httpx.request(method, TM._base() + path, headers=head, timeout=TIMEOUT_S, **kw)


def http_days() -> dict:
    """{index: {"days", "sha256", …}} the server has for this app's reading rules, {} = none."""
    r = _call("GET", "/sphinx/days", params={"rules": SL.RULES})
    if r.status_code == 404:
        return {}
    if r.status_code != 200:
        raise ShareError(f"the licence server answered {r.status_code}")
    return dict(r.json().get("parts") or {})


def http_part(ix: str) -> bytes:
    r = _call("GET", "/sphinx/lines", params={"rules": SL.RULES, "ix": ix})
    if r.status_code != 200:
        raise ShareError(f"the licence server answered {r.status_code}")
    return r.content


def http_put(blob: bytes) -> dict:
    r = _call("POST", "/sphinx/days", content=blob)
    if r.status_code != 200:
        raise ShareError(f"the licence server answered {r.status_code}")
    return r.json()


# ---------------------------------------------------------------- one index as bytes, and back
def pack(store: SL.LinesStore, ix: str, upto: date) -> tuple:
    """(bytes, [days]) of the last 60 days up to and including upto. The same days give the same bytes."""
    rows, days = [], []
    for d in [x for x in store.days(ix) if x <= upto][-DAYS:]:
        x = store.get(ix, d)
        if x is None or not _good(np.array([x[k] for k in SL.KEEP])):
            continue
        raw = np.asarray([x[k] for k in SL.KEEP], dtype="<f8").tobytes()
        rows.append([d.isoformat(), x["expiry"], x["src"], base64.b64encode(raw).decode()])
        days.append(d.isoformat())
    return gzip.compress(json.dumps({"rules": SL.RULES, "ix": ix, "rows": rows}).encode(), 6, mtime=0), days


def _good(a: np.ndarray) -> bool:
    """A whole day of readings: enough minutes with option prices, no number that cannot be one."""
    known = np.isfinite(a)
    return bool(not np.isinf(a).any() and (not known.any() or np.abs(a[known]).max() <= LARGEST)
                and min(int(known[SL.KEEP.index(k)].sum()) for k in ("g", "p")) >= SL.MINUTES)


def unpack(blob: bytes, ix: str) -> Dict[date, tuple]:
    """{day: (expiry, lines)}; a part that is not whole is refused, a day in it that is not whole is left out."""
    try:
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as g:
            raw = g.read(MAX_UNPACKED + 1)
        if len(blob) > MAX_PART or len(raw) > MAX_UNPACKED:
            raise ValueError("too large")
        d = json.loads(raw)
        if d["rules"] != SL.RULES or d["ix"] != ix:
            raise ValueError("another index or other rules")
        out = {}
        for day, expiry, _src, lines in d["rows"]:
            b = base64.b64decode(lines, validate=True)
            a, e = date.fromisoformat(day), date.fromisoformat(expiry)
            if len(b) != BLOB:
                raise ValueError(day)
            x = np.frombuffer(b, dtype="<f8").reshape(len(SL.KEEP), core.NB)
            if a <= e and _good(x):
                out[a] = (e.isoformat(), {k: x[i] for i, k in enumerate(SL.KEEP)})
        return out
    except Exception as e:
        raise ShareError(f"the days came damaged ({type(e).__name__})")


# ---------------------------------------------------------------- the two ends
def short(store: SL.LinesStore, upto: date) -> List[str]:
    """The indexes with fewer than 20 days among the last five weeks: what a full look back of the range break needs."""
    since = upto - timedelta(days=35)
    return [ix for ix in core.INDEXES if sum(since < d <= upto for d in store.days(ix)) < core.GAUGE_DAYS]


def fetch(store: SL.LinesStore, upto: date) -> dict:
    """The days this machine lacks, up to and including upto. -> {"got": {index: days}, "why": words or None}"""
    out: dict = {"got": {}, "why": None}
    for last in (False, True):
        try:
            for ix, m in http_days().items():
                if ix not in core.INDEXES:
                    continue
                have = set(store.days(ix))
                want = {d for d in map(date.fromisoformat, m["days"]) if d <= upto and d not in have}
                if not want:
                    continue
                blob = http_part(ix)
                if hashlib.sha256(blob).hexdigest() != m["sha256"]:
                    raise ShareError("the days came damaged")
                n = 0
                for d, (expiry, lines) in unpack(blob, ix).items():
                    if d in want and store.get(ix, d) is None:
                        n += store.put(ix, d, lines, expiry=expiry, src=SL.LIVE)
                if n:
                    out["got"][ix] = n
            out["why"] = None
            return out
        except Exception as e:                             # (never the address or a header of the call)
            out["why"] = str(e) if isinstance(e, ShareError) else type(e).__name__
            if last:
                return out
    return out


def sends() -> bool:
    """Is this the Mac that hands the days out? The admin's, never a VPS, and only the one that sends the reports."""
    try:
        from app.trust import trust_job as TJ
        return bool(TJ._settings().get("sender") is True and not TJ.on_vps() and TJ.is_admin())
    except Exception:
        return False


def share(store: SL.LinesStore, upto: date) -> dict:
    """The parts the server does not have like this. -> {"sent": {index: days}, "why": words or None}"""
    out: dict = {"sent": {}, "why": None}
    try:
        there = http_days()
        for ix in core.INDEXES:
            blob, days = pack(store, ix, upto)
            old = there.get(ix) or {}
            if old.get("sha256") == hashlib.sha256(blob).hexdigest():
                continue
            # a file that was lost and is being built again never takes the place of the whole one
            lost = [d for d in old.get("days") or [] if days and d >= days[0] and d not in days]
            if len(days) < core.GAUGE_DAYS or lost or (old.get("days") or [""])[-1] > days[-1]:
                out["why"] = f"{ix}: {len(days)} days here, the licence server keeps what it has"
                continue
            http_put(blob)
            out["sent"][ix] = len(days)
    except Exception as e:
        out["why"] = str(e) if isinstance(e, ShareError) else type(e).__name__
    return out


def after_history(store: SL.LinesStore, upto: date) -> dict:
    """What the engine does each morning once its own stores are read: hand out, or fill up."""
    return {"sent": share(store, upto)} if sends() else {"fetched": fetch(store, upto)}


def evening(now: float) -> dict:
    """On the sending Mac, after the evening's parity: today's days are worked out and handed out. Never raises."""
    try:
        if not sends():
            return {"state": "off"}
        from app.engine.snx_v1.sphinx_engine import _own_history
        from app.event_bus.audit_logger import write_audit_log
        from app.trust.trust_job import IST
        today = datetime.fromtimestamp(now, IST).date()
        with SL.LinesStore() as st:
            r = _own_history(st, today)
            s = share(st, today)
        if s["sent"] or s["why"]:
            write_audit_log(f"[SNX][HANDOUT] days for the other machines: sent {s['sent'] or 'none'}; {s['why'] or 'complete'}; "
                            f"last session here {r.get('last')}")
        return {"state": "failed" if s["why"] else "done", **s}
    except Exception as e:
        return {"state": "failed", "why": type(e).__name__}
