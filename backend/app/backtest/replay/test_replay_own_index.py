# backend/app/backtest/replay/test_replay_own_index.py
#
# ── REPLAY_OWN_INDEX_20261228 ── (TD-398, DEF-379) TC-RPLV-0002 … 0020. The replay of a Beacon (BankNifty) and of a Sphinx (Sensex) trade
# showed no candle: the charts read the Dhan downloads alone, and those end on the day somebody last made one. Throw-away HOME, a fake Kite,
# downloads that end on Thu 24 Dec 2026, trades on Mon 28 Dec.
# ── EMBER_F_20270101 ── (TD-438) TC-EMF-0604 … 0608: Ember, which trades both NIFTY and Sensex.
#
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_replay_own_index.py
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="replay_own_"))
os.environ["HOME"] = str(TMP)
IST = timezone(timedelta(hours=5, minutes=30))
FAILS, N = [], [0]


def check(tc, name, ok, seen=""):
    N[0] += 1
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:500]}]"))
    if not ok:
        FAILS.append(tc)


def at(d, h, m, s=0):
    return int(datetime(2026, 12, d, h, m, s, tzinfo=IST).timestamp())


import app.backtest.backfill.kite_backfill as KB           # noqa: E402
from app.backtest.replay import live_replay as LR          # noqa: E402
from app.backtest.replay import replay_core as RC          # noqa: E402
from app.recorder import rec_db as RD                      # noqa: E402
from app.api import live_replay_routes as RT                # noqa: E402  ── READINESS_BB3_SNX_20261229 ──
from app.backtest.replay import engine_readings as ER       # noqa: E402
from types import SimpleNamespace as NS                     # noqa: E402

KB.THROTTLE_S = 0.0
HOMEDIR = TMP / "bt"
DB, CORPUS = HOMEDIR / "backtest.db", HOMEDIR / "corpus"
CORPUS.mkdir(parents=True)
RC.runs_db_path = lambda: str(DB)
BN, BN_OLD, BN_GONE, SX, NF = "BANKNIFTY26DEC63200PE", "BANKNIFTY26DEC62600CE", "BANKNIFTY26DEC61000CE", "SENSEX26D3182000CE", "NIFTY26D2926000CE"
TOKENS = {BN: 11, SX: 12, NF: 13}
LEVEL = {260105: 62900.0, 265: 82100.0, 256265: 25300.0, 11: 480.0, 12: 410.0, 13: 90.0}


def candles(path, rows):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"
              " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")
    c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,0,0)", rows)
    c.commit()
    c.close()


def day(tok, und, sym, typ, d, level, strike=0.0, exp=""):
    return [(tok, at(d, 9, 15) + 60 * i, und, sym, typ, strike, exp, level, level + 5, level - 5, level + 1) for i in range(375)]


candles(DB, [r for d in (22, 23, 24) for r in day(1, "NIFTY", "NIFTYSPOT", "SPOT", d, 25000.0)])
candles(CORPUS / "BANKNIFTY.db", [r for d in (23, 24) for r in day(260105, "BANKNIFTY", "BANKNIFTYSPOT", "SPOT", d, 62000.0)])
candles(CORPUS / "SENSEX.db", [r for d in (23, 24) for r in day(265, "SENSEX", "SENSEXSPOT", "SPOT", d, 82000.0)])


class Kite:
    def __init__(self):
        self.asked, self.down, self.dead = [], False, None

    def historical_data(self, instrument_token, from_date, to_date, interval, **k):
        self.asked.append((instrument_token, from_date[:10], to_date[:10]))
        if instrument_token == 999:                          # an expired contract: its row still carries the token
            if self.dead:
                raise RuntimeError(self.dead)
            return []
        if self.down:
            raise RuntimeError("no connection")
        a, b = (int(datetime.fromisoformat(x).replace(tzinfo=IST).timestamp()) for x in (from_date, to_date))
        lv, out, d = LEVEL[instrument_token], [], date.fromisoformat(from_date[:10])
        while d <= date.fromisoformat(to_date[:10]):
            if d.weekday() < 5 and d != date(2026, 12, 25):
                for i in range(390 if instrument_token < 100 else 375):
                    ts = RC.day_start(d) + (555 + i) * 60
                    if a <= ts <= b and ts <= NOW[0]:
                        out.append({"date": datetime.fromtimestamp(ts, IST), "open": lv, "high": lv + 3, "low": lv - 3, "close": lv + i % 7, "volume": 10, "oi": 1})
            d += timedelta(days=1)
        return out


K = Kite()
NOW = [at(28, 18, 0)]
PX = {}
REAL_LTP, REAL_DUMP = LR._read_ltp, LR._dump_by_sym
LR._kite = lambda: K
LR._now_ts = lambda: NOW[0]
LR._TRACKER_THREAD = False
LR._read_ltp = lambda ident: (PX[ident], float(NOW[0])) if ident in PX else None
LR._sessions = lambda a, b: [a + timedelta(days=i) for i in range((b - a).days + 1) if (a + timedelta(days=i)).weekday() < 5 and a + timedelta(days=i) != date(2026, 12, 25)]
LR._dump_by_sym = lambda: {s: {"token": t, "underlying": None, "instrument_type": None, "strike": 0.0, "expiry": ""} for s, t in TOKENS.items()}
ROWS = []
LR.load_rows = lambda scope: list(ROWS) if scope == "trades" else []


def row(key, sid, sym, a, b):
    gid = {"BB_V3": "BB3", "SNX_V1": "SNX"}.get(sid)          # as their managers write it: the same on every trade
    return {"paper_trade_id": key, "strategy_name": sid, "symbol": sym, "trade_mode": "PAPER", "trade_direction": "LONG", "qty": 30, "entry_time": a, "entry_price": 400.0,
            "exit_time": b, "exit_price": 420.0 if b else None, "exit_reason": "EOD" if b else None, "sl_price": 340.0, "state": "CLOSED" if b else "OPEN", "group_id": gid}


def fresh():
    LR._CHECKED.clear(), LR._TODAY_AT.clear(), K.asked.clear()


def marks():
    """Every file the engines and the backtests read, as it is."""
    out = {}
    for p in (DB, CORPUS / "BANKNIFTY.db", CORPUS / "SENSEX.db"):
        out[p.name] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    r = HOMEDIR / "recorder" / "NIFTY.db"
    out["recorder"] = sqlite3.connect(r).execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0] if r.exists() else 0
    return out


def full(o, sym, dd):
    """Every minute of these days once, 09:15 to 15:29, on the index and on the contract's own days."""
    want = [at(d, 9, 15) + 60 * i for d in dd for i in range(375)]
    return [b[0] for b in o["spot"]["bars"]] == want and [b[0] for b in o["legs_bars"].get(sym, [])] == want


before = marks()
print("── 1. a trade after the last download")
ROWS[:] = [row("b1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21))]
o = LR.build_live_replay("trades", "b1")
check("TC-RPLV-0002", "Beacon: BankNifty and the option stand there minute by minute, with Kite's prices",
      o.get("ok") and full(o, BN, [28]) and o["spot"]["bars"][3][4] == 62903.0 and o["legs_bars"][BN][3][4] == 483.0 and o["underlying"] == "BANKNIFTY", (o.get("error"), o.get("notes")))
check("TC-RPLV-0002", "… the entry and the exit know the index at that minute, and no note says that candles are missing",
      o.get("ok") and [m["spot"] for m in o["markers"]] == [62900.0, 62902.0] and not [n for n in o["notes"] if "no spot bars" in n or "corpus" in n], (o.get("markers"), o.get("notes")))
ROWS.append(row("s1", "SNX_V1", SX, at(28, 9, 18), at(28, 14, 11)))
o = LR.build_live_replay("trades", "s1")
check("TC-RPLV-0003", "Sphinx: the same for the Sensex and its option",
      o.get("ok") and full(o, SX, [28]) and o["spot"]["bars"][3][4] == 82103.0 and o["legs_bars"][SX][3][4] == 413.0 and o["underlying"] == "SENSEX", (o.get("error"), o.get("notes")))
check("TC-RPLV-0004", "the downloads and NIFTY's recorder are as they were: the Sphinx engine and the backtests count their days", marks() == before, (before, marks()))
K.asked.clear()
a, b = LR.build_live_replay("trades", "b1"), LR.build_live_replay("trades", "s1")
check("TC-RPLV-0005", "opened again: the same chart, and Kite is asked only for the running day, at most every 30 seconds",
      full(a, BN, [28]) and full(b, SX, [28]) and not K.asked, K.asked)

print("── 2. the strategy's chart without a trade")
ROWS.clear()
for sid, level, label in (("BB_V3", 62900.0, "BANKNIFTY"), ("SNX_V1", 82100.0, "SENSEX")):
    w = LR.build_watch(sid)
    got = [x[0] for x in w["spot"]["bars"]] if w.get("ok") else []
    check("TC-RPLV-0006", f"{label}: the last session and today, both whole",
          got == [at(d, 9, 15) + 60 * i for d in (24, 28) for i in range(375)] and not w["watch"]["stale_day"] and w["spot"]["bars"][-1][4] >= level, (w.get("error"), len(got), w.get("notes")))

print("── 3. during trading hours")
NOW[0] = at(29, 11, 0, 30)
LR.live_session = lambda now=None: True
PX.update({"SPOT:NIFTY": 25333.0, "SPOT:BANKNIFTY": 63011.0, "SPOT:SENSEX": 82222.0, BN: 501.0, SX: 433.0})
for sid, sym, px, opx in (("BB_V3", BN, 63011.0, 501.0), ("SNX_V1", SX, 82222.0, 433.0)):
    fresh()
    ROWS[:] = []
    w = LR.build_watch(sid, live=True)
    line = [x["value"] for x in w["spot"]["overlays"] if x.get("kind") == "live"] if w.get("ok") else None
    check("TC-RPLV-0007", f"{sid} without a trade: the running minute and the live price are its own index's, not NIFTY's",
          w.get("ok") and w["live"]["spot_ltp"] == px and line == [px] and w["spot"]["bars"][-1][0] == at(29, 11, 0) and w["spot"]["bars"][-1][4] == px, (w.get("error"), w.get("live"), line))
    ROWS[:] = [row("o1", sid, sym, at(29, 9, 40), None)]
    o = LR.build_live_replay("trades", "o1", live=True)
    check("TC-RPLV-0008", f"{sid} with an open trade: both charts run on to the minute of now",
          o.get("ok") and o["live"]["active"] and o["live"]["spot_ltp"] == px and o["spot"]["bars"][-1][0] == o["legs_bars"][sym][-1][0] == at(29, 11, 0)
          and o["legs_bars"][sym][-1][4] == opx and len(o["spot"]["bars"]) == 106, (o.get("error"), o.get("live"), o.get("notes")))
    left = sqlite3.connect(f"file:{LR.own_file(o['underlying'])}?mode=ro", uri=True).execute("SELECT MAX(ts) FROM backtest_candles_1m").fetchone()[0]
    check("TC-RPLV-0008", "… and the running minute is never stored", left < at(29, 11, 0), left)
    # ── READINESS_BB3_SNX_20261229 ── (TD-417, DEF-403) the bars of the cards, by the page's own route and the row of the trade table
    ind = {k: [v] for k, v in {"c": 63011.0, "st": 63400.0, "ub": 1.0, "lb": 1.0, "rsi": 1.0}.items()}
    lane = {"n": 5, "today": NS(ind=ind), "slow": None}
    pos = NS(symbol=sym, side=sym[-2:], leg="put" if sid == "BB_V3" else "morning", sl=340.0, tp=0.0, entry_px=400.0, entry_ts=at(29, 9, 40), leaving=None, carried=False)
    mgr = NS(pos=pos, LEG_WORDS={}, EXIT_WORDS={})
    eng = NS(day=date(2026, 12, 29), ds=RC.day_start(date(2026, 12, 29)), next_m=105, rules={"morning": {"out": 346}},
             live=NS(eod=365, hold={"armed": False, "arm": None}, lane_of=lambda leg: lane))
    ER._engine, ER._price = (lambda i: (eng, mgr)), (lambda s_, now: 370.0)
    m = RT._meter_slim(sid, False)["waiting"]
    check("TC-RDNS-0090", f"{sid} with an open trade: the route gives exit pressure, half way to the stop", m["meter"]["side"] in ("hold", "exit") and m["meter"]["score"] == 50
          and "50% of the way to the stop" in m["meter"]["reason"], m)
    ER._engine = lambda i: (None, None)
    ROWS[:] = []
    m = RT._meter_slim(sid, False)["waiting"]
    check("TC-RDNS-0091", f"{sid} without a trade: no more \"not wired\", but the reason why it is not known", m["meter"].get("unknown") and "not running in this app" in m["headline"] and "wired" not in m["headline"], m)
LR.live_session = lambda now=None: False
NOW[0] = at(30, 18, 0)

print("── 4. the option has expired")
SAYS = f"{BN_GONE}: no candles for 2026-12-28. Kite has none of an option that has expired; a Backfill of BANKNIFTY that reaches the day brings them"
# a BankNifty chart opened in an older version left the contract's minutes in NIFTY's recorder
c = RD.connect(RD.db_path_for(DB))
RD.write_candles(c, [r + (0, 0) for r in day(77, "BANKNIFTY", BN_OLD, "CE", 28, 300.0, 62600.0, "2026-12-29")])
c.commit()
c.close()
fresh()
ROWS[:] = [row("b2", "BB_V3", BN_OLD, at(28, 9, 17), at(28, 15, 21)), row("b3", "BB_V3", BN_GONE, at(28, 9, 17) + 7200, at(28, 15, 21))]
o = LR.build_live_replay("trades", "b2")
check("TC-RPLV-0009", "its minutes, stored where no chart looked, are taken over", o.get("ok") and full(o, BN_OLD, [28]) and o["legs_bars"][BN_OLD][0][1] == 300.0, (o.get("error"), o.get("notes")))
o = LR.build_live_replay("trades", "b3")
check("TC-RPLV-0010", "nobody has them: the index is drawn, and the chart says why the option is not",
      o.get("ok") and len(o["spot"]["bars"]) == 375 and not o["legs_bars"][BN_GONE] and len([n for n in o["notes"] if SAYS in n]) == 1, (o.get("error"), o.get("notes")))
ROWS[1]["token"] = 999                                         # as the app's own rows have it
for K.dead, what in ((None, "nothing"), ("invalid token", "'invalid token'")):
    fresh()
    said = [[n for n in LR.build_live_replay("trades", "b3")["notes"] if SAYS in n] for _ in range(2)]
    check("TC-RPLV-0010", f"… also when the row still carries the contract's token and Kite answers {what}; opened again it still says so, once", [len(x) for x in said] == [1, 1], said)
K.dead = None

print("── 5. a later download reaches that day")
candles(CORPUS / "BANKNIFTY.db", day(260105, "BANKNIFTY", "BANKNIFTYSPOT", "SPOT", 28, 62950.0) + day(9000000001, "BANKNIFTY", BN, "PE", 28, 490.0, 63200.0, "2026-12-29"))
fresh()
ROWS[:] = [row("b1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21))]
o = LR.build_live_replay("trades", "b1")
check("TC-RPLV-0011", "the download's candles are shown, each minute once", o.get("ok") and full(o, BN, [28]) and o["spot"]["bars"][3][4] == 62951.0 and o["legs_bars"][BN][3][4] == 491.0, (o.get("error"), o.get("notes")))

print("── 6. a stored backtest")
run = {"run_id": "r", "strategy_id": "SNX_V1", "underlying": "SENSEX", "config": {}, "date_from": "2026-12-23", "date_to": "2026-12-28",
       "trades": [{"id": 1, "tradingsymbol": SX, "instrument_type": "CE", "strike": 82000.0, "expiry": "2026-12-31", "direction": "LONG", "qty": 200, "entry_ts": at(28, 9, 18),
                   "entry_price": 400.0, "exit_ts": at(28, 14, 11), "exit_price": 420.0, "pnl": 4000.0, "net_pnl": 3800.0, "charges": 200.0}]}
o = RC.build_replay_for(run, 1)
check("TC-RPLV-0012", "its chart is drawn from the download only, never from the replay's own file", o.get("ok") and not o["spot"]["bars"] and not o["legs_bars"][SX], (o.get("error"), o.get("notes")))

print("── 7. after the close: the candles are kept without anybody opening a chart")
for p in (HOMEDIR / "replay").glob("*"):
    p.unlink()
NOW[0] = at(28, 15, 52)
fresh()
mine = [row("k1", "SNX_V1", SX, at(28, 9, 18), at(28, 14, 11)), row("k2", "SNX_V1", SX, at(28, 15, 15), None), row("k3", "EMC_V1", NF, at(28, 9, 18), at(28, 14, 11))]
ROWS[:] = mine
said = LR.keep_job()
own = LR.own_file("SENSEX")
n = sqlite3.connect(own).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (SX,)).fetchone()[0]
check("TC-RPLV-0013", "today's Sphinx trades: every minute of the option is there, open trade or closed; a NIFTY strategy's is left to the recorder",
      n >= 375 and {x[0] for x in K.asked} == {265, 12}, (said, n, K.asked))
NOW[0] = at(31, 18, 0)
TOKENS.pop(SX)
fresh()
o = LR.build_live_replay("trades", "k1")
check("TC-RPLV-0013", "… so its chart is whole after the contract has expired", o.get("ok") and full(o, SX, [28]), (o.get("error"), o.get("notes")))
fresh()
ROWS[:] = [row("k3", "EMC_V1", NF, at(28, 9, 18), at(28, 14, 11)), row("k4", "BB_V3", BN, at(15, 9, 18), at(15, 14, 11))]
check("TC-RPLV-0014", "no trade of the two in the last seven days: Kite is not asked at all", LR.keep_job() == [] and not K.asked, K.asked)
ROWS[:] = [row("k5", "BB_V3", BN, at(31, 9, 18), at(31, 14, 11))]
K.down = True
said = LR.keep_job()
K.down = False
LR.load_rows = lambda scope: 1 / 0
check("TC-RPLV-0014", "Kite does not answer, or the trades cannot be read: a line in the log, never an error", any("failed" in s for s in said) and any("ZeroDivisionError" in s for s in LR.keep_job()), said)
LR.load_rows = lambda scope: list(ROWS) if scope == "trades" else []
api = (Path(__file__).resolve().parents[2] / "api_server.py").read_text(encoding="utf-8")
check("TC-RPLV-0014", "the app starts that job on weekdays after the close", 'keep_job, trigger="cron", day_of_week="mon-fri", hour="15-16", minute=52' in api)

print("── 8. a machine that never made a download")
for f in ("BANKNIFTY.db", "SENSEX.db"):
    (CORPUS / f).unlink()
for p in (HOMEDIR / "replay").glob("*"):
    p.unlink()
NOW[0] = at(28, 18, 0)
TOKENS[SX] = 12
for sid, sym in (("BB_V3", BN), ("SNX_V1", SX)):
    fresh()
    ROWS[:] = [row("n1", sid, sym, at(28, 9, 17), at(28, 15, 21))]
    o, w = LR.build_live_replay("trades", "n1"), LR.build_watch(sid)
    check("TC-RPLV-0015", f"{sid}: the trade's chart and the one without a trade are there all the same",
          o.get("ok") and full(o, sym, [28]) and w.get("ok") and len(w["spot"]["bars"]) == 750, (o.get("error"), o.get("notes"), w.get("error"), len(w.get("spot", {}).get("bars", []))))

print("── 9. more than one trade")
from app.engine.bb_v3 import beacon_manager as BM          # noqa: E402
from app.engine.snx_v1 import sphinx_manager as SM         # noqa: E402
check("TC-RPLV-0016", "the group these rows carry in this test is the one the two strategies write", (BM.GROUP, SM.GROUP) == ("BB3", "SNX"), (BM.GROUP, SM.GROUP))
for p in (HOMEDIR / "replay").glob("*"):
    p.unlink()
NOW[0] = at(31, 18, 0)
for sid, sym in (("BB_V3", BN), ("SNX_V1", SX)):
    fresh()
    ROWS[:] = [row(f"t{d}", sid, sym, at(d, 9, 17), at(d, 15, 21)) for d in (17, 18, 21, 22, 23, 24, 28, 29, 30, 31)]
    o = LR.build_live_replay("trades", "t28")
    check("TC-RPLV-0016", f"{sid}: ten trades in the book, one opened: its chart shows that trade alone, on its own day",
          o.get("ok") and len(o["group"]["legs"]) == 1 and full(o, sym, [28]) and len(o["markers"]) == 2, (o.get("error"), len(o.get("group", {}).get("legs", [])), o.get("window"), o.get("notes")))
for order in (1, -1):
    for p in (HOMEDIR / "replay").glob("*"):
        p.unlink()
    fresh()
    ROWS[:] = [row("m1", "BB_V3", BN, at(28, 9, 17), at(28, 15, 21)), row("m2", "BB_V3", BN, at(29, 9, 17), at(29, 15, 21)), row("m3", "BB_V3", BN, at(31, 9, 17), None)][::order]
    LR.keep_job()
    c = sqlite3.connect(LR.own_file("BANKNIFTY"))
    have = [r[0][-2:] for r in c.execute("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') FROM backtest_candles_1m WHERE tradingsymbol=? ORDER BY 1", (BN,))]
    c.close()
    check("TC-RPLV-0017", f"the same option bought on three days ({'oldest' if order == 1 else 'newest'} first in the book): the job keeps each of the three, and not the day between", have == ["28", "29", "31"], have)

old, live = row("w1", "SNX_V1", SX, at(24, 9, 18), at(24, 14, 11)), dict(row("w2", None, BN, at(28, 9, 18), at(28, 14, 11)), strategy_id="BB_V3", trade_id="w2")   # Analytics names them so
for p in (HOMEDIR / "replay").glob("*"):
    p.unlink()
fresh()
rows_of, LR.load_rows = LR.load_rows, lambda scope: [old] if scope == "trades" else [live]
LR.keep_job()
LR.load_rows = rows_of
got = [sqlite3.connect(LR.own_file(u)).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (s,)).fetchone()[0] for u, s in (("SENSEX", SX), ("BANKNIFTY", BN))]
check("TC-RPLV-0017", "a trade that ended seven days ago is still kept, and one that is on the Analytics page only", min(got) >= 375, got)

print("── 9b. Ember: NIFTY, and Sensex on the day its own contract ends")   # ── EMBER_F_20270101 ── (TD-438) TC-EMF-0604 … 0608
from app.config import strategy_loader as SL               # noqa: E402
from app.config.fixture_emc_e import EDITION_E             # noqa: E402
SL.STRATEGY_DIR = TMP / "strategies"
SL.STRATEGY_DIR.mkdir()
SAVED = SL.STRATEGY_DIR / "EMC_V1.json"
for p in list((HOMEDIR / "replay").glob("*")):
    p.unlink()
NOW[0] = at(31, 18, 0)
fresh()
ROWS[:] = [dict(row("e1", "EMC_V1", SX, at(31, 10, 5), at(31, 14, 11)), trade_class="pause"), dict(row("e2", "EMC_V1", NF, at(28, 10, 5), at(28, 14, 11)), trade_class="trend")]
o, q = LR.build_live_replay("trades", "e1"), LR.build_live_replay("trades", "e2")
mins = lambda dd: [at(d, 9, 15) + 60 * i for d in dd for i in range(375)]      # noqa: E731
ovs = lambda w: {x.get("id") or x["label"].rsplit(" ", 1)[0]: x for x in w["spot"]["overlays"]}      # noqa: E731
check("TC-EMF-0604", "a Sensex trade of Ember opens on the Sensex chart, the session before it too, with the 5-minute averages, the index level it is sold at, and the option's minutes",
      o.get("ok") and o["underlying"] == "SENSEX" and [b[0] for b in o["spot"]["bars"]] == mins([30, 31]) and o["spot"]["bars"][3][4] == 82103.0
      and [b[0] for b in o["legs_bars"][SX]] == mins([31]) and len(ovs(o)["ema_slow"]["points"]) == 150 and 80000 < ovs(o).get("index stop", {}).get("value", 0) < 82100
      and "Ember · Pause" in o["config_brief"], (o.get("error"), o.get("notes"), o.get("config_brief")))
check("TC-EMF-0604", "… all of it kept in the replay's own file for Sensex, nothing beside the downloads",
      sqlite3.connect(LR.own_file("SENSEX")).execute("SELECT COUNT(DISTINCT tradingsymbol) FROM backtest_candles_1m").fetchone()[0] == 2 and not (CORPUS / "SENSEX.db").exists())
check("TC-EMF-0605", "a NIFTY trade of Ember opens on NIFTY's, as before", q.get("ok") and q["underlying"] == "NIFTY" and [b[0] for b in q["spot"]["bars"]] == mins([24, 28])
      and [b[0] for b in q["legs_bars"][NF]] == mins([28]) and "Ember · Trend" in q["config_brief"], (q.get("error"), q.get("notes"), q.get("config_brief")))
SAVED.write_text(json.dumps(dict(EDITION_E, lots=3)))
was = SAVED.read_bytes()
c1, note = LR.live_cfg("EMC_V1")
check("TC-EMF-0606", "a settings file of the edition before is read as the app runs it, the new rules with its lots, and is not written",
      c1.get("edition") == "F" and c1["lots"] == 3 and "sel_prem_min" not in c1 and note is None and SAVED.read_bytes() == was, (c1, note))
SAVED.unlink()
w = {}
for d in (28, 31):
    NOW[0] = at(d, 18, 0)
    fresh()
    w[d] = LR.build_watch("EMC_V1")
SAVED.write_text(json.dumps({"edition": "F", "sensex_expiry_on": False}))
w["off"] = LR.build_watch("EMC_V1")
SAVED.unlink()
ER._engine = lambda i: (NS(day=date(2026, 12, 31), live=NS(ix="N")), None)
w["engine"] = LR.build_watch("EMC_V1")
ER._engine = lambda i: (None, None)
check("TC-EMF-0607", "its chart without a trade: Sensex on the day Sensex's own weekly contract ends, else NIFTY; NIFTY too with that switch off, and what the running strategy itself trades comes first",
      {k: v.get("underlying") for k, v in w.items()} == {28: "NIFTY", 31: "SENSEX", "off": "NIFTY", "engine": "NIFTY"} and all(v["ok"] and {"ema_fast", "ema_slow"} <= set(ovs(v)) for v in w.values())
      and w[31]["spot"]["bars"][-1][4] > 80000 > w[28]["spot"]["bars"][-1][4], {k: (v.get("underlying"), v.get("error"), v.get("notes")) for k, v in w.items()})
NOW[0] = at(31, 11, 0, 30)
LR.live_session = lambda now=None: True
fresh()
ROWS[:] = []
v = LR.build_watch("EMC_V1", live=True)
ROWS[:] = [dict(row("e3", "EMC_V1", SX, at(31, 9, 50), None), trade_class="pause")]
o = LR.build_live_replay("trades", "e3", live=True)
LR.live_session = lambda now=None: False
check("TC-EMF-0608", "during trading hours both follow the live price of that index, and the averages go on into the running candle",
      v.get("ok") and v["live"]["spot_ltp"] == 82222.0 and o.get("ok") and o["live"]["spot_ltp"] == 82222.0 and o["spot"]["bars"][-1][0] == at(31, 11, 0)
      and any(x.get("provisional") for x in o["spot"]["overlays"]), (v.get("error"), v.get("live"), o.get("error"), o.get("live"), o.get("notes")))
for p in (HOMEDIR / "replay").glob("*"):
    p.unlink()
NOW[0] = at(31, 15, 52)
fresh()
ROWS[:] = [row("e4", "EMC_V1", SX, at(31, 9, 50), at(31, 10, 40)), row("e5", "EMC_V1", NF, at(29, 9, 50), at(29, 10, 40))]
said = LR.keep_job()
n = sqlite3.connect(LR.own_file("SENSEX")).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE tradingsymbol=?", (SX,)).fetchone()[0]
check("TC-EMF-0608", "after the close its Sensex option's minutes are kept like Sphinx's; its NIFTY option is left to the recorder", n >= 375 and {x[0] for x in K.asked} == {265, 12}, (said, n, K.asked))

print("── 10. NIFTY's recorder file is damaged")
for p in list((HOMEDIR / "replay").glob("*")) + list((HOMEDIR / "recorder").glob("*")):
    p.unlink()
(HOMEDIR / "recorder" / "NIFTY.db").write_bytes(b"no database " * 700)
fresh()
ROWS[:] = [row("d1", "SNX_V1", SX, at(28, 9, 17), at(28, 15, 21))]
o = LR.build_live_replay("trades", "d1")
check("TC-RPLV-0018", "the charts of the two are there all the same, and a note says what could not be read", o.get("ok") and full(o, SX, [28]) and any("could not be read" in n for n in o["notes"]), (o.get("error"), o.get("notes")))

print("── 11. the real price reader and contract list")
from app.marketdata.market_indices_state import MarketIndicesState as MI   # noqa: E402
MI._ltp.update({"NIFTY": 25000.0, "BANKNIFTY": 62000.0, "SENSEX": 82000.0})
check("TC-RPLV-0019", "each index has its own live price", [(REAL_LTP(f"SPOT:{u}") or [None])[0] for u in ("NIFTY", "BANKNIFTY", "SENSEX")] == [25000.0, 62000.0, 82000.0])
import pandas as pd                                        # noqa: E402
import app.fetcher.zerodha_instruments as ZI               # noqa: E402
ZI.load_instruments_df = lambda *a, **k: pd.DataFrame([{"instrument_token": i, "tradingsymbol": s, "name": n, "segment": g, "instrument_type": "CE", "strike": 1.0, "expiry": date(2026, 12, 31)}
    for i, s, n, g in ((1, "NIFTY26D2926000CE", "NIFTY", "NFO-OPT"), (2, BN, "BANKNIFTY", "NFO-OPT"), (3, SX, "SENSEX", "BFO-OPT"), (4, "SENSEX5026D3127000CE", "SENSEX50", "BFO-OPT"), (5, "INFY", "INFOSYS", "NSE"))])
LR._DUMP.update(by_sym=None, at=0.0)
check("TC-RPLV-0020", "the contract list holds NIFTY's, BankNifty's and the Sensex's options, no share and no Sensex 50", {k: v["token"] for k, v in REAL_DUMP().items()} == {"NIFTY26D2926000CE": 1, BN: 2, SX: 3}, REAL_DUMP())

print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
