# backend/app/backtest/exs/test_exs_runner.py — fence EXS_BACKTEST_20261205
#
# EXS_V1 ("Exodus") runner on a hand-built one-cycle corpus: signal day Tue
# 3 Feb 2026 (NIFTY 25100 → 25000 = RED), entry Wed 4 Feb, weekly 10 Feb.
# Every number below is worked out by hand.
#   TC-EXS-0020  RED + mode A: sells CE ATM+2 (25100 @100) + buys 25400 (@15) at the 09:17 close
#   TC-EXS-0021  held to the expiry session's exit time; a dark hedge closes at intrinsic (0.05)
#   TC-EXS-0022  two rows per spread: SELL + BUY, tags A·RED·S / A·RED·H, qty = lots × 65
#   TC-EXS-0023  gross P&L = hand value (credit 85 → 55.05 pts × 65)
#   ── EXS_IC2_SLTP_20261205 ── SL / TP are IC2's, on the SOLD leg's premium (entry 100)
#   TC-EXS-0024  SL 50 pts (150): Thu 11:00 opens at 160 after the entry session → gap fill at the open 160;
#                hedge sold at the next minute's open (Thu 11:01, 15, HEDGE_FLAT) → −60 pts
#   TC-EXS-0025  TP 50 pts (50): Wed 12:00 low 55 misses; Fri 10:00 opens at 40 → fill 40; hedge Fri 10:01
#                at 15 → +60 pts
#   TC-EXS-0026  RED + mode D (GREEN→PE): no trade, counted no_trade_by_mode
#   TC-EXS-0027  mode E: sells PE ATM+2 (24900) + buys 24600; hand P&L
#   TC-EXS-0028  premium selection: CE ≤ ₹90 → 25150 @80; hedge by premium ≤ ₹13 → 25450 @12
#   TC-EXS-0029  official open/close overrides the 1m corpus for the signal (GREEN → mode A idle)
#   TC-EXS-0030  a range that ends before the expiry closes the spread EOR at its last marks
#   TC-EXS-0031  summary counts spreads (1 trade, 2 legs); config defaults filled in
#   TC-EXS-0032  no option data in range → aborted with a reason; lots 0 → aborted
#   TC-EXS-0033  lot compounding sizes the spread (Backtest form: all strategies)
#   ── EXS_SYNTH_HEDGE_20261205 ── hedges as VET / TMA V2 / IC: real first, else model-priced
#   TC-EXS-0034  premium cap ₹5 (no real CE that cheap) → a modelled wing beyond the band: SYN- symbol,
#                strike past 25450 on the 50 grid, premium ≤ ₹5, row flagged synthetic / wing
#   TC-EXS-0035  the wing's entry premium = Black–Scholes at the IV implied off the cheapest real CE
#                (25450 @12) at 09:17, spot 25010, expiry Tue 10 Feb 15:30
#   TC-EXS-0036  the wing is marked off spot to the expiry exit (Tue 15:15 → 0.05); diag counts it and
#                hedge_synth_pnl_gross = the wing's P&L
#   TC-EXS-0037  hedge_synth_enabled off → no real hedge, no trade (skipped_no_hedge), as before
#   TC-EXS-0039  SL 20 % (120) on the entry session: Wed 12:00 high 140 → filled AT the level 120 (no gap
#                fill on the entry day); hedge Wed 12:01 at 15; −20 pts; the row carries SL 120
#   TC-EXS-0040  SL 20 % + TP 40 % (60): Wed 12:00 touches both (high 140, low 55) → SL, flagged ambiguous,
#                summary ambiguous_fills 1
#   TC-EXS-0041  a modelled wing after an SL is priced off spot at the next minute (HEDGE_FLAT, Wed 12:01)
#   ── EXS_ADD_LEG_20261206 ── optional additional leg; spot 25010 from Wed, one spike Thu 10:00 = 25300 (+290)
#   TC-EXS-0042  off by default: no add_ keys in the config or the diag, one spread
#   TC-EXS-0043  on, 250 pts against a sold CE: triggers on the Thu 10:00 close, sells ATM 25300 @30 at 10:01 with
#                a 100-pt hedge 25400 @15 (tags A·RED·ADD·S / ·H, main lots); diag add_triggered / add_entries
#   TC-EXS-0044  the additional spread exits at the expiry exit like the main one (Tue 15:15; dark hedge at
#                intrinsic 0.05) → −14.95 pts; summary counts 2 spreads
#   TC-EXS-0045  threshold: 300 pts or 1.2 % (300.1) not reached → add_not_triggered; 1 % (250.1) triggers
#   TC-EXS-0046  only while the main sold leg is open: main SL on Wed 12:00 → no additional leg
#   TC-EXS-0047  'against' follows the side: a sold PE (mode E) does not add when spot rises
#   TC-EXS-0048  the additional leg uses its own settings and counters: premium ≤ 20 → 25400; real-only hedge
#                100 pts away (25500 not stored) → add_skipped_no_hedge, main spread untouched
#   TC-EXS-0049  spot rows outside the session (Fri 09:05 pre-open, Sat 7 Feb 11:00) at 25400 (+390) never trigger:
#                a 350-pt move (above Thu's +290) leaves the add untriggered
#   ── EXS_HEDGE_OFF_20261206 ── hedge "off": the leg is sold naked
#   TC-EXS-0050  main hedge off (mode A): one SELL row 25100 @100, no BUY row; Tue 15:15 EXPIRY at 30 → +70 pts;
#                summary 1 spread, 1 leg; diag hedge_off 1, no hedge_real / hedge_synth
#   TC-EXS-0051  naked + SL 50 pts: Thu 11:00 gap fill at the open 160 → −60 pts; no HEDGE_FLAT row or count
#   TC-EXS-0052  naked ignores the hedge fields: hedge_width 0 does not abort; "OFF" is read as off,
#                an unknown hedge mode falls back to points
#   TC-EXS-0053  additional leg hedge off, main hedged: Thu 10:01 sells 25300 @30 naked (A·RED·ADD·S only),
#                Tue 15:15 at 30 → 0 pts; add_hedge_off 1; summary 2 spreads, 3 legs
#   TC-EXS-0038  points mode past the corpus (width 600) → modelled wing at exactly 25700; a real
#                300-point hedge stays real (hedge_real)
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
    (WED, "C25100"): (100, {(12, 0): (100, 140, 55, 100)}),   # one wide candle (EXS_IC2_SLTP_20261205)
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
DARK = {(TUE, "C25400")}
SPOT_SPIKE = {THU: {(10, 0): 25300}}    # +290 for one minute (EXS_ADD_LEG_20261206)          # the CE hedge prints nothing on expiry day


def build_corpus(path):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    rows = []

    def day_rows(d, sym, typ, strike, expiry, base, over, first=None):
        for mm in range(9 * 60 + 15, 15 * 60 + 30):
            cl = over.get((mm // 60, mm % 60), base)
            if first is not None and mm == 9 * 60 + 15:
                cl = first
            o, h, lo, cl = cl if isinstance(cl, tuple) else (cl, cl, cl, cl)
            rows.append((ds(d) + mm * 60, sym, "NIFTY", typ, strike, expiry, o, h, lo, cl))

    day_rows(TUE0, "NIFTY", "SPOT", None, None, 25000, {}, first=25100)      # RED: 25100 → 25000
    for d in (WED, THU, FRI, MON, TUE):
        day_rows(d, "NIFTY", "SPOT", None, None, 25010, SPOT_SPIKE.get(d, {}))
    day_rows(TUE0, "NIFTY26FEB03X25000CE", "CE", 25000, "2026-02-03", 10, {})   # last cycle's expiry
    for d in (WED, THU, FRI, MON, TUE):
        for typ, book in (("CE", CE), ("PE", PE)):
            for k, base in book.items():
                sym = f"{typ[0]}{k}"
                if (d, sym) in DARK:
                    continue
                b, over = PLAN.get((d, sym), (base, {}))
                day_rows(d, sym, typ, float(k), EXP, b, over)
    for t_ in (ts(FRI, 9, 5), ts(date(2026, 2, 7), 11, 0)):   # off-session spot rows (EXS_ADD_LEG_20261206)
        rows.append((t_, "NIFTY", "NIFTY", "SPOT", None, None, 25400, 25400, 25400, 25400))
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
from app.backtest.ic import ic_synth_wing as SW          # noqa: E402

OC.OFFICIAL_OC.pop("2026-02-03", None)        # the 1m corpus decides unless a test sets it
R.OFFICIAL_OC = OC.OFFICIAL_OC


def run(cfg, d0=TUE0, d1=TUE):
    return R.run_exs_backtest(db_path=DB, date_from=d0, date_to=d1, config_override=cfg)


def rows(r):
    s = [t for t in r["trades"] if t.direction == "SELL"]
    b = [t for t in r["trades"] if t.direction == "BUY"]
    return s, b


ADD = {"add_enabled": True, "add_move_val": 250, "add_move_mode": "pts", "add_strike_selection": "atm",
       "add_atm_offset": 0, "add_hedge_mode": "points", "add_hedge_width": 100}


def add_tests():   # ── EXS_ADD_LEG_20261206 ──
    print("additional leg")
    r = run({"mode": "red_ce"})
    check("TC-EXS-0042 off: no add_ keys, one spread", not any(k.startswith("add_") for k in r["config"])
          and not any(k.startswith("add_") for k in r["summary"]["diag_exs"]) and r["summary"]["total_trades"] == 1)
    r = run({"mode": "red_ce", **ADD})
    add = [t for t in r["trades"] if "·ADD·" in t.condition]
    s = [t for t in add if t.direction == "SELL"]
    b = [t for t in add if t.direction == "BUY"]
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0043 sells 25300 @30 + buys 25400 @15 at Thu 10:01", s and b and (s[0].strike, s[0].entry_price,
          s[0].entry_ts, b[0].strike, b[0].entry_price, b[0].entry_ts) == (25300, 30, ts(THU, 10, 1), 25400, 15,
          ts(THU, 10, 1)), add and [(t.strike, t.entry_price, t.entry_ts) for t in add])
    check("TC-EXS-0043 tags, main lots, counters", s and (s[0].condition, b[0].condition, s[0].qty) ==
          ("A·RED·ADD·S", "A·RED·ADD·H", 65) and (d.get("add_triggered"), d.get("add_entries"), d["entries"]) == (1, 1, 1), d)
    check("TC-EXS-0044 expiry exit Tue 15:15, −14.95 pts", s and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price,
          b[0].exit_price) == ("EXPIRY", ts(TUE, 15, 15), 30, 0.05) and abs((s[0].pnl + b[0].pnl) + 14.95 * 65) < 0.01,
          s and (s[0].exit_reason, s[0].exit_price, b[0].exit_price))
    check("TC-EXS-0044 summary counts 2 spreads", r["summary"]["total_trades"] == 2 and len(r["trades"]) == 4)
    for mv, mode, fired in ((300, "pts", False), (1.2, "pct", False), (1, "pct", True)):
        d = run({"mode": "red_ce", **ADD, "add_move_val": mv, "add_move_mode": mode})["summary"]["diag_exs"]
        check(f"TC-EXS-0045 {mv} {mode} → {'add' if fired else 'no add'}",
              (d.get("add_triggered", 0), d.get("add_not_triggered", 0)) == ((1, 0) if fired else (0, 1)), d)
    r = run({"mode": "red_ce", **ADD, "sl_val": 20, "sl_mode": "pct"})
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0046 main stopped out Wed 12:00 → no additional leg", d.get("add_not_triggered") == 1
          and not any("·ADD·" in t.condition for t in r["trades"]), d)
    d = run({"mode": "red_ce", **ADD, "add_move_val": 350})["summary"]["diag_exs"]
    check("TC-EXS-0049 pre-open / Saturday spot rows never trigger", (d.get("add_triggered", 0),
          d.get("add_not_triggered")) == (0, 1), d)
    r = run({"mode": "always_pe", **ADD})
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0047 sold PE + spot up → no add", d.get("add_not_triggered") == 1
          and not any("·ADD·" in t.condition for t in r["trades"]), d)
    r = run({"mode": "red_ce", **ADD, "add_strike_selection": "premium", "add_premium_max": 20,
             "add_hedge_synth_enabled": False})
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0048 own settings + prefixed counters, main untouched", (d.get("add_triggered"),
          d.get("add_skipped_no_hedge"), d.get("add_entries"), d["entries"], d["skipped_no_hedge"]) == (1, 1, None, 1, 0)
          and len(r["trades"]) == 2, d)


def hedge_off_tests():   # ── EXS_HEDGE_OFF_20261206 ──
    print("hedge off (naked)")
    r = run({"mode": "red_ce", "hedge_mode": "off"})
    s, b = rows(r)
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0050 one SELL row 25100 @100, no BUY row", len(s) == 1 and not b and (s[0].strike,
          s[0].entry_price, s[0].entry_ts, s[0].condition) == (25100, 100, ts(WED, 9, 18), "A·RED·S"),
          [(t.direction, t.strike) for t in r["trades"]])
    check("TC-EXS-0050 Tue 15:15 EXPIRY at 30 → +70 pts", s and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price)
          == ("EXPIRY", ts(TUE, 15, 15), 30) and abs(s[0].pnl - 70 * 65) < 0.01, s and (s[0].exit_price, s[0].pnl))
    check("TC-EXS-0050 summary 1 spread / 1 leg, diag hedge_off", (r["summary"]["total_trades"], r["summary"]["legs"],
          d.get("hedge_off"), d.get("hedge_real", 0), d.get("hedge_synth", 0), d["skipped_no_hedge"])
          == (1, 1, 1, 0, 0, 0) and r["config"]["hedge_mode"] == "off", (r["summary"]["legs"], d))
    r = run({"mode": "red_ce", "hedge_mode": "off", "sl_val": 50, "sl_mode": "pts"})
    s, b = rows(r)
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0051 naked SL gap fill Thu 11:00 at 160, −60 pts, no HEDGE_FLAT", len(s) == 1 and not b
          and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price) == ("SL", ts(THU, 11, 0), 160)
          and abs(s[0].pnl + 60 * 65) < 0.01 and d.get("hedge_flat_closes", 0) == 0, s and (s[0].exit_price, d))
    r = run({"mode": "red_ce", "hedge_mode": "OFF", "hedge_width": 0})
    check("TC-EXS-0052 width 0 + 'OFF' → runs naked", not r.get("aborted") and r["config"]["hedge_mode"] == "off"
          and len(r["trades"]) == 1, r.get("reason"))
    r = run({"mode": "red_ce", "hedge_mode": "weird"})
    check("TC-EXS-0052 unknown mode → points", r["config"]["hedge_mode"] == "points" and len(r["trades"]) == 2)
    r = run({"mode": "red_ce", **ADD, "add_hedge_mode": "off", "add_hedge_width": 0})
    add = [t for t in r["trades"] if "·ADD·" in t.condition]
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0053 add leg naked: one ADD·S row 25300 @30 Thu 10:01", [(t.condition, t.direction, t.strike,
          t.entry_price, t.entry_ts) for t in add] == [("A·RED·ADD·S", "SELL", 25300, 30, ts(THU, 10, 1))],
          [(t.condition, t.strike) for t in add])
    check("TC-EXS-0053 add exits Tue 15:15 at 30 (0 pts); main still hedged", add and (add[0].exit_ts,
          add[0].exit_price) == (ts(TUE, 15, 15), 30) and abs(add[0].pnl) < 0.01
          and (d.get("add_hedge_off"), d.get("hedge_off", 0), d["hedge_real"]) == (1, 0, 1), d)
    check("TC-EXS-0053 summary 2 spreads, 3 legs", (r["summary"]["total_trades"], r["summary"]["legs"],
          len(r["trades"])) == (2, 3, 3), r["summary"]["legs"])


def synth_tests():   # ── EXS_SYNTH_HEDGE_20261205 ──
    print("model-priced hedge")
    r = run({"mode": "red_ce", "hedge_mode": "premium", "hedge_premium_max": 5})
    s, b = rows(r)
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0034 one spread with a modelled wing", len(s) == 1 and len(b) == 1, d)
    if not (s and b):
        return
    s, b = s[0], b[0]
    check("TC-EXS-0034 SYN- symbol, strike past 25450 on the grid, premium ≤ 5, flagged",
          b.tradingsymbol.startswith("SYN-NIFTY-20260210-") and b.strike > 25450 and b.strike % 50 == 0
          and 0 < b.entry_price <= 5 and b.synthetic and b.synth_kind == "wing" and not s.synthetic,
          (b.tradingsymbol, b.strike, b.entry_price, b.synthetic))
    tau = SW.tau_years(ts(WED, 9, 18), ts(TUE, 15, 30))
    iv = SW.implied_vol(12, True, 25010, 25450, tau)
    want = SW.price_wing(True, 25010, b.strike, tau, iv)
    check("TC-EXS-0035 entry premium = BS at the anchored IV", iv and abs(b.entry_price - want) < 0.01
          and SW.price_wing(True, 25010, b.strike - 50, tau, iv) > 5, (b.entry_price, want))
    check("TC-EXS-0035 sold leg real (25100 @100), both legs in at 09:18",
          (s.strike, s.entry_price, s.entry_ts, b.entry_ts) == (25100, 100, ts(WED, 9, 18), ts(WED, 9, 18)))
    check("TC-EXS-0036 wing out at Tue 15:15 EXPIRY at 0.05", (b.exit_ts, b.exit_reason, b.exit_price)
          == (ts(TUE, 15, 15), "EXPIRY", 0.05), (b.exit_ts, b.exit_reason, b.exit_price))
    check("TC-EXS-0036 diag: 1 modelled, 0 real, no skip, model P&L share",
          (d["hedge_synth"], d["hedge_real"], d["skipped_no_hedge"]) == (1, 0, 0)
          and abs(d["hedge_synth_pnl_gross"] - b.pnl) < 0.01, d)
    r = run({"mode": "red_ce", "hedge_mode": "premium", "hedge_premium_max": 5, "sl_val": 20, "sl_mode": "pct"})
    s2, b2 = rows(r)
    if b2:
        tau2 = SW.tau_years(ts(WED, 12, 1), ts(TUE, 15, 30))
        want2 = SW.price_wing(True, 25010, b2[0].strike, tau2, iv)
    check("TC-EXS-0041 modelled wing after SL: HEDGE_FLAT Wed 12:01, priced off spot", b2 and (b2[0].exit_reason,
          b2[0].exit_ts) == ("HEDGE_FLAT", ts(WED, 12, 1)) and abs(b2[0].exit_price - want2) < 0.01
          and s2[0].exit_reason == "SL", b2 and (b2[0].exit_reason, b2[0].exit_price))
    r = run({"mode": "red_ce", "hedge_mode": "premium", "hedge_premium_max": 5, "hedge_synth_enabled": False})
    d = r["summary"]["diag_exs"]
    check("TC-EXS-0037 synth off → no trade, skipped_no_hedge", not r["trades"]
          and (d["skipped_no_hedge"], d["hedge_synth"]) == (1, 0), d)
    r = run({"mode": "red_ce", "hedge_width": 600})
    s, b = rows(r)
    check("TC-EXS-0038 width 600 → modelled 25700", b and (b[0].strike, b[0].synthetic,
          b[0].tradingsymbol) == (25700, True, "SYN-NIFTY-20260210-25700CE"), b and b[0].strike)
    d = run({"mode": "red_ce"})["summary"]["diag_exs"]
    check("TC-EXS-0038 width 300 stays real", (d["hedge_real"], d["hedge_synth"]) == (1, 0), d)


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

    print("SL / TP (IC2, sold leg)")
    r = run({"mode": "red_ce", "sl_val": 50, "sl_mode": "pts"})
    s, b = rows(r)
    check("TC-EXS-0024 SL gap fill Thu 11:00 at the open 160", s and (s[0].exit_reason, s[0].exit_ts,
          s[0].exit_price, s[0].sl) == ("SL", ts(THU, 11, 0), 160, 150), s and (s[0].exit_reason, s[0].exit_ts,
          s[0].exit_price, s[0].sl))
    check("TC-EXS-0024 hedge HEDGE_FLAT Thu 11:01 at 15", b and (b[0].exit_reason, b[0].exit_ts, b[0].exit_price)
          == ("HEDGE_FLAT", ts(THU, 11, 1), 15), b and (b[0].exit_reason, b[0].exit_ts, b[0].exit_price))
    check("TC-EXS-0024 −60 pts, 1 gap fill", s and abs((s[0].pnl + b[0].pnl) + 60 * 65) < 0.01
          and r["summary"]["diag_exs"]["gap_fills"] == 1, s and s[0].pnl + b[0].pnl)
    s, b = rows(run({"mode": "red_ce", "tp_val": 50, "tp_mode": "pts"}))
    check("TC-EXS-0025 TP Fri 10:00 at 40, hedge Fri 10:01 at 15", s and (s[0].exit_reason, s[0].exit_ts,
          s[0].exit_price, b[0].exit_ts, b[0].exit_price) == ("TP", ts(FRI, 10, 0), 40, ts(FRI, 10, 1), 15),
          s and (s[0].exit_reason, s[0].exit_ts, s[0].exit_price))
    check("TC-EXS-0025 +60 pts", s and abs((s[0].pnl + b[0].pnl) - 60 * 65) < 0.01)
    r = run({"mode": "red_ce", "sl_val": 20, "sl_mode": "pct"})
    s, b = rows(r)
    check("TC-EXS-0039 SL 20 % filled at the level 120, Wed 12:00, no gap", s and (s[0].exit_reason,
          s[0].exit_ts, s[0].exit_price, s[0].sl, s[0].ambiguous) == ("SL", ts(WED, 12, 0), 120, 120, False)
          and r["summary"]["diag_exs"]["gap_fills"] == 0, s and (s[0].exit_ts, s[0].exit_price))
    check("TC-EXS-0039 hedge Wed 12:01 at 15, −20 pts", b and (b[0].exit_ts, b[0].exit_price) ==
          (ts(WED, 12, 1), 15) and abs((s[0].pnl + b[0].pnl) + 20 * 65) < 0.01, b and b[0].exit_ts)
    r = run({"mode": "red_ce", "sl_val": 20, "sl_mode": "pct", "tp_val": 40, "tp_mode": "pct"})
    s, b = rows(r)
    check("TC-EXS-0040 SL + TP in one candle → SL at 120, ambiguous", s and (s[0].exit_reason, s[0].exit_price,
          s[0].ambiguous, s[0].tp) == ("SL", 120, True, 60) and r["summary"]["ambiguous_fills"] == 1
          and r["summary"]["diag_exs"]["ambiguous"] == 1, s and (s[0].exit_reason, s[0].ambiguous))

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

    synth_tests()
    add_tests()
    hedge_off_tests()
    print(f"\n{OK[0]} passed, {len(FAILS)} failed")
    if FAILS:
        for f in FAILS:
            print("  FAILED:", f)
        sys.exit(1)


if __name__ == "__main__":
    os.environ.setdefault("SCALP_TEST_MODE", "1")
    main()
