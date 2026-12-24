"""
payoff_fixture.py — PAYOFF_20261224: answers of GET /api/fleet/payoff for the Payoff card's browser checks, worked
out by the real maths (backend/app/risk/payoff.py) on made-up positions. NIFTY 25,100 on 17 Nov 2026, 13:05 IST,
the moment of dash_fixture.
"""
import copy
from datetime import date, datetime, timedelta, timezone

from app.api import payoff_routes as RT
from app.backtest.ic import ic_synth_wing as SW
from app.risk import payoff as P

IST = timezone(timedelta(hours=5, minutes=30))
NOW = int(datetime(2026, 11, 17, 13, 5, tzinfo=IST).timestamp())
W1, W2 = date(2026, 11, 24), date(2026, 12, 1)
SPOT = 25100.0


def leg(sid, typ, strike, short, entry, vol, qty=195, exp=W1, px=0.0, **kw):
    if px == 0.0:
        px = round(SW.bs_price(typ == "CE", SPOT, strike, SW.tau_years(NOW, P._close_ts(exp)), vol) / 0.05) * 0.05
    return {"sid": sid, "symbol": f"NIFTY{exp:%y%m%d}{strike}{typ}", "type": typ, "strike": float(strike), "expiry": exp,
            "short": short, "qty": qty, "entry": entry, "px": px, "asof": NOW, "stale": False, **kw}


CONDOR = [leg("IC_V2", "CE", 25450, True, 96.0, 0.118), leg("IC_V2", "PE", 24800, True, 88.0, 0.131),
          leg("IC_V2", "CE", 26300, False, 9.5, 0.142), leg("IC_V2", "PE", 23900, False, 11.0, 0.178)]
SPREAD = [leg("TMA_V2", "CE", 25450, True, 91.0, 0.118, qty=65), leg("TMA_V2", "CE", 26300, False, 9.0, 0.142, qty=65)]
CALENDAR = [leg("VET_V1", "PE", 25000, True, 150.0, 0.127, qty=130), leg("VET_V1", "PE", 24000, False, 24.0, 0.16, qty=130, exp=W2)]
UNPRICED = [leg("TSG_V1", "CE", 25700, True, 60.0, 0.12, qty=650), leg("TSG_V1", "PE", 24600, True, 62.0, 0.14, qty=650),
            leg("TSG_V1", "CE", 26800, False, 4.0, 0.16, qty=650, px=None), leg("TSG_V1", "PE", 23500, False, 4.2, 0.2, qty=650, stale=True, asof=NOW - 3000)]


def book(legs, notes=(), other=()):
    r = P.build(legs, SPOT, NOW)
    r["notes"] += list(notes)
    r["not_included"] = list(other)
    return r


def answer(live, paper, admin=True):
    out = {"ok": True, "server_ts": NOW, "day": "2026-11-17", "spot": SPOT, "books": {"LIVE": live, "PAPER": paper}}
    return out if admin else RT._masked(copy.deepcopy(out))


LIVE, PAPER = book(CONDOR + SPREAD), book(UNPRICED + CALENDAR, other=["BANKNIFTY26NOV57000CE"])
