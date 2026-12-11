# backend/app/backtest/tma/test_tma2_trend_rules_bt.py
# ── TMA2_TREND_RULES_20261211 ── (TD-188) the Timberwolf backtest's optional
# trend rules: W weak-open put skip, XH hold past the crossover while in
# profit, E strikes further out on expiry day — the pure helpers in
# tma_v2_engine that the runner calls.
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/tma/test_tma2_trend_rules_bt.py
import os, sys, tempfile
from datetime import datetime, timedelta, timezone
os.environ["HOME"] = tempfile.mkdtemp(prefix="tma2_rules_bt_")
BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BACKEND)
from app.backtest.tma import tma_v2_engine as V2                          # noqa: E402
from app.backtest.tma import tma_v1_engine as V1                          # noqa: E402

OK, FAILS = [0], []
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


ON = {"trend_rules": {"enabled": True, "weak_open_pct": 0.15, "xover_hold_pct": 20, "expiry_strike_step": 1}}

# TC-TMA2-0153 — config: off unless enabled; SELL only; bad values fall back to off
check("TC-TMA2-0153 absent = off", V2.parse_trend_rules({}) == {"weak": 0.0, "hold": 0.0, "step": 0})
check("TC-TMA2-0153b disabled = off",
      V2.parse_trend_rules({"trend_rules": dict(ON["trend_rules"], enabled=False)})["hold"] == 0)
check("TC-TMA2-0153c enabled = the values", V2.parse_trend_rules(ON) == {"weak": 0.15, "hold": 20.0, "step": 1})
check("TC-TMA2-0153d BUY mode = off", V2.parse_trend_rules(ON, "BUY")["step"] == 0)
check("TC-TMA2-0153e junk = off",
      V2.parse_trend_rules({"trend_rules": {"enabled": True, "weak_open_pct": "x"}})["weak"] == 0)

# TC-TMA2-0154 — W: bullish signal below open − 0.15 % is blocked; bearish never; no 09:15 open never
check("TC-TMA2-0154 bullish 0.2 % below the open is skipped", V2.weak_open_blocks("CE", 23953.0, 24000.0, 0.15))
check("TC-TMA2-0154b bullish 0.1 % below the open is taken", not V2.weak_open_blocks("CE", 23976.0, 24000.0, 0.15))
check("TC-TMA2-0154c bearish signal is never skipped", not V2.weak_open_blocks("PE", 23000.0, 24000.0, 0.15))
check("TC-TMA2-0154d no 09:15 open → taken", not V2.weak_open_blocks("CE", 23000.0, None, 0.15))
check("TC-TMA2-0154e rule off (0 %) → taken", not V2.weak_open_blocks("CE", 23000.0, 24000.0, 0))
S0 = 1_000_000_000
bars = [{"ts": S0 - 3600, "open": 1}, {"ts": S0 - 300, "open": 2}, {"ts": S0, "open": 3}, {"ts": S0 + 300, "open": 4}]
check("TC-TMA2-0154f the 09:15 bar is found past a stray 09:14 minute's bar", V2.day_open_of(bars, 1, S0) == 3)
check("TC-TMA2-0154g no 09:15 bar → None", V2.day_open_of([bars[0], bars[3]], 1, S0) is None)
m1 = [{"ts": S0 - 60, "open": 9}, {"ts": S0 - 59, "open": 8}, {"ts": S0, "open": 7}, {"ts": S0 + 60, "open": 6}]
check("TC-TMA2-0154h 1m candles: the 09:15 minute's open, stray 09:14 rows skipped", V2.day_open_of(m1, 0, S0) == 7)
check("TC-TMA2-0154i 1m candles: 09:15 missing → the first minute up to 09:19", V2.day_open_of(m1[3:], 0, S0) == 6)

# TC-TMA2-0155 — E: one strike cheaper than the cap pick, select_strike's order; too few → the pick
cands = [("S210", 210.0), ("S160", 160.0), ("S120", 120.0), ("S120b", 120.0), ("S20", 20.0)]
check("TC-TMA2-0155 one strike out", V2.step_strike_out(cands, ("S160", 160.0), 1) == ("S120", 120.0))
check("TC-TMA2-0155b two strikes out", V2.step_strike_out(cands, ("S160", 160.0), 2) == ("S120b", 120.0))
check("TC-TMA2-0155c chain too short keeps the pick", V2.step_strike_out(cands, ("S20", 20.0), 1) == ("S20", 20.0))
check("TC-TMA2-0155d step 0 keeps the pick", V2.step_strike_out(cands, ("S160", 160.0), 0) == ("S160", 160.0))
check("TC-TMA2-0155e never steps the sold leg to hedge prices (floor = hedge cap)",
      V2.step_strike_out([("S160", 160.0), ("S4", 4.0)], ("S160", 160.0), 1, 5.0) == ("S160", 160.0))

# XH on the real monitor ------------------------------------------------------
D0 = int(datetime(2025, 3, 4, 9, 15, tzinfo=IST).timestamp())


def c(m, o, h, l, cl):
    return {"ts": D0 + 60 * m, "open": o, "high": h, "low": l, "close": cl}


def pos(tp=5.0):
    return {"side": "PE", "action": "SELL", "entry_ts": D0, "entry_price": 100.0,
            "sl_price": 112.0, "tp_price": tp, "watch_from": D0 + 60, "last_close": 100.0, "last_ts": D0}


XS = [D0 + 5 * 60, D0 + 10 * 60, D0 + 15 * 60]          # crossover holds on these bars


def nxt(after):
    return next((x for x in XS if x > after), None)


def run(hold, cs, p=None, first=V1.monitor_position_day, holds=None):
    p = p or pos()
    return V2.monitor_xover_hold(first, V1.monitor_position_day, p, cs, nxt(D0), None, "EOD", None,
                                 hold, nxt, (lambda *a: holds.append(a)) if holds is not None else None)


# TC-TMA2-0156 — 25 % in profit at the crossover → held; exits at the next crossover once under 20 %
cs = [c(1, 100, 100, 99, 99), c(5, 76, 76, 75, 75), c(6, 75, 76, 74, 75), c(10, 85, 86, 84, 85)]
h = []
r = run(20, cs, holds=h)
check("TC-TMA2-0156 held at 25 %, exits at the next crossover bar at 15 %",
      r and r["exit_reason"] == "XOVER" and r["exit_ts"] == D0 + 600 and r["exit_price"] == 85 and len(h) == 1, (r, h))
r0 = run(0, cs)
check("TC-TMA2-0156b rule off: exits at the first crossover", r0 and r0["exit_ts"] == D0 + 300, r0)

# TC-TMA2-0157 — under the hold % at the crossover → exits there
cs = [c(1, 100, 100, 99, 99), c(5, 85, 85, 84, 85)]
r = run(20, cs)
check("TC-TMA2-0157 15 % in profit exits at the crossover", r and r["exit_ts"] == D0 + 300 and r["exit_price"] == 85, r)

# TC-TMA2-0158 — while held, stop and target still work
cs = [c(5, 76, 76, 75, 75), c(7, 75, 113, 74, 110)]
r = run(20, cs)
check("TC-TMA2-0158 stop fires while held", r and r["exit_reason"] == "SL" and r["exit_ts"] == D0 + 420, r)
cs = [c(5, 76, 76, 75, 75), c(7, 75, 75, 4, 5)]
r = run(20, cs)
check("TC-TMA2-0158b target fires while held", r and r["exit_reason"] == "TP" and r["exit_ts"] == D0 + 420, r)

# TC-TMA2-0159 — held through the last candle: the position survives (carry); carried-day monitor as first
cs = [c(5, 76, 76, 75, 75), c(6, 70, 71, 69, 70)]
r = run(20, cs)
check("TC-TMA2-0159 held to the day's end survives", r is None, r)
p = pos(); p["watch_from"] = 0
cs = [c(0, 76, 76, 75, 75), c(5, 74, 75, 73, 74), c(16, 74, 75, 73, 74)]
r = V2.monitor_xover_hold(V1.monitor_carried_day, V1.monitor_position_day, p, cs, nxt(D0), None, "EOD", None,
                          20, nxt)
check("TC-TMA2-0159b carried day: held past every crossover, survives", r is None and p["last_close"] == 74, (r, p))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
