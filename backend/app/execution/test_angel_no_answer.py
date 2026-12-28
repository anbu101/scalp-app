# backend/app/execution/test_angel_no_answer.py
#
# ── NO_ANSWER_20261228 ── (TD-396, DEF-381) An order to Angel One whose answer was lost went out again through the next relay, and
# once more directly: up to three orders, and the app knew one. The REAL chain of a strategy bound to Angel One: StrategyExecutor →
# ExecutionRouter → AngelOneExecutor. Only the HTTP calls (the relays, Angel One) and the clock are fake; nothing waits.
#   python3 scripts/run_suites.py backend/app/execution/test_angel_no_answer.py          TC-NOANS-0039 … 0050, 0072, 0073
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.event_bus.audit_logger as AL                               # noqa: E402
AL.write_audit_log = lambda m, *a, **k: None
import app.config.global_loader as GL                                 # noqa: E402
import app.execution.angel_executor as AE                             # noqa: E402
import app.execution.strategy_executor as SE                          # noqa: E402
import app.execution.zerodha_executor as ZE                           # noqa: E402
from app.execution import broker_truth as BT, order_notes as ON       # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.marketdata.ltp_store import LTPStore                         # noqa: E402
try:
    from app.execution import no_answer as NA                         # noqa: E402
except ImportError:                     # the code before the fix: each test below then shows what it did
    NA = types.SimpleNamespace(NotKnownYet=(), unknown=lambda e: False, _reset_for_tests=lambda: None)

FAILS, PAGES, SOON, WATCHES = [], [], [], []
S, THEIRS, H = "NIFTY26D2925900PE", "NIFTY29DEC2625900PE", "NIFTY26D2925500PE"
IST = timezone(timedelta(minutes=330))


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {str(detail)[:900]}" if not cond else ""))
    if not cond:
        FAILS.append(name)


class C:
    t = 1_798_430_000.0


def sleep(s):
    end = C.t + max(float(s), 0.0)
    for x in sorted([x for x in SOON if x[0] <= end], key=lambda x: x[0]):
        SOON.remove(x)
        C.t = max(C.t, x[0])
        x[1]()
    C.t = end


now = lambda: C.t
AE.time = types.SimpleNamespace(sleep=sleep, time=now, monotonic=now)
ON._clock = ON._wall = NA._clock = BT.INTENT_CLOCK = now
NA._sleep = sleep
NA._start_page = lambda fn: fn()
NA._start_bg = lambda fn, name: WATCHES.append(fn)
AE.write_audit_log = SE._audit = lambda m: None
GL.load_global_config = lambda: {"trade_on": True}
SE.guard_open = lambda *a: None
TG = types.ModuleType("app.api.telegram_api")
TG.notify_critical = lambda d: PAGES.append((d.get("severity"), d["message"]))
sys.modules["app.api.telegram_api"] = TG
sys.modules["app.config.angel_credentials_store"] = types.SimpleNamespace(load_credentials=lambda: {"api_key": "fake"})      # never the real ones
RELAYS = [{"url": f"http://r{i}", "host": f"r{i}", "secret": "s", "is_primary": i == 1} for i in (1, 2)]
ZE._load_relay_config = lambda: {"relays": RELAYS}
BOOK, RULES, SENT, WHAT = [], [], [], []
UNREADABLE = [False]
stamp = lambda t: datetime.fromtimestamp(t, IST).strftime("%d-%b-%Y %H:%M:%S")


class Answer:
    def __init__(self, code, body):
        self.status_code, self.body, self.ok, self.text = code, body, code < 400, body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


def add(path, p, status="complete"):
    """The order or the GTT reaches Angel One."""
    if "createRule" in path:
        RULES.append(dict(p, id=f"G{len(RULES) + 1}", status="NEW"))
        return {"status": True, "data": {"id": RULES[-1]["id"]}}
    BOOK.append(dict(orderid=f"A{len(BOOK) + 1}", tradingsymbol=p["tradingsymbol"], transactiontype=p["transactiontype"], quantity=str(p["quantity"]), price=float(p["price"]),
                     status=status, filledshares=str(p["quantity"]) if status == "complete" else "0", averageprice=100.0, updatetime=stamp(C.t)))
    return {"status": True, "data": {"orderid": BOOK[-1]["orderid"]}}


def post(url, headers=None, json=None, timeout=None):
    relay = "/relay/angel" in url
    path, p = (json["angel_path"], json["angel_payload"]) if relay else (url, json)
    if "cancelOrder" in path:
        for o in BOOK:
            if o["orderid"] == p["orderid"] and o["status"] == "open":
                o["status"] = "cancelled"
        return Answer(200, {"status": True, "data": {}})
    if "placeOrder" not in path and "createRule" not in path:
        return Answer(200, {"status": True, "data": RULES if "ruleList" in path else {}})
    SENT.append(url.split("/")[2])
    if WHAT:
        return WHAT.pop(0)(path, p)
    return Answer(200, add(path, p))


def get(url, headers=None, timeout=None, **k):
    if UNREADABLE[0]:
        raise AE.requests.exceptions.ReadTimeout("Read timed out")
    return Answer(200, {"status": True, "data": [dict(o) for o in BOOK]})


AE.requests = types.SimpleNamespace(post=post, get=get, exceptions=AE.requests.exceptions)


def lost(after=0.0, status="complete", how="timeout"):
    """No answer. The order arrives `after` seconds later (None: never)."""
    def do(path, p):
        if after == 0:
            add(path, p, status)
        elif after is not None:
            SOON.append((C.t + after, lambda: add(path, p, status)))
        if how == "timeout":
            raise AE.requests.exceptions.ReadTimeout("Read timed out. (read timeout=15)")
        if how == "relay 500":
            return Answer(500, {"error": "The read operation timed out"})
        return Answer(200, {"status": False, "errorcode": how, "message": "Something Went Wrong, Please Try After Sometime"})
    return do


def fresh(*what):
    NA._reset_for_tests()
    ON._NOTES.clear()
    BT.reset_app_orders()
    for x in (BOOK, RULES, SENT, WHAT, PAGES, SOON, WATCHES):
        x.clear()
    UNREADABLE[0] = False
    WHAT.extend(what)
    C.t += 1000.0
    for s in (S, H):
        LTPStore.update(s, 100.0)
    mgr = types.SimpleNamespace(auth_headers=lambda: {"Authorization": "Bearer fake"}, get_jwt=lambda: "fake", relogin_once=lambda: False)
    ex = AE.AngelOneExecutor(mgr, resolver=types.SimpleNamespace())
    ex._resolve_symbol_token = lambda symbol: (THEIRS if symbol == S else "NIFTY29DEC2625500PE", "41234")
    ex._resolve_ltp = ex._order_ltp = lambda symbol: 100.0
    return SE.StrategyExecutor("TMA_V2", build=lambda b: ExecutionRouter(ex), resolve=lambda: "ANGELONE", is_open=lambda: 0, pin_path=Path(tempfile.mkdtemp()) / "p.json")


def tried(call):
    try:
        return call(), None
    except Exception as e:
        return None, e


oid = lambda out: out[0] if isinstance(out, (tuple, list)) else out
said = lambda *words: [m for _, m in PAGES if all(w in m for w in words)]
net = lambda: sum((1 if o["transactiontype"] == "BUY" else -1) * int(o["filledshares"]) for o in BOOK)
CALLS = {"buy": lambda x: x.place_buy(S, 1, 65), "sale that opens a short": lambda x: x.place_sell_entry(S, 1, 65),
         "buy back": lambda x: x.place_buy_exit(S, 65, "SL"), "sale to close": lambda x: x.place_market_sell(S, 65)}
SELL = CALLS["sale to close"]


def main():
    for i, (how, words) in enumerate((("timeout", "the relay's answer was lost"), ("relay 500", "the relay had no answer from Angel One"), ("AB1004", "Angel One said that something went wrong"))):
        bad = {}
        for name, call in CALLS.items():
            x = fresh(lost(how=how))
            got, e = tried(lambda: call(x))
            if oid(got) != "A1" or len(SENT) != 1 or len(BOOK) != 1 or PAGES:
                bad[name] = (got, e, SENT, len(BOOK), PAGES)
        check(f"TC-NOANS-{39 + i:04d} {words}, and the order is there: every kind of order is found in Angel One's list and not sent again (before: a second and a third one)", not bad, bad)

    x = fresh(lost(after=None))
    got, e = tried(lambda: CALLS["buy"](x))
    check("TC-NOANS-0042 a buy that is nowhere: not sent again, and a critical alert names Angel One, Orders and Positions", got is None and e and len(SENT) == 1
          and len(said("Angel One gave no answer to the order BUY 65", "not known", "Orders", "Positions")) == 1 and "Kite" not in PAGES[0][1] and "Zerodha" not in PAGES[0][1], (got, e, SENT, PAGES))

    x = fresh()
    tried(lambda: CALLS["buy"](x))
    WHAT.append(lost(after=30))
    tried(lambda: SELL(x))
    tries = []
    for _ in range(12):
        sleep(5)
        tries.append(tried(lambda: SELL(x)))
        if tries[-1][0]:
            break
    check("TC-NOANS-0043 an exit that shows up 30 s later: the strategy's next try gets it, nothing is sent twice, the account is flat",
          tries[-1][0] == "A2" and len(BOOK) == 2 and net() == 0 and all(isinstance(e, NA.NotKnownYet) for _, e in tries[:-1]), (tries, BOOK))

    x = fresh()
    tried(lambda: CALLS["buy"](x))
    WHAT.append(lost(after=None))
    t0 = C.t
    tried(lambda: SELL(x))
    for _ in range(30):
        sleep(5)
        got = tried(lambda: SELL(x))[0]
        if got:
            break
    check("TC-NOANS-0044 an exit that never arrives: after one minute the next try sends a new one, the account is flat", got == "A2" and net() == 0 and 60 <= C.t - t0 <= 70, (got, C.t - t0, BOOK))

    x = fresh()
    add("placeOrder", {"tradingsymbol": THEIRS, "transactiontype": "BUY", "quantity": "65", "price": 100.0})      # by hand, or from before a restart
    BOOK[0]["updatetime"] = stamp(C.t - 3600)
    WHAT.append(lambda path, p: (BOOK[0].update(price=float(p["price"])), lost(after=None)(path, p))[1])
    got, e = tried(lambda: CALLS["buy"](x))
    check("TC-NOANS-0045 the same order was placed an hour ago, by hand or before a restart: it is not taken for this one", got is None and e is not None and len(SENT) == 1 and len(PAGES) == 1, (got, e, BOOK))

    x = fresh()
    tried(lambda: CALLS["buy"](x))
    WHAT.append(lost(after=None))
    got, e = tried(lambda: CALLS["buy"](x))
    check("TC-NOANS-0046 … nor is an order whose number the app has already", got is None and e is not None and len(BOOK) == 1, (got, e, BOOK))

    bad = {}
    for name, call in CALLS.items():
        x = fresh(lambda path, p: Answer(200, {"status": False, "errorcode": "AB1010", "message": "Insufficient funds"}))
        got, e = tried(lambda: call(x))
        if got is not None or "Insufficient funds" not in str(e) or getattr(e, "unanswered", None) is not None or PAGES or WATCHES or len(SENT) != 1:
            bad[name] = (got, e, PAGES, SENT)
    check("TC-NOANS-0047 a clear no of Angel One: the strategy gets it at once, nothing is looked for, no alert, as before", not bad, bad)

    def not_sent(path, p):
        raise AE.requests.exceptions.ConnectionError("Failed to establish a new connection: [Errno 61] Connection refused")
    x = fresh(not_sent)
    got, e = tried(lambda: SELL(x))
    a = (oid(got), len(SENT), len(BOOK))
    x = fresh(lambda path, p: Answer(403, "bad secret"))
    got, e = tried(lambda: SELL(x))
    check("TC-NOANS-0048 a relay that cannot be reached, or that turns the call away: the order goes out through the next one, as before", a == ("A1", 2, 1) and (oid(got), len(SENT), len(BOOK)) == ("A1", 2, 1), (a, got, e, SENT))

    stop = lambda x: x.place_gtt_sl_only_short(S, 65, 130.0)
    x = fresh(lost())
    a = tried(lambda: stop(x))[0], len(SENT), len(RULES), len(PAGES)
    x = fresh(lost(after=None))
    got, e = tried(lambda: stop(x))
    check("TC-NOANS-0049 a stop at Angel One (GTT) without an answer: the one that is there is taken; if none is there it is not sent again, and an alert says so",
          a == ("G1", 1, 1, 0) and got is None and e is not None and len(SENT) == 1 and len(said("Angel One", "GTT", "no stop")) == 1, (a, got, e, SENT, PAGES))

    x = fresh(lost(after=40, status="open"))
    tried(lambda: CALLS["buy"](x))
    while WATCHES:
        WATCHES.pop(0)()
    check("TC-NOANS-0050 a buy that arrives after it was given up: the app cancels it and says so", BOOK and BOOK[0]["status"] == "cancelled" and len(said("Angel One", "arrived late", "cancelled it")) == 1, (BOOK, PAGES))

    # Angel One's positions are not read by the app: what is known comes from its list of orders alone
    x = fresh(lost(after=None))
    x._sid = "TSG_V1"
    UNREADABLE[0] = True
    SOON.append((C.t + 100, lambda: UNREADABLE.__setitem__(0, False)))
    e = tried(lambda: CALLS["sale that opens a short"](x))[1]
    there = getattr(NA, "short_there", lambda *a: None)
    a = (NA.unknown(e), there(x, "TSG_V1", S))
    while WATCHES:
        WATCHES.pop(0)()
    a += (there(x, "TSG_V1", S),)
    sleep(600)                                                        # later that day the strategy sells the same contract, and that works
    tried(lambda: CALLS["sale that opens a short"](x))
    WHAT.append(lost(after=None))
    tried(lambda: CALLS["buy back"](x))
    while WATCHES:
        WATCHES.pop(0)()
    check("TC-NOANS-0072 the sale of a short got no answer, and later the list shows that it never arrived → its hedge is held no longer; a buy back that never arrived → the short is still there, the hedge stays",
          a == (True, True, False) and there(x, "TSG_V1", S) is True, (a, there(x, "TSG_V1", S), PAGES))

    out = []
    for hand in (False, True):
        x = fresh()
        x._sid = "SCALP_V1"
        tried(lambda: CALLS["buy"](x))
        WHAT.append(lost(after=None))
        if hand:
            SOON.append((C.t + 40, lambda: BOOK.append(dict(orderid="HAND", tradingsymbol=THEIRS, transactiontype="SELL", quantity="65", price=99.0, status="complete", filledshares="65",
                                                            averageprice=99.0, updatetime=stamp(C.t)))))
        got = tried(lambda: SELL(x))[0]
        out.append((got, net(), len(SENT), len(said("Angel One", "sends no new one"))))
    check("TC-NOANS-0073 the user sells at Angel One by hand while the app waits for the answer to its only sale → no second sale (it would open a short); nobody has → a new one after a minute",
          out == [("A2", 0, 3, 0), (None, 0, 2, 1)], (out, PAGES))


if __name__ == "__main__":
    main()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASSED")
    sys.exit(1 if FAILS else 0)
