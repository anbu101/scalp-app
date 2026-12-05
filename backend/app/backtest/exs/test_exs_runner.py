# backend/app/backtest/exs/test_exs_runner.py — fence EXS_BACKTEST_20261205
#
# EXS_V1 ("Exodus") runner on a hand-built one-cycle corpus: signal day Tue
# 3 Feb 2026 (NIFTY 25100 → 25000 = RED), entry Wed 4 Feb, weekly 10 Feb.
# Every number below is worked out by hand.
#   TC-EXS-0020  RED + mode A: sells CE ATM+2 (25100 @100) + buys 25400 (@15) at the 09:17 close
#   TC-EXS-0021  held to the expiry session's exit time; a dark hedge closes at intrinsic (0.05)
#   TC-EXS-0022  two rows per spread: SELL + BUY, tags A·RED·S / A·RED·H, qty = lots × 65
#   TC-EXS-0023  gross P&L = hand value (credit 85 → 55.05 pts × 65)
#   TC-EXS-0024  SL 50 pts on the net spread → closed Thu 11:01 at 160 / 25 (−50 pts)
#   TC-EXS-0025  TP 50 pts → closed Fri 10:01 at 40 / 5 (+50 pts)
#   TC-EXS-0026  RED + mode D (GREEN→PE): no trade, counted no_trade_by_mode
#   TC-EXS-0027  mode E: sells PE ATM+2 (24900) + buys 24600; hand P&L
#   TC-EXS-0028  premium selection: CE ≤ ₹90 → 25150 @80; hedge by premium ≤ ₹13 → 25450 @12
#   TC-EXS-0029  official open/close overrides the 1m corpus for the signal (GREEN → mode A idle)
#   TC-EXS-0030  a range that ends before the expiry closes the spread EOR at its last marks
#   TC-EXS-0031  summary counts spreads (1 trade, 2 legs); config defaults filled in
#   TC-EXS-0032  no option data in range → aborted with a reason; lots 0 → aborted
#   TC-EXS-0033  lot compounding sizes the spread (Backtest form: all strategies)
# Synthetic data only; never touches backtest.db.
# Run: cd backend && python3 app/backtest/exs/test_exs_runner.py
from __future__ import annotations

import atexit
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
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
# base premium per strike (same every day unless PLAN says otherwise)
CE = {25000: 150, 25050: 120, 25100: 100, 25150: 80, 25200: 60, 25300: 30, 25400: 15, 25450: 12}
PE = {25000: 150, 24950: 120, 24900: 100, 24800: 50, 24600: 15}
# per (day, sym): (base close for the day, {(h, m): close})
PLAN = {
    (THU, "C25100"): (100, {(11, 0): 160}),
    (THU, "C25400"): (15, {(11, 0): 25}),
    (FRI, "C25100"): (100, {(10, 0): 40}),
    (FRI, "C25400"): (15, {(10, 0): 5}),
    (TUE, "C25100"): (30, {}),
    (TUE, "C25150"): (20, {}),
    (TUE, "C25450"): (1, {}),
    (TUE, "P24900"): (20, {}),
    (TUE, "P24600"): (2, {}),
}
DARK = {(TUE, "C25400")}          # the CE hedge prints nothing on expiry day


def build_corpus(path):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    rows = []

    def day_rows(d, sym, typ, strike, expiry, base, over, first=None):
        for mm in range(9 * 60 + 15, 15 * 60 + 30):
            cl = over.get((mm // 60, mm % 60), base)
            if first is not None and mm == 9 * 60 + 15:
                cl = first
            rows.append((ds(d) + mm * 60, sym, "NIFTY", typ, strike, expiry, cl, cl, cl, cl))

    day_rows(TUE0, "NIFTY", "SPOT", None, None, 25000, {}, first=25100)      # RED: 25100 → 25000
    for d in (WED, THU, FRI, MON, TUE):
        day_rows(d, "NIFTY", "SPOT", None, None, 25010, {})
    day_rows(TUE0, "NIFTY26FEB03X25000CE", "CE", 25000, "2026-02-03", 10, {})   # last cycle's expiry
    for d in (WED, THU, FRI, MON, TUE):
        for typ, book in (("CE", CE), ("PE", PE)):
            for k, base in book.items():
                sym = f"{typ[0]}{k}"
                if (d, sym) in DARK:
                    continue
                b, over = PLAN.get((d, sym), (base, {}))
                day_rows(d, sym, typ, float(k), EXP, b, over)
    c.executemany("INSERT INTO backtest_candles_1m(ts,tradingsymbol,underlying,instrument_type,strike,expiry,"
                  "open,high,low,close) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()


TMP = tempfile.mkdtemp(prefix="exs_test_")
atexit.register(shutil.rmtree, TMP, True)
DB = os.path.join(TMP, "bt.db")
build_corpus(DB)

from app.backtest.exs import backtest_exs_runner as R   # noqa: E402
from app.backtest.exs import exs_daily_ohlc as OC        # noqa: E402

OC.OFFICIAL_OC.pop("2026-02-03", None)        # the 1m corpus decides unless a test sets it
R.OFFICIAL_OC = OC.OFFICIAL_OC


def run(cfg, d0=TUE0, d1=TUE):
    return R.run_exs_backtest(db_path=DB, date_from=d0, date_to=d1, config_override=cfg)


def rows(r):
    s = [t for t in r["trades"] if t.direction == "SELL"]
    b = [t for t in r["trades"] if t.direction == "BUY"]
    return s, b


def main():
    print("mode A, held to expiry")
    r = run({"mode": "red_ce"})
    s, b = rows(r)
    check("TC-EXS-0020 one CE spread", len(s) == 1 and len(b) == 1, len(r["trades"]))
    if s and b:
        s, b = s[0], b[0]
        check("TC-EXS-0020 sold 25100 @100, bought 25400 @15",
              (s.strike, s.entry_price, b.strike, b.entry_price) == (25100, 100, 25400, 15),
              (s.strike, s.entry_price, b.strike, b.entry_price))
        check("TC-EXS-0020 entry at 09:18 Wed", s.entry_ts == ts(WED, 9, 18) and b.entry_ts == ts(WED, 9, 18))
        check("TC-EXS-0021 exit Tue 15:15 EXPIRY, sell at 30, dark hedge at 0.05",
              (s.exit_ts, s.exit_reason, s.exit_price, b.exit_price) == (ts(TUE, 15, 15), "EXPIRY", 30, 0.05),
              (s.exit_ts, s.exit_reason, s.exit_price, b.exit_price))
        check("TC-EXS-0022 tags + qty", (s.condition, b.condition, s.qty, b.qty, s.instrument_type)
              == ("A·RED·S", "A·RED·H", 65, 65, "CE"), (s.condition, b.condition, s.qty))
        check("TC-EXS-0023 gross = 55.05 × 65", abs((s.pnl + b.pnl) - 55.05 * 65) < 0.01, s.pnl + b.pnl)
        check("TC-EXS-0023 net = gross − charges", abs((s.net_pnl + b.net_pnl)
              - (s.pnl + b.pnl - s.charges - b.charges)) < 0.02)
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0021 diag: 1 entry, 1 expiry exit, 1 dark mark",
          (d["entries"], d["expiry_exits"], d["dark_marks"], d["signal_red"]) == (1, 1, 1, 1), d)
    check("TC-EXS-0031 summary counts spreads", r["summary"]["total_trades"] == 1
          and r["summary"]["legs"] == 2, r["summary"])
    cfg = r["config"]
    check("TC-EXS-0031 defaults", (cfg["entry_time"], cfg["exit_time"], cfg["strike_selection"],
          cfg["atm_offset"], cfg["hedge_mode"], cfg["hedge_width"], cfg["lots"], cfg["lot_size"],
          cfg["sl_val"], cfg["tp_val"]) == ("09:18", "15:15", "atm", 2, "points", 300.0, 1, 65, 0.0, 0.0), cfg)

    print("SL / TP")
    s, b = rows(run({"mode": "red_ce", "sl_val": 50}))
    check("TC-EXS-0024 SL Thu 11:01 at 160 / 25", s and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price,
          b[0].exit_price) == ("SL", ts(THU, 11, 1), 160, 25), s and (s[0].exit_reason, s[0].exit_ts))
    check("TC-EXS-0024 −50 pts", s and abs((s[0].pnl + b[0].pnl) + 50 * 65) < 0.01)
    s, b = rows(run({"mode": "red_ce", "tp_val": 50}))
    check("TC-EXS-0025 TP Fri 10:01 at 40 / 5", s and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price,
          b[0].exit_price) == ("TP", ts(FRI, 10, 1), 40, 5), s and (s[0].exit_reason, s[0].exit_ts))
    check("TC-EXS-0025 +50 pts", s and abs((s[0].pnl + b[0].pnl) - 50 * 65) < 0.01)

    print("other modes")
    r = run({"mode": "green_pe"})
    check("TC-EXS-0026 RED + mode D → nothing", not r["trades"]
          and r["summary"]["diag_exs"]["no_trade_by_mode"] == 1, r["summary"]["diag_exs"])
    s, b = rows(run({"mode": "always_pe"}))
    check("TC-EXS-0027 PE 24900 / 24600", s and (s[0].instrument_type, s[0].strike, b[0].strike)
          == ("PE", 24900, 24600), s and (s[0].strike, b[0].strike))
    check("TC-EXS-0027 P&L (100−20) − (15−2) = 67 pts", s and abs((s[0].pnl + b[0].pnl) - 67 * 65) < 0.01)
    s, b = rows(run({"mode": "red_ce", "strike_selection": "premium", "premium_max": 90,
                     "hedge_mode": "premium", "hedge_premium_max": 13}))
    check("TC-EXS-0028 premium picks 25150 @80 / 25450 @12", s and (s[0].strike, s[0].entry_price,
          b[0].strike, b[0].entry_price) == (25150, 80, 25450, 12), s and (s[0].strike, b[0].strike))

    print("signal source, range end, aborts")
    OC.OFFICIAL_OC["2026-02-03"] = (25000.0, 25100.0)         # officially GREEN
    r = run({"mode": "red_ce"})
    check("TC-EXS-0029 official GREEN → mode A idle", not r["trades"]
          and r["summary"]["diag_exs"]["signal_green"] == 1, r["summary"]["diag_exs"])
    r = run({"mode": "red_ce", "signal_source": "1m"})
    check("TC-EXS-0029 signal_source 1m still RED", len(r["trades"]) == 2)
    OC.OFFICIAL_OC.pop("2026-02-03", None)
    s, b = rows(run({"mode": "red_ce"}, d1=FRI))
    check("TC-EXS-0030 range ends Fri → EOR at Fri's last marks", s and (s[0].exit_reason, s[0].exit_price,
          b[0].exit_price) == ("EOR", 100, 15), s and (s[0].exit_reason, s[0].exit_price))
    r = run({"mode": "red_ce"}, d0=date(2025, 1, 1), d1=date(2025, 1, 31))
    check("TC-EXS-0032 no data → aborted", r.get("aborted") and "no NIFTY option data" in r["reason"], r.get("reason"))
    r = run({"mode": "red_ce", "lots": 0})
    check("TC-EXS-0032 lots 0 → aborted", r.get("aborted") and not r["trades"], r.get("reason"))
    s, b = rows(run({"mode": "red_ce", "lots": 2}))
    check("TC-EXS-0033 lots 2, no compounding → qty 130 both legs",
          s and (s[0].qty, b[0].qty) == (130, 130), s and s[0].qty)
    s, b = rows(run({"mode": "red_ce", "lots": 2, "lot_comp_step_months": 1, "lot_comp_add_lots": 1,
                     "lot_comp_anchor": "2025-12-01"}))
    check("TC-EXS-0033 +1 lot a month from 1 Dec → 4 lots on 4 Feb (qty 260, both legs)",
          s and (s[0].qty, b[0].qty) == (260, 260), s and (s[0].qty, b[0].qty))

    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        for f in FAILS:
            print("  FAILED:", f)
        sys.exit(1)


if __name__ == "__main__":
    os.environ.setdefault("SCALP_TEST_MODE", "1")
    main()
