# backend/app/backtest/tma/test_tma_carry_open_tp.py
# ── TMA_CARRY_OPEN_TP_20261211 ── (DEF-150) a CARRIED Timberwolf / Tomahawk
# position never takes TP in the 09:15 candle (live skips that candle for app
# exits); the stop still fills there (the broker GTT).
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/tma/test_tma_carry_open_tp.py
import os, sys, tempfile
from datetime import date, datetime, timedelta, timezone
os.environ["HOME"] = tempfile.mkdtemp(prefix="tma_carry_tp_")
BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BACKEND)
from app.backtest.tma import tma_v1_engine as E                         # noqa: E402

OK, FAILS = [0], []
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


D0 = int(datetime(2025, 3, 4, 9, 15, tzinfo=IST).timestamp())     # 09:15 IST


def c(m, o, h, l, cl):
    return {"ts": D0 + 60 * m, "open": o, "high": h, "low": l, "close": cl}


def pos(sl=120.0, tp=10.0):
    return {"side": "PE", "action": "SELL", "entry_ts": D0 - 86400, "entry_price": 100.0,
            "sl_price": sl, "tp_price": tp, "watch_from": 0, "last_close": 60.0, "last_ts": D0 - 86400 + 60}


# TC-TMA2-0143 — 09:15 candle trades through TP (not gapped): no TP there; TP at 09:16
cs = [c(0, 12, 12, 9, 11), c(1, 11, 11, 9.5, 10.5)]
r = E.monitor_carried_day(pos(), cs, None, None)
check("TC-TMA2-0143 TP touched in 09:15 waits for 09:16", r and r["exit_reason"] == "TP" and r["exit_ts"] == D0 + 60
      and r["exit_price"] == 10.0, r)
old = E.monitor_position_day(pos(), cs, None, None)
check("TC-TMA2-0143b (the old monitor took it at 09:15)", old and old["exit_ts"] == D0, old)

# TC-TMA2-0144 — 09:15 gaps BELOW TP: no exit at 09:15; 09:16 opens below TP -> TP at that open
cs = [c(0, 8, 9, 7, 8.5), c(1, 8.2, 9, 8, 8.8)]
r = E.monitor_carried_day(pos(), cs, None, None)
check("TC-TMA2-0144 gap through TP fills at the 09:16 open", r and r["exit_reason"] == "TP"
      and r["exit_ts"] == D0 + 60 and r["exit_price"] == 8.2, r)

# TC-TMA2-0145 — stop touched in 09:15: exits there (GTT), TP level kept on the result
cs = [c(0, 110, 125, 105, 118), c(1, 118, 119, 9, 9)]
r = E.monitor_carried_day(pos(), cs, None, None)
check("TC-TMA2-0145 stop still fills in 09:15", r and r["exit_reason"] == "SL" and r["exit_ts"] == D0
      and r["exit_price"] == 120.0 and r["tp_price"] == 10.0, r)
r2 = E.open_minute_stop_fill(r, cs, True)
check("TC-TMA2-0145b opening-minute stop fill still applies (midpoint 122.5)", r2["exit_price"] == 122.5, r2)

# TC-TMA2-0146 — gap through the stop at 09:15 fills at the open
cs = [c(0, 130, 131, 126, 128)]
r = E.monitor_carried_day(pos(), cs, None, None)
check("TC-TMA2-0146 gap through the stop fills at the 09:15 open", r and r["exit_price"] == 130 and r["exit_ts"] == D0, r)

# TC-TMA2-0147 — no 09:15 candle (data gap): identical to monitor_position_day
cs = [c(1, 11, 11, 9, 10), c(2, 10, 10, 8, 9)]
a, b = E.monitor_carried_day(pos(), cs, None, None), E.monitor_position_day(pos(), cs, None, None)
check("TC-TMA2-0147 without a 09:15 candle nothing changes", a == b, (a, b))

# TC-TMA2-0148 — quiet 09:15 then a normal day: same result as the old monitor (crossover, MTM cut, survive)
for name, cs, xts, hard, mtm in (
        ("xover", [c(0, 50, 52, 49, 51), c(5, 51, 52, 50, 50.5), c(6, 50, 51, 49, 50)], D0 + 300, None, None),
        ("mtm", [c(0, 101, 103, 100, 102), c(359, 104, 105, 103, 104), c(360, 104, 104, 103, 103.5)], None, None, D0 + 360 * 60),
        ("survive", [c(0, 50, 52, 49, 51), c(30, 40, 41, 39, 40)], None, None, None),
        ("hard", [c(0, 50, 52, 49, 51), c(30, 40, 41, 39, 40), c(360, 41, 41, 40, 40)], None, D0 + 360 * 60, None)):
    a = E.monitor_carried_day(pos(), cs, xts, hard, "EOD", mtm)
    b = E.monitor_position_day(pos(), cs, xts, hard, "EOD", mtm)
    check(f"TC-TMA2-0148 {name}: unchanged when 09:15 has no TP touch", a == b, (a, b))

# TC-TMA2-0149 — the caller's position keeps its TP level (no mutation leak)
p = pos(); E.monitor_carried_day(p, [c(0, 50, 52, 49, 51)], None, None)
check("TC-TMA2-0149 tp_price restored on the position", p["tp_price"] == 10.0, p)

# TC-TMA2-0150 — a hard close at/before 09:15 behaves exactly as before
cs = [c(0, 12, 12, 9, 11)]
a = E.monitor_carried_day(pos(), cs, None, D0, "EOD")
b = E.monitor_position_day(pos(), cs, None, D0, "EOD")
check("TC-TMA2-0150 hard bound at 09:15 unchanged", a == b, (a, b))

# TC-TMA2-0151 / 0152 — both runners: no carried TP exit inside the 09:15 candle (synthetic corpus)
try:
    from app.backtest.replay.replay_synth import build
    from app.backtest.tma import backtest_tma_v2_runner as R2
    from app.backtest.tma import backtest_tma_runner as R1
    from app.config.strategy_loader import load_strategy_config
    from app.parity import parity_core as PC
    db = os.path.join(os.environ["HOME"], "corpus.db")
    build(db, date(2025, 1, 1), date(2025, 3, 14))
    cfg2 = PC.to_runner_config("TMA_V2", dict(load_strategy_config("TMA_V2")), date(2025, 2, 3))[0]
    import copy
    cfg2 = dict(cfg2, trade_mode="POSITIONAL", cut_neg_mtm_eod=True)
    cfg2 = copy.deepcopy(cfg2)
    cfg2["s1"]["main"].update(tp_unit="PCT", tp_pct=40, sl_unit="PCT", sl_pct=60)   # carries that gap to TP

    def carried_open_tp(fn):
        R2.monitor_carried_day = fn
        r = R2.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=date(2025, 1, 20),
                                   date_to=date(2025, 3, 14), config_override=cfg2)
        return r, [t for t in r["trades"] if t.exit_reason == "TP" and E.is_open_minute(t.exit_ts)
                   and t.exit_ts - t.entry_ts > 6 * 3600]
    r_old, bad_old = carried_open_tp(E.monitor_position_day)       # the pre-fix monitor
    r2, bad = carried_open_tp(E.monitor_carried_day)
    check("TC-TMA2-0151 Timberwolf runner: the old monitor took carried TP in 09:15 (check can fail)",
          len(bad_old) >= 1, len(bad_old))
    check("TC-TMA2-0151b Timberwolf runner: no carried TP in the 09:15 candle now",
          not r2.get("aborted") and not bad, (r2.get("reason"), bad[:2]))
    cfg1 = dict(load_strategy_config("TMA_V1") or {})
    cfg1 = dict(cfg1, trade_mode="POSITIONAL")
    r1 = R1.run_tma_backtest(db_path=db, strategy_id="TMA_V1", underlying="NIFTY", date_from=date(2025, 1, 20),
                             date_to=date(2025, 3, 14), config_override=cfg1)
    bad = [t for t in r1.get("trades", []) if t.exit_reason == "TP" and E.is_open_minute(t.exit_ts)
           and t.exit_ts - t.entry_ts > 6 * 3600]
    check("TC-TMA2-0152 Tomahawk runner runs on the fix, no carried TP in 09:15 (smoke)", not r1.get("aborted") and not bad, bad[:2])
except Exception as ex:
    check("TC-TMA2-0151/0152 runner checks ran", False, repr(ex))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
