# backend/app/risk/test_account_guard.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-338, TD-339) the account loss limit, "no new trades today" and
# "close everything": the module itself (app/risk/account_guard.py) and its routes. Real SQLite rows,
# the real leg readers of the Fleet feed, the real KILL switch with fake strategies behind it; only the
# clock, the prices and the broker quote are faked. The strategies are in
# app/engine/test_account_guard_fleet.py.
#   TC-ACCG-0001…0008  the state: end of day, holiday, lift, restart, damaged / unreadable file
#   TC-ACCG-0010…0016  limits: checks, storage, nothing set = nothing done
#   TC-ACCG-0020…0034  today's figure and the levels
#   TC-ACCG-0040…0051  close everything, routes, /resume wording
#   TC-ACCG-0171…0173  a closed trade without an exit price
#   TC-ACCG-0177…0188  Kite confirms the price first; closing that cannot start; the blind timer; an unread file
#   TC-ACCG-0191  Kite's quote as it really comes
# Run:  python3 scripts/run_suites.py backend/app/risk/test_account_guard.py
import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.risk import account_guard as AG                      # noqa: E402
from app.api import closed_recent_routes as CR                # noqa: E402
from app.api import fleet_today_routes as F                   # noqa: E402
from app.api import trade_history_routes as H                 # noqa: E402
from app.api import telegram_api as TG                        # noqa: E402
from app.event_bus import inapp_events as EV                  # noqa: E402
from app.execution import broker_truth as BT                  # noqa: E402
from app.execution import kill_check as KC                    # noqa: E402
from app.execution import kill_switch as KS                   # noqa: E402
from app.execution import order_notes as ON                   # noqa: E402
from app.utils import market_hours as MH                      # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PAGES, BELLS = [], [], []
TMP = Path(tempfile.mkdtemp(prefix="accg_"))
CLOCK = [datetime(2026, 12, 17, 10, 0, tzinfo=IST)]            # a Thursday; 25 Dec 2026 (Fri) is a holiday
MARKS, KITE_CLOSE, KITE_CALLS = {}, {}, []

MH._now_ist = lambda: CLOCK[0]
TG.notify_critical = lambda d: PAGES.append((d.get("severity"), d["message"]))
EV.record_alert = lambda code, msg, severity="warning", strategy_id="", symbol="", mode="live": BELLS.append((code, strategy_id, msg))
AG._spawn = lambda fn: fn()
AG._quote_closes = lambda syms: (KITE_CALLS.append(list(syms)), {s: KITE_CLOSE[s] for s in syms if s in KITE_CLOSE})[1]
QUOTES, ASKED = {}, []                                         # Kite's own quote; without an entry it agrees with the mark


def quote_now(syms):
    ASKED.append(list(syms))
    out = {}
    for s in syms:
        px = F._mark(s, int(CLOCK[0].timestamp()))[0]
        q = QUOTES.get(s, {"last": px, "bid": px, "ask": px, "traded": 0})
        if q:
            out[s] = {"last": 0.0, "bid": 0.0, "ask": 0.0, "traded": 0, **q}
    return out


class Agrees:
    """The broker that KILL looks at (execution/kill_check.py): its positions are what the trade book says."""

    def get_orders(self): return []

    def get_gtts_or_none(self): return []

    def get_open_positions_or_none(self): return self.get_positions_raw_or_none()["net"]

    def get_positions_raw_or_none(self):
        net = {}
        for sym, _, q in KC._legs(*F.FLEET_IDS) or []:
            net[sym] = net.get(sym, 0) + q
        return {"net": [{"tradingsymbol": s, "exchange": "NFO", "quantity": q, "day_buy_quantity": 0, "day_sell_quantity": 0} for s, q in net.items()], "day": []}


KC._ex = lambda sid: Agrees()


def short_waits(k=20.0):
    """KILL's looks with every wait k times shorter."""
    for n in ("ORDER_WAIT_OPEN_S", "LEFT_WAIT_S", "GRACE_S", "CALM_S", "ASK_AGAIN_S", "FRESH_S", "POLL_S", "LOOK_S"):
        setattr(KC, n, getattr(KC, n) / k)
    KC.WAIT = {w: s / k for w, s in KC.WAIT.items()}
    KC.LEGS_WAIT_S = tuple(s / k for s in KC.LEGS_WAIT_S)
    ON.AFTER_KILL_S, ON.RECENT_S = ON.AFTER_KILL_S / k, ON.RECENT_S / k


short_waits()
REAL_QUOTE, AG._quote_now = AG._quote_now, quote_now
REAL_MARK = F._mark
F._mark = lambda sym, now: ((MARKS[sym][0], now, False) if len(MARKS[sym]) == 2 else MARKS[sym]) if sym in MARKS else (None, None, False)
F._market_open = lambda: True


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:500]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def at(y=2026, mo=12, d=17, hh=10, mm=0, ss=0):
    CLOCK[0] = datetime(y, mo, d, hh, mm, ss, tzinfo=IST)
    return int(CLOCK[0].timestamp())


N = [0]


def fresh(keep_file=False):
    """A new process on a new day-book."""
    N[0] += 1
    if not keep_file:
        AG.STATE_PATH = TMP / f"state{N[0]}" / "account_guard.json"
        db = str(TMP / f"book{N[0]}.db")
        CR._db_path = lambda: db
        H.DB_PATH = db
        with sqlite3.connect(db) as c:
            c.executescript("""
            CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, trade_mode TEXT, symbol TEXT,
              trade_direction TEXT, qty INTEGER, lots INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT,
              entry_time INTEGER, exit_time INTEGER, state TEXT, pnl_value REAL, total_charges REAL, net_pnl REAL,
              group_id TEXT, trade_class TEXT);
            CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT,
              qty INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER,
              exit_time INTEGER, state TEXT);
            CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
              tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL,
              sl REAL, tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL,
              sell_gtt_id TEXT);""")
        MARKS.clear(), KITE_CLOSE.clear(), KITE_CALLS.clear(), F._rest_confirmed.clear(), QUOTES.clear(), ASKED.clear()
    AG._reset_for_tests()
    ON._reset_for_tests(), KC._reset_for_tests(), BT.reset_app_orders()
    PAGES.clear(), BELLS.clear()


def live(sid, sym, direction, ent, ent_ts, ext=None, ext_ts=None, qty=65):
    N[0] += 1
    with sqlite3.connect(CR._db_path()) as c:
        c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"t{N[0]}", sid, "L1", sym, direction, qty, ent, ext, "SL" if ext_ts else None, ent_ts, ext_ts,
                   "CLOSED" if ext_ts else "PROTECTED"))


def booked(sid, mode, sym, direction, ent, ent_ts, ext=None, ext_ts=None, qty=65, charges=50.0):
    N[0] += 1
    g = None if ext is None else (ent - ext if direction == "SHORT" else ext - ent) * qty
    with sqlite3.connect(CR._db_path()) as c:
        c.execute("INSERT INTO paper_trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"p{N[0]}", sid, mode, sym, direction, qty, 1, ent, ext, "SL" if ext_ts else None, ent_ts, ext_ts,
                   "CLOSED" if ext_ts else "OPEN", g, None if g is None else charges,
                   None if g is None else g - charges, None, "L1"))


def run_minutes(n, hh=10, mm=0, d=17):
    """n evaluations, a minute apart."""
    for i in range(n):
        at(d=d, hh=hh + (mm + i) // 60, mm=(mm + i) % 60)
        AG.evaluate()


# ── the state ──────────────────────────────────────────────────────────────
def t_state():
    fresh()
    at(d=17, hh=11, mm=42)
    check("TC-ACCG-0001 with nothing set, no trade is refused and no file is written",
          AG.no_new_trades() is None and not AG.STATE_PATH.exists() and AG.status()["stopped"] is False)
    AG.stop_new_trades("loss")
    s = AG.status()
    check("TC-ACCG-0002 the state says when and by what",
          s["stopped"] and s["text"] == "No new trades today, set at 11:42 by the loss limit", s)
    at(d=17, hh=15, mm=0)
    AG.stop_new_trades("button")
    check("TC-ACCG-0002b pressing Stop later the same day keeps the first time and reason",
          AG.status()["text"].endswith("set at 11:42 by the loss limit"), AG.status()["text"])
    fresh(keep_file=True)
    check("TC-ACCG-0003 an app restart the same day keeps it", bool(AG.no_new_trades()), AG.status())
    at(d=17, hh=23, mm=59)
    check("TC-ACCG-0004 it holds until midnight", bool(AG.no_new_trades()))
    at(d=18, hh=0, mm=1)
    check("TC-ACCG-0004b and ends by itself when the next trading day starts", AG.no_new_trades() is None)
    fresh()
    at(d=24, hh=14, mm=0)                                      # Thu; Fri 25 is a holiday, then the weekend
    AG.stop_new_trades("button")
    held = []
    for d in (25, 26, 27):
        at(d=d, hh=12)
        held.append(bool(AG.no_new_trades()))
    check("TC-ACCG-0005 over a holiday and a weekend it holds until the next TRADING day", held == [True] * 3, held)
    check("TC-ACCG-0005b and names the day it was set", "set on 24 Dec at 14:00 by the Stop button" in AG.status()["text"],
          AG.status()["text"])
    at(d=28, hh=9, mm=0)
    check("TC-ACCG-0005c Monday: trades are allowed again", AG.no_new_trades() is None and not AG.status()["stopped"])
    fresh()
    AG.stop_new_trades("button")
    AG.allow_new_trades()
    check("TC-ACCG-0006 it can be lifted the same day", AG.no_new_trades() is None)
    fresh(keep_file=True)
    check("TC-ACCG-0006b and stays lifted after a restart", AG.no_new_trades() is None)


def t_files():
    fresh()
    AG.STATE_PATH.parent.mkdir(parents=True)
    AG.STATE_PATH.write_text("{ this is not json")
    check("TC-ACCG-0007 a damaged file never stops the app: no limits, trades allowed, one critical alert",
          AG.no_new_trades() is None and len(PAGES) == 1 and "Set it again in Settings" in PAGES[0][1], PAGES)
    check("TC-ACCG-0007b the damaged file is kept beside it", Path(str(AG.STATE_PATH) + ".bad").exists())
    AG.set_limits({"stop": 9000})
    fresh(keep_file=True)
    check("TC-ACCG-0007c limits set after that are saved", AG.status()["limits"]["stop"] == 9000.0)
    fresh()
    AG.STATE_PATH = TMP / "afile"
    AG.STATE_PATH.write_text("x")
    AG.STATE_PATH = TMP / "afile" / "account_guard.json"       # the folder cannot be created
    AG._reset_for_tests()
    ok = AG.stop_new_trades("button")
    check("TC-ACCG-0008 a disk that cannot be written: the state still holds in memory, and the user is told",
          ok is False and bool(AG.no_new_trades()) and any("could not be saved" in m for _, m in PAGES), PAGES)


# ── the limits ─────────────────────────────────────────────────────────────
def t_limits():
    fresh()
    bad = [({"warn": -5}, "above 0"), ({"stop": 0}, "above 0"), ({"close": "abc"}, "amount in rupees"),
           ({"warn": True}, "amount in rupees"), ({"warn": float("nan")}, "above 0"), ({"stop": float("inf")}, "above 0"),
           ({"warn": 6000, "stop": 5000}, "cannot be more than"), ({"stop": 9000, "close": 8000}, "cannot be more than"),
           ({"warn": 9000, "close": 8000}, "cannot be more than"), ({"stop": [1]}, "amount in rupees")]
    for d, want in bad:
        try:
            AG.set_limits(d)
            got = "accepted"
        except ValueError as e:
            got = str(e)
        check(f"TC-ACCG-0010 refused: {d}", want in got, got)
    check("TC-ACCG-0010b a refused change leaves the limits as they were", AG.status()["limits"] == {"warn": None, "stop": None, "close": None})
    AG.set_limits({"warn": "5000", "stop": 5000, "close": ""})
    check("TC-ACCG-0011 equal amounts and numbers typed as text are fine; empty is off",
          AG.status()["limits"] == {"warn": 5000.0, "stop": 5000.0, "close": None}, AG.status()["limits"])
    fresh(keep_file=True)
    check("TC-ACCG-0012 they survive a restart", AG.status()["limits"]["stop"] == 5000.0)
    AG.set_limits({})
    check("TC-ACCG-0012b and can be cleared", not any(AG.status()["limits"].values()))
    fresh()
    live("IC_V2", "X24000CE", "SHORT", 100.0, at(hh=9, mm=18))
    MARKS["X24000CE"] = (900.0, 0)
    calls = []
    real = F._legs_for
    F._legs_for = lambda *a: (calls.append(a), real(*a))[1]
    try:
        run_minutes(5)
    finally:
        F._legs_for = real
    check("TC-ACCG-0013 no limit set: the minute check reads nothing, writes nothing, says nothing",
          not calls and not AG.STATE_PATH.exists() and not PAGES and not BELLS and AG._last is None, (calls, PAGES))
    src = (Path(__file__).resolve().parents[1] / "api" / "fleet_today_routes.py").read_text(encoding="utf-8")
    job = src[src.index("def fleet_mtm_sample_job"):src.index("def _event_text")]
    check("TC-ACCG-0014 the check hangs on the existing minute job, after the prices were read",
          job.index("sample_now()") < job.index("_ag.evaluate()"))


# ── today's figure ─────────────────────────────────────────────────────────
def t_figure():
    fresh()
    now = at(hh=11)
    day = at(hh=0)
    at(hh=11)
    live("IC_V2", "A24000CE", "SHORT", 100.0, day + 34000)                                     # open, today
    booked("TSG_V1", "LIVE", "B24000PE", "LONG", 50.0, day + 34000, 30.0, day + 36000)         # closed today −1300 −50
    booked("TSG_V1", "PAPER", "C24000PE", "LONG", 500.0, day + 34000, 30.0, day + 36000)       # paper: never counted
    booked("TSG_V1", "LIVE", "D24000PE", "LONG", 500.0, day - 90000, 30.0, day - 80000)        # closed yesterday
    MARKS["A24000CE"] = (120.0, 0)
    p = AG.today_pnl(now)
    check("TC-ACCG-0020 LIVE only: open change + closed today after charges; paper and older days are left out",
          p["ok"] and p["net"] == -1300.0 - 1300.0 - 50.0, p)
    check("TC-ACCG-0020b a table that does not exist yet (a strategy never used) is not a read failure", p["ok"], p)
    with sqlite3.connect(CR._db_path()) as c:                                                  # Timberwolf keeps its own table
        for mode, qty in (("LIVE", 65), ("PAPER", 650)):
            c.execute("INSERT INTO tma2_trades (mode,status,group_id,direction,tradingsymbol,instrument_type,qty,entry_ts,entry_price)"
                      " VALUES (?,'OPEN',?,'SELL','T24000PE','PE',?,?,200.0)", (mode, mode, qty, day + 35000))
    MARKS["T24000PE"] = (210.0, 0)
    p = AG.today_pnl(now)
    check("TC-ACCG-0020c Timberwolf's own table is counted, its LIVE rows only", p["ok"] and p["net"] == -2650.0 - 650.0, p)
    # carried: an old loss is not today's loss
    fresh()
    live("IC_V2", "A24000CE", "SHORT", 100.0, day - 50000)                                     # sold yesterday at 100
    MARKS["A24000CE"] = (210.0, 0)
    KITE_CLOSE["A24000CE"] = 220.0                                                             # closed yesterday at 220
    p = AG.today_pnl(now)
    check("TC-ACCG-0021 a carried position counts from yesterday's close: −₹7,150 since entry is +₹650 today",
          p["ok"] and p["net"] == 650.0, p)
    AG.today_pnl(now + 60)
    check("TC-ACCG-0021b Kite is asked for that close once a day", KITE_CALLS == [["A24000CE"]], KITE_CALLS)
    booked("TSG_V1", "LIVE", "E24000CE", "SHORT", 40.0, day - 50000, 70.0, day + 36000)        # carried, exited today
    KITE_CLOSE["E24000CE"] = 65.0
    p = AG.today_pnl(now + 120)
    check("TC-ACCG-0022 a carried position closed today: from yesterday's close, less charges",
          p["ok"] and p["net"] == 650.0 + (65.0 - 70.0) * 65 - 50.0, p)
    # own closing mark wins over the quote, and only for the last trading day
    fresh()
    AG.set_limits({"warn": 1e6})
    live("IC_V2", "A24000CE", "SHORT", 100.0, day - 50000)
    MARKS["A24000CE"] = (150.0, 0)
    KITE_CLOSE["A24000CE"] = 100.0
    at(d=17, hh=15, mm=40)
    AG.evaluate()
    fresh(keep_file=True)
    KITE_CALLS.clear()
    MARKS["A24000CE"] = (160.0, 0)
    p = AG.today_pnl(at(d=18, hh=9, mm=16))
    check("TC-ACCG-0023 the price kept after 15:30 is the next day's starting point, also at 09:16 (no quote read then)",
          p["ok"] and p["net"] == -650.0 and not KITE_CALLS, (p, KITE_CALLS))
    KITE_CLOSE["A24000CE"] = 158.0
    p = AG.today_pnl(at(d=21, hh=10))
    check("TC-ACCG-0023b a kept price from an older day is not used", p["ok"] and p["net"] == -130.0, p)
    fresh()
    live("IC_V2", "A24000CE", "SHORT", 100.0, day - 50000)
    MARKS["A24000CE"] = (160.0, 0)
    p = AG.today_pnl(at(d=17, hh=9, mm=17))
    check("TC-ACCG-0024 no known close: the figure is refused, never guessed from the entry",
          not p["ok"] and "yesterday's closing price of A24000CE" in p["why"], p)
    check("TC-ACCG-0024b and Kite is not asked inside the 09:15 to 09:20 burst", not KITE_CALLS, KITE_CALLS)
    # freshness
    fresh()
    live("IC_V2", "W26000CE", "LONG", 4.0, day + 34000)
    now = at(hh=11)
    MARKS["W26000CE"] = (3.0, now - 4000, True)
    check("TC-ACCG-0025 an old price is not a price", not AG.today_pnl(now)["ok"])
    F._rest_confirmed["W26000CE"] = (3.0, now - 50)
    p = AG.today_pnl(now)
    check("TC-ACCG-0025b a far wing that has not traded, but whose price Kite confirmed a minute ago, is fine",
          p["ok"] and p["net"] == -65.0, p)
    F._rest_confirmed["W26000CE"] = (3.0, now - 400)
    check("TC-ACCG-0025c but not one confirmed long ago", not AG.today_pnl(now)["ok"])


def t_levels():
    def day_of_loss():
        fresh()
        live("IC_V2", "A24000CE", "SHORT", 100.0, at(hh=9, mm=18))
        live("VET_V1", "A24000CE", "SHORT", 100.0, at(hh=9, mm=18))
    day_of_loss()
    AG.set_limits({"warn": 2000, "stop": 4000})
    MARKS["A24000CE"] = (120.0, 0)                                                            # −2600 over both strategies
    run_minutes(1)
    check("TC-ACCG-0026 one check over the limit does nothing yet", not PAGES and not AG.status()["stopped"], PAGES)
    run_minutes(1, mm=1)
    check("TC-ACCG-0026b the second in a row warns, once, and stops nothing",
          len(PAGES) == 1 and "₹2,600" in PAGES[0][1] and "Nothing was stopped" in PAGES[0][1] and not AG.no_new_trades(), PAGES)
    run_minutes(5, mm=2)
    check("TC-ACCG-0026c and is not repeated", len(PAGES) == 1, PAGES)
    MARKS["A24000CE"] = (135.0, 0)                                                            # −4550
    run_minutes(1, mm=10)
    MARKS["A24000CE"] = (110.0, 0)
    run_minutes(1, mm=11)
    MARKS["A24000CE"] = (135.0, 0)
    run_minutes(1, mm=12)
    check("TC-ACCG-0027 a spike of one minute does not stop trading (the two checks must be in a row)",
          not AG.no_new_trades() and len(PAGES) == 1, PAGES)
    run_minutes(1, mm=13)
    check("TC-ACCG-0027b two in a row do: no new trades today, by the loss limit",
          AG.status()["by"] == "loss" and len(PAGES) == 2 and "No new LIVE trades today" in PAGES[1][1], PAGES)
    fresh(keep_file=True)
    run_minutes(4, mm=14)
    check("TC-ACCG-0028 after a restart the state is kept and nothing fires a second time",
          bool(AG.no_new_trades()) and not PAGES, PAGES)
    AG.allow_new_trades()
    run_minutes(4, mm=20)
    check("TC-ACCG-0028b lifted by the user: the same level does not set it again that day", not AG.no_new_trades() and not PAGES)
    AG.set_limits({"warn": 2000, "stop": 4500})
    run_minutes(2, mm=30)
    check("TC-ACCG-0028c a changed amount is watched afresh", bool(AG.no_new_trades()) and len(PAGES) == 1, PAGES)
    # a jump through all levels: one message, the strongest act
    day_of_loss()
    started = []
    real, AG.start_close_all = AG.start_close_all, lambda by: started.append(by)
    try:
        AG.set_limits({"warn": 1000, "stop": 2000, "close": 3000})
        MARKS["A24000CE"] = (190.0, 0)
        run_minutes(6)
    finally:
        AG.start_close_all = real
    check("TC-ACCG-0029 a jump through all three levels: closes once, one message",
          started == ["loss"] and len(PAGES) == 1 and "Closing every LIVE position" in PAGES[0][1] and bool(AG.no_new_trades()), (started, PAGES))
    check("TC-ACCG-0029b all three count as done for today", AG.status()["fired"] == ["close", "stop", "warn"], AG.status()["fired"])
    # missing prices
    day_of_loss()
    AG.set_limits({"stop": 1000})
    MARKS["A24000CE"] = (190.0, 0)
    live("TMA_V2", "Z24000PE", "LONG", 5.0, at(hh=9, mm=18))                                   # no price at all
    run_minutes(4)
    check("TC-ACCG-0030 one leg without a price: a breach is NOT acted on", not AG.no_new_trades() and not PAGES, PAGES)
    run_minutes(20, mm=4)
    check("TC-ACCG-0030b it is reported once: the limit cannot be checked",
          len(PAGES) == 1 and "cannot be checked" in PAGES[0][1] and "Z24000PE" in PAGES[0][1], PAGES)
    check("TC-ACCG-0030c the settings row can say why", AG.status()["today"]["ok"] is False and "Z24000PE" in AG.status()["today"]["why"])
    MARKS["Z24000PE"] = (5.0, 0)
    run_minutes(1, mm=30)
    check("TC-ACCG-0031 prices back: still two checks before it acts", not AG.no_new_trades())
    run_minutes(1, mm=31)
    check("TC-ACCG-0031b then it does", bool(AG.no_new_trades()))
    # a read failure is not a zero
    day_of_loss()
    AG.set_limits({"warn": 1000})
    real = F._legs_for
    F._legs_for = lambda sid, w: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked"))
    try:
        run_minutes(2)
    finally:
        F._legs_for = real
    check("TC-ACCG-0032 trades that cannot be read never count as no loss", AG.status()["today"]["ok"] is False, AG.status()["today"])
    # yesterday's loss, a fresh day
    fresh()
    AG.set_limits({"warn": 500, "stop": 1000})
    live("IC_V2", "A24000CE", "SHORT", 100.0, at(d=16, hh=9, mm=18))
    MARKS["A24000CE"] = (200.0, 0)
    KITE_CLOSE["A24000CE"] = 200.0
    run_minutes(5)
    check("TC-ACCG-0032b a position carried from a −₹6,500 day, flat today: nothing fires",
          not PAGES and AG.status()["today"]["net"] == 0.0, (PAGES, AG.status()["today"]))
    at(hh=10, mm=6)
    MARKS["A24000CE"] = (210.0, 0)
    run_minutes(2, mm=6)
    check("TC-ACCG-0032c the same position losing ₹650 today warns", len(PAGES) == 1 and "₹650" in PAGES[0][1], PAGES)
    PAGES.clear()
    AG.stop_new_trades("button")
    at(d=18, hh=10)
    KITE_CLOSE["A24000CE"] = 200.0
    MARKS["A24000CE"] = (208.0, 0)
    run_minutes(2, d=18)
    check("TC-ACCG-0032d the next trading day starts clean: state gone, the warning may fire again",
          AG.no_new_trades() is None and len(PAGES) == 1 and "₹520" in PAGES[0][1], PAGES)


def t_frozen_feed():
    """The real price reader and the real tick store. When the feed stops, the last price is read again
    every minute: it must not confirm itself as the second check."""
    from app.marketdata.ltp_store import LTPStore
    quotes, fake, real_quote = {}, F._mark, F._rest_quote
    F._mark, F._rest_quote = REAL_MARK, lambda syms: {s: quotes[s] for s in syms if s in quotes}

    def tick(sym, px, ts):
        LTPStore._prices[sym], LTPStore._timestamps[sym] = px, float(ts)

    def minute(mm, *syms, hh=10):
        """What the per-minute job does: Kite prices for the quiet contracts, then the check."""
        F._rest_fill([{"symbol": s, "open": True} for s in syms], at(hh=hh, mm=mm, ss=30))
        AG.evaluate()
        return bool(AG.no_new_trades())

    def begin():
        fresh()
        for d in (LTPStore._prices, LTPStore._timestamps, F._seen_marks, F._db_marks, F._marks_dirty, quotes):
            d.clear()
        F._rest_last[0] = 0.0
        AG.set_limits({"stop": 10000})
        live("IC_V2", "A24000CE", "SHORT", 100.0, at(hh=9, mm=18))
        tick("A24000CE", 260.0, at(mm=0, ss=25))                                              # −₹10,400
    try:
        begin()
        got = [minute(m, "A24000CE") for m in (0, 1, 2)]
        check("TC-ACCG-0033 the price feed stops at a bad moment: the same price read again is not a second check",
              got == [False] * 3 and not PAGES, (got, PAGES))
        quotes["A24000CE"] = (130.0, at(mm=3))                                                # −₹1,950: it came back
        got = [minute(m, "A24000CE") for m in (3, 4)]
        check("TC-ACCG-0033b Kite's own price shows the loss is gone: nothing was stopped", got == [False] * 2 and not PAGES, (got, PAGES))
        begin()
        quotes["A24000CE"] = (262.0, at(mm=3))
        got = [minute(m, "A24000CE") for m in (0, 1, 2, 3)]
        check("TC-ACCG-0033c Kite's own price confirms the loss: trading stops then", got == [False, False, False, True], got)
        begin()
        live("IC_V2", "W26000CE", "LONG", 4.0, at(hh=9, mm=18))
        tick("W26000CE", 3.0, at(mm=0, ss=10))
        quotes["W26000CE"] = (3.0, at(mm=0, ss=10))
        got = []
        for m in (0, 1, 2, 3):
            tick("A24000CE", 262.0, at(mm=m, ss=29))
            got.append(minute(m, "A24000CE", "W26000CE"))
        check("TC-ACCG-0033d a far wing that does not trade only delays it until Kite confirms the wing", got == [False, False, False, True], got)
        begin()
        got = [minute(0, "A24000CE")]
        for m in (20, 21):
            tick("A24000CE", 262.0, at(mm=m, ss=29))
            got.append(minute(m, "A24000CE"))
        check("TC-ACCG-0034 checks 20 minutes apart (the computer slept) are not two in a row", got == [False, False, True], got)
    finally:
        F._mark, F._rest_quote = fake, real_quote
        for d in (LTPStore._prices, LTPStore._timestamps, F._seen_marks, F._db_marks, F._marks_dirty):
            d.clear()


def t_no_price_at_exit():
    """GUARD: a closed leg without an exit price. The rows are closed by the strategies' own code."""
    from types import SimpleNamespace as NS
    from app.db import scalp_v3_repo as R3, scalpv5_repo as R5
    from app.engine.scalp_v3 import scalp_v3_manager as M3
    from app.engine.scalpv5 import scalpv5_manager as M5
    from app.trading import trade_state_manager as TSM
    M3.record_alert = M5.record_alert = lambda *a, **k: None

    def day():
        """An open short at −₹39,000 beside whatever the case adds."""
        fresh()
        live("IC_V2", "A24000CE", "SHORT", 100.0, at(hh=9, mm=18))
        MARKS["A24000CE"] = (700.0, 0)
        AG.set_limits({"warn": 2000, "stop": 5000, "close": 10000})

    def close_row(**k):
        with sqlite3.connect(CR._db_path()) as c:
            c.execute("UPDATE trades SET exit_price=?, exit_reason=?, exit_time=?, state='CLOSED' WHERE trade_id=?",
                      (k["exit_price"], k["exit_reason"], int(CLOCK[0].timestamp()), k["trade_id"]))

    def result():
        started = []
        real, AG.start_close_all = AG.start_close_all, lambda by: started.append(by)
        try:
            run_minutes(12)
        finally:
            AG.start_close_all = real
        return AG.status()["fired"], started, [m for _, m in PAGES]

    def dead(sid, reason):
        live(sid, "S24000CE", "SHORT", 90.0, at(hh=9, mm=40))
        TSM.close_trade = close_row
        TSM.TradeStateManager._close_entry_row(NS(), f"t{N[0]}", "S24000CE", reason)

    def dead_v3(rejected):
        with sqlite3.connect(CR._db_path()) as c:
            c.execute(R3._CREATE_SQL)
            c.execute("INSERT INTO scalp_v3_trades (v3_trade_id, signal_symbol, signal_token, hedge_symbol, hedge_token, hedge_qty, "
                      "hedge_entry_price, entry_time) VALUES ('v3', 'x', 1, 'H24000PE', 2, 65, 80.0, ?)", (at(hh=9, mm=40),))

        def close_v3(**k):
            with sqlite3.connect(CR._db_path()) as c:
                c.execute("UPDATE scalp_v3_trades SET state='CLOSED', exit_price=?, exit_reason=?, exit_time=?",
                          (k["exit_price"], k["exit_reason"], int(CLOCK[0].timestamp())))
        M3.get_v3_trade_by_id, M3.close_v3_trade = (lambda i: {"state": "OPEN", "hedge_qty": 65}), close_v3
        ex = NS(cancel_order=lambda o: None, get_order_fill=lambda o: {"status": "CANCELLED", "filled_qty": 0, "avg_price": 0.0})
        real_sleep, M3.time.sleep = M3.time.sleep, lambda s: None
        try:
            if rejected:
                M3.ScalpV3Manager._on_hedge_dead(NS(executor=ex), "v3", "H24000PE", "REJECTED")
            else:
                M3.ScalpV3Manager._cancel_unfilled(NS(executor=ex, _hedge_sl_points=lambda: 10), "v3", "O1", "H24000PE")
        finally:
            M3.time.sleep = real_sleep

    def dead_v5():
        with sqlite3.connect(CR._db_path()) as c:
            c.execute(R5._CREATE_SQL)
            c.execute("INSERT INTO scalpv5_trades (v5_trade_id, symbol, token, side, qty, entry_price, entry_time) "
                      "VALUES ('v5', 'K24000PE', 2, 'PE', 65, 80.0, ?)", (at(hh=9, mm=40),))

        def close_v5(**k):
            with sqlite3.connect(CR._db_path()) as c:
                c.execute("UPDATE scalpv5_trades SET state='CLOSED', exit_price=?, exit_reason=?, exit_time=?",
                          (k["exit_price"], k["exit_reason"], int(CLOCK[0].timestamp())))
        M5.get_v5_trade_by_id, M5.close_v5_trade = (lambda i: {"state": "OPEN", "qty": 65}), close_v5
        M5.ScalpV5Manager._on_dead(NS(), "v5", "K24000PE", "REJECTED")
    keep = TSM.close_trade, M3.get_v3_trade_by_id, M3.close_v3_trade, M5.get_v5_trade_by_id, M5.close_v5_trade
    try:
        for name, add in (("Scala's entry order was not filled in time", lambda: dead("SCALP_V1", "ENTRY_TIMEOUT")),
                          ("Scala's entry order was rejected", lambda: dead("SCALP_V1", "ENTRY_REJECTED")),
                          ("Harbor's entry order was rejected", lambda: dead("HA_V1", "ENTRY_REJECTED")),
                          ("Scenic's entry order was not filled in time", lambda: dead_v3(False)),
                          ("Scenic's entry order was rejected (its row says BROKER_EXIT)", lambda: dead_v3(True)),
                          ("Scribe's entry order was rejected (its row says BROKER_EXIT)", dead_v5)):
            day()
            add()
            got = result()
            check(f"TC-ACCG-0171 {name}: it never became a position, so it counts as 0 and all three levels still act",
                  got[0] == ["close", "stop", "warn"] and got[1] == ["loss"] and "₹39,000" in got[2][0], got)
        day()
        live("BB_V1", "B24000CE", "LONG", 90.0, at(hh=9, mm=40), None, at(hh=9, mm=50))
        with sqlite3.connect(CR._db_path()) as c:
            c.execute("UPDATE trades SET exit_reason='BROKER_EXIT' WHERE strategy_id='BB_V1'")
        got = result()
        check("TC-ACCG-0172 a real position that was closed without a known price is never guessed: nothing acts",
              got[0] == [] and got[1] == [] and AG.status()["today"]["ok"] is False and "exit price of B24000CE" in AG.status()["today"]["why"], got)
        check("TC-ACCG-0172b it is said once, and does not promise that the limit comes back by itself",
              len(got[2]) == 1 and "the exit price of B24000CE is not known" in got[2][0] and "by itself" not in got[2][0]
              and "rest of today" in got[2][0], got[2])
        day()
        MARKS.clear()
        got = result()
        check("TC-ACCG-0173 no price for an open one: here it does come back by itself, and that is what it says",
              len(got[2]) == 1 and "no fresh price for A24000CE" in got[2][0] and "by itself" in got[2][0], got[2])
    finally:
        TSM.close_trade, M3.get_v3_trade_by_id, M3.close_v3_trade, M5.get_v5_trade_by_id, M5.close_v5_trade = keep


def t_confirm():
    """Before trading is stopped or closed, Kite's own quote has the last word on the price."""
    from app.marketdata.ltp_store import LTPStore

    def day(px, limits, qty=650):
        fresh()
        AG.set_limits(limits)
        live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18), qty=qty)
        MARKS["A24000CE"] = (px, 0)
    started, real = [], AG.start_close_all
    AG.start_close_all = lambda by: started.append(by)
    try:
        # one trade at a wrong price; the strategies' own quote polls write it again and again with a new time
        fresh()
        AG.set_limits({"close": 30000})
        live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18), qty=650)
        fake, F._mark = F._mark, REAL_MARK
        real_time, tick = time.time, sys.modules["app.marketdata.ltp_store"].time
        QUOTES["A24000CE"] = {"last": 360.0, "bid": 299.0, "ask": 301.0}
        try:
            tick.time = lambda: CLOCK[0].timestamp()
            for m in range(8):
                at(mm=m, ss=20)
                LTPStore.update("A24000CE", 360.0)
                at(mm=m, ss=30)
                AG.evaluate()
        finally:
            tick.time = real_time
            F._mark = fake
            for d in (LTPStore._prices, LTPStore._timestamps):
                d.pop("A24000CE", None)
        check("TC-ACCG-0177 one trade at a wrong price, written again every minute: Kite's bid and offer disagree, so nothing is closed",
              not started and not AG.no_new_trades() and not PAGES, (started, PAGES))
        check("TC-ACCG-0177b and the figure shown is the one Kite's offer gives", AG.status()["today"]["net"] == -650.0, AG.status()["today"])
        check("TC-ACCG-0177c Kite is asked once a check, for the open contracts only", ASKED == [["A24000CE"]] * 7, ASKED)
        day(360.0, {"close": 30000})
        QUOTES["A24000CE"] = {"last": 360.0, "bid": 359.0, "ask": 361.0}
        run_minutes(2)
        check("TC-ACCG-0177d the same price with bid and offer around it: closes", started == ["loss"] and "₹39,000" in PAGES[0][1], (started, PAGES))
        # the user changes the limit while a check waits for Kite's answer
        for new, what in (({"close": 50000}, "raised"), ({}, "switched off"), ({"close": 30000}, "saved again as it was")):
            started.clear()
            day(360.0, {"close": 30000})
            real_q = AG._quote_now
            AG._quote_now = lambda syms, n=new: (AG.set_limits(n), real_q(syms))[1]
            run_minutes(2)
            AG._quote_now = real_q
            same = new == {"close": 30000}
            check(f"TC-ACCG-0294 the limit is {what} while a check is running: {'closes' if same else 'nothing is closed, and it does not count as used'}",
                  started == (["loss"] if same else []) and bool(AG._S["fired"].get("levels")) == same, (started, AG._S["fired"], PAGES))
        # Kite gives no answer
        started.clear()
        day(360.0, {"warn": 10000, "stop": 20000, "close": 30000})
        QUOTES["A24000CE"] = None
        run_minutes(5)
        check("TC-ACCG-0178 Kite gives no price: neither stopped nor closed; the warning comes without asking",
              not started and not AG.no_new_trades() and len(PAGES) == 1 and "You asked to be warned" in PAGES[0][1], (started, PAGES))
        run_minutes(5, mm=5)
        check("TC-ACCG-0178b after five minutes it says that the limit cannot be checked, once",
              len(PAGES) == 2 and "cannot be checked" in PAGES[1][1] and "Kite shows no price for A24000CE" in PAGES[1][1]
              and AG.status()["today"]["ok"] is False, (PAGES, AG.status()["today"]))
        QUOTES.clear()
        run_minutes(1, mm=10)
        check("TC-ACCG-0178c Kite's price is back and the loss is real: closes at that check", started == ["loss"], started)
        # no question without a reason
        day(360.0, {"warn": 10000, "stop": 50000})
        run_minutes(10)
        check("TC-ACCG-0179 a warning, or no level reached: Kite is not asked", ASKED == [] and len(PAGES) == 1, (ASKED, PAGES))
        day(360.0, {})
        run_minutes(5)
        check("TC-ACCG-0179b no limit set: Kite is not asked", ASKED == [], ASKED)
        # one side of the market only
        started.clear()
        day(900.0, {"close": 30000})
        QUOTES["A24000CE"] = {"last": 900.0, "bid": 380.0}
        run_minutes(2)
        check("TC-ACCG-0180 nobody sells the contract back: the bid says that it costs at least that much, and that is counted",
              started == ["loss"] and "₹52,000" in PAGES[0][1], (started, PAGES))
        started.clear()
        day(360.0, {"close": 30000})
        live("IC_V2", "W26000CE", "LONG", 4.0, at(hh=9, mm=18))
        MARKS["W26000CE"] = (3.0, 0)
        QUOTES["W26000CE"] = {"last": 3.0}
        run_minutes(2)
        check("TC-ACCG-0180b a far wing nobody bids for does not hold the limit up", started == ["loss"], (started, PAGES))
        started.clear()
        day(360.0, {"close": 30000})
        QUOTES["A24000CE"] = {"last": 360.0, "traded": at(mm=0) - 600}
        run_minutes(2)
        a = list(started)
        QUOTES["A24000CE"] = {"last": 360.0, "traded": at(mm=2)}
        run_minutes(1, mm=2)
        check("TC-ACCG-0181 no bid and no offer: an old trade proves nothing, one made since the first check does", (a, started) == ([], ["loss"]), (a, started))
        # the first minutes of the day
        started.clear()
        day(360.0, {"close": 30000})
        run_minutes(5, hh=9, mm=15)
        a = list(ASKED), list(started)
        run_minutes(1, hh=9, mm=20)
        check("TC-ACCG-0182 a level reached at the open: Kite is asked from 09:20 on, and it acts then", a == ([], []) and started == ["loss"], (a, started))
    finally:
        AG.start_close_all = real


def t_quote_read():
    """Kite's answer as it really looks."""
    import types
    fresh()
    CLOCK[0] = IST.localize(datetime(2026, 12, 17, 11, 0)) if hasattr(IST, "localize") else datetime(2026, 12, 17, 11, 0, tzinfo=IST)
    naive = datetime(2026, 12, 17, 10, 59, 30)                        # Kite's client: Indian time, without a zone
    want = int(CLOCK[0].timestamp()) - 30
    level = lambda p: [{"price": p, "quantity": 65, "orders": 1}] + [{"price": 0, "quantity": 0, "orders": 0}] * 4
    ans = {"NFO:A": {"last_price": 101.5, "last_trade_time": naive, "depth": {"buy": level(101.0), "sell": level(102.0)}},
           "NFO:B": {"last_price": 5, "last_trade_time": "2026-12-17 10:59:30", "depth": {"buy": level(0), "sell": level(5.2)}},
           "NFO:C": {"last_price": 0, "last_trade_time": None, "depth": {}},
           "NFO:D": None}
    asked = []

    def quote(keys):
        asked.append(keys)
        if ans is None:
            raise RuntimeError("Too many requests")
        return ans
    kite = types.SimpleNamespace(quote=quote)
    name, was = "app.api.zerodha_routes", sys.modules.get("app.api.zerodha_routes")
    mod = types.ModuleType(name)
    mod.zerodha_manager = types.SimpleNamespace(get_data_kite=lambda: None, get_trade_kite=lambda: kite)
    sys.modules[name] = mod
    import app.api as _api
    had = getattr(_api, "zerodha_routes", None)
    _api.zerodha_routes = mod
    try:
        q = REAL_QUOTE(["A", "B", "C", "D"])
        check("TC-ACCG-0191 Kite's quote is read as it comes: bid, offer, last price and the time of the last trade in Indian time",
              q.get("A") == {"last": 101.5, "bid": 101.0, "ask": 102.0, "traded": want} and asked == [["NFO:A", "NFO:B", "NFO:C", "NFO:D"]], (q, want))
        check("TC-ACCG-0191b a trade time that is text, no depth or an empty answer for one contract spoils nothing for the others",
              q.get("B") == {"last": 5.0, "bid": 0.0, "ask": 5.2, "traded": 0} and q.get("C") == {"last": 0.0, "bid": 0.0, "ask": 0.0, "traded": 0}
              and AG._sure_price(q.get("D"), True, 0) is None, q)
        ans = None
        check("TC-ACCG-0191c Kite refuses the question: no price, no error", REAL_QUOTE(["A"]) == {})
    finally:
        sys.modules.pop(name, None)
        if was is not None:
            sys.modules[name] = was
        _api.zerodha_routes = had


def t_start_fails():
    """The close level is reached, but starting to close fails."""
    def day():
        fresh()
        AG.set_limits({"close": 30000})
        live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18), qty=650)
        MARKS["A24000CE"] = (360.0, 0)
    day()
    calls, real = [], AG._targets

    def targets():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("can't start new thread")
        return []
    AG._targets = targets
    try:
        run_minutes(2)
        check("TC-ACCG-0183 closing could not be started: said at once, not marked as done, no run left on the page",
              len(PAGES) == 1 and "could NOT be started" in PAGES[0][1] and "Kite" in PAGES[0][1] and AG.status()["fired"] == []
              and AG.status()["job"] is None and bool(AG.no_new_trades()), (PAGES, AG.status()))
        run_minutes(2, mm=2)
        finish()
        check("TC-ACCG-0183b it is tried again at the next checks and then goes through",
              len(calls) == 2 and AG.status()["fired"] == ["close"] and any("Closing every LIVE position now" in m for _, m in PAGES), (calls, PAGES))
        calls[:] = [1]
        AG._targets = lambda: (_ for _ in ()).throw(RuntimeError("no memory"))
        day()
        run_minutes(12)
        n = len(PAGES)
        check("TC-ACCG-0183c as long as it fails it is said again, but not every minute", 1 <= n <= 2, PAGES)
    finally:
        AG._targets = real
    # the app stops after the level was noted and before the run was
    day()
    run_minutes(1)
    real_start, AG.start_close_all = AG.start_close_all, lambda by: (_ for _ in ()).throw(SystemExit())
    try:
        run_minutes(1, mm=1)
    except SystemExit:
        pass
    AG.start_close_all = real_start
    fresh(keep_file=True)
    started, AG.start_close_all = [], lambda by: started.append(by)
    MARKS["A24000CE"] = (360.0, 0)
    try:
        run_minutes(3, mm=3)
    finally:
        AG.start_close_all = real_start
    check("TC-ACCG-0184 the app stopped before closing had begun: after the restart the level is watched afresh and closes",
          started == ["loss"] and bool(AG.no_new_trades()), (started, PAGES))


def t_blind_timer():
    fresh()
    AG.set_limits({"warn": 1000})
    live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18))
    run_minutes(2, hh=15, mm=42)                                                              # no price at the end of the day
    at(d=18, hh=9, mm=20)
    KITE_CLOSE["A24000CE"] = 300.0
    run_minutes(3, d=18, hh=9, mm=20)
    check("TC-ACCG-0185 a price missed last evening and one this morning are not five minutes without a price", not PAGES, PAGES)
    run_minutes(4, d=18, hh=9, mm=23)
    check("TC-ACCG-0185b five minutes this morning are", len(PAGES) == 1 and "cannot be checked" in PAGES[0][1], PAGES)
    fresh()
    AG.set_limits({"warn": 1000})
    live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18))
    run_minutes(1, hh=11)
    run_minutes(1, hh=13)
    check("TC-ACCG-0185c nor is one before and one after the computer slept", not PAGES, PAGES)


def t_unread_file():
    """The file is there, but every read fails for a while (locked by an antivirus, a wrong owner after a restore)."""
    keep = Path.read_text, Path.read_bytes, os.replace

    def lock(on):
        for name, real in (("read_text", keep[0]), ("read_bytes", keep[1])):
            def no(self, *a, _real=real, **k):
                if on and self == AG.STATE_PATH:
                    raise PermissionError("locked")
                return _real(self, *a, **k)
            setattr(Path, name, no)
    LIMITS = {"warn": 2000.0, "stop": 5000.0, "close": 10000.0}
    disk = lambda: __import__("json").loads(keep[1](AG.STATE_PATH))
    try:
        fresh()
        AG.set_limits(LIMITS)
        fresh(keep_file=True)
        at(hh=11, mm=42)
        lock(True)
        ok = AG.stop_new_trades("button")
        check("TC-ACCG-0186 Stop while the settings file cannot be read: it holds, the saved limits are not written over, and it says it is not saved yet",
              ok is False and bool(AG.no_new_trades()) and disk()["limits"] == LIMITS and any("could not be saved" in m for _, m in PAGES), (ok, disk(), PAGES))
        lock(False)
        s = AG.status()
        check("TC-ACCG-0186b once it can be read: the limits are back, the Stop stays, and both are saved",
              s["stopped"] and "11:42" in s["text"] and s["limits"] == LIMITS and disk()["state"]["at"] == "11:42" and disk()["limits"] == LIMITS, (s, disk()))
        fresh(keep_file=True)
        check("TC-ACCG-0186c also after a restart", AG.status()["stopped"] and AG.status()["limits"] == LIMITS)
        # new limits meanwhile; the stop of this morning is in the file
        fresh(keep_file=True)
        lock(True)
        AG.set_limits({"stop": 7000})
        lock(False)
        s = AG.status()
        check("TC-ACCG-0187 limits saved while it could not be read win; the Stop in the file stays",
              s["limits"] == {"warn": None, "stop": 7000.0, "close": None} and s["stopped"] and disk()["limits"]["stop"] == 7000.0, s)
        fresh(keep_file=True)
        lock(True)
        AG.allow_new_trades()
        lock(False)
        check("TC-ACCG-0187b lifted while it could not be read: the older Stop in the file does not come back", not AG.no_new_trades(), AG.status())
        # the close level is reached while the file cannot be read, and it can be read again in the middle of closing
        fresh()
        AG.set_limits({"close": 30000})
        live("IC_V2", "A24000CE", "SHORT", 300.0, at(hh=9, mm=18), qty=650)
        MARKS["A24000CE"] = (360.0, 0)
        run_minutes(1)
        targets, seen = AG._targets, []
        AG._loaded = False                                           # as after a restart, with the limits in memory
        lock(True)
        AG._S["limits"] = {"warn": None, "stop": None, "close": 30000.0}

        def slow():
            lock(False)                                              # readable from here on
            return targets()
        AG._targets = slow
        real_run = AG._run_close
        AG._run_close = lambda job, t: (seen.append(AG.status()["job"]["state"]), real_run(job, t))
        PAGES.clear()
        try:
            run_minutes(1, mm=1)
            finish()
        finally:
            AG._targets, AG._run_close = targets, real_run
        s = AG.status()
        check("TC-ACCG-0188b the file can be read again in the middle of closing: the run goes on, it is not called interrupted",
              seen == ["running"] and s["fired"] == ["close"] and s["job"]["state"] == "done" and disk()["fired"]["levels"] == {"close": 30000.0}
              and s["limits"]["close"] == 30000.0 and not any("interrupted" in m for _, m in PAGES), (seen, s, PAGES))
        fresh()
        AG.STATE_PATH.parent.mkdir(parents=True)
        AG.STATE_PATH.write_bytes(b"\xff\xfe\x00garbage\x80")
        AG.set_limits({"stop": 9000})
        check("TC-ACCG-0188 a file that is no text at all is a damaged one: set aside, and new limits are saved",
              disk()["limits"]["stop"] == 9000.0 and Path(str(AG.STATE_PATH) + ".bad").exists() and "damaged" in PAGES[0][1], PAGES)
    finally:
        Path.read_text, Path.read_bytes, os.replace = keep


# ── close everything ───────────────────────────────────────────────────────
class Fakes:
    """Strategies behind the real kill(): mode in a dict, positions counted in the book."""

    def __init__(self, modes, pos, *, boom=(), stuck=(), gate=None):
        self.modes, self.pos, self.log = dict(modes), dict(pos), []
        self.most, self.now, self.lk = 0, 0, threading.Lock()
        KS._mode = lambda sid: self.modes.get(sid, "OFF")
        KS._ic_live_group_open = lambda sid: False
        KS._flip_to_paper = lambda sid: (self.modes.__setitem__(sid, "PAPER"), True)[1]
        KS._notify_critical = lambda m: PAGES.append(("error", m))
        KS.SETTLE_SECS, KS.SETTLE_POLL = 0.05, 0.01
        KS._spawn = lambda fn: None
        KS.record_alert = lambda *a, **k: None
        for sid in KS.KILL_STRATEGIES:
            KS._VERIFIERS[sid] = lambda s=sid: self.pos.get(s, 0)
            KS._ADAPTERS[sid] = lambda s=sid: self.kill(s, boom, stuck, gate)

    def kill(self, sid, boom, stuck, gate):
        with self.lk:
            self.now += 1
            self.most = max(self.most, self.now)
            self.log.append(sid)
        try:
            if gate:
                gate.wait(5)
            else:
                time.sleep(0.02)
            if sid in boom:
                raise RuntimeError("kite is down")
            if sid not in stuck:
                n, self.pos[sid] = self.pos.get(sid, 0), 0
                with sqlite3.connect(CR._db_path()) as c:
                    c.execute("UPDATE trades SET exit_time=?, exit_price=1, state='CLOSED' WHERE strategy_id=?",
                              (int(CLOCK[0].timestamp()), sid))
                return {"closed": n, "remaining": 0, "detail": []}
            return {"closed": 0, "remaining": self.pos.get(sid, 0), "detail": []}
        finally:
            with self.lk:
                self.now -= 1


def finish(timeout=10):
    """Wait for the run and its last message."""
    t0 = time.time()
    while (AG.closing() or any(t.name == "close-everything" for t in threading.enumerate())) and time.time() - t0 < timeout:
        time.sleep(0.01)
    return {r["id"]: r for r in (AG.status()["job"] or {}).get("rows", [])}


def t_close_all():
    core = ("IC_V2", "IC_V4", "TMA_V2", "TSG_V1", "TSG_V2", "VET_V1")
    fresh()
    ts = at(hh=11)
    for s in core[:5]:
        live(s, f"{s}CE", "SHORT", 100.0, ts - 600)
        MARKS[f"{s}CE"] = (110.0, 0)
    fk = Fakes({**{s: "LIVE" for s in core}, "TSG_V1": "PAPER_LIVE", "HA_V1": "PAPER", "BB_V1": "OFF"},
               {s: 1 for s in core[:5]}, boom=("IC_V4",), stuck=("TMA_V2",))
    rows = AG.close_list()["rows"]
    check("TC-ACCG-0040 the dialog lists every LIVE strategy with its legs and open P&L, and no PAPER one",
          sorted(r["id"] for r in rows) == sorted(core) and rows[0]["pnl"] == -650.0
          and rows[0]["legs"][0]["side"] == "SELL" and rows[-1] == {"id": "VET_V1", "can_close": True, "legs": [], "known": True, "pnl": 0.0}, rows)
    check("TC-ACCG-0040b and looking at it changes nothing", not fk.log and not AG.no_new_trades())
    AG.start_close_all("button")
    r = finish()
    check("TC-ACCG-0041 close everything runs the KILL of every LIVE strategy exactly once", sorted(fk.log) == sorted(core), fk.log)
    check("TC-ACCG-0041b no new trades today is set first", bool(AG.no_new_trades()))
    check("TC-ACCG-0042 one that fails and one that stays open do not stop the others",
          [r[s]["state"] for s in core] == ["closed", "still_open", "still_open", "closed", "closed", "nothing_open"], r)
    check("TC-ACCG-0042b only the ones that are flat are switched to PAPER",
          [fk.modes[s] for s in core] == ["PAPER", "LIVE", "LIVE", "PAPER", "PAPER", "PAPER"] and fk.modes["BB_V1"] == "OFF", fk.modes)
    check("TC-ACCG-0042c the result says what to do", "Check Kite" in r["IC_V4"]["detail"] and "1 still open" in r["TMA_V2"]["detail"], r)
    check("TC-ACCG-0043 a message names what is still open, by its app name",
          any("STILL OPEN: Icefield, Timberwolf" in m or "STILL OPEN: Timberwolf, Icefield" in m for _, m in PAGES), PAGES)
    check("TC-ACCG-0043b the result stays readable", AG.status()["job"]["state"] == "done" and AG.status()["job"]["ended"] == "11:00")
    fk.modes["TMA_V2"] = "PAPER"                               # the KILL's own watch saw it go flat
    with sqlite3.connect(CR._db_path()) as c:
        c.execute("UPDATE trades SET exit_time=1, exit_price=1, state='CLOSED' WHERE strategy_id='TMA_V2'")
    check("TC-ACCG-0043c a strategy that becomes flat later is shown as closed",
          next(x for x in AG.status()["job"]["rows"] if x["id"] == "TMA_V2")["state"] == "closed")
    at(d=18, hh=9)
    check("TC-ACCG-0043d the result is gone the next day", AG.status()["job"] is None)
    # three at a time, double press
    fresh()
    ts = at(hh=11)
    gate = threading.Event()
    fk = Fakes({s: "LIVE" for s in core}, {}, gate=gate)
    a = AG.start_close_all("button")
    t0 = time.time()
    while len(fk.log) < 3 and time.time() - t0 < 5:
        time.sleep(0.01)
    b = AG.start_close_all("button")
    time.sleep(0.05)
    live_view = AG.status()
    check("TC-ACCG-0044 a second press while it runs does not start it twice", a is True and b is False)
    check("TC-ACCG-0044b the running state is visible, strategy by strategy", live_view["closing"]
          and sorted(x["state"] for x in live_view["job"]["rows"]) == ["closing"] * 3 + ["waiting"] * 3, live_view["job"])
    gate.set()
    finish()
    check("TC-ACCG-0045 at most three strategies close at the same time, and each once",
          fk.most == 3 and sorted(fk.log) == sorted(core), (fk.most, fk.log))
    # an entry being placed is finished first
    fresh()
    at(hh=11)
    fk = Fakes({"IC_V2": "LIVE"}, {"IC_V2": 1})
    BT.LEDGER.clear()
    BT.LEDGER.reserve("IC_V2", {"X": -65})
    order = []
    real, KC._sleep = KC._sleep, lambda s: (order.append(list(fk.log)), BT.LEDGER.release("IC_V2"))
    AG.start_close_all("button")
    finish()
    KC._sleep = real
    check("TC-ACCG-0046 an entry that is being placed right now is finished before its KILL", order == [[]] and fk.log == ["IC_V2"], (order, fk.log))
    # a LIVE position under a strategy that is not in LIVE mode
    fresh()
    live("VET_V1", "V24000CE", "SHORT", 100.0, at(hh=11) - 60)
    MARKS["V24000CE"] = (100.0, 0)
    fk = Fakes({"VET_V1": "OFF", "IC_V2": "LIVE"}, {"VET_V1": 1})
    AG.start_close_all("loss")
    r = finish()
    check("TC-ACCG-0047 a LIVE position the KILL cannot reach is reported as still open, never passed over",
          r["VET_V1"]["state"] == "still_open" and "Set it to LIVE and press KILL, or close it in Kite. Delete its stop order (GTT) there too" in r["VET_V1"]["detail"]
          and fk.log == ["IC_V2"], r)
    # a restart in the middle
    fresh()
    at(hh=11)
    gate = threading.Event()
    fk = Fakes({"IC_V2": "LIVE"}, {"IC_V2": 1}, gate=gate)
    AG.start_close_all("loss")
    t0 = time.time()
    while not fk.log and time.time() - t0 < 5:
        time.sleep(0.01)
    keep = AG.STATE_PATH.read_text()
    gate.set()
    finish()
    fresh()
    AG.STATE_PATH.parent.mkdir(parents=True)
    AG.STATE_PATH.write_text(keep)                              # what the disk held when the app stopped
    n0 = len(fk.log)
    fk.modes["IC_V2"] = "LIVE"                                  # and its KILL had not got that far
    s = AG.status()
    check("TC-ACCG-0048 a restart in the middle: said once, nothing is started again, no new trades still holds",
          s["job"]["state"] == "interrupted" and s["job"]["rows"][0]["state"] == "unknown" and s["stopped"]
          and len(PAGES) == 1 and "interrupted" in PAGES[0][1] and len(fk.log) == n0 and not s["closing"], (s, PAGES))
    fresh(keep_file=True)
    AG.status()
    check("TC-ACCG-0048b and not said again at the next restart", not PAGES, PAGES)


def t_routes():
    from fastapi import HTTPException
    from app.api import account_guard_routes as R

    def code(fn, *a):
        try:
            fn(*a)
            return 200
        except HTTPException as e:
            return e.status_code, e.detail
    fresh()
    at(hh=11, mm=42)
    check("TC-ACCG-0049 stop, then allow", R.guard_stop()["stopped"] is True and R.guard_allow()["stopped"] is False)
    check("TC-ACCG-0049b close everything without the confirmation is refused",
          code(R.guard_close_all, {})[0] == 400 and code(R.guard_close_all, {"confirm": "yes"})[0] == 400 and not AG.closing())
    bad = code(R.guard_limits, {"warn": 9, "stop": 5})
    check("TC-ACCG-0049c a bad limit is refused with a plain sentence", bad[0] == 400 and "Warn me at" in bad[1], bad)
    out = R.guard_limits({"warn": 1000, "stop": None, "close": None})
    check("TC-ACCG-0049d a good one is saved and returned", out["saved"] and out["limits"]["warn"] == 1000.0)
    paths = {r.path for r in R.router.routes}
    check("TC-ACCG-0050 the routes do not sit under /api/kill/{strategy}", all(p.startswith("/api/guard/") for p in paths), paths)
    src = (Path(__file__).resolve().parents[1] / "api_server.py").read_text(encoding="utf-8")
    line = next(x for x in src.splitlines() if "include_router(account_guard_router" in x)
    kill = next(x for x in src.splitlines() if "include_router(kill_router" in x)
    check("TC-ACCG-0050b they follow the KILL button's rule: open to every user of the machine",
          "_require_admin_ui" not in line and "_require_admin_ui" not in kill, (line, kill))


def t_resume_wording():
    from app.monitor import support as SU
    from app.config import global_loader as GL
    fresh()
    at(hh=12)
    said = []
    SU._announce = lambda text, by: said.append(text)
    SU._backup = lambda p: ""
    box = {"trade_on": False}
    GL.load_global_config = lambda: dict(box)
    GL.save_global_config = lambda c: box.update(c)
    d = SU.do_set({"path": "global.trade_on", "value": True}, "t")
    check("TC-ACCG-0051 /resume with nothing set: as before", box["trade_on"] is True and d["note"] == "" and "still set" not in said[-1], (d, said))
    AG.stop_new_trades("button")
    d = SU.do_set({"path": "global.trade_on", "value": True}, "t")
    check("TC-ACCG-0051b /resume does not lift the state, and says so",
          bool(AG.no_new_trades()) and "still set" in d["note"] and "still set" in said[-1], (d, said))
    tg = Path(__file__).resolve().parents[3] / "monitor_server" / "tg_commands.py"          # the Fleet Monitor's own answer
    ns = {"_esc": str}
    src = tg.read_text(encoding="utf-8")
    fn = src[src.index("def result_text("):]
    fn = fn[:fn.index("\n\n\n")]
    exec("from __future__ import annotations\n" + fn, ns)
    say = lambda data: ns["result_text"]({"cmd": "resume", "label": "Mac"}, {"status": "done", "result": {"ok": True, "data": data}})
    check("TC-ACCG-0051d the Fleet Monitor's answer to /resume repeats that note, else says what it always said",
          "still set" in say(d) and "New trades allowed again" not in say(d)
          and "New trades allowed again." in say({"before": False, "after": True}) and "New trades allowed again." in say({**d, "note": ""}), say(d))
    d = SU.do_set({"path": "global.trade_on", "value": False}, "t")
    check("TC-ACCG-0051c /pause leaves the state alone", bool(AG.no_new_trades()) and box["trade_on"] is False and d["note"] == "")


if __name__ == "__main__":
    for fn in (t_state, t_files, t_limits, t_figure, t_levels, t_frozen_feed, t_no_price_at_exit, t_confirm, t_quote_read, t_start_fails, t_blind_timer, t_unread_file, t_close_all, t_routes, t_resume_wording):
        print(f"── {fn.__name__}")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL ACCOUNT GUARD CHECKS PASSED")
