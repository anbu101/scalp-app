# backend/app/engine/emc/ember_share.py
#
# ── EMBER_F_20270101 ── (TD-438) Ember's option history for a machine that has none, by way of the licence server.
"""Ember reads today's options against the last 30 sessions of NIFTY and Sensex. The broker gives candles of contracts that still
run, so a machine that did not record those sessions cannot work them out. They travel the way Sphinx's days do
(snx_v1/sphinx_share.py: its connection and its rule which Mac sends are used here), through doors of their own (/ember/…):

  share()   the one Mac that sends the reports: the last 60 days of its ember_lines.db, only the parts that changed. Each index
            goes in two parts, because 60 days are over the 1 MB a request may have. After the evening's parity, and once more
            in the morning for an evening the Mac slept through.
  fetch()   every machine that runs Ember, before the market opens: the days it lacks, and only those. A day it has is never
            replaced. A fetched day is kept like one the app saw itself ("live"), so the machine's own stored candles, if it
            ever gets them, still take its place.
Neither raises. Without the licence server, or with one that does not know Ember's days yet, the day goes on with the days that
are there."""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
from datetime import date, datetime, timedelta
from typing import Dict, List

import numpy as np

from app.engine.emc import ember_core as core
from app.engine.emc import ember_lines as EL
from app.engine.snx_v1 import sphinx_share as _ss
from app.engine.snx_v1.sphinx_feed import SAY
from app.engine.snx_v1.sphinx_lines import MINUTES
from app.engine.snx_v1.sphinx_share import MAX_UNPACKED, ShareError, sends

DAYS, HALF = 60, 30                      # days handed out, days in one part
PARTS = ("N2", "S2", "N1", "S1")         # the newest 30 days of an index (2) and the 30 before them (1), in the order they are fetched
OLDEST = 150                             # calendar days: 60 sessions never reach back so far
LARGEST = np.array([100.0] * 4 + [1e13] * 2 + [1.0])[:, None]      # line by line (ember_core.LINES): no day since 2020 comes near; more is not a reading


# ---------------------------------------------------------------- the licence server (HTTPS only; test seams)
def _ok(r):
    if r.status_code != 200:
        raise ShareError(f"the licence server answered {r.status_code}")
    return r


def http_days() -> dict:
    """{part: {"days", "sha256", …}} the server has for this app's reading rules; {} = none, or it does not know Ember's days yet."""
    r = _ss._call("GET", "/ember/days", params={"rules": EL.RULES})
    return {} if r.status_code == 404 else dict(_ok(r).json().get("parts") or {})


def http_part(name: str) -> bytes:
    return _ok(_ss._call("GET", "/ember/lines", params={"rules": EL.RULES, "ix": name})).content


def http_put(blob: bytes) -> dict:
    r = _ss._call("POST", "/ember/days", content=blob)
    if r.status_code == 404:
        raise ShareError("the licence server does not know Ember's days yet: it needs its update")
    return _ok(r).json()


# ---------------------------------------------------------------- one part as bytes, and back
def whole(a: np.ndarray) -> bool:
    """A session worth keeping for the days to come: the index known in nearly every minute (the future's premium is there whenever it
    is), the options in some (on a wild day a skew is dark for hours), and no number that cannot be one."""
    with np.errstate(invalid="ignore"):
        return bool(not (np.abs(a) > LARGEST).any() and np.isfinite(a[-1]).sum() >= MINUTES and np.isfinite(a[:-1]).any())


def whole_days(store: EL.LinesStore, ix: str, upto: date) -> List[tuple]:
    """[(day, expiry, src, lines)]: the last 60 days of an index up to and including upto, oldest first."""
    out = []
    for d in [x for x in store.days(ix) if x <= upto][-DAYS:]:
        x = store.get(ix, d)
        if x is not None and whole(x["lines"]):
            out.append((d.isoformat(), x["expiry"], x["src"], x["lines"]))
    return out


def pack(name: str, rows: List[tuple]) -> bytes:
    """The same days give the same bytes."""
    rows = [[d, e, src, base64.b64encode(np.asarray(a, "<f8").tobytes()).decode()] for d, e, src, a in rows]
    return gzip.compress(json.dumps({"rules": EL.RULES, "ix": name, "rows": rows}).encode(), 6, mtime=0)


def unpack(blob: bytes, name: str) -> Dict[date, tuple]:
    """{day: (expiry, lines)}; a part that is not whole is refused, a day in it that is not whole is left out."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as g:
            d = json.loads(g.read(MAX_UNPACKED))           # never more than this in memory: a longer text is cut off here, and so refused
        if d["rules"] != EL.RULES or d["ix"] != name:
            raise ValueError("another part or other rules")
        out = {}
        for day, expiry, _src, lines in d["rows"]:
            b = base64.b64decode(lines, validate=True)
            a, e = date.fromisoformat(day), date.fromisoformat(expiry)
            if len(b) != EL._BYTES:
                raise ValueError(day)
            x = np.frombuffer(b, dtype="<f8").reshape(EL._SHAPE)
            if a <= e and whole(x):
                out[a] = (e.isoformat(), x)
        return out
    except Exception as e:
        raise ShareError(f"the days came damaged ({type(e).__name__})")


# ---------------------------------------------------------------- the two ends
def short(store: EL.LinesStore, upto: date) -> List[str]:
    """The indexes that lack one of the last 30 sessions (by the exchange's calendar): what today's readings look back on."""
    from app.utils.market_hours import is_trading_day
    last = [d for d in (upto - timedelta(days=k) for k in range(2 * core.BACK)) if is_trading_day(d)][:core.BACK]
    return [ix for ix in core.INDEXES if not set(last) <= set(store.days(ix))]


def fetch(store: EL.LinesStore, upto: date) -> dict:
    """The days this machine lacks, up to and including upto. -> {"got": {index: days}, "why": words or None}"""
    out: dict = {"got": {}, "why": None}
    for _ in range(2):                                     # a lost call is made up for once
        try:
            there = http_days()
            for name in [p for p in PARTS if p in there]:
                ix, m = name[0], there[name]
                have = set(store.days(ix))
                want = {d for d in map(date.fromisoformat, m["days"]) if upto - timedelta(days=OLDEST) <= d <= upto and d not in have}
                if not want:
                    continue
                blob = http_part(name)
                if hashlib.sha256(blob).hexdigest() != m["sha256"]:
                    raise ShareError("the days came damaged")
                for d, (expiry, lines) in unpack(blob, name).items():
                    if d in want and store.get(ix, d) is None and store.put(ix, d, lines, expiry=expiry, src=EL.LIVE):
                        out["got"][ix] = out["got"].get(ix, 0) + 1
            out["why"] = None
            return out
        except Exception as e:                             # (never the address or a header of the call)
            out["why"] = str(e) if isinstance(e, ShareError) else type(e).__name__
    return out


def share(store: EL.LinesStore, upto: date) -> dict:
    """The parts the server does not have like this. -> {"sent": {index: days}, "why": words or None}"""
    out: dict = {"sent": {}, "why": None}
    try:
        there = http_days()
        for ix in core.INDEXES:
            rows = whole_days(store, ix, upto)
            days = [r[0] for r in rows]
            old = sorted({d for n in "12" for d in (there.get(ix + n) or {}).get("days") or []})
            # a file that was lost and is being built again (few days, a hole, an older end) never takes the place of the whole one
            if len(days) < core.BACK or [d for d in old if d >= days[0] and d not in days]:
                out["why"] = f"{SAY[ix]}: {len(days)} days here, the licence server keeps what it has"
                continue
            new = []
            for name, part in ((ix + "1", rows[:-HALF]), (ix + "2", rows[-HALF:])):
                blob = pack(name, part)
                if part and (there.get(name) or {}).get("sha256") != hashlib.sha256(blob).hexdigest():
                    new.append(blob)
            for blob in new:                               # the older half first: wherever it breaks off, the server has no hole between the two
                http_put(blob)
            if new:
                out["sent"][ix] = len(days)
    except Exception as e:
        out["why"] = str(e) if isinstance(e, ShareError) else type(e).__name__
    return out


def after_history(store: EL.LinesStore, upto: date) -> dict:
    """What the engine does each morning once its own stores are read: fill up. The Mac that hands the days out does so too, before it
    hands out: a day its file has lost comes back from the server, instead of standing in the way of all later ones."""
    out = {"fetched": fetch(store, upto)}
    if sends():
        out["sent"] = share(store, upto)
    return out


def evening(now: float) -> dict:
    """On the sending Mac, after the evening's parity: today's days are worked out and handed out. Never raises."""
    try:
        if not sends():
            return {"state": "off"}
        from app.event_bus.audit_logger import write_audit_log
        from app.trust.trust_job import IST
        today = datetime.fromtimestamp(now, IST).date()
        with EL.LinesStore() as st:
            r = EL.ensure_history(st, EL.path_for().with_name("backtest.db"), today, sessions=DAYS)
            s = after_history(st, today)["sent"]
        if s["sent"] or s["why"]:
            say = lambda by: ", ".join(f"{SAY[ix]} {v}" for ix, v in by.items()) or "none"
            write_audit_log(f"[EMC][HANDOUT] days for the other machines: sent {say(s['sent'])}; {s['why'] or 'complete'}; last session here {say(r.get('last') or {})}")
        return {"state": "failed" if s["why"] else "done", **s}
    except Exception as e:
        return {"state": "failed", "why": type(e).__name__}
