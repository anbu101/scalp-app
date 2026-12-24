#!/usr/bin/env python3
# backend/app/risk/test_payoff.py — ── PAYOFF_20261224 ── (TD-346) TC-PAYOFF-0001…0023, 0037…0042
#
# One payoff chart for all open positions together. The maths is checked against a calculation written here
# from scratch (an option's price as the average of its payoff over the lognormal spread of NIFTY, summed
# numerically) and against closed forms worked out by hand, never against the module's own functions.
# Then the feed: which legs are read, LIVE and PAPER apart, what a standard licence is sent.
# Throw-away folder; no network; no broker; fixed IST times on the real epoch.
# No TestClient (Build-Mac rule): the route is called as a plain function.
#
#   python3 backend/app/risk/test_payoff.py
import json
import math
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="payoff_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.risk import payoff as P  # noqa: E402
from app.api import payoff_routes as RT, fleet_today_routes as F  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:700]}")


def ts(day, hm):
    return datetime.fromisoformat(f"{day} {hm}:00").replace(tzinfo=IST).timestamp()


# ─────────────── the independent calculation: no Black-Scholes formula in it ───────────────
YEAR = 365.0 * 24 * 3600


def fair(typ, strike, spot, sigma, t_from, t_to, r=0.065, n=20001):
    """Discounted average payoff over the lognormal distribution (trapezium rule over ±9 deviations)."""
    tau = (t_to - t_from) / YEAR
    s, mu = sigma * math.sqrt(tau), (r - 0.5 * sigma * sigma) * tau
    h, tot = 18.0 / (n - 1), 0.0
    for i in range(n):
        z = -9.0 + i * h
        x = spot * math.exp(mu + s * z)
        pay = max(x - strike, 0.0) if typ == "CE" else max(strike - x, 0.0)
        tot += pay * math.exp(-0.5 * z * z) * (0.5 if i in (0, n - 1) else 1.0)
    return math.exp(-r * tau) * tot * h / math.sqrt(2 * math.pi)


E1, E2 = date(2026, 12, 29), date(2027, 1, 5)
NOW = ts("2026-12-24", "11:00")
C1, C2 = ts("2026-12-29", "15:30"), ts("2027-01-05", "15:30")


def leg(typ, strike, short, entry, px, qty=65, exp=E1, sid="IC_V2", stale=False, asof=None):
    sym = f"NIFTY{exp:%y%m%d}{strike}{typ}" if exp else f"NIFTYXXXXX{strike}{typ}"
    return {"sid": sid, "symbol": sym, "type": typ, "strike": float(strike), "expiry": exp, "short": short,
            "qty": qty, "entry": entry, "px": px, "stale": stale, "asof": asof}


def at(res, x, line="expiry"):
    """The curve's value at a level that is one of its points."""
    for p in res["curve"]:
        if abs(p[0] - x) < 1e-6:
            return p[1] if line == "expiry" else p[2]
    raise AssertionError(f"{x} is not a point of the curve")


def near(a, b, tol=0.02):
    return a is not None and b is not None and abs(a - b) <= tol


def main():
    # ── TC-PAYOFF-0001 ── one sold put, closed form at expiry
    r = P.build([leg("PE", 25000, True, 100.0, 60.0)], 25200.0, NOW)
    want = lambda s: (100.0 - max(25000 - s, 0.0)) * 65
    check("TC-PAYOFF-0001", "sold put at expiry: (premium − intrinsic) × quantity at every point",
          all(near(p[1], want(p[0])) for p in r["curve"]) and len(r["curve"]) > 40, r["curve"][:3])
    check("TC-PAYOFF-0001", "break-even = strike − premium", r["break_even"] == [24900.0], r["break_even"])
    check("TC-PAYOFF-0001", "best = the premium, from the strike up", r["best"]["value"] == 6500.0 and r["best"]["from"] == 25000.0 and r["best"]["to"] == r["curve"][-1][0], r["best"])
    check("TC-PAYOFF-0001", "the loss keeps growing below, not above", r["loss_grows"] == {"up": False, "down": True}, r["loss_grows"])
    check("TC-PAYOFF-0001", "the sentence says all of it",
          r["summary"] == "At the 29 Dec expiry: best +₹6,500 above 25,000, loses below 24,900. Nothing caps the loss if NIFTY keeps falling.", r["summary"])

    # ── TC-PAYOFF-0002 ── iron condor, closed form
    ic = [leg("CE", 25300, True, 90.0, 80.0), leg("CE", 25800, False, 15.0, 12.0),
          leg("PE", 24900, True, 110.0, 95.0), leg("PE", 24400, False, 20.0, 18.0)]
    r = P.build(ic, 25100.0, NOW)
    cred = 90 + 110 - 15 - 20                                                    # 165 a unit
    def condor(s):
        return (cred - max(s - 25300, 0) + max(s - 25800, 0) - max(24900 - s, 0) + max(24400 - s, 0)) * 65
    check("TC-PAYOFF-0002", "condor at expiry matches the closed form at every point", all(near(p[1], condor(p[0])) for p in r["curve"]))
    check("TC-PAYOFF-0002", "break-evens = sold strikes ± the credit", r["break_even"] == [24735.0, 25465.0], r["break_even"])
    check("TC-PAYOFF-0002", "best = the credit between the sold strikes", (r["best"]["value"], r["best"]["from"], r["best"]["to"]) == (cred * 65.0, 24900.0, 25300.0), r["best"])
    check("TC-PAYOFF-0002", "worst = width less credit, and capped both ways", r["worst"]["value"] == (cred - 500) * 65.0 and r["loss_grows"] == {"up": False, "down": False}, (r["worst"], r["loss_grows"]))
    check("TC-PAYOFF-0002", "the sentence", r["summary"] == "At the 29 Dec expiry: best +₹10,725 between 24,900 and 25,300, loses below 24,735 or above 25,465.", r["summary"])
    check("TC-PAYOFF-0002", "NIFTY unchanged at expiry earns the whole credit", r["here"]["expiry"] == cred * 65.0, r["here"])
    mtm = ((90 - 80) + (12 - 15) + (110 - 95) + (18 - 20)) * 65.0
    check("TC-PAYOFF-0002", "the 'now' line at NIFTY's level today = the open P&L the Dashboard shows", near(r["here"]["now"], mtm) and near(at(r, 25100.0, "now"), mtm), (r["here"], mtm))

    # ── TC-PAYOFF-0003 ── the 'now' line away from today's level, against the numerical average
    sig = {("CE", 25300): 0.125, ("CE", 25800): 0.14, ("PE", 24900): 0.135, ("PE", 24400): 0.16}
    legs = [leg(t, k, sh, 50.0, fair(t, k, 25100.0, sig[(t, k)], NOW, C1)) for (t, k), sh in zip(sig, (True, False, True, False))]
    r = P.build(legs, 25100.0, NOW)
    def now_true(s):
        return sum((-1 if lg["short"] else 1) * (fair(lg["type"], lg["strike"], s, sig[(lg["type"], int(lg["strike"]))], NOW, C1) - 50.0) * 65 for lg in legs)
    pts = [24400.0, 24700.0, 25100.0, 25500.0, 25900.0]
    got = [(at(r, s, "now"), now_true(s)) for s in pts]
    check("TC-PAYOFF-0003", "four volatilities solved from the prices, revalued within ₹2 at five NIFTY levels", all(near(a, b, 2.0) for a, b in got), got)

    # ── TC-PAYOFF-0004 ── calendar: sold this week, bought next week, two expiries
    s1, s2 = 0.13, 0.145
    cal = [leg("CE", 25200, True, 120.0, fair("CE", 25200, 25100.0, s1, NOW, C1)),
           leg("CE", 25200, False, 200.0, fair("CE", 25200, 25100.0, s2, NOW, C2), exp=E2)]
    r = P.build(cal, 25100.0, NOW)
    def cal_true(s):
        return ((120.0 - max(s - 25200, 0)) + (fair("CE", 25200, s, s2, C1, C2) - 200.0)) * 65
    got = [(at(r, s), cal_true(s)) for s in (24500.0, 25000.0, 25200.0, 25500.0, 26000.0)]
    check("TC-PAYOFF-0004", "at the first expiry the later leg is worth its fair value with a week left", all(near(a, b, 2.0) for a, b in got), got)
    check("TC-PAYOFF-0004", "the curve is drawn for the nearest expiry", (r["expiry"], r["expiry_label"]) == ("2026-12-29", "29 Dec"), r["expiry"])
    check("TC-PAYOFF-0004", "best sits at the shared strike", r["best"]["from"] <= 25200 <= r["best"]["to"] and r["best"]["to"] - r["best"]["from"] <= 100 and "near 25,200" in r["summary"], (r["best"], r["summary"]))
    check("TC-PAYOFF-0004", "a call sold and a call bought: capped both ways", r["loss_grows"] == {"up": False, "down": False}, r["loss_grows"])
    be_ok = all(abs(cal_true(b)) < 65 * 0.05 for b in r["break_even"]) and len(r["break_even"]) == 2
    check("TC-PAYOFF-0004", "both break-evens really are zero by the independent calculation", be_ok, [(b, cal_true(b)) for b in r["break_even"]])

    # ── TC-PAYOFF-0005 ── a leg with no last price
    legs = [leg("CE", 25300, True, 90.0, 80.0), leg("CE", 25800, False, 15.0, None)]
    r = P.build(legs, 25100.0, NOW)
    check("TC-PAYOFF-0005", "expiring first: still counted at expiry (only strike and entry price are needed)", near(at(r, 26000.0), (75 - 500) * 65.0) and r["loss_grows"]["up"] is False, at(r, 26000.0))
    check("TC-PAYOFF-0005", "left out of the 'now' line, as on the Dashboard", near(r["here"]["now"], 650.0), r["here"])
    check("TC-PAYOFF-0005", "and said so", any(n == "1 leg has no last price, so it is left out of the 'now' line: 25800 CE." for n in r["notes"]), r["notes"])
    legs = [leg("CE", 25300, True, 90.0, 80.0), leg("CE", 25800, False, 60.0, None, exp=E2)]
    r = P.build(legs, 25100.0, NOW)
    check("TC-PAYOFF-0005", "expiring later: left out of both lines, and said so", near(at(r, 26000.0), (90 - 700) * 65.0) and any("left out of both lines: 25800 CE 5 Jan" in n for n in r["notes"]), (at(r, 26000.0), r["notes"]))
    check("TC-PAYOFF-0005", "the loss is then shown as uncapped: never quietly better than what was counted", r["loss_grows"]["up"] is True and "rising" in r["summary"], r["summary"])

    # ── TC-PAYOFF-0006 ── a price that no volatility explains
    r = P.build([leg("CE", 24500, True, 700.0, 300.0), leg("PE", 24900, True, 110.0, 95.0)], 25100.0, NOW)
    check("TC-PAYOFF-0006", "a call 600 in the money priced 300: said so, with the contract", any(n == "1 leg has a last price that does not fit NIFTY's level now, so it is valued without time value: 24500 CE." for n in r["notes"]), r["notes"])
    one = P.build([leg("CE", 24500, True, 700.0, 300.0)], 25100.0, NOW)
    check("TC-PAYOFF-0006", "its 'now' line = its intrinsic value everywhere", all(near(p[2], (700.0 - max(p[0] - 24500, 0)) * 65) for p in one["curve"]), one["curve"][:2])
    # an in-the-money option close to its floor is a normal price, not an impossible one
    okc = P.build([leg("CE", 24500, True, 700.0, 607.0)], 25100.0, NOW)     # NIFTY futures carry below the model's 6.5 %
    okp = P.build([leg("PE", 25700, True, 700.0, 590.0)], 25100.0, NOW)     # under the plain intrinsic value of 600: carry
    check("TC-PAYOFF-0006", "in-the-money legs priced close to their floor are solved, and pass through their own price",
          not okc["notes"] and not okp["notes"] and near(okc["here"]["now"], 93.0 * 65, 1.0) and near(okp["here"]["now"], 110.0 * 65, 1.0), (okc["notes"], okp["notes"], okc["here"], okp["here"]))

    # ── TC-PAYOFF-0007 ── expiry day, before and after 15:30
    day = [leg("CE", 25100, True, 90.0, 12.0), leg("PE", 25100, True, 80.0, 30.0)]
    late = P.build(day, 25080.0, ts("2026-12-29", "15:31"))
    check("TC-PAYOFF-0007", "after 15:30 on expiry day both lines are the intrinsic value", all(near(p[1], p[2]) for p in late["curve"]) and near(late["here"]["now"], (170 - 20) * 65.0), late["here"])
    check("TC-PAYOFF-0007", "no days left, and it reads 'today'", late["days"] == 0 and late["contracts"][0]["days"] == 0 and late["summary"].startswith("At today's expiry: best +₹11,050 near 25,100"), late["summary"])
    check("TC-PAYOFF-0007", "it says the contracts have stopped trading", any("stopped trading at 15:30" in n for n in late["notes"]), late["notes"])
    mid = P.build(day, 25080.0, ts("2026-12-29", "14:00"))
    check("TC-PAYOFF-0007", "at 14:00 the 'now' line still carries time value", near(mid["here"]["now"], (90 - 12 + 80 - 30) * 65.0) and not near(at(mid, 25100.0), at(mid, 25100.0, "now")), mid["here"])
    both = P.build(day + [leg("CE", 25100, False, 150.0, 160.0, exp=E2)], 25080.0, ts("2026-12-29", "15:31"))
    check("TC-PAYOFF-0007", "a later leg beside them keeps its time value after 15:30", near(both["here"]["now"], (170 - 20 + 10) * 65.0, 1.0) and near(both["here"]["expiry"], both["here"]["now"], 1.0), both["here"])

    both = P.build(day + [leg("CE", 25100, False, 150.0, 160.0, exp=E2)], 25080.0, ts("2026-12-29", "23:50"))
    check("TC-PAYOFF-0007", "late that evening the two lines still agree at every level", all(near(p[1], p[2], 1.0) for p in both["curve"]), max(abs(p[1] - p[2]) for p in both["curve"]))
    sharp = P.build(day, 25080.0, ts("2026-12-29", "15:30"))
    check("TC-PAYOFF-0007", "15:30 sharp counts as after the close, and on its last day no contract is called expired",
          any("stopped trading at 15:30" in n for n in sharp["notes"]) and not any("already expired" in n for n in sharp["notes"] + mid["notes"]), (sharp["notes"], mid["notes"]))

    # ── TC-PAYOFF-0008 ── same contract held by several strategies: netted, both named
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, sid="IC_V2"), leg("CE", 25300, True, 100.0, 80.0, qty=130, sid="IC_V4"), leg("CE", 25800, False, 15.0, 12.0, qty=195, sid="IC_V2")], 25100.0, NOW)
    c = next(x for x in r["contracts"] if x["strike"] == 25300)
    check("TC-PAYOFF-0008", "one row, quantities added, average entry price, both strategies", len(r["contracts"]) == 2 and c["qty"] == -195 and near(c["entry"], (90 * 65 + 100 * 130) / 195) and c["strategies"] == ["IC_V2", "IC_V4"] and r["legs"] == 3, c)
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, sid="IC_V2"), leg("CE", 25300, False, 50.0, 80.0, sid="VET_V1")], 25100.0, NOW)
    check("TC-PAYOFF-0008", "sold by one and bought by another: the difference is locked in at every level", all(near(p[1], 2600.0) and near(p[2], 2600.0) for p in r["curve"]) and r["contracts"][0]["qty"] == 0, r["curve"][0])
    check("TC-PAYOFF-0008", "and the average entry price is not made up", r["contracts"][0]["entry"] is None, r["contracts"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, qty=130, sid="IC_V2"), leg("CE", 25300, False, 50.0, 80.0, sid="VET_V1")], 25100.0, NOW)
    check("TC-PAYOFF-0008", "nor when one side is larger", (r["contracts"][0]["qty"], r["contracts"][0]["entry"]) == (-65, None), r["contracts"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, sid="IC_V2"), leg("CE", 25300, False, 50.0, 80.0, sid="VET_V1")], 25100.0, NOW)
    check("TC-PAYOFF-0008", "a flat profit is told as one", r["summary"] == "At the 29 Dec expiry: a profit of ₹2,600 at every level shown." and r["break_even"] == [], r["summary"])

    # ── TC-PAYOFF-0009 ── the range
    lo, hi = P.build(ic, 25100.0, NOW)["curve"][0][0], P.build(ic, 25100.0, NOW)["curve"][-1][0]
    check("TC-PAYOFF-0009", "at least 4 % either side of NIFTY", lo <= 25100 * 0.96 and hi >= 25100 * 1.04, (lo, hi))
    far = P.build([leg("CE", 25300, True, 90.0, 80.0), leg("CE", 27000, False, 4.0, 4.0)], 25100.0, NOW)
    xs = [p[0] for p in far["curve"]]
    check("TC-PAYOFF-0009", "every strike and NIFTY itself are points, with room beyond the last strike", {25300.0, 27000.0, 25100.0} <= set(xs) and xs[-1] >= 27000 + 250, xs[-3:])
    check("TC-PAYOFF-0009", "levels rise steadily and the list stays small", xs == sorted(set(xs)) and len(xs) <= 260, len(xs))
    wild = P.build([leg("PE", 25000, True, 900.0, 900.0)], 25100.0, NOW)      # a very high volatility
    em = 25100 * 0.9 * math.sqrt((C1 - NOW) / YEAR)
    check("TC-PAYOFF-0009", "a wide expected move widens the range past 4 %", wild["curve"][-1][0] > 25100 + 1.2 * em, wild["curve"][-1][0])

    wing = P.build([leg("PE", 25000, True, 110.0, fair("PE", 25000, 25100.0, 0.12, NOW, C1)), leg("CE", 26000, False, 400.0, fair("CE", 26000, 25100.0, 0.9, NOW, C1))], 25100.0, NOW)
    check("TC-PAYOFF-0009", "the expected move is the one of the strike nearest to NIFTY, not of a far wing", wing["curve"][-1][0] <= 26300, wing["curve"][-1][0])
    r = P.build(ic, 25103.45, NOW)
    check("TC-PAYOFF-0009", "NIFTY's own level and both break-evens are points of the line, so the red area ends exactly at ₹0",
          near(at(r, 25103.45), cred * 65.0) and all(near(at(r, b), 0.0) for b in r["break_even"]) and len(r["break_even"]) == 2, r["break_even"])

    # ── TC-PAYOFF-0010 ── bought options: the profit grows, the loss is the premium
    r = P.build([leg("CE", 25300, False, 60.0, 80.0), leg("PE", 24900, False, 50.0, 40.0)], 25100.0, NOW)
    check("TC-PAYOFF-0010", "bought strangle", r["profit_grows"] == {"up": True, "down": True} and r["loss_grows"] == {"up": False, "down": False} and r["worst"]["value"] == -7150.0
          and r["summary"] == "At the 29 Dec expiry: the profit grows as NIFTY rises or falls, loses between 24,790 and 25,410.", r["summary"])
    r = P.build([leg("CE", 25300, False, 60.0, 80.0)], 25100.0, NOW)
    check("TC-PAYOFF-0010", "bought call", r["summary"] == "At the 29 Dec expiry: the profit grows as NIFTY rises, loses below 25,360.", r["summary"])

    # ── TC-PAYOFF-0011 ── a sold strangle: uncapped both ways; ratio: more sold than bought
    r = P.build([leg("CE", 25300, True, 90.0, 80.0), leg("PE", 24900, True, 110.0, 95.0)], 25100.0, NOW)
    check("TC-PAYOFF-0011", "sold strangle: nothing caps it either way", r["loss_grows"] == {"up": True, "down": True} and r["summary"].endswith("Nothing caps the loss if NIFTY keeps rising or falling."), r["summary"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, qty=130), leg("CE", 25800, False, 15.0, 12.0, qty=65)], 25100.0, NOW)
    check("TC-PAYOFF-0011", "two sold against one bought: still uncapped above", r["loss_grows"]["up"] is True, r["loss_grows"])
    r = P.build([leg("PE", 25500, False, 200.0, 420.0), leg("PE", 25400, True, 180.0, 330.0)], 25100.0, NOW)
    check("TC-PAYOFF-0011", "a spread that cannot make money above its strikes", r["loss_grows"] == {"up": False, "down": False} and r["best"]["value"] == 5200.0 and r["worst"]["value"] == -1300.0, (r["best"], r["worst"]))
    r = P.build([leg("CE", 25300, True, 10.0, 80.0), leg("CE", 25200, False, 130.0, 120.0)], 25100.0, NOW)
    check("TC-PAYOFF-0011", "a loss everywhere is told as one", r["summary"] == "At the 29 Dec expiry: a loss at every level shown, from −₹1,300 to −₹7,800." and r["break_even"] == [], r["summary"])

    # ── TC-PAYOFF-0012 ── what cannot be placed is named and left out
    r = P.build([leg("CE", 25300, True, 90.0, 80.0), leg("CE", 25500, True, 40.0, 30.0, exp=None), leg("CE", 25600, True, 40.0, 30.0, exp=date(2026, 12, 22)), leg("CE", 25700, True, None, 30.0)], 25100.0, NOW)
    t = " | ".join(r["notes"])
    check("TC-PAYOFF-0012", "a contract that is not in the exchange's list: expiry day not known", "1 leg is not in the exchange's contract list, so its expiry day is not known and it is left out: 25500 CE." in t, t)
    check("TC-PAYOFF-0012", "a contract past its expiry day", "1 leg has already expired and is left out: 25600 CE 22 Dec." in t, t)
    check("TC-PAYOFF-0012", "a leg with no entry price", "1 leg has no entry price and is left out: 25700 CE 29 Dec." in t, t)
    check("TC-PAYOFF-0012", "only the good leg is in the curve", near(at(r, 25000.0), 5850.0) and len(r["contracts"]) == 1 and r["legs"] == 4 and r["counted"] == 1, (r["legs"], r["counted"]))
    none = P.build([leg("CE", 25500, True, 40.0, 30.0, exp=None)], 25100.0, NOW)
    check("TC-PAYOFF-0012", "nothing left to draw: no curve, an error in words, the note stays", none["curve"] == [] and none["error"] and none["notes"], none)
    check("TC-PAYOFF-0012", "NIFTY's level not known: no curve, an error in words", P.build(ic, None, NOW)["curve"] == [] and "NIFTY" in P.build(ic, None, NOW)["error"])

    half = P.build([leg("CE", 25300, True, 90.05, 80.0, qty=130), leg("PE", 24900, True, 110.0, 95.0, qty=65)], 25100.0, NOW)   # 18,856.50
    check("TC-PAYOFF-0012", "half a rupee rounds up, as on the page: the sentence and the figure never differ by ₹1", "best +₹18,857 between" in half["summary"] and half["best"]["value"] == 18856.5, half["summary"])

    # ── TC-PAYOFF-0013 ── old prices are said to be old
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, stale=True, asof=ts("2026-12-24", "10:12")), leg("PE", 24900, True, 110.0, 95.0)], 25100.0, NOW)
    check("TC-PAYOFF-0013", "how many, and the oldest time", "1 leg is valued at an older price, the oldest from 10:12." in r["notes"], r["notes"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, stale=True, asof=ts("2026-12-24", "10:12")), leg("PE", 24900, True, 110.0, 95.0, stale=True, asof=ts("2026-12-24", "09:47"))], 25100.0, NOW)
    check("TC-PAYOFF-0013", "two of them: the older time", "2 legs are valued at an older price, the oldest from 09:47." in r["notes"], r["notes"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, stale=True, asof=ts("2026-12-23", "15:44"))], 25100.0, NOW)
    check("TC-PAYOFF-0013", "a price of another day carries its day", "1 leg is valued at an older price, the oldest from 23 Dec 15:44." in r["notes"], r["notes"])

    # ── TC-PAYOFF-0038 ── more bought than sold beside a sold position (a buying strategy's option, or a wing whose sold leg is
    # already closed): the line rises again beyond the last strike, but that is not the headline
    r = P.build(ic + [leg("CE", 25100, False, 150.0, 140.0, qty=130, sid="EMC_V1")], 25100.0, NOW)      # −8,775 up to 25,100, then 130 a point
    check("TC-PAYOFF-0038", "condor and two bought calls at the money: a profit that is still growing at the edge is told as one",
          r["summary"] == "At the 29 Dec expiry: the profit grows as NIFTY rises, loses below 25,168." and at(r, r["curve"][-1][0]) > 0, r["summary"])
    legs = [leg("CE", 25300, True, 90.0, 80.0, qty=195), leg("CE", 25800, False, 15.0, 12.0, qty=195), leg("PE", 24900, True, 110.0, 95.0, qty=195),
            leg("PE", 24400, False, 20.0, 18.0, qty=195), leg("CE", 26000, False, 6.0, 5.0, sid="VET_V1")]
    r = P.build(legs, 25100.0, NOW)                                                # credit 165 × 195 − 6 × 65 = 31,785; at the right edge −47,840
    check("TC-PAYOFF-0038", "condor and one more bought call far out", r["summary"] == "At the 29 Dec expiry: best +₹31,785 between 24,900 and 25,300, loses below 24,737 or above 25,463."
          and at(r, r["curve"][-1][0]) < 0 and r["loss_grows"] == {"up": False, "down": False}, (r["summary"], at(r, r["curve"][-1][0])))
    r = P.build([leg("CE", 25800, False, 15.0, 12.0, qty=195), leg("PE", 24900, True, 110.0, 95.0, qty=195), leg("PE", 24400, False, 20.0, 18.0, qty=195)], 25100.0, NOW)
    check("TC-PAYOFF-0038", "a condor whose sold call is closed: the flat stretch is told, then from where it grows",
          r["summary"] == "At the 29 Dec expiry: +₹14,625 between 24,900 and 25,800, growing above 25,800, loses below 24,825.", r["summary"])
    r = P.build([leg("PE", 24400, False, 20.0, 18.0, qty=195), leg("CE", 25300, True, 90.0, 80.0, qty=195), leg("CE", 25800, False, 15.0, 12.0, qty=195)], 25100.0, NOW)
    check("TC-PAYOFF-0038", "the same with the sold put closed", r["summary"] == "At the 29 Dec expiry: +₹10,725 between 24,400 and 25,300, growing below 24,400, loses above 25,355.", r["summary"])
    r = P.build([leg("CE", 25300, True, 90.0, 80.0, qty=130), leg("CE", 25800, False, 15.0, 12.0, qty=195), leg("PE", 24900, True, 110.0, 95.0, qty=130), leg("PE", 24400, False, 20.0, 18.0, qty=195)], 25100.0, NOW)
    check("TC-PAYOFF-0038", "fewer sold than bought on both sides: a loss at both ends of the chart is not told as a growing profit",   # 130 × 200 − 195 × 35 = 19,175
          r["profit_grows"] == {"up": True, "down": True} and r["summary"] == "At the 29 Dec expiry: best +₹19,175 between 24,900 and 25,300, loses below 24,753 or above 25,448.", r["summary"])
    r = P.build([leg("CE", 25700, False, 60.0, 40.0, qty=195), leg("CE", 25900, True, 40.0, 25.0, qty=390), leg("CE", 26300, False, 20.0, 20.0, qty=260, exp=E2), leg("PE", 25000, False, 40.0, 60.0, qty=195)], 25100.0, NOW)
    check("TC-PAYOFF-0038", "a profit that shrinks at the right edge (next week's calls do not move fully yet) is not told as growing there",
          r["profit_grows"] == {"up": True, "down": True} and 0 < r["curve"][-1][1] < r["curve"][-2][1] and "the profit grows as NIFTY falls, loses between" in r["summary"], (r["summary"], r["curve"][-2:]))
    r = P.build([leg("CE", 25000, False, 90.0, 180.0), leg("CE", 25100, False, 40.0, 110.0)], 25100.0, NOW)
    check("TC-PAYOFF-0038", "two bought calls: still 'the profit grows as NIFTY rises'", r["summary"] == "At the 29 Dec expiry: the profit grows as NIFTY rises, loses below 25,115.", r["summary"])

    # ── TC-PAYOFF-0039 ── a break-even on half a point reads the same in the sentence as on the chart (Math.round: a half goes up)
    r = P.build([leg("PE", 25000, True, 100.5, 60.0), leg("CE", 25300, True, 65.0, 80.0)], 25100.0, NOW)
    check("TC-PAYOFF-0039", "24,834.5 and 25,465.5 read 24,835 and 25,466", r["break_even"] == [24834.5, 25465.5] and "below 24,835 or above 25,466" in r["summary"], (r["break_even"], r["summary"]))

    # ── TC-PAYOFF-0042 ── the best is told at the level where the line peaks, not at the middle of the levels close to it
    r = P.build([leg("PE", 25000, True, 150.0, 80.0, qty=130), leg("PE", 24000, False, 24.0, 14.0, qty=130, exp=E2)], 25100.0, NOW)
    top = max(r["curve"], key=lambda c: c[1])
    check("TC-PAYOFF-0042", "this week's 25,000 sold, next week's 24,000 bought: the peak is on the sold strike", top[0] == 25000.0 and " near 25,000, " in r["summary"], (top, r["best"], r["summary"]))
    r = P.build([leg("PE", 25000, True, 90.0, 60.0), leg("CE", 25050, True, 95.0, 110.0)], 25100.0, NOW)
    check("TC-PAYOFF-0042", "a level top 50 points wide is told by its middle", " near 25,025, " in r["summary"], r["summary"])

    # ── TC-PAYOFF-0040 ── exactly ₹0 on one side is neither a profit nor a loss there
    r = P.build([leg("CE", 25300, True, 50.0, 80.0), leg("CE", 25800, False, 50.0, 12.0)], 25100.0, NOW)
    check("TC-PAYOFF-0040", "sold and bought at the same price: no 'loss at every level' where it is ₹0", r["summary"] == "At the 29 Dec expiry: no profit at any level shown, from ₹0 to −₹32,500.", r["summary"])
    r = P.build([leg("CE", 25300, False, 50.0, 80.0), leg("CE", 25800, True, 50.0, 12.0)], 25100.0, NOW)
    check("TC-PAYOFF-0040", "and the other way round", r["summary"] == "At the 29 Dec expiry: no loss at any level shown, from ₹0 to +₹32,500.", r["summary"])

    feed()
    with_the_dashboard()
    wiring()


# ─────────────────────────────── the feed ───────────────────────────────
def fleg(sym, short, qty, entry=50.0, book="LIVE", open_=True):
    """A leg as the Dashboard's own reader gives it (closed_recent_routes._norm)."""
    return {"id": f"{book}:{sym}", "book": book, "symbol": sym, "short": short, "qty": qty, "lots": None,
            "entry": entry, "exit": None, "entry_ts": 0, "exit_ts": None, "open": open_, "leg": None}


def feed():
    listed = {"NIFTY26DEC25300CE": E1, "NIFTY26DEC24900PE": E1, "NIFTY2710525800CE": E2, "NIFTY26DEC25000PE": E1}
    books = {"IC_V2": [fleg("NIFTY26DEC25300CE", True, 65, 90.0), fleg("NIFTY26DEC24900PE", True, 65, 110.0), fleg("NIFTY26DEC25000PE", True, 65, 1.0, open_=False)],
             "VET_V1": [fleg("NIFTY26DEC25300CE", True, 130, 95.0), fleg("BANKNIFTY26DEC58000CE", True, 30, 200.0), fleg("NIFTY26DECFUT", False, 65, 25000.0)],
             "TMA_V2": [fleg("NIFTY2710525800CE", True, 65, 60.0, book="PAPER")],
             "BB_V1": [fleg("NIFTY26DEC25000PE", True, 65, 20.0)]}
    px = {"NIFTY26DEC25300CE": 80.0, "NIFTY26DEC24900PE": 95.0, "NIFTY2710525800CE": 55.0, "NIFTY26DEC25000PE": 9.0}
    calls = {"rest": 0, "legs": 0, "warn": [], "broken": ["HA_V1"]}

    def legs_for(sid, warns):
        calls["legs"] += 1
        if sid in calls["broken"]:
            raise RuntimeError("no table")
        if sid in calls["warn"]:
            warns.append(f"{sid} live mapper: broken")
        return books.get(sid, [])

    keep = {k: getattr(F, k) for k in ("_legs_for", "_mark", "_load_db_marks", "_allowed", "_rest_quote", "_rest_fill")}
    keep_rt = {k: getattr(RT, k) for k in ("_expiry_of", "_spot", "_admin", "_now")}
    F._legs_for, F._mark = legs_for, lambda s, n: (px.get(s), int(NOW) if s in px else None, False)
    F._load_db_marks, F._allowed = lambda: None, lambda sid: sid != "BB_V1"
    F._rest_quote = F._rest_fill = lambda *a, **k: calls.__setitem__("rest", calls["rest"] + 1) or {}
    RT._expiry_of, RT._spot, RT._admin, RT._now = listed.get, lambda: 25100.0, lambda: True, lambda: int(NOW)

    def get():
        RT.CACHE.clear()
        return RT.get_payoff()

    try:
        o = get()
        live, paper = o["books"]["LIVE"], o["books"]["PAPER"]
        # ── TC-PAYOFF-0014 ── LIVE and PAPER apart, open legs only, the Dashboard's own legs and prices
        check("TC-PAYOFF-0014", "both books, never added together", o["ok"] and sorted(o["books"]) == ["LIVE", "PAPER"] and [c["symbol"] for c in paper["contracts"]] == ["NIFTY2710525800CE"], o)
        check("TC-PAYOFF-0014", "open NIFTY option legs only; one row per contract with both strategies", [(c["symbol"], c["qty"], c["strategies"]) for c in live["contracts"]]
              == [("NIFTY26DEC24900PE", -65, ["IC_V2"]), ("NIFTY26DEC25300CE", -195, ["IC_V2", "VET_V1"])], live["contracts"])
        check("TC-PAYOFF-0014", "'now' at today's level = (entry − last) × quantity over the counted legs", near(live["here"]["now"], (90 - 80) * 65 + (110 - 95) * 65 + (95 - 80) * 130), live["here"])
        check("TC-PAYOFF-0014", "NIFTY's level and the clock are in the answer", o["spot"] == 25100.0 and o["server_ts"] == int(NOW) and o["day"] == "2026-12-24", {k: o.get(k) for k in ("spot", "server_ts", "day")})
        check("TC-PAYOFF-0014", "the month's contract takes its day from the exchange's list, not from its name", live["expiry"] == "2026-12-29" and paper["expiry"] == "2027-01-05", (live["expiry"], paper["expiry"]))
        held = []
        mark, F._mark = F._mark, lambda s, n: held.append(F._lock.locked()) or (px.get(s), int(NOW), False)
        get()
        F._mark = mark
        check("TC-PAYOFF-0014", "prices are read under the Dashboard's own lock (it empties and refills one of the stores), which is free again afterwards", len(held) == 4 and all(held) and not F._lock.locked(), held)
        # ── TC-PAYOFF-0015 ── other instruments are listed as not included
        check("TC-PAYOFF-0015", "Bank Nifty and a future: named, not valued", live["not_included"] == ["BANKNIFTY26DEC58000CE", "NIFTY26DECFUT"] and paper["not_included"] == [], live["not_included"])
        # ── TC-PAYOFF-0037 ── open legs, but none of them can be in the chart: the reason is sent, not an empty book
        all_books = dict(books)
        books.clear(), books.update({"VET_V1": [fleg("BANKNIFTY26DEC58000CE", True, 30, 200.0)], "BB_V1": [fleg("NIFTY26DEC25000PE", True, 65, 20.0, book="PAPER")]})
        b = get()["books"]
        books.clear(), books.update(all_books)
        check("TC-PAYOFF-0037", "only a Bank Nifty leg open: said so, and the leg is named", b["LIVE"] is not None and b["LIVE"]["error"] == "No NIFTY option is open here." and b["LIVE"]["not_included"] == ["BANKNIFTY26DEC58000CE"] and b["LIVE"]["curve"] == [] and b["LIVE"]["counted"] == 0, b["LIVE"])
        check("TC-PAYOFF-0037", "only a leg outside the licence open: said so", b["PAPER"] is not None and any("not on this licence" in n for n in b["PAPER"]["notes"]), b["PAPER"])
        # ── TC-PAYOFF-0016 ── a strategy that cannot be read, or that the licence does not list
        t = " | ".join(live["notes"])
        check("TC-PAYOFF-0016", "a strategy that could not be read is said so, by codename", "Harbor: its positions could not be read, so they are not counted." in t and "HA_V1" not in t, t)
        check("TC-PAYOFF-0016", "open legs of a strategy the licence does not list: left out as on the Dashboard, and said so", "1 open leg belongs to a strategy that is not on this licence and is not counted." in t and not any("25000PE" in c["symbol"] for c in live["contracts"]), t)
        check("TC-PAYOFF-0016", "only in the book where those legs are", not any("licence" in n for n in paper["notes"]), paper["notes"])
        calls["warn"] = ["VET_V1"]
        check("TC-PAYOFF-0016", "a partly read strategy is said so too", any(n == "Velvet: some positions could not be read, so they may be missing here." for n in get()["books"]["LIVE"]["notes"]))
        calls["warn"] = []
        # ── TC-PAYOFF-0017 ── a book with nothing open
        books_keep = dict(books)
        books["TMA_V2"] = []
        half = get()["books"]["PAPER"]
        check("TC-PAYOFF-0037", "nothing found, but one strategy could not be read: the reason is sent", half is not None and any(n.startswith("Harbor: its positions could not be read") for n in half["notes"]), half)
        calls["broken"] = []
        check("TC-PAYOFF-0017", "nothing open in a book: null, so the card is not shown", get()["books"]["PAPER"] is None)
        calls["broken"] = ["HA_V1"]
        books["TMA_V2"] = books_keep["TMA_V2"]
        # ── TC-PAYOFF-0018 ── a standard licence
        RT._admin = lambda: False
        s = get()
        txt = json.dumps(s, ensure_ascii=False)
        check("TC-PAYOFF-0018", "standard licence: codenames only, no strategy id anywhere in the answer", not any(sid in txt for sid in F.FLEET_IDS) and "Icarus" in txt and "Velvet" in txt, txt[:400])
        check("TC-PAYOFF-0018", "the curve is the same", s["books"]["LIVE"]["curve"] == live["curve"])
        check("TC-PAYOFF-0018", "no volatility, rule or stop is sent to anyone", not any(k in json.dumps(o) for k in ('"iv"', '"sl"', '"tp"', '"stop"', '"reason"', '"sid"')))
        RT.CACHE.clear()
        RT._admin = lambda: True
        RT.get_payoff()
        RT._admin = lambda: False
        check("TC-PAYOFF-0018", "an admin's answer kept for reuse is masked on the way out", "IC_V2" not in json.dumps(RT.get_payoff()))
        RT._admin = lambda: True
        check("TC-PAYOFF-0018", "and masking does not change what the admin gets next", RT.get_payoff()["books"]["LIVE"]["contracts"][1]["strategies"] == ["IC_V2", "VET_V1"])
        RT._admin = lambda: False
        get()
        RT._admin = lambda: True
        check("TC-PAYOFF-0018", "also when the standard one asked first", RT.get_payoff()["books"]["LIVE"]["contracts"][1]["strategies"] == ["IC_V2", "VET_V1"])
        RT._admin = keep_rt["_admin"]
        from app.license import license_state
        ul = license_state.ui_level
        try:
            license_state.ui_level = lambda: (_ for _ in ()).throw(RuntimeError("x"))
            check("TC-PAYOFF-0018", "an unreadable licence is not an admin", RT._admin() is False)
        finally:
            license_state.ui_level = ul
        RT._admin = lambda: True
        # ── TC-PAYOFF-0019 ── cost: two devices share one read; the broker is never asked
        RT.CACHE.clear()
        calls["legs"] = 0
        RT.get_payoff(), RT.get_payoff(), RT.get_payoff()
        check("TC-PAYOFF-0019", "three calls in a row read the positions once", calls["legs"] == len(F.FLEET_IDS), calls["legs"])
        check("TC-PAYOFF-0019", "no broker quote is asked for by this page", calls["rest"] == 0, calls["rest"])
        RT._now = lambda: int(NOW) + RT.CACHE_TTL_S
        RT.get_payoff()
        check("TC-PAYOFF-0019", "ten seconds later they are read again", calls["legs"] == 2 * len(F.FLEET_IDS), calls["legs"])
        RT._now = lambda: int(NOW) - 3600
        RT.get_payoff()
        check("TC-PAYOFF-0019", "and at once when the computer's clock was set back", calls["legs"] == 3 * len(F.FLEET_IDS), calls["legs"])
        RT._now = lambda: int(NOW)
        # ── TC-PAYOFF-0020 ── nothing raises
        RT._spot = lambda: None
        o = get()
        check("TC-PAYOFF-0020", "NIFTY's level not known: ok, no curve, said in words", o["ok"] and o["books"]["LIVE"]["curve"] == [] and "NIFTY" in o["books"]["LIVE"]["error"], o)
        RT._spot = lambda: 1 / 0
        o = get()
        check("TC-PAYOFF-0020", "an unexpected failure is an answer, not an exception", o["ok"] is False and o["error"] and o["books"] == {}, o)
        RT._spot = lambda: 25100.0
        check("TC-PAYOFF-0020", "and is not kept for reuse", RT.get_payoff()["ok"] is True)
        F._mark = lambda s, n: (px.get(s), int(NOW) - 3000, True)
        o = get()
        check("TC-PAYOFF-0013", "the Dashboard's own 'old price' mark reaches the notes", any("older price, the oldest from 10:10." in n for n in o["books"]["LIVE"]["notes"]), o["books"]["LIVE"]["notes"])
        F._mark = lambda s, n: (0.0, int(NOW), False)
        o = get()
        check("TC-PAYOFF-0020", "a price of 0 counts as no price", all(c["px"] is None for c in o["books"]["LIVE"]["contracts"]) and any("no last price" in n for n in o["books"]["LIVE"]["notes"]), o["books"]["LIVE"]["notes"])
        F._mark = lambda s, n: 1 / 0
        o = get()
        check("TC-PAYOFF-0020", "a price that cannot be read counts as no price", o["ok"] and any("no last price" in n for n in o["books"]["LIVE"]["notes"]), o)
    finally:
        for k, v in keep.items():
            setattr(F, k, v)
        for k, v in keep_rt.items():
            setattr(RT, k, v)
        RT.CACHE.clear()

    # ── TC-PAYOFF-0021 ── the real contract list and the real NIFTY level
    from app.fetcher import zerodha_instruments as ZI
    from app.marketdata.market_indices_state import MarketIndicesState
    check("TC-PAYOFF-0021", "no contract list: the expiry day is not known, never read from the name", RT._expiry_of("NIFTY26D2925300CE") is None and str(ROOT) in str(ZI.INSTRUMENTS_PATH), ZI.INSTRUMENTS_PATH)
    ZI.INSTRUMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ZI.INSTRUMENTS_PATH.write_text("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
                                   "1,1,NIFTY26DEC25300CE,NIFTY,0,2026-12-29,25300,0.05,65,CE,NFO-OPT,NFO\n", encoding="utf-8")
    check("TC-PAYOFF-0021", "from the list: the listed day", RT._expiry_of("NIFTY26DEC25300CE") == E1)
    ZI.INSTRUMENTS_PATH.unlink()
    MarketIndicesState.update_ltp("NIFTY", 25123.4)
    check("TC-PAYOFF-0021", "NIFTY's level is the one the Dashboard's badge shows", RT._spot() == 25123.4, RT._spot())


def with_the_dashboard():
    """TC-PAYOFF-0023: a real app.db, the real readers and marks, both routes called as the page calls them."""
    import sqlite3
    import time
    from app.api import closed_recent_routes as CR, trade_history_routes as H
    from app.fetcher import zerodha_instruments as ZI
    from app.license import license_state
    from app.marketdata.ltp_store import LTPStore
    from app.marketdata.market_indices_state import MarketIndicesState
    now = int(time.time())
    d = datetime.fromtimestamp(now, IST).date() + timedelta(days=5)
    db = str(ROOT / "dash.db")
    keep = (CR._db_path, H.DB_PATH, F._allowed, F._mode, F._rest_quote, F._market_open, license_state.ui_level)
    CR._db_path, H.DB_PATH = lambda: db, db
    F._allowed, F._mode, F._market_open = lambda sid: True, lambda sid: "PAPER_LIVE", lambda: False
    F._rest_quote = lambda syms: {}
    license_state.ui_level = lambda: "admin"
    with sqlite3.connect(db) as c:
        c.executescript("""
        CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER, lots INTEGER,
          entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER, exit_time INTEGER, state TEXT, pnl_value REAL, total_charges REAL, net_pnl REAL, group_id TEXT, trade_class TEXT);
        CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT, qty INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT,
          entry_time INTEGER, exit_time INTEGER, state TEXT);
        CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT, tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER,
          entry_ts INTEGER, entry_price REAL, sl REAL, tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL, sell_gtt_id TEXT);
        """)
        for i, (sid, sym, side, qty, ent) in enumerate([("IC_V2", "NIFTY99DEC25400CE", "SHORT", 195, 88.4), ("IC_V2", "NIFTY99DEC26300CE", "LONG", 195, 9.15), ("VET_V1", "NIFTY99DEC24800PE", "SHORT", 130, 101.6)]):
            c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,NULL,NULL,?,NULL,'PROTECTED')", (f"t{i}", sid, "S", sym, side, qty, ent, now - 3600))
        c.execute("INSERT INTO trades VALUES ('tx','IC_V2','S','NIFTY99DEC24800PE','SHORT',195,70.0,20.0,'SL',?,?,'CLOSED')", (now - 7200, now - 60))
        c.execute("INSERT INTO paper_trades VALUES ('p1','TSG_V1','PAPER','NIFTY99DEC25400CE','SHORT',650,10,91.0,NULL,NULL,?,NULL,'OPEN',NULL,NULL,NULL,NULL,NULL)", (now - 3600,))
        c.execute("INSERT INTO tma2_trades (mode,status,group_id,direction,tradingsymbol,instrument_type,qty,entry_ts,entry_price) VALUES ('PAPER','OPEN','g1','SELL','NIFTY99DEC24800PE','PE',65,?,99.5)", (now - 3600,))
    ZI.INSTRUMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ZI.INSTRUMENTS_PATH.write_text("instrument_token,tradingsymbol,name,expiry,strike,instrument_type\n" + "".join(
        f"{i},NIFTY99DEC{k},NIFTY,{d.isoformat()},{k[:5]},{k[5:]}\n" for i, k in enumerate(("25400CE", "26300CE", "24800PE"))), encoding="utf-8")
    for sym, px in (("NIFTY99DEC25400CE", 61.35), ("NIFTY99DEC26300CE", 3.2), ("NIFTY99DEC24800PE", 74.9)):
        LTPStore.update(sym, px)
    MarketIndicesState.update_ltp("NIFTY", 25087.35)
    try:
        F.CACHE.clear(), RT.CACHE.clear()
        dash, pay = F.get_fleet_today(), RT.get_payoff()
        for b, legs in (("LIVE", 3), ("PAPER", 2)):
            t, r = dash["totals"][b], pay["books"].get(b) or {}
            check("TC-PAYOFF-0023", f"{b}: 'now' at NIFTY's level = the Dashboard's open P&L, over the same number of legs",
                  r and t["open_legs"] == r["legs"] == r["counted"] == legs and near(r["here"]["now"], t["unrealised"], 0.5) and abs(t["unrealised"]) > 1000 and not r["notes"], (t, r and (r["here"], r["legs"], r["notes"])))
        # ── TC-PAYOFF-0041 ── a leg closes: the page sees it on the Dashboard's feed and asks again at once. It must not get the answer kept from before
        with sqlite3.connect(db) as c:
            c.execute("UPDATE trades SET exit_time=?, exit_price=74.9, state='CLOSED' WHERE trade_id='t2'", (now,))
        F.CACHE.clear()
        dash, pay = F.get_fleet_today(), RT.get_payoff()
        r = pay["books"]["LIVE"]
        check("TC-PAYOFF-0041", "a leg closed a moment ago is gone from the chart as soon as it is gone from the Dashboard",
              dash["totals"]["LIVE"]["open_legs"] == r["legs"] == 2 and not any(c["type"] == "PE" for c in r["contracts"]), (dash["totals"]["LIVE"]["open_legs"], r["legs"]))
        reads = []
        legs_for, F._legs_for = F._legs_for, lambda sid, warns: reads.append(sid) or []
        RT.get_payoff()
        F._legs_for = legs_for
        check("TC-PAYOFF-0041", "with nothing opened or closed the kept answer is still used", reads == [], reads)
        # ── TC-PAYOFF-0023 ── right after a restart no price has come in yet: the last ones kept in app.db are used, also when this route is asked first
        with sqlite3.connect(db) as c:
            F._ensure_marks_table(c)
            c.executemany("INSERT OR REPLACE INTO fleet_last_marks VALUES (?,?,?)", [("NIFTY99DEC25400CE", 58.0, now - 7200), ("NIFTY99DEC26300CE", 3.0, now - 7200)])
        ltp, print_ts, seen = F._ltp, F._print_ts, dict(F._seen_marks)
        F._ltp, F._print_ts = lambda s: None, lambda s: None
        F._seen_marks.clear(), F._db_marks.clear(), RT.CACHE.clear()
        try:
            r = RT.get_payoff()["books"]["LIVE"]
        finally:
            F._ltp, F._print_ts = ltp, print_ts
            F._seen_marks.update(seen)
        check("TC-PAYOFF-0023", "after a restart: valued at the prices kept in app.db, and said to be old",
              near(r["here"]["now"], (88.4 - 58.0) * 195 + (3.0 - 9.15) * 195, 0.5) and any(n.startswith("2 legs are valued at an older price") for n in r["notes"]), (r["here"], r["notes"]))
    finally:
        CR._db_path, H.DB_PATH, F._allowed, F._mode, F._rest_quote, F._market_open, license_state.ui_level = keep
        F.CACHE.clear(), RT.CACHE.clear()


def wiring():
    here = Path(__file__).resolve()
    srv = here.parents[1] / "api_server.py"
    if srv.is_file():
        s = srv.read_text(encoding="utf-8")
        # ── TC-PAYOFF-0022 ── mounted beside the Dashboard feed, before the page mount that swallows everything
        check("TC-PAYOFF-0022", "the route is mounted next to the Dashboard feed", "app.include_router(payoff_router)" in s and 0 < s.index("app.include_router(fleet_today_router)") < s.index("app.include_router(payoff_router)") < s.index("SCALP_UI_SERVE BEGIN"))
    else:
        print("  skip TC-PAYOFF-0022 (api_server.py is not beside this copy)")
    src = (here.parents[1] / "api" / "payoff_routes.py").read_text(encoding="utf-8") + (here.parent / "payoff.py").read_text(encoding="utf-8")
    check("TC-PAYOFF-0022", "read-only: one GET, no order, no broker, no write", src.count("@router.") == 1 and "@router.get(" in src and not any(w in src for w in ("place_order", "get_trade_kite", "get_data_kite", ".quote(", "INSERT", "UPDATE ", "write_text", "executor")))


try:
    main()
finally:
    shutil.rmtree(ROOT, ignore_errors=True)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED: " + "; ".join(FAILS))
sys.exit(1 if FAILS else 0)
