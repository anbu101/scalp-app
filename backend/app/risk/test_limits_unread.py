#!/usr/bin/env python3
# backend/app/risk/test_limits_unread.py — ── SETTINGS_KEPT_20270102 ── (TD-455; DEF-470, DEF-476) TC-KEPT-0050…0066, 0071
#
# The daily loss limit and the daily profit target while the settings file is there and cannot be read: no new trade, nothing is sold, and nothing is said at every check.
# The app's own loader on a real file of which chosen readings fail, its own trade book (real and paper trades of today), and the order paths as they are: SignalRouter and
# TradeStateManager of Scalp V1, the running-loss loops of Scalp V1, Bollinger and Harbor, the entries of Tigris and Icarus. Throw-away HOME, no network, no broker, never a real order.
# (The engines of Tigris and Icarus that ask again: engine/test_entry_on_time.py. The second condor: engine/ic/test_ic_later_orders.py.)
#
#   python3 backend/app/risk/test_limits_unread.py
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from datetime import datetime
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="limits_unread_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE / "engine")]

import app.api.telegram_api as TG                                                # noqa: E402
import app.config.strategy_loader as SL                                          # noqa: E402
import app.engine.signal_router as R                                             # noqa: E402
import app.event_bus.inapp_events as IE                                          # noqa: E402
import app.marketdata.zerodha_tick_engine as TICK                                # noqa: E402
import app.risk.risk_mtm_guard as M                                              # noqa: E402
import app.risk.strategy_max_loss_guard as G                                     # noqa: E402
import app.risk.unread_settings as U                                             # noqa: E402
import app.trading.paper_trade_recorder as REC                                   # noqa: E402
import app.trading.trade_state_manager as TSM                                    # noqa: E402
from app.db import paper_trades_repo as PR, sqlite as SQ, trades_repo as TR       # noqa: E402
from app.db.migrations import runner as RN                                       # noqa: E402
from app.db.sqlite import DB_PATH, get_conn                                      # noqa: E402
from app.engine.bb_options.bb_trade_manager import BBTradeManager                # noqa: E402
from app.engine.bb_options.gtt_monitor import GTTMonitor                         # noqa: E402
from app.engine.ha_options.ha_tick_engine import HAOptionsTickEngine             # noqa: E402
from app.engine.ha_options.ha_trade_manager import HATradeManager                # noqa: E402
from app.license import license_state                                            # noqa: E402

assert str(SL.STRATEGY_DIR).startswith(str(TMP)) and str(DB_PATH).startswith(str(TMP)), (SL.STRATEGY_DIR, DB_PATH)       # (never the real ones: DEF-113)
NS, LOOP = types.SimpleNamespace, SL.load_strategy_config_ex
FAILS, BELL, PHONE, SOLD, PAPER, WAITED, TELLERS = [], [], [], [], [], [], []
LOSS, PROFIT, UNREAD = "MAX_LOSS_HIT", "MAX_PROFIT_HIT", "SETTINGS_UNREADABLE"
SAID = {LOSS: ["MAX_LOSS"], PROFIT: ["MAX_PROFIT"], None: [], UNREAD: []}         # what the bell shows, once a day
SYM = "NIFTY2710526000PE"


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1100]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


READ = NS(n=0, bad=lambda n: False)


class File(type(Path())):
    def open(self, *a, **k):
        READ.n += 1
        if READ.bad(READ.n):
            raise OSError(24, "Too many open files", str(self))
        return super().open(*a, **k)


never, always = (lambda n: False), (lambda n: True)
SL._get_strategy_path = lambda sid: File(SL.STRATEGY_DIR / f"{sid}.json")
license_state.license_allows_strategy = lambda sid: True
IE.record_alert = lambda code, message, severity="warning", strategy_id="", symbol="", mode="live": BELL.append((code, message))
TG.notify_critical = PHONE.append
SEC = [0.0]                                                                      # the clock of the one who tells
U._spawn, U._clock = (lambda fn, name: TELLERS.append(fn)), (lambda: SEC[0])
U._sleep = lambda s: (WAITED.append(s), SEC.__setitem__(0, SEC[0] + s))
TSM.load_global_config = R.load_global_config = lambda: {"trade_on": True}
TSM.is_within_session = R.is_within_session = lambda *a: True                    # (whatever time it is now)
TSM._AG = NS(refuse=lambda *a, **k: False)
TSM.update_signal = lambda **k: None
TSM.TradeStateManager._restore_trade_from_db = lambda self: None
R.SignalRouter._any_paper_trade_open = lambda self: False
R._SIG_ARB_WINDOW_S = 0.0
REC.PaperTradeRecorder.record_entry = staticmethod(lambda **k: PAPER.append(k["symbol"]))
RN.run_migrations(get_conn())


# ── the trade book of today ──
def booked(sid, real=0, paper=0):
    """What was won or lost today, in real trades and in paper trades."""
    k = f"{time.monotonic_ns()}"
    if real:
        TR.insert_trade(trade_id=f"r{k}", strategy_id=sid, slot="CE1", symbol=SYM, token=1, entry_price=500.0, qty=100, buy_order_id="o", sl_price=0, tp_price=0, tp_mode="MANUAL")
        TR.close_trade(trade_id=f"r{k}", exit_price=500.0 + real / 100, exit_order_id="x", exit_reason="SL")
    if paper:
        opened(sid, f"p{k}", 500.0, 100)
        PR.close_paper_trade(paper_trade_id=f"p{k}", exit_price=500.0 + paper / 100, exit_reason="SL")


def opened(sid, i, px, qty):
    PR.insert_paper_trade(paper_trade_id=i, strategy_name=sid, trade_mode="PAPER", symbol=SYM, token=1, side="PE", entry_price=px, candle_ts=int(time.time()) - 60, sl_price=0.0, tp_price=0.0, rr=0.0,
                          lots=1, lot_size=qty, qty=qty, trade_direction="LONG", group_id=None, trade_class="x")


def save(sid, mode, **cfg):
    (SL.STRATEGY_DIR / f"{sid}.json").write_text(json.dumps({**SL.DEFAULT_STRATEGY_CONFIGS[sid], "trade_execution_mode": mode, **cfg}))


def reads(bad):
    READ.n, READ.bad = 0, bad


def day(sid, mode, real=0, paper=0, bad=never, **cfg):
    """A new day."""
    for x in (BELL, PHONE, SOLD, PAPER, WAITED, TELLERS):
        x.clear()
    IE.reset_alert_keys()
    U._telling.clear()
    conn = get_conn()
    for t in ("trades", "paper_trades"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    booked(sid, real, paper)
    save(sid, mode, **cfg)
    reads(bad)


quiet = lambda: not BELL and not PHONE                                           # noqa: E731
said = lambda: [c for c, _m in BELL]                                             # noqa: E731
blocked = lambda sid: IE.is_alert_active(f"riskblock:{sid}")                     # noqa: E731


# ───────────────────────────── a new trade ─────────────────────────────
def new_trade():
    print("May a new trade be opened?")
    limits = dict(max_loss=10000, max_profit=15000)
    book = {"LIVE": "real", "PAPER_LIVE": "real", "PAPER": "paper", "OFF": "paper"}
    wrong = []
    for mode, which in book.items():
        for real, paper in ((-12000, 0), (0, -12000), (16000, 0), (0, 17000), (-3000, -3000), (-12000, 17000), (17000, -12000), (0, 0)):
            pnl = real if which == "real" else paper
            want = LOSS if pnl <= -10000 else PROFIT if pnl >= 15000 else None
            for bad, n in ((never, 1), (lambda n: n == 1, 2), (lambda n: n <= 2, 3), (always, 3)):
                day("SCALP_V1", mode, real, paper, bad, **limits)
                got = G.evaluate_strategy_risk("SCALP_V1")
                if (got, READ.n, len(WAITED)) != (UNREAD if bad is always else want, n, n - 1) or sum(WAITED) > .61 or said() != SAID[got] or PHONE:
                    wrong.append((mode, real, paper, n, got, READ.n, WAITED[:], said()))
    check("TC-KEPT-0050", "limit 10,000, target 15,000, in every mode, with every mix of real and paper results: the answer comes from ONE reading and from its own book. A reading that fails is made again, twice in "
          "0.6 seconds. The file stays away: no new trade, and no word of a limit", not wrong, wrong[:4])
    wrong = []
    for real, want in ((-12000, True), (-3000, False)):
        for bad in (never, always):
            day("SCALP_V1", "LIVE", real, 0, bad, **limits)
            got = G.check_strategy_max_loss("SCALP_V1")
            if bool(got) != (want or bad is always) or got != (UNREAD if bad is always else LOSS if want else False):
                wrong.append((real, bad is always, got))
    check("TC-KEPT-0051", "the older question check_strategy_max_loss says the same: False = go on, otherwise the word why", not wrong, wrong)
    day("SCALP_V1", "LIVE", bad=always)
    a = G.evaluate_strategy_risk("SCALP_V1")
    reads(never)
    b = G.evaluate_strategy_risk("SCALP_V1")
    check("TC-KEPT-0052", "a strategy without a limit: nobody can know that while the file cannot be read, so no new trade; with the file it goes on", (a, b) == (UNREAD, None), (a, b))
    p, wrong = SL.STRATEGY_DIR / "SCALP_V1.json", []
    for what, text in (("cut off in the middle", None), ("empty", ""), ("a list", "[1, 2]"), ("one word", '"PAPER"')):
        day("SCALP_V1", "LIVE", -12000, 0, **limits)
        p.write_text(p.read_text()[:60] if text is None else text)
        got = (G.evaluate_strategy_risk("SCALP_V1"), G._limits("SCALP_V1"), G._strategy_mode("SCALP_V1"), G.today_realised_pnl("SCALP_V1"))
        if got != (UNREAD, (None, None), "", None):
            wrong.append((what, got))
    check("TC-KEPT-0053", "the file is damaged (cut off, empty, a list, one word): the same as unreadable: no limit, no mode and no result of today is made up", not wrong, wrong)
    day("SCALP_V1", "LIVE", -12000, 0, **limits)
    p.unlink()
    check("TC-KEPT-0053", "no file at all is a first start, not a fault: the built-in settings, Paper without a limit", G.evaluate_strategy_risk("SCALP_V1") is None and G._strategy_mode("SCALP_V1") == "PAPER", G._strategy_mode("SCALP_V1"))
    day("SCALP_V1", "LIVE", -12000, 0, max_loss="ten")
    check("TC-KEPT-0053", "a limit that is no number blocks as before, and is told apart from a file that cannot be read", G.evaluate_strategy_risk("SCALP_V1") == "RISK_CHECK_ERROR", G.evaluate_strategy_risk("SCALP_V1"))
    got = {}
    for lasts in (0, 3600):
        day("SCALP_V1", "LIVE", -12000, 0, always, **limits)
        for _ in range(100):
            G.evaluate_strategy_risk("SCALP_V1")
            M.is_day_blocked("SCALP_V1")
            M.mtm_breach_scalp_v1()
        a = (quiet(), len(TELLERS))
        SEC[0] = 0.0
        reads(lambda n: SEC[0] < lasts)
        TELLERS.pop()()                                                          # (its thread: it looks at the file until that can be read again)
        b = (said(), len(PHONE))
        reads(never)
        BELL.clear()
        got[lasts] = a + b + ({G.evaluate_strategy_risk("SCALP_V1") for _ in range(100)}, said())
    check("TC-KEPT-0054", "asked a hundred times while the file cannot be read: nothing is said at the checks. A fault that lasts an hour is two messages in all, \"cannot be read\" and \"can be read again\"; a short one is none, because no trade was left out. "
          "With the file the limit is there again, said once", got == {0: (True, 1, [], 0, {LOSS}, ["MAX_LOSS"]), 3600: (True, 1, ["MODE_DEGRADED", "SETTINGS_BACK"], 2, {LOSS}, ["MAX_LOSS"])}, got)


# ───────────────────────────── the block of the day ─────────────────────────────
def block():
    print("The block after a square-off on the running loss")
    for sid in ("SCALP_V1", "BB_V1", "BB_V2", "HA_V1"):
        day(sid, "LIVE", -12000, 0, always, max_loss=10000)
        IE.record_alert_once(f"riskblock:{sid}", "RISK_DAY_BLOCK", "x", severity="info", strategy_id=sid)
        BELL.clear()
        a = {M.is_day_blocked(sid) for _ in range(100)}
        kept = blocked(sid) and quiet() and not WAITED
        reads(never)
        b = (M.is_day_blocked(sid), blocked(sid))
        save(sid, "LIVE", max_loss=10000)
        reads(lambda n: n == 1)
        c = (M.is_day_blocked(sid), blocked(sid))
        save(sid, "LIVE", max_loss=20000)                                        # the user raises the limit
        reads(lambda n: n == 1)
        d = (M.is_day_blocked(sid), blocked(sid), M.is_day_blocked(sid), blocked(sid))
        check("TC-KEPT-0055", f"{sid}: the block stays while the file cannot be read (a hundred looks, without waiting, nothing said) and after it; the user raises the limit: it goes at the first look that can read that",
              a == {True} and kept and b == (True, True) and c == (True, True) and d == (True, True, False, False), (a, kept, b, c, d, BELL))
    day("SCALP_V1", "LIVE", -3000, -12000, lambda n: n == 2, max_loss=10000)
    IE.record_alert_once("riskblock:SCALP_V1", "RISK_DAY_BLOCK", "x", severity="info", strategy_id="SCALP_V1")
    check("TC-KEPT-0055", "limit and result of today come from one reading: a block that is over goes, whatever the next reading would be", M.is_day_blocked("SCALP_V1") is False and READ.n == 1, READ.n)


# ───────────────────────────── the running loss ─────────────────────────────
PRICE = [0.0]
M._resolve_ltp = lambda s, executor=None: PRICE[0]


def trade(px=100.0, qty=1000, direction="LONG", **k):
    return NS(symbol=SYM, buy_price=px, entry_price=px, qty=qty, trade_direction=direction, gtt_id="g", **k)


LEG = trade()
STATE = NS(in_trade=False, active_trade=LEG, active_trade_leg2=None)
CHECKS = {
    "SCALP_V1": lambda mode: M.mtm_breach_scalp_v1(),
    "BB_V1": lambda mode: M.mtm_breach_bb("BB_V1", mode, STATE, None),
    "BB_V2": lambda mode: M.mtm_breach_bb("BB_V2", mode, None, STATE),
    "HA_V1": lambda mode: M.mtm_breach_ha(mode, NS(_live={"CE": LEG})),
}


def running():
    print("The running loss")
    REG = TSM.TradeStateManager._REGISTRY
    REG["SCALP_V1"] = {"CE1": NS(active_trade=LEG)}
    for sid, look in CHECKS.items():
        wrong = []
        for real, paper, px, want in ((20000, 0, 88.0, ""), (-6000, 0, 95.0, "MAX_LOSS"), (-6000, 9000, 97.0, ""), (-6000, 9000, 95.0, "MAX_LOSS"), (0, -9000, 95.0, ""), (9000, 0, 108.0, "MAX_PROFIT"), (-9000, 9000, 108.0, "")):
            PRICE[0] = px                                                        # the open real trade: 1,000 units, bought at 100
            for bad in (never, lambda n: n == 1, lambda n: n == 2, lambda n: n >= 2, always):
                day(sid, "LIVE", real, paper, bad, max_loss=10000, max_profit=15000)
                got = look("LIVE")
                failed = READ.bad(1)
                if bool(got) != (bool(want) and not failed) or (got and want not in got) or blocked(sid) != bool(got) or (not got and not quiet()) or PHONE or WAITED:
                    wrong.append((real, paper, px, want, got, READ.n, BELL[:]))
                reads(never)
                if want and not got and want not in str(look("LIVE")):           # three seconds later
                    wrong.append(("next", real, paper, px, want))
        check("TC-KEPT-0056", f"{sid}: limit 10,000, target 15,000, a real trade open. One look goes by one reading: no square-off that the real book does not ask for (+20,000 booked and -12,000 open is none), and one that it "
              "asks for comes at the next look that can read the settings", not wrong, wrong[:4])
        day(sid, "LIVE", -6000, 0, always, max_loss=10000)
        PRICE[0] = 95.0
        got = {look("LIVE") for _ in range(100)}
        check("TC-KEPT-0057", f"{sid}: five minutes without the file, the limit is passed meanwhile: nothing is sold, nothing is said, no block is set", got == {None} and quiet() and not blocked(sid) and not WAITED, (got, BELL))
        day(sid, "PAPER", 20000, -6000, never, max_loss=10000)
        opened(sid, "open", 100.0, 1000)
        PRICE[0] = 95.0
        a = look("PAPER")
        day(sid, "PAPER", -20000, 6000, lambda n: n == 1, max_loss=10000)
        opened(sid, "open", 100.0, 1000)
        b = (look("PAPER"), look("PAPER"))
        check("TC-KEPT-0058", f"{sid} on PAPER: the paper book and its open trade, as before; not the real book", "MAX_LOSS" in str(a) and b == (None, None) and not blocked(sid), (a, b))


def loops():
    print("…and the loops that sell")
    REG = TSM.TradeStateManager._REGISTRY
    gone = []

    def slot():
        m = NS(active_trade=trade())
        m._force_exit = lambda why: (gone.append(why), setattr(m, "active_trade", None))
        return m
    TICK.LTPStore.update(SYM, 95.0)
    M._resolve_ltp = lambda s, executor=None: TICK.LTPStore.get(s)
    import app.execution.executor_factory as EF
    EF.get_executor_for_strategy = lambda sid: None

    def scalp_loop(passes=1):
        for _ in range(passes):
            TICK.ZerodhaTickEngine._maybe_mtm_squareoff(NS(strategy_id="SCALP_V1", _last_mtm_check_ts=0.0))
            for t in [t for t in threading.enumerate() if t.name.startswith("scalp-v1-max-loss")]:
                t.join(5)
    day("SCALP_V1", "LIVE", -6000, 0, never, max_loss=10000)
    REG["SCALP_V1"] = {"CE1": slot()}
    opened("SCALP_V1", "mine", 100.0, 1)                                         # (a paper trade of an earlier mode stays what it is)
    scalp_loop()
    n, wrong = READ.n, []
    a = gone == ["MAX_LOSS"] and n >= 2
    for k in range(1, n + 1):
        gone.clear()
        day("SCALP_V1", "LIVE", -6000, 0, lambda i: i == k, max_loss=10000)
        REG["SCALP_V1"] = {"CE1": slot()}
        opened("SCALP_V1", "mine", 100.0, 1)
        scalp_loop()
        first = list(gone)
        scalp_loop(3)
        if gone != ["MAX_LOSS"] or (k > 1 and first != ["MAX_LOSS"]) or len(PR.get_all_open_paper_trades("SCALP_V1")) != 1 or said().count("MAX_LOSS_SQUAREOFF") != 1:
            wrong.append((k, first, gone[:], BELL[:]))
    check("TC-KEPT-0059", f"Scalp V1, LIVE, the limit is passed: whichever of the {n} readings of one look fails, the REAL trade is sold, once, now or three seconds later. No paper trade is closed in its place, and it is said once",
          a and not wrong, (a, n, wrong))

    left = lambda: (gone[:], len(PR.get_all_open_paper_trades("SCALP_V1")))      # noqa: E731

    def paper(lost, px, bad, shut=False, known=True):
        """On PAPER, and a real trade from before the switch is still open. One look."""
        gone.clear()
        day("SCALP_V1", "PAPER", 0, lost, never, max_loss=10000)
        opened("SCALP_V1", "mine", px, 1000)
        if shut:
            M.record_alert_once(M._day_block_key("SCALP_V1"), "RISK_DAY_BLOCK", "x", severity="info", strategy_id="SCALP_V1")
        REG["SCALP_V1"] = {"CE1": slot()}
        SL._LAST_MODE["SCALP_V1"] = "PAPER" if known else ""
        reads(bad)
        scalp_loop()
        return left()
    TICK.LTPStore.update(SYM, 99.0)
    full, n, wrong = paper(-6000, 104.0, never), READ.n, []
    for k in range(1, n + 1):
        first = paper(-6000, 104.0, lambda i: i == k)
        scalp_loop()
        if first[0] or left() != ([], 0):
            wrong.append((k, first, left()))
    for known in (True, False):
        paper(-12000, 99.0, always, shut=True, known=known)
        scalp_loop(20)
        if left() != ([], 0 if known else 1):
            wrong.append(("the day is closed already", known, left()))
    check("TC-KEPT-0071", f"Scalp V1 was set to PAPER with a real trade still open, and the paper book passes the limit, or has passed it: whichever of the {n} readings fails, or all of them, only the paper trade is closed, now or three "
          "seconds later. The real one is left alone, also when nothing at all is known about the mode", full == ([], 0) and n >= 2 and not wrong, (full, n, wrong))
    gone.clear()
    day("SCALP_V1", "LIVE", 20000, 0, always, max_loss=10000)
    TICK.LTPStore.update(SYM, 88.0)
    REG["SCALP_V1"] = {"CE1": slot()}
    scalp_loop(100)
    b = (gone[:], quiet())
    eod = []
    tm = NS(_mode=lambda: "LIVE", _live={"CE": LEG}, eod_squareoff=lambda: eod.append(1))
    day("HA_V1", "LIVE", 20000, 0, always, max_loss=10000)
    for _ in range(100):
        HAOptionsTickEngine._maybe_mtm_squareoff(NS(STRATEGY_ID="HA_V1", _last_mtm_check_ts=0.0, _trade_manager=tm, executor=None))
    c = (eod[:], quiet())
    got = {}
    for sid in ("BB_V1", "BB_V2"):
        day(sid, "LIVE", 20000, 0, always, max_loss=10000)
        g = NS(_gtt_kill=NS(retry=lambda *a, **k: None), executor=None, _page=None, strategy_id=sid, trade_mode="LIVE", ce_state=STATE, pe_state=None, trade_manager=NS(eod_squareoff=lambda: eod.append(sid)), _finish_exit=lambda *a: None)
        for _ in range(100):
            GTTMonitor._check_all(g)
        got[sid] = (eod[:], quiet())
    check("TC-KEPT-0060", "+20,000 booked, the open real trade stands at -12,000, limit 10,000, five minutes without the file: no loop of Scalp V1, Harbor and Bollinger sells, and none says anything",
          b == c == got["BB_V1"] == got["BB_V2"] == ([], True), (b, c, got, BELL[:3]))
    eod.clear()
    TICK.LTPStore.update(SYM, 95.0)
    for sid, go in (("HA_V1", lambda: HAOptionsTickEngine._maybe_mtm_squareoff(NS(STRATEGY_ID="HA_V1", _last_mtm_check_ts=0.0, _trade_manager=tm, executor=None))),
                    ("BB_V1", lambda: GTTMonitor._check_all(NS(**{**vars(g), "strategy_id": "BB_V1"}))), ("BB_V2", lambda: GTTMonitor._check_all(g))):
        day(sid, "LIVE", -6000, 0, never, max_loss=10000)
        go()
    check("TC-KEPT-0060", "…the limit is really passed and the file can be read: they sell, as before", len(eod) == 3, eod)
    REG.clear()


# ───────────────────────────── Scalp V1: from the signal to the order ─────────────────────────────
class Seller:
    """Takes the order and fills nothing: the size is what counts here."""
    resolve_symbol = staticmethod(lambda s: s)

    def place_sell_entry(self, *, symbol, token, qty):
        SOLD.append(qty)
        return "o1", 100.0, 0

    def place_buy(self, symbol, token, qty):
        SOLD.append(-qty)
        return "o1", 100.0, 0


def scalp(way="sell", selected=None):
    TSM.TradeStateManager._REGISTRY.clear()
    TSM.TradeStateManager("SCALP_V1", "PE1", Seller(), TMP / f"slot{time.monotonic_ns()}.json", None)
    r = R.SignalRouter("SCALP_V1")
    if selected is not None:
        r._load_selected_symbols = lambda: (setattr(r, "_sel_read_ok", True), (set(), {selected}))[1]
    before = set(threading.enumerate())
    (r.route_buy_signal if way == "buy" else r.route_sell_signal)(symbol=SYM, token=1, candle_ts=1798600000, entry_price=160.0, sl_price=170.0, tp_price=140.0)
    t0 = time.monotonic()
    while set(threading.enumerate()) - before and time.monotonic() - t0 < 20:
        time.sleep(.001)


def scalp_v1():
    print("Scalp V1, from the signal to the order")
    size = dict(quantity={"lots": 1, "lot_size": 65}, max_loss=10000)
    for way, sign in (("sell", 1), ("buy", -1)):
        day("SCALP_V1", "LIVE", -3000, 0, **size)
        scalp(way)
        ok, n, wrong = SOLD == [65 * sign] and quiet(), READ.n, []
        for real, want in ((-3000, [65 * sign]), (-12000, [])):
            for k in range(1, n + 1):
                for many in (1, 2, 50):
                    day("SCALP_V1", "LIVE", real, 0, lambda i: k <= i < k + many, **size)
                    scalp(way)
                    if SOLD != ([] if many == 50 else want) or PAPER or sum(WAITED) > .61 or PHONE or said() not in ([], SAID[LOSS] if real == -12000 else []):
                        wrong.append((real, k, many, SOLD[:], PAPER[:], WAITED[:], BELL[:]))
        check("TC-KEPT-0061", f"LIVE with 1 lot and a limit of 10,000, a {way} signal, {n} readings of the file on the way, one, two or all of them fail: 3,000 lost today is an order of 65 units (none if the file stays away), "
              "12,000 lost today is never an order", ok and n >= 3 and not wrong, (ok, n, wrong[:3]))
    day("SCALP_V1", "LIVE", 0, 0, always, **size)
    scalp(selected="NIFTY2710525000PE")
    a = (SOLD[:], PAPER[:], WAITED[:], len(TELLERS), quiet())
    day("SCALP_V1", "LIVE", 0, 0, always, **size)
    scalp(selected=SYM)
    b = (SOLD[:], PAPER[:], len(WAITED), len(TELLERS))
    check("TC-KEPT-0062", "a signal in a strike that the user does not trade, and the file cannot be read: dropped at once, without waiting (the thread brings the prices) and without a word; in a strike that is traded: two more tries, then it is said",
          a == ([], [], [], 0, True) and b == ([], [], 2, 1), (a, b))
    day("SCALP_V1", "PAPER", 0, -12000, **size)
    scalp()
    a = (SOLD[:], PAPER[:])
    day("SCALP_V1", "PAPER", -12000, -3000, **size)
    scalp()
    check("TC-KEPT-0063", "on PAPER the paper book counts, as before: 12,000 lost there is no paper trade; 12,000 lost in real trades earlier that day does not stop it", a == ([], []) and PAPER == [SYM] and not SOLD, (a, PAPER, SOLD))
    TSM.TradeStateManager._REGISTRY.clear()


# ───────────────────────────── Bollinger and Harbor ─────────────────────────────
def others():
    print("Bollinger and Harbor")
    got = {}
    for sid in ("BB_V1", "BB_V2"):
        for real, bad in ((-12000, never), (-12000, always), (-3000, always), (-3000, never), (-12000, lambda n: n == 1)):
            day(sid, "LIVE", real, 0, bad, max_loss=10000)
            m = object.__new__(BBTradeManager)
            m.strategy_id, m.symbol_fut = sid, "FUT"                             # (past the limit it looks for the future's price: there is none here)
            log, mod = [], sys.modules[BBTradeManager.__module__]
            keep, mod.write_audit_log = mod.write_audit_log, log.append
            m._enter("CE", effective_mode="LIVE")
            mod.write_audit_log = keep
            # ── ONE_READ_MORE_20270102 ── the entry takes ONE reading, for the limits too: without it there is no attempt at all, and nothing in the log
            got[sid, real, bad is always, bad is never] = (log[-1].split("reason=")[-1].split("] ")[-1] if log else UNREAD) + ("" if not PHONE and said() in ([], SAID[LOSS]) else " + said")
    want = {(-12000, False, True): LOSS, (-12000, True, False): UNREAD, (-3000, True, False): UNREAD, (-3000, False, True): "No FUT LTP", (-12000, False, False): LOSS}
    check("TC-KEPT-0064", "Bollinger V1 and V2: the limit reached is no entry, also when a reading fails; the file stays away: no entry, and no message", all(v == want[k[1:]] for k, v in got.items()) and len(got) == 10, got)
    got = {}
    for real, bad in ((-12000, never), (-12000, always), (-3000, always), (-3000, never), (-12000, lambda n: n == 1)):
        day("HA_V1", "LIVE", real, 0, bad, max_loss=10000)
        m = object.__new__(HATradeManager)
        m.strategy_id = "HA_V1"                                                  # ── ONE_READ_MORE_20270102 ── (one reading for mode, size and limits)
        m._mode, m._rr, m._qty, m._apply_target_override = (lambda cfg: "LIVE"), (lambda cfg: 2.0), (lambda cfg: 65), (lambda e, tp, cfg: tp)
        m._enter_live = lambda *a: SOLD.append(a[-1]) or True
        m.enter(SYM, "PE", 100.0, 90.0)
        got[real, bad is always, bad is never] = (SOLD[:], not PHONE and said() in ([], SAID[LOSS]))
    check("TC-KEPT-0065", "Harbor: the same", got == {(-12000, False, True): ([], True), (-12000, True, False): ([], True), (-3000, True, False): ([], True), (-3000, False, True): ([65], True), (-12000, False, False): ([], True)}, got)


# ───────────────────────────── Tigris and Icarus: one entry a day ─────────────────────────────
def once_a_day():
    print("Tigris and Icarus, one entry a day")
    import test_fleet_live as F                                                  # the real managers on a made-up account
    for name, sid in (("Tigris", "TSG_V1"), ("Icarus", "IC_V2")):
        mod = F.TS if sid == "TSG_V1" else F.ICM

        def fleet(real, bad):
            with contextlib.redirect_stdout(io.StringIO()):
                f = F.Fleet()
            SL.load_strategy_config_ex, SQ.DB_PATH = LOOP, DB_PATH               # (the harness puts its own in)
            vars(SQ._local).pop("conn", None)
            day(sid, "LIVE", real, 0, bad, max_loss=10000)
            mod.check_strategy_max_loss, mod.is_day_blocked = G.check_strategy_max_loss, M.is_day_blocked
            f.said = []
            F.TS.TsgManager._alert = lambda s, code, msg, **kw: f.said.append(code)
            f.keep, F.ICM.record_alert = F.ICM.record_alert, lambda code, *a, **kw: f.said.append(code)
            return f

        def go(f):
            with contextlib.redirect_stdout(io.StringIO()):
                ok = f.ts_enter() if sid == "TSG_V1" else f.ic_enter()
            return bool(ok), len(f.kite.orders)
        over = (lambda f: f.ts.latched_today()) if sid == "TSG_V1" else (lambda f: f.ic._latch_today())
        f = fleet(-3000, always)
        tries = [go(f) for _ in range(20)]
        a = (set(tries), bool(over(f)), f.said[:], quiet(), (getattr(f.ic, "og_refused", None) or ("UNKNOWN",))[0][:7])
        reads(never)
        b = go(f)
        F.ICM.record_alert = f.keep
        f = fleet(-12000, always)
        c = ({go(f) for _ in range(20)}, f.said[:])
        reads(never)
        c += (go(f), go(f), [x for x in f.said if "MAX_LOSS" in x])
        F.ICM.record_alert = f.keep
        f = fleet(-12000, lambda n: n == 1)
        d = go(f)
        F.ICM.record_alert = f.keep
        check("TC-KEPT-0066", f"{name}: the limits cannot be read at the entry: no order, nothing said, and the day is not given up: with the file it is opened. The limit is really reached: no order before and after, and it is said as before",
              a == ({(False, 0)}, False, [], True, "UNKNOWN") and b[0] and b[1] >= 4 and c == ({(False, 0)}, [], (False, 0), (False, 0), ["TSG_MAX_LOSS"] if sid == "TSG_V1" else []) and d == (False, 0), (a, b, c, d))


def main():
    t = datetime.now()
    if t.hour == 23 and t.minute >= 57 or t.hour == 0 and t.minute < 1:
        time.sleep(240)                                                          # (the book of "today" must not change in the middle)
    parts = [f for f in (new_trade, block, running, loops, scalp_v1, others, once_a_day) if not sys.argv[1:] or f.__name__ in sys.argv[1:]]
    for f in parts:
        f()
    print(f"\n{'FAILED: ' + ', '.join(sorted(set(FAILS))) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
