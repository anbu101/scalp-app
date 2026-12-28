# backend/app/strategy/test_off_gate.py
#
# ── OFF_REST_20261228 ── (TD-404, DEF-391, DEF-392) TC-OFFR-0001 … 0017. A strategy that is OFF with nothing open does no start
# work and opens no price connection to Kite; switched on during the day it starts without a restart; and no warm-up holds up the
# app or another strategy. The real loops run here, on real settings files and a real database in a throw-away HOME. Only Kite and
# the engines behind the loops are fakes: an engine takes WARM_S to build, as the real warm-up blocks for its history.
#
#   cd backend && PYTHONPATH=$PWD python3 app/strategy/test_off_gate.py
import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

if "SCALP_TEST_MODE" not in os.environ or str(Path.home()) == os.path.expanduser("~" + os.environ.get("USER", "")):
    os.environ["HOME"] = tempfile.mkdtemp(prefix="off_gate_")
os.environ["SCALP_TEST_MODE"] = "1"
BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

import app.engine.bb_options.bb_runtime as BB1                      # noqa: E402
import app.engine.bb_v2.bb_runtime_v2 as BB2                        # noqa: E402
import app.engine.ha_options.ha_runtime as HAR                      # noqa: E402
import app.engine.ha_options.ha_selection_loop as HAS               # noqa: E402
import app.engine.scalp_common.warmup_backfill as WB                # noqa: E402
import app.engine.scalp_v3.scalp_v3_selection_loop as V3            # noqa: E402
import app.engine.scalpv5.scalpv5_selection_loop as V5              # noqa: E402
import app.engine.selection_engine as V1                            # noqa: E402
import app.engine.tma.tma_selection_loop as T1                      # noqa: E402
import app.engine.tma2.tma2_selection_loop as T2                    # noqa: E402
import app.engine.vet.vet_selection_loop as VT                      # noqa: E402
import app.marketdata.shared_tick_feed as SF                        # noqa: E402
import app.marketdata.zerodha_tick_engine as ZE                     # noqa: E402
from app.api import fleet_ready as FR                               # noqa: E402
from app.config import strategy_loader as SL                        # noqa: E402
from app.core.engine_registry import BB_ENGINE_REGISTRY             # noqa: E402
from app.core.ha_engine_registry import HA_ENGINE_REGISTRY          # noqa: E402
from app.db.migrations.runner import run_migrations                 # noqa: E402
from app.db.sqlite import get_conn                                  # noqa: E402
from app.event_bus.audit_logger import audit_muted                  # noqa: E402
from app.license import license_state as LS                         # noqa: E402
from app.marketdata import ws_registry                              # noqa: E402
from app.trading.trade_state_manager import TradeStateManager       # noqa: E402
from app.utils import selection_persistence as SP                   # noqa: E402

try:
    from app.strategy import off_gate as G
except ImportError:                                                 # the code before this change
    G = None

FAILS, LINES, N, WARM_S = [], [], [0], 0.4


def check(tc, name, ok, seen=""):
    N[0] += 1
    line = f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(seen)[:400]}]")
    print(line)
    if not ok:
        FAILS.append(tc)
        LINES.append(line)


# ───────────────────────────── the world ─────────────────────────────
DB = get_conn()
with audit_muted():
    run_migrations(DB)
check("TC-OFFR-0001", "this test writes only into its throw-away HOME",
      str(Path.home()) in DB.execute("PRAGMA database_list").fetchone()[2] and str(SL.STRATEGY_DIR).startswith(str(Path.home())), SL.STRATEGY_DIR)

EV, BELL, QUOTES, OVERLAP, _busy = [], [], [], [], [0]
SOCKET = ("SCALP_V1", "SCALP_V3", "SCALP_V5", "TMA_V1", "TMA_V2", "VET_V1")          # own socket
RIDERS = ("BB_V1", "BB_V2", "HA_V1")                                                  # ride the shared one
ALL = SOCKET + RIDERS
KITE = NS(api_key="k", access_token="t", ltp=lambda s: QUOTES.append(s) or {})
BROKER = NS(is_ready=lambda: True, get_trade_kite=lambda: KITE, get_data_kite=lambda: KITE, get_kite=lambda: KITE,
            is_data_ready=lambda: True, is_trade_ready=lambda: True)
MAIN = threading.main_thread()


def fake_engine(sid, sock=True):
    class Eng:
        def __init__(self, *a, **k):
            _busy[0] += 1
            OVERLAP.append(_busy[0])
            EV.append(("build", sid, threading.current_thread() is MAIN))
            time.sleep(WARM_S)
            _busy[0] -= 1
            self.manager = NS()
            self.signal_engine = self._signal_engine = NS(reset_daily=lambda: None)
            self._trade_manager = NS(executor=object(), mark_live_in_trade=lambda: None)
            EV.append(("built", sid, k.get("trade_mode")))

        def start(self):
            if sock:
                EV.append(("socket", sid, None))

        def reset_watched_today(self):
            pass

        def resolve_token(self, s):
            return 1

        def subscribe_additional_tokens(self, t):
            pass
    return Eng


ROW = {"tradingsymbol": "NIFTY27105CE", "symbol": "NIFTY27105CE", "type": "CE", "instrument_type": "CE", "strike": 26000.0,
       "expiry": date(2027, 1, 5), "instrument_token": 1, "exchange": "NFO", "name": "NIFTY"}


class Selector:
    def __init__(self, **k):
        pass

    def select(self):
        QUOTES.append("select")
        return {"CE": [dict(ROW)], "PE": []}


for mod in (V1, V3, V5, HAS):
    mod.load_nifty_weekly_options = lambda **k: QUOTES.append("options") or [dict(ROW)]
    mod.OptionSelector = Selector
for mod in (V1, V3, V5):
    mod.load_nifty_weekly_universe = lambda **k: [dict(ROW)]
V1.ZerodhaTickEngine = fake_engine("SCALP_V1")
V3.ScalpV3TickEngine = fake_engine("SCALP_V3")
V5.ScalpV5TickEngine = fake_engine("SCALP_V5")
BB1.BBOptionsTickEngine = fake_engine("BB_V1", sock=False)
BB2.BBOptionsTickEngineV2 = fake_engine("BB_V2", sock=False)
HAR.HAOptionsTickEngine = fake_engine("HA_V1", sock=False)
import app.execution.executor_factory as XF                         # noqa: E402
XF.get_executor_for_strategy = BB1.get_executor_for_strategy = BB2.get_executor_for_strategy = HAR.get_executor_for_strategy = lambda sid: NS(sid=sid)
import app.engine.bb_options.futures_resolver as FUT                # noqa: E402
FUT.resolve_current_month_banknifty_fut = lambda: (99, "BANKNIFTY27JANFUT")
for m in (BB1, BB2, HAR):
    m.load_global_config = lambda: {"trade_on": True}
LS.is_usable = lambda: True
LS.license_allows_strategy = lambda sid: True
CLOCK = {"min": 10 * 60, "day": date(2026, 12, 29)}                 # a Tuesday, 10:00


def day_loop(mod, sid):
    async def inner(_z):
        EV.append(("build", sid, None))
        EV.append(("socket", sid, None))
        await asyncio.sleep(3600)
    setattr(mod, {T1: "_tma_selection_loop_inner", T2: "_tma2_selection_loop_inner", VT: "_vet_selection_loop_inner"}[mod], inner)


for _m, _s in ((T1, "TMA_V1"), (T2, "TMA_V2"), (VT, "VET_V1")):
    day_loop(_m, _s)
import app.utils.day_cycle as DC                                    # noqa: E402
DC.ist_now_min, DC.ist_today, DC._POLL_S = (lambda: CLOCK["min"]), (lambda: CLOCK["day"]), 0.05
DC._is_trading_day_safe = lambda d: True
if G:
    G.POLL_S = 0.05
    REAL_BELL, G._bell = G._bell, lambda sid, msg, late=False: BELL.append((sid, msg))
SF.POLL_WAKE_S = 0.05
LOOPS = {"SCALP_V1": lambda: V1.selection_loop("SCALP_V1", BROKER), "SCALP_V3": lambda: V3.scalp_v3_selection_loop(BROKER),
         "SCALP_V5": lambda: V5.scalpv5_selection_loop(BROKER), "BB_V1": lambda: BB1.start_bb_runtime(BROKER),
         "BB_V2": lambda: BB2.start_bb_v2_runtime(BROKER), "HA_V1": lambda: HAR.start_ha_runtime(BROKER),
         "HA_SEL": lambda: HAS.ha_selection_loop(BROKER), "TMA_V1": lambda: T1.tma_selection_loop(BROKER),
         "TMA_V2": lambda: T2.tma2_selection_loop(BROKER), "VET_V1": lambda: VT.vet_selection_loop(BROKER)}
EVERY = tuple(LOOPS)


def mode(sid, m):
    cfg = SL.load_strategy_config(sid)
    cfg["trade_execution_mode"] = m
    SL.save_strategy_config(sid, cfg)


def fresh(**modes):
    for lst in (EV, BELL, QUOTES, OVERLAP):
        lst.clear()
    V1._WS_ENGINES.clear()
    V3._ENGINE = V5._ENGINE = None
    ws_registry._WS_ENGINE_REGISTRY.clear()
    BB_ENGINE_REGISTRY.clear()
    HA_ENGINE_REGISTRY.clear()
    TradeStateManager._REGISTRY.clear()
    for t in ("trades", "paper_trades"):
        DB.execute(f"DELETE FROM {t}")
    DB.commit()
    if G:
        G.reset()
    CLOCK["min"] = 10 * 60
    for sid in ALL:
        mode(sid, modes.get(sid, "OFF"))


def got(kind):
    return sorted({s for k, s, *_ in EV if k == kind})


def play(names, script, tail=0.0):
    """Run these loops together; script(now) is awaited beside them. → the longest time the event loop stood still."""
    async def main():
        gap, stop = [0.0], [False]

        async def pulse():
            last = time.perf_counter()
            while not stop[0]:
                await asyncio.sleep(0.005)
                now = time.perf_counter()
                gap[0], last = max(gap[0], now - last), now
        p = asyncio.create_task(pulse())
        tasks = [asyncio.create_task(LOOPS[n]()) for n in names]
        await script()
        await asyncio.sleep(tail)
        for t in tasks:
            t.cancel()
        res = await asyncio.gather(*tasks, return_exceptions=True)
        stop[0] = True
        await p
        for turn in ((G._build, G._light, G._history) if G else ()):       # a warm-up under way ends before the next scene
            await asyncio.wrap_future(turn.pool.submit(int))
        return gap[0], [r for r in res if r is not None and not isinstance(r, asyncio.CancelledError)]
    with audit_muted():
        return asyncio.run(main())


def until(cond, secs=8.0):
    async def w():
        end = time.perf_counter() + secs
        while time.perf_counter() < end and not cond():
            await asyncio.sleep(0.02)
    return w


# ───────────────────────────── 1. OFF at the start ─────────────────────────────
print("── 1. OFF with nothing open: no start work, no connection")
fresh()
gap, died = play(EVERY, lambda: asyncio.sleep(1.0))
check("TC-OFFR-0001", "nine strategies on OFF: nothing is built, no socket is opened", not EV, EV)
check("TC-OFFR-0001", "… and Kite is not asked for anything", not QUOTES, QUOTES[:5])
check("TC-OFFR-0001", "… and no loop has ended", not died, died)

fresh(SCALP_V3="PAPER", TMA_V2="LIVE", VET_V1="PAPER_LIVE")
play(EVERY, until(lambda: len(got("socket")) >= 3), tail=0.4)
check("TC-OFFR-0002", "three in use (PAPER, LIVE, both): exactly those three connect", got("socket") == ["SCALP_V3", "TMA_V2", "VET_V1"], got("socket"))
check("TC-OFFR-0002", "… and nothing else is built", got("build") == ["SCALP_V3", "TMA_V2", "VET_V1"], got("build"))

print("── 2. the warm-up does not hold up the app")
fresh(**{s: "PAPER" for s in ALL})
gap, _ = play(EVERY, until(lambda: len(got("socket")) == 6 and len(got("built")) == 6, 12))
check("TC-OFFR-0003", "all nine in use: all six connections open, all engines built", got("socket") == sorted(SOCKET) and len(got("built")) == 6, (got("socket"), got("built")))
check("TC-OFFR-0003", f"six warm-ups of {WARM_S:g} s each: the app answers all the while", gap < WARM_S * 0.6, f"stood still for {gap:.2f} s")
check("TC-OFFR-0003", "… because none of them runs in the app's own thread", not any(m for k, s, m in EV if k == "build" and m), EV)
check("TC-OFFR-0003", "… and still one after the other: Kite allows three history requests a second", max(OVERLAP) == 1, OVERLAP)
first = {s: i for i, (k, s, _) in reversed(list(enumerate(EV))) if k == "build"}
last_scalp = max(i for i, (k, s, _) in enumerate(EV) if k == "built" and s.startswith("SCALP"))
check("TC-OFFR-0003", "Velvet, Timberwolf and Tomahawk start before the SCALP warm-ups are through", all(first[s] < last_scalp for s in ("TMA_V1", "TMA_V2", "VET_V1")), first)

# ───────────────────────────── 3. what stays ─────────────────────────────
print("── 3. OFF with a position left from before: started and managed as always")


def paper(sid, live=False):
    DB.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_time, entry_price, candle_ts, sl_price, tp_price, rr, lots, lot_size, qty,"
               " state, created_at) VALUES (?,?,?,'NIFTY27105CE',0,'CE',1,90,1,60,0,0,1,65,65,'OPEN',1)", (f"p-{sid}", sid, "LIVE" if live else "PAPER"))
    DB.commit()


def live(sid):
    DB.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id, sl_price, tp_price, tp_mode, state)"
               " VALUES (?,?,'S','NIFTY27105CE',0,1,90,65,'o',0,0,'MANUAL','PROTECTED')", (f"l-{sid}", sid))
    DB.commit()


for sid in ALL:
    for word, put in (("paper", paper), ("LIVE", live)):
        fresh()
        put(sid)
        play([sid], until(lambda: got("build")))
        check("TC-OFFR-0004", f"{sid} OFF with an open {word} trade starts at once", got("build") == [sid], got("build"))
OWN = {"SCALP_V3": "scalp_v3_trades", "SCALP_V5": "scalpv5_trades", "TMA_V1": "tma_trades", "TMA_V2": "tma2_trades", "VET_V1": "vet_trades"}
for sid, table in OWN.items():
    col, open_, closed = ("strategy_name", {"exit_time": None, "state": "OPEN"}, {"exit_time": 5, "state": "CLOSED"}) if sid.startswith("SCALP") else (None, {"status": "OPEN"}, {"status": "CLOSED"})
    if sid in ("TMA_V1", "TMA_V2", "VET_V1"):
        mod = __import__(f"app.engine.{ {'TMA_V1': 'tma.tma_common', 'TMA_V2': 'tma2.tma2_common', 'VET_V1': 'vet.vet_common'}[sid]}", fromlist=["x"])
        repo = next(getattr(mod, n) for n in dir(mod) if n.endswith("Repo"))()
        with audit_muted():
            getattr(repo, "ensure_schema", lambda: None)()
    seen = []
    for state in (open_, closed):
        fresh()
        DB.execute(f"DELETE FROM {table}")
        vals = dict(state)
        if col:
            vals[col] = sid
        for _, name, typ, notnull, dflt, pk in DB.execute(f"PRAGMA table_info({table})").fetchall():
            if notnull and dflt is None and name not in vals and not (pk and typ.upper() == "INTEGER"):
                vals[name] = 1 if typ.upper() in ("INTEGER", "REAL") else "x"
        if "mode" in [r[1] for r in DB.execute(f"PRAGMA table_info({table})")]:
            vals["mode"] = "PAPER"
        DB.execute(f"INSERT INTO {table} ({','.join(vals)}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))
        DB.commit()
        play([sid], lambda: asyncio.sleep(0.5))
        seen.append(got("build"))
    DB.execute(f"DELETE FROM {table}")
    DB.commit()
    check("TC-OFFR-0004", f"{sid} OFF: an open row in its own table ({table}) starts it, a closed one does not", seen == [[sid], []], seen)
fresh()
TradeStateManager._REGISTRY["SCALP_V1"] = {"CE_1": NS(in_trade=True, active_trade=NS(symbol="NIFTY27105CE"))}
play(["SCALP_V1"], lambda: asyncio.sleep(0.6))
check("TC-OFFR-0004", "SCALP_V1 OFF with a slot in a trade starts at once", got("build") == ["SCALP_V1"], got("build"))

print("── 4. in doubt it starts, as before")
fresh()
p = SL._get_strategy_path("SCALP_V3")
keep = p.read_text()
p.write_text("{ not json")
SL.DEFAULT_STRATEGY_CONFIGS["SCALP_V3"]["trade_execution_mode"], dflt = "OFF", SL.DEFAULT_STRATEGY_CONFIGS["SCALP_V3"]["trade_execution_mode"]
play(["SCALP_V3"], lambda: asyncio.sleep(0.6))
SL.DEFAULT_STRATEGY_CONFIGS["SCALP_V3"]["trade_execution_mode"] = dflt
p.write_text(keep)
check("TC-OFFR-0005", "settings that cannot be read are never taken as OFF", got("build") == ["SCALP_V3"], got("build"))
if G:
    fresh()
    real, G._db_path = G._db_path, lambda: "/nowhere/app.db"
    play(["SCALP_V3", "TMA_V2"], lambda: asyncio.sleep(0.6))
    G._db_path = real
    check("TC-OFFR-0005", "trades that cannot be read are never taken as \"nothing open\"", got("build") == ["SCALP_V3", "TMA_V2"], got("build"))

# ───────────────────────────── 5. switched on during the day ─────────────────────────────
print("── 5. switched on during the day: no restart")
for sid, to in zip(ALL, ("PAPER", "LIVE", "PAPER_LIVE", "PAPER", "LIVE", "PAPER_LIVE", "LIVE", "PAPER", "LIVE")):
    fresh()

    async def switch(sid=sid, to=to):
        await asyncio.sleep(0.3)
        EV.append(("switch", sid, None))
        mode(sid, to)
        await until(lambda: len(EV) >= 3)()
    names = [sid] + (["HA_SEL"] if sid == "HA_V1" else [])
    play(names, switch)
    want = "LIVE" if to != "PAPER" else "PAPER"
    built = [x for x in EV if x[0] == "built"]
    check("TC-OFFR-0006", f"{sid}: OFF at the start, {to} at 10:00 → it starts then, in that mode",
          [x[0] for x in EV][:2] == ["switch", "build"] and (sid not in RIDERS or built and built[0][2] == want), EV)
    check("TC-OFFR-0006", f"{sid}: … and one line in the bell says so", len([b for b in BELL if b[0] == sid]) == 1 and "starting now" in BELL[0][1], BELL)
fresh(SCALP_V3="PAPER")
play(["SCALP_V3"], until(lambda: got("socket")))
check("TC-OFFR-0006", "no such line for a strategy that was on from the start", not BELL, BELL)

fresh()
CLOCK["min"] = 14 * 60


async def late():
    await asyncio.sleep(0.3)
    CLOCK["min"] = 15 * 60 + 5
    mode("TMA_V2", "PAPER")
    await asyncio.sleep(0.5)
    EV.append(("evening", "TMA_V2", None))
    CLOCK.update(min=8 * 60 + 40, day=date(2026, 12, 30))
    await until(lambda: got("build"))()
play(["TMA_V2"], late)
CLOCK["day"] = date(2026, 12, 29)
check("TC-OFFR-0007", "Timberwolf switched on at 15:05 does not start any more that day; it does the next morning", [x[0] for x in EV] == ["evening", "build", "socket"], EV)
check("TC-OFFR-0007", "… and the bell says that", len(BELL) == 1 and "next trading morning" in BELL[0][1], BELL)

if G:
    import app.event_bus.inapp_events as IE                         # noqa: E402
    from app.event_bus import alert_words as AW                     # noqa: E402
    IE._events.clear()
    REAL_BELL("SCALP_V3", "Scenic is switched on. It is starting now and is ready in about a minute.")
    REAL_BELL("TMA_V2", "Timberwolf is switched on. It starts on the next trading morning at 08:30.", True)
    read = [[AW.words(e, admin, e["strategy_id"])[k] for k in ("title", "text")] for e in list(IE._events) for admin in (True, False)]
    check("TC-OFFR-0017", "what the bell shows, to an admin and to a standard user: the strategy is switched on, and when it starts",
          len(read) == 4 and ["Scenic" in t or "Timberwolf" in t for t, _ in read] == [True] * 4 and all(t.endswith(": switched on") for t, _ in read) and all("starting now" in x for _, x in read[:2]) and all("next trading morning" in x for _, x in read[2:]), read)

fresh(SCALP_V3="PAPER")


async def off_later():
    await until(lambda: got("socket"))()
    mode("SCALP_V3", "OFF")
    await asyncio.sleep(0.4)
play(["SCALP_V3"], off_later)
check("TC-OFFR-0008", "switched to OFF during the day it keeps its engine until the next start (a position, a KILL need it)", V3.get_manager() is not None, EV)

fresh()
SP.save_selection("SCALP_V3", [dict(ROW, expiry="2026-12-29")])
play(["SCALP_V3"], lambda: asyncio.sleep(0.4))
check("TC-OFFR-0009", "a resting strategy shows no contracts of an earlier day", SP.load_selection("SCALP_V3") == {"CE": [], "PE": []}, SP.load_selection("SCALP_V3"))

# ───────────────────────────── 6. the shared connection ─────────────────────────────
print("── 6. the shared connection follows who is in use")


class Ticker:
    MODE_FULL = "full"

    def __init__(self, *a, **k):
        self.on = 0

    def subscribe(self, t):
        pass

    def set_mode(self, m, t):
        pass

    def connect(self, threaded=True):
        self.on += 1


FEEDS = []


class Feed:
    def __init__(self, kd, tokens):
        FEEDS.append(self)
        self.started = 0
        ws_registry.register_ws_engine(self)

    def start(self):
        self.started += 1


def feed(script=lambda: asyncio.sleep(0.5), names=()):
    FEEDS.clear()

    async def both():
        t = asyncio.create_task(SF.shared_tick_feed_loop(BROKER, _build=lambda kt: [1], _feed_cls=Feed))
        await script()
        if not t.done():
            t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    play(names, both)
    return sum(f.started for f in FEEDS)


fresh()
check("TC-OFFR-0010", "SCALP_V1, BB and HA all OFF: no shared connection", feed() == 0, FEEDS)
for sid in RIDERS:
    fresh(**{sid: "PAPER"})
    check("TC-OFFR-0010", f"{sid} in use, SCALP_V1 OFF: the shared connection opens", feed() == 1, FEEDS)
fresh(SCALP_V1="PAPER", BB_V1="PAPER")
check("TC-OFFR-0010", "SCALP_V1 in use: it brings the connection itself, no second one", feed() == 0, FEEDS)
fresh()
paper("HA_V1")
check("TC-OFFR-0010", "HA OFF with an open trade: the shared connection opens, its stop is watched", feed() == 1, FEEDS)
fresh()


async def bb_on():
    await asyncio.sleep(0.3)
    FEEDS.append(NS(started=0))
    mode("BB_V2", "PAPER")
    await until(lambda: len(FEEDS) > 1)()
    await asyncio.sleep(0.1)
check("TC-OFFR-0010", "BB_V2 switched on at 10:00: the shared connection opens then", feed(bb_on) == 1 and len(FEEDS) == 2, FEEDS)

ZE.RotatingKiteTicker = Ticker
import pandas as pd                                                 # noqa: E402
DF = pd.DataFrame([{"instrument_token": 256265, "tradingsymbol": "NIFTY 50", "segment": "INDICES", "name": "NIFTY 50", "expiry": None, "strike": 0, "instrument_type": "EQ"},
                   {"instrument_token": 11, "tradingsymbol": "NIFTY27105CE", "segment": "NFO-OPT", "name": "NIFTY", "expiry": date(2027, 1, 5), "strike": 26000, "instrument_type": "CE"}])
ZE.load_instruments_df = lambda *a, **k: DF
half = []
WB_REAL = WB.run_near_atm_backfill
WB.run_near_atm_backfill = lambda **k: half.append(list(ws_registry.get_ws_engines()))
fresh()
with audit_muted():
    eng = ZE.ZerodhaTickEngine(strategy_id="SCALP_V1", kite_data=KITE, instrument_tokens=[11])
check("TC-OFFR-0011", "BB and HA never see the shared engine half built", half == [[]] and ws_registry.get_ws_engines() == [eng], half)
seen, back = [], []
BB_ENGINE_REGISTRY.append(NS(on_tick=lambda t, p, ts: seen.append(p), on_ws_reconnect=lambda: back.append(1)))
HA_ENGINE_REGISTRY.append(NS(on_tick=lambda t, p, ts: seen.append(-p), on_ws_reconnect=lambda: back.append(2)))
tick = [{"instrument_token": 256265, "last_price": 26000.0}]
with audit_muted():
    eng._on_ticks(None, tick)
    eng._on_connect(Ticker(), None)
check("TC-OFFR-0011", "alone, SCALP_V1's connection feeds BB and HA", seen == [26000.0, -26000.0] and back == [1, 2], (seen, back))
ws_registry._WS_ENGINE_REGISTRY[:] = [NS(strategy_id="SHARED_FEED"), eng]
seen.clear(), back.clear()
with audit_muted():
    eng._on_ticks(None, tick)
    eng._on_connect(Ticker(), None)
check("TC-OFFR-0011", "SCALP_V1 switched on while the shared connection runs: BB and HA get each price once", not seen and not back, (seen, back))
WB.run_near_atm_backfill = WB_REAL

fresh()
f = FR.feed_state()
check("TC-OFFR-0012", "Ready for the open: no strategy in use needs the shared feed → \"not needed\", no warning", f["state"] == "not_needed", f)
mode("BB_V1", "PAPER")
f = FR.feed_state()
check("TC-OFFR-0012", "… a strategy that needs it and has none is still \"not started\"", f["state"] == "not_started", f)

# ───────────────────────────── 7. history requests ─────────────────────────────
print("── 7. history: nothing asked twice, the live strategies first")
import app.utils.market_hours as MH                                 # noqa: E402
_days = {date(2026, 12, 25)}
MH.is_nse_holiday = lambda d: d in _days


class Today(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 28)


WB_DATE, WB.date = WB.date, Today
got_days = WB._target_days(3, include_today=True)
check("TC-OFFR-0013", "Monday after a Friday holiday: the holiday is not waited for (it had every contract fetched again)", got_days == ["2026-12-28"], got_days)
_days.clear()
check("TC-OFFR-0013", "… and a normal Friday still is", WB._target_days(3, include_today=True) == ["2026-12-25", "2026-12-28"], WB._target_days(3, include_today=True))
WB.date = WB_DATE

if G:
    WHO = []

    def slow(tag, ans=(1,)):
        WHO.append((tag, threading.current_thread() is MAIN, G.history_busy()))
        time.sleep(0.15)
        WHO.append((tag + " done", None, None))
        return list(ans)

    async def three():
        t0, gap, stop = time.perf_counter(), [0.0], []

        async def pulse():
            last = time.perf_counter()
            while not stop:
                await asyncio.sleep(0.005)
                gap[0], last = max(gap[0], time.perf_counter() - last), time.perf_counter()
        p = asyncio.create_task(pulse())
        r = await asyncio.gather(*(G.history(slow, t) for t in ("TMA_V1", "TMA_V2", "VET_V1")))
        stop.append(1)
        await p
        return r, gap[0]
    r, gap = asyncio.run(three())
    check("TC-OFFR-0014", "the three morning warm-ups run one after the other, beside the app", [w[0] for w in WHO] == ["TMA_V1", "TMA_V1 done", "TMA_V2", "TMA_V2 done", "VET_V1", "VET_V1 done"]
          and not any(w[1] for w in WHO) and gap < 0.1 and r == [[1]] * 3, (WHO, gap))
    order = []

    def fill():
        for i in range(4):
            G.history_yield()
            order.append("fill")
            time.sleep(0.02)

    def first_():
        order.append("LIVE")
        time.sleep(0.3)
        order.append("LIVE done")
        return [1]

    async def mix():
        t = threading.Thread(target=fill)
        h = asyncio.create_task(G.history(first_))
        await asyncio.sleep(0.05)
        t.start()
        await h
        await asyncio.to_thread(t.join)
    asyncio.run(mix())
    check("TC-OFFR-0014", "the SCALP history fill waits while Timberwolf or Velvet asks for its history", order[:2] == ["LIVE", "LIVE done"] and order[2:] == ["fill"] * 4, order)
    calls = []
    G.RETRY_S = 0.05
    r = asyncio.run(G.history(lambda: calls.append(1) or ([7] if len(calls) > 1 else None)))
    check("TC-OFFR-0014", "a refused history request is asked once more after a moment, not after a minute", r == [7] and len(calls) == 2, (r, calls))
    calls.clear()
    r = asyncio.run(G.history(lambda: calls.append(1) or None))
    check("TC-OFFR-0014", "… and only once: then the strategy's own retry takes over", r is None and len(calls) == 2, (r, calls))

    def boom():
        raise RuntimeError("kite")
    try:
        asyncio.run(G.history(boom))
        r = "no error"
    except RuntimeError as e:
        r = str(e)
    check("TC-OFFR-0014", "an error reaches the strategy as before, and the turn is given back", r == "kite" and not G.history_busy(), r)

print("── 8. nobody goes around it")
SRC = {str(f.relative_to(BACKEND / "app")): f.read_text(encoding="utf-8") for f in (BACKEND / "app").rglob("*.py") if not f.name.startswith("test_") and "backtest" not in f.parts}
makes = sorted(n for n, t in SRC.items() if re.search(r"^[^#\n]*\bRotatingKiteTicker\(|^[^#\n]*\bKiteTicker\(", t, re.M) and not re.search(r"class \w*KiteTicker\b", t))
KNOWN = {"engine/scalp_v3/scalp_v3_tick_engine.py": "engine/scalp_v3/scalp_v3_selection_loop.py", "engine/scalpv5/scalpv5_tick_engine.py": "engine/scalpv5/scalpv5_selection_loop.py",
         "marketdata/zerodha_tick_engine.py": "engine/selection_engine.py", "marketdata/shared_tick_feed.py": "marketdata/shared_tick_feed.py",
         "engine/tma/tma_tick_engine.py": "engine/tma/tma_selection_loop.py", "engine/tma2/tma2_tick_engine.py": "engine/tma2/tma2_selection_loop.py"}
check("TC-OFFR-0015", "every place that opens a price connection is known here", makes == sorted(KNOWN), makes)
check("TC-OFFR-0015", "… and the loop that starts it asks the gate first", all("off_gate" in SRC[n] for n in [*KNOWN.values(), "engine/vet/vet_selection_loop.py"]),
      [n for n in KNOWN.values() if "off_gate" not in SRC[n]])
if G:
    fresh()
    names = {sid for sid in ALL}
    check("TC-OFFR-0016", "every one of these strategies can be asked; the answer for OFF and flat is \"may rest\"", all(G.must_run(s) == "" for s in names), [G.must_run(s) for s in names])
    mode("SCALP_V3", "LIVE")
    check("TC-OFFR-0016", "… and the reason to run is given in words", "LIVE" in G.must_run("SCALP_V3"), G.must_run("SCALP_V3"))

print("\n" + "\n".join(LINES[:20]))                                  # the runner shows the last lines only
print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
