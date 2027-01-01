#!/usr/bin/env python3
# backend/app/trust/test_emc_trust.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0587, 0588, 0590…0599
#
# The new Ember's LIVE orders in the slippage report: its rows in both tables, the minute the backtest trades in, the market prices of its
# NIFTY and of its Sensex options, which sales are compared, one lot of each index, what an order may cost, the words; and the evening
# job's last step, its option days for the other machines. Throw-away HOME, no network, no real chat.
#
#   python3 scripts/run_suites.py backend/app/trust/test_emc_trust.py
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="emc_trust_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.backtest.emc import ember_runner as RUN  # noqa: E402
from app.trust import trust_core as TC, trust_job as TJ, trust_live as TL, trust_prices as TP, trust_words as TW  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, N = [], [0]


def check(tc, name, cond, detail=""):
    N[0] += 1
    try:
        ok = bool(cond() if callable(cond) else cond)
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e} · {detail}"
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(detail)[:900]}]"))
    if not ok:
        FAILS.append(tc)


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


D, D2 = "2027-01-05", "2027-01-07"                          # a NIFTY day, and the day Sensex's own weekly contract ends
NC, NP, SC, SP = "NIFTY2710526200CE", "NIFTY2710526100PE", "SENSEX2710785000CE", "SENSEX2710784800PE"
COLS = ("paper_trade_id", "strategy_name", "trade_mode", "symbol", "token", "side", "entry_time", "entry_price", "candle_ts", "qty", "exit_time",
        "exit_price", "exit_reason", "state", "trade_direction", "group_id", "trade_class")
TREE = ROOT / "tree"
(TREE / "data").mkdir(parents=True)
RAW = TREE / "slippage" / "raw"
RAW.mkdir(parents=True)


def row(i, sym, leg, sig, e, epx, q, x, xpx, why, mode="LIVE", token=7):
    day = D if sym.startswith("NIFTY") else D2
    return (i, "EMC_V1", mode, sym, token, sym[-2:], ts(day, e), epx, ts(day, sig), q, ts(day, x), xpx, why, "CLOSED", "LONG", "EMC", leg)


from app.db import live_rows as LRW  # noqa: E402
c = sqlite3.connect(TREE / "data" / "app.db")
c.execute(f"CREATE TABLE paper_trades ({', '.join(dict.fromkeys((*COLS, *LRW._COLS)))})")
other = [k for k in LRW._COLS if k not in LRW._FROM_TRADES and k not in ("side", "candle_ts", "rr", "lots", "lot_size")]
c.execute(f"CREATE TABLE trades (trade_id, strategy_id, buy_order_id, exit_order_id, slot, side, candle_ts, rr, lots, lot_size, {', '.join(other)}, state)")
put = lambda r: c.execute(f"INSERT INTO paper_trades ({', '.join(COLS)}) VALUES ({','.join('?' * len(COLS))})", r)      # noqa: E731


def live(i, *a, **k):
    """A real trade where the app writes it: the table `trades`."""
    r = dict(zip(COLS, row(i, *a, **k)))
    r.update(trade_id=r.pop("paper_trade_id"), strategy_id=r.pop("strategy_name"), lots=1)
    r.pop("trade_mode")
    c.execute(f"INSERT INTO trades ({', '.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))


live("a", NC, "trend", "10:00:00", "10:02:30", 101.0, 65, "11:00:04", 111.0, "XOVER")      # bought more than a minute late
live("b", NP, "turn", "10:59:00", "11:00:05", 80.0, 65, "15:03:10", 90.0, "EOD")           # the sale at 15:01 came late
live("c", SC, "pause", "10:30:00", "10:31:03", 300.0, 25, "10:45:04", 310.0, "READING")
live("d", SP, "morning", "09:19:00", "09:20:04", 200.0, 25, "09:40:00", 140.0, "SL")
put(row("e", NC, "pause", "12:00:00", "12:01:03", 95.0, 65, "12:10:03", 90.0, "INDEX_SL"))   # one stored the old way
live("g", NC, "", "13:00:00", "13:01:03", 95.0, 65, "13:10:03", 90.0, "XOVER")                # one of Ember's rules before these: they gave no way in
put(row("p", NC, "pause", "12:00:00", "12:01:03", 95.0, 65, "12:10:03", 90.0, "INDEX_SL", mode="PAPER"))
c.commit()
c.close()

print("its LIVE trades")
APP = TREE / "data" / "app.db"
legs, notes = TL.read_legs(APP, d_from=D)
at = {x["leg"] + x["symbol"][:1] + x["reason"]: x for x in legs}
hm = lambda x, k: x[k].strftime("%H:%M") if x.get(k) else None      # noqa: E731
check("TC-EMF-0590", "Ember's real trades are read from both tables, no paper trade among them, and it is no longer named as a strategy that is not compared",
      len(legs) == 5 and {x["strategy"] for x in legs} == {"EMC_V1"} and TL.uncovered(APP) == {} and not any("does not cover" in n for n in notes), (legs, notes))
check("TC-EMF-0587", "a real trade of Ember's older rules is not measured by the clock of the new ones: it is left out and counted in a note",
      not any(x["src_row"] == "paper_trades:g" or not x["leg"] for x in legs) and sum("older rules" in n and "1 " in n for n in notes) == 1, notes)
check("TC-EMF-0591", "the minutes of the backtest: the one after the signal, and 15:01 for the last sale of the day, so that being late counts",
      lambda: hm(at["trendNXOVER"], "entry_rule_dt") == "10:01" and hm(at["turnNEOD"], "exit_rule_dt") == "15:01" and hm(at["trendNXOVER"], "exit_rule_dt") is None, legs)
trap = {"strategy": "EMC_V1", "leg": "trap", "reason": "TIME", "entry_dt": datetime(2027, 1, 5, 11, 1), "exit_dt": datetime(2027, 1, 5, 12, 35)}
TL._planned(trap, datetime(2027, 1, 5, 11, 0, 0))
check("TC-EMF-0591", "…and the trap's 90 minutes, counted as its rules count them", hm(trap, "exit_rule_dt") == "12:32", trap)

kept = {"strategy": "EMC_V1", "leg": "trap", "reason": "TIME", "entry_dt": datetime(2027, 1, 5, 12, 2), "exit_dt": datetime(2027, 1, 6, 9, 16)}
TL._planned(kept, datetime(2027, 1, 5, 12, 1, 0))
check("TC-EMF-0588", "an option that was kept overnight and sold at 09:16 is compared with that minute, not with the sale of the day before",
      hm(kept, "entry_rule_dt") == "12:02" and "exit_rule_dt" not in kept, kept)

print("their market prices")
bars = lambda day, **px: [[ts(day, f"{k[1:3]}:{k[3:]}:00"), v, v + 5, v - 5, v + 3] for k, v in px.items()]      # noqa: E731
(RAW / f"prices-{D2}.json").write_text(json.dumps({"contracts": {SC: bars(D2, t1031=299.0, t1045=311.0)}}))
asked = []


def stub_replay(ix, sid, its, want):
    asked.append((ix, sid, want))
    return {SP: {D2: {ts(D2, "09:20:00"): (199.0, 200.0, 190.0, 195.0)}}}


notes = []
prices = TP.gather(RAW, legs, notes, replay=stub_replay) if legs else {}
check("TC-EMF-0592", "a Sensex option's price comes from the LIVE machine's own file, else from this computer's replay file; its NIFTY options are read from the recorder, nobody is asked for them",
      set(prices) == {SC, SP} and asked == [("SENSEX", "EMC_V1", [(SP, D2)])] and notes == [], (list(prices), asked, notes))
from app.backtest.replay import live_replay as LR  # noqa: E402
from app.backtest.replay import replay_core as RC  # noqa: E402
store = ROOT / "store" / "backtest.db"
(store.parent / "corpus").mkdir(parents=True)
(store.parent / "corpus" / "SENSEX.db").touch()
RC.runs_db_path = lambda: str(store)
seen = {}
LR.ensure_candles = lambda ask, ix, main=None, **k: seen.update(ix=ix, main=main, n=len(ask))
LR._ro = lambda main, ix, own: seen.update(read=(main, ix, own)) or sqlite3.connect(":memory:")
try:
    TP._from_replay("SENSEX", "EMC_V1", [x for x in legs if x["symbol"] == SP], [])
except Exception as e:
    seen["broke"] = repr(e)
check("TC-EMF-0592", "…this computer's replay file is that of Sensex, beside the download of Sensex",
      seen.get("main", "").endswith("corpus/SENSEX.db") and seen.get("read", ("", "", ""))[2].endswith("replay/SENSEX.db") and "broke" not in seen, seen)

print("which orders are compared")
REC = ROOT / "rec.db"
c = sqlite3.connect(REC)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
for s, k, v in ((NC, "10:01", 100.0), (NC, "10:02", 105.0), (NC, "11:00", 112.0), (NP, "11:00", 79.5), (NP, "15:01", 92.0), (NP, "15:03", 90.0), (NC, "12:01", 95.0), (NC, "12:10", 90.5)):
    c.execute("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)", (s, ts(D, k + ":00"), v, v + 5, v - 5, v + 3, "2027-01-05"))
c.commit()
c.close()
out = TC.compute(legs, [], {}, [], {}, str(REC), {}, prices=prices)
f = {(x["leg"] + x["symbol"][:1], x["which"]): x for x in out["fills"]}
check("TC-EMF-0593", "an order costs the difference to the open of the backtest's minute: a late buy, a late last sale, the sale when the reading is gone, on both indexes",
      lambda: [f[k]["c"] for k in (("trendN", "entry"), ("turnN", "exit"), ("pauseS", "entry"), ("pauseS", "exit"), ("trendN", "exit"))] == [1.0, 2.0, 1.0, 1.0, 1.0], out["fills"])
one = lambda why: TC.classify({"strategy": "EMC_V1", "symbol": NC, "reason": why, "exit_px": 1.0, "exit_dt": datetime(2027, 1, 5, 12, 0)}, "exit")[0]      # noqa: E731
said = {w: one(w) for w in ("READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD", "SL", "TP", "KILL", "MANUAL", "STALE", "BROKER_FLAT")}
check("TC-EMF-0594", "sales the rules decide at the end of a minute are compared; a stop or a target is not, nor a sale by hand, nor one nobody knows the reason of",
      said == {**{w: "RULE" for w in ("READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD")}, "SL": "TRIGGER", "TP": "TRIGGER", "KILL": "HUMAN", "MANUAL": "HUMAN",
               "STALE": "UNPRICED", "BROKER_FLAT": "UNPRICED"} and all(x["role"] == "MAIN" for x in out["fills"]), said)

print("one lot, and what an order may cost")
lot = lambda s: TC.lot_in("EMC_V1", s)      # noqa: E731
ten = {**legs[0], "symbol": SC, "qty": 250, "leg": "pause"} if legs else {}
check("TC-EMF-0595", "one lot is 65 units of NIFTY; of Sensex 20, and 25 from the contract of 7 January 2027 on, weekly and monthly, as in the backtest",
      lambda: [lot(s) for s in (NC, SC, "SENSEX26D3185000CE", "SENSEX26DEC85000PE", "SENSEX27JAN85000PE")] == [65, 25, 20, 20, 25]
      and all(RUN.lot_of(RUN.merge_cfg({"edition": "F"})[0])("S", e) == lot(s) for s, e in ((SC, "2027-01-07"), ("SENSEX26D3185000CE", "2026-12-31")))
      and set(TC.lots_by_day(legs).values()) == {1} and list(TC.lots_by_day([ten]).values()) == [10] and TC.lot_in("SNX_V1", SC) == TC.lot_units("SNX_V1"), TC.lots_by_day(legs))
cfg = RUN.merge_cfg({"edition": "F"})[0]
check("TC-EMF-0596", "an order may cost what the backtest itself takes off: the same amounts as in its settings",
      lambda: (TC.plan_in("EMC_V1", NC), TC.plan_in("EMC_V1", SC)) == (cfg["slippage_n"], cfg["slippage_s"]) and TC.plan_in("VET_V1", NC) == TC.BANDS[1], (cfg["slippage_n"], cfg["slippage_s"]))
S = out["summary"]["S"]["EMC_V1"]["ALL"]["S"]
priced = [x for x in out["fills"] if x["cls"] == "RULE" and x["c"] is not None]
units, lots = sum(x["qty"] for x in priced), len(priced)
want_plan = sum(x["qty"] * TC.plan_in("EMC_V1", x["symbol"]) for x in priced) / units if priced else 0
check("TC-EMF-0597", "both indexes in one line: rupees a lot, each order with its own lot and its own allowance",
      lambda: abs(S["plan"] - want_plan) < 1e-3 and abs(S["lot"] - units / lots) < 1e-3
      and f"₹{sum(x['c'] * x['qty'] for x in priced) / lots:,.0f}. The backtest counts ₹{want_plan * units / lots:,.0f}" in TW.evening(out["summary"], TJ._codename), (S, units, lots, want_plan))
t = TW.evening({**out["summary"], "window": {"from": D, "to": D2}, "live_now": ["EMC_V1"], "checks": {}}, TJ._codename)
print("\n".join("      " + x for x in t.split("\n")))
check("TC-EMF-0598", "the report names Ember, says that a day's result is not compared, and that its backtest takes an amount off already",
      "\nEmber\n" in t and "Result of a day: not compared yet, only the price is" in t and "The backtests of Beacon, Sphinx and Ember already take off an amount for it." in t, t)
half = {"EMC_V1": {"CLEAN": {"S": {"value": 0.9, "n": 40, "sessions": 12, "lo": 0.7, "hi": 1.1, "read": "x", "plan": 1.0, "lot": 45}}}}
near = TW.evening({"window": {"to": D2}, "S": half}, TJ._codename)
check("TC-EMF-0598", "…and judges it by the allowance of the orders it had", "Ember\n➖ Not clear yet" in near and "₹40. The backtest counts ₹45, so ₹5 better than planned" in near, near)

print("the evening job")
from app.engine.emc import ember_share as ES  # noqa: E402
from app.engine.snx_v1 import sphinx_share as SS  # noqa: E402
from app.parity import vps_parity as VP  # noqa: E402
from app.utils import market_hours as MH  # noqa: E402
import app.monitor.screener_highs as SH  # noqa: E402
done, said = [], []
TJ.on_vps, TJ.is_admin, TJ._settings, TJ._recorder = (lambda: False), (lambda: True), (lambda: {}), (lambda: REC)
TJ._audit, TJ.run, MH.is_trading_day = said.append, (lambda **k: {"state": "ok"}), (lambda d=None: True)
VP.evening, SH.evening = (lambda **k: done.append("parity")), (lambda now: done.append("highs"))
SS.evening, ES.evening = (lambda now: done.append("sphinx")), (lambda now: done.append(("ember", now)))
now = ts(D, "17:10:00")
first = TJ.evening_job(now)
a, done[:] = list(done), []


def broken(now):
    done.append("broken")
    raise RuntimeError("no answer")


SS.evening = broken
TJ.evening_job(now)
b, done[:] = list(done), []
SS.evening, ES.evening = (lambda now: done.append("sphinx")), broken
last = TJ.evening_job(now)
check("TC-EMF-0599", "in the evening Ember's option days are handed out after Sphinx's; a fault in one stops neither the other nor the rest of the job, and is written down in words",
      a == ["parity", "sphinx", ("ember", now), "highs"] and b == ["parity", "broken", ("ember", now), "highs"] and done == ["parity", "sphinx", "broken", "highs"]
      and first == last == {"state": "ok"} and any(s.startswith("Ember's days were not handed out") for s in said), (a, b, done, said))

print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
shutil.rmtree(ROOT, ignore_errors=True)
sys.exit(1 if FAILS else 0)
