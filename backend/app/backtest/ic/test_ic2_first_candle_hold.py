# backend/app/backtest/ic/test_ic2_first_candle_hold.py — fence IC2_FIRST_CANDLE_HOLD_20261210
#
# DEF-149: IC_V2 backtest, first-candle rule as live. A leg CARRIED overnight
# takes no SL / TP / IV exit before next_open_time; it leaves at the OPEN of the
# next_open_time candle (NEXT_OPEN). Live cancels the carried legs' GTTs
# pre-market and holds them to the 09:16 morning close (ic_engine carry morning,
# ic_group_manager _carry_hold). Before this fix the backtest stopped them out
# on the 09:15 candle.
#   engine  TC-ICFC-0101  carried short: 09:15 candle trades through its SL →
#                         held, closes NEXT_OPEN at the 09:16 open
#           TC-ICFC-0102  carried ·ADJ buy: 09:15 candle reaches its TP → held,
#                         closes NEXT_OPEN at the 09:16 open
#           TC-ICFC-0103  carried short: 09:15 candle OPENS through its SL (gap) →
#                         no gap fill, closes NEXT_OPEN at the 09:16 open
#           TC-ICFC-0104  next_open_time 09:17: the 09:16 candle is held too;
#                         closes at the 09:17 open
#           TC-ICFC-0105  legs entered TODAY are not held: their SL fires on the
#                         candle that breaches it, before a later next_open_ts
#           TC-ICFC-0106  carried leg with no candle at/after next_open → its
#                         mark is the last held candle's close (NEXT_OPEN_DARK)
#           TC-ICFC-0107  ≡ ORIGINAL engine (.bak) when nothing touches a level
#                         before next_open, and on every entry-day / EOD scenario
#   runner  TC-ICFC-0108  no carried leg leaves on SL / TP before next_open_time;
#                         the ORIGINAL runner did (the corpus exercises it)
#           TC-ICFC-0109  rows ≡ ORIGINAL except days where the ORIGINAL closed a
#                         carried leg on SL / TP before next_open_time
#           TC-ICFC-0110  IC_V1 (EOD, nothing carried) ≡ ORIGINAL runner row-for-row
# Synthetic data only; never touches backtest.db.
# Run: cd backend && python3 app/backtest/ic/test_ic2_first_candle_hold.py
from __future__ import annotations

import atexit
import importlib.util
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = str(HERE.parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.environ.setdefault("SCALP_LOT_SIZE_OFFLINE", "1")

FENCE = "IC2_FIRST_CANDLE_HOLD_20261210"
FAILS: list = []
OK = [0]
IST = 5 * 3600 + 30 * 60


def check(name, ok, note=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        OK[0] += 1
    else:
        FAILS.append(name)


def _load(path: Path, name: str):
    from importlib.machinery import SourceFileLoader
    spec = importlib.util.spec_from_loader(name, SourceFileLoader(name, str(path)))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ════════════════════════════════════════════════════════════════════
# ENGINE
# ════════════════════════════════════════════════════════════════════
from app.backtest.ic.ic_v1_engine import simulate_session, norm_leg   # noqa: E402

D0 = 1_800_000_000 - (1_800_000_000 % 86400) - IST + 86400     # a day's 00:00 IST
M = lambda hh, mm: D0 + (hh * 60 + mm) * 60                    # noqa: E731
O915, O916, O917, O918 = M(9, 15), M(9, 16), M(9, 17), M(9, 18)


def C(ts, o, h=None, l=None, c=None):
    h = o if h is None else h
    l = o if l is None else l
    c = o if c is None else c
    return {"ts": ts, "open": o, "high": h, "low": l, "close": c}


SHORT = norm_leg({"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 1, "premium_max": 85,
                  "sl_val": 42, "sl_mode": "pct", "mtc_other_on_sl": True, "mtc_partner": "L2"})
ADJ = norm_leg({"id": "L2A", "action": "BUY", "opt_type": "PE", "lots": 1, "premium_max": 85,
                "sl_val": 30, "sl_mode": "pct", "tp_val": 100, "tp_mode": "pct"})


def carried(leg, entry, sl, tp, *, adjust=False):
    return {"leg": leg, "entry_price": entry, "sl": sl, "tp": tp, "mtc_applied": False,
            "last_close": entry, "last_ts": D0 - 86400 + 15 * 3600, "entry_ts": D0 - 86400 + 33 * 60 * 10,
            "symbol": "SYM_" + leg["id"], "strike": 1.0, "expiry": "x", "is_adjust": adjust,
            "adjust_of": ("L2" if adjust else None), "synthetic": False, "synth_kind": None, "watch_from": 0}


def carry_day(carry_in, cands, *, next_open=O916, mod=None):
    fn = (mod.simulate_session if mod else simulate_session)
    return fn([], {k: list(v) for k, v in cands.items()}, {k: "SYM_" + k for k in carry_in}, O918, None,
              exit_mode="NEXT_OPEN", carry_in={k: dict(v) for k, v in carry_in.items()},
              next_open_ts=next_open, is_carry_day=True)


def rows(r):
    return {t["leg"]: t for t in r["trades"]}


def engine_tests():
    print("── engine")
    sh = {"L1": carried(SHORT, 80.0, 113.6, None)}
    # 0101 carried short, 09:15 high through SL
    c1 = {"L1": [C(O915, 100, 120, 99, 105), C(O916, 104, 106, 90, 95), C(O917, 95)]}
    t = rows(carry_day(sh, c1))["L1"]
    check("TC-ICFC-0101 carried short held through the 09:15 SL touch; NEXT_OPEN at the 09:16 open",
          t["exit_reason"] == "NEXT_OPEN" and t["exit_ts"] == O916 and t["exit_price"] == 104, t)
    # 0102 carried ·ADJ buy, 09:15 reaches TP
    ad = {"L2A": carried(ADJ, 60.0, 42.0, 120.0, adjust=True)}
    c2 = {"L2A": [C(O915, 100, 125, 99, 118), C(O916, 110, 112, 100, 101)]}
    t = rows(carry_day(ad, c2))["L2A"]
    check("TC-ICFC-0102 carried ·ADJ buy: no TP before next_open; NEXT_OPEN at the 09:16 open",
          t["exit_reason"] == "NEXT_OPEN" and t["exit_ts"] == O916 and t["exit_price"] == 110, t)
    # 0103 gap open through SL
    c3 = {"L1": [C(O915, 130, 131, 125, 126), C(O916, 122, 123, 120, 121)]}
    r3 = carry_day(sh, c3)
    t = rows(r3)["L1"]
    check("TC-ICFC-0103 gap through SL at 09:15: no gap fill, NEXT_OPEN at the 09:16 open",
          t["exit_reason"] == "NEXT_OPEN" and t["exit_price"] == 122 and r3["flags"].get("gap_fills", 0) == 0, t)
    # 0104 next_open 09:17 → 09:16 candle held as well
    c4 = {"L1": [C(O915, 90), C(O916, 100, 130, 99, 125), C(O917, 112, 114, 108, 110)]}
    t = rows(carry_day(sh, c4, next_open=O917))["L1"]
    check("TC-ICFC-0104 next_open 09:17: 09:16 SL touch held; NEXT_OPEN at the 09:17 open",
          t["exit_reason"] == "NEXT_OPEN" and t["exit_ts"] == O917 and t["exit_price"] == 112, t)
    # 0105 entry-day legs are not held
    leg2 = norm_leg({"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 1, "premium_max": 85,
                     "sl_val": 42, "sl_mode": "pct", "mtc_other_on_sl": True, "mtc_partner": "L1"})
    E = M(9, 18)
    ce = {"L1": [C(M(9, 17), 80), C(E, 80, 120, 80, 115), C(M(9, 19), 115)],
          "L2": [C(M(9, 17), 80), C(E, 80), C(M(9, 19), 80)]}
    r5 = simulate_session([dict(SHORT), dict(leg2)], ce, {"L1": "A", "L2": "B"}, E, None,
                          exit_mode="NEXT_OPEN", next_open_ts=M(10, 0))
    t = rows(r5).get("L1", {})
    check("TC-ICFC-0105 entry-day short still stops out on its own candle (not held)",
          t.get("exit_reason") == "SL" and t.get("exit_ts") == E, t)
    # 0106 dark at next_open → last held close is the mark
    c6 = {"L1": [C(O915, 90, 130, 89, 101)]}
    t = rows(carry_day(sh, c6))["L1"]
    check("TC-ICFC-0106 no candle at/after next_open: NEXT_OPEN_DARK at the last held close (09:15)",
          t["exit_reason"] == "NEXT_OPEN_DARK" and t["exit_price"] == 101 and t["exit_ts"] == O915, t)
    # 0107 ≡ ORIGINAL when nothing touches a level before next_open, and entry days
    bak = HERE.parent / f"ic_v1_engine.py.bak-{FENCE}"
    if not bak.exists():
        print(f"  note: {bak.name} not found — ≡ ORIGINAL (engine) skipped (the apply script provides it)")
        return
    orig = _load(bak, "ic_v1_engine_orig_fc")
    quiet = {"L1": [C(O915, 90, 100, 85, 95), C(O916, 96, 98, 94, 97), C(O917, 97)]}
    same = carry_day(sh, quiet) == carry_day(sh, quiet, mod=orig)
    same &= (carry_day(ad, {"L2A": [C(O915, 70, 80, 65, 75), C(O916, 74)]})
             == carry_day(ad, {"L2A": [C(O915, 70, 80, 65, 75), C(O916, 74)]}, mod=orig))
    a = simulate_session([dict(SHORT), dict(leg2)], ce, {"L1": "A", "L2": "B"}, E, None,
                         exit_mode="NEXT_OPEN", next_open_ts=M(10, 0))
    b = orig.simulate_session([dict(SHORT), dict(leg2)], ce, {"L1": "A", "L2": "B"}, E, None,
                              exit_mode="NEXT_OPEN", next_open_ts=M(10, 0))
    same &= (a == b)
    a = simulate_session([dict(SHORT), dict(leg2)], ce, {"L1": "A", "L2": "B"}, E, M(15, 28))
    b = orig.simulate_session([dict(SHORT), dict(leg2)], ce, {"L1": "A", "L2": "B"}, E, M(15, 28))
    same &= (a == b)
    # and the ORIGINAL really did stop 0101 out at 09:15 (the defect)
    t0 = rows(carry_day(sh, c1, mod=orig))["L1"]
    check("TC-ICFC-0107 ≡ ORIGINAL engine when no level is touched before next_open, and on entry/EOD days",
          same and t0["exit_reason"] == "SL" and t0["exit_ts"] == O915, t0)


# ════════════════════════════════════════════════════════════════════
# RUNNER
# ════════════════════════════════════════════════════════════════════
def runner_tests():
    print("── runner")
    xn = _load(HERE.parent / "test_ic2_expiry_next.py", "ic_xn_helpers_fc")
    from app.utils.market_hours import is_trading_day
    import app.backtest.data.candle_source as _cs
    from app.backtest.ic.backtest_ic_runner import run_ic_backtest as NEW

    td = tempfile.mkdtemp()
    atexit.register(lambda: shutil.rmtree(td, ignore_errors=True))
    days, d = [], date(2026, 1, 12)
    while len(days) < 30:
        if is_trading_day(d):
            days.append(d)
        d += timedelta(days=1)
    dbp = os.path.join(td, "bt.db")
    xn.build_corpus(dbp, days, seed=53)
    # morning shock: every option's 09:15-09:20 candles swing ±35% intrabar,
    # so carried legs touch their levels before a late next_open_time
    conn = sqlite3.connect(dbp)
    for dd in days:
        lo = xn._ds(dd) + (9 * 60 + 15) * 60
        conn.execute("UPDATE backtest_candles_1m SET high = high * 1.35, low = low * 0.65 "
                     "WHERE instrument_type IN ('CE','PE') AND ts >= ? AND ts < ?", (lo, lo + 6 * 60))
    conn.commit()
    conn.close()
    _cs._backtest_db_path = lambda: Path(dbp)
    D0_, D1_ = days[1], days[-2]

    def run_(cfg, sid="IC_V2", fn=None):
        r = (fn or NEW)(db_path=dbp, strategy_id=sid, underlying="NIFTY", date_from=D0_, date_to=D1_,
                        config_override=cfg)
        assert not r.get("aborted"), r.get("reason")
        return r

    V2 = {"entry_time": "09:22", "exit_mode": "NEXT_OPEN", "next_open_time": "09:21",
          "expiry_exit_time": "15:28", "adjust_on_sl": True, "adjust_delay_s": 60, "adjust": xn.ADJ,
          "legs": xn.legs()}
    day = lambda ts: (datetime(1970, 1, 1) + timedelta(seconds=int(ts) + IST)).date()      # noqa: E731
    hm = lambda ts: (datetime(1970, 1, 1) + timedelta(seconds=int(ts) + IST)).strftime("%H:%M")   # noqa: E731
    early = lambda t: (day(t.exit_ts) != day(t.entry_ts) and hm(t.exit_ts) < "09:21"            # noqa: E731
                       and t.exit_reason in ("SL", "TP", "MTC_COST", "IV_SL"))

    new = run_(V2)
    check("TC-ICFC-0108 no carried leg leaves on SL/TP before next_open_time",
          not [t for t in new["trades"] if early(t)], [xn.key(t) for t in new["trades"] if early(t)][:3])
    bak = HERE.parent / f"backtest_ic_runner.py.bak-{FENCE}"
    ebak = HERE.parent / f"ic_v1_engine.py.bak-{FENCE}"
    if not (bak.exists() and ebak.exists()):
        print("  note: .bak files not found — ≡ ORIGINAL (runner) skipped (the apply script provides them)")
        return
    import app.backtest.ic.backtest_ic_runner as R
    orig_eng = _load(ebak, "ic_v1_engine_orig_fc2")
    saved = (R.simulate_session, R.simulate_day)
    R.simulate_session, R.simulate_day = orig_eng.simulate_session, orig_eng.simulate_day
    try:
        old = run_(V2)
        old_v1 = run_({k: v for k, v in V2.items() if k not in ("exit_mode", "adjust_on_sl", "adjust")}, sid="IC_V1")
    finally:
        R.simulate_session, R.simulate_day = saved
    hit = [t for t in old["trades"] if early(t)]
    check("TC-ICFC-0108 corpus exercises it: the ORIGINAL stopped carried legs before next_open", len(hit) >= 2, len(hit))
    bad_days = {day(t.entry_ts) for t in hit}
    # a held leg changes its own night and can block / shift the next entry: compare outside those
    later = {d_ + timedelta(days=k) for d_ in bad_days for k in range(0, 5)}
    keep = lambda r: sorted(xn.key(t) for t in r["trades"] if day(t.entry_ts) not in later)    # noqa: E731
    check("TC-ICFC-0109 rows ≡ ORIGINAL away from the held mornings", keep(new) == keep(old) and keep(new),
          (len(keep(new)), len(keep(old))))
    v1 = run_({k: v for k, v in V2.items() if k not in ("exit_mode", "adjust_on_sl", "adjust")}, sid="IC_V1")
    check("TC-ICFC-0110 IC_V1 (EOD) ≡ ORIGINAL runner row-for-row",
          sorted(xn.key(t) for t in v1["trades"]) == sorted(xn.key(t) for t in old_v1["trades"]) and v1["trades"])


def main():
    engine_tests()
    runner_tests()
    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        print("FAILED: " + ", ".join(FAILS))
        sys.exit(1)


if __name__ == "__main__":
    main()
