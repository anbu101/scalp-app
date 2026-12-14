# backend/app/backtest/tma/test_tma2_weekend_kicker_bt.py
# ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216) Timberwolf's weekend kicker in
# the backtest: the parser and pure helpers in tma_v2_engine, then the runner
# on the synthetic corpus — off / absent is the run it always was, on adds
# only the kicker's own rows (condition WK), each one bought on a Friday at
# the 15:16 candle beside a spread entered that day and sold at the next
# session's 09:20 candle.
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/tma/test_tma2_weekend_kicker_bt.py
import os, sys, tempfile
from datetime import date, datetime, timedelta, timezone
os.environ["HOME"] = tempfile.mkdtemp(prefix="tma2_wk_bt_")
BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BACKEND)
from app.backtest.tma import tma_v2_engine as V2                          # noqa: E402

OK, FAILS = [0], []
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


ON = {"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "15:16", "sell_time": "09:20"}}
P = V2.parse_weekend_kicker

# TC-TMA2-0175 — config: off unless enabled, SELL and positional; times default to 15:16 / 09:20
check("TC-TMA2-0175 absent = off", P({})["on"] is False and P({})["error"] is None)
check("TC-TMA2-0175b disabled = off", P({"weekend_kicker": dict(ON["weekend_kicker"], enabled=False)})["on"] is False)
r = P(ON)
check("TC-TMA2-0175c enabled = cap 120, buy 15:16, sell 09:20",
      r == {"on": True, "cap": 120.0, "buy_min": 916, "sell_min": 560, "error": None}, r)
check("TC-TMA2-0175d BUY mode = off", P(ON, "BUY")["on"] is False)
check("TC-TMA2-0175e intraday = off", P(ON, "SELL", False)["on"] is False)
r = P({"weekend_kicker": {"enabled": True, "premium_max": 80}})
check("TC-TMA2-0175f times left out = the study's 15:16 / 09:20", r["on"] and r["buy_min"] == 916 and r["sell_min"] == 560, r)

# TC-TMA2-0176 — a value that cannot be used is an error, never a silent "off"
check("TC-TMA2-0176 cap 0 is an error", P({"weekend_kicker": {"enabled": True, "premium_max": 0}})["error"])
check("TC-TMA2-0176b unreadable time is an error",
      P({"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "x"}})["error"])
check("TC-TMA2-0176c buy time outside the session is an error",
      P({"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "15:45"}})["error"])
check("TC-TMA2-0176d an error leaves it off", P({"weekend_kicker": {"enabled": True, "premium_max": -5}})["on"] is False)


def ds(y, m, d):
    return int(datetime(y, m, d, tzinfo=IST).timestamp())


# TC-TMA2-0177 — Friday is told from the IST day start
check("TC-TMA2-0177 Fri 30 Oct 2026 is a Friday", V2.is_friday(ds(2026, 10, 30)))
check("TC-TMA2-0177b Thu and Mon are not", not V2.is_friday(ds(2026, 10, 29)) and not V2.is_friday(ds(2026, 11, 2)))
check("TC-TMA2-0177c every weekday of a week: only one Friday",
      [V2.is_friday(ds(2025, 3, 3) + i * 86400) for i in range(7)] == [False] * 4 + [True, False, False])

# TC-TMA2-0178 — "at a loss": the sold leg's last close before the selection candle is above its entry
KB = ds(2026, 10, 30) + 916 * 60
E = KB - 3600


def c(ts, cl):
    return {"ts": ts, "open": cl, "high": cl, "low": cl, "close": cl}


check("TC-TMA2-0178 last close before 15:15 above the entry = at a loss",
      V2.kicker_spread_in_loss([c(E, 100), c(KB - 120, 101)], E, 100.0, KB))
check("TC-TMA2-0178b at the entry price = not a loss", not V2.kicker_spread_in_loss([c(E, 100), c(KB - 120, 100)], E, 100.0, KB))
check("TC-TMA2-0178c the 15:15 and 15:16 candles are not read",
      not V2.kicker_spread_in_loss([c(KB - 180, 90), c(KB - 60, 150), c(KB, 150)], E, 100.0, KB))
check("TC-TMA2-0178d a candle before the entry is not read", not V2.kicker_spread_in_loss([c(E - 60, 150)], E, 100.0, KB))
check("TC-TMA2-0178e no candle = not a loss", not V2.kicker_spread_in_loss([], E, 100.0, KB))

# TC-TMA2-0179 — the sale: the candle at/before 09:20, else the session's first
T = ds(2026, 11, 2) + 560 * 60
check("TC-TMA2-0179 the 09:20 candle's close", V2.kicker_exit([(T - 120, 50.0), (T - 60, 52.0), (T, 55.0), (T + 60, 60.0)], T) == (T, 55.0))
check("TC-TMA2-0179b no 09:20 candle → the last one before it, stamped 09:20", V2.kicker_exit([(T - 180, 50.0), (T + 60, 60.0)], T) == (T, 50.0))
check("TC-TMA2-0179c nothing by 09:20 → the first candle after", V2.kicker_exit([(T + 300, 61.0), (T + 360, 62.0)], T) == (T + 300, 61.0))
check("TC-TMA2-0179d no candles → no sale", V2.kicker_exit([], T) is None)

# ── the runner on the synthetic corpus ──────────────────────────────────────
from app.backtest.replay.replay_synth import build                    # noqa: E402
from app.backtest.tma import backtest_tma_v2_runner as TR               # noqa: E402
from app.backtest.data.candle_source import CandleSource                # noqa: E402
from app.config.strategy_loader import load_strategy_config             # noqa: E402
from app.parity import parity_core as PC                                # noqa: E402

db = os.path.join(os.environ["HOME"], "corpus.db")
build(db, date(2025, 1, 1), date(2025, 3, 14))
CFG = PC.to_runner_config("TMA_V2", dict(load_strategy_config("TMA_V2")), date(2025, 2, 3))[0]
CFG = dict(CFG, trade_mode="POSITIONAL")
CFG.pop("weekend_kicker", None)


def run(**kw):
    return TR.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=date(2025, 1, 20),
                                  date_to=date(2025, 3, 14), config_override=dict(CFG, **kw))


def key(ts):
    return sorted((t.symbol, t.direction, t.entry_ts, t.exit_ts, t.entry_price, t.exit_price, t.exit_reason, t.qty)
                  for t in ts)


base = run()
off = run(weekend_kicker={"enabled": False, "premium_max": 120})
check(f"TC-TMA2-0180 switched off = the run without the key ({len(base['trades'])} rows, summary too)",
      key(base["trades"]) == key(off["trades"]) and base["summary"] == off["summary"])
check("TC-TMA2-0180b an off run has no kicker diagnostics", "kick_bought" not in str(base.get("summary")))
bad = run(weekend_kicker={"enabled": True, "premium_max": 0})
check("TC-TMA2-0180c a cap of 0 aborts the run with the reason", bad.get("aborted") and "weekend kicker" in str(bad.get("reason")), bad.get("reason"))
intr = TR.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=date(2025, 1, 20),
                              date_to=date(2025, 3, 14),
                              config_override=dict(CFG, trade_mode="INTRADAY", weekend_kicker=dict(ON["weekend_kicker"])))
check("TC-TMA2-0180d intraday: switched on changes nothing", not any(t.condition == "WK" for t in intr["trades"]))

CAP = 300.0                            # the synthetic chain's other side starts above ₹120
on = run(weekend_kicker={"enabled": True, "premium_max": CAP})
wk = [t for t in on["trades"] if t.condition == "WK"]
rest = [t for t in on["trades"] if t.condition != "WK"]
dg = on["summary"].get("diag_tma2") or {}
check("TC-TMA2-0181 on: the spread's own rows are unchanged, leg for leg", key(rest) == key(base["trades"]),
      (len(rest), len(base["trades"])))
check(f"TC-TMA2-0181b on: the kicker bought on some Fridays ({len(wk)}) and the count is reported",
      len(wk) > 0 and dg.get("kick_bought") == len(wk), (len(wk), {k: v for k, v in dg.items() if "kick" in k}))
src = CandleSource(db)


def day0(ts):
    return (ts + 19800) // 86400 * 86400 - 19800


ok_fri = ok_buy = ok_sell = ok_pair = 0
for t in wk:
    d0 = day0(t.entry_ts)
    ok_fri += V2.is_friday(d0) and t.direction == "BUY" and t.exit_reason == "KICK_TIME"
    kb = d0 + 916 * 60
    cb = next((x for x in src.candles_1m_for_symbol_day(t.symbol, d0) if x.ts == kb), None)
    ok_buy += cb is not None and abs(float(cb.close) - float(t.entry_price)) < 0.011 and t.entry_ts == kb
    nd = next((d0 + i * 86400 for i in range(1, 8) if src.candles_1m_for_symbol_day(t.symbol, d0 + i * 86400)), None)
    if nd is not None:
        cs = [x for x in src.candles_1m_for_symbol_day(t.symbol, nd) if x.ts <= nd + 560 * 60]
        ok_sell += bool(cs) and abs(float(cs[-1].close) - float(t.exit_price)) < 0.011 and t.exit_ts == nd + 560 * 60
    sold = [s for s in rest if s.direction == "SELL" and day0(s.entry_ts) == d0 and s.entry_ts < kb - 60
            and s.exit_ts >= kb and s.instrument_type != t.instrument_type and s.qty == t.qty and s.expiry == t.expiry]
    ok_pair += len(sold) == 1
n = len(wk)
check("TC-TMA2-0181c every kicker row is a Friday BUY that exits KICK_TIME", n > 0 and ok_fri == n, (ok_fri, n))
check("TC-TMA2-0181d bought at the 15:16 candle's close", n > 0 and ok_buy == n, (ok_buy, n))
check("TC-TMA2-0181e sold at the next session's 09:20 candle's close", n > 0 and ok_sell == n, (ok_sell, n))
check("TC-TMA2-0181f beside one spread entered that Friday and still open at 15:16: other side, same quantity, same expiry",
      n > 0 and ok_pair == n, (ok_pair, n))
fri_open = [s for s in rest if s.direction == "SELL" and V2.is_friday(day0(s.entry_ts))
            and s.entry_ts < day0(s.entry_ts) + 915 * 60 and s.exit_ts >= day0(s.entry_ts) + 916 * 60
            and s.expiry != datetime.fromtimestamp(s.entry_ts, IST).date().isoformat()]
check("TC-TMA2-0181g every such Friday spread is either kicked, at a loss, without a strike under the cap, or without a fill candle",
      len(fri_open) == len(wk) + sum(int(dg.get(k) or 0) for k in ("kick_skipped_loss", "kick_no_strike", "kick_nofill")),
      (len(fri_open), len(wk), {k: v for k, v in dg.items() if "kick" in k}))
low = run(weekend_kicker={"enabled": True, "premium_max": 1})
dl = low["summary"].get("diag_tma2") or {}
check("TC-TMA2-0181h nothing at or under the cap: no kicker row, counted as no strike",
      not any(t.condition == "WK" for t in low["trades"]) and int(dl.get("kick_no_strike") or 0) >= 1
      and key(low["trades"]) == key(base["trades"]), {k: v for k, v in dl.items() if "kick" in k})

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    sys.exit(1)
print("ALL TMA2 WEEKEND-KICKER BACKTEST CHECKS PASSED")
