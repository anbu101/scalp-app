# backend/app/api/payoff_routes.py — ── PAYOFF_20261224 ── (TD-346) GET /api/fleet/payoff
#
# The Dashboard's Payoff card: every open NIFTY option leg of every strategy as one payoff chart, LIVE and PAPER
# apart (never added together). Read-only. The legs and their last prices come through the same functions as
# GET /api/fleet/today (fleet_today_routes._legs_for / _mark), and NIFTY's level is the one behind the
# Dashboard's badge, so the "now" line at today's level is the open P&L shown on that page. Nothing here asks the
# broker for a price: a leg the Dashboard has no price for has none here either, and the answer says so.
# The expiry day of a contract comes from the exchange's contract list the app keeps (state/instruments.csv).
# The maths is in risk/payoff.py.
#
# Standard licences: they already see each open leg's contract, quantity and prices on the strategy panels and the
# Trades page, so the curve tells them nothing new. What their view hides stays hidden: strategies go out under
# their codenames, and no stop, target, rule or volatility is sent (to anyone). Masked after the cache; an
# unreadable licence counts as standard.
from __future__ import annotations

import threading
import time
from datetime import date
from typing import Dict, List, Optional

from fastapi import APIRouter

from app.api import closed_recent_routes as _cr
from app.api import fleet_today_routes as F
from app.event_bus.audit_logger import write_audit_log
from app.risk import gap_risk as GR
from app.risk import payoff as P

router = APIRouter(tags=["fleet"])

CACHE_TTL_S = 10          # the card asks every 20 s; several devices share one read
CACHE: Dict = {}          # ts, open, out (UNMASKED: masked on the way out)
_lock = threading.Lock()
_failed: List[Optional[str]] = [None]


# ───────────────────────── seams (replaced by the suite) ────────────
def _now() -> int:
    return int(time.time())


def _admin() -> bool:
    return _cr._is_admin()


def _expiry_of(symbol: str) -> Optional[date]:
    return GR._listed_expiry(symbol)


def _spot() -> Optional[float]:
    from app.marketdata.market_indices_state import MarketIndicesState
    v = (MarketIndicesState.snapshot().get("NIFTY") or {}).get("ltp")
    return float(v) if v and float(v) > 0 else None


def _open_now() -> list:
    """Open legs per strategy and book as the Dashboard last counted them. The page asks again as soon as that count
    changes, so an answer kept from before the change is not used."""
    return [(r["key"], r["open_legs"]) for r in (F.CACHE.get("rows") or [])]


# ─────────────────────────────── the legs ───────────────────────────────
def _compute(now: int) -> dict:
    legs: Dict[str, List[dict]] = {b: [] for b in F.BOOKS}
    other: Dict[str, List[str]] = {b: [] for b in F.BOOKS}
    notes: Dict[str, List[str]] = {b: [] for b in F.BOOKS}
    unlisted = {b: 0 for b in F.BOOKS}
    for sid in F.FLEET_IDS:
        warns: List[str] = []
        try:
            mine = [lg for lg in F._legs_for(sid, warns) if lg["open"] and int(lg["qty"] or 0) > 0]
        except Exception:
            for b in F.BOOKS:
                notes[b].append(f"{GR.name(sid)}: its positions could not be read, so they are not counted.")
            continue
        if warns:
            for b in F.BOOKS:
                notes[b].append(f"{GR.name(sid)}: some positions could not be read, so they may be missing here.")
        listed = F._allowed(sid)
        for lg in mine:
            book, sym = lg["book"], str(lg["symbol"] or "").replace(" ", "").upper()
            if not listed:                                # not on the Dashboard either (fleet_today _compute)
                unlisted[book] += 1
                continue
            p = GR.parse_symbol(sym)
            if not p or p["underlying"] != GR.UNDERLYING:
                if sym not in other[book]:
                    other[book].append(sym)
                continue
            legs[book].append({"sid": sid, "symbol": sym, "raw": lg["symbol"], "type": p["type"], "strike": p["strike"], "expiry": _expiry_of(sym),
                               "short": bool(lg["short"]), "qty": int(lg["qty"]), "entry": None if lg["entry"] is None else float(lg["entry"])})
    # the Dashboard's marks, read under its own lock: it empties and refills one of the stores on every refresh
    with F._lock:
        F._load_db_marks()
        for lg in (l for b in F.BOOKS for l in legs[b]):
            try:
                px, asof, stale = F._mark(lg.pop("raw"), now)
            except Exception:
                px, asof, stale = None, None, False
            lg.update(px=float(px) if px is not None and float(px) > 0 else None, asof=asof, stale=bool(stale))
    spot = _spot()
    books: Dict[str, Optional[dict]] = {}
    for b in F.BOOKS:
        if not (legs[b] or other[b] or unlisted[b] or notes[b]):    # open legs that cannot be shown still get a reason
            books[b] = None
            continue
        r = P.build(legs[b], spot, now)
        if unlisted[b]:
            n = unlisted[b]
            notes[b].append(f"{n} open leg{' belongs' if n == 1 else 's belong'} to a strategy that is not on this licence and {'is' if n == 1 else 'are'} not counted.")
        r["notes"] += notes[b]
        r["not_included"] = other[b]
        books[b] = r
    return {"ok": True, "server_ts": now, "day": F._day_key(now), "spot": spot, "books": books}


def _masked(out: dict) -> dict:
    books = {b: r and {**r, "contracts": [{**c, "strategies": [GR.name(s) for s in c["strategies"]]} for c in r["contracts"]]}
             for b, r in out["books"].items()}
    return {**out, "books": books}


@router.get("/api/fleet/payoff")
def get_payoff():
    now = _now()
    try:
        with _lock:
            seen = _open_now()
            if not CACHE or CACHE["open"] != seen or not 0 <= now - CACHE["ts"] < CACHE_TTL_S:
                CACHE.update(out=_compute(now), ts=now, open=seen)
            out = CACHE["out"]
        return out if _admin() else _masked(out)
    except Exception as e:
        if _failed[0] != type(e).__name__:                # once per kind of failure, not once per poll
            _failed[0] = type(e).__name__
            write_audit_log(f"[API][PAYOFF][ERR] {e!r}")
        return {"ok": False, "error": "The payoff could not be worked out.", "server_ts": now, "books": {}}
