#!/usr/bin/env python3
# backend/app/utils/test_emc_places.py
#
# ── EMBER_F_20270101 ── (TD-438) TC-EMF-0628 … 0639. Ember, Edition F, buys NIFTY options, and Sensex options on the day Sensex's own
# weekly contract ends: the first strategy of this app that trades on both exchanges. Its rows, paper and real, go through the places
# outside its own folder with one contract of each. (test_snx_places.py asks the same places about one Sensex contract by its name.)
# Throw-away HOME, no network, no broker.
#
#   python3 scripts/run_suites.py backend/app/utils/test_emc_places.py
import importlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

TMP = Path(tempfile.mkdtemp(prefix="emc_places_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
os.environ.setdefault("SCALP_TEST_MODE", "1")
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[1]
sys.path.insert(0, str(APP.parent))

FAILS, DONE = [], [0]


def check(tc, name, cond, detail=""):
    DONE[0] += 1
    print(f"  {'PASS' if cond else 'FAIL'}  {tc} {name}" + ("" if cond else f"  -> {str(detail)[:900]}"))
    if not cond:
        FAILS.append(tc)


def tried(fn, *a, **k):
    """The answer, or the error as text: one broken place must not hide the others."""
    try:
        return fn(*a, **k)
    except Exception as e:
        return f"{type(e).__name__}: {e}"


S = "EMC_V1"
SX, NF = "SENSEX2710785100PE", "NIFTY2710526000CE"      # Sensex's week of Thursday 7 Jan 2027 (25 units a lot from then on), NIFTY's of Tuesday 5 Jan
BUY, SELL, LOTS = 400.0, 450.0, 10
SIZE = {SX: 25, NF: 65}

try:
    print("── 1. Ember in every list of strategies")
    from app.api import fleet_today_routes as FT, setup_routes as SR, strategy_visibility_routes as SV, telegram_api as TG
    from app.backtest.replay import live_replay as LR, waiting as WT
    from app.backtest.report import report_engine as RE
    from app.config import account_bindings as AB, lots_whitelist as LW, strategy_display as SD, strategy_loader as SL
    from app.db import paper_trade_squareoff as SQ
    from app.execution import executor_factory as EF, kill_check as KC, kill_switch as KS, no_answer as NA, order_notes as ON
    from app.license import license_state as LS
    from app.monitor import tap as TAP
    from app.parity import parity_core as PC
    from app.recon import stop_audit as SA
    from app.services import still_working as SW
    from app.strategy.strategy_registry import STRATEGIES
    from app.trust import trust_live as TL
    where = {"registry": S in STRATEGIES and STRATEGIES[S]["enabled"], "names": SD.STRATEGY_DISPLAY.get(S) == ("EMC V1", "Ember"), "settings": S in SL.DEFAULT_STRATEGY_CONFIGS,
             "lots": LW.LOTS_PATHS.get(S) == ["lots"], "Dashboard and Fleet": S in FT.FLEET_IDS, "hidden when OFF": S in SV.IDS, "Setup": S in SR.ORDER,
             "Telegram switches": S in TG._ALL_STRATEGY_IDS, "KILL": S in KS.KILL_STRATEGIES and S in KS._VERIFIERS, "KILL's second look": S in KC.ONE_LEG,
             "still working": S in SW.RULES, "nothing held after the close": SW._should_be_flat(S) is True, "closing job": SW.CLOSING_JOBS.get("emc_v1_eod_backstop") == (S,),
             "evening comparison": PC.SUPPORTED.get(S) == "Ember", "fills by price only": S in TL.PRICE_ONLY, "one option a trade": S in LR.ONE_OPTION, "readiness": S in WT.EXPLAINERS,
             "report's file name": "EMC" in json.dumps({k: v for k, v in vars(RE).items() if isinstance(v, dict) and S in v}, default=str)}
    check("TC-EMF-0628", "Ember is in every list a strategy of its kind has to be in", all(where.values()), [k for k, v in where.items() if not v])
    same = {"its own number for its order": ON.FOLLOWS, "an alert says itself which book it is about": TAP.SAYS_ITS_MODE, "its stop stands at Zerodha": SA.BOUGHT_AT_BROKER,
            "Account 1 only": AB.ZERODHA_ONLY_STRATEGIES, "asked by KILL like Sphinx": KS._SNX_LIKE, "its rows are its own": SQ.OVERNIGHT_EXEMPT_STRATEGIES}
    check("TC-EMF-0629", "it sends its real orders with Sphinx's code, so it stands beside Sphinx and Beacon in the lists that go with it, and not among those that try a sale only once",
          all({S, "SNX_V1", "BB_V3"} <= set(v) for v in same.values()) and S not in NA.ONE_SHOT, [k for k, v in same.items() if not {S, "SNX_V1", "BB_V3"} <= set(v)] or NA.ONE_SHOT)

    print("── 2. its trades in the real tables, one contract of each exchange, paper and real")
    from app.api import closed_recent_routes as CR, telegram_summary_data as TS
    from app.db import paper_trades_repo as PT
    from app.db.migrations.runner import run_migrations
    from app.db import sqlite as DB
    from app.event_bus.audit_logger import audit_muted
    from app.jobs import eod_safety as ES
    from app.marketdata.ltp_store import LTPStore
    from app.recon import recon_core as RX
    from app.recorder import rec_pull as RP
    from app.trading import zerodha_charges_calc as ZC
    from app.utils import fo_exchange as FX
    book = TMP / "book.db"
    con = sqlite3.connect(book, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    with audit_muted():
        run_migrations(con)
    keep_conn = (PT.get_conn, SQ.get_conn, DB.get_conn, TS.get_conn)
    PT.get_conn = SQ.get_conn = DB.get_conn = TS.get_conn = lambda: con
    CR._db_path = FT._db_path = lambda: str(book)
    PT._shadow = None
    now = int(time.time())

    def buy(i, sym, mode, sid=S, leg="trend"):
        PT.insert_paper_trade(paper_trade_id=i, strategy_name=sid, trade_mode=mode, symbol=sym, token=777, side=sym[-2:], entry_price=BUY, candle_ts=now - 60, sl_price=280.0,
                              tp_price=0, rr=0, lots=LOTS, lot_size=SIZE[sym], qty=LOTS * SIZE[sym], trade_direction="LONG", group_id="EMC", trade_class=leg)

    def row(i):
        r = con.execute("SELECT state, exit_price, exit_reason, exchange_charges, total_charges, net_pnl FROM trade_book WHERE paper_trade_id = ?", (i,)).fetchone()
        return tuple(r) if r else None

    cost = {s: ZC.calculate_option_charges(entry_price=BUY, exit_price=SELL, qty=LOTS * SIZE[s], **FX.charge_kw(s)) for s in (SX, NF)}
    net = {s: round((SELL - BUY) * LOTS * SIZE[s] - cost[s].total_charges, 2) for s in (SX, NF)}
    rate = {s: cost[s].exchange_charges / ((BUY + SELL) * LOTS * SIZE[s]) for s in (SX, NF)}
    for i, (sym, mode) in enumerate(((SX, "PAPER"), (NF, "PAPER"), (SX, "LIVE"), (NF, "LIVE"))):
        buy(f"r{i}", sym, mode, leg="morning" if sym == SX else "turn")
    real = {r[0]: r[1] for r in con.execute("SELECT trade_id, symbol FROM trades")}
    check("TC-EMF-0630", "real trades stand in the table of real trades, paper ones in the paper table", real == {"r2": SX, "r3": NF}
          and [r[0] for r in con.execute("SELECT paper_trade_id FROM paper_trades ORDER BY paper_trade_id")] == ["r0", "r1"], real)

    class Kite:
        def positions(self):
            of = lambda s: {"tradingsymbol": s, "quantity": LOTS * SIZE[s], "product": "NRML", "exchange": "BFO" if s == SX else "NFO"}   # noqa: E731
            return {"net": [of(SX), of(NF)], "day": []}

    qty, who, unread = tried(RX.app_book, [S])
    there = tried(RX.broker_book, Kite())
    check("TC-EMF-0631", "the check against Zerodha counts an open real trade of each exchange on both sides (250 units of Sensex, 650 of NIFTY) and no paper trade",
          qty == {SX: 250, NF: 650} == {s: there.get(s) for s in (SX, NF)} and who == {SX: {S: 250}, NF: {S: 650}} and not unread, (qty, who, unread, there))
    today = date.fromtimestamp(now)
    got = [tried(RP.app_contracts, today, n) for n in ("SENSEX", "NIFTY", "BANKNIFTY")]
    check("TC-EMF-0632", "the evening's recorder keeps the candles of what Ember held: the Sensex option with Sensex's, the NIFTY one with NIFTY's", got == [{SX}, {NF}, set()], got)

    print("── 3. what is still open late in the day, or from an earlier session")
    # its own engine sells it (15:01, tried again until it is gone), its own job looks at 15:17, and the next start takes it up: a real option that is still
    # held must not be written off as sold by the sweeps for the strategies that hold nothing back
    buy("o1", NF, "PAPER", sid="ORB_V1")
    for s in (SX, NF):
        LTPStore.update(s, SELL)
    told = []
    ES._notify_critical_safe = lambda m, sid="": told.append(m)
    from app.utils import market_hours as MH
    was_day, MH.is_trading_day = MH.is_trading_day, (lambda *a: True)
    with audit_muted():
        SQ.square_off_open_paper_trades()
        swept = [row(f"r{i}")[0] for i in range(4)] + [row("o1")[0]]
        ES.eod_open_row_watchdog_job()
        was_night, ES._ist_midnight_epoch_today = ES._ist_midnight_epoch_today, (lambda: now + 3600)       # (the next morning: midnight lies after the buys)
        ES.boot_close_stale_paper_rows()
    MH.is_trading_day, ES._ist_midnight_epoch_today = was_day, was_night
    left = [row(f"r{i}")[0] for i in range(4)]
    check("TC-EMF-0633", "the 15:25 sweep, the 15:35 look and the start on the next morning leave Ember's open trades alone, real and paper (the sweep still closes Outrider's)",
          swept == ["OPEN"] * 4 + ["CLOSED"] and left == ["OPEN"] * 4 and not told, (swept, left, told))

    print("── 4. sold: the charges of the right exchange")
    for i in range(4):
        PT.close_paper_trade(paper_trade_id=f"r{i}", exit_price=SELL, exit_reason="READING")
    got = [row(f"r{i}") for i in range(4)]
    want = [("CLOSED", SELL, "READING", round(cost[s].exchange_charges, 2), cost[s].total_charges, net[s]) for s in (SX, NF, SX, NF)]
    check("TC-EMF-0634", "a Sensex trade is booked with BSE's 0.0325 % of the premium, a NIFTY one with NSE's 0.03553 %, paper and real alike",
          got == want and abs(rate[SX] - 0.000325) < 1e-6 and abs(rate[NF] - 0.0003553) < 1e-6, (got, want, rate))
    for i in range(2):
        PT.reprice_closed_paper_trade(f"r{i}", SELL, 440.0)
    fresh = {s: ZC.calculate_option_charges(entry_price=BUY, exit_price=440.0, qty=LOTS * SIZE[s], **FX.charge_kw(s)).total_charges for s in (SX, NF)}
    legs = {x["id"]: x for x in tried(FT._legs_for, S, [])}
    check("TC-EMF-0635", "… and again when a paper price is corrected later; the Dashboard shows the four with these charges, the way in as the leg",
          [round(row(f"r{i}")[4], 2) for i in range(2)] == [round(fresh[SX], 2), round(fresh[NF], 2)] and set(legs) == {"PAPER:r0", "PAPER:r1", "LIVE:r2", "LIVE:r3"}
          and [round(legs[f"LIVE:r{i}"]["charges"], 2) for i in (2, 3)] == [round(cost[s].total_charges, 2) for s in (SX, NF)] and legs["LIVE:r2"]["leg"] == "morning", (legs, fresh))
    card = [r for r in tried(TS._live_rows) if "Ember" in json.dumps(r.__dict__, default=str)]
    sum_ = net[SX] + net[NF]
    check("TC-EMF-0636", "the evening card in Telegram has one line for Ember under Live: both trades, each with the charges of its exchange",
          len(card) == 1 and any(isinstance(v, float) and abs(v - sum_) < 0.05 for v in card[0].__dict__.values()), ([r.__dict__ for r in card], sum_))
    PT.get_conn, SQ.get_conn, DB.get_conn, TS.get_conn = keep_conn

    print("── 5. the licence, and the account its orders go to")
    keep = (LS.LICENSE_STATUS, LS.ENTITLEMENTS)
    LS.LICENSE_STATUS, may = next(iter(LS._USABLE)), []
    for ent in (["*"], ["VET_V1", S], ["VET_V1", "TMA_V2"]):
        LS.ENTITLEMENTS = {"strategies": ent, "ui_level": "standard"}
        may.append(LS.license_allows_strategy(S))
    LS.LICENSE_STATUS, LS.ENTITLEMENTS = keep
    AB.load_bindings = lambda: {S: "ANGELONE", "ORB_V1": "ANGELONE"}
    from app.execution import broker_truth as BT
    from app.execution.strategy_executor import StrategyExecutor
    from app.risk import account_guard as AG
    ex = tried(EF.get_executor_for_strategy, S)
    check("TC-EMF-0637", "a licence that names Ember runs it, one that does not does not; its orders go to Account 1 (Angel One knows no Sensex contract), whatever the file of an earlier version says",
          may == [True, True, False] and S not in AB.BINDABLE_STRATEGIES and AB.resolve_broker(S) == EF.get_broker_for_strategy(S) == "ZERODHA" and AB.resolve_broker("ORB_V1") == "ANGELONE"
          and isinstance(ex, StrategyExecutor) and ex.broker == "ZERODHA", (may, AB.resolve_broker(S), ex))
    sent, said, was = [], [], AG.refuse_order
    AG.refuse_order = lambda sid, side, sym: "no new trades today (pressed at 10:00)" if sid == S else None
    if isinstance(ex, StrategyExecutor):
        ex._routers["ZERODHA"] = NS(place_buy=lambda *a, **k: sent.append(a))
    for s in (SX, NF):
        try:
            ex.place_buy(s, 1, LOTS * SIZE[s])
            said.append("sent")
        except BT.OpenRefused as e:
            said.append(str(e))
        except Exception as e:
            said.append(f"{type(e).__name__}: {e}")
    AG.refuse_order = was
    from app.event_bus import alert_words as AW

    def say(sym, admin):
        x = AW._said([{"id": 1, "ts": 1000.0, "event_type": "ALERT", "strategy_id": S, "symbol": "", "side": None, "mode": "paper", "entry_price": None, "exit_price": None,
                       "pnl": None, "severity": "warning", "code": "LATE_EXIT", "message": f"{sym} sold late"}], admin)[0]
        return f"{x['title']} | {x['text']}"

    bell = [tried(say, s, a) for a in (True, False) for s in (SX, NF)]
    check("TC-EMF-0638", "\"no new trades today\" pressed: a real buy on either exchange is refused and nothing reaches Zerodha; the bell writes both contracts in words, for an admin with the strategy's number",
          not sent and len(said) == 2 and all("no new trades today" in x for x in said) and all(b.startswith("Ember EMC V1: ") for b in bell[:2]) and all(b.startswith("Ember: ") for b in bell[2:])
          and all("SENSEX 85100 PE 7 Jan" in b for b in bell[::2]) and all("NIFTY 26000 CE 5 Jan" in b for b in bell[1::2]), (sent, said, bell))

    print("── 6. the names the app starts it by, and what goes into the app")
    api = (APP / "api_server.py").read_text(encoding="utf-8")
    asked = [m for m in re.findall(r"from (app\.\S+) import (\w+)", api) if "emc" in m[0] or "ember" in m[0]]
    lost = [f"{mod}.{n}" for mod, n in asked if not hasattr(tried(importlib.import_module, mod), n)]
    RT = tried(importlib.import_module, "app.engine.emc.emc_runtime")
    lost += [f"emc_runtime.{n}" for n in ("_MANAGER", "get_emc_manager", "get_emc_engine", "emc_v1_runtime") if not hasattr(RT, n)]
    paths = [getattr(r, "path", "") for r in getattr(getattr(tried(importlib.import_module, "app.api.emc_state_routes"), "router", None), "routes", [])]
    lost += [p for p in ("/api/emc_v1/state", "/api/emc_v1/square_off") if p not in paths]
    job = re.search(r"emc_live_eod_job, trigger=\"cron\", hour=15, minute=17,\s+id=\"emc_v1_eod_backstop\"", api)
    mods = lambda *p: [".".join(("app", *p, f.stem)) for f in sorted(APP.joinpath(*p).glob("e*.py"))]      # noqa: E731
    need = mods("engine", "emc") + [m for m in mods("backtest", "emc") if ".ember_" in m] + ["app.api.emc_state_routes", "app.jobs.emc_live_eod", "app.backtest.emc.backtest_emc_runner"]
    gone = ["app.engine.emc.emc_engine", "app.engine.emc.emc_live_core", "app.engine.emc.emc_manager"]      # the live files of the editions before
    for f, times in {"desktop/build-scalp.sh": 2, ".github/workflows/build-release.yml": 3}.items():
        words = re.findall(r"app\.[\w.]+", (REPO / f).read_text(encoding="utf-8"))
        lost += [f"{f}: {m} {words.count(m)}x" for m in need if words.count(m) != times] + [f"{f}: {m} is gone" for m in gone if m in words]
    check("TC-EMF-0639", "the app finds Ember's route, engine and 15:17 job by the names it starts them by, and both build scripts stop when one of its modules is missing from the finished app",
          len(asked) == 3 and job and len(need) >= 13 and not lost, (asked, bool(job), len(need), lost))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
if FAILS:
    print(f"FAILED {len(FAILS)} of {DONE[0]}: {FAILS}")
    sys.exit(1)
print(f"ALL {DONE[0]} CHECKS PASSED")
