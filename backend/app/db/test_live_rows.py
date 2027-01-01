#!/usr/bin/env python3
# backend/app/db/test_live_rows.py — LIVE_TRADES_TABLE_20261229 (TD-408)
# Every LIVE trade is written to `trades`. The app's own database code on a real file in a throw-away HOME, nothing faked.
# Run: python3 scripts/run_suites.py backend/app/db/test_live_rows.py
import os
import sqlite3
import sys
import tempfile
import time

HOME = tempfile.mkdtemp(prefix="live_rows_")
os.environ["HOME"] = HOME
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from app.db import live_rows as LR                                             # noqa: E402
from app.db import paper_trades_repo as PR                                     # noqa: E402
from app.db import trades_repo as TR                                           # noqa: E402
from app.db.migrations import runner as RN                                     # noqa: E402
from app.db.sqlite import DB_PATH, get_conn                                    # noqa: E402

assert str(DB_PATH).startswith(HOME), "never the real database"
FAILS = []


def check(tc, what, ok, got=""):
    print(("PASS " if ok else "FAIL ") + f"{tc} {what}" + ("" if ok else f"  -> {got!r}"))
    if not ok:
        FAILS.append(tc)


def one(sql, *a):
    return get_conn().execute(sql, a).fetchone()


def raises(sql, *a):
    try:
        get_conn().execute(sql, a)
        return ""
    except Exception as e:
        return str(e)


def buy(i, sid="SNX_V1", mode="LIVE", sym="SENSEX26DEC85000CE", px=100.0, lots=2, size=20, cls="morning"):
    PR.insert_paper_trade(paper_trade_id=i, strategy_name=sid, trade_mode=mode, symbol=sym, token=7, side=sym[-2:], entry_price=px, candle_ts=int(time.time()) - 60,
                          sl_price=50.0, tp_price=200.0, rr=0.0, lots=lots, lot_size=size, qty=lots * size, trade_direction="LONG", group_id=None, trade_class=cls)


# an install of 28 Dec 2026: every migration ran, the old rules of `trades`, a LIVE trade in the paper table, a LIVE condor leg in trades
keep, LR.ensure = LR.ensure, (lambda conn: False)
RN.run_migrations(get_conn())
LR.ensure = keep
old_rules = {r[0]: r[1] for r in get_conn().execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'")}
buy("old-open")
TR.insert_trade(trade_id="ic1", strategy_id="IC_V4", slot="IC_V4:L1", symbol="NIFTY26DEC26000CE", token=1, entry_price=50.0, qty=65, buy_order_id="o1",
                sl_price=0, tp_price=0, tp_mode="MANUAL", trade_direction="SHORT", group_id="g", trade_class="L1")
check("TC-LTAB-0001a", "before the upgrade a LIVE trade is stored the old way", one("SELECT COUNT(*) FROM paper_trades WHERE trade_mode='LIVE'")[0] == 1)

RN.run_migrations(get_conn())
cols = {r[1] for r in get_conn().execute("PRAGMA table_info(trades)")}
check("TC-LTAB-0001", "the start of the new version adds the columns and the view, and keeps every row",
      LR.ready(get_conn()) and {"candle_ts", "lots", "net_pnl"} <= cols and one("SELECT COUNT(*) FROM trades")[0] == 1 and one("SELECT entry_price, qty FROM trades")[:] == (50.0, 65), cols)
v = one("PRAGMA schema_version")[0]
RN.run_migrations(get_conn())
check("TC-LTAB-0002", "a second start changes nothing", one("PRAGMA schema_version")[0] == v, (v, one("PRAGMA schema_version")[0]))
check("TC-LTAB-0003", "the view has the columns of paper_trades, all of them",
      {r[1] for r in get_conn().execute("PRAGMA table_info(paper_trades)")} == {r[1] for r in get_conn().execute("PRAGMA table_info(trade_book)")})

buy("s1")
buy("p1", mode="PAPER")
r = one("SELECT * FROM trades WHERE trade_id='s1'")
check("TC-LTAB-0004", "a LIVE trade is written to trades, with its candle, side and lots, and not to paper_trades",
      r is not None and (r["strategy_id"], r["side"], r["lots"], r["qty"], r["exit_time"]) == ("SNX_V1", "CE", 2, 40, None)
      and one("SELECT COUNT(*) FROM paper_trades WHERE paper_trade_id='s1'")[0] == 0, dict(r) if r else None)
check("TC-LTAB-0005", "a PAPER trade stays in paper_trades", one("SELECT COUNT(*) FROM paper_trades WHERE paper_trade_id='p1'")[0] == 1
      and one("SELECT COUNT(*) FROM trades WHERE trade_id='p1'")[0] == 0)
b = {x["paper_trade_id"]: x["trade_mode"] + " " + x["state"] for x in get_conn().execute("SELECT * FROM trade_book")}
check("TC-LTAB-0006", "the strategy sees its paper, LIVE and older LIVE trades in one list, the condor's leg is not in it",
      b == {"old-open": "LIVE OPEN", "s1": "LIVE OPEN", "p1": "PAPER OPEN"}, b)
buy("s1b", sym="SENSEX26DEC85000CE")
check("TC-LTAB-0007", "two open parts of one buy can stand side by side", one("SELECT COUNT(*) FROM trades WHERE strategy_id='SNX_V1' AND exit_time IS NULL")[0] == 2)

PR.grow_open_trade("s1", qty=60, lots=3, entry_price=102.5, sl_price=51.25, tp_price=205.0)
r = one("SELECT * FROM trades WHERE trade_id='s1'")
check("TC-LTAB-0008", "the rest of an order joins the open trade: units, average price, stop and target", (r["qty"], r["lots"], r["entry_price"], r["sl_price"], r["tp_price"]) == (60, 3, 102.5, 51.25, 205.0), dict(r))
check("TC-LTAB-0009", "the quantity of any other strategy's LIVE leg still cannot be changed", "immutable" in raises("UPDATE trades SET qty=130 WHERE trade_id='ic1'"))

PR.close_paper_trade(paper_trade_id="s1", exit_price=120.0, exit_reason="TARGET")
r = one("SELECT * FROM trades WHERE trade_id='s1'")
from app.trading.zerodha_charges_calc import calculate_option_charges          # noqa: E402
from app.utils.fo_exchange import charge_kw                                    # noqa: E402
ch = calculate_option_charges(entry_price=102.5, exit_price=120.0, qty=60, direction="LONG", **charge_kw("SENSEX26DEC85000CE")).total_charges
check("TC-LTAB-0010", "closed: price, reason, result and the charges of its own exchange", r["state"] == "CLOSED" and r["exit_reason"] == "TARGET" and abs(r["pnl_value"] - 1050) < 1e-6
      and abs(r["total_charges"] - ch) < 1e-6 and abs(r["net_pnl"] - (1050 - ch)) < 1e-6, dict(r))
PR.close_paper_trade(paper_trade_id="s1", exit_price=1.0, exit_reason="AGAIN")
check("TC-LTAB-0011", "a second close changes nothing", one("SELECT exit_price, exit_reason FROM trades WHERE trade_id='s1'")[:] == (120.0, "TARGET"))
PR.close_paper_trade(paper_trade_id="s1b", exit_price=0.0, exit_reason="EXPIRED")
check("TC-LTAB-0012", "an option that ended at 0 can be closed; a condor's leg at 0 is refused as before",
      one("SELECT exit_price, state FROM trades WHERE trade_id='s1b'")[:] == (0.0, "CLOSED") and "Invalid exit" in raises("UPDATE trades SET exit_price=0, exit_time=1 WHERE trade_id='ic1'"))
PR.close_paper_trade(paper_trade_id="old-open", exit_price=110.0, exit_reason="EOD")
check("TC-LTAB-0013", "a LIVE trade that was open during the update is closed where it is", one("SELECT state, exit_price FROM paper_trades WHERE paper_trade_id='old-open'")[:] == ("CLOSED", 110.0))
check("TC-LTAB-0014", "a trade is found by its id in both tables", PR.get_paper_trade_by_id("s1")["net_pnl"] == one("SELECT net_pnl FROM trades WHERE trade_id='s1'")[0] and PR.get_paper_trade_by_id("p1")["trade_mode"] == "PAPER")
check("TC-LTAB-0015", "the other strategies' close is as before", TR.close_trade(trade_id="ic1", exit_price=40.0, exit_order_id="x", exit_reason="TP") is True and one("SELECT net_pnl FROM trades WHERE trade_id='ic1'")[0] is None)

# the pages: each LIVE trade once, never as paper
from app.api import closed_recent_routes as CR, telegram_api as TA, telegram_summary_data as TS, trade_history_routes as TH   # noqa: E402
TH.DB_PATH = DB_PATH
CR._db_path = lambda: str(DB_PATH)
h = [t["trade_id"] for t in TH._query_trades(None, None, None)]
check("TC-LTAB-0016", "Analytics lists every LIVE trade once and no paper trade", sorted(h) == ["ic1", "old-open", "s1", "s1b"], h)
t = next(x for x in TH._query_trades(None, None, "SNX_V1") if x["trade_id"] == "s1")
check("TC-LTAB-0017", "in the shape the page knows", (t["slot"], t["state"], t["pnl_value"], t["qty"]) == ("SNX", "CLOSED", 1050.0, 60), t)
w = []
legs = {l["id"]: l for l in CR._legs("SNX_V1", w)}
check("TC-LTAB-0018", "the strategy's panel and the Dashboard: once each, with leg, lots and net result", set(legs) == {"LIVE:old-open", "LIVE:s1", "LIVE:s1b", "PAPER:p1"}
      and legs["LIVE:s1"]["leg"] == "morning" and legs["LIVE:s1"]["lots"] == 3 and abs(legs["LIVE:s1"]["net"] - (1050 - ch)) < 1e-6 and not w, (legs, w))
ic = [l for l in CR._legs("IC_V4", [])]
check("TC-LTAB-0019", "a condor's leg keeps its name there", [l["leg"] for l in ic] == ["IC_V4:L1"], ic)
s = TA._query_today_live_summary()
check("TC-LTAB-0020", "Telegram's day summary counts them once", s["by_strategy"]["SNX_V1"]["count"] == 3 and "SNX_V1" not in TA._query_today_paper_summary()["by_strategy"], s)
buy("s2")
o = TA._query_open_live_positions() + TA._query_open_live_paper_table()
check("TC-LTAB-0021", "and an open one once", [x["strategy_id"] for x in o] == ["SNX_V1"], o)
rows = {x.strategy_id if hasattr(x, "strategy_id") else str(x): x for x in TS._live_rows()}
check("TC-LTAB-0022", "the evening card can be made from them", len(rows) >= 1, rows)

from app.execution.strategy_executor import open_live_rows                     # noqa: E402
from app.strategy import off_gate                                              # noqa: E402
check("TC-LTAB-0023", "KILL and the account switch see one open LIVE trade", open_live_rows("SNX_V1", str(DB_PATH)) == 1, open_live_rows("SNX_V1", str(DB_PATH)))
check("TC-LTAB-0024", "a strategy on OFF does not rest while it is open", off_gate.open_trades("SNX_V1") == 2, off_gate.open_trades("SNX_V1"))
from app.risk import strategy_max_loss_guard as G                              # noqa: E402
check("TC-LTAB-0025", "the daily loss limit of a LIVE strategy counts its closed LIVE trades", abs(G._today_live_pnl("SNX_V1") - (1050 - 4000)) < 1e-6, G._today_live_pnl("SNX_V1"))

buy("b1", sid="BRK_V1", sym="NIFTY26DEC26000CE", lots=1, size=65, cls="GTT:555")
from app.execution import kill_check as KC                                     # noqa: E402
check("TC-LTAB-0026", "KILL knows the stop order of Breaker's trade", KC._own_gtts("BRK_V1") == [("NIFTY26DEC26000CE", "555")], KC._own_gtts("BRK_V1"))
from app.db import paper_trade_squareoff as SQ                                 # noqa: E402
SQ.square_off_open_paper_trades()
check("TC-LTAB-0027", "the 15:25 sweep reaches Breaker's LIVE row as before, and leaves Sphinx's", one("SELECT state FROM trades WHERE trade_id='b1'")[0] == "CLOSED"
      and one("SELECT exit_time FROM trades WHERE trade_id='s2'")[0] is None)

# ── SNX_BROKER_STOP_20261229 ── the number of its stop order at Zerodha
from app.execution import kill_check as KC                                     # noqa: E402
buy("g1", lots=1)
LR.set_stop(get_conn(), "g1", "777")
own = [str(r.get("sl_order_id")) for r in TR.get_open_trades_for_strategy("SNX_V1") if r["trade_id"] == "g1"]
can_grow = raises("UPDATE trades SET qty = 40, lots = 2 WHERE trade_id='g1'")
LR.set_stop(get_conn(), "ic1", "777")
check("TC-LTAB-0035", "the stop order's number of a LIVE trade is kept in trades, where KILL reads it; the rest of its buy may still join the trade, and a condor leg is not touched",
      LR.get_stop(get_conn(), "g1") == "777" and own == ["777"] and can_grow == "" and one("SELECT sl_order_id FROM trades WHERE trade_id='ic1'")[0] is None, (own, can_grow))
PR.close_paper_trade(paper_trade_id="g1", exit_price=90.0, exit_reason="SL")
check("TC-LTAB-0036", "closed by it: price and reason stand in trades, and it is no open trade's stop any more", one("SELECT exit_price, exit_reason FROM trades WHERE trade_id='g1'")[:] == (90.0, "SL")
      and LR.get_stop(get_conn(), "g1") is None)

# the paper twin of Paper + Live
from app.risk import execution_modes as EM                                     # noqa: E402
was, EM.shadow_active = EM.shadow_active, (lambda sid: True)
buy("t1", sid="EMC_V1", sym="NIFTY26DEC26000PE", lots=1, size=65)
tw = one("SELECT paper_trade_id, state FROM paper_trades WHERE paper_trade_id LIKE 'SHD:%'")
PR.close_paper_trade(paper_trade_id="t1", exit_price=111.0, exit_reason="TP")
check("TC-LTAB-0028", "Paper + Live: the LIVE trade in trades, its paper twin in paper_trades, closed together", tw is not None and tw["state"] == "OPEN"
      and one("SELECT state, exit_price FROM paper_trades WHERE paper_trade_id=?", tw["paper_trade_id"])[:] == ("CLOSED", 111.0) and one("SELECT exit_price FROM trades WHERE trade_id='t1'")[0] == 111.0)
EM.shadow_active = was

# what may go wrong
get_conn().execute("DROP VIEW trade_book")
buy("f1")
check("TC-LTAB-0029", "without the view a LIVE trade is still stored and read, the old way; the LIVE rows of trades stay readable (a copy of the two tables, as the slippage report's export makes)",
      one("SELECT trade_mode FROM paper_trades WHERE paper_trade_id='f1'")[0] == "LIVE" and LR.book(get_conn()).startswith("(SELECT ")
      and {"f1", "t1"} <= {r[0] for r in get_conn().execute(f"SELECT paper_trade_id FROM {LR.book(get_conn())}")})
LR.ensure(get_conn())                                 # ── LIVE_DAY1_20261229 ──
buy("t3", sid="ORB_V1", sym="NIFTY26DEC26100CE", lots=1, size=65, cls=None)
check("TC-LTAB-0034", "a trade whose strategy names no leg has none in the panel and in the broker check, never its row id", [l["leg"] for l in CR._legs("ORB_V1", []) if l["id"] == "LIVE:t3"] == [None], CR._legs("ORB_V1", []))
get_conn().execute("DROP VIEW trade_book")
PR.close_paper_trade(paper_trade_id="t3", exit_price=125.0, exit_reason="EOD")
check("TC-LTAB-0033", "a LIVE trade of trades is closed there also when the view is missing at that start", one("SELECT exit_price, exit_reason FROM trades WHERE trade_id='t3'")[:] == (125.0, "EOD"))
LR.ensure(get_conn())
get_conn().execute("CREATE TRIGGER no_insert BEFORE INSERT ON trades BEGIN SELECT RAISE(ABORT, 'disk'); END")
buy("f2")
get_conn().execute("DROP TRIGGER no_insert")
check("TC-LTAB-0030", "a real position is never left out: trades refuses the row, paper_trades takes it", one("SELECT trade_mode FROM trade_book WHERE paper_trade_id='f2'")[0] == "LIVE"
      and one("SELECT COUNT(*) FROM trades WHERE trade_id='f2'")[0] == 0)
real, RN.MIGRATIONS_DIR = RN.MIGRATIONS_DIR, __import__("pathlib").Path(HOME)
(RN.MIGRATIONS_DIR / "999_rebuild.sql").write_text("CREATE TABLE p2 AS SELECT * FROM paper_trades; DROP TABLE paper_trades; ALTER TABLE p2 RENAME TO paper_trades;")
RN.run_migrations(get_conn())
check("TC-LTAB-0031", "a later migration may rebuild a table: the view steps aside and comes back", LR.ready(get_conn()) and one("SELECT COUNT(*) FROM trade_book WHERE paper_trade_id='f2'")[0] == 1)
RN.MIGRATIONS_DIR = real
new = {r[0] for r in get_conn().execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
check("TC-LTAB-0032", "no rule of trades is lost", new == set(old_rules), (new, set(old_rules)))

# ── ORDER_FAULTS_20270101 ── (DEF-435) an option whose contract ended the evening before
at_end = 1798711200
buy("x0")
buy("x1")
PR.close_paper_trade(paper_trade_id="x0", exit_price=0.05, exit_reason="EXPIRED", exit_time=at_end)
PR.close_paper_trade(paper_trade_id="x1", exit_price=0.05, exit_reason="EXPIRED")
ends = {r[0]: r[1] for r in get_conn().execute("SELECT paper_trade_id, exit_time FROM trade_book WHERE paper_trade_id IN ('x0', 'x1')")}
check("TC-LTAB-0037", "a trade is closed at the time that is given: 15:30 of the day its contract ended", ends["x0"] == at_end, ends)
check("TC-LTAB-0038", "without a time given it is closed now, as before", abs(ends["x1"] - __import__("time").time()) < 30, ends)

EM.shadow_active = lambda *x, **k: True
buy("x2")
twin = one("SELECT paper_trade_id FROM paper_trades WHERE state='OPEN' AND paper_trade_id LIKE 'SHD:%'")
PR.close_paper_trade(paper_trade_id="x2", exit_price=0.05, exit_reason="EXPIRED", exit_time=at_end)
t2 = twin and one("SELECT state, exit_time FROM paper_trades WHERE paper_trade_id=?", twin[0])[:]
check("TC-LTAB-0039", "Paper + Live: the paper twin of such a trade is closed at the same time of day, so that it is no result of today either", t2 == ("CLOSED", at_end), (twin and twin[0], t2))
EM.shadow_active = was

print("\n" + ("all passed" if not FAILS else f"FAILED: {FAILS}"))
sys.exit(1 if FAILS else 0)
