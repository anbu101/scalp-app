#!/usr/bin/env python3
# backend/app/risk/test_unread_settings.py — ── ONE_READ_20270101 ── (TD-451; DEF-461, DEF-463, DEF-464) TC-ONEREAD-0040…0059, 0066
#
# A settings file that is there and cannot be read: what is said about it (risk/unread_settings.py), and what a signal of Scalp V1 and of Breaker does then: the real
# SignalRouter, TradeStateManager and BrkManager, the app's own loader, a real file of which chosen readings fail. A real order has the user's size or there is none,
# and no LIVE signal becomes a paper trade. Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/risk/test_unread_settings.py
import json
import os
import resource
import socket
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="one_read_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.api.telegram_api as TG                                                # noqa: E402
import app.config.strategy_loader as SL                                          # noqa: E402
import app.engine.brk.brk_manager as B                                           # noqa: E402
import app.engine.signal_router as R                                             # noqa: E402
import app.event_bus.inapp_events as IE                                          # noqa: E402
import app.risk.unread_settings as U                                             # noqa: E402
import app.trading.paper_trade_recorder as PR                                    # noqa: E402
import app.trading.trade_state_manager as TSM                                    # noqa: E402

assert str(SL.STRATEGY_DIR).startswith(str(TMP)), SL.STRATEGY_DIR                # (never the real settings: DEF-113)
FAILS, BELL, PHONE, SOLD, PAPER, WAITED, TELLERS = [], [], [], [], [], [], []
DAY, SEC = [time.time()], [0.0]                                                  # which day it is, and the clock of the one who tells


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


READ = types.SimpleNamespace(n=0, bad=lambda n: False)


class File(type(Path())):
    def open(self, *a, **k):
        READ.n += 1
        if READ.bad(READ.n):
            raise OSError(24, "Too many open files", str(self))
        return super().open(*a, **k)


def waits(s):
    WAITED.append(s)
    SEC[0] += s


SL._get_strategy_path = lambda sid: File(SL.STRATEGY_DIR / f"{sid}.json")
IE.record_alert = lambda code, message, severity="warning", strategy_id="", symbol="", mode="live": BELL.append((code, strategy_id, severity, mode, message))
TG.notify_critical = PHONE.append
REAL_SPAWN = U._spawn
U._spawn, U._sleep, U._clock, U.time = (lambda fn, name: TELLERS.append(fn)), waits, (lambda: SEC[0]), types.SimpleNamespace(time=lambda: DAY[0])
TSM.load_global_config = R.load_global_config = lambda: {"trade_on": True}
TSM.is_within_session = R.is_within_session = lambda *a: True                    # (whatever time it is now)
TSM.check_strategy_max_loss = R.check_strategy_max_loss = lambda sid, cfg=None: False      # ── SETTINGS_KEPT_20270102 ── (the limits with a file that cannot be read: test_limits_unread.py)
TSM._AG = types.SimpleNamespace(refuse=lambda *a, **k: False)
TSM.update_signal = lambda **k: None
TSM.TradeStateManager._restore_trade_from_db = lambda self: None                 # (there is no trade book here)
R.SignalRouter._any_paper_trade_open = lambda self: False
R._SIG_ARB_WINDOW_S = 0.0
PR.PaperTradeRecorder.record_entry = staticmethod(lambda **k: PAPER.append(k["symbol"]))


def save(sid, mode, **cfg):
    (SL.STRATEGY_DIR / f"{sid}.json").write_text(json.dumps({**SL.DEFAULT_STRATEGY_CONFIGS[sid], "trade_execution_mode": mode, **cfg}))


def fresh(sid, mode, bad=lambda n: False, **cfg):
    for x in (BELL, PHONE, SOLD, PAPER, WAITED, TELLERS):
        x.clear()
    IE.reset_alert_keys()
    U._telling.clear()
    save(sid, mode, **cfg)
    READ.n, READ.bad = 0, bad


def told(lasts=0.0):
    """The one who tells runs now: the file can be read again after so many seconds. -> (bell: code and mode, phone: how many)"""
    SEC[0] = 0.0
    READ.bad = lambda n: SEC[0] < lasts
    while TELLERS:
        TELLERS.pop(0)()
    READ.bad = lambda n: False
    return [(b[0], b[3]) for b in BELL], len(PHONE)


GONE, BACK = "MODE_DEGRADED", "SETTINGS_BACK"


def words():
    print("What is said")
    for name, lasts, want in (("for an instant", 0, ([(BACK, "live")], 1)), ("for 50 seconds", 50, ([(BACK, "live")], 1)), ("for an hour", 3600, ([(GONE, "live"), (BACK, "live")], 2))):
        fresh("SNX_V1", "LIVE")
        U.left_out("SNX_V1", "SENSEX2710785000CE", was="LIVE")
        quiet, got = (list(BELL), list(PHONE)), told(lasts)
        check("TC-ONEREAD-0050" if lasts < 60 else "TC-ONEREAD-0051", f"LIVE, a trade was left out, the file cannot be read {name}: " + (
              "one message, when it can be read again, on the bell and on the phone" if lasts < 60 else "one message after a minute, one when it can be read again, both on the phone too"),
              quiet == ([], []) and got == want and all("SENSEX2710785000CE" in b[4] and b[4].startswith("Sphinx: its settings") for b in BELL) and PHONE[0]["mode"] == "LIVE", (quiet, got, BELL))
    fresh("SNX_V1", "PAPER")
    U.left_out("SNX_V1", "X", was="PAPER")
    a = told(3600)
    fresh("SNX_V1", "OFF")
    U.left_out("SNX_V1", "X", was="OFF")
    b = told(3600)
    check("TC-ONEREAD-0052", "PAPER: in the bell only. OFF: nothing", a == ([(GONE, "paper"), (BACK, "paper")], 0) and b == ([], 0), (a, b))
    fresh("SNX_V1", "LIVE")
    U.left_out("SNX_V1", "X", was="PAPER")
    a = told()
    fresh("SNX_V1", "OFF")
    U.left_out("SNX_V1", "X")
    b = told()
    check("TC-ONEREAD-0052", "the mode that counts is the one in the file when it can be read again, whatever was known before: now LIVE, so the phone hears it; now OFF, so nothing is said", a == ([(BACK, "live")], 1) and b == ([], 0), (a, b))
    fresh("SNX_V1", "PAPER")
    U.left_out("SNX_V1", "X")
    check("TC-ONEREAD-0053", "nobody knows the mode, and it lasts: told as for LIVE, on the phone too. It is a PAPER one: the phone hears that it is over as well", told(3600) == ([(GONE, "live"), (BACK, "paper")], 2), (BELL, PHONE))
    fresh("SNX_V1", "LIVE")
    for x in ("A", "B", "B", "C"):
        U.left_out("SNX_V1", x)
    n = len(TELLERS)
    check("TC-ONEREAD-0054", "three trades left out in one fault: one message that counts them", n == 1 and told() == ([(BACK, "live")], 1) and "3 trades" in BELL[0][4], (n, BELL))
    U.left_out("SNX_V1", "D")
    check("TC-ONEREAD-0054", "…and a fault after that is said again", told() == ([(BACK, "live")] * 2, 2) and "trade in D" in BELL[1][4], BELL)
    fresh("SNX_V1", "LIVE")
    keep, U._spawn = U._spawn, lambda fn, name: (_ for _ in ()).throw(RuntimeError("can't start new thread"))
    U.left_out("SNX_V1", "A")
    U._spawn = keep
    U.left_out("SNX_V1", "B")
    check("TC-ONEREAD-0054", "…the computer has no thread left for it: nothing breaks, and the next trade that is left out is said", told() == ([(BACK, "live")], 1), BELL)
    fresh("EMC_V1", "LIVE")
    U.left_out("EMC_V1")
    a = told(50)
    U.left_out("EMC_V1")
    check("TC-ONEREAD-0055", "the day is not set up yet and no trade was left out: a word only when it lasts a minute", a == ([], 0) and told(300) == ([(GONE, "live"), (BACK, "live")], 2), (a, BELL))
    fresh("SCALP_V1", "PAPER")
    U.left_out("SCALP_V1", "X", daily=True)
    told()
    save("SCALP_V1", "LIVE")
    for _ in range(3):
        U.left_out("SCALP_V1", "X", daily=True)
        told()
    a = [(b[0], b[3]) for b in BELL], len(PHONE)
    DAY[0] += 86400
    U.left_out("SCALP_V1", "X", daily=True)
    check("TC-ONEREAD-0056", "once a day: three more faults that day are one message, and one on PAPER before it does not use it up; the next day it is said again", a == ([(BACK, "paper"), (BACK, "live")], 1) and told()[1] == 2, (a, BELL))
    for faults, want in (((0, 3600, 3600, 0), [[BACK], [GONE, BACK], [], []]), ((3600, 0, 3600), [[GONE, BACK], [], []])):
        fresh("BRK_V1", "LIVE")
        got = []
        for lasts in faults:
            n = len(BELL)
            U.left_out("BRK_V1", "X", daily=True)
            told(lasts)
            got.append([b[0] for b in BELL[n:]])
        check("TC-ONEREAD-0066", f"once a day, and the faults of this day last {faults} seconds: nothing is said twice, except that after \"cannot be read\" there always comes \"can be read again\"",
              got == want and len(PHONE) == sum(map(len, want)), (got, len(PHONE)))

    # no pretended fault: the computer really has no open file left, so nobody can reach Telegram either
    fresh("SNX_V1", "LIVE")
    fresh_phone = []

    def phone(d):
        socket.socket().close()
        fresh_phone.append(d["message"])
    keep = U._spawn, U._sleep, U._clock, U.LOOK_S, TG.notify_critical
    U._spawn, U._sleep, U._clock, U.LOOK_S, TG.notify_critical = REAL_SPAWN, time.sleep, time.monotonic, 0.02, phone
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    held, before = [], set(threading.enumerate())
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (200, hard))
        try:
            while True:
                held.append(os.open(os.devnull, os.O_RDONLY))
        except OSError:
            pass
        got = U.settings_to_trade("SNX_V1", "SENSEX2710785000CE", tries=2, pause_s=.01)
        time.sleep(.2)
        during = list(fresh_phone)
    finally:
        for h in held:
            os.close(h)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    for t in set(threading.enumerate()) - before:
        t.join(10)
    U._spawn, U._sleep, U._clock, U.LOOK_S, TG.notify_critical = keep
    check("TC-ONEREAD-0057", "the computer really has no open file left: no trade; the message goes out when that is over, and reaches the phone", got is None and during == [] and len(fresh_phone) == 1 and len(BELL) == 1, (got, during, fresh_phone, BELL))


# ───────────────────────────── Scalp V1 ─────────────────────────────
class Seller:
    """Takes the order and fills nothing: the size is what counts here."""

    def resolve_symbol(self, s):
        return s

    def place_sell_entry(self, *, symbol, token, qty):
        SOLD.append(qty)
        return "o1", 100.0, 0

    def place_buy(self, symbol, token, qty):
        SOLD.append(-qty)
        return "o1", 100.0, 0


def scalp(way="sell", n=0):
    """One signal of Scalp V1, from the router's gates to the order."""
    TSM.TradeStateManager._REGISTRY.clear()
    TSM.TradeStateManager("SCALP_V1", "PE1", Seller(), TMP / f"slot{time.monotonic_ns()}.json", None)
    r, k = R.SignalRouter("SCALP_V1"), dict(symbol="NIFTY2710526000PE", token=1, candle_ts=1798600000 + n, entry_price=160.0, sl_price=170.0, tp_price=140.0)
    before = set(threading.enumerate())
    (r.route_buy_signal if way == "buy" else r.route_sell_signal)(**k)
    t0 = time.monotonic()
    while set(threading.enumerate()) - before and time.monotonic() - t0 < 20:    # (the choice of the signal and the order each have a thread of their own)
        time.sleep(.001)


def scalp_v1():
    print("Scalp V1")
    size = dict(quantity={"lots": 1, "lot_size": 65})
    for way, sign in (("sell", 1), ("buy", -1)):
        fresh("SCALP_V1", "LIVE", **size)
        scalp(way)
        got, n = list(SOLD), READ.n
        check("TC-ONEREAD-0040", f"LIVE with 1 lot, a {way} signal: a real order of 65 units ({n} readings of the file on the way)", got == [65 * sign] and n >= 4 and not PAPER and not TELLERS, (got, n, PAPER))
        wrong = []
        for k in range(1, n + 1):
            for many in (1, 2, 50):
                fresh("SCALP_V1", "LIVE", lambda i: k <= i < k + many, **size)
                scalp(way)
                waited = sum(WAITED)
                if SOLD != ([] if many == 50 else [65 * sign]) or PAPER or waited > .61 or told() != (([(BACK, "live")], 1) if many == 50 else ([], 0)):
                    wrong.append((k, many, list(SOLD), list(PAPER), list(BELL), waited))
        check("TC-ONEREAD-0041", f"LIVE, a {way} signal: whichever reading fails (session, mode, side, size), it is made again at once: a real order of 65 units. The file stays away: no order, and that is said. Never the built-in 10 lots, never a paper trade", not wrong, wrong[:3])
    fresh("SCALP_V1", "LIVE", lambda n: True, **size)
    for i in range(4):
        scalp(n=i)
    n = len(TELLERS)
    check("TC-ONEREAD-0042", "LIVE: the file cannot be read all day: four signals, no order, no paper trade; said after a minute and when it is over, on the bell and on the phone",
          not SOLD and not PAPER and n == 1 and told(20000) == ([(GONE, "live"), (BACK, "live")], 2), (SOLD, PAPER, n, BELL, PHONE))
    fresh("SCALP_V1", "PAPER", **size)
    scalp()
    check("TC-ONEREAD-0043", "PAPER: handed to the paper book, as before", PAPER == ["NIFTY2710526000PE"] and not SOLD and not TELLERS, (PAPER, SOLD))
    fresh("SCALP_V1", "PAPER", lambda n: True, **size)
    scalp()
    check("TC-ONEREAD-0043", "PAPER, and the file cannot be read at the signal: no trade, a line in the bell, nothing on the phone", not PAPER and not SOLD and told() == ([(BACK, "paper")], 0), (PAPER, SOLD, BELL, PHONE))
    for bad in (lambda n: False, lambda n: True):
        fresh("SCALP_V1", "OFF", bad, **size)
        scalp()
        check("TC-ONEREAD-0044", f"OFF{', and the file cannot be read' if bad(1) else ''}: no trade, and nothing is said", told() == ([], 0) and not PAPER and not SOLD, (PAPER, SOLD, BELL))
    fresh("SCALP_V1", "LIVE", lambda n: n <= 50, **size)
    scalp()
    check("TC-ONEREAD-0045", "the first signal after a start, and the file cannot be read: no trade, and the phone hears it", not PAPER and not SOLD and told() == ([(BACK, "live")], 1), (PAPER, SOLD, BELL, PHONE))
    fresh("SCALP_V1", "LIVE", **size)
    scalp()
    settings_way = READ.n                                                        # (its last reading is the one of the order)
    for mode in ("PAPER", "OFF"):
        fresh("SCALP_V1", "LIVE", lambda n: n == settings_way and save("SCALP_V1", mode, quantity={"lots": 10, "lot_size": 65}), **size)
        scalp()
        check("TC-ONEREAD-0059", f"LIVE at the signal, saved as {mode} with 10 lots before the order step has read them: no real order", not SOLD and not PAPER and READ.n == settings_way, (SOLD, PAPER, READ.n, settings_way))
    fresh("SCALP_V1", "PAPER_LIVE", **size)
    scalp()
    check("TC-ONEREAD-0040", "set to Paper and Live: a real order of 65 units", SOLD == [65] and not PAPER, (SOLD, PAPER))
    fresh("SCALP_V1", "BOTH", **size)
    scalp()
    check("TC-ONEREAD-0058", "a mode in the file that the app does not write itself is no real order, as before", not SOLD and PAPER == ["NIFTY2710526000PE"], (SOLD, PAPER))


# ───────────────────────────── Breaker ─────────────────────────────
class Broker:
    def __init__(self):
        self.sent, self.stops = [], []

    def place_buy(self, symbol, token, qty):
        self.sent.append(qty)
        return "b1", 181.0, qty

    def place_gtt_oco(self, symbol, qty, sl, tp, last_price=None, direction=None):
        self.stops.append((qty, sl, tp))
        return 77

    place_market_sell = get_order_fill = cancel_gtt_verified = get_gtt_status = get_open_positions_or_none = lambda self, *a, **k: None


ROWS = []
B.insert_paper_trade = lambda **k: ROWS.append((k["trade_mode"], k["qty"]))
B.get_conn = lambda: None
B.record_alert = lambda *a, **k: None
B.BrkManager._notify = lambda self, *a: None


def breaker(mode, bad=lambda n: False, lots=2, day_lots=None):
    fresh("BRK_V1", mode, bad, quantity={"lots": lots, "lot_size": 65}, sl_pts=10, tp_pts=30)
    ROWS.clear()
    m = B.BrkManager(Broker())
    m.day_lots = day_lots
    return m, m.open_trade(symbol="NIFTY2710526000CE", token=1, side="CE", tag="BRK", ltp=180.0, sl_px=170.0, tp_px=210.0)


def breaker_v1():
    print("Breaker")
    want = ([130], [(130, 171.0, 211.0)], [("LIVE", 130)])
    m, got = breaker("LIVE")
    check("TC-ONEREAD-0046", "LIVE, 2 lots, stop 10 and target 30 points: one reading of the file, 130 units, and the stop order at those distances from the price paid",
          got is True and READ.n == 1 and (m.executor.sent, m.executor.stops, ROWS) == want, (got, READ.n, m.executor.sent, m.executor.stops, ROWS))
    wrong, secs = [], set()
    for k in range(1, 7):
        for many in range(1, 8):
            m, got = breaker("LIVE", lambda i: k <= i < k + many)
            secs.add(sum(WAITED))
            if got:
                ok = (m.executor.sent, m.executor.stops, ROWS) == want and told() == ([], 0)
            else:
                ok = not m.executor.sent and not ROWS and many >= 4 and told() == ([(BACK, "live")], 1)
            wrong += [] if ok else [(k, many, got, m.executor.sent, m.executor.stops, list(ROWS), list(BELL))]
    check("TC-ONEREAD-0047", "LIVE: whichever reading fails, and up to seven in a row: the user's size, stop and target, or no trade, and then it is said. Never a paper trade. Up to three seconds are waited for the file",
          not wrong and secs == {0, 1.0, 2.0, 3.0}, (wrong[:3], secs))
    m, got = breaker("LIVE", day_lots=6)
    check("TC-ONEREAD-0046", "LIVE, the lots of the day by DTE × lots (6) count, as before", m.executor.sent == [390], m.executor.sent)
    m, got = breaker("PAPER")
    check("TC-ONEREAD-0048", "PAPER: a paper trade of the user's size", ROWS == [("PAPER", 130)] and not m.executor.sent, ROWS)
    m, got = breaker("PAPER", lambda n: True)
    check("TC-ONEREAD-0048", "PAPER, and the file cannot be read: no trade, a line in the bell, nothing on the phone", got is False and not ROWS and told() == ([(BACK, "paper")], 0), (got, ROWS, BELL, PHONE))
    for bad in (lambda n: False, lambda n: True):
        m, got = breaker("OFF", bad)
        check("TC-ONEREAD-0049", f"OFF{', and the file cannot be read' if bad(1) else ''}: no trade, and nothing is said", got is False and not ROWS and not m.executor.sent and told() == ([], 0), (got, ROWS, BELL))


def main():
    words()
    scalp_v1()
    breaker_v1()
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL PASSED")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
