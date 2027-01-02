#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_orders_chain.py — ── SNX_LIVE_SAFE_20261228 ── (TD-392; DEF-343, 366, 367, 368) TC-SPH-0267…0333, 0340…0343
#
# Sphinx's real orders through the app's own code, end to end: SphinxEngine -> SphinxManager -> StrategyExecutor -> ExecutionRouter ->
# ZerodhaOrderExecutor -> relay (its HTTP is a stand-in) -> a stand-in for Zerodha with a list of orders, fills and positions. KILL is the
# real kill_switch.kill with kill_check before it. On a simulated clock: a lost answer, an order that comes late or never, a relay that is
# away, a cancel that is not carried out, positions that lag behind the orders, a restart in the middle.
# What must hold in the end is what the ACCOUNT holds, not what the app believes. Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_orders_chain.py
import json
import shutil
import sys
import threading
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.snx_v1.test_sphinx_engine as T                                 # noqa: E402  (its market, clock, paper book, throw-away HOME)
from app.engine.snx_v1.test_sphinx_engine import ALERTS, CLOCK, D1, M, NOTE, SOLD, TOK, FakeKite, at, build, check, core, naive_ist, rows, run, wipe  # noqa: E402
import app.engine.snx_v1.sphinx_runtime as RT                                    # noqa: E402
import app.execution.strategy_executor as SE                                     # noqa: E402
import app.execution.zerodha_executor as ZE                                      # noqa: E402
from app.execution import broker_truth as BT, instance_guard as IG, kill_check as KC, kill_switch as KS, order_notes as ON  # noqa: E402
from app.execution.execution_router import ExecutionRouter                       # noqa: E402
from app.marketdata.ltp_store import LTPStore                                    # noqa: E402

_k = round(float(M.ix[("S", D1)][160, 3]) / 100) * 100
SYM, SYM2 = M.sym("S", D1, _k, 0), M.sym("S", D1, _k + 200, 0)
AUDIT, EVENTS, HOW, CUR, PHONE = [], [], {}, {}, []
SAY = lambda m: AUDIT.append(m)                                                  # noqa: E731
IG.start_poll = lambda *a, **k: None                                             # the app's watch over late orders has its own thread: not on this clock
REAL_MODE, REAL_FLIP = KS._mode, KS._flip_to_paper                               # ── SETTINGS_KEPT_20270102 ── (kill() puts others in their place)


class Zerodha:
    """The account: a list of orders, their fills, and positions that may be `lag` seconds behind them."""
    VARIETY_REGULAR, ORDER_TYPE_LIMIT, PRODUCT_NRML, TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL = "regular", "LIMIT", "NRML", "BUY", "SELL"
    GTT_TYPE_SINGLE = "single"                                                    # ── SNX_BROKER_STOP_20261229 ── the stop orders (GTT) of the account
    api_key, access_token = "k", "t"

    def __init__(self):
        self.gtts, self.fires, self.gtt_blind, self.gtt_can_go, self.gtt_late, self.order_late, self.gtt_fill, self.deletes = [], False, False, True, 0, 0, "all", 0
        self.book, self.coming, self.fills, self.can_cancel, self.n, self.lag, self.blind, self.hidden, self.cancels, self.ahead = [], [], [], True, 0, 0, False, False, 0, 0

    def new(self, kw, after=0.0):
        """An order arrives, `after` seconds from now."""
        self.n += 1
        o = dict(order_id=f"26122800{self.n:03d}", tradingsymbol=kw["tradingsymbol"], transaction_type=kw["transaction_type"], quantity=kw["quantity"], price=kw["price"],
                 tag=kw.get("tag"), status="OPEN", filled_quantity=0, pending_quantity=kw["quantity"], average_price=0.0, status_message="", order_timestamp=naive_ist(CLOCK.t + after + self.ahead))
        self.coming.append((CLOCK.t + after, o)) if after else self.book.append(o)
        return o

    def fill(self, o, n=None, px=100.0):
        if o["status"] == "OPEN":
            n = n or o["pending_quantity"]
            o.update(filled_quantity=o["filled_quantity"] + n, pending_quantity=o["pending_quantity"] - n, average_price=px)
            o["status"] = "OPEN" if o["pending_quantity"] else "COMPLETE"
            self.fills.append((CLOCK.t, o["tradingsymbol"], n if o["transaction_type"] == "BUY" else -n))

    def orders(self):
        happens(CLOCK.t)
        if self.blind:
            raise RuntimeError("orders: 502")
        for x in [x for x in self.coming if x[0] <= CLOCK.t]:
            self.coming.remove(x)
            self.book.append(x[1])
        return [] if self.hidden else [dict(o) for o in self.book]

    def account(self, sym=None, lag=0):
        return sum(n for t, s, n in self.fills if s == (sym or SYM) and t <= CLOCK.t - lag)

    def positions(self):
        happens(CLOCK.t)
        out = []
        for s in {f[1] for f in self.fills}:
            day = [n for t, x, n in self.fills if x == s and t <= CLOCK.t - self.lag]
            if day:
                out.append({"tradingsymbol": s, "exchange": "BFO", "product": "NRML", "quantity": sum(day), "average_price": 100.0,
                            "day_buy_quantity": sum(n for n in day if n > 0), "day_sell_quantity": -sum(n for n in day if n < 0)})
        return {"net": out, "day": []}

    def cancel(self, oid):
        happens(CLOCK.t)
        self.cancels += 1
        for o in self.book:
            if o["order_id"] == oid and self.can_cancel and o["status"] == "OPEN" and not o.get("stays"):
                o["status"] = "CANCELLED"

    def ltp(self, k):
        return {k: {"last_price": 100.0}}

    # ── GTT ── (fires: the price moves of a test fire them. gtt_late: the list shows it "active" for so long after it fired, and its order's number not at all.
    # order_late: its order is listed so much later. gtt_fill: what its order does: all, none, a number of units, "refused". gtt_can_go: a delete works)
    def new_gtt(self, kw):
        self.n += 1
        g = dict(id=7000 + self.n, status="active", created_at=naive_ist(CLOCK.t), updated_at=naive_ist(CLOCK.t), fired=None,
                 condition=dict(exchange=kw["exchange"], tradingsymbol=kw["tradingsymbol"], trigger_values=list(kw["trigger_values"]), last_price=kw["last_price"]),
                 orders=[dict(o, exchange=kw["exchange"], tradingsymbol=kw["tradingsymbol"], result=None) for o in kw["orders"]])
        self.gtts.append(g)
        return g

    def active(self):
        return [g for g in self.gtts if g["status"] == "active"]

    def get_gtts(self):
        happens(CLOCK.t)
        if self.gtt_blind:
            raise RuntimeError("gtt: 502")
        out = []
        for g in self.gtts:
            g = json.loads(json.dumps(g, default=str))
            if g["fired"] and CLOCK.t < g["fired"] + self.gtt_late:
                g["status"], g["orders"][0]["result"] = "active", None
            out.append(g)
        return out

    def delete_gtt(self, gid):
        happens(CLOCK.t)
        self.deletes += 1
        for g in self.gtts:
            if g["id"] == gid and g["status"] == "active" and self.gtt_can_go:
                g["status"] = "deleted"

    def market(self, sym, px):
        """The option trades at px."""
        for g in self.active() if self.fires else []:
            if g["condition"]["tradingsymbol"] == sym and px <= g["condition"]["trigger_values"][0]:
                self.fire(g, px)

    def fire(self, g, px):
        g.update(status="triggered", fired=CLOCK.t, updated_at=naive_ist(CLOCK.t))
        leg = g["orders"][0]
        if self.gtt_fill == "refused":
            leg["result"] = {"timestamp": str(naive_ist(CLOCK.t)), "order_result": {"status": "failed", "order_id": "", "rejection_reason": "Insufficient holdings"}}
            return
        o = self.new({k: leg[k] for k in ("tradingsymbol", "transaction_type", "quantity", "price")}, self.order_late)
        n = {"all": leg["quantity"], "none": 0}.get(self.gtt_fill, self.gtt_fill)
        if n and px >= leg["price"]:
            self.fill(o, n, px)
        leg["result"] = {"timestamp": str(naive_ist(CLOCK.t)), "order_result": {"status": "success", "order_id": o["order_id"], "rejection_reason": ""}}


class Answer:
    def __init__(self, code, body):
        self.status_code, self._b, self.ok, self.text = code, body, code < 400, json.dumps(body)

    def json(self):
        return self._b


def relay(url, json=None, headers=None, timeout=None):
    host, K = url.split("//")[1].split("/")[0], CUR["z"]
    if url.endswith("/relay/cancel_order"):
        K.cancel(json["order_id"])
        return Answer(200, {"ok": True})
    if url.endswith("/relay/place_gtt"):                                         # ── SNX_BROKER_STOP_20261229 ──
        kw = {k: v for k, v in json.items() if k not in ("api_key", "access_token")}
        CUR.setdefault("gtt", []).append(kw)
        how = HOW.get("GTT") or gtt_taken
        return (how.pop(0) if isinstance(how, list) and len(how) > 1 else how[0] if isinstance(how, list) else how)(K, kw)
    assert url.endswith("/relay/place_order"), url
    kw = {k: v for k, v in json.items() if k not in ("api_key", "access_token")}
    CUR["sent"].append((host, kw["transaction_type"], kw["quantity"]))
    how = HOW.get(host) or HOW.get(kw["transaction_type"]) or at_once
    return (how.pop(0) if isinstance(how, list) and len(how) > 1 else how[0] if isinstance(how, list) else how)(K, kw)


def relay_delete(url, params=None, headers=None, timeout=None):                   # ── SNX_BROKER_STOP_20261229 ──
    if HOW.get("GTT_OFF"):
        return HOW["GTT_OFF"](CUR["z"], int(url.rsplit("/", 1)[1]))
    CUR["z"].delete_gtt(int(url.rsplit("/", 1)[1]))
    return Answer(200, {"ok": True})


def gtt_taken(K, kw):
    return Answer(200, {"trigger_id": K.new_gtt(kw)["id"]})


def gtt_lost(arrives=None):
    """No answer to a GTT; it is there `arrives` seconds later (None: never)."""
    def go(K, kw):
        CLOCK.t += 10
        if arrives is not None:
            EVENTS.append((CLOCK.t + arrives, lambda: K.new_gtt(kw)))
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    return go


# ── what a relay or Zerodha can answer ──
def at_once(K, kw):
    o = K.new(kw)
    K.fill(o, px=round(kw["price"] / (1.01 if kw["transaction_type"] == "BUY" else .99), 2))
    return Answer(200, {"order_id": o["order_id"]})


def rests(first=0, fills=None):
    """Taken, `first` units filled at once, the rest `fills` seconds later (None: never)."""
    def go(K, kw):
        o = K.new(kw)
        px = 69.0 if kw["transaction_type"] == "SELL" else 100.0
        if first:
            K.fill(o, first, px)
        if fills is not None:
            EVENTS.append((CLOCK.t + fills, lambda: K.fill(o, px=px)))
        return Answer(200, {"order_id": o["order_id"]})
    return go


def lost(arrives=None, fills=1.0):
    """No answer within ten seconds. The order arrives `arrives` seconds after that (None: never) and fills `fills` seconds later."""
    def go(K, kw):
        CLOCK.t += 10
        if arrives is not None:
            o = K.new(kw, arrives)
            EVENTS.append((CLOCK.t + arrives + fills, lambda: (K.orders(), K.fill(o, px=69.0 if kw["transaction_type"] == "SELL" else 100.0))))
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    return go


def network(fills=None):
    """Kite's order system does not answer in time, and the relay hands that on; the order is there."""
    def go(K, kw):
        rests(0, fills)(K, kw)
        return Answer(502, {"error": "Order request timed out. Please check the order book and confirm before placing again.", "kite_exception": "NetworkException", "code": 503})
    return go


def refused(exc, status, code):
    return lambda K, kw: Answer(status, {"error": "no", "kite_exception": exc, "code": code})


def away(K, kw):
    raise ZE.requests.exceptions.ConnectionError("NewConnectionError: Failed to establish a new connection: Connection refused")


def chain(relays=("relay-1", "relay-2"), keep=None, t0="11:58", t1="12:00"):
    """A fresh app on this account (keep: the account and the app's own files of before, that is a restart)."""
    if keep is None:
        wipe()
        BT.reset_app_orders()
        CUR.update(z=Zerodha(), sent=[], gtt=[])
        HOW.clear()
        EVENTS.clear()
    ON._reset_for_tests()
    AUDIT.clear()
    ALERTS.clear()
    K = CUR["z"]
    ZE._load_relay_config = lambda: {"relays": [{"url": f"http://{r}", "host": r, "secret": "s", "is_primary": i == 0} for i, r in enumerate(relays)]}
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled, ze._get_lot_size, ze.EXIT_TICK_FRESH_S = lambda: None, lambda kite, symbol, qty: 20, 1e18
    ex = SE.StrategyExecutor("SNX_V1", build=lambda b: ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")
    fk = FakeKite()
    fk.old = {x: (100.0, 5, 100.0) for x in (SYM, SYM2)}
    m, e, _ = build(D1, kite=fk, executor=ex, trade_execution_mode="LIVE", evening_on=False, morning_on=False, break_on=False)
    SE._is_live = lambda sid: m.mode() == "LIVE"
    run(e, at(D1, t0), at(D1, t1))
    for x in (SYM, SYM2):
        LTPStore.update(x, 100.0)
    CUR.update(m=m, e=e)

    def buy(sym=SYM):
        sig = (int(CLOCK.t) // 60 - 1) * 60
        px = m.open_trade(symbol=sym, token=TOK[sym], side="CE", leg="break", ltp=100.0, sig_ts=sig, stop_frac=.25, lot=20)
        if px is not None:
            e._took("break", 0, e._m(sig), px, e._m(int(CLOCK.t)))
        return px
    return K, m, e, buy


def goes_on(e, s, px=None):
    """The app runs `s` seconds; px: the option's price from now on."""
    if px is not None:
        e.feed.kite_fn().old[SYM] = (px, 5, px)
        LTPStore.update(SYM, px)
        CUR["z"].market(SYM, px)
    end = CLOCK.t + s
    while CLOCK.t < end:
        t = CLOCK.t
        happens(t)
        e.tick(t)
        CLOCK.t = max(CLOCK.t, t + 1)


def happens(t):
    for w in [w for w in EVENTS if w[0] <= t]:
        EVENTS.remove(w)
        w[1]()


# ── KILL's own waits: the engine ticks meanwhile, as another thread ──
WHO = [1]


def waits(s):
    end = CLOCK.t + s
    while CLOCK.t < end:
        t = CLOCK.t + min(1.0, end - CLOCK.t)
        if int(t) != int(CLOCK.t):
            happens(t)
            WHO[0] = 2
            CUR["e"].tick(int(t))
            WHO[0] = 1
        CLOCK.t = max(CLOCK.t, t)


def kill():
    """The real KILL on this app. -> (its report, when Sphinx's own closing was called, in seconds after the press)"""
    m, e, ex, called, t0 = CUR["m"], CUR["e"], CUR["m"].executor, [], CLOCK.t
    live = lambda: [r for r in rows("state='OPEN'") if r["trade_mode"] == "LIVE"]                                  # noqa: E731
    ON.threading = types.SimpleNamespace(get_ident=lambda: WHO[0], RLock=threading.RLock)
    KC._clock = ON._clock = KS._clock = ON._wall = lambda: CLOCK.t
    KC._sleep = KS._sleep = waits
    KC._ex, KC._own_lots = lambda sid: ex._router(ex.broker), lambda: {}
    KC._legs = lambda *sids: [(r["symbol"], "SNX_V1", r["qty"]) for r in live()] if "SNX_V1" in sids or not sids else []
    KS._mode = lambda sid: CUR["m"].mode() if sid == "SNX_V1" else "PAPER"
    KS._flip_to_paper = lambda sid: e.flat.update(trade_execution_mode="PAPER") or True
    PHONE.clear()
    KS._book_left, KS._spawn, KS._notify_critical = lambda sid: len(live()), lambda fn: None, PHONE.append
    KS.record_alert, KS.write_audit_log = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode"))), SAY
    RT._MANAGER, RT._ENGINE = m, e
    KS.register_adapter("SNX_V1", lambda: (called.append(CLOCK.t - t0), m.kill_adapter())[1])
    KC._SEEN.clear()
    return KS.kill("SNX_V1"), called


codes = lambda: [a[0] for a in ALERTS]                                           # noqa: E731
sent = lambda: [(s, n) for _, s, n in CUR["sent"]]                               # noqa: E731
closed = lambda: [(r["qty"], r["state"], r["exit_reason"]) for r in rows() if r["trade_mode"] == "LIVE"]           # noqa: E731


def state():
    m, K = CUR["m"], CUR["z"]
    return {"sent": CUR["sent"], "orders": [(o["transaction_type"], o["quantity"], o["status"], o["filled_quantity"]) for o in K.orders()], "account": K.account(),
            "pos": m.pos and (m.pos.qty, m.pos.sold_units, m.pos.leaving), "late": m.late and m.late.get("order"), "rows": closed(), "alerts": [a[:2] for a in ALERTS]}


def main():
    ZE.requests = types.SimpleNamespace(post=relay, delete=relay_delete, exceptions=ZE.requests.exceptions)
    ZE.time = types.SimpleNamespace(sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), time=ZE.time.time, monotonic=ZE.time.monotonic)
    ZE.write_audit_log = SAY

    print("a real buy")
    K, m, e, buy = chain()
    HOW["BUY"] = [lost(30), at_once]
    a, b2 = buy(), buy()
    goes_on(e, 60, 100.0)
    held = m.pos and (m.pos.qty, m.pos.entry_px, m.pos.sl)
    goes_on(e, 20, 70.0)
    check("TC-SPH-0267", "the answer is lost (time-out), the order comes to Zerodha half a minute later and fills: it is not sent a second time through the other relay, nothing else is bought meanwhile, "
          "it is found by its tag and is the trade with its stop; in the end the account holds nothing", a is None and b2 is None and held == (200, 100.0, 75.0) and sent() == [("BUY", 200), ("SELL", 200)]
          and K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and codes()[:3] == ["FILL_TIMEOUT", "NO_NEW_TRADES", "SNX_ORDER_SETTLED"], state())

    K, m, e, buy = chain()
    HOW["BUY"] = [lost(None), at_once]
    a = buy()
    goes_on(e, 270, 100.0)
    still = m.late is not None
    goes_on(e, 90, 100.0)
    c = buy()
    check("TC-SPH-0268", "the answer is lost and the order never came: after five minutes and three empty readings it counts as never arrived, and the next signal buys, one order",
          a is None and still and m.late is None and bool(c) and sent() == [("BUY", 200)] * 2 and K.account() == m.pos.qty == 200 and "nothing was bought" in ALERTS[-1][1], state())

    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = [network(40), at_once], False
    a = buy()
    goes_on(e, 60, 100.0)
    held = m.pos and m.pos.qty
    goes_on(e, 20, 70.0)
    check("TC-SPH-0269", "Kite's order system does not answer in time and the relay hands that on (502, NetworkException) while the order is there: no refusal, its fill 40 seconds later is the trade",
          a is None and held == 200 and sent() == [("BUY", 200), ("SELL", 200)] and K.account() == 0 and "BUY_FAIL" not in codes(), state())

    got = []
    for how in (refused("GeneralException", 502, 400), refused("InputException", 422, 400), refused("MarginException", 422, 400), refused("TokenException", 422, 403)):
        K, m, e, buy = chain()
        HOW["BUY"] = [how, at_once]
        a, late = buy(), m.late
        got.append((a, late, codes(), NOTE.exists(), bool(buy()), sent(), K.account()))
    check("TC-SPH-0270", "a clear no (too little money, a wrong order, a session that is over) is a clear no: said once, nothing is waited for, and the next signal buys",
          got == [(None, None, ["BUY_FAIL"], False, True, [("BUY", 200)] * 2, 200)] * 4, got)

    K, m, e, buy = chain()
    HOW["relay-1"] = away
    a = buy()
    by = [h for h, *_ in CUR["sent"]]
    K2, m2, e2, buy2 = chain()
    HOW["relay-1"] = HOW["relay-2"] = away
    b2 = buy2()
    n = codes()
    HOW.clear()
    check("TC-SPH-0271", "a relay that cannot be reached at all: the next one takes the order, one order at Zerodha; when none can be reached nothing has left, that is a clear no and the next signal buys",
          a == 100.0 and by == ["relay-1", "relay-2"] and K.account() == 200 and len(K.book) == 1 and b2 is None and m2.late is None and n == ["BUY_FAIL"] and bool(buy2()) and K2.account() == 200, state())

    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = rests(100, 150), False
    a = buy()
    goes_on(e, 20, 100.0)
    q1 = (m.pos.qty, m.pos.sl)
    goes_on(e, 20, 70.0)
    one = (K.account(), closed(), m.late is not None)
    goes_on(e, 200, 70.0)
    check("TC-SPH-0272", "half of it fills, its rest cannot be cancelled: the half is the trade and is sold at its stop; the rest fills two minutes later and is sold at once, whatever the price",
          a == 100.0 and q1 == (100, 75.0) and one == (0, [(100, "CLOSED", "SL")], True) and K.account() == 0 and sent() == [("BUY", 200), ("SELL", 100), ("SELL", 100)] and m.pos is None and m.late is None
          and [r[:2] for r in closed()] == [(100, "CLOSED")] * 2, state())

    got = []
    for how in (rests(), lost(5, 1e9)):
        K, m, e, buy = chain()
        HOW["BUY"], K.can_cancel, K.blind = [how, at_once], False, how is not None
        buy()
        goes_on(e, 400, 100.0)
        p1 = (m.late is not None, K.account(), buy(), codes().count("SNX_ORDER_OPEN"))
        K.blind = False
        K.fill(K.orders() and K.book[0])
        goes_on(e, 40, 100.0)
        p2 = m.pos and m.pos.qty
        goes_on(e, 20, 70.0)
        got.append((p1, p2, sent(), K.account()))
    check("TC-SPH-0287", "Zerodha's list of orders cannot be read for more than six minutes while its positions show nothing: the buy may still work there, so it is not taken for over, with or "
          "without its number; one loud alert, no other buy, and what fills afterwards is the trade", got == [((True, 0, None, 1), 200, [("BUY", 200), ("SELL", 200)], 0)] * 2, (got, state()))

    got = []
    for fills in (None, 40):
        K, m, e, buy = chain()
        HOW["BUY"], K.can_cancel, K.hidden = [rests(0, fills), at_once], False, True
        buy()
        goes_on(e, 840, 100.0)
        p1 = (m.late is not None, m.pos, buy(), codes().count("SNX_ORDER_OPEN"), K.cancels >= 10)
        goes_on(e, 300, 100.0)
        K.hidden = False
        got.append((p1, m.late, m.pos and m.pos.qty, codes()[-1], buy() is not None, sent(), K.account()))
    check("TC-SPH-0288", "Zerodha gave the order a number and then never lists it: its cancel is asked for by the number, and after a quarter of an hour the holdings tell. Nothing there: the order is over "
          "and Sphinx buys again. Units there: they are the trade", got == [((True, None, None, 1, True), None, None, "SNX_ORDER_SETTLED", True, [("BUY", 200)] * 2, 200),
                                                                         ((True, None, None, 1, True), None, 200, "SNX_ORDER_SETTLED", False, [("BUY", 200)], 200)], (got, state()))

    print("KILL")
    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = rests(0, 120), False
    buy()
    r, called = kill()
    p1 = (r["ok"], r["mode_flipped"], K.account(), m.mode(), m.killed is not None)
    b2 = buy()
    goes_on(e, 200, 100.0)
    check("TC-SPH-0273", "KILL while nothing of a real buy has filled and its cancel is not carried out: Sphinx's own closing is called after ten seconds (before: never), KILL says that it is not through, "
          "nothing new is bought, what fills later is sold in that second, and the mode is PAPER then", called and called[0] <= 12 and p1 == (False, False, 0, "LIVE", True) and b2 is None
          and sent() == [("BUY", 200), ("SELL", 200)] and K.account() == 0 and m.pos is None and m.late is None and closed() == [(200, "CLOSED", "KILL")], (called, p1, r, state()))

    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = rests(100, 90), False
    buy()
    goes_on(e, 2, 100.0)
    r, called = kill()
    p1 = (r["ok"], r["closed"], K.account(), closed())
    goes_on(e, 200, 100.0)
    check("TC-SPH-0274", "KILL with half of it bought: KILL itself sells the half at once, the rest goes as soon as it fills, never more than Zerodha has given", p1 == (False, 1, 0, [(100, "CLOSED", "KILL")])
          and "SNX_EXIT_STUCK" not in codes()
          and sent() == [("BUY", 200), ("SELL", 100), ("SELL", 100)] and K.account() == 0 and min(sum(f[2] for f in K.fills[:i + 1]) for i in range(len(K.fills))) >= 0, (called, r, state()))

    K, m, e, buy = chain()
    buy()
    goes_on(e, 2, 100.0)
    m.cfg_fn = lambda: dict(core.FLAT_DEFAULTS, trade_execution_mode="PAPER")
    RT._MANAGER, RT._ENGINE = m, e
    can = KS.eligibility()["SNX_V1"]
    r, called = kill()
    after = KS.eligibility()["SNX_V1"]["eligible"]
    check("TC-SPH-0275", "Sphinx was set to PAPER while its real trade is open: KILL still works for it, and is not offered any more once the trade is sold", can["eligible"]
          and can["reason"] == "LIVE trade or order open (mode PAPER)" and r["ok"] and r["closed"] == 1 and K.account() == 0 and not after, (can, r, after, state()))
    # ── EMBER_F_20270101 ── (TD-438) Ember has the same order code now
    check("TC-SPH-0276", "a strategy that does not follow its buy orders is waited for as before: only Sphinx (and Beacon and Ember, with the same order code) closes with an entry order that has not ended",
          KC.FOLLOWS == ("SNX_V1", "BB_V3", "EMC_V1"))

    print("a real sale")
    got = []
    for how in (network(4), lost(8, 3)):
        K, m, e, buy = chain()
        buy()
        HOW["SELL"] = [how, at_once]
        goes_on(e, 90, 70.0)
        got.append((sent(), K.account(), closed(), rows()[0]["exit_price"], codes()))
    check("TC-SPH-0277", "the answer to the stop's sale is lost: found by its tag at once, or when Zerodha lists it eight seconds later; one sale, at its own price",
          got == [([("BUY", 200), ("SELL", 200)], 0, [(200, "CLOSED", "SL")], 69.0, c) for c in ([], ["SNX_SALE_OUT"])], got)

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [lost(None), at_once]
    goes_on(e, 50, 70.0)
    early = sent()
    goes_on(e, 60, 70.0)
    check("TC-SPH-0278", "…the sale never came to Zerodha: sent again once, after its list has not shown it for a minute", early == [("BUY", 200), ("SELL", 200)] and sent() == [("BUY", 200)] + [("SELL", 200)] * 2
          and K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and "SNX_SOLD_TWICE" not in codes(), state())

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [lost(150), at_once]
    goes_on(e, 300, 70.0)
    say = next((a for a in ALERTS if a[0] == "SNX_SOLD_TWICE"), ("", ""))
    pages = [d["message"] for n, d in m.notifier.sent if n == "notify_critical"]
    check("TC-SPH-0279", "…and it comes to Zerodha after all, minutes later: that the account is short now is said within seconds, in the bell and on the phone, with the number of units", K.account() == -200
          and "SHORT 200 units" in say[1] and "buy them back" in say[1] and any("SHORT 200 units" in p for p in pages), (say, pages, state()))

    got = []
    for works in (None, 105):                                                    # the sale sent in its place is still open then, and Zerodha carries out no cancel (yet)
        K, m, e, buy = chain()
        K.can_cancel = False
        buy()
        if works:
            EVENTS.append((CLOCK.t + works, lambda K=K: setattr(K, "can_cancel", True)))
        HOW["SELL"] = [lost(80), rests(0, 60)]
        goes_on(e, 420, 70.0)
        got.append((K.account(), ["SHORT 200 units" in a[1] for a in ALERTS if a[0] == "SNX_SOLD_TWICE"], [a[1] for a in ALERTS if a[0] == "SNX_SECOND_SALE"], closed(), m.pos))
    check("TC-SPH-0292", "…and it comes while the sale sent in its place is still open: that one is taken back at once and the account ends flat; when Zerodha carries out no cancel and both fill, "
          "it is said once how many units are short, and the words of the open order say that the units are sold already", [g[:2] for g in got] == [(-200, [True]), (0, [])]
          and all("its units are sold" in w for w in got[0][2]) and len(got[0][2]) >= 1 and all(g[3:] == ([(200, "CLOSED", "SL")], None) for g in got), got)

    K, m, e, buy = chain()
    K.lag = 20
    buy()
    goes_on(e, 60, 70.0)
    check("TC-SPH-0280", "Zerodha's list of positions is 20 seconds behind its list of orders when the stop comes: nothing is taken for sold or gone, one sale of all its units",
          sent() == [("BUY", 200), ("SELL", 200)] and K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and not {"SNX_PART_FILL", "BROKER_FLAT"} & set(codes()), state())

    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel, K.lag = rests(100, 45), False, 28
    buy()
    goes_on(e, 3, 100.0)
    was = m.pos.qty
    for _ in range(60):
        if m.pos.qty < 200:
            goes_on(e, 1, 100.0)
    behind = K.positions()["net"][0]["quantity"]
    goes_on(e, 60, 70.0)
    check("TC-SPH-0289", "the second half of a buy is a few seconds old and Zerodha's positions still show the first half only when the stop comes: all 200 are sold, the new half is not taken for closed by hand",
          (was, behind) == (100, 100) and sent() == [("BUY", 200), ("SELL", 200)] and K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and "SNX_PART_FILL" not in codes(), (was, behind, state()))

    K, m, e, buy = chain()
    buy()
    goes_on(e, 40, 100.0)
    K.fill(K.new(dict(tradingsymbol=SYM, transaction_type="SELL", quantity=200, price=95.0)), px=95.0)
    goes_on(e, 30, 70.0)
    check("TC-SPH-0281", "the user has sold the option in Kite: the app sends no sale of its own, the account does not end short", sent() == [("BUY", 200)] and K.account() == 0 and m.pos is None, state())

    print("the app is restarted in the middle")
    K, m, e, buy = chain()
    HOW["BUY"], K.can_cancel = rests(0, 400), False
    buy()
    r, called = kill()
    K, m, e, buy = chain(keep=True, t0="12:05", t1="12:05")
    RT._MANAGER, RT._ENGINE = m, e
    b2, flips = buy(), []
    KS._flip_to_paper = lambda sid: flips.append(sid) or e.flat.update(trade_execution_mode="PAPER") or True
    goes_on(e, 300, 100.0)
    check("TC-SPH-0282", "KILL could not finish and the app is closed: the next run buys nothing, sells what the order still bought, and then puts Sphinx on PAPER", b2 is None and K.account() == 0
          and sent() == [("BUY", 200), ("SELL", 200)] and flips == ["SNX_V1"] and m.mode() == "PAPER" and not NOTE.exists(), (flips, m.mode(), state()))

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [rests(100, None), at_once]
    goes_on(e, 3, 70.0)
    half = K.account()
    K, m, e, buy = chain(keep=True, t0="12:03", t1="12:03")
    goes_on(e, 60, 40.0)
    x = rows()[0]
    check("TC-SPH-0283", "half of a sale is filled when the app is closed: the next run sells the other half only, and the trade's price is the average of both", half == 100 and K.account() == 0
          and sent() == [("BUY", 200), ("SELL", 200), ("SELL", 100)] and x["state"] == "CLOSED" and x["exit_price"] == 54.5 and not SOLD.exists(), (half, x["exit_price"], state()))

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [rests(100, None), at_once]
    goes_on(e, 3, 70.0)
    K.cancel(K.book[-1]["order_id"])
    SOLD.unlink(missing_ok=True)
    K, m, e, buy = chain(keep=True, t0="12:03", t1="12:03")
    goes_on(e, 60, 40.0)
    x = rows()[0]
    check("TC-SPH-0290", "the same, and the app's note of the sale is lost: Zerodha's list says what is sold and at what price", K.account() == 0 and sent() == [("BUY", 200), ("SELL", 200), ("SELL", 100)]
          and x["state"] == "CLOSED" and x["exit_price"] == 54.5 and "SNX_PART_FILL" not in codes(), (x["exit_price"], state()))

    print("what the page is told")
    import app.api.snx_state_routes as RO
    from app.license import license_state
    license_state.ui_level = lambda: "admin"
    told = lambda: (lambda u: u and (u["action"], u["symbol"] == SYM, u["qty"], bool(u["order"])))(RO.snx_state()["unsettled"])           # noqa: E731
    K, m, e, buy = chain()
    RT._MANAGER, RT._ENGINE, HOW["BUY"] = m, e, [lost(30)]
    buy()
    t1 = told()
    goes_on(e, 60, 100.0)
    t2 = told()
    HOW["SELL"] = [lost(None), at_once]
    goes_on(e, 3, 70.0)
    t3 = told()
    goes_on(e, 90, 70.0)
    check("TC-SPH-0285", "the state route says which real order has no answer yet: the buy, then none, then the stop's sale, and none again when it is settled", (t1, t2, t3, told())
          == (("BUY", True, 200, False), None, ("SELL", True, 200, False), None) and K.account() == 0, (t1, t2, t3, told(), state()))

    K, m, e, buy = chain()
    RT._MANAGER, RT._ENGINE = m, e
    HOW["BUY"], K.can_cancel = rests(100, 90), False
    buy()
    goes_on(e, 2, 100.0)
    a = RO.snx_square_off()
    p1 = (K.account(), closed(), m.mode())
    goes_on(e, 120, 100.0)
    end = (K.account(), sent())
    K2, m2, e2, buy2 = chain()
    RT._MANAGER, RT._ENGINE = m2, e2
    buy2()
    b2 = RO.snx_square_off()
    check("TC-SPH-0286", "\"Close this trade\" while a part of the buy is still on its way: what is there is sold, the answer says that the order has no end yet, and what it still buys is sold at once; "
          "the strategy stays LIVE. With a settled buy the answer says so", a == {"ok": True, "closed": 1, "waits": True, "sale": False} and p1 == (0, [(100, "CLOSED", "MANUAL")], "LIVE") and end == (0, [("BUY", 200), ("SELL", 100), ("SELL", 100)])
          and b2 == {"ok": True, "closed": 1, "waits": False, "sale": False} and K2.account() == 0 and m2.pos is None, (a, p1, end, b2, state()))

    print("who hears of it, and what the account shows")
    pages = lambda m: [d["message"] for n, d in m.notifier.sent if n == "notify_critical"]                              # noqa: E731
    down = lambda K: setattr(K, "positions", lambda: (_ for _ in ()).throw(RuntimeError("Gateway timeout")))             # noqa: E731

    def sold_unlisted(K, kw):
        """No answer; the sale fills at once, and Zerodha's list does not show it for ten minutes."""
        o = K.new(kw, 600)
        K.fill(o, px=69.0)
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    got = []
    for wrong in (down, lambda K: setattr(K, "positions", lambda: {"net": [], "day": []}), lambda K: HOW.__setitem__("SELL", [sold_unlisted, at_once])):
        K, m, e, buy = chain()
        buy()
        goes_on(e, 60, 100.0)
        wrong(K)
        goes_on(e, 300, 70.0)
        got.append((sent(), K.account(), closed()))
    check("TC-SPH-0293", "the stop comes while Zerodha's positions cannot be read, or show nothing although the option is there: its orders of today tell that 200 units are left, they are sold at once, once. "
          "A sale that was given up because that same list did not show it is not sent again on the word of the list: the account does not end short",
          got == [([("BUY", 200), ("SELL", 200)], 0, [(200, "CLOSED", w)]) for w in ("SL", "SL", "SL")], got)

    K, m, e, buy = chain()
    buy()
    goes_on(e, 60, 100.0)
    was, K.blind, n0 = K.positions, True, len(T.LOG)
    down(K)
    t0 = CLOCK.t
    goes_on(e, 1200, 70.0)
    rings = [a[2] for a in ALERTS if a[0] == "BROKER_UNREADABLE"]
    tries = sum("BROKER_UNREADABLE" in str(x) for x in T.LOG[n0:])
    p1, one = pages(m), sent()
    K.positions, K.blind = was, False
    goes_on(e, 90, 70.0)
    check("TC-SPH-0294", "neither the positions nor the orders can be read for twenty minutes after the stop: no order goes out, the phone hears it from the third try on, the bell rings every five minutes and "
          "not with every try, each try is in the log; when they can be read again it is sold once", one == [("BUY", 200)] and rings[:2] == ["error", "critical"] and 4 <= len(rings) <= 6 and tries > 15
          and 1 <= len(p1) <= 3 and "cannot be read" in p1[0] and sent() == [("BUY", 200), ("SELL", 200)] and K.account() == 0, (rings, tries, p1, state()))

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [refused("OrderException", 422, 400), at_once]
    goes_on(e, 30, 60.0)
    first = (closed(), len(pages(m)))
    goes_on(e, 60, 100.0)
    buy()
    goes_on(e, 60, 100.0)
    HOW["SELL"], t0 = [refused("OrderException", 422, 400)], CLOCK.t
    goes_on(e, 5, 60.0)
    check("TC-SPH-0295", "a second trade minutes after a first one whose sale was refused once: when its own sale is refused, bell and phone hear it at once and not ten minutes after the first",
          first == ([(200, "CLOSED", "SL")], 1) and len(pages(m)) == 2 and codes().count("SNX_EXIT_STUCK") == 2, (first, pages(m), codes()))

    got = []
    for hand, end in ((True, "SL"), (True, "KILL"), (False, "SL")):
        K, m, e, buy = chain()
        buy()
        goes_on(e, 60, 100.0)
        HOW["SELL"] = [lost(20)]
        if hand:                                                                 # the user sells it in Kite as well while the app's own sale has no answer
            EVENTS.append((CLOCK.t + 15, lambda K=K: K.fill(K.new({"tradingsymbol": SYM, "transaction_type": "SELL", "quantity": 200, "price": 69.0}), px=69.0)))
        if end == "KILL":
            kill()
        goes_on(e, 300, 70.0 if end == "SL" else 100.0)
        short = [a for a in ALERTS if a[0] == "SNX_SHORT"]
        got.append((K.account(), len(short), sum("SHORT 200 units" in p for p in pages(m)), m.mode(), {a[3] for a in short}))
    check("TC-SPH-0296", "the user sells the option in Kite as well while the app's own sale has no answer: that the account is short 200 units now is said once, in the bell and on the phone, also after a "
          "KILL that has put Sphinx on PAPER; when the account ends flat nothing is said", got == [(-200, 1, 1, "LIVE", {"live"}), (-200, 1, 1, "PAPER", {"live"}), (0, 0, 0, "LIVE", set())], got)

    got = []
    for last in (False, True):
        K, m, e, buy = chain(t0="15:00", t1="15:05")
        buy()
        HOW["SELL"] = [refused("MarginException", 422, 400)]
        while CLOCK.t < at(D1, "15:20"):
            goes_on(e, 1, 100.0)
        e.expiry = e.day if last else e.expiry
        while CLOCK.t < at(D1, "15:50"):
            goes_on(e, 1, 100.0)
        got.append([a[1].split("ended. ")[1] for a in ALERTS if a[0] == "SNX_UNSOLD"] + [sum("before trading ended" in p for p in pages(m))])
    K.book.clear()
    CUR["sent"].clear()
    HOW["SELL"] = [at_once]
    K2, m2, e2, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e2, at(T.D2, "09:05"), at(T.D2, "09:16"))
    held = (m2.pos is not None and m2.pos.carried, sent())
    LTPStore.update(SYM, 100.0)
    run(e2, at(T.D2, "09:16"), at(T.D2, "09:18"))
    check("TC-SPH-0297", "every sale is refused until trading ends: the last words of the day, in the bell and on the phone, say that the app sends no more orders today and sells on the next trading day, "
          "on the last day of the contract that the exchange settles it; the next morning it is sold at 09:16, not in the first minute", [g[1:] for g in got] == [[1], [1]] and "sells them on the next trading day" in got[0][0]
          and "expires today" in got[1][0] and held == (True, []) and sent() == [("SELL", 200)] and K2.account() == 0, (got, held, state()))

    got = []
    for book in ("LIVE", "PAPER"):
        K, m, e, buy = chain()
        e.flat.update(trade_execution_mode=book)
        if book == "LIVE":
            buy()
        else:
            m.open_trade(symbol=SYM, token=TOK[SYM], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)
        goes_on(e, 60, 100.0)
        m.pos.leaving, e.feed.sale_quote = "SL", lambda sym, now: (None, None)
        goes_on(e, 25)
        early = m.pos is not None
        goes_on(e, 30)
        got.append((early, m.pos is None, "BROKER_UNREADABLE" in codes()))
    check("TC-SPH-0298", "Kite gives no quote for an option that has to go: after half a minute a real sale goes out at a price that the order way finds for itself; a paper trade waits for a price",
          got == [(True, True, True), (True, False, True)], got)

    got = []
    for how in (lambda K: HOW.update(BUY=rests(0, 40)), lambda K: HOW.update(SELL=[lost(8, 3)])):
        K, m, e, buy = chain()
        K.can_cancel = False
        how(K)
        buy()
        rep, _ = kill()
        got.append((K.account(), rep["remaining"], rep["closed"], [d for d in rep["detail"] if "not settled" in d or "still waits" in d or "has not said" in d or "open" in d], m.mode()))
    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [lost(None)]
    RT._MANAGER, RT._ENGINE = m, e
    b2 = RO.snx_square_off()
    k2 = m.kill_adapter()["detail"]
    check("TC-SPH-0299", "KILL while the buy or the sale has no answer, and all is over before KILL is: its report says how many were closed and nothing of an order that waits. While the sale has no end, "
          "KILL and \"Close this trade\" say so", got == [(0, 0, 1, [], "PAPER"), (0, 0, 1, [], "PAPER")] and b2 == {"ok": True, "closed": 0, "waits": False, "sale": True}
          and k2[1:] == [f"its sale is not settled: {SYM}"], (got, b2, k2))

    got = []
    for clock, words in (("09:10", "the app sells them at 09:16"), ("11:00", "The app sells them now")):
        K, m, e, buy = chain()
        HOW["BUY"] = [lost(20, 3)]
        buy()
        CLOCK.t += 300                                                           # the app is closed; the order comes and fills
        K.orders()
        happens(CLOCK.t)
        K.book.clear()
        K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
        run(e, at(T.D2, clock), at(T.D2, clock) + 600)
        got.append((K.account(), sum(words in a[1] for a in ALERTS if a[0] == "SNX_ORDER_SETTLED"), sum(words in x for x in pages(m))))
    check("TC-SPH-0300", "a buy without an answer, the app is closed and started again the next day: before 09:16 it says that it sells at 09:16, later that it sells now; the phone, which was told of the open order the "
          "day before, hears that too", got == [(0, 1, 1), (0, 1, 1)], (got, state()))

    print("what random days have shown")
    K, m, e, buy = chain(t0="15:00", t1="15:05")
    buy()
    K.can_cancel, HOW["SELL"] = False, rests(100)
    while CLOCK.t < at(D1, "15:50"):
        goes_on(e, 1, 100.0)
    last = [a[1] for a in ALERTS if a[0] == "SNX_UNSOLD"]
    K.book.clear()
    BT.reset_app_orders()                                                        # (a new day)
    HOW["SELL"] = at_once
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e, at(T.D2, "09:05"), at(T.D2, "09:18"))
    check("TC-SPH-0301", "half of the day's last sale fills, the other half never does and no cancel is carried out: the last words of the day name the 100 units that are left; the next day, when no list shows that "
          "sale any more, the other half is sold, and the trade's price is the average of both", "100 units could not be sold" in " ".join(last) and sent() == [("BUY", 200), ("SELL", 200), ("SELL", 100)]
          and K.account() == 0 and closed() == [(200, "CLOSED", "TIME")] and rows()[0]["exit_price"] == 84.5
          and not any(a[0] == "SNX_OLD_SALE" for a in ALERTS), (last, rows()[0]["exit_price"], state()))

    K, m, e, buy = chain()
    buy()
    goes_on(e, 60, 55.0)
    K.blind = True
    HOW["BUY"] = [lambda K, kw: (lambda o: (K.fill(o, px=55.0), Answer(200, {"order_id": o["order_id"]}))[1])(K.new(kw))]
    was = K.positions
    K.positions = lambda: {"net": [dict(p, average_price=77.5, day_buy_quantity=400, day_buy_value=200 * 100.0 + 200 * 55.0) for p in was()["net"]], "day": []}
    buy()
    goes_on(e, 120, 55.0)
    K.blind = False
    check("TC-SPH-0302", "the same option is bought a second time that day while the list of orders cannot be read: Zerodha's average price there mixes both buys; the app takes its own first one out of it, so the stop "
          "stands right and the trade is not sold at once", m.pos is not None and (m.pos.qty, m.pos.entry_px, m.pos.sl) == (200, 55.0, 41.25) and sent()[-1] == ("BUY", 200), (m.pos and (m.pos.entry_px, m.pos.sl), state()))

    got = []
    for second in (False, True):                                                 # a sale that was given up comes in two halves; the second half may meet a later trade in the same option
        K, m, e, buy = chain()
        K.can_cancel = False
        buy()

        def halves(K, kw):
            o = K.new(kw, 130)
            EVENTS.append((CLOCK.t + 132, lambda: (K.orders(), K.fill(o, 100, 69.0))))
            EVENTS.append((CLOCK.t + 300, lambda: K.fill(o, px=69.0)))
            raise ZE.requests.exceptions.ReadTimeout("read timed out")
        HOW["SELL"] = [halves, at_once]
        goes_on(e, 180, 70.0)
        one = [a[1].split(" units")[0].split()[-1] for a in ALERTS if a[0] == "SNX_SOLD_TWICE"]
        K.fill(K.new({"tradingsymbol": SYM, "transaction_type": "BUY", "quantity": 100, "price": 70.0}), px=70.0)      # (the user buys them back)
        if second:
            goes_on(e, 1, 100.0)
            buy()
        goes_on(e, 400, 100.0)
        two = [a[1].split(" units")[0].split()[-1] for a in ALERTS if a[0] == "SNX_SOLD_TWICE"][len(one):]
        got.append((one, two, K.account(), m.pos and (m.pos.qty, m.pos.sold_units), closed()[0]))
    check("TC-SPH-0303", "a sale that was given up comes in two halves after all: each time the bell names what the account really is short; when the second half meets a later trade in the same option it counts as "
          "sold there, and nothing is said of a minus that is none", got == [(["100"], ["100"], -100, None, (200, "CLOSED", "SL")), (["100"], [], 100, (200, 100), (200, "CLOSED", "SL"))], got)

    got = []
    for hand in (False, True):
        K, m, e, buy = chain()
        if hand:                                                                 # KILL cannot finish, then "Close this trade", then the app is closed
            HOW["BUY"], K.can_cancel = rests(0, None), False
            buy()
            kill()
            m.close_by_hand()
            K.can_cancel = True
        else:                                                                    # KILL, and the app is closed before Sphinx's own closing was called
            buy()
            before = KC.before
            KC.before = lambda *a, **k: (_ for _ in ()).throw(SystemExit("the app is closed"))
            try:
                kill()
            except SystemExit:
                pass
            KC.before = before
            KS._LOCKS["SNX_V1"] = threading.Lock()
        K, m, e, buy = chain(keep=True, t0="12:10", t1="12:10")
        RT._MANAGER, RT._ENGINE, flips = m, e, []
        KS._flip_to_paper = lambda sid, f=flips, e=e: f.append(sid) or e.flat.update(trade_execution_mode="PAPER") or True
        goes_on(e, 90, 100.0)
        got.append((K.account(), m.pos, m.late, flips, m.mode(), T.OR.SphinxOrders._note_file("kill").exists(), [r["exit_reason"] for r in rows()]))
    check("TC-SPH-0304", "KILL is pressed and the app is closed before Sphinx's own closing has begun, or \"Close this trade\" is pressed after a KILL that could not finish and then the app is closed: the next run "
          "finishes the KILL: everything is sold and Sphinx is on PAPER", got == [(0, None, None, ["SNX_V1"], "PAPER", False, ["KILL"]), (0, None, None, ["SNX_V1"], "PAPER", False, [])], got)

    K, m, e, buy = chain()
    HOW["BUY"] = [lost(20, 1)]
    buy()
    goes_on(e, 12, 100.0)
    for _ in range(3):
        CLOCK.t += 3
        K.orders()
        happens(CLOCK.t)
    e.feed.kite_fn().old[SYM] = (60.0, 5, 60.0)
    HOW["SELL"] = [lambda K, kw: (lambda o: (K.fill(o, px=60.0), Answer(200, {"order_id": o["order_id"]}))[1])(K.new(kw))]
    n = m.close_by_hand()
    goes_on(e, 3, 60.0)
    one = dict(e.live.losing)
    check("TC-SPH-0305", "a buy without an answer is found and sold in one go by \"Close this trade\": the engine, which never saw that trade, counts it among the day's losing ones", n == 1 and one["break"] == 1
          and K.account() == 0, (n, one, state()))

    got = []
    for hidden in (False, True):                                                 # …and nothing is bought back; or Zerodha's list hides that sale for five minutes, while its positions show what it did
        K, m, e, buy = chain()
        K.can_cancel = hidden
        buy()
        hide, was = {}, K.orders

        def two_halves(K, kw, hidden=hidden, hide=hide):
            o = K.new(kw, 0 if hidden else 130)
            hide[o["order_id"]] = CLOCK.t + (294 if hidden else 0)
            for s_, u in ((1, 100), (166, 100)) if hidden else ((132, 100), (300, 100)):
                EVENTS.append((CLOCK.t + s_, lambda u=u: (K.orders(), K.fill(o, u, 69.0))))
            raise ZE.requests.exceptions.ReadTimeout("read timed out")
        K.orders = lambda was=was, hide=hide: [o for o in was() if CLOCK.t >= hide.get(o["order_id"], 0)]
        HOW["SELL"] = [two_halves, at_once]
        goes_on(e, 500, 70.0)
        got.append(([(a[0], a[1].split(" units")[0].split()[-1]) for a in ALERTS if "SHORT" in a[1]], K.account(), closed(), [a[1].split("the others were ")[1] for a in ALERTS if a[0] == "SNX_PART_FILL"]))
    check("TC-SPH-0306", "a sale that was given up fills in two halves and nobody buys anything back: the bell and the phone say it once for every new shortfall, with the whole number and that it was the app's own sale, "
          "not again and again and not \"probably sold in Kite\"; the same when Zerodha's list shows that sale only minutes later",
          got == [([("SNX_SOLD_TWICE", "100"), ("SNX_SOLD_TWICE", "200")], -200, [(200, "CLOSED", "SL")], []), ([("SNX_SOLD_TWICE", "100")], -100, [(200, "CLOSED", "SL")],
                  ["probably sold by the app's sale that Zerodha does not list yet. At what price is not known: ₹70.00 is counted for them, compare the result with Kite."])], got)

    K, m, e, buy = chain(t0="15:00", t1="15:05")
    buy()
    K.can_cancel, HOW["SELL"] = False, rests(0, 60)
    CLOCK.t = at(D1, "15:11")
    e.tick(CLOCK.t)                                                              # the sale goes out, and the app is closed before it has filled
    was = (sent(), K.account(), closed())
    CLOCK.t += 90
    K.positions()
    left = K.account()
    K.book.clear()
    BT.reset_app_orders()
    HOW["SELL"] = at_once
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e, at(T.D2, "09:05"), at(T.D2, "09:18"))
    old = [a[1] for a in ALERTS if a[0] == "SNX_OLD_SALE"]
    check("TC-SPH-0307", "the app is closed with a sale on its way, which fills after that, and is started the next morning, when Zerodha does not list it any more: the trade is closed without another order, and the "
          "bell says once that the app does not know the price, what it counts and where the right figure is", was == ([("BUY", 200), ("SELL", 200)], 200, [(200, "OPEN", None)]) and left == 0 and sent() == was[0]
          and closed() == [(200, "CLOSED", "TIME")] and len(old) == 1 and "does not know at what price" in old[0] and "₹100.00" in old[0] and rows()[0]["exit_price"] == 100.0, (was, left, old, state()))

    K, m, e, buy = chain()
    K.can_cancel, K.lag = False, 22                                              # Zerodha's positions are 22 seconds behind its orders
    buy()
    goes_on(e, 40, 100.0)

    def in_parts(K, kw):
        o = K.new(kw, 130)
        for s_, u in ((131, 40), (270, 60)):
            EVENTS.append((CLOCK.t + s_, lambda u=u: (K.orders(), K.fill(o, u, 69.0))))
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    HOW["SELL"] = [in_parts, at_once]
    goes_on(e, 600, 70.0)
    got = [(a[0], a[1].split(" units")[0].split()[-1]) for a in ALERTS if "SHORT" in a[1]]
    check("TC-SPH-0308", "a sale that was given up fills 40 and later 60 units after all, and Zerodha's positions are 22 seconds behind: the bell names the right number both times, 40 and then 100, not 40 twice",
          got == [("SNX_SOLD_TWICE", "40"), ("SNX_SOLD_TWICE", "100")] and K.account() == -100, (got, K.account(), state()))

    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [lost(187, 3), at_once]
    goes_on(e, 120, 60.0)                                                        # given up after a minute, sold with a second order, and the app is closed
    first = (K.account(), closed())
    CLOCK.t += 120
    K.positions()
    K.book.clear()
    BT.reset_app_orders()
    HOW["SELL"] = at_once
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    was, K.positions = K.positions, lambda: (_ for _ in ()).throw(RuntimeError("not logged in"))
    run(e, at(T.D2, "09:05"), at(T.D2, "09:12"))                                 # (nobody has logged in to Kite yet)
    K.positions = was
    run(e, at(T.D2, "09:12"), at(T.D2, "09:20"))
    got = [(a[0], a[1].split(": ")[1].split(" had not")[0]) for a in ALERTS if "SHORT" in a[1]]
    check("TC-SPH-0309", "a sale that was given up comes to Zerodha only after the app was closed for the day: the next morning the app says once that the account is short, by how much, and that it was its own sale; also when the login comes only at 09:12",
          first == (0, [(200, "CLOSED", "SL")]) and K.account() == -200 and got == [("SNX_SOLD_TWICE", "the account is SHORT 200 units of it now, a sale that Zerodha")], (first, got, state()))

    K, m, e, buy = chain()
    K.can_cancel = False
    buy()
    HOW["SELL"] = [in_parts, at_once]
    goes_on(e, 200, 70.0)
    was, K.positions = K.positions, lambda: (_ for _ in ()).throw(RuntimeError("positions: 502"))
    goes_on(e, 300, 70.0)
    blind = [a[1] for a in ALERTS if "SHORT" in a[1]]
    K.positions = was
    K.fill(K.new({"tradingsymbol": SYM, "transaction_type": "SELL", "quantity": 0, "price": 70.0}), px=70.0)
    goes_on(e, 60, 70.0)
    check("TC-SPH-0310", "40 units were sold twice and that was said; later 60 more, while Zerodha's positions cannot be read: the app counts them itself and names the whole, 100 units, as what the account may be short",
          len(blind) == 2 and "is SHORT 40 units" in blind[0] and "so 60 units were sold twice. The account may be SHORT 100 units" in blind[1] and K.account() == -100
          and len([a for a in ALERTS if "SHORT" in a[1]]) == 2, (blind, state()))

    print("over the night, and over a restart")
    evening = lambda m: m.open_trade(symbol=SYM, token=TOK[SYM], side="CE", leg="evening", ltp=100.0, sig_ts=at(D1, "15:14"), lot=20)      # noqa: E731
    got = []
    for how in (kill, lambda: CUR["m"].close_by_hand()):
        K, m, e, _ = chain(t0="15:13", t1="15:15")
        evening(m)
        K.book.clear()
        BT.reset_app_orders()
        K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
        run(e, at(T.D2, "09:05"), at(T.D2, "09:15", 5))
        HOW["SELL"] = [refused("MarginException", 422, 400), at_once]
        how()
        while K.account() and CLOCK.t < at(T.D2, "09:18"):
            goes_on(e, 1, 100.0)
        got.append((K.account(), K.fills[-1][0] < at(T.D2, "09:15", 50), [r["exit_reason"] for r in rows()]))
    check("TC-SPH-0312", "KILL, or \"Close this trade\", at 09:15:05 on the trade that was held overnight, and the first sale is refused: it is tried again within seconds, not only at 09:16 when the trade "
          "would have gone anyway", got == [(0, True, ["KILL"]), (0, True, ["MANUAL"])], (got, state()))

    K, m, e, buy = chain()
    buy()
    keep = m._keep_sale
    m._keep_sale = lambda pos: None if pos is None else keep(pos)                # (the app is closed after the row, before its note is taken away)
    kill()
    got = [closed()]
    for t in ("12:10", "12:20"):                                                 # started twice, LIVE each time
        K, m, e, _ = chain(keep=True, t0=t, t1=t)
        RT._MANAGER, RT._ENGINE, flips = m, e, []
        KS._flip_to_paper = lambda sid, f=flips, e=e: f.append(sid) or e.flat.update(trade_execution_mode="PAPER") or True
        goes_on(e, 30, 100.0)
        got.append((flips, m.mode(), T.OR.SphinxOrders._note_file("sale").exists()))
    check("TC-SPH-0313", "a KILL has sold everything and Sphinx is on PAPER; the app is closed before its note of the sale is gone. Set to LIVE again it stays LIVE at the next two starts, and the note is taken away",
          got == [[(200, "CLOSED", "KILL")], ([], "LIVE", False), ([], "LIVE", False)], (got, state()))

    got = []
    for ahead in (0, 120):                                                       # Zerodha's clock is right, or the Mac's is two minutes behind it
        K, m, e, buy = chain()
        HOW["BUY"], K.can_cancel, K.ahead = rests(100, None), False, ahead
        buy()

        def then_the_rest(k, kw):
            o = [o for o in k.book if o["transaction_type"] == "BUY"][0]
            EVENTS.append((CLOCK.t + 1, lambda: k.fill(o, px=100.0)))
            return at_once(k, kw)
        HOW["SELL"] = [then_the_rest, refused("MarginException", 422, 400)]
        goes_on(e, 60, 70.0)                                                     # the first half is sold at its stop, the second fills right then, and its sale is refused
        was = (closed(), dict(e.live.losing))
        HOW["SELL"] = at_once
        K, m, e, _ = chain(keep=True, t0="12:10", t1="12:10")
        goes_on(e, 90, 70.0)
        got.append((was[0], was[1]["break"], K.account(), closed(), e.live.losing["break"]))
    check("TC-SPH-0314", "a buy comes in two halves, the second right after the first was sold at a loss, and the app is closed and started again before the second is sold: the first half's sale is not taken for the "
          "second's, which is sold too, and together they count as one losing trade of the day; also when the Mac's clock is two minutes behind",
          got == [([(100, "CLOSED", "SL"), (100, "OPEN", None)], 1, 0, [(100, "CLOSED", "SL")] * 2, 1)] * 2, (got, state()))

    K, m, e, _ = chain(t0="15:13", t1="15:15")
    HOW["BUY"], K.can_cancel = rests(100, None), False
    evening(m)
    half = m.pos and (m.pos.qty, m.pos.entry_px)
    CLOCK.t += 60                                                                # the app is closed, and the other half fills at 120
    K.fill(K.book[-1], px=110.0)
    was = K.positions
    K.positions = lambda: {"net": [dict(p, average_price=110.0) for p in was()["net"]], "day": []}
    K.book.clear()
    BT.reset_app_orders()
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e, at(T.D2, "09:05"), at(T.D2, "09:15", 50))
    whole = m.pos and (m.pos.qty, m.pos.entry_px)
    run(e, at(T.D2, "09:15", 50), at(T.D2, "09:18"))
    check("TC-SPH-0315", "the first half of an evening buy filled at 100, the other after the app was closed at 120: the next morning Zerodha's average price of 110 is over both, and the trade of 200 units costs 110 in the "
          "app too, not 105", half == (100, 100.0) and whole == (200, 110.0) and K.account() == 0 and rows()[0]["entry_price"] == 110.0 and len(rows()) == 1, (half, whole, state()))

    K, m, e, buy = chain()
    HOW["BUY"] = [lost(20, 3)]
    buy()                                                                        # no answer; the phone is told, and the app is closed in that second
    one = len(pages(m))
    CLOCK.t += 60
    K.orders()
    happens(CLOCK.t)
    K, m, e, _ = chain(keep=True, t0="12:05", t1="12:05")
    goes_on(e, 20, 100.0)
    ends = [d["message"] for _, d in m.notifier.sent if "the order is settled" in d.get("message", "")]
    check("TC-SPH-0316", "a buy has no answer, and the app is closed in the second in which the phone hears that; started again the same day, the phone hears how the order ended", one == 1 and len(ends) == 1
          and "200 of 200 units were bought" in ends[0] and m.pos is not None, (one, m.notifier.sent, state()))

    K, m, e, buy = chain(t0="15:00", t1="15:05")
    buy()
    K.can_cancel, HOW["SELL"] = False, rests(100)
    CLOCK.t = at(D1, "15:11")
    e.tick(CLOCK.t)                                                              # half of the sale has filled at 69 when the app is closed
    K.book.clear()
    BT.reset_app_orders()
    HOW["SELL"] = at_once
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e, at(T.D2, "09:05"), at(T.D2, "09:18"))
    check("TC-SPH-0317", "the app is closed right after the first half of the day's last sale has filled: the next day it knows that price, sells the other half, and does not say that a price is missing",
          K.account() == 0 and closed() == [(200, "CLOSED", "TIME")] and rows()[0]["exit_price"] == 84.5 and "SNX_OLD_SALE" not in codes(), (rows()[0]["exit_price"], state()))

    K, m, e, buy = chain()
    K.can_cancel = False
    buy()
    HOW["SELL"] = [lost(150), rests(0, None)]
    was, met = m._known, []

    def found(orders, opens):
        """The app finds that the given-up sale has filled. Five seconds later the one sent in its place fills too, unless it was taken back."""
        was(orders, opens)
        if not opens and orders[0]["filled_quantity"] and not met:
            met.append(CLOCK.t)
            K.can_cancel = True
            EVENTS.append((CLOCK.t + 5, lambda: [K.fill(o, px=69.0) for o in K.book if o["transaction_type"] == "SELL"]))
    m._known = found
    goes_on(e, 420, 70.0)
    check("TC-SPH-0318", "a given-up sale has filled after all while the one sent in its place is still open: that one is taken back in the same second, not with the app's next try, so the account is not short "
          "when it could have filled five seconds later", len(met) == 1 and K.account() == 0 and closed() == [(200, "CLOSED", "SL")], (met, state()))

    got = []
    for answer in (at_once, lost(0, 0)):                                         # a second trade in the same option; its buy has no answer, and the list shows it and the late sale at the same moment
        K, m, e, buy = chain()
        K.can_cancel = False
        buy()
        HOW["SELL"] = [lost(150), at_once]
        goes_on(e, 100, 70.0)                                                    # given up after a minute and sold with a second order
        goes_on(e, 1, 100.0)
        was, n, until = K.orders, len(K.book), CLOCK.t + 100
        if answer is not at_once:
            K.orders = lambda was=was, n=n, until=until: was()[:n] if CLOCK.t < until else was()
        HOW["BUY"] = [answer]
        buy()
        goes_on(e, 300, 100.0)
        got.append((K.account(), m.pos, m.late, closed(), [a[:2] for a in ALERTS if "SHORT" in a[1] or "twice" in a[1]]))
    check("TC-SPH-0319", "a given-up sale comes after all and sells all units of a later trade in the same option: that trade is closed in the app at once, nothing is sold again and nothing is said of a minus",
          got[0] == (0, None, None, [(200, "CLOSED", "SL"), (200, "CLOSED", "BROKER_FLAT")], []), (got[0], state()))
    check("TC-SPH-0320", "the same while the buy of that later trade has no answer yet: first it is found out what it has bought, then the late sale is counted against it; no false word of a double sale",
          got[1] == (0, None, None, [(200, "CLOSED", "SL"), (200, "CLOSED", "BROKER_FLAT")], []), (got[1], state()))

    K, m, e, _ = chain(t0="15:50", t1="15:51")                                   # after the market the engine rests
    r, _ = kill()
    note, flips = T.OR.SphinxOrders._note_file("kill"), []
    was = (m.mode(), note.exists())
    KS._flip_to_paper = lambda sid: flips.append(sid) or e.flat.update(trade_execution_mode="PAPER") or True
    e.flat.update(trade_execution_mode="LIVE")                                   # the user sets it to LIVE again that evening
    run(e, at(T.D2, "09:05"), at(T.D2, "09:10"))
    got = (was, flips, m.mode())
    m.kill_pressed()
    KS._flip_to_paper = lambda sid: False
    KS.now_flat("SNX_V1")
    one = (note.exists(), m.killed is None)
    KS._flip_to_paper = lambda sid: True
    KS.now_flat("SNX_V1")
    check("TC-SPH-0321", "KILL after the market, and Sphinx is set to LIVE again that evening: the next morning it is still LIVE. The app's note of a KILL goes only when the switch to PAPER has worked",
          got == (("PAPER", False), [], "LIVE") and one == (True, False) and (note.exists(), m.killed) == (False, None), (r, got, one, note.exists(), m.killed))

    print("KILL, and the app is closed in the middle of it")
    got = []
    for what in ("a trade", "a buy without an answer"):                          # KILL has written its note, and the app is closed in that second
        K, m, e, buy = chain()
        if what != "a trade":
            HOW["BUY"] = [lost(40, 1)]
        buy()
        m.kill_pressed()
        CLOCK.t += 25
        t = naive_ist(int(CLOCK.t) + 60).strftime("%H:%M")
        K, m, e, _ = chain(keep=True, t0=t, t1=t)
        RT._MANAGER, RT._ENGINE, flips = m, e, []
        KS._flip_to_paper = lambda sid, f=flips, e=e: f.append(sid) or e.flat.update(trade_execution_mode="PAPER") or True
        goes_on(e, 120, 100.0)
        one = (K.account(), closed(), flips[:], m.mode(), T.OR.SphinxOrders._note_file("kill").exists())
        e.flat.update(trade_execution_mode="LIVE")                               # the user, later
        goes_on(e, 120, 100.0)
        got.append((one, m.mode(), len(flips)))
    check("TC-SPH-0322", "KILL, and the app is closed within a second, with a trade open or with a buy that has no answer yet: after the start what is held, or what that order still brings, is sold at once, Sphinx goes to "
          "PAPER, and when the user sets it to LIVE again later it stays there", got == [((0, [(200, "CLOSED", "KILL")], ["SNX_V1"], "PAPER", False), "LIVE", 1)] * 2, (got, state()))

    # ── SETTINGS_KEPT_20270102 BEGIN ── (TD-455, DEF-466) KILL's own reading and its switch, on the settings this engine goes by; `blind`: they cannot be read
    print("KILL, and the settings cannot be read")
    from app.engine.snx_v1.sphinx_manager import SphinxManager
    blind, later, note = [False], [], T.OR.SphinxOrders._note_file("kill")
    chain()
    kill()                                                                       # (its stand-ins for the clock, the book and the alerts)
    KS._mode, KS._flip_to_paper, KS._spawn = REAL_MODE, REAL_FLIP, later.append
    KS.load_strategy_config_ex = lambda sid: (dict(core.FLAT_DEFAULTS), True) if blind[0] else (dict(CUR["e"].flat if sid == "SNX_V1" else {}), False)
    KS.last_mode, KS.save_strategy_config = lambda sid: "LIVE" if sid == "SNX_V1" else "", lambda sid, cfg: CUR["e"].flat.update(cfg)

    def app(**k):
        """chain(), and the manager reads its settings the same way."""
        K, m, e, buy = chain(**k)
        m.read = lambda: (dict(core.FLAT_DEFAULTS), True) if blind[0] else SphinxManager.read(m)
        m.read()
        RT._MANAGER, RT._ENGINE = m, e
        KS.register_adapter("SNX_V1", m.kill_adapter)
        KC._ex = lambda sid: m.executor._router(m.executor.broker)
        KS._HOLD.clear()
        return K, m, e, buy
    K, m, e, buy = app()
    buy()
    goes_on(e, 2, 100.0)
    mine, blind[0] = dict(e.flat), True
    r = KS.kill("SNX_V1")
    one = (r["ok"], r["closed"], r["mode_flipped"], r.get("mode_waits"), K.account(), m.killed is not None, note.exists(), e.flat == mine, len(later))
    b2 = buy()
    goes_on(e, 120, 100.0)
    blind[0] = False                                                             # readable again, LIVE with the user's lots, and a signal comes before the app has looked
    b3 = buy()
    ON.kill_begins("SNX_V1", True), ON.kill_ends("SNX_V1")
    gate = ON.open_refused("SNX_V1", None, lambda: True)
    check("TC-KEPT-0030", "a real Sphinx trade is closed while the settings cannot be read: sold once, nothing is saved, Sphinx keeps the KILL in mind; no buy at the next signals, not even in the seconds in which they can be read again "
          "and still say LIVE", one == (True, 1, False, True, 0, True, True, True, 1) and b2 is None and b3 is None and "not on PAPER yet" in str(gate) and sent() == [("BUY", 200), ("SELL", 200)], (r, one, b2, b3, gate, state()))
    blind[0] = True
    K, m, e, _ = app(keep=True, t0="12:10", t1="12:10")                          # the app is closed and started again
    KS.take_up()
    goes_on(e, 60, 100.0)
    _, blind[0] = m.read(), False
    b4 = m.open_trade(symbol=SYM2, token=TOK[SYM2], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)
    was = (b4, m.killed is not None, e.flat["trade_execution_mode"], K.account())
    later.pop()()
    got = (e.flat["trade_execution_mode"], {k for k in e.flat if e.flat[k] != mine.get(k)}, m.killed, note.exists(), KS._HOLD, KS._hold_note("SNX_V1").exists())
    check("TC-KEPT-0031", "the app is started again meanwhile: no buy either; then Sphinx goes to PAPER with the user's own settings, and both notes of the KILL are gone", was == (None, True, "LIVE", 0)
          and got == ("PAPER", {"trade_execution_mode"}, None, False, {}, False) and sent() == [("BUY", 200), ("SELL", 200)], (was, got, state()))
    ON._reset_for_tests()
    e.flat.update(trade_execution_mode="LIVE")                                   # the user, later
    b5 = m.open_trade(symbol=SYM2, token=TOK[SYM2], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)
    check("TC-KEPT-0032", "the user sets it to LIVE again after that: it buys as before", b5 is not None and sent()[2:] == [("BUY", 200)], (b5, state()))
    # ── SETTINGS_KEPT_20270102 END ──

    print("units that a given-up sale has sold")

    def unlisted(units, px, after):
        """No answer; `units` of it fill at once, and Zerodha's list shows the order only `after` seconds later."""
        def go(K, kw):
            o = K.new(kw, after)
            K.fill(o, units, px)
            CLOCK.t += 10
            raise ZE.requests.exceptions.ReadTimeout("read timed out")
        return go
    K, m, e, buy = chain()
    buy()
    HOW["SELL"] = [unlisted(200, 69.0, 400), at_once]
    goes_on(e, 70, 70.0)
    goes_on(e, 500, 100.0)                                                       # the price is back at 100 when the app finds nothing left
    r, flat = rows()[0], [a[1] for a in ALERTS if a[0] == "BROKER_FLAT"]
    check("TC-SPH-0323", "the sale at the stop fills at once, but no answer comes and Zerodha lists it only minutes later: the trade is booked at the price that sale was sent for, not at the price of the moment, as a stop, and the "
          "alert says that it was the app's own sale", K.account() == 0 and len(flat) == 1 and "the app's own sale" in flat[0] and r["exit_reason"] == "SL" and 69.0 <= r["exit_price"] <= 70.0
          and not [a for a in ALERTS if "twice" in a[1]], (r["exit_price"], r["exit_reason"], ALERTS))

    K, m, e, buy = chain()
    K.can_cancel = False
    buy()
    HOW["SELL"] = [lost(None), unlisted(100, 95.0, 300), at_once]                # the first never arrives; the second sells half and is not listed for five minutes
    goes_on(e, 75, 70.0)
    goes_on(e, 600, 96.0)
    r = rows()[0]
    check("TC-SPH-0324", "two sales in a row were given up: the first never came, the second sold half, and Zerodha lists it much later. The missing half counts as sold by the second, at its price, and nothing is said of units "
          "sold twice", K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and 95.0 <= r["exit_price"] <= 96.0 and not [a for a in ALERTS if "twice" in a[1] or "SHORT" in a[1]], (r["exit_price"], state()))

    K, m, e, buy = chain()
    buy()

    def dead(K, kw):
        """No answer; it is refused at Zerodha in that second, and the list shows it only three minutes later."""
        o = K.new(kw, 200)
        o["status"] = "REJECTED"
        CLOCK.t += 10
        raise ZE.requests.exceptions.ReadTimeout("read timed out")

    def slow_half(K, kw):
        """No answer; it sells half after 100 seconds, when the second one is out already, and is listed after seven minutes."""
        o = K.new(kw, 420)
        EVENTS.append((CLOCK.t + 100, lambda: K.fill(o, 100, 95.0)))
        CLOCK.t += 10
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    HOW["SELL"] = [slow_half, dead, at_once]
    goes_on(e, 75, 70.0)
    goes_on(e, 260, 96.0)
    first = [x[:2] for x in closed()]
    buy()                                                                        # the same option once more, before the first sale is listed
    goes_on(e, 400, 100.0)
    check("TC-SPH-0343", "two sales in a row were given up: the first sold half and is listed late, the second was refused and is listed first. The missing half is then counted as the first one's: when that one is listed, "
          "nothing is taken off a new trade in the same option, and nothing is said of units sold twice", first == [(200, "CLOSED")] and K.account() == 200 and m.pos is not None and (m.pos.qty, m.pos.sold_units) == (200, 0)
          and not m.lost and not [a for a in ALERTS if "twice" in a[1] or "SHORT" in a[1]], (first, state(), m.lost, ALERTS))

    K, m, e, buy = chain()
    K.can_cancel = False
    buy()

    def halves(K, kw):
        """No answer, given up after a minute; it comes with half of it filled at 70, and the other half fills a minute later at 50."""
        o = K.new(kw, 120)
        CLOCK.t += 10
        EVENTS.append((CLOCK.t + 121, lambda: (K.orders(), K.fill(o, 100, 70.0))))
        EVENTS.append((CLOCK.t + 190, lambda: (K.fill(o, px=50.0), o.update(average_price=60.0), setattr(K, "can_cancel", True))))
        raise ZE.requests.exceptions.ReadTimeout("read timed out")
    HOW["SELL"] = [halves, rests(0, None)]
    goes_on(e, 400, 70.0)
    r = rows()[0]
    check("TC-SPH-0325", "a given-up sale comes after all and fills in two halves, at 70 and at 50: the trade ends at 60, not at 65", K.account() == 0 and closed() == [(200, "CLOSED", "SL")] and r["exit_price"] == 60.0,
          (r["exit_price"], state()))

    K, m, e, buy = chain()
    K.can_cancel = False
    buy()
    HOW["SELL"] = [lost(150, 1), at_once]                                        # given up after a minute, and it comes after all: 200 units are sold twice
    goes_on(e, 120, 70.0)
    early = None
    m._watch_minus = lambda *a, **k: (_ for _ in ()).throw(SystemExit)           # the app has just seen that and written it down, and is closed before it can say so
    try:
        goes_on(e, 90, 70.0)
    except SystemExit:
        early = [a[1] for a in ALERTS if "SHORT" in a[1]]
    K, m, e, _ = chain(keep=True, t0="12:08", t1="12:08")
    goes_on(e, 60, 70.0)
    say = [a for a in ALERTS if "SHORT 200 units" in a[1]]
    check("TC-SPH-0333", "a sale came twice, and the app was closed in the second in which it saw that: after the start it looks at the account of every option that was sold today, and says that it is short", K.account() == -200
          and early == [] and len(say) == 1 and say[0][2] == "critical" and "sold in Kite as well" not in say[0][1] and [p for p in pages(m) if "SHORT 200 units" in p], (early, say, state()))

    def late_half(K, kw):
        """No answer; it comes after two minutes and sells 120 of 200 in that second. The rest is taken back."""
        o = K.new(kw, 120)
        CLOCK.t += 10
        EVENTS.append((CLOCK.t + 121, lambda: (K.orders(), K.fill(o, 120, 70.0))))
        raise ZE.requests.exceptions.ReadTimeout("read timed out")

    mark = []

    def works_on(K, kw, after=240):
        """Taken; 120 of 200 fill four minutes later, and Zerodha carries no cancel out."""
        o = K.new(kw)
        o["stays"] = True
        EVENTS.append((CLOCK.t + after, lambda: (K.fill(o, 120, 70.0), mark.append(len(ALERTS)))))
        if after in (115, 200):                                                  # (… until two minutes later)
            EVENTS.append((CLOCK.t + after + 130, lambda: o.pop("stays")))
        return Answer(200, {"order_id": o["order_id"]})
    got = []
    for after in (100, 115, 150, 175, 200, 240, 275):                            # (seen first in the account or first at the order: whichever the app asks for next)
        K, m, e, buy = chain(t0="15:00", t1="15:05")
        buy()
        HOW["SELL"] = [late_half, lambda K, kw: works_on(K, kw, after)]
        seen, was = [], m._drive
        m._drive = lambda oid, sym, side, back=False: (seen.append((K.account(), back)), was(oid, sym, side, back))[1]
        goes_on(e, 480, 70.0)
        run(e, int(CLOCK.t), at(D1, "15:45"))
        a = [x for x in ALERTS if "SHORT" in x[1] or "sold twice" in x[1]]
        late, back = {x[0] for x in ALERTS[mark[-1]:]}, [b for u, b in seen if u < 0][1:]
        got.append((K.account(), len(a), a and "SHORT 40 units" in a[0][1] and "Zerodha had not shown" in a[0][1], "SNX_SECOND_SALE" in late, sorted(late & {"SNX_SALE_OUT", "SNX_UNSOLD"}), bool(back) and all(back)))
    check("TC-SPH-0340", "two sales of the app overlap and sell 240 of 200 units, and the second one still works: within a minute the bell says that the account is short 40 and that a sale of the app did it, not somebody in "
          "Kite, once and not again when that sale is over. It says that a second sale is still open and has to be taken back, and never that a sale is not confirmed, or that so many units could not be sold", got == [(-40, 1, True, True, [], True)] * 7, got)

    K, m, e, buy = chain(t0="15:00", t1="15:05")
    buy()
    HOW["SELL"] = [late_half, works_on]
    goes_on(e, 250, 70.0)
    CLOCK.t += 120                                                               # the app is closed; the second one sells its 120 units
    happens(CLOCK.t)
    K, m, e, _ = chain(keep=True, t0="15:16", t1="15:16")
    b = [K.account()]
    goes_on(e, 90, 70.0)
    a = [x for x in ALERTS if "SHORT" in x[1]]
    check("TC-SPH-0341", "… the same when the app is closed at that moment: after the start it says at once that the account is short 40, and that a sale of the app did it", b == [-40] and len(a) == 1
          and "SHORT 40 units" in a[0][1] and "Zerodha had not shown" in a[0][1], (b, a, codes()))

    K, m, e, buy = chain(t0="15:00", t1="15:05")
    buy()
    HOW["SELL"] = [late_half, works_on]
    goes_on(e, 250, 70.0)
    CLOCK.t += 120
    happens(CLOCK.t)
    K.positions()
    K.book.clear()                                                               # the next day: Zerodha's list begins anew
    BT.reset_app_orders()
    K, m, e, _ = chain(keep=True, t0="15:50", t1="15:51")
    run(e, at(T.D2, "09:05"), at(T.D2, "09:20"))
    a = [x for x in ALERTS if "SHORT" in x[1]]
    check("TC-SPH-0342", "… and the next morning, when the app was closed for the night: the trade ends with its 200 units, and the bell says that the account is short 40 by a sale of the app", K.account() == -40
          and [x[:2] for x in closed()] == [(200, "CLOSED")] and len(a) == 1 and "SHORT 40 units" in a[0][1] and "Zerodha had not shown" in a[0][1], (K.account(), closed(), a, codes()))

    print("the app's own notes")
    K, m, e, buy = chain()
    f = T.OR.SphinxOrders._note_file("sale")
    got = []
    for bad in ({"lost": [{"symbol": SYM, "units": 200}]}, {"lost": [{"symbol": SYM, "units": "many", "sent": 1}]}, {"symbol": SYM, "sig_ts": 1, "sale": {"units": 200}}):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(bad))
        K, m, e, _ = chain(keep=True)
        got.append((e.ready, codes(), f.exists(), f.with_suffix(".bad").exists()))
        f.with_suffix(".bad").unlink(missing_ok=True)
    check("TC-SPH-0326", "a note about a sale that was damaged on the disk is set aside and said once, and the day runs", got == [(True, ["SNX_NOTE_BAD"], False, True)] * 3, got)

    K, m, e, buy = chain()
    was, T.OR.SphinxOrders._note_file = T.OR.SphinxOrders._note_file, staticmethod(lambda what="buy": T.TMP / "not" / "there" / what)
    replace, T.OR.os.replace = T.OR.os.replace, lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    try:
        buy()
        goes_on(e, 30, 70.0)
    finally:
        T.OR.SphinxOrders._note_file, T.OR.os.replace = staticmethod(was), replace
    say = [a for a in ALERTS if "cannot write down" in a[1]]
    check("TC-SPH-0327", "the disk is full and the app cannot write its note of a real order: it says so once, in the bell and on the phone, and the trade goes on and is sold at its stop", len(say) == 1 and say[0][2] == "critical"
          and "No space left" in say[0][1] and [p for p in pages(m) if "cannot write down" in p and "No space left" not in p] and K.account() == 0 and closed() == [(200, "CLOSED", "SL")], (say, pages(m), state()))

    K, m, e, buy = chain()
    K.fills.append((CLOCK.t, SYM, -200))                                         # sold once too often, or by hand
    a = buy()
    check("TC-SPH-0328", "the account is short of the option that is to be bought: no order is sent, for it would only close the minus while the app watches units that are not there; the bell and the phone say what to do",
          a is None and m.pos is None and CUR["sent"] == [] and codes() == ["NO_NEW_TRADES"] and "SHORT 200 units" in ALERTS[0][1] and "buy them back" in pages(m)[0], (ALERTS, pages(m), state()))

    print("the words")
    got = []
    for what, mode in (("BUY", "LIVE"), ("BUY", "PAPER"), ("SELL", "LIVE")):
        K, m, e, buy = chain()
        K.can_cancel = False
        HOW[what] = lost(400, 1)
        buy()
        e.flat.update(trade_execution_mode=mode)
        ALERTS.clear()
        r, _ = kill()
        bell = [a[1] for a in ALERTS if a[0] == "KILL_SWITCH"][-1]
        got.append((bell, PHONE[-1], r["remaining"], r.get("mode"), any(x.startswith("watching: ") for x in r["detail"])))
    ok = [all(x.startswith(f"SNX_V1: KILL waits for the {k} of {SYM}: Zerodha has not said yet how it ended.") and "You need not press KILL again" in x and "INCOMPLETE" not in x and "position(s) still open" not in x
              and ("goes to PAPER" in x) == (mode == "LIVE") for x in got[i][:2]) and got[i][2:] == (1, mode, mode == "LIVE")
          for i, (k, mode) in enumerate((("buy order", "LIVE"), ("buy order", "PAPER"), ("sale", "LIVE")))]
    ends = []
    for press in (False, True):                                                  # an order that never came, once with a KILL in between
        K, m, e, buy = chain()
        HOW["BUY"] = lost(None)
        buy()
        if press:
            kill()
        goes_on(e, 420, 100.0)
        ends += [a[1] for a in ALERTS if a[0] == "SNX_ORDER_SETTLED"]
    check("TC-SPH-0329", "KILL while one order has no end, a buy or a sale: the bell, the phone and the report say which one it waits for, that the app does the rest by itself and that nobody has to press KILL again; "
          "that Sphinx goes to PAPER is only said when it is on LIVE, and that it buys again at the next signal only without a KILL", ["buys again" in x for x in ends] == [True, False] and ok == [True] * 3 and "No trade is open." in got[0][0] and "Do not sell it in Kite" in got[2][0], (got, ends))

    K, m, e, buy = chain()
    HOW["BUY"], HOW["SELL"] = [lost(20, 1)], [refused("MarginException", 422, 400), lost(150)]
    buy()
    goes_on(e, 30, 100.0)
    goes_on(e, 40, 70.0)
    raw = [a[1] for a in ALERTS if a[0] in ("FILL_TIMEOUT", "SNX_EXIT_STUCK", "SNX_SALE_OUT")]
    bad = [p for p in pages(m) if any(x in p for x in ("Error", "Exception", "relay", "status", "None", "26122800"))]
    check("TC-SPH-0330", "what the phone gets is plain words, without Python errors, the relay's name, order numbers and status words; the log and the bell keep them behind the sentence", len(raw) == 3 and len(pages(m)) >= 3 and not bad
          and all("(" in x and ("Error" in x or "Exception" in x) for x in raw), (raw, pages(m)))

    K, m, e, buy = chain(t0="15:00", t1="15:05")
    from app.jobs.snx_live_eod import snx_live_eod_job
    buy()
    HOW["SELL"] = refused("MarginException", 422, 400)
    goes_on(e, 0, 100.0)
    run(e, int(CLOCK.t), at(D1, "15:23"))
    RT._MANAGER, RT._ENGINE = m, e
    snx_live_eod_job()
    a = [x[1] for x in ALERTS if "the 15:23 check" in x[1]]
    m.pos.leaving = None                                                         # and when the engine really has not tried
    snx_live_eod_job()
    b = [x[1] for x in ALERTS if "the 15:23 check" in x[1]][len(a):]
    check("TC-SPH-0331", "Zerodha refuses every sale from 15:11 on: the 15:23 check says that it is not sold and that the engine tries again, but not that the engine's own sale did not run; that stands there only when it is so",
          len(a) == 1 and "could NOT sell it yet, the engine tries again" in a[0] and "did not run" not in a[0] and len(b) == 1 and "did not run" in b[0], (a, b))

    print("the shared parts of the app")
    ZE._start_bg = lambda fn, name: None                   # (the other strategies' own watch over a late order)
    got = {}
    for follow in (False, True):
        K, m, e, buy = chain()
        HOW["relay-1"], tag = lost(None), IG.new_order_tag()
        try:
            with IG.order_tag(tag, follow=follow):
                out = m.executor.place_buy(SYM, TOK[SYM], 200)[0]
        except Exception as x:
            out = (type(x).__name__, x.unclear)
        got[follow] = ([h for h, *_ in CUR["sent"]], out, IG.followed(tag))
    check("TC-SPH-0284", "the order way of the other strategies is as it was: a lost answer goes on through the next relay; only an order that its sender follows is sent once and comes back as not clear",
          got == {False: (["relay-1", "relay-2"], "26122800001", False), True: (["relay-1"], ("RelayUnavailableError", True), False)}, got)

    got = {}
    for sid in ("BB_V1", "SNX_V1"):                                              # 100 of 200 are filled, the entry order has not ended, and KILL sends a sale of 100
        ON._reset_for_tests()
        ON.kill_begins(sid, True)
        n = [ON.Note(sid, True, "BUY", SYM, 200), ON.Note(sid, False, "SELL", SYM, 100), ON.Note(sid, False, "SELL", SYM, 200)]
        ON._NOTES[sid] = n
        n[0].filled = 100
        ON._NOTES[sid] = n[:2]
        one = ON.close_refused(n[1])
        ON._NOTES[sid] = [n[0], n[2]]
        got[sid] = (one, ON.close_refused(n[2]))
    ON._reset_for_tests()
    no = "its entry order has not ended yet"
    check("TC-SPH-0332", "KILL sells the filled part of an entry order that has not ended only for Sphinx, which goes on following that order; for the other strategies the sale waits for the end, as before", got == {"BB_V1": (no, no), "SNX_V1": (None, no)}, got)

    print(f"\n{'FAILED: ' + ', '.join(T.FAILS) if T.FAILS else 'all passed'}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
