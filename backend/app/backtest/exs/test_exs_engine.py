# backend/app/backtest/exs/test_exs_engine.py — fence EXS_BACKTEST_20261205
#
# EXS_V1 ("Exodus") pure engine, synthetic inputs only.
#   TC-EXS-0001  signal: close < open RED, close > open GREEN, equal FLAT, missing → None
#   TC-EXS-0002  modes A–E: which side each signal trades (FLAT only in the "always" modes)
#   TC-EXS-0003  ATM pick: nearest strike to spot, +offset OTM (CE up / PE down), −offset ITM
#   TC-EXS-0004  ATM pick off the end of the ladder → no pick
#   TC-EXS-0005  premium pick: highest premium ≤ cap; nothing ≤ cap → no pick
#   TC-EXS-0006  hedge by points: the nearest strike at least `width` further OTM, same side
#   TC-EXS-0007  hedge by premium: highest premium ≤ cap among strikes further OTM only
#   TC-EXS-0008  SL / TP levels on the SOLD leg's premium (IC2 sl_price / tp_price): points, % of premium,
#                0 = off, TP floored at 0.05 (EXS_IC2_SLTP_20261205; was the net spread)
#   TC-EXS-0009  walk: SL when the spread value reaches credit + SL; fills at those closes, minute end
#   TC-EXS-0010  walk: TP when the value falls to credit − TP
#   TC-EXS-0011  walk: a leg with no print carries its last close; nothing hit → no exit
#   TC-EXS-0012  walk: the value is held in 0..width (a stale hedge cannot fake an SL)
#   TC-EXS-0013  settle_pair: an exit pair outside 0..width is pulled back on the hedge leg
#   TC-EXS-0014  points_wing_strike: sold strike ± width, pushed outward onto the 50 grid (EXS_SYNTH_HEDGE_20261205)
#   TC-EXS-0015  scan_short (IC2 _eval_candle): SL on the HIGH / TP on the LOW, filled at the level; after the
#                entry session a candle opening beyond the level fills at its OPEN; SL + TP in one candle → SL,
#                ambiguous; nothing touched → None (EXS_IC2_SLTP_20261205)
# Run: cd backend && python3 app/backtest/exs/test_exs_engine.py
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = str(HERE.parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from app.backtest.exs.exs_engine import (   # noqa: E402
    MODES, signal_of, side_for, pick_atm, pick_premium, pick_hedge, short_levels, scan_short, walk, settle_pair,
    points_wing_strike,
)

FAILS: list = []
OK = [0]


def check(name, ok, note=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        OK[0] += 1
    else:
        FAILS.append(name)


CE = [(25000.0, "C25000", 150.0), (25050.0, "C25050", 120.0), (25100.0, "C25100", 100.0),
      (25150.0, "C25150", 80.0), (25200.0, "C25200", 60.0), (25300.0, "C25300", 30.0),
      (25400.0, "C25400", 15.0), (25450.0, "C25450", 12.0)]
PE = [(24600.0, "P24600", 15.0), (24800.0, "P24800", 50.0), (24900.0, "P24900", 100.0),
      (24950.0, "P24950", 120.0), (25000.0, "P25000", 150.0), (25050.0, "P25050", 190.0)]


def signal_tests():
    print("signal + mode")
    check("TC-EXS-0001 RED", signal_of(25100, 25000) == "RED")
    check("TC-EXS-0001 GREEN", signal_of(25000, 25100) == "GREEN")
    check("TC-EXS-0001 FLAT", signal_of(25000, 25000) == "FLAT")
    check("TC-EXS-0001 missing", signal_of(None, 25000) is None)
    want = {
        "red_ce": {"RED": "CE", "GREEN": None, "FLAT": None},
        "always_ce": {"RED": "CE", "GREEN": "CE", "FLAT": "CE"},
        "red_ce_green_pe": {"RED": "CE", "GREEN": "PE", "FLAT": None},
        "green_pe": {"RED": None, "GREEN": "PE", "FLAT": None},
        "always_pe": {"RED": "PE", "GREEN": "PE", "FLAT": "PE"},
    }
    got = {m: {s: side_for(m, s) for s in ("RED", "GREEN", "FLAT")} for m in MODES}
    check("TC-EXS-0002 modes A–E", got == want, got)
    check("TC-EXS-0002 no signal → no trade", side_for("always_ce", None) is None)


def pick_tests():
    print("strike picks")
    check("TC-EXS-0003 ATM CE", pick_atm(CE, 25010, "CE", 0)[0] == 25000)
    check("TC-EXS-0003 ATM+2 CE = 2 strikes up", pick_atm(CE, 25010, "CE", 2)[0] == 25100)
    check("TC-EXS-0003 ATM+2 PE = 2 strikes down", pick_atm(PE, 25010, "PE", 2)[0] == 24900)
    check("TC-EXS-0003 ATM−1 CE = ITM", pick_atm(CE, 25060, "CE", -1)[0] == 25000)
    check("TC-EXS-0003 ATM−1 PE = ITM", pick_atm(PE, 24990, "PE", -1)[0] == 25050)
    check("TC-EXS-0004 off the ladder", pick_atm(CE, 25010, "CE", 20) is None)
    check("TC-EXS-0004 no spot", pick_atm(CE, None, "CE", 0) is None)
    check("TC-EXS-0005 premium ≤ 90 → 80", pick_premium(CE, 90)[0] == 25150)
    check("TC-EXS-0005 premium ≤ 10 → none", pick_premium(CE, 10) is None)
    h = pick_hedge(CE, "CE", 25100, "points", 300, 0)
    check("TC-EXS-0006 CE +300 exact", h and h[0] == 25400, h)
    h = pick_hedge(CE, "CE", 25100, "points", 250, 0)
    check("TC-EXS-0006 CE ≥250 → nearest listed beyond (25400)", h and h[0] == 25400, h)
    h = pick_hedge(PE, "PE", 24900, "points", 300, 0)
    check("TC-EXS-0006 PE −300", h and h[0] == 24600, h)
    check("TC-EXS-0006 too wide → none", pick_hedge(CE, "CE", 25100, "points", 600, 0) is None)
    h = pick_hedge(CE, "CE", 25100, "premium", 0, 13)
    check("TC-EXS-0007 premium ≤ 13 further OTM", h and h[0] == 25450, h)
    h = pick_hedge(CE, "CE", 25300, "premium", 0, 200)
    check("TC-EXS-0007 never a nearer strike", h and h[0] > 25300, h)


def level_tests():
    print("levels (IC2, sold leg)")
    check("TC-EXS-0008 points", short_levels(100, 50, "pts", 30, "pts") == (150, 70))
    sl, tp = short_levels(80, 100, "pct", 50, "pct")
    check("TC-EXS-0008 pct of premium", abs(sl - 160) < 1e-9 and abs(tp - 40) < 1e-9, (sl, tp))
    check("TC-EXS-0008 off", short_levels(85, 0, "pts", 0, "pts") == (None, None))
    check("TC-EXS-0008 TP floored at 0.05", short_levels(20, 0, "pts", 30, "pts") == (None, 0.05))


def c(ts, close):
    return {"ts": ts, "close": close}


def walk_tests():
    print("walk")
    s = [c(0, 100), c(60, 120), c(120, 160), c(180, 90)]
    h = [c(0, 15), c(60, 18), c(120, 25), c(180, 10)]
    w = walk(s, h, 0, 600, 100, 15, 300, 135, None)
    check("TC-EXS-0009 SL at value 135", w["hit"] == "SL" and w["sell"] == 160 and w["hedge"] == 25
          and w["exit_ts"] == 180, w)
    w = walk([c(0, 100), c(60, 60), c(120, 40)], [c(0, 15), c(60, 8), c(120, 5)], 0, 600, 100, 15,
             300, None, 35)
    check("TC-EXS-0010 TP at value 35", w["hit"] == "TP" and w["exit_ts"] == 180
          and (w["sell"], w["hedge"]) == (40, 5), w)
    w = walk([c(60, 90), c(120, 80)], [], 0, 600, 100, 15, 300, 200, 10)
    check("TC-EXS-0011 dark hedge carries its last close", w["hit"] is None and w["hedge"] == 15
          and w["sell"] == 80 and w["hedge_ts"] is None and w["sell_ts"] == 120, w)
    w = walk([c(60, 400)], [c(0, 5)], 0, 600, 100, 15, 100, 101, None)
    check("TC-EXS-0012 value capped at width (100 < SL 101)", w["hit"] is None and w["worst"] == 100
          and w["clamped"] == 1, w)


def settle_tests():
    print("settle")
    check("TC-EXS-0013 inside → unchanged", settle_pair("CE", 25100, 25400, 120, 20) == (120, 20, False))
    check("TC-EXS-0013 wider than width → hedge pulled up",
          settle_pair("CE", 25100, 25400, 945.65, 470.65) == (945.65, 645.65, True))
    check("TC-EXS-0013 negative → hedge = sell", settle_pair("PE", 24900, 24600, 3, 5) == (3, 3, True))


def k(ts, o, h, lo, cl):
    return {"ts": ts, "open": o, "high": h, "low": lo, "close": cl}


def scan_tests():   # ── EXS_IC2_SLTP_20261205 ──
    print("scan_short (IC2)")
    cs = [k(0, 100, 105, 95, 100), k(60, 100, 130, 98, 110), k(120, 140, 150, 135, 140)]
    r = scan_short(cs, 0, 600, 120, None, 10_000)
    check("TC-EXS-0015 SL on the high, filled at the level", r == {"hit": "SL", "ts": 60, "fill": 120,
          "ambiguous": False, "gap": False}, r)
    r = scan_short([k(0, 100, 105, 95, 100), k(86_400, 140, 150, 135, 140)], 0, 10**6, 120, None, 86_400)
    check("TC-EXS-0015 next-session gap fills at the open", r and (r["hit"], r["fill"], r["gap"])
          == ("SL", 140, True), r)
    r = scan_short([k(0, 100, 105, 95, 100), k(60, 30, 35, 20, 25)], 0, 600, None, 50, 60)
    check("TC-EXS-0015 TP on the low; gap below the TP fills at the open", r and (r["hit"], r["fill"])
          == ("TP", 30), r)
    r = scan_short([k(0, 100, 130, 40, 100)], 0, 600, 120, 50, 10_000)
    check("TC-EXS-0015 both in one candle → SL, ambiguous", r and (r["hit"], r["fill"], r["ambiguous"])
          == ("SL", 120, True), r)
    check("TC-EXS-0015 untouched / off → None", scan_short(cs, 0, 600, 200, 10, 0) is None
          and scan_short(cs, 0, 600, None, None, 0) is None)
    check("TC-EXS-0015 window end excluded", scan_short(cs, 0, 60, 120, None, 0) is None)


def wing_tests():   # ── EXS_SYNTH_HEDGE_20261205 ──
    print("points wing strike")
    check("TC-EXS-0014 CE 25100 + 600 → 25700", points_wing_strike("CE", 25100, 600) == 25700)
    check("TC-EXS-0014 PE 24900 − 600 → 24300", points_wing_strike("PE", 24900, 600) == 24300)
    check("TC-EXS-0014 off-grid width pushed outward (CE 25100 + 320 → 25450, PE → 24550)",
          (points_wing_strike("CE", 25100, 320), points_wing_strike("PE", 24900, 320)) == (25450, 24550))


def main():
    signal_tests()
    pick_tests()
    level_tests()
    walk_tests()
    settle_tests()
    wing_tests()
    scan_tests()
    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        for f in FAILS:
            print("  FAILED:", f)
        sys.exit(1)


if __name__ == "__main__":
    os.environ.setdefault("SCALP_TEST_MODE", "1")
    main()
