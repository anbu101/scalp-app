# backend/app/execution/test_no_answer.py
#
# ── NO_ANSWER_20261228 ── (TD-396, DEF-369) Kite's order system did not answer in time. The relay hands that on as HTTP 502
# with NetworkException, and the app took it for a refusal: a trade nobody watched, or an exit that was sent a second time.
# The REAL chain of every LIVE strategy: StrategyExecutor → ExecutionRouter → ZerodhaOrderExecutor → RelayClient. Only the HTTP
# call to the relay, Kite and the clock are fake (nothing waits). The last part drives the strategies themselves.
#   python3 scripts/run_suites.py backend/app/execution/test_no_answer.py          TC-NOANS-0001 … 0038, 0051 … 0063, 0067 … 0071, 0075
import contextlib
import json
import os
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.event_bus.audit_logger as AL                               # noqa: E402
LOG = []
AL.write_audit_log = lambda m, *a, **k: LOG.append(str(m))
import app.execution.zerodha_executor as ZE                           # noqa: E402
import app.execution.strategy_executor as SE                          # noqa: E402
from app.execution import broker_truth as BT, instance_guard as IG, kill_check as KC, order_notes as ON  # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
try:
    from app.execution import no_answer as NA                         # noqa: E402
except ImportError:                     # the code before the fix: each test below then shows what it did
    NA = types.SimpleNamespace(NotKnownYet=(), unknown=lambda e: False, waits=lambda t: False, _reset_for_tests=lambda: None)

FAILS, PAGES, SOON = [], [], []         # SOON: [(when, what happens then)]
S, H = "NIFTY26D2925000CE", "NIFTY26D2925400CE"


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {str(detail)[:900]}" if not cond else ""))
    if not cond:
        FAILS.append(name)


class C:
    t = 1_798_430_000.0                 # 28 Dec 2026, 09:23


def sleep(s):
    end = C.t + max(float(s), 0.0)
    while True:
        due = sorted([x for x in SOON if x[0] <= end], key=lambda x: x[0])
        if not due:
            break
        SOON.remove(due[0])
        C.t = max(C.t, due[0][0])
        due[0][1]()
    C.t = end


def later(secs, fn):
    SOON.append((C.t + secs, fn))


now = lambda: C.t
ZE.time = types.SimpleNamespace(sleep=sleep, time=now, monotonic=now)
ON._clock = ON._wall = KC._clock = NA._clock = BT.INTENT_CLOCK = now
KC._sleep = NA._sleep = sleep
NA._start_page = lambda fn: fn()
WATCHES = []
NA._start_bg = lambda fn, name: WATCHES.append(fn)                    # a background watch: runs when the test says so
ZE._start_bg = lambda fn, name: WATCHES.append(fn)
ZE.write_audit_log = SE._audit = lambda m: LOG.append(str(m))
IG.start_poll = lambda *a, **k: None
SE.guard_open = lambda *a: None
TG = types.ModuleType("app.api.telegram_api")
TG.__getattr__ = lambda name: (lambda *a, **k: None) if name.startswith("notify") else (_ for _ in ()).throw(AttributeError(name))
PAGE = TG.notify_critical = lambda d: PAGES.append((d.get("severity"), d["message"]))
sys.modules["app.api.telegram_api"] = TG


class Kite:
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML = "BUY", "SELL", "NRML"
    GTT_TYPE_SINGLE, GTT_TYPE_OCO = "single", "two-leg"
    api_key = access_token = "k"

    def __init__(self):
        self.book, self.gtts, self.reads, self.unreadable, self.cancels = [], [], 0, False, []
        self.direct = None

    def add(self, kw, status="COMPLETE"):
        n = len(self.book) + 1
        self.book.append(dict(order_id=f"O{n}", tradingsymbol=kw["tradingsymbol"], transaction_type=kw["transaction_type"], quantity=kw["quantity"],
                              tag=kw.get("tag"), status=status, filled_quantity=kw["quantity"] if status == "COMPLETE" else 0, average_price=100.0))
        return f"O{n}"

    def place_order(self, **kw):
        return self.direct(kw) if self.direct else self.add(kw)

    def orders(self):
        self.reads += 1
        if self.unreadable:
            raise RuntimeError("Read timed out")
        return [dict(o) for o in self.book]

    def positions(self):
        if self.unreadable:
            raise RuntimeError("Read timed out")
        return {"net": [{"tradingsymbol": s, "quantity": self.net(s), "product": "NRML"} for s in sorted({o["tradingsymbol"] for o in self.book})], "day": []}

    def get_gtts(self):
        return [dict(g) for g in self.gtts]

    def cancel_order(self, variety=None, order_id=None, **k):
        self.cancels.append(order_id)
        for o in self.book:
            if o["order_id"] == order_id and o["status"] == "OPEN":
                o["status"] = "CANCELLED"

    def net(self, symbol=None):
        return sum(o["filled_quantity"] * (1 if o["transaction_type"] == "BUY" else -1) for o in self.book if symbol in (None, o["tradingsymbol"]))


TIMED_OUT = {"error": "Order request timed out. Please check the order book and confirm before placing again.", "kite_exception": "NetworkException", "code": 503}
K, SENT, WHAT = Kite(), [], []          # WHAT: what the relay does with the next orders; empty = all goes well


class Answer:
    def __init__(self, code, body):
        self.status_code, self.body, self.ok, self.text = code, body, code < 400, json.dumps(body)

    def json(self):
        return self.body


def no_answer(after=0.0, status="COMPLETE", body=None):
    """Kite does not answer in time. The order arrives `after` seconds later (None: never)."""
    def do(url, kw):
        if after == 0:
            K.add(kw, status)
        elif after is not None:
            later(after, lambda: K.add(kw, status))
        return Answer(502, body or TIMED_OUT)
    return do


def refused(code, exc, text, kite_code=None):
    return lambda url, kw: Answer(code, {"error": text, "kite_exception": exc, "code": kite_code or code})


def post(url, json=None, headers=None, timeout=None):
    if "gtt" in url:
        SENT.append(("GTT", None))
        if WHAT:
            return WHAT.pop(0)(url, json)
        return Answer(200, {"trigger_id": 1})
    if "cancel" in url:
        K.cancel_order(order_id=json["order_id"])
        return Answer(200, {"order_id": json["order_id"]})
    SENT.append((json["transaction_type"], json["quantity"]))
    if WHAT:
        return WHAT.pop(0)(url, json)
    return Answer(200, {"order_id": K.add(json)})


ZE.requests = types.SimpleNamespace(post=post, exceptions=ZE.requests.exceptions, request=None)
RELAYS = [{"url": "http://r1", "host": "r1", "secret": "s", "is_primary": True}]
ZE._load_relay_config = lambda: {"relays": RELAYS} if RELAYS else None


def fresh(sid="TMA_V2", *what, relays=1):
    """A strategy's own executor at a new fake Kite."""
    global K
    K = Kite()
    NA._reset_for_tests()
    ON._NOTES.clear(), ON._KILL.clear(), BT.reset_app_orders()
    for x in (SENT, WHAT, PAGES, LOG, WATCHES, SOON, RELAYS):
        x.clear()
    RELAYS.extend({"url": f"http://r{i}", "host": f"r{i}", "secret": "s", "is_primary": i == 1} for i in range(1, relays + 1))
    WHAT.extend(what)
    C.t += 1000.0
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled = lambda: None
    ze._get_lot_size = lambda *a: 65
    ze._resolve_ltp = lambda s: 100.0
    ze._exit_ltp = lambda s, **k: 100.0
    ze._resolve_entry_quote = lambda s: {"ltp": 100.0, "bid": 100.0, "ask": 100.0}
    ze._can_exit_live = lambda *a, **k: True
    return SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=Path(tempfile.mkdtemp()) / "p.json")


def tried(call):
    """→ (what the strategy gets, the exception it gets, seconds it took)"""
    t = C.t
    try:
        return call(), None, C.t - t
    except Exception as e:
        return None, e, C.t - t


def watches():
    while WATCHES:
        WATCHES.pop(0)()


oid = lambda out: out[0] if isinstance(out, (tuple, list)) else out
ENTRIES = {"buy": lambda x: x.place_buy(S, 1, 65), "hedge": lambda x: x.place_wing_buy(S, 1, 65), "sell": lambda x: x.place_sell_entry(S, 1, 65)}
EXITS = {"buy back": lambda x: x.place_buy_exit(S, 65, "SL"), "sell": lambda x: x.place_market_sell(S, 65)}
said = lambda *words: [m for _, m in PAGES if all(w in m for w in words)]


# ───────────────────────────── entries ─────────────────────────────
def entries():
    print("── entries")
    bad = {}
    for name, call in ENTRIES.items():
        x = fresh("TMA_V2", no_answer())
        got, e, _ = tried(lambda: call(x))
        if oid(got) != "O1" or len(SENT) != 1 or PAGES:
            bad[name] = (got, e, SENT, PAGES)
    check("TC-NOANS-0001 a buy, a hedge and a sale that opens a short: Kite gave no answer, the order is there → the strategy goes on with it, nothing is sent twice, no alert", not bad, bad)

    x = fresh("TMA_V2", no_answer(after=25, status="OPEN"))
    got, e, took = tried(lambda: ENTRIES["sell"](x))
    check("TC-NOANS-0002 a sale that opens a short shows up 25 s later → it is still found, and the strategy goes on with it", oid(got) == "O1" and 24 < took < 30 and not PAGES, (got, e, took, PAGES))

    x = fresh("TMA_V2", no_answer(after=None))
    got, e, took = tried(lambda: ENTRIES["buy"](x))
    page = said("BUY 65 " + S, "not known", "does not send it again", "Orders", "Positions")
    check("TC-NOANS-0003 a buy that is nowhere: not sent again, the strategy gets the failure after some 10 s, and a critical alert says what is not known and where to look",
          got is None and e is not None and 9 < took < 14 and len(SENT) == 1 and len(page) == 1 and PAGES[0][0] == "error" and NA.unknown(e), (e, took, SENT, PAGES))
    watches()
    check("TC-NOANS-0004 … and after three minutes without it a second message says that nothing has to be done", len(said("has not arrived", "Nothing has to be done")) == 1 and len(PAGES) == 2 and len(SENT) == 1, PAGES)

    x = fresh("TMA_V2", no_answer(after=40, status="OPEN"))
    tried(lambda: ENTRIES["buy"](x))
    watches()
    check("TC-NOANS-0005 a buy that arrives after it was given up, not filled yet → the app cancels it and says so",
          K.cancels == ["O1"] and K.book[0]["status"] == "CANCELLED" and len(said("arrived late", "cancelled it before anything was filled")) == 1, (K.cancels, PAGES))

    x = fresh("TMA_V2", no_answer(after=40))
    tried(lambda: ENTRIES["buy"](x))
    watches()
    check("TC-NOANS-0006 … and one that has filled → a critical alert: the app does not follow it, how many to sell, and where",
          len(said("arrived late", "has filled (65)", "does not follow it", f"sell 65 {S}")) == 1 and PAGES[-1][0] == "error", PAGES)

    x = fresh("TMA_V2", no_answer(after=None))
    got, e, took = tried(lambda: ENTRIES["sell"](x))
    check("TC-NOANS-0007 a sale that opens a short and is nowhere: it is looked for a whole minute before the strategy may sell its hedge",
          e is not None and 60 <= took < 72 and not NA.unknown(e) and len(SENT) == 1 and len(said("whole minute", "not placed")) == 1, (e, took, PAGES))

    x = fresh("TMA_V2", no_answer(after=None))
    K.unreadable = True
    got, e, took = tried(lambda: ENTRIES["sell"](x))
    check("TC-NOANS-0008 … and when Kite's list of orders cannot be read all that time, the strategy is told that the short may exist", e is not None and NA.unknown(e) and len(SENT) == 1, (e, took))

    x = fresh("TMA_V2", no_answer(after=None))
    tried(lambda: ENTRIES["buy"](x))
    got, e, _ = tried(lambda: ENTRIES["buy"](x))
    a = got is None and isinstance(e, NA.NotKnownYet) and len(SENT) == 1
    sleep(70)
    got, e, _ = tried(lambda: ENTRIES["buy"](x))
    check("TC-NOANS-0009 the strategy wants to buy the same contract again: not before it is known that the first order did not arrive", a and oid(got) == "O1" and len(SENT) == 2, (a, got, e, SENT))


# ───────────────────────────── exits ─────────────────────────────
def held(x, side, qty=65):
    """The strategy holds S: long for a sale, short for a buy back."""
    out = x.place_buy(S, 1, qty) if side == "sell" else x.place_sell_entry(S, 1, qty)
    x.get_order_fill(oid(out))


def exits():
    print("── exits")
    bad = {}
    for name, call in EXITS.items():
        x = fresh()
        held(x, name)
        WHAT.append(no_answer())
        got, e, _ = tried(lambda: call(x))
        if got != "O2" or len(SENT) != 2 or K.net() or PAGES:
            bad[name] = (got, e, SENT, K.net(), PAGES)
    check("TC-NOANS-0010 a buy back and a sale to close: no answer, the order is there → the strategy goes on with it, the account is flat", not bad, bad)

    bad = {}
    for name, call in EXITS.items():
        x = fresh()
        held(x, name)
        WHAT.append(no_answer(after=30))
        first = tried(lambda: call(x))
        tries = []
        for _ in range(12):
            sleep(5)
            tries.append(tried(lambda: call(x)))
            if tries[-1][0]:
                break
        if first[1] is None or tries[-1][0] != "O2" or len(SENT) != 2 or K.net() or not all(isinstance(e, NA.NotKnownYet) for _, e, _ in tries[:-1]) \
                or len(said("closing order", "not known", "still open", "by hand")) != 1:
            bad[name] = (first, tries, SENT, K.net(), PAGES)
    check("TC-NOANS-0011 it shows up 30 s later, and the strategy tries again every 5 s: nothing is sent meanwhile, the next try gets the first order, the account is flat (it was turned around before)", not bad, bad)

    bad = {}
    for name, call in EXITS.items():
        x = fresh()
        held(x, name)
        WHAT.append(no_answer(after=None))
        t0 = C.t
        tried(lambda: call(x))
        got = None
        for _ in range(30):
            sleep(5)
            got = tried(lambda: call(x))[0]
            if got:
                break
        if got != "O2" or len(SENT) != 3 or K.net() or not 60 <= C.t - t0 <= 70 or len(said("has not arrived", "sends a new one now")) != 1:
            bad[name] = (got, SENT, K.net(), C.t - t0, PAGES)
    check("TC-NOANS-0012 it never arrives: after one minute the strategy's next try sends a new one. The position does not stay open", not bad, bad)

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    tried(lambda: EXITS["sell"](x))
    K.unreadable = True
    for _ in range(60):
        sleep(5)
        tried(lambda: EXITS["sell"](x))
    a = len(SENT) == 2
    K.unreadable = False
    got, e, _ = tried(lambda: EXITS["sell"](x))
    check("TC-NOANS-0013 Kite's list cannot be read for five minutes: no second exit is sent blind. As soon as it can be read, the new one goes out", a and got == "O2" and not K.net(), (a, got, e, SENT))
    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    tried(lambda: EXITS["sell"](x))
    K.unreadable = True
    watches()
    check("TC-NOANS-0014 … and the user is told again that it is still not known", len(said("still not known", "cannot be read")) == 1 and len(SENT) == 2, PAGES)

    for i, (status, want) in enumerate((("OPEN", "cancelled it before anything was filled"), ("COMPLETE", "closed twice"))):
        x = fresh()
        held(x, "sell")
        WHAT.append(no_answer(after=100, status=status))
        tried(lambda: EXITS["sell"](x))
        sleep(62)
        got = tried(lambda: EXITS["sell"](x))[0]
        watches()
        check(f"TC-NOANS-{15 + i:04d} the first one arrives after the new one was sent, " + ("still waiting → the app cancels it" if not i else "and has filled → a critical alert says that the position may have been closed twice"),
              got == "O2" and len(said("arrived late", want)) == 1 and (K.net() == 0 or i) and (K.cancels == ["O3"] or i), (got, K.book, PAGES))

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=3, status="REJECTED"))
    tried(lambda: EXITS["sell"](x))
    sleep(5)
    got = tried(lambda: EXITS["sell"](x))[0]
    check("TC-NOANS-0017 it arrives and the exchange rejects it → the next try sends a new one at once, and the position is closed", got == "O3" and not K.net() and len(SENT) == 3, (got, K.book))

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=3))
    tried(lambda: EXITS["sell"](x))
    sleep(5)
    a = tried(lambda: EXITS["sell"](x))[0]
    x.place_buy(S, 1, 65)
    b = tried(lambda: EXITS["sell"](x))[0]
    check("TC-NOANS-0018 the strategy got the first order, opens the same contract again and closes it: that is a new trade, its exit goes out", (a, b) == ("O2", "O4") and not K.net(), (a, b, K.book))

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=20, status="OPEN"))
    tried(lambda: EXITS["sell"](x))
    watches()
    a = len(said("closing order", "after all", "sends no second one"))
    got = tried(lambda: EXITS["sell"](x))
    check("TC-NOANS-0019 it arrives and waits for its price: the user is told, and the strategy's next try gets this order to go on with (it can change its price)", a == 1 and got[0] == "O2" and K.book[1]["status"] == "OPEN" and len(SENT) == 2, (a, got, SENT, PAGES))

    # Icarus: a leg above the freeze quantity is closed in slices, one after the other; after a failure it starts with the first again
    x = fresh("IC_V2")
    held(x, "sell"), held(x, "sell")
    WHAT.append(no_answer(after=8))
    a = tried(lambda: EXITS["sell"](x))[0]
    sleep(10)
    b = [tried(lambda: EXITS["sell"](x))[0] for _ in range(2)]
    check("TC-NOANS-0020 a leg closed in two parts, no answer to the first: at the next try it counts for the first part, only the second part is sent, nothing is sold twice",
          a is None and b == ["O3", "O4"] and not K.net() and len(SENT) == 4, (a, b, K.net(), SENT))


def one_shot():
    print("── the strategies that try an exit only once")
    for n, sid in ((21, "SCALP_V1"), (23, "ORB_V1")):                 # (22 was Ember's: ── EMBER_F_20270101 ── it sells until it is sold, with Sphinx's order code)
        x = fresh(sid)
        held(x, "sell")
        WHAT.append(no_answer(after=25))
        a = tried(lambda: EXITS["sell"](x))
        na, sent_a = K.net(), len(SENT)
        x = fresh(sid)
        held(x, "sell")
        WHAT.append(no_answer(after=None))
        b = tried(lambda: EXITS["sell"](x))
        nb = K.net()
        x = fresh(sid)
        held(x, "sell")
        WHAT.append(no_answer(after=None))
        K.unreadable = True
        c = tried(lambda: EXITS["sell"](x))
        check(f"TC-NOANS-{n:04d} {sid} writes a trade off after one failed exit. So its call waits: it gets the order that shows up late, or a new one after a minute; with no list to read it fails "
              "within a minute and a half, with the alert",
              a[0] == "O2" and na == 0 and sent_a == 2 and b[0] == "O2" and nb == 0 and 60 <= b[2] <= 70 and c[1] is not None and c[2] <= 95 and len(SENT) == 2 and len(said("closing order", "not known")) == 1,
              (a, na, b, nb, c, PAGES))


    by_hand = lambda qty=65: K.add(dict(tradingsymbol=S, transaction_type="SELL", quantity=qty, tag=None))
    x = fresh("ORB_V1")
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    later(40, by_hand)                                                # (the alert has sent the user to Kite)
    a = tried(lambda: EXITS["sell"](x))
    a = (a[0], len(SENT), K.net(), len(said("not open there as it was", "sends no new one")))
    x = fresh("ORB_V1")
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    later(40, lambda: by_hand(25))
    b = tried(lambda: EXITS["sell"](x))
    b = (b[0], len(SENT), K.net(), len(said("40 of 65 are left", "close the rest there")))
    check("TC-NOANS-0051 the user closes the position by hand in that minute, all of it or a part → the app sends no new sale, and says what is left (it sold a second time before: a short)",
          a == (None, 2, 0, 1) and b == (None, 2, 40, 1), (a, b, PAGES))

    x = fresh("SCALP_V1")
    held(x, "buy back")
    WHAT.append(no_answer(after=None))
    other = []

    def second():                                                     # the evening's square-off, from its own thread
        if not other or other[-1][0] is None:
            other.append(tried(lambda: EXITS["buy back"](x)))
            later(0.5, second)
    later(55, second)
    a = tried(lambda: EXITS["buy back"](x))
    check("TC-NOANS-0052 two calls want to close the same position, and the first order never arrives → only one of them sends a new one", len(SENT) == 3 and not K.net() and [a[0], other[-1][0]].count(None) == 1, (a, other[-2:], SENT, K.net()))

    x = fresh("TMA_V2")
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    with getattr(NA, "last_try", contextlib.nullcontext)():
        a = tried(lambda: EXITS["sell"](x))
    a = (a[0], 60 <= a[2] <= 70, K.net())
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    b = tried(lambda: EXITS["sell"](x))
    check("TC-NOANS-0053 a sale that no one tries again (a hedge that is sold back after a failed entry) waits for the answer as well; every other exit of the same strategy does not",
          a == ("O2", True, 0) and b[1] is not None and b[2] < 14, (a, b))

    own, left = BT.own_net_qty, BT.lots_left
    try:
        BT.own_net_qty = BT.lots_left = lambda *a, **k: None          # another strategy holds the contract too, and the lots cannot be told apart
        out = []
        for hand in (False, True):
            x = fresh("ORB_V1")
            held(x, "sell")
            WHAT.append(no_answer(after=None))
            if hand:
                later(40, by_hand)
            got = tried(lambda: EXITS["sell"](x))[0]
            out.append((got, len(SENT), K.net(), len(said("cannot tell whether", "closed by hand"))))
    finally:
        BT.own_net_qty, BT.lots_left = own, left
    check("TC-NOANS-0054 it cannot be told how much of the contract is this strategy's: a new sale goes out only if nobody has sold there by hand meanwhile", out == [("O2", 3, 0, 0), (None, 2, 0, 1)], out)

    x = fresh("TMA_V2")
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    tried(lambda: EXITS["sell"](x))
    watches()
    check("TC-NOANS-0055 a closing order never arrives, and no new one is sent within three minutes → a critical alert says that the position may still be open (it was dropped without a word before)",
          len(said("closing order", "has not arrived", "may still be open", "close it there")) == 1 and PAGES[-1][0] == "error" and len(SENT) == 2, PAGES)


# ───────────────────────────── what must stay as it was ─────────────────────────────
def as_before():
    print("── as before")
    bad = {}
    for name, what in {"margin": refused(422, "InputException", "Insufficient funds. Required margin is 1,43,000", 400), "session": refused(422, "TokenException", "Incorrect api_key or access_token", 403),
                       "order refused": refused(422, "OrderException", "Order blocked", 400), "too many": refused(502, "NetworkException", "Too many requests", 429),
                       "too many (words)": refused(502, "GeneralException", "Too many requests")}.items():
        for way, call in {**ENTRIES, **EXITS}.items():
            x = fresh("TMA_V2", what)
            got, e, took = tried(lambda: call(x))
            if got is not None or not isinstance(e, ZE.RelayBrokerRejection) or took or K.reads or PAGES or WATCHES or len(SENT) != 1 or getattr(e, "unanswered", None) is not None or NA.unknown(e):
                bad[name, way] = (got, e, took, K.reads, PAGES, SENT)
            WHAT.clear()
            again = tried(lambda: call(x))
            if oid(again[0]) != "O1" or len(SENT) != 2:
                bad[name, way, "again"] = (again, SENT)
    check("TC-NOANS-0024 a clear no (margin, wrong input, expired session, too many requests): the strategy gets it at once, nothing is looked for, no alert, and it may try again at once", not bad, bad)

    x = fresh("SNX_V1", no_answer(after=None))
    with IG.order_tag("SNXTAG1", follow=True):
        got, e, took = tried(lambda: ENTRIES["buy"](x))
    n = ON.today("SNX_V1")[-1]
    check("TC-NOANS-0025 Sphinx follows its orders itself: it gets the failure as before, with no wait, no look and no alert from here",
          got is None and getattr(e, "unclear", None) is True and getattr(e, "unanswered", None) is None and not PAGES and not WATCHES and len(SENT) == 1 and n.status == "DEAD", (got, e, took, PAGES, n.status))

    x = fresh()
    r = tried(lambda: ENTRIES["buy"](x))
    check("TC-NOANS-0026 an order that goes well: sent once, no look into the list, no wait", oid(r[0]) == "O1" and len(SENT) == 1 and not K.reads and r[2] == 0 and not PAGES, (r, SENT, K.reads))


# ───────────────────────────── the other ways to Kite ─────────────────────────────
def other_ways():
    print("── the other ways an order can go")

    class NetworkException(Exception):
        code = 503

    def direct(arrives):
        def do(kw):
            SENT.append((kw["transaction_type"], kw["quantity"]))
            if arrives:
                K.add(kw)
            raise NetworkException("Gateway timed out")
        return do
    x = fresh(relays=0)
    K.direct = direct(True)
    a = tried(lambda: ENTRIES["sell"](x))
    x = fresh(relays=0)
    K.direct = direct(False)
    b = tried(lambda: ENTRIES["buy"](x))
    check("TC-NOANS-0027 without a relay it is the same: found → that order, not found → not sent again, with the alert", oid(a[0]) == "O1" and b[1] is not None and len(SENT) == 1 and len(said("not known")) == 1, (a, b, SENT, PAGES))

    x = fresh("TMA_V2", lambda url, kw: (later(30, lambda: K.add(kw, "OPEN")), (_ for _ in ()).throw(ZE.requests.exceptions.ReadTimeout("Read timed out. (read timeout=10)")))[1], no_answer(), relays=2)
    a = tried(lambda: ENTRIES["buy"](x))
    got = oid(a[0])
    watches()
    check("TC-NOANS-0028 the first relay did not answer, and through the second one Kite did not: the order that is there is taken, and the other one is cancelled when it still comes",
          got == "O1" and K.cancels == ["O2"] and len(SENT) == 2, (a, K.cancels, K.book))

    gtts = {"stop of a short": lambda x: x.place_gtt_sl_only_short(S, 65, 130.0, last_price=100.0), "stop of a long": lambda x: x.place_gtt_sl_only_long(S, 65, 70.0, last_price=100.0)}
    bad = {}
    for name, call in gtts.items():
        x = fresh("TMA_V2", no_answer(after=None))
        got, e, _ = tried(lambda: call(x))
        if got is not None or e is None or len(SENT) != 1 or len(said("GTT", "no stop", S)) != 1:
            bad[name] = (got, e, SENT, PAGES)
    check("TC-NOANS-0029 a stop at Kite (GTT) without an answer that is not in Kite's list of GTTs: not sent again, the strategy goes on as after any failed stop, and an alert says to look under GTT", not bad, bad)


# ───────────────────────────── KILL, a restart ─────────────────────────────
def around():
    print("── KILL, a restart")
    x = fresh("ORB_V1", no_answer(after=None))
    tried(lambda: ENTRIES["buy"](x))
    a = [n.symbol for n in ON.unresolved("ORB_V1")]
    watches()
    check("TC-NOANS-0030 KILL knows of an entry without an answer until it is settled (before, it counted as never sent)", a == [S] and not ON.unresolved("ORB_V1") and ON.today("ORB_V1"), (a, [(n.symbol, n.status, n.oid) for n in ON.today("ORB_V1")]))

    x = fresh("ORB_V1", no_answer(after=None))
    tried(lambda: ENTRIES["buy"](x))
    for r in list(getattr(NA, "_ALL", [])):
        [later(5 * i, r.look) for i in range(1, 15)]                  # what its background watch does meanwhile
    KC_ex, KC._ex = KC._ex, lambda sid: x
    KC._open, KC_open = lambda sid: set(), KC._open
    try:
        t0 = C.t
        out = KC.before("ORB_V1")
        waited = C.t - t0
        KC.ended("ORB_V1")
        x = fresh("ORB_V1", no_answer(after=None))
        K.unreadable = True
        tried(lambda: ENTRIES["buy"](x))
        out2 = KC.before("ORB_V1")
        KC.ended("ORB_V1")
    finally:
        KC._ex, KC._open = KC_ex, KC_open
    check("TC-NOANS-0031 KILL right after it: it waits until the minute is over; with no list to read it says that nobody knows whether the order arrived, and where to look",
          50 <= waited <= 80 and not out["texts"] and len(out2["texts"]) == 1 and "Nobody can say yet" in out2["texts"][0] and "Orders and Positions" in out2["texts"][0], (waited, out, out2))

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=None))
    BT._INTENTS.pop("TMA_V2", None)
    place = lambda: BT.send_exit_once("TMA_V2", "g1:SELL", x, symbol=S, txn="SELL", qty=65, reason="SL", place=lambda: EXITS["sell"](x), run="r1")
    note = lambda: BT.exit_intents("TMA_V2")["g1:SELL"]["tag"]
    tried(place)
    t1 = note()
    sleep(5)
    tried(place)
    t2 = note()
    sleep(65)
    got = tried(place)[0]
    check("TC-NOANS-0032 while nobody knows, the app's own note keeps the first order's tag, so that a restart finds that one; the new order goes out under its own tag",
          t1 == t2 and got == "O2" and note() != t1 and K.book[-1]["tag"] == note() and not K.net(), (t1, t2, note(), got, K.book))

    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=30))
    tried(place)
    BT._INTENTS["TMA_V2"]["g1:SELL"]["run"] = "before the restart"
    NA._reset_for_tests()
    sleep(40)
    got = tried(place)
    check("TC-NOANS-0033 the app restarts in that minute: the order is found by that note, no second one is sent", got[0] == "O2" and len(SENT) == 2 and not K.net(), (got, SENT, K.net()))


# ───────────────────────────── the strategies themselves ─────────────────────────────
def lost(op, sure):
    """What a strategy gets from its executor. sure: the order is not there, and that is certain; else the list could not be read."""
    e = ZE.RelayBrokerRejection("NetworkException", "Order request timed out", 503)
    e.unanswered, e.unclear = object(), not sure
    return e


def raises(e):
    def do(*a, **k):
        raise e
    return do


class like:
    """An executor of which a test replaces single calls."""

    def __init__(self, ex):
        self._ex = ex

    def __getattr__(self, name):
        return getattr(self._ex, name)


WAITED = []


def waits(kite, sid):
    """Note whether a sale of `sid` would wait for its answer (last_try)."""
    sell = kite.place_market_sell

    def do(*a, **k):
        WAITED.append((sid, getattr(NA, "_only_once", lambda s: False)(sid)))
        return sell(*a, **k)
    kite.place_market_sell = do


def timberwolf():
    from app.engine.tma2 import test_tma2_e2e as T2
    for i, sure in enumerate((False, True)):
        m, kite, ch, db = T2.setup()
        kite.place_sell_entry = raises(lost("SELL_ENTRY", sure))
        waits(kite, "TMA_V2")
        T2.enter(m, ch)
        kinds = kite.kinds()
        text = " ".join(T2.CRIT)
        if not sure:
            check("TC-NOANS-0034 Timberwolf: nobody knows whether its short was sold → the hedge stays, and the alert says why", kinds == [("BUY", T2.HEDGE)] and "KEPT because the short may exist" in text and m.group is None, (kinds, text))
        else:
            check("TC-NOANS-0035 … it is certain that it was not → the hedge is sold back, as before", kinds == [("BUY", T2.HEDGE), ("SELL", T2.HEDGE)] and "KEPT" not in text, (kinds, text))
    return T2


def tomahawk(T2):
    from app.engine.tma import tma_trade_manager as T1
    from app.engine.tma.tma_common import TMARepo
    from app.config import strategy_loader as SL
    out = []
    for sure in (False, True):
        m2, kite, ch, db = T2.setup()
        crit = []
        T1.record_alert, T1.notify_critical, T1.write_audit_log = (lambda *a, **k: None), (lambda d: crit.append(d["message"])), (lambda m: None)
        for fn in ("notify_trade_entry", "notify_tp_exit", "notify_sl_exit", "notify_manual_exit"):
            if hasattr(T1, fn):
                setattr(T1, fn, lambda d: None)
        T1._ENTRY_FILL_CAP_S, T1._ENTRY_FILL_POLL_S = 0.3, 0.05
        side = {"premium_max": 170, "lots": 1, "sl_pct": 12, "tp_pct": 10, "sl_unit": "PCT", "tp_unit": "ABS"}
        SL.load_strategy_config_ex = lambda sid: ({"c1": {"sell": side, "buy": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0}, "trade_mode": "INTRADAY", "trade_execution_mode": "LIVE",
                                                   "exit_time": "15:25"}, False)
        m = T1.TMATradeManager({}, TMARepo(db_path=tempfile.mktemp(suffix=".db")), executor=ExecutionRouter(kite))
        m._sleep, m._clock = kite.clock.sleep, kite.clock
        kite.place_sell_entry = raises(lost("SELL_ENTRY", sure))
        waits(kite, "TMA_V1")
        ts = T2.ist(9, 26)
        m.on_signal({"ts": ts, "side": "PE", "spot": 22560.0}, ch)
        m.on_minute(ts, None, ch)
        out.append((kite.kinds(), " ".join(crit)))
    (k1, t1), (k2, t2) = out
    check("TC-NOANS-0036 Tomahawk: the same. Not known → the hedge stays; certain → it is sold back", [a for a, _ in k1] == ["BUY"] and "KEPT because the short may exist" in t1 and [a for a, _ in k2] == ["BUY", "SELL"], out)


def velvet():
    from app.engine.vet import test_vet_live_confirm as V
    out = []
    for sure in (False, True):
        m, br, db = V.mk()
        V.PAGES.clear()
        br.place_sell_entry = raises(lost("SELL_ENTRY", sure))
        waits(br, "VET_V1")
        m.open_position("PE", ts=1000, bar_ts=1000, condition=1)
        out.append(([o["transaction_type"] for o in br.orders], " ".join(V.PAGES), bool(getattr(m, "frozen", None) or getattr(m, "_frozen", None))))
    (k1, t1, f1), (k2, t2, f2) = out
    check("TC-NOANS-0037 Velvet: not known → the wing stays, it opens nothing new, and the alert says so; certain → the wing is sold back, as before",
          k1 == ["BUY"] and "KEPT" in t1 and "FROZEN" in t1 and k2 == ["BUY", "SELL"] and "KEPT" not in t2, out)


def icarus():
    from app.engine.ic import ic_group_manager as IM
    texts = []
    leg = types.SimpleNamespace(leg_id="L2", symbol=S, is_short=True, entry_price=0.0, qty=65)
    for unknown in (True, False):
        g = types.SimpleNamespace(strategy_id="IC_V2", _leg_word=IM.ICGroupManager._leg_word if hasattr(IM, "ICGroupManager") else None)
        cls = next(c for c in vars(IM).values() if isinstance(c, type) and hasattr(c, "_send_unwind_report"))
        g._leg_word = cls._leg_word
        rt = {"token": 1, "slices": [65], "order_ids": []}
        g._rt = {"L2": rt}
        g.executor = types.SimpleNamespace(place_sell_entry=raises(lost("SELL_ENTRY", not unknown)))
        IM.write_audit_log = IM.record_alert = lambda *a, **k: None
        IM.notify_critical = lambda d: texts.append(d["message"])
        cls._place_and_confirm(g, leg)
        cls._send_unwind_report(g, {"dead": "L2", "dead_leg": leg, "why": rt["entry_dead"], "closed": [], "stuck": []}, False)
    check("TC-NOANS-0038 Icarus and Icefield: while nobody knows, the message does not say that no position is open; when it is certain, it does",
          "No live position is open" not in texts[0] and "Nobody can say yet" in texts[0] and "NOT CONFIRMED" in texts[0] and "No live position is open" in texts[1], texts)


def condor(sid="IC_V2", second=False):
    """Icarus / Icefield, LIVE, at the fake Kite above: both wings and the short call are open, the short put is the next order."""
    from app.engine.ic import ic_group_manager as IM, ic_live_core as LC
    TG.notify_critical, sys.modules["app.api.telegram_api"] = PAGE, TG      # (the tests of the other strategies bring their own)
    x = fresh(sid)
    cls = next(c for c in vars(IM).values() if isinstance(c, type) and hasattr(c, "_unwind_after_dead"))
    g = object.__new__(cls)
    IM.write_audit_log, IM.record_alert, IM.notify_critical = (lambda m, *a, **k: LOG.append(str(m))), (lambda *a, **k: None), PAGE
    g.strategy_id, g.executor, g._group_id, g._paper, g._run_id, g._sleep, g._clock = sid, x, "G1", False, "r", sleep, now
    g._mutex = threading.RLock()                                      # ── ADJ_PART_FILL_20270102 ──
    g._premium, g._flat_proven, g._after_close_housekeeping = (lambda *a, **k: 100.0), (lambda leg: True), (lambda: None)
    core = g._core = LC.GroupCore()
    n = "N" if second else ""
    for i, a, t, s in (("L3", "BUY", "CE", "NIFTY26D2925400CE"), ("L4", "BUY", "PE", "NIFTY26D2924100PE"), ("L1", "SELL", "CE", S), ("L2", "SELL", "PE", "NIFTY26D2924500PE")):
        core.legs[i + n] = LC.LegCore(leg_id=i + n, action=a, opt_type=t, symbol=s, qty=65, entry_price=100.0, sl=None, tp=None, mtc_partner=None, wing_fallback=False, entry_date="", expiry="")
    g._rt = {i: {"token": 1, "slices": [65], "order_ids": [], "gtt_ids": [], "paper": False} for i in core.legs}
    for i in ("L3", "L4", "L1"):
        leg = core.legs[i + n]
        (x.place_sell_entry if leg.is_short else x.place_wing_buy)(leg.symbol, 1, 65)
        leg.state = LC.L_OPEN
    SENT.clear()
    unwind = (lambda i: g._unwind_second(i + n, list(core.legs))) if second else g._unwind_after_dead
    return g, core, unwind, lambda: {i[:2]: K.net(l.symbol) for i, l in core.legs.items() if K.net(l.symbol)}


def condors():
    for case, sid, second in ((56, "IC_V2", False), (57, "IC_V4", True)):
        g, core, unwind, net = condor(sid, second)
        WHAT.append(no_answer(after=None))
        unwind("L2")
        a = (net(), len(SENT))                                       # the short call's buy back, once more, both wings
        g, core, unwind, net = condor(sid, second)

        def unreadable(url, kw):
            K.unreadable = True
            return Answer(502, TIMED_OUT)
        WHAT.append(unreadable)
        unwind("L2")
        b = (net(), SENT[:1], len([s for s in SENT if s[0] == "BUY"]), len(said("KEPT on purpose", S, "buy back")))
        g, core, unwind, net = condor(sid, second)
        WHAT.extend([refused(422, "InputException", "Insufficient funds")] * 2)
        unwind("L2")
        c = (net(), len(said("KEPT on purpose")))
        check(f"TC-NOANS-{case:04d} {'the second condor of Icefield' if second else 'Icarus'}: the entry of the short put failed, the rest is closed again, and Kite gives no answer to the buy back of the short call. "
              "It never arrived → a new one after a minute, then the hedges are sold. Nobody knows → the call hedge stays and the alert says what to do. A clear no → as before",
              a == ({}, 4) and b == ({"L1": -65, "L3": 65}, [("BUY", 65)], 1, 1) and c == ({"L1": -65}, 0), (a, b, c, PAGES))

    out = []
    for hand in (65, 25):
        g, core, unwind, net = condor()
        WHAT.append(no_answer(after=None))
        later(40, lambda: K.add(dict(tradingsymbol=S, transaction_type="BUY", quantity=hand, tag=None)))
        shared, BT.own_net_qty = BT.own_net_qty, (lambda ex, sym, me, **k: None if sym == S else shared(ex, sym, me, **k)) if hand == 25 else BT.own_net_qty
        try:
            unwind("L2")
        finally:
            BT.own_net_qty = shared
        out.append((net(), len(said("close it manually")), len(said("close there only what is still open"))))
    check("TC-NOANS-0075 Icarus: the user buys the short call back by hand in this minute → no second buy back, the hedges are sold. A part of it → the alert says: close only what is still open",
          out == [({}, 0, 0), ({"L1": -40, "L3": 65}, 0, 1)], (out, PAGES))

    out = []
    for unknown in (True, False):
        g, core, unwind, net = condor()
        g.executor = like(g.executor)
        g.executor.place_sell_entry = raises(lost("SELL_ENTRY", not unknown))
        g._place_and_confirm(core.legs["L2"])
        if unknown:
            K.positions = raises(RuntimeError("Read timed out"))
        unwind("L2")
        g._send_unwind_report(g._unwind_report, False)
        out.append((net(), len(said("KEPT on purpose", "24500PE")), PAGES[-1][1]))
    check("TC-NOANS-0058 Icarus: nobody knows whether the short put was sold → its hedge stays, the call side is closed; it is certain that it was not → all is closed, as before",
          out[0][0] == {"L4": 65} and out[0][1] == 1 and "NOT confirmed closed" in out[0][2] and "Nobody can say yet" in out[0][2] and out[1][0] == {} and out[1][1] == 0 and "No live position is open" in out[1][2], out)

    out = []                                                          # ── ADJ_PART_FILL_20270102 ── (DEF-474) two orders for one leg
    for sid, second in (("IC_V2", False), ("IC_V4", True)):
        g, core, unwind, net = condor(sid, second)
        g.executor = like(g.executor)
        dead, sell, n = ("L2N" if second else "L2"), g.executor.place_sell_entry, []

        def first_only(**kw):
            n.append(1)
            if len(n) > 1:
                raise lost("SELL_ENTRY", False)
            return sell(**kw)
        g.executor.place_sell_entry = first_only
        g._rt[dead]["slices"] = [65, 65]
        g._place_and_confirm(core.legs[dead])
        K.positions = raises(RuntimeError("Read timed out"))
        unwind("L2")
        out.append((net(), len(said("KEPT on purpose", "24500PE"))))
    check("TC-NOANS-0076 the short put is sold in two orders, the first is filled, nobody knows about the second → the first is bought back, and the put hedge stays (Icarus, and Icefield's second condor)",
          out == [({"L4": 65}, 1)] * 2, out)


def tigris():
    from app.engine.tsg import test_tsg_e2e as T1, test_tsg_v2_live as T2, tsg_manager as TM
    TM.TsgManager._start_post_abort_reconcile = lambda self, *a: None
    PE_HEDGE, PE_SHORT = "NIFTY26OCT22500PE", "NIFTY26OCT23600PE"
    out = []
    for short_is_there in (True, False, None):                        # None: certain that it was not sold
        m, kite, d = T1.setup()
        ex, real = m.executor, m.executor.place_sell_entry
        m.executor = like(ex)
        m.executor.place_sell_entry = lambda symbol, token, qty: raises(lost("SELL_ENTRY", short_is_there is None))() if symbol.endswith("PE") else real(symbol=symbol, token=token, qty=qty)
        read = m.executor.get_open_positions_or_none
        seen = {"net": None}
        m.executor.get_open_positions_or_none = lambda: None if seen["net"] is None else read() + ([{"tradingsymbol": PE_SHORT, "quantity": seen["net"]}] if seen["net"] else [])
        if short_is_there is None:
            seen["net"] = 0
        m.enter_day(T1.chain(), mode="LIVE")
        L = T1.legs(m)
        hedge = lambda: L["L4"].state == TM.L_OPEN
        a = (hedge(), [i for i in ("L1", "L3") if L[i].state == TM.L_OPEN], any("kept: nobody can say yet" in t for _, t in T1.ALERTS))
        saved = json.loads(TM.SESSION_PATH.read_text()).get("unsure_shorts")
        seen["net"] = -65 if short_is_there else 0
        T1.minute(m, 21)
        b = hedge()
        seen["net"] = 0
        T1.minute(m, 22)
        out.append((a, saved, b, hedge()))
    check("TC-NOANS-0059 Tigris: nobody knows whether the short put was sold → its hedge stays (also after a restart), and the alert says so. The app sells it as soon as the short is not open at the broker; certain from the start → at once, as before",
          out == [((True, [], True), ["L2"], True, False), ((True, [], True), ["L2"], False, False), ((False, [], False), None, False, False)], out)

    m, kite, d = T2.entered(mtm_bank_per_lot=1000)
    kite.set_px(T2.CE2, 74.0), kite.set_px(T2.PE2, 72.0)
    T2.minute(m, 10, 0)
    ex = m.executor
    m.executor = like(ex)
    m.executor.place_sell_entry = raises(lost("SELL_ENTRY", False))
    read, there = ex.get_open_positions_or_none, [True]
    m.executor.get_open_positions_or_none = lambda: (read() or []) + ([{"tradingsymbol": T2.CE2, "quantity": -65}] if there[0] else [])
    T2.minute(m, 10, 1)
    m.square_off_all("EOD")
    L = m._core.legs
    a = (L["L3"].state == TM.L_OPEN, L["L4"].state == TM.L_OPEN)
    there[0] = False
    T2.minute(m, 10, 2)
    check("TC-NOANS-0060 Tigris 2 sells its shorts again after a profit is banked, and nobody knows whether the call was sold → in the evening the call hedge waits until that short is not open", a == (True, False) and L["L3"].state != TM.L_OPEN, (a, L["L3"].state, T2.ALERTS))


def by_hand_unwind():
    """The entry failed, the hedge is sold back, and Kite gives no answer to that sale. The alert sends the user to Kite."""
    from app.engine.tma import tma_trade_manager as M1
    from app.engine.tma2 import tma2_trade_manager as M2
    from app.engine.vet import vet_manager as M3
    TG.notify_critical, sys.modules["app.api.telegram_api"] = PAGE, TG
    bad = {}
    for M, cls, sid in ((M1, "TMATradeManager", "TMA_V1"), (M2, "TMA2TradeManager", "TMA_V2"), (M3, "VetManager", "VET_V1")):
        out = []
        for hand in (65, 25):
            x, rows = fresh(sid), []
            g = object.__new__(getattr(M, cls))
            M.write_audit_log = lambda m, *a, **k: LOG.append(str(m))
            if hasattr(M, "notify_critical"):
                M.notify_critical, M.record_alert = PAGE, lambda *a, **k: None
            for k, v in dict(_sid=sid, executor=x, diag={"unwinds": 0}, group=None, mode="LIVE", qty=65, _sleep=sleep, _clock=now, _mk_group_id=lambda: "G",
                             repo=types.SimpleNamespace(insert_leg=lambda r: rows.append(r) or 7, close_leg=lambda i, **k: rows.append(k))).items():
                try:
                    setattr(g, k, v)
                except AttributeError:
                    pass
            held(x, "sell")
            WHAT.append(no_answer(after=None))
            later(40, lambda: K.add(dict(tradingsymbol=S, transaction_type="SELL", quantity=hand, tag=None)))
            got = g._unwind_long(S, 65) if sid == "VET_V1" else g._unwind_hedge(S, 65, 100.0)
            text = " ".join(m for _, m in PAGES)
            out.append((len(SENT), K.net(), "SELL it manually" in text, "sell there only what is still open" in text, got if sid == "VET_V1" else bool(rows)))
        if out != [(2, 0, False, False, True), (2, 40, False, True, False)]:
            bad[sid] = (out, PAGES)
    check("TC-NOANS-0067 Timberwolf, Tomahawk and Velvet: the user sells that hedge by hand in this minute → it counts as sold, and no alert asks to sell it. A part of it → the alert says: sell only what is still open "
          "(\"SELL x65 manually\" would have opened a short)", not bad, bad)


def turned_down():
    print("── a closing order that shows up as rejected")
    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=20, status="REJECTED"))
    first = tried(lambda: EXITS["sell"](x))[1]
    watch, WATCHES[:] = WATCHES[:], []
    n = [0]

    def one_look(*a):                                                 # the watch looks while the strategy waits for its next try
        n[0] += 1
        if n[0] == 14:
            got.append(tried(lambda: EXITS["sell"](x)))
    got, real = [], NA._sleep
    NA._sleep = lambda s: (real(s), one_look())
    try:
        for w in watch:
            w()
    finally:
        NA._sleep = real
    a = (first is not None, got and got[0][0], K.net(), len(said("was not carried out", "rejected", "tries again")), len(said("is at Zerodha after all")), len(said("may still be open")))
    x = fresh()
    held(x, "sell")
    WHAT.append(no_answer(after=20, status="REJECTED"))
    tried(lambda: EXITS["sell"](x))
    watches()
    b = (len(said("was not carried out", "no new one has been sent", "may still be open", "close it there")), (PAGES or [("",)])[-1][0], len(SENT))
    check("TC-NOANS-0068 the closing order shows up, but as rejected → the user is not told that it has arrived: the strategy's next try sends a new one. If none is sent in three minutes, a critical alert says that the position may still be open",
          a == (True, "O3", 0, 1, 0, 0) and b == (1, "error", 2), (a, b, PAGES))
    x = fresh()
    WHAT.append(no_answer(after=30, status="REJECTED"))
    tried(lambda: ENTRIES["buy"](x))
    watches()
    check("TC-NOANS-0069 … a buy that shows up as rejected after it was given up → a second message says that nothing has to be done", len(said("nothing of it was filled", "Nothing has to be done")) == 1 and K.net() == 0, PAGES)


def other_long_legs():
    from app.engine.tsg import test_tsg_v2_live as T2, tsg_manager as TM
    m, kite, d = T2.entered(mtm_bank_per_lot=1000)
    L = m._core.legs
    short = next(i for i, l in L.items() if l.is_short and l.opt_type == "CE")
    hedge = m._core.hedge_of(short)
    L[short].state = "CLOSED"
    noon = L["NB"] = type(L[hedge])(**dict(vars(L[hedge]), leg_id="NB", noon=True))
    m._unsure_shorts = {short}
    there, NA.short_there = getattr(NA, "short_there", None), lambda *a: True
    try:
        a = (m._hedge_held(L[hedge]), m._hedge_held(noon))
        told = lambda: [t for _, t in T2.ALERTS if "KEPT on purpose" in t]
        T2.ALERTS.clear()
        m._pending_exits = {hedge: "EOD"}
        t, m._clock = [C.t], lambda: t[0]
        m._kept_since = {}
        b = []
        for later_ in (0, 200, 200, 200):
            t[0] += later_
            m._hedge_held(L[hedge])
            b.append(len(told()))
    finally:
        NA.short_there = there
    check("TC-NOANS-0070 Tigris 2: nobody knows whether the call was sold → only the hedge of this call waits, the noon buy is sold when its time comes", a == (True, False), a)
    check("TC-NOANS-0071 Tigris: a hedge that is due to be sold and has waited for five minutes → one alert says what to do", b == [0, 0, 1, 1], (b, T2.ALERTS))


def no_leak_alarm():
    """The watch after a failed Tigris entry says "close manually" for what is left open: not for the hedge that is kept."""
    from app.engine.tsg import tsg_manager as TM
    said_, threads = [], []
    legs = {i: types.SimpleNamespace(leg_id=i, symbol=s) for i, s in (("L4", H), ("L2", S))}
    g = types.SimpleNamespace(_core=types.SimpleNamespace(legs=legs), executor=types.SimpleNamespace(get_open_positions_or_none=lambda: [{"tradingsymbol": H, "quantity": 65}]),
                              STRATEGY_ID="TSG_V1", _alert=lambda code, msg, **k: said_.append(msg))
    old = TM.threading, TM.time
    TM.threading = types.SimpleNamespace(Thread=lambda target, **k: types.SimpleNamespace(start=target))
    TM.time = types.SimpleNamespace(sleep=lambda s: None, time=time.time)
    try:
        for held_ in ("L4", None):
            try:
                RECONCILE(g, held_)
            except TypeError:
                RECONCILE(g)
            threads.append(len(said_))
    finally:
        TM.threading, TM.time = old
    check("TC-NOANS-0061 Tigris: the check half a minute after a failed entry does not tell the user to close the hedge that is kept on purpose; any other open leg it still does", threads == [0, 1], (threads, said_))


def max_loss():
    """SCALP_V1's loss limit is checked in the thread that brings the prices of every strategy."""
    from app.marketdata import zerodha_tick_engine as TE
    from app.risk import risk_mtm_guard as G
    from app.trading.trade_state_manager import TradeStateManager as M
    import app.execution.executor_factory as EF
    go, calls = threading.Event(), []
    slot = types.SimpleNamespace(active_trade=types.SimpleNamespace(gtt_id="1"), _force_exit=lambda why: (calls.append(why), go.wait(3)))
    e = object.__new__(TE.ZerodhaTickEngine)
    e.strategy_id, e._last_mtm_check_ts = "SCALP_V1", 0.0
    keep = [(TE, "mtm_breach_scalp_v1", lambda **k: "MAX_LOSS"), (TE, "_strategy_mode", lambda s: "LIVE"), (TE, "write_audit_log", lambda m: None), (G, "is_day_blocked", lambda s: True),
            (G, "has_open_positions_scalp_v1", lambda: True), (EF, "get_executor_for_strategy", lambda s: None), (M, "_REGISTRY", {"SCALP_V1": {"CE": slot}})]
    old = [(o, n, getattr(o, n)) for o, n, _ in keep]
    try:
        for o, n, v in keep:
            setattr(o, n, v)
        t0 = time.monotonic()
        for _ in range(3):
            e._last_mtm_check_ts = 0.0
            e._maybe_mtm_squareoff()
        took = time.monotonic() - t0
        n = len(calls)
        go.set()
        for t in threading.enumerate():
            if t.name.startswith("scalp-v1-max-loss"):
                t.join(5)
    finally:
        for o, name, v in old:
            setattr(o, name, v)
    check("TC-NOANS-0062 SCALP_V1 reaches its loss limit and its closing order waits for an answer: the prices of the other strategies go on, and the position is closed by one call at a time", took < 1.5 and n == 1 and calls == ["MAX_LOSS"], (took, calls))


if __name__ == "__main__":
    entries()
    exits()
    one_shot()
    as_before()
    other_ways()
    around()
    print("── the strategies themselves")
    tomahawk(timberwolf())
    velvet()
    icarus()
    check("TC-NOANS-0063 Timberwolf, Tomahawk and Velvet: the sale of a hedge after a failed entry is tried only once, so it waits for its answer", sorted(set(WAITED)) == [("TMA_V1", True), ("TMA_V2", True), ("VET_V1", True)], WAITED)
    by_hand_unwind()
    turned_down()
    condors()
    from app.engine.tsg.tsg_manager import TsgManager
    RECONCILE = TsgManager._start_post_abort_reconcile
    tigris()
    other_long_legs()
    no_leak_alarm()
    max_loss()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASSED")
    sys.exit(1 if FAILS else 0)
