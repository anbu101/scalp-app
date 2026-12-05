# backend/app/backtest/ic3/test_ic3_runner.py — fence IC3_BACKTEST_20261205
#
# IC_V3 ("Ionic") runner on a hand-built one-cycle corpus (expiry Tue 3 Feb →
# Tue 10 Feb 2026). Every row below is computed by hand.
#   TC-IC3-0020  Wed/Thu/Fri each sell one CE + one PE (D1·, D2·, D3· tags); Mon and
#                the expiry Tuesday sell nothing
#   TC-IC3-0021  strikes = highest premium ≤ ₹85 at the 09:17 close, per day
#   TC-IC3-0022  Wed CE in loss at 15:14 (80 → 90) → closed EOD_LOSS the same day
#   TC-IC3-0023  Wed PE carried, gaps through its 120% SL at Thu 09:15 → SL at the open (160)
#   TC-IC3-0024  Thu PE survives the check (84 = entry) then hits SL at 15:20 (184.80)
#   TC-IC3-0025  Thu CE carried through Fri (in profit), closed Mon in loss (85 → 90)
#   TC-IC3-0026  Fri CE on the SAME strike as Thu's: judged on its own entry (70 → 75 closed
#                while Thu's 85 carries)
#   TC-IC3-0027  expiry day: the last leg has no candle → closed at intrinsic off spot (0.05)
#   TC-IC3-0028  qty = lots × 65; gross P&L per leg matches hand values; nothing left open
#   TC-IC3-0029  diag counts match the rows
#   TC-IC3-0030  a range starting mid-cycle (Thu) counts the cycle from the corpus: Thu = D2
#   TC-IC3-0031  config defaults: 09:18 / 15:15 / 3 days / ₹85 / 24 lots / SL 120%
#   TC-IC3-0032  no option data in range → aborted with a reason, nothing booked
#   TC-IC3-0033  lot compounding sizes NEW entries (Backtest form: all strategies)
# Synthetic data only; never touches backtest.db.
# Run: cd backend && python3 app/backtest/ic3/test_ic3_runner.py
from __future__ import annotations

import atexit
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

FAILS: list = []
OK = [0]
IST = 5 * 3600 + 30 * 60


def check(name, ok, note=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        OK[0] += 1
    else:
        FAILS.append(name)


def ds(d):
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


def ts(d, h, m):
    return ds(d) + (h * 60 + m) * 60


SCHEMA = """
CREATE TABLE backtest_candles_1m (
  ts INTEGER, tradingsymbol TEXT, underlying TEXT, instrument_type TEXT,
  strike REAL, expiry TEXT, open REAL, high REAL, low REAL, close REAL,
  volume INTEGER DEFAULT 0, oi INTEGER DEFAULT 0
);
CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol, ts);
CREATE INDEX i2 ON backtest_candles_1m(underlying, instrument_type, ts);
CREATE INDEX i3 ON backtest_candles_1m(underlying, expiry, ts);
"""
EXP = "2026-02-10"
TUE0, WED, THU, FRI, MON, TUE = (date(2026, 2, 3), date(2026, 2, 4), date(2026, 2, 5),
                                 date(2026, 2, 6), date(2026, 2, 9), date(2026, 2, 10))
SYM = {k: f"NIFTY26FEB{k}" for k in ("25400CE", "25500CE", "25600CE", "24400PE", "24500PE", "24600PE")}

# per day: {strike key: (base price, {(h, m): (o, h, l, c)})}; a key absent = no candles
PLAN = {
    WED: {"25400CE": (120, {}), "25500CE": (80, {(15, 14): (80, 92, 80, 90)}), "25600CE": (50, {}),
          "24600PE": (110, {}), "24500PE": (70, {(15, 14): (70, 70, 60, 60)}), "24400PE": (40, {})},
    THU: {"25400CE": (130, {}), "25500CE": (85, {(15, 14): (85, 85, 80, 80)}), "25600CE": (50, {}),
          "24600PE": (84, {(15, 20): (84, 190, 84, 150)}), "24500PE": (150, {(9, 15): (160, 165, 155, 160)}),
          "24400PE": (30, {})},
    FRI: {"25400CE": (100, {}), "25500CE": (70, {(15, 14): (70, 75, 70, 75)}), "25600CE": (40, {}),
          "24600PE": (100, {}), "24500PE": (120, {}), "24400PE": (60, {(15, 14): (60, 60, 50, 50)})},
    MON: {"25400CE": (110, {}), "25500CE": (80, {(15, 14): (80, 90, 80, 90)}), "25600CE": (45, {}),
          "24600PE": (90, {}), "24500PE": (100, {}), "24400PE": (40, {})},
    TUE: {"25400CE": (60, {}), "25500CE": (30, {}), "25600CE": (5, {}),
          "24600PE": (50, {}), "24500PE": (20, {})},          # 24400PE dark on expiry day
}


def build_corpus(path):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    rows = []

    def day_rows(d, sym, typ, strike, expiry, base, over):
        for mm in range(9 * 60 + 15, 15 * 60 + 30):
            o = h = l_ = cl = base
            if (mm // 60, mm % 60) in over:
                o, h, l_, cl = over[(mm // 60, mm % 60)]
            rows.append((ds(d) + mm * 60, sym, "NIFTY", typ, strike, expiry, o, h, l_, cl))

    for d in (TUE0, WED, THU, FRI, MON, TUE):
        day_rows(d, "NIFTY", "SPOT", None, None, 25000, {})
    day_rows(TUE0, "NIFTY26FEB03X25000CE", "CE", 25000, "2026-02-03", 10, {})   # last cycle's expiry day
    for d, plan in PLAN.items():
        for k, (base, over) in plan.items():
            day_rows(d, SYM[k], k[-2:], float(k[:-2]), EXP, base, over)
    c.executemany("INSERT INTO backtest_candles_1m(ts,tradingsymbol,underlying,instrument_type,strike,expiry,"
                  "open,high,low,close) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()


def main():
    from app.utils.market_hours import is_trading_day
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    assert all(is_trading_day(d) for d in (TUE0, WED, THU, FRI, MON, TUE)), "fixture week has a holiday"
    assert expected_expiry_for_day(WED).isoformat() == EXP and expected_expiry_for_day(TUE0) == TUE0
    import app.backtest.data.candle_source as _cs
    from app.backtest.ic3.backtest_ic3_runner import run_ic3_backtest, merge_cfg

    td = tempfile.mkdtemp()
    atexit.register(lambda: shutil.rmtree(td, ignore_errors=True))
    dbp = os.path.join(td, "bt.db")
    build_corpus(dbp)
    _cs._backtest_db_path = lambda: Path(dbp)

    print("── one cycle, Wed → expiry Tue")
    r = run_ic3_backtest(db_path=dbp, underlying="NIFTY", date_from=WED, date_to=TUE, config_override={})
    check("run completes", not r.get("aborted") and r.get("run_id"), r.get("reason"))
    T = {t.condition: t for t in r["trades"]}
    check("TC-IC3-0020 six legs, tags D1/D2/D3 × L1/L2",
          sorted(T) == ["D1·L1", "D1·L2", "D2·L1", "D2·L2", "D3·L1", "D3·L2"], sorted(T))
    entry_days = {(datetime(1970, 1, 1) + timedelta(seconds=t.entry_ts + IST)).date() for t in r["trades"]}
    check("TC-IC3-0020 entries only Wed/Thu/Fri at 09:18",
          entry_days == {WED, THU, FRI} and all(
              (t.entry_ts + IST) % 86400 == (9 * 60 + 18) * 60 for t in r["trades"]), entry_days)
    pick = {k: (t.tradingsymbol, t.entry_price) for k, t in T.items()}
    check("TC-IC3-0021 strikes: highest ≤ ₹85 each day",
          pick == {"D1·L1": (SYM["25500CE"], 80), "D1·L2": (SYM["24500PE"], 70),
                   "D2·L1": (SYM["25500CE"], 85), "D2·L2": (SYM["24600PE"], 84),
                   "D3·L1": (SYM["25500CE"], 70), "D3·L2": (SYM["24400PE"], 60)}, pick)

    def ex(k):
        t = T.get(k)
        return (t.exit_reason, t.exit_price, t.exit_ts) if t else None

    check("TC-IC3-0022 Wed CE in loss → EOD_LOSS 90 at Wed 15:15",
          ex("D1·L1") == ("EOD_LOSS", 90, ts(WED, 15, 15)), ex("D1·L1"))
    check("TC-IC3-0023 Wed PE carried, gap through SL 154 → SL at Thu 09:15 open 160",
          ex("D1·L2") == ("SL", 160, ts(THU, 9, 15)), ex("D1·L2"))
    check("TC-IC3-0024 Thu PE survives the check, SL 184.80 at Thu 15:20",
          ex("D2·L2") == ("SL", 184.8, ts(THU, 15, 20)), ex("D2·L2"))
    check("TC-IC3-0025 Thu CE carried Fri (75 < 85), closed Mon 90 > 85",
          ex("D2·L1") == ("EOD_LOSS", 90, ts(MON, 15, 15)), ex("D2·L1"))
    check("TC-IC3-0026 Fri CE same strike, own entry 70 → closed Fri at 75",
          ex("D3·L1") == ("EOD_LOSS", 75, ts(FRI, 15, 15)), ex("D3·L1"))
    check("TC-IC3-0027 expiry day, PE has no candle → intrinsic off spot 0.05 (EXPIRY)",
          ex("D3·L2") == ("EXPIRY", 0.05, ts(TUE, 15, 15)), ex("D3·L2"))

    hand = {"D1·L1": -10 * 1560, "D1·L2": -90 * 1560, "D2·L1": -5 * 1560,
            "D2·L2": round(-100.8 * 1560, 2), "D3·L1": -5 * 1560, "D3·L2": round(59.95 * 1560, 2)}
    got = {k: t.pnl for k, t in T.items()}
    check("TC-IC3-0028 qty 24 × 65 = 1560 on every leg", all(t.qty == 1560 for t in T.values()))
    check("TC-IC3-0028 gross P&L per leg = hand values",
          all(abs(got[k] - v) < 0.02 for k, v in hand.items()), (got, hand))
    check("TC-IC3-0028 nothing left open (no EOR rows)", all(t.exit_reason != "EOR" for t in T.values()))
    s = r["summary"]
    check("TC-IC3-0028 net = gross − charges", abs(s["net_pnl"] - (s["gross_pnl"] - s["total_charges"])) < 0.05, s)

    dg = s.get("diag_ic3", {})
    want = {"entry_sessions": 3, "cycles_entered": 1, "legs_entered": 6, "sl_exits": 2, "gap_fills": 1,
            "late_sl_exits": 1, "loss_closes": 3, "expiry_closes": 1, "dark_marks": 1, "eor_closes": 0,
            "entries_skipped_no_strike": 0, "entries_skipped_uncovered": 0}
    check("TC-IC3-0029 diag matches the rows", all(dg.get(k) == v for k, v in want.items()),
          {k: dg.get(k) for k in want})

    print("── range starting mid-cycle")
    r2 = run_ic3_backtest(db_path=dbp, underlying="NIFTY", date_from=THU, date_to=TUE, config_override={})
    tags = sorted(t.condition for t in r2["trades"])
    check("TC-IC3-0030 Thu start: tags D2/D3 only (Thu is cycle day 2)",
          tags == ["D2·L1", "D2·L2", "D3·L1", "D3·L2"], tags)

    print("── config")
    m = merge_cfg({})
    check("TC-IC3-0031 defaults",
          (m["entry_time"], m["check_time"], m["expiry_exit_time"], m["entry_days"], m["lot_size"]) ==
          ("09:18", "15:15", "15:15", 3, 65)
          and [(l["opt_type"], l["premium_max"], l["lots"], l["sl_val"], l["sl_mode"]) for l in m["legs"]] ==
          [("CE", 85, 24, 120, "pct"), ("PE", 85, 24, 120, "pct")], m)
    r3 = run_ic3_backtest(db_path=dbp, underlying="NIFTY", date_from=date(2025, 6, 2),
                          date_to=date(2025, 6, 6), config_override={})
    check("TC-IC3-0032 no data → aborted, nothing booked",
          r3.get("aborted") and not r3.get("run_id") and not r3["trades"] and r3.get("reason"), r3.get("reason"))

    print("── lot compounding")
    r4 = run_ic3_backtest(db_path=dbp, underlying="NIFTY", date_from=WED, date_to=TUE,
                          config_override={"lot_comp_step_months": 1, "lot_comp_add_lots": 6,
                                           "lot_comp_anchor": "2025-12-01"})
    q = sorted({t.qty for t in r4["trades"]})
    check("TC-IC3-0033 compounding (2 tiers × 6 lots) sizes new entries 36 lots = 2340",
          q == [36 * 65] and len(r4["trades"]) == 6, q)

    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        for f in FAILS:
            print("  FAILED:", f)
        sys.exit(1)


if __name__ == "__main__":
    os.environ.setdefault("SCALP_TEST_MODE", "1")
    main()
