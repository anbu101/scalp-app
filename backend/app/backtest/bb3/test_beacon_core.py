#!/usr/bin/env python3
# backend/app/backtest/bb3/test_beacon_core.py — ── BB3_BACKTEST_20261226 ── TC-BB3-0001…0014
#
# The rules of BB_V3 "Beacon" (app/engine/bb_v3/beacon_core.py) one by one, on numbers worked out by hand.
# No database, no network, no broker.
#
#   python3 backend/app/backtest/bb3/test_beacon_core.py
import math
import os
import sys
import tempfile
from pathlib import Path

os.environ["HOME"] = os.environ["USERPROFILE"] = tempfile.mkdtemp(prefix="bb3_core_")
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.engine.bb_v3 import beacon_core as C   # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:400]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


near = lambda a, b, e=1e-9: abs(a - b) <= e   # noqa: E731

check("TC-BB3-0001", "the app's flat settings and the core's settings are the same rules (the study's L)",
      C.nested(C.FLAT_DEFAULTS) == C.merged(None) and C.nested({}) == C.merged(None)
      and C.nested({"put_gap_filter": False})["puts"]["gap_max"] is None and C.mm("09:15") == 0 and C.mm("15:29") == 374
      and C.hm(C.mm("12:30")) == "12:30", (C.nested(C.FLAT_DEFAULTS), C.merged(None)))

day = C.clean_day({3: (10, 12, 9, 11), 5: (11, 13, 10, 12.5), 374: (20, 21, 19, 20.5)})
check("TC-BB3-0002", "a missing minute takes the last close (before the first candle: the first close); the day keeps its own high, low and close",
      day["c"][:7] == [11, 11, 11, 11, 11, 12.5, 12.5] and day["h"][4] == 11 and day["c"][373] == 12.5 and day["n"] == 3
      and day["high"] == 21 and day["low"] == 9 and day["close"] == 20.5 and day["open"] == 11, day["c"][:7])

ds = [C.clean_day({0: (100, 110, 90, 105)}), C.clean_day({0: (104, 120, 100, 118)}), C.clean_day({0: (116, 117, 101, 102)})]
lv = C.day_levels(ds)
pp = (120 + 100 + 118) / 3
check("TC-BB3-0003", "yesterday's pivots R1 = 2P − low and S1 = 2P − high; the usual day range is the mean of the sessions before; the gap is in day ranges",
      lv[0]["r1"] is None and near(lv[2]["r1"], 2 * pp - 100) and near(lv[2]["s1"], 2 * pp - 120)
      and near(lv[2]["atr"], (20 + 20) / 2) and near(lv[2]["gap"], (116 - 118) / 20) and near(lv[1]["atr"], 20), lv)

x = [1, 2, 3, 4, 5, 6]
w = C.wilder(x, 3)
ub, lb, ma = C.bollinger([1, 2, 3, 4], 4, 2)
sd = math.sqrt(sum((v - 2.5) ** 2 for v in [1, 2, 3, 4]) / 4)
r_up, r_dn = C.rsi([float(i) for i in range(30)], 14), C.rsi([float(-i) for i in range(30)], 14)
check("TC-BB3-0004", "Wilder's average starts with the plain mean; the Bollinger band uses the population SD; RSI is 100 in a straight rise, 0 in a straight fall",
      math.isnan(w[1]) and w[2] == 2 and near(w[3], (2 * 2 + 4) / 3) and near(ma[3], 2.5) and near(ub[3], 2.5 + 2 * sd) and near(lb[3], 2.5 - 2 * sd)
      and math.isnan(ub[2]) and near(r_up[-1], 100, 1e-6) and near(r_dn[-1], 0, 1e-6), (w, ub, r_up[-1], r_dn[-1]))

h = [100 + i for i in range(20)] + [119 - 3 * i for i in range(20)]
c_ = [v - 0.5 for v in h]
lo = [v - 1 for v in h]
st = C.supertrend(h, lo, c_, 3, 2.0)
check("TC-BB3-0005", "SuperTrend sits under a rise and moves above the price once it turns down",
      st[15] < c_[15] and st[-1] > c_[-1] and all(math.isnan(v) for v in st[:3]), (st[15], c_[15], st[-1], c_[-1]))

# one lane on hand-made indicators: two-minute candles, bar b ends at minute 2b + 1
NBARS = C.NB // 2
ind = {"c": [100.0] * NBARS, "ub": [101.0] * NBARS, "lb": [99.0] * NBARS, "rsi": [50.0] * NBARS, "st": [98.0] * NBARS}
for b in (10, 11):
    ind["c"][b], ind["rsi"][b] = 102.0, 75.0          # bar 10 closes above the band, RSI 75
ind["c"][14] = 97.0                                   # bar 14 closes under the SuperTrend: out
ind["c"][30], ind["rsi"][30] = 102.0, 75.0            # bar 30 (minute 61, 10:16): in the watch-only window, still a signal
ind["c"][100], ind["rsi"][100] = 102.0, 69.0          # RSI not above 70: nothing
P = C.merged(None)["calls"]
lvl = {"r1": 101.5, "s1": 98.5, "atr": 100.0, "pc": 100.0, "gap": 0.0}
sig = C.lane_day(ind, 0, NBARS, 2, "CE", lvl, P, C.mm("15:20"))
check("TC-BB3-0006", "a call: a candle closes above the band and R1 with RSI above 70; out at the first close under the SuperTrend, else at 15:20; the lane takes nothing new while a signal runs",
      sig == [{"sig": 21, "exit": 29}, {"sig": 61, "exit": 365}], sig)
low = dict(lvl, r1=103.0)
part = C.lane_day(ind, 0, 12, 2, "CE", lvl, P, C.mm("15:20"))
check("TC-BB3-0007", "no call while the close is under yesterday's R1; a signal still running has no exit yet (the live engine's view of the day so far)",
      C.lane_day(ind, 0, NBARS, 2, "CE", low, P, C.mm("15:20")) == [] and part == [{"sig": 21, "exit": None}], part)

cfg = C.merged(None)
check("TC-BB3-0008", "the watch-only window is after 10:00 up to 11:15; puts only on a day that opened at or under yesterday's close",
      not C.guarded(cfg, C.mm("10:00")) and C.guarded(cfg, C.mm("10:01")) and C.guarded(cfg, C.mm("11:15")) and not C.guarded(cfg, C.mm("11:16"))
      and C.put_day_ok(cfg, {"gap": 0.0}) and not C.put_day_ok(cfg, {"gap": 0.01}) and not C.put_day_ok(cfg, {"gap": None})
      and C.put_day_ok(C.nested({"put_gap_filter": False}), {"gap": 3.0}))

chain = {44000: (1210.0, 500), 44100: (1120.0, 500), 44200: (1010.0, 500), 44300: (905.0, 500), 44400: (790.0, 120),
         44500: (720.0, 900), 44600: (650.0, 900)}
pick = cfg["pick"]
k = C.pick_strike(45020.0, "CE", lambda K: chain.get(K), 800.0, pick)
kp = C.pick_strike(44980.0, "PE", lambda K: {46000: (1001.0, 500), 45900: (799.0, 500)}.get(K), 800.0, pick)
check("TC-BB3-0009", "the option: from 10 strikes in the money outward, the first that costs at most the ceiling and traded 300 units in the signal minute",
      k == (44500, -5) and kp == (45900, -9) and C.pick_strike(45020.0, "CE", lambda K: None, 800.0, pick) is None, (k, kp))

wd = C.clean_day({m: (100.0 + m * 0.2, 100.0 + m * 0.2, 100.0 + m * 0.2, 100.0 + m * 0.2) for m in range(306)}
                 | {m: (161.0, 161.0, 161.0, 161.0) for m in range(306, 375)})
wl = {"atr": 100.0, "pc": 99.0}
rise = C.clean_day({m: (100.0 + m * 0.2,) * 4 for m in range(375)})   # still rising in the last hour
check("TC-BB3-0010", "the weekend call: up 0.4 day ranges since the open at 15:20, at most 0.2 up in the last hour, a break of 2 days, the same contract",
      C.weekend_ok(cfg, wd, wl, 3, False) and not C.weekend_ok(cfg, wd, wl, 1, False) and not C.weekend_ok(cfg, wd, wl, 3, True)
      and not C.weekend_ok(cfg, wd, {"atr": 200.0, "pc": 99.0}, 3, False)
      and C.weekend_ok(cfg, rise, wl, 3, False) and not C.weekend_ok(cfg, rise, {"atr": 50.0, "pc": 99.0}, 3, False))

h1 = C.Hold(100.0, 0.15, None, plan_exit=50, eod=365)
h2 = C.Hold(100.0, 0.15, None, plan_exit=50, eod=365)
check("TC-BB3-0011", "the resting stop 15% under the buy fills at the stop, or at the open when the minute opened through it; else out at the planned exit",
      h1.step(10, (90.0, 91.0, 84.0, 88.0)) == ("stop", 85.0, 10) and h2.step(10, (80.0, 81.0, 79.0, 80.0)) == ("stop", 80.0, 10)
      and C.Hold(100.0, 0.15, None, 50, 365).step(50, (99.0, 99.0, 98.0, 99.0)) == ("time", None, 50)
      and C.Hold(100.0, 0.15, None, 50, 365).step(20, None) is None)

hs = C.Hold(100.0, 0.10, (0.2, 10), plan_exit=40, eod=365)
a = [hs.step(30, (110.0, 121.0, 109.0, 120.5)), hs.step(40, (118.0, 119.0, 117.0, 118.0)), hs.slow_bar(49, False), hs.slow_bar(59, True)]
hb = C.Hold(100.0, 0.10, (0.2, 10), plan_exit=40, eod=365)
check("TC-BB3-0012", "a put whose close reaches 20% over its buy skips its planned exit and sells the minute after a 10-minute candle closes above the SuperTrend",
      a == [None, None, None, ("slow", None, 60)] and hs.armed and hb.step(40, (101.0, 102.0, 100.0, 101.0)) == ("time", None, 40), a)

bk = C.Book(cfg)
bk.opened(1000)
fr = [bk.free(999), bk.free(1000)]
bk.closed("call", "d", -5.0)
bk.closed("call", "d", -1.0)
bk.closed("put", "d", -5.0)
bk.closed("put", "d", -5.0)
bk.closed("put", "d", -5.0)
check("TC-BB3-0013", "one trade at a time; no more calls after two losing calls that day, while puts and the weekend call go on",
      fr == [False, True] and not bk.allowed("call", "d") and bk.allowed("call", "e") and bk.allowed("put", "d") and bk.allowed("weekend", "d"))

ser = C.Series(2)
d1 = C.clean_day({m: (100.0 + m, 101.0 + m, 99.0 + m, 100.5 + m) for m in range(375)})
ser.add_day(d1)
ser.add_day(d1, upto_bar=9)
check("TC-BB3-0014", "two-minute candles: bar b is minutes 2b and 2b + 1 (high, low and the close of the second); a day can be added up to a bar",
      ser.start == [0, 187] and len(ser.c) == 197 and ser.h[0] == 102.0 and ser.l[0] == 99.0 and ser.c[0] == 101.5 and ser.c[186] == 100.5 + 373,
      (ser.start, len(ser.c), ser.h[0], ser.c[0]))

# ── BB3_DEEP_EXIT_20261226 ── (DEF-323) an exit price the history does not hold. A made-up minute: the index at 45,000, the future
# 150 above it, every option worth its Black-Scholes value on the FUTURE at 16% a year, strikes 44,000 to 46,000 stored.
from datetime import date                                                # noqa: E402

from app.backtest.bb3 import beacon_sim as SIM                           # noqa: E402

IDX, FUT, YRS = 45000.0, 45150.0, (20 + (375 - 100) / 375) / 365
true = lambda k, side: SIM._bs(FUT, k, YRS, .16, side == "CE")           # noqa: E731


def chain(strikes=range(44000, 46001, 100), sides=("CE", "PE"), traded=lambda k, side: True):
    opt = {(k, sd): {100: (true(k, sd),) * 4 + ((500 if traded(k, sd) else 0),)} for k in strikes for sd in sides}
    return SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": opt})


IX = [IDX] * 375
deep = [(k, sd, SIM.exit_px(chain(), IX, k, sd, 100)) for k, sd in ((47500, "PE"), (49000, "PE"), (42500, "CE"), (41000, "CE"))]
check("TC-BB3-0015", "a deep option without a stored price is worked out from the future: within Rs 1 of its true value, put and call; the old rule, from the index, was 100 or more off",
      all(how == "modelled" and abs(v - true(k, sd)) < 1 for k, sd, (v, how) in deep)
      and abs(max(0, 49000 - IDX) - true(49000, "PE")) > 100, [(k, sd, round(v, 2), round(true(k, sd), 2)) for k, sd, (v, how) in deep])

bad = chain(traded=lambda k, sd: k != 44900)
for sd, px in (("CE", 900.0), ("PE", 1.0)):                              # an old price nobody traded at: volume 0
    bad.opt[(44900, sd)] = {100: (px,) * 4 + (0,)}
odd = chain()
odd.opt[(45100, "CE")] = {100: (true(45100, "CE") + 400,) * 4 + (500,)}  # one wild print
check("TC-BB3-0016", "the future is the middle value of the strikes near the money: a candle nobody traded at does not count, one wild print does not move it, and two pairs are not enough",
      abs(SIM.future(bad, IDX, 100) - FUT) < .01 and abs(SIM.future(odd, IDX, 100) - FUT) < .01
      and SIM.future(chain(strikes=(45000, 45100)), IDX, 100) is None, (SIM.future(bad, IDX, 100), SIM.future(odd, IDX, 100)))

one = chain(sides=("PE",))
v0 = SIM.modelled(one, IX, 47500, "PE", 100)
none = SIM.modelled(chain(strikes=()), IX, 47500, "PE", 100)
real = SIM.exit_px(chain(strikes=range(44000, 47600, 100)), IX, 47500, "PE", 100)
check("TC-BB3-0017", "without calls to compare with, the study's rule is used, from the index; with no option at all the plain difference; a stored price is always taken as it is",
      2490 < v0 < 2700 and none == 2500 and real == (true(47500, "PE"), None), (v0, none, real))

# ── LIVE_FILL_20261229 ── one trade by hand: 47,000 put or call, minute by minute (open, high, low, close, units)
def one_opt(cells, side="CE", K=45000):
    return SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": {(K, side): cells}})


flat = {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(10, 60)}
go = lambda cells, live, mo=40, stop=.15: SIM.walk(one_opt(cells), IX, 45000, "CE", 11, mo, stop, None, None, 365, live=live)      # noqa: E731
dip = {**flat, 11: (100.0, 110.0, 84.0, 108.0, 500)}
check("TC-BB3-0172", "a stop touched in the buying minute sells at the stop in that minute, also when the minute closes above the buy; the older way buys at that minute's close and looks from the next minute on",
      go(dip, True) == (100.0, 85.0, 11, "stop", None, 11) and go(dip, False)[2:4] == (40, "time") and go(dip, False)[0] == 108.0, (go(dip, True), go(dip, False)))
gap = {m: v for m, v in flat.items() if m not in (11, 12)}
gap[13], gap[14] = (90.0, 95.0, 89.0, 94.0, 0), (91.0, 96.0, 90.0, 95.0, 500)
none5 = {m: v for m, v in flat.items() if m > 15}
check("TC-BB3-0173", "an option that did not trade in the next minute is bought at the open of the first one it traded in (a candle nobody traded at is none), up to five after the signal, and that is its buying minute; none, or not before the exit = no trade",
      go(gap, True)[0] == 91.0 and go(gap, True)[5] == 14 and go({m: v for m, v in flat.items() if m >= 15}, True)[5] == 15 and go(none5, True) is None and go(gap, True, mo=14) is None, go(gap, True))
stop_at_exit = {**flat, 40: (100.0, 101.0, 50.0, 60.0, 500)}
check("TC-BB3-0174", "a planned sale at the open of its minute comes before a stop met later in that minute; the older way meets the stop",
      go(stop_at_exit, True)[1:4] == (100.0, 40, "time") and go(stop_at_exit, False)[3] == "stop" and go({**flat, 40: None}, True)[1:5] == (100.0, 40, "time", "late"), go(stop_at_exit, True))

# a sale without a candle: the opens of the minute, nothing later. Every close of minute 100 and all of 101 and 102 are wild
wild = chain()
for k_, cs in wild.opt.items():
    cs[100] = (cs[100][0], 9999.0, 0.05, 9999.0, 500)
    cs[101] = cs[102] = (9999.0,) * 4 + (500,)
v_open = SIM._open_exit(wild, IX, 47500, "PE", 100)
few = SIM.Chain({"date": date(2024, 3, 7), "expiry": "2024-03-27", "opt": {(46000, "PE"): {99: (true(46000, "PE"),) * 4 + (500,), 101: (9999.0,) * 4 + (500,)}}})
v_few = SIM._open_exit(few, IX, 47500, "PE", 100)
check("TC-BB3-0175", "a sale price that has to be worked out uses the opens of its minute, else prices from before it: closes of that minute and later prices change nothing",
      v_open[1] == v_few[1] == "modelled" and abs(v_open[0] - true(47500, "PE")) < 1 and 2490 < v_few[0] < 2700, (v_open, v_few, true(47500, "PE")))

# whole days: which trade may follow which, and the weekend call
import app.engine.bb_v3.beacon_core as BC                                # noqa: E402
D1, D2 = date(2024, 3, 8), date(2024, 3, 11)
spot_ = {m: (45000.0 + m, 45001.0 + m, 44999.0 + m, 45000.5 + m) for m in range(375)}
day_ = lambda d, opt: {"date": d, "epoch": 0 if d == D1 else 3 * 86400, "spot": spot_, "expiry": "2024-03-27", "opt": opt}      # noqa: E731


def world(sigs, opt1, opt2=None, weekend=False, live=True):
    """The simulation with the signals given by hand: [(signal minute, exit candle's minute)] for calls of the first day."""
    keep_ = BC.lane_day, BC.weekend_ok, BC.pick_strike
    calls_ = iter([[{"sig": a, "exit": b} for a, b in sigs], []])
    BC.lane_day, BC.weekend_ok, BC.pick_strike = lambda *a, **k: next(calls_, []), lambda *a, **k: weekend, lambda *a, **k: (45000, 0)
    try:
        return SIM.run([day_(D1, opt1), day_(D2, opt2 or {})], {"puts": {"on": False}, "guard": {"on": False}}, slip=0.0, qty=1, live=live, start=D1, end=D1)
    finally:
        BC.lane_day, BC.weekend_ok, BC.pick_strike = keep_


mins = lambda r: [(t["entry_ts"] // 60 - 555, t["exit_ts"] // 60 % 1440 - 555, t["why"]) for t in r["trades"]]      # noqa: E731
C1 = {(45000, "CE"): {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(375)}}
hit = {(45000, "CE"): {**C1[(45000, "CE")], 50: (100.0, 100.0, 60.0, 70.0, 500)}}
check("TC-BB3-0176", "after a stop in minute 50 the signal acted on at the start of 50 is gone (the option was still held), the one acted on at 51 counts; after a planned sale at the open of 50 a buy in the same minute does",
      mins(world([(20, 200), (49, 90)], hit)) == [(21, 50, "stop")] and mins(world([(20, 200), (50, 90)], hit)) == [(21, 50, "stop"), (51, 91, "time")]
      and mins(world([(20, 49), (49, 90)], C1)) == [(21, 50, "time"), (50, 91, "time")], mins(world([(20, 200), (49, 90)], hit)))
N1 = {(45000, "CE"): {**C1[(45000, "CE")], 366: (120.0, 130.0, 110.0, 125.0, 500)}}
N2 = {(45000, "CE"): {4: (1.0, 1.0, 1.0, 1.0, 500), 5: (150.0, 170.0, 140.0, 160.0, 500)}}
w_ = lambda o2, live=True, o1=N1: world([], o1, o2, weekend=True, live=live)["trades"]      # noqa: E731
other = {(k, sd): {5: (true(k, sd),) * 4 + (500,)} for k in range(45100, 46500, 100) for sd in ("CE", "PE")}
late1 = {(45000, "CE"): {m: v for m, v in N1[(45000, "CE")].items() if m not in (366, 367)}}
got_ = [w_(N2)[0], w_(N2, live=False)[0], w_(N2, o1=late1)[0], w_(other)[0]]
check("TC-BB3-0177", "the weekend call is bought at the open of 15:21 (or of the first minute it trades in after it) and sold at the open of 09:20; the older way at both closes",
      [(t["raw_in"], t["raw_out"]) for t in got_[:3]] == [(120.0, 150.0), (125.0, 160.0), (100.0, 150.0)] and got_[2]["entry_ts"] // 60 - 555 == 368
      and (got_[0]["idx_in"], got_[0]["idx_out"]) == (45366.0, 45005.0), [(t["raw_in"], t["raw_out"]) for t in got_])
check("TC-BB3-0178", "a weekend call whose strike has left the stored history by the next session is sold at a worked-out price: live could not have known it; the older way left the trade out",
      got_[3]["fallback"] == "modelled" and 0 < got_[3]["raw_out"] < 1000 and w_(other, live=False) == [], got_[3])

print(f"{'FAILED ' + ' '.join(FAILS) if FAILS else 'all passed'}")
sys.exit(1 if FAILS else 0)
