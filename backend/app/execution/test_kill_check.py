# backend/app/execution/test_kill_check.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-339, DEF-265, DEF-266) KILL and the strategy's own orders at the broker: the notes
# (order_notes.py) and the looks before and after (kill_check.py), on the REAL order facade. The broker, the trade book
# and the clock are fakes: a wait of 45 seconds takes no time here, and every order of events is exact.
#   TC-ACCG-0218…0226  what is written down, and which orders are not sent next to a KILL
#   TC-ACCG-0227…0236  before the strategy closes: what KILL waits for, what it cancels, how long at most
#   TC-ACCG-0237…0249  after it closed: what is named, what is cleaned up, what is left alone
#   TC-ACCG-0250…0253  after a restart; the day file; the broker's raw list; every strategy has its place
#   TC-ACCG-0266…0268  a stop order with a position behind it stays; another strategy that is closing too; which legs are named
#   TC-ACCG-0278…0281  an earlier trade of the day on the same contract counts no more; no new entry while a KILL that
#                      did not get flat is watching; the morning after
#   TC-ACCG-0285…0293  a closing order that rests, its own or its stop's; a stop that fired; the numbers of its stops after a restart
# Run:  python3 scripts/run_suites.py backend/app/execution/test_kill_check.py
import itertools
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.event_bus import audit_logger as AL                          # noqa: E402
from app.execution import broker_truth as BT                          # noqa: E402
from app.execution import kill_check as KC                            # noqa: E402
from app.execution import kill_switch as KS                           # noqa: E402
from app.execution import order_notes as ON                           # noqa: E402
from app.execution import strategy_executor as SE                     # noqa: E402

AL.write_audit_log = lambda m: None
FAILS, NOW, BR, LEGS, MODE, OWN_LOTS = [], [1000.0], [None], [], {}, {}
TMP = Path(tempfile.mkdtemp(prefix="killcheck_"))
PE, CE, LOT = "N24000PE", "N24000CE", 65
IDS = itertools.count(1)


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:600]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def pause(s):
    """Time goes on, and what is planned at the broker happens."""
    end = NOW[0] + s
    while True:
        due = sorted((p for p in BR[0].plan if p[0] <= end), key=lambda p: p[0])[:1]
        if not due:
            break
        BR[0].plan.remove(due[0])
        NOW[0] = max(NOW[0], due[0][0])
        due[0][1]()
    NOW[0] = end


KC._clock = ON._clock = lambda: NOW[0]
KC._sleep = pause
KC._ex = lambda sid: BR[0]
KC._legs = lambda *sids: None if LEGS is None else [x for x in LEGS if x[1] in sids]
KC._own_lots = lambda: dict(OWN_LOTS)
BT._db_sids = lambda: list(KS.KILL_STRATEGIES)
BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
SE._is_live = lambda sid: MODE.get(sid) == "LIVE"


class Broker:
    """One account at the broker. late: how many seconds its list of positions is behind the fills."""

    def __init__(self):
        self.orders, self.gtts, self.fills, self.plan, self.calls = {}, {}, [], [], []
        self.can_cancel, self.can_delete, self.late, self.unread, self.carried = True, True, 0.0, set(), {}

    def at(self, dt, fn): self.plan.append((NOW[0] + dt, fn))

    def new(self, side, sym, qty, oid=None):
        oid = oid or f"O{next(IDS)}"
        self.orders[oid] = {"order_id": oid, "tradingsymbol": sym, "transaction_type": side, "quantity": qty, "status": "OPEN", "filled_quantity": 0}
        return oid

    def fill(self, oid, n=None):
        o = self.orders[oid]
        if o["status"] == "OPEN":
            n = min(n or LOT * 100, o["quantity"] - o["filled_quantity"])
            o["filled_quantity"] += n
            o["status"] = "COMPLETE" if o["filled_quantity"] == o["quantity"] else "OPEN"
            self.fills.append((NOW[0], o["tradingsymbol"], o["transaction_type"], n))

    def _say(self, name):
        self.calls.append(name)
        if name in self.unread:
            raise RuntimeError(f"{name}: 502")

    def place_buy(self, symbol, token, qty): self._say("place"); return self.new("BUY", symbol, qty), 0.0, qty
    def place_sell_entry(self, symbol, token, qty): self._say("place"); return self.new("SELL", symbol, qty), 0.0, qty
    def place_market_sell(self, symbol, qty): self._say("place"); return self.new("SELL", symbol, qty)
    def place_buy_exit(self, symbol, qty, reason=""): self._say("place"); return self.new("BUY", symbol, qty)

    def place_gtt_sl_only_long(self, symbol, qty, sl_price):
        gid = str(900000 + next(IDS))
        self.gtts[gid] = {"id": int(gid), "status": "active", "condition": {"tradingsymbol": symbol, "exchange": "NFO"},
                          "orders": [{"transaction_type": "SELL", "quantity": qty, "result": None}]}
        return gid

    def cancel_order(self, oid, symbol=""):
        self._say(f"cancel {oid}")
        if not self.can_cancel:
            raise RuntimeError("Order cannot be cancelled now (503)")
        if self.orders[oid]["status"] == "OPEN":
            self.orders[oid]["status"] = "CANCELLED"

    def cancel_gtt_verified(self, gid, retries=2):
        self._say(f"delete {gid}")
        if self.can_delete:
            self.gtts[gid]["status"] = "deleted"
        return self.can_delete

    def get_order_fill(self, oid):
        o = self.orders[oid]
        return {"found": True, "status": o["status"], "avg_price": 100.0, "filled_qty": o["filled_quantity"]}

    def get_orders(self): self._say("orders"); return [dict(o) for o in self.orders.values()]
    def get_gtts_or_none(self): self._say("gtts"); return [g for g in self.gtts.values() if g["status"] != "deleted"]
    def get_open_positions_or_none(self): return [r for r in self.get_positions_raw_or_none()["net"] if r["quantity"]]

    def get_positions_raw_or_none(self):
        self._say("positions")
        day = {s: [0, 0] for s in self.carried}
        for t, sym, side, n in self.fills:
            if t <= NOW[0] - self.late:
                day.setdefault(sym, [0, 0])[side == "SELL"] += n
        return {"net": [{"tradingsymbol": s, "exchange": "NFO", "quantity": self.carried.get(s, 0) + b - x, "day_buy_quantity": b, "day_sell_quantity": x}
                        for s, (b, x) in day.items()], "day": []}

    def did(self, what): return [c for c in self.calls if c.startswith(what)]


def fresh(**modes):
    NOW[0] += 100000
    BR[0] = Broker()
    LEGS.clear(), OWN_LOTS.clear(), MODE.clear(), MODE.update(modes)
    ON._reset_for_tests(), KC._reset_for_tests(), BT.reset_app_orders(), BT.LEDGER.clear()
    return BR[0]


def facade(sid):
    return SE.StrategyExecutor(sid, build=lambda b: BR[0], resolve=lambda: "ZERODHA", is_open=lambda: 0,
                               pin_path=Path(tempfile.mkdtemp(dir=TMP)) / "pin.json")


def elsewhere(fn, *a):
    """In a thread of the strategy's own. → what it returned, or the text of its error."""
    box = []

    def go():
        try:
            box.append(fn(*a))
        except RuntimeError as e:
            box.append(str(e))
    t = threading.Thread(target=go)
    t.start(), t.join()
    return box[0]


def bought(ex, sym=PE, qty=2 * LOT):
    """A trade of a one-leg strategy: bought by its own thread, filled, seen by it, in the book, a stop behind it."""
    oid = elsewhere(ex.place_buy, sym, 1, qty)[0]
    BR[0].fill(oid)
    elsewhere(ex.get_order_fill, oid)
    LEGS.append((sym, ex._sid, qty))
    gid = elsewhere(ex.place_gtt_sl_only_long, sym, qty, 80.0)
    pause(200)
    return oid, gid


def fires(gid, sym=PE, qty=2 * LOT):
    """The stop order (GTT) fires at the broker, and its sale fills. That sale is no order of the app."""
    oid = BR[0].new("SELL", sym, qty)
    BR[0].gtts[gid].update(status="triggered", orders=[{"result": {"order_result": {"order_id": oid}}}])
    BR[0].fill(oid)


def rests(gid, filled=0, sym=PE, qty=2 * LOT):
    """It fires, and the price is gone: the order it sent waits at the broker (filled: so much of it is done)."""
    oid = BR[0].new("SELL", sym, qty)
    BR[0].gtts[gid].update(status="triggered", orders=[{"result": {"order_result": {"order_id": oid}}}])
    if filled:
        BR[0].fill(oid, filled)
    return oid


def reprices(br):
    """This broker can give a waiting order a new price, and it fills there."""
    br.fresh_sell_exit_limit = br.fresh_buy_exit_limit = lambda s: (99.0, 100.0)
    br.modify_order = lambda oid, price, symbol="": (br._say(f"modify {oid}"), br.fill(oid), oid)[2]


def closes(ex, qty=130, sym=PE):
    """KILL's own closing order. → its number, or why it was not sent."""
    try:
        return ex.place_market_sell(sym, qty)
    except SE.CloseRefused as e:
        return str(e)


def net(sym=PE):
    return sum(n if side == "BUY" else -n for _, s, side, n in BR[0].fills if s == sym)


# ── what is written down, and which orders are not sent ────────────────────
def t_notes():
    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    seen = []
    real, br.place_buy = br.place_buy, lambda *a, **k: (seen.append([(n.text(), n.oid) for n in ON.today("ORB_V1")]), real(*a, **k))[1]
    a = ex.place_buy(PE, 1, 130)[0]
    b = ex.place_buy(CE, 1, 65)[0]
    c = ex.place_buy(symbol=CE, token=1, qty=65)[0]
    check("TC-ACCG-0218 an order is written down before it is sent, with side, quantity and contract", seen[0] == [("BUY 130 N24000PE", None)], seen[:1])
    br.fill(a)
    br.fill(c, 20)
    br.orders[c]["status"] = "CANCELLED"
    for oid in (a, b, c):
        ex.get_order_fill(oid)
    got = [(n.status, n.filled) for n in ON.today("ORB_V1")]
    check("TC-ACCG-0218b how it ended is what the broker says: filled, still waiting, cancelled with a part filled",
          got == [("COMPLETE", 130), (None, 0), ("DEAD", 20)], got)
    br.unread = {"place"}
    elsewhere(ex.place_buy, PE, 1, 65)
    br.unread = set()
    br.place_market_sell = lambda *a, **k: None
    ex.place_market_sell(PE, 65)
    got = [(n.side, n.status) for n in ON.today("ORB_V1")][3:]
    check("TC-ACCG-0218c a call that raised, or came back without an order number, sent nothing", got == [("BUY", "DEAD"), ("SELL", "DEAD")], got)
    ON._wall, real = lambda: time.time() + 86400, ON._wall
    got = ON.today("ORB_V1"), KC.entry_running("ORB_V1")
    ON._wall = real
    check("TC-ACCG-0218d an order lives one day: tomorrow it is nobody's any more", got == ([], False), got)


def t_no_kill():
    """Without a KILL the facade refuses nothing that it did not refuse before."""
    for sid in ("ORB_V1", "TMA_V2"):
        br = fresh(**{sid: "LIVE"})
        ex = facade(sid)
        ex.place_buy(PE, 1, 65)
        out = [elsewhere(ex.place_market_sell, PE, 65) for _ in range(3)] + [ex.place_market_sell(PE, 650), ex.place_buy_exit(CE, 65, "x"), ex.place_buy(CE, 1, 65)[0]]
        check(f"TC-ACCG-0219 {sid}, no KILL: every order goes out, also a second exit or one for more than was bought", all(o in br.orders for o in out), out)


def t_no_new_trade():
    br = fresh(ORB_V1="LIVE", EMC_V1="LIVE")
    ex, other = facade("ORB_V1"), facade("EMC_V1")
    KC.before("ORB_V1")
    a, b = elsewhere(ex.place_buy, PE, 1, 65), elsewhere(ex.place_sell_entry, CE, 1, 65)
    c = elsewhere(other.place_buy, PE, 1, 65)
    check("TC-ACCG-0220 while a KILL runs its strategy opens nothing, and the reason is named", "KILL is closing" in a and "KILL is closing" in b and "BUY" not in
          [o["transaction_type"] for i, o in br.orders.items() if i != c[0]], (a, b))
    check("TC-ACCG-0220b another strategy goes on", c[0] in br.orders, c)
    MODE["ORB_V1"] = "PAPER"
    KC.ended("ORB_V1")
    late = elsewhere(ex.place_buy, PE, 1, 65)
    MODE["ORB_V1"] = "LIVE"
    again = elsewhere(ex.place_buy, PE, 1, 65)
    check("TC-ACCG-0222 after it, a signal that is still on its way is refused; switched to LIVE again, it trades at once",
          "KILL has just closed" in late and again[0] in br.orders, (late, again))
    MODE["ORB_V1"] = "PAPER"
    pause(121)
    late = elsewhere(ex.place_buy, PE, 1, 65)
    check("TC-ACCG-0222b two minutes later the KILL is history", late[0] in br.orders, late)

    br = fresh(TMA_V2="LIVE")
    ex = facade("TMA_V2")
    BT.LEDGER.reserve("TMA_V2", {CE: -65, PE: 65})
    first = elsewhere(ex.place_buy, PE, 1, 65)
    ON.kill_begins("TMA_V2", False)
    second = elsewhere(ex.place_sell_entry, CE, 1, 65)
    check("TC-ACCG-0221 an entry of two legs that began before KILL gets its second leg: half an entry would be worse",
          first[0] in br.orders and second[0] in br.orders, second)
    BT.LEDGER.release("TMA_V2")
    BT.LEDGER._reserved_at["TMA_V2"] = time.time() + 5
    BT.LEDGER.reserve("TMA_V2", {CE: -65})
    BT.LEDGER._reserved_at["TMA_V2"] = time.time() + 5
    late = elsewhere(ex.place_sell_entry, CE, 1, 65)
    check("TC-ACCG-0221b one that begins while KILL runs does not", "KILL is closing" in late, late)


def t_one_exit():
    def begin(sid="ORB_V1"):
        fresh(**{sid: "LIVE"})
        ex = facade(sid)
        bought(ex)
        return BR[0], ex, len(BR[0].orders)
    br, ex, n = begin()
    KC.before("ORB_V1")
    own = elsewhere(ex.place_market_sell, PE, 130)                    # its own exit, in the same second
    mine = None
    try:
        ex.place_market_sell(PE, 130)
    except SE.CloseRefused as e:
        mine = str(e)
    check("TC-ACCG-0223 the strategy's own exit goes out first: KILL's closing order is not sent, so nothing is sold twice",
          own in br.orders and len(br.orders) == n + 1 and "another closing order" in str(mine), (own, mine))
    br, ex, n = begin()
    KC.before("ORB_V1")
    mine = ex.place_market_sell(PE, 130)
    own = elsewhere(ex.place_market_sell, PE, 130)
    KC.ended("ORB_V1")
    after = elsewhere(ex.place_market_sell, PE, 130)
    check("TC-ACCG-0223b KILL's goes out first: the strategy's own exit is not sent, neither during KILL nor right after it",
          mine in br.orders and len(br.orders) == n + 1 and "another closing order" in own and "another closing order" in after, (own, after))
    br, ex, n = begin()
    KC.before("ORB_V1")
    parts = [ex.place_market_sell(PE, 65), ex.place_market_sell(PE, 65)]
    check("TC-ACCG-0224 KILL closes in two parts: both go out", all(p in br.orders for p in parts), parts)
    br, ex, n = begin()
    KC.before("ORB_V1")
    first = elsewhere(ex.place_market_sell, PE, 130)
    br.orders[first]["status"] = "REJECTED"
    elsewhere(ex.get_order_fill, first)
    second = ex.place_market_sell(PE, 130)
    check("TC-ACCG-0224b the first closing order was rejected: the next one goes out", second in br.orders, second)
    br, ex, n = begin("TMA_V2")
    KC.before("TMA_V2")
    out = [elsewhere(ex.place_market_sell, PE, 130), ex.place_market_sell(PE, 130)]
    check("TC-ACCG-0224c a strategy with several legs is not held back: its exits know of each other", all(o in br.orders for o in out), out)
    # half filled
    br = fresh(SCALP_V5="LIVE")
    ex = facade("SCALP_V5")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.fill(oid, 65)
    br.orders[oid]["status"] = "CANCELLED"
    elsewhere(ex.get_order_fill, oid)
    KC.before("SCALP_V5")
    try:
        got = ex.place_market_sell(PE, 130)
    except SE.CloseRefused as e:
        got = str(e)
    half = ex.place_market_sell(PE, 65)
    check("TC-ACCG-0225 65 of 130 were filled: 130 are not sold (that would open a short of 65), 65 are",
          "only 65" in got and half in br.orders and len(br.orders) == 2, (got, half))
    br = fresh(SCALP_V1="LIVE")
    ex = facade("SCALP_V1")
    elsewhere(ex.place_sell_entry, CE, 1, 65)
    ON.kill_begins("SCALP_V1", True)
    try:
        got = ex.place_buy_exit(CE, 65, "KILL")
    except SE.CloseRefused as e:
        got = str(e)
    check("TC-ACCG-0226 KILL does not buy back what may never have been sold: the entry order has not ended", "has not ended" in got and len(br.orders) == 1, got)


def t_second_trade():
    """A trade of this morning on the contract was closed by its stop at the broker, and now the strategy holds the contract again."""
    def begin(stop=True, day=0.0):
        ON._wall = time.time
        br = fresh(BRK_V1="LIVE")
        ex = facade("BRK_V1")
        fires(bought(ex)[1])
        LEGS.clear()
        ON._wall = lambda: time.time() + day
        if day:                                                       # the broker's list of orders begins anew
            br.orders.clear()
        if not stop:                                                  # the stop of the second trade cannot be placed
            br.place_gtt_sl_only_long = lambda *a: None
        bought(ex)
        return br, ex, len(br.orders)

    def said(fn, *a):
        try:
            return fn(*a)
        except SE.CloseRefused as e:
            return str(e)
    try:
        br, ex, n = begin()
        KC.before("BRK_V1")
        own = elsewhere(ex.place_market_sell, PE, 130)
        mine = said(ex.place_market_sell, PE, 130)
        check("TC-ACCG-0278 the second trade of the day on a contract, the first was stopped out: its own exit goes out first, KILL sells nothing more",
              own in br.orders and "another closing order" in mine and len(br.orders) == n + 1, (own, mine))
        br, ex, n = begin()
        KC.before("BRK_V1")
        mine = said(ex.place_market_sell, PE, 130)
        own = elsewhere(ex.place_market_sell, PE, 130)
        check("TC-ACCG-0278b the other way round: KILL's goes out, its own does not", mine in br.orders and "another closing order" in own and len(br.orders) == n + 1, (own, mine))
        br, ex, n = begin()
        KC.before("BRK_V1")
        first = said(ex.place_market_sell, PE, 130)
        br.orders[first]["status"] = "REJECTED"
        elsewhere(ex.get_order_fill, first)
        second = elsewhere(ex.place_market_sell, PE, 130)
        check("TC-ACCG-0278c its closing order was rejected: the next one goes out", second in br.orders, second)
        br, ex, n = begin()
        KC.before("BRK_V1")
        own = elsewhere(ex.place_market_sell, PE, 130)
        with ON._LOCK:
            ON._KILL.clear()                                          # an entry that the broker rejected, sent before KILL
        gone = elsewhere(ex.place_buy, PE, 1, 130)[0]
        br.orders[gone]["status"] = "REJECTED"
        elsewhere(ex.get_order_fill, gone)
        ON.kill_begins("BRK_V1", True)
        mine = said(ex.place_market_sell, PE, 130)
        check("TC-ACCG-0278d an entry that was rejected begins no new trade: still one closing order", "another closing order" in mine, mine)

        for day, when in ((0.0, "this morning"), (86400.0, "yesterday, and the app has kept running")):
            begin(stop=False, day=day)
            out, took = timed("BRK_V1")
            check(f"TC-ACCG-0279 the first trade was stopped out {when}; the second one has no stop: KILL closes it at once",
                  out["held"] == {PE} and out["run"] and took == 0, (out, took))
        begin()
        fires(list(BR[0].gtts)[-1])
        BR[0].at(12, LEGS.clear)
        out, took = timed("BRK_V1")
        check("TC-ACCG-0279b the stop of the second trade has just filled: KILL waits until the strategy has booked it", 12 <= took <= 14, (out, took))
    finally:
        ON._wall = time.time


def t_not_flat():
    """KILL could not close, and a watch switches the strategy to PAPER as soon as it is flat."""
    br = fresh(ORB_V1="LIVE", EMC_V1="LIVE")
    ex, other = facade("ORB_V1"), facade("EMC_V1")
    bought(ex)
    KC.before("ORB_V1")
    KC.watched("ORB_V1")
    KC.ended("ORB_V1")
    now = elsewhere(ex.place_buy, CE, 1, 65)
    pause(900)
    late = elsewhere(ex.place_buy, CE, 1, 65)
    check("TC-ACCG-0280 KILL did not get it flat: it opens no new trade as long as the watch runs, however long",
          "not got this strategy flat" in now and "not got this strategy flat" in late, (now, late))
    a, b = elsewhere(other.place_buy, CE, 1, 65)[0], elsewhere(ex.place_market_sell, PE, 130)
    check("TC-ACCG-0280b its own exit goes out, and another strategy trades on", a in br.orders and b in br.orders, (a, b))
    KC.unwatched("ORB_V1")
    again = elsewhere(ex.place_buy, CE, 1, 65)
    check("TC-ACCG-0280c the watch is over: it may trade", again[0] in br.orders, again)
    KC.before("ORB_V1")
    KC.watched("ORB_V1")
    KC.before("ORB_V1")
    KC.ended("ORB_V1")
    again = elsewhere(ex.place_buy, CE, 1, 65)
    check("TC-ACCG-0280d KILL once more, and this time it is flat: switched to LIVE again, it trades at once", again[0] in br.orders, again)


def t_next_morning():
    """The app has been running since yesterday, and the broker's lists begin anew."""
    def begin(fired=True):
        ON._wall = time.time
        br = fresh(BRK_V1="LIVE")
        gid = bought(facade("BRK_V1"))[1]
        if fired:
            fires(gid)
        LEGS.clear()
        br.orders.clear(), br.fills.clear(), br.calls.clear(), BT.reset_app_orders()
        ON._wall = lambda: time.time() + 86400
        KC.before("BRK_V1")
        return br, gid
    clean = {"left": [], "known": True}
    try:
        begin()
        out, took = looked("BRK_V1", after=0)
        check("TC-ACCG-0281 yesterday it was stopped out, today it has sent nothing: KILL says \"nothing left\" at once, not \"could not check\"", out == clean and took == 0, (out, took))
        check("TC-ACCG-0281d and an empty list of orders is an answer again: what it sent yesterday is not in there", KC._orders(BR[0]) == {}, KC._orders(BR[0]))
        begin()
        BT.note_order_owner("X1", "ORB_V1", True), BT.note_app_order("X1")      # through another account: this one's list stays empty
        out, took = looked("BRK_V1", after=0)
        check("TC-ACCG-0281b the same when another strategy has traded today through another account", out == clean and took == 0, (out, took))
        br, gid = begin(fired=False)
        BT.note_order_owner("X1", "ORB_V1", True), BT.note_app_order("X1")
        out, _ = looked("BRK_V1", after=0)
        check("TC-ACCG-0281c a stop order of yesterday that is still active with nothing behind it is found and deleted", br.gtts[gid]["status"] == "deleted" and out == clean, out)
    finally:
        ON._wall = time.time


# ── before the strategy closes ─────────────────────────────────────────────
def timed(sid):
    t0 = NOW[0]
    out = KC.before(sid)
    return out, round(NOW[0] - t0, 1)


def t_before():
    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    bought(ex)
    br.calls.clear()
    out, took = timed("ORB_V1")
    check("TC-ACCG-0227 one open trade and nothing on its way, the normal case: no waiting, no order, one read at the broker",
          out == {"held": {PE}, "run": True, "texts": []} and took == 0 and br.calls == ["gtts"], (out, took, br.calls))
    br = fresh(ORB_V1="LIVE")
    out, took = timed("ORB_V1")
    check("TC-ACCG-0227b nothing traded today: not one question to the broker", out["run"] and took == 0 and br.calls == [], (out, br.calls))

    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    t0, when = NOW[0], []
    real, br.cancel_order = br.cancel_order, lambda *a: (when.append(NOW[0] - t0), real(*a))[1]
    out, took = timed("ORB_V1")
    check("TC-ACCG-0228 its entry order waits: it gets three seconds to fill, then it is cancelled once, and KILL goes on",
          out["run"] and not out["texts"] and br.orders[oid]["status"] == "CANCELLED" and len(when) == 1 and 3 <= when[0] <= 4 and took < 8, (out, when, took))
    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.at(1.0, lambda: br.fill(oid))
    br.at(3.0, lambda: LEGS.append((PE, "ORB_V1", 130)))              # its thread writes the trade down
    out, took = timed("ORB_V1")
    check("TC-ACCG-0229 it fills in those seconds: nothing is cancelled, and KILL finds the trade", out["held"] == {PE} and not br.did("cancel"), (out, took))

    br = fresh(ORB_V1="LIVE")
    br.can_cancel = False
    ex = facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    out, took = timed("ORB_V1")
    check("TC-ACCG-0230 the broker refuses the cancel: asked again every five seconds, 45 seconds long; then KILL must not close, and names the order",
          out["run"] is False and "BUY 130 N24000PE still waits" in out["texts"][0] and 45 <= took < 60 and 8 <= len(br.did("cancel")) <= 10, (out, took, len(br.did("cancel"))))
    br = fresh(BB_V1="LIVE")
    ex = facade("BB_V1")
    bought(ex, CE)
    br.can_cancel = False
    elsewhere(ex.place_buy, PE, 1, 130)
    out, took = timed("BB_V1")
    check("TC-ACCG-0231 the same with another trade open: that one waits ten seconds, not 45, and is closed",
          out["run"] is True and out["held"] == {CE} and "BUY 130 N24000PE" in out["texts"][0] and took < 25, (out, took))

    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.fill(oid)
    elsewhere(ex.get_order_fill, oid)                                 # it has just heard of the fill
    out, took = timed("ORB_V1")
    check("TC-ACCG-0232 its thread has asked for a fill a moment ago: KILL waits three seconds, so that the trade is written down", 3 <= took <= 4.5, took)
    ON._CALLS["ORB_V1"] = [-1]
    out, took = timed("ORB_V1")
    check("TC-ACCG-0232b its thread hangs in an order call: ten seconds, no longer", 10 <= took <= 14, took)


def t_before_stop():
    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    _, gid = bought(ex)
    fires(gid)
    br.at(12, LEGS.clear)                                             # the strategy notices by itself
    out, took = timed("ORB_V1")
    check("TC-ACCG-0233 its stop has filled at the broker and the strategy has not booked it: KILL waits for that instead of selling again",
          out["held"] == {PE} and 12 <= took <= 14 and not br.did("place")[1:], (out, took, br.calls))
    fresh(ORB_V1="LIVE")
    br, ex = BR[0], facade("ORB_V1")
    _, gid = bought(ex)
    fires(gid)
    out, took = timed("ORB_V1")
    check("TC-ACCG-0233b it never books it: 40 seconds, then KILL runs as before", out["run"] and 40 <= took <= 43, took)
    fresh(HA_V1="LIVE")
    br, ex = BR[0], facade("HA_V1")
    _, gid = bought(ex)
    bought(ex, CE)
    fires(gid)
    out, took = timed("HA_V1")
    check("TC-ACCG-0233c another trade of it is still open: that one is not kept waiting", took == 0, took)
    # a list of positions that is behind
    fresh(ORB_V1="LIVE")
    br, ex = BR[0], facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.late = 9.0
    br.fill(oid)
    elsewhere(ex.get_order_fill, oid)
    LEGS.append((PE, "ORB_V1", 130))
    out, took = timed("ORB_V1")
    check("TC-ACCG-0234 the broker's list of positions does not show the new trade yet, which reads as \"flat\": KILL waits until it does", 9 <= took <= 11, took)
    fresh(ORB_V1="LIVE")
    br, ex = BR[0], facade("ORB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.late = 1e9
    br.fill(oid)
    elsewhere(ex.get_order_fill, oid)
    LEGS.append((PE, "ORB_V1", 130))
    out, took = timed("ORB_V1")
    check("TC-ACCG-0234b 20 seconds at most", 20 <= took <= 27, took)


def t_before_legs():
    for held, most in ((False, 90), (True, 20)):
        br = fresh(TMA_V2="LIVE")
        ex = facade("TMA_V2")
        if held:
            LEGS.append((PE, "TMA_V2", -65))
        BT.LEDGER.reserve("TMA_V2", {CE: 65})
        oid = elsewhere(ex.place_buy, CE, 1, 65)[0]
        br.at(6, lambda: BT.LEDGER.release("TMA_V2"))
        out, took = timed("TMA_V2")
        BT.LEDGER.reserve("TMA_V2", {CE: 65})
        never, long = timed("TMA_V2")
        check(f"TC-ACCG-0235 an entry of several legs is finished by the strategy itself, {'with' if held else 'without'} an open trade: "
              f"KILL waits for it, {most} seconds at most, and cancels none of its orders",
              6 <= took <= 7 and most <= long <= most + 1 and not br.did("cancel") and br.orders[oid]["status"] == "OPEN" and never["run"], (took, long, br.calls))


def t_before_silent():
    br = fresh(ORB_V1="LIVE")
    ex = facade("ORB_V1")
    _, gid = bought(ex)
    br.unread = {"orders", "positions", "gtts"}
    out, took = timed("ORB_V1")
    check("TC-ACCG-0236 the broker does not answer: KILL is not held up", out["run"] and out["held"] == {PE} and took == 0, (out, took))
    gate = threading.Event()
    br.get_gtts_or_none = lambda: gate.wait(5)
    KC.READ_S, real = 0.05, KC.READ_S
    t0 = time.time()
    out, took = timed("ORB_V1")
    KC.READ_S = real
    gate.set()
    check("TC-ACCG-0236b one of its answers hangs: KILL goes on without it", out["run"] and time.time() - t0 < 2, time.time() - t0)
    real, KC._open = KC._open, lambda sid: (_ for _ in ()).throw(OSError("disk I/O error"))
    out = KC.before("ORB_V1")
    KC._open = real
    check("TC-ACCG-0236c a fault in the look itself: KILL closes as it always did", out["run"] is True and out["texts"] == [], out)


# ── after it closed ────────────────────────────────────────────────────────
def closed(sid="ORB_V1", sold=130, late=0.0, **kw):
    """A trade that KILL has closed (sold: so many of the 130)."""
    fresh(**{sid: "PAPER"})
    br, ex = BR[0], facade(sid)
    _, gid = bought(ex)
    KC.before(sid)
    if sold:
        br.fill(ex.place_market_sell(PE, sold))
    LEGS.clear()
    br.gtts[gid]["status"] = "deleted"
    br.late = late
    br.calls.clear()
    return br, ex


def looked(sid="ORB_V1", after=1.0):
    pause(after)
    t0 = NOW[0]
    out = KC.left(sid)
    return out, round(NOW[0] - t0, 1)


def t_left():
    br = fresh(ORB_V1="PAPER")
    out, took = looked()
    check("TC-ACCG-0237 nothing of today: nothing is asked", out == {"left": [], "known": True} and br.calls == [], (out, br.calls))
    br, _ = closed()
    out, took = looked()
    check("TC-ACCG-0238 closed, and the broker agrees: one look at three lists, no waiting",
          out == {"left": [], "known": True} and took == 0 and sorted(br.calls) == ["gtts", "orders", "positions"], (out, took, br.calls))
    br, _ = closed(late=6.0)
    out, took = looked()
    check("TC-ACCG-0238b its list of positions is six seconds behind: KILL looks again, and names nothing", out == {"left": [], "known": True} and 6 <= took <= 8, (out, took))
    br, ex = closed(sold=0)                                           # its stop has filled, KILL looks, and then it is sold once more
    br.fill(br.new("SELL", PE, 130))
    KC._ask(br, "get_orders"), KC._ask(br, "get_positions_raw_or_none")
    oid = ex.place_market_sell(PE, 130)
    br.fill(oid)
    ex.get_order_fill(oid)
    out, took = looked(after=0.0)
    check("TC-ACCG-0238c the lists of a moment ago do not have the last sale yet: they do not count, and the short is found",
          "SELL 130 N24000PE" in str(out["left"]) and out["known"], (out, took))
    br, _ = closed(sold=65)
    out, took = looked()
    check("TC-ACCG-0239 65 of 130 are still there: named with side, quantity and contract, and no order is sent",
          out == {"left": ["Still open at the broker: BUY 65 N24000PE. Close it in Kite, unless these are your own lots."], "known": True} and not br.did("place"), (out, br.calls))
    br, ex = closed()
    br.fill(br.new("SELL", PE, 130))                                  # its stop filled as well
    out, _ = looked()
    check("TC-ACCG-0239b sold once too often: the short is named", "SELL 130 N24000PE" in out["left"][0], out)
    br, _ = closed(sold=0)
    OWN_LOTS[PE] = 65
    LEGS.append((PE, "EMC_V1", 65))
    real, BT._same_account = BT._same_account, lambda a, b: True
    out, _ = looked()
    check("TC-ACCG-0240 the user's own lots and another strategy's on the same contract are not left over", out == {"left": [], "known": True}, out)
    OWN_LOTS.clear()
    out, _ = looked()
    BT._same_account = real
    check("TC-ACCG-0241 only a part of the position is explained: the difference is named", out["left"] ==
          ["The broker's position in N24000PE differs from the app's trades by BUY 65 N24000PE. Check it in Kite."], out)
    br, _ = closed()
    LEGS.append((CE, "ORB_V1", 65))
    out, _ = looked()
    check("TC-ACCG-0249 a trade that was written down after KILL had looked is named, with what to do", out["left"][0].startswith("Still open: BUY 65 N24000CE. Set the strategy to LIVE"), out)
    br, ex = closed()
    MODE["ORB_V1"] = "LIVE"
    ON._KILL.clear()
    br.fill(elsewhere(ex.place_buy, CE, 1, 65)[0])
    gid = elsewhere(ex.place_gtt_sl_only_long, CE, 65, 80.0)
    LEGS.append((CE, "ORB_V1", 65))
    out, _ = looked()
    check("TC-ACCG-0249b and its stop order stays", br.gtts[gid]["status"] == "active" and not br.did("delete") and len(out["left"]) == 1, out)


def t_left_orders():
    br, ex = closed()
    MODE["ORB_V1"] = "LIVE"
    ON._KILL.clear()
    oid = elsewhere(ex.place_buy, PE, 1, 65)[0]
    out, _ = looked()
    check("TC-ACCG-0242 an entry order of it still waits: cancelled at the broker, and nothing to tell", br.orders[oid]["status"] == "CANCELLED" and out == {"left": [], "known": True}, out)
    br, ex = closed()
    MODE["ORB_V1"] = "LIVE"
    ON._KILL.clear()
    br.can_cancel = False
    elsewhere(ex.place_buy, PE, 1, 65)
    out, took = looked()
    check("TC-ACCG-0242b the broker refuses that: 25 seconds, then it is named",
          out["left"] == ["The entry order BUY 65 N24000PE still waits at the broker, and the app could not cancel it. Cancel it in Kite."] and 25 <= took < 28, (out, took))
    br, ex = closed()
    oid = br.new("SELL", PE, 130, "O-own")
    ON.adopt("ORB_V1", False, {"id": oid, "symbol": PE, "side": "SELL", "qty": 130, "status": "OPEN", "filled": 0}, br)
    out, _ = looked()
    check("TC-ACCG-0243 a closing order of it still waits with nothing left to close: it would open a short, so it is cancelled",
          br.orders[oid]["status"] == "CANCELLED" and out["left"] == [], out)
    br, ex = closed(sold=0)
    oid = br.new("SELL", PE, 130, "O-own")
    ON.adopt("ORB_V1", False, {"id": oid, "symbol": PE, "side": "SELL", "qty": 130, "status": "OPEN", "filled": 0}, br)
    out, _ = looked()
    check("TC-ACCG-0243b the position is still there: the closing order stays, and is named", br.orders[oid]["status"] == "OPEN"
          and out["left"] == ["The closing order SELL 130 N24000PE has not filled yet. Check it in Kite. No stop order (GTT) protects the position now."], out)
    br, ex = closed()
    hand, far = br.new("SELL", PE, 65), br.new("BUY", CE, 65)
    out, _ = looked()
    check("TC-ACCG-0244 an order placed by hand on the same contract is named and left alone; one on another contract is nobody's business",
          out["left"] == ["The order SELL 65 N24000PE waits at the broker, and no strategy follows it. Check it in Kite."] and not br.did("cancel")
          and br.orders[hand]["status"] == br.orders[far]["status"] == "OPEN", (out, br.calls))


def t_left_stops():
    br, ex = closed()
    gid = elsewhere(ex.place_gtt_sl_only_long, PE, 130, 80.0)
    out, _ = looked()
    check("TC-ACCG-0245 a stop order (GTT) of it is still active with no position behind it: deleted", br.gtts[gid]["status"] == "deleted" and out == {"left": [], "known": True}, out)
    br, ex = closed()
    gid = elsewhere(ex.place_gtt_sl_only_long, PE, 130, 80.0)
    br.can_delete = False
    out, _ = looked()
    check("TC-ACCG-0245b that does not work: named, with what happens if it stays", len(out["left"]) == 1 and "stop order (GTT) for N24000PE is still active" in out["left"][0]
          and "opens a new position" in out["left"][0], out)
    br, ex = closed()
    gid = br.place_gtt_sl_only_long(PE, 130, 80.0)                    # nobody in the app placed it (or before a restart)
    out, _ = looked()
    check("TC-ACCG-0245c one the app does not know, on the same contract and without a position: named, not deleted",
          br.gtts[gid]["status"] == "active" and len(out["left"]) == 1 and not br.did("delete"), (out, br.calls))
    br, ex = closed()
    other = facade("EMC_V1")
    MODE["EMC_V1"] = "LIVE"
    br.fill(elsewhere(other.place_buy, PE, 1, 65)[0])
    gid = elsewhere(other.place_gtt_sl_only_long, PE, 65, 80.0)
    LEGS.append((PE, "EMC_V1", 65))
    real, BT._same_account = BT._same_account, lambda a, b: True
    out, _ = looked()
    BT._same_account = real
    check("TC-ACCG-0245d the stop of another strategy's open trade on the same contract stays, and is not mentioned",
          br.gtts[gid]["status"] == "active" and out == {"left": [], "known": True} and not br.did("delete"), out)
    # the closing order was refused and the strategy wrote its trade off all the same: the stop is all that protects it
    TOO = " Its stop order (GTT) SELL 130 N24000PE is still active: delete it there too, or it opens a new position when it fires."
    br, ex = closed(sold=0)
    gid = elsewhere(ex.place_gtt_sl_only_long, PE, 130, 80.0)
    out, _ = looked()
    check("TC-ACCG-0266 the position is still open at the broker: its stop order is not taken away, and both are named together",
          br.gtts[gid]["status"] == "active" and not br.did("delete")
          and out["left"] == ["Still open at the broker: BUY 130 N24000PE. Close it in Kite, unless these are your own lots." + TOO], out)
    br, ex = closed(sold=65)
    gid = elsewhere(ex.place_gtt_sl_only_long, PE, 130, 80.0)
    out, _ = looked()
    check("TC-ACCG-0266b half of it is closed: a stop for all of it would open a short, so it is deleted; the rest is named",
          br.gtts[gid]["status"] == "deleted" and out["left"] == ["Still open at the broker: BUY 65 N24000PE. Close it in Kite, unless these are your own lots."], out)
    br, ex = closed(sold=0)
    gid = br.place_gtt_sl_only_long(PE, 130, 80.0)                    # from before a restart: nobody knows whose it is
    out, _ = looked()
    check("TC-ACCG-0266c one the app does not know: left alone, and named together with the position",
          br.gtts[gid]["status"] == "active" and not br.did("delete") and len(out["left"]) == 1 and out["left"][0].endswith(TOO), out)
    br, ex = closed(sold=0)
    gid = br.place_gtt_sl_only_long(PE, 65, 80.0)
    br.gtts[gid]["orders"][0]["transaction_type"] = "BUY"
    out, _ = looked()
    check("TC-ACCG-0266d the user's own order (GTT) to buy more is not called its stop", len(out["left"]) == 1 and "GTT" not in out["left"][0], out)
    br, ex = closed(sold=0)
    gid = elsewhere(ex.place_gtt_sl_only_long, PE, 130, 80.0)
    oid = br.new("SELL", PE, 130, "O-own")
    ON.adopt("ORB_V1", False, {"id": oid, "symbol": PE, "side": "SELL", "qty": 130, "status": "OPEN", "filled": 0}, br)
    out, _ = looked()
    check("TC-ACCG-0266e its closing order is at work there: the stop beside it is deleted, or both would sell",
          br.gtts[gid]["status"] == "deleted" and br.orders[oid]["status"] == "OPEN" and len(out["left"]) == 1, out)


def t_left_unknown():
    br, ex = closed()
    other = facade("EMC_V1")
    MODE["EMC_V1"] = "LIVE"
    elsewhere(other.place_buy, PE, 1, 65)                             # on its way, and it is not ours to judge
    out, took = looked()
    check("TC-ACCG-0246 another strategy is in the middle of an entry on the same contract: nothing is claimed, nothing cancelled",
          out == {"left": [], "known": False} and not br.did("cancel") and 25 <= took < 28, (out, took))
    for name in ("orders", "positions", "gtts"):
        br, _ = closed()
        br.unread = {name}
        out, took = looked()
        check(f"TC-ACCG-0247 the broker's list of {name} cannot be read: \"could not check\", never \"nothing left\"", out == {"left": [], "known": False}, out)
    br, _ = closed()
    br.get_orders = lambda: []
    out, _ = looked()
    check("TC-ACCG-0247b an empty list of orders, although the app has sent some today, is no answer", out == {"left": [], "known": False}, out)
    br = fresh(TMA_V2="LIVE", EMC_V1="LIVE")                          # a trade of yesterday: no order of its own today, but one of Ember's
    br.carried[PE] = -65
    LEGS.append((PE, "TMA_V2", -65))
    elsewhere(facade("EMC_V1").place_buy, CE, 1, 65)
    KC.before("TMA_V2")
    LEGS.clear()
    br.carried[PE] = 0
    br.get_orders = lambda: []
    out, _ = looked("TMA_V2")
    check("TC-ACCG-0247c the same when the orders of today are another strategy's", out == {"left": [], "known": False}, out)
    br, _ = closed()

    class Angel:                                                      # no read that says "I could not read"
        get_orders, get_gtts = staticmethod(lambda: []), staticmethod(lambda: [])
    real, KC._ex = KC._ex, lambda sid: Angel()
    out, took = looked()
    KC._ex = real
    check("TC-ACCG-0248 a broker without strict reads (Angel One): said at once, no waiting", out == {"left": [], "known": False} and took == 0, (out, took))


# ── restart, files, the raw list ───────────────────────────────────────────
def t_others_between():
    """Another strategy closes at the same time, and its book is behind the broker."""
    def closing(sid):
        """KILL has closed `sid`. Timberwolf holds a short of 65 on the same contract and its hedge: the short is bought back there, the hedge waits for a buyer."""
        br, _ = closed(sid)
        BT.LEDGER.clear()                                             # or the guard against opposite legs refuses the short
        MODE["TMA_V2"] = "LIVE"
        ex = facade("TMA_V2")
        for place, sym in ((ex.place_buy, CE), (ex.place_sell_entry, PE)):
            oid = elsewhere(place, sym, 1, 65)[0]
            br.fill(oid)
            elsewhere(ex.get_order_fill, oid)
        LEGS.extend([(PE, "TMA_V2", -65), (CE, "TMA_V2", 65)])        # it writes both down as closed when the hedge is sold too
        pause(60)
        oid = elsewhere(ex.place_buy_exit, PE, 65)
        pause(3)
        return br, ex, oid, elsewhere(ex.place_market_sell, CE, 65)

    real, BT._same_account = BT._same_account, lambda a, b: True
    clean = {"left": [], "known": True}
    br, ex, a, late = closing("VET_V1")
    once = KC.left("VET_V1", once=True)
    check("TC-ACCG-0267 another strategy's closing order on the same contract waits: nothing is claimed about it", once == {"left": [], "known": False}, once)
    br.fill(a)
    out, took = looked("VET_V1")
    check("TC-ACCG-0267b it has filled, and the book still has that short because the hedge waits: no alarm", out == clean and took <= 5, (out, took))
    br.cancel_order(late)                                             # nobody bought: the strategy tries again a minute later
    out, took = looked("VET_V1", after=30.0)
    check("TC-ACCG-0267c the hedge's order lapsed, and none is on its way: still no alarm, and no waiting", out == clean and took == 0, (out, took))
    b = elsewhere(ex.place_sell_entry, PE, 1, 65)[0]                  # it enters again, on the same contract
    br.fill(b)
    elsewhere(ex.get_order_fill, b)
    once = KC.left("VET_V1", once=True)
    out, took = looked("VET_V1", after=0.0)
    check("TC-ACCG-0267d it has sold a moment ago and not written it down: nothing is claimed for three seconds, and then the book counts again",
          once == {"left": [], "known": False} and 3 <= took <= 5 and out == clean, (once, out, took))
    br, ex, a, late = closing("VET_V1")
    br.fill(a, 25)
    br.cancel_order(a)
    out, _ = looked("VET_V1")
    check("TC-ACCG-0267e a part of it filled before the order lapsed: that part is not counted twice", out == clean, out)
    br.fill(br.new("SELL", PE, 65))                                   # one more, by hand
    out, _ = looked("VET_V1")
    check("TC-ACCG-0267f a real difference beside it is still named", out["left"] == ["The broker's position in N24000PE differs from the app's trades by SELL 65 N24000PE. Check it in Kite."], out)

    br, _ = closed("VET_V1")                                          # Icefield holds the contract in both of its condors, and closes one
    MODE["IC_V4"] = "LIVE"
    ex = facade("IC_V4")
    for _ in range(2):
        br.fill(elsewhere(ex.place_buy, PE, 1, 65)[0])
        LEGS.append((PE, "IC_V4", 65))
    pause(60)
    c = elsewhere(ex.place_market_sell, PE, 65)
    br.fill(c)
    elsewhere(ex.get_order_fill, c)
    once = KC.left("VET_V1", once=True)
    LEGS.pop()
    out, took = looked("VET_V1")
    check("TC-ACCG-0267g a strategy with two legs on the contract has closed one and writes it down at once: the other one is not taken for closed",
          once == {"left": [], "known": False} and out == clean and took <= 5, (once, out, took))
    BT._same_account = real


def t_names():
    """The legs that a message names are the ones that are still open at the broker."""
    br = fresh(TMA_V2="LIVE")
    ex = facade("TMA_V2")
    br.fill(elsewhere(ex.place_buy, CE, 1, 130)[0])
    br.fill(elsewhere(ex.place_sell_entry, PE, 1, 130)[0])
    LEGS.extend([(PE, "TMA_V2", -130), (CE, "TMA_V2", 130)])
    pause(1)
    both = KC.open_text("TMA_V2")
    a = elsewhere(ex.place_buy_exit, PE, 130)
    br.fill(a, 65)
    pause(1)
    half = KC.open_text("TMA_V2")
    br.fill(a)
    pause(1)
    one = KC.open_text("TMA_V2")
    check("TC-ACCG-0268 the short is bought back and its hedge is not sold yet: only what is still open is named, though the book has both",
          (both, half, one) == ("SELL 130 N24000PE, BUY 130 N24000CE", "SELL 65 N24000PE, BUY 130 N24000CE", "BUY 130 N24000CE"), (both, half, one))
    pause(1)
    br.fill(elsewhere(ex.place_sell_entry, PE, 1, 130)[0])            # and sold again
    again = KC.open_text("TMA_V2")
    check("TC-ACCG-0268b sold again: named, the buy-back before that belongs to the older trade", again == both, again)
    ON._reset_for_tests()
    first = KC.open_text("TMA_V2")
    br.fill(elsewhere(ex.place_buy_exit, PE, 65))
    pause(1)
    rest = KC.open_text("TMA_V2")
    check("TC-ACCG-0268c the same for a short from yesterday", (first, rest) == (both, half), (first, rest))
    real, ON.today = ON.today, lambda sid: 1 / 0
    text = KC.open_text("TMA_V2")
    ON.today = real
    check("TC-ACCG-0268d a fault in there: every leg of the book is named", text == both, text)
    br = fresh(IC_V4="LIVE")                                          # two legs on one contract, bought yesterday: one is closed and written down
    LEGS.append((PE, "IC_V4", 65))
    br.fill(elsewhere(facade("IC_V4").place_market_sell, PE, 65))
    pause(1)
    text = KC.open_text("IC_V4")
    check("TC-ACCG-0268e a strategy that has closed one of its two legs on the contract: the other one is named", text == "BUY 65 N24000PE", text)
    br = fresh(IC_V4="LIVE")                                          # the same with two that were sold
    LEGS.append((PE, "IC_V4", -65))
    br.fill(elsewhere(facade("IC_V4").place_buy_exit, PE, 65))
    pause(1)
    text = KC.open_text("IC_V4")
    check("TC-ACCG-0268f the same with two short legs", text == "SELL 65 N24000PE", text)


def t_part_closed():
    """A trade with one leg is closed in part, and its strategy keeps the row whole until all of it is sold (Harbor)."""
    br = fresh(HA_V1="LIVE", ORB_V1="LIVE")
    ex, other = facade("HA_V1"), facade("ORB_V1")
    gid = bought(ex)[1]
    br.fill(elsewhere(other.place_buy, PE, 1, 130)[0])
    LEGS.append((PE, "ORB_V1", 130))
    pause(60)
    oid = elsewhere(ex.place_market_sell, PE, 130)
    br.fill(oid, 65)
    br.cancel_order(oid)
    br.gtts[gid]["status"] = "deleted"
    pause(10)
    text = KC.open_text("HA_V1")
    check("TC-ACCG-0291 65 of its 130 are sold: the message names the 65 that are open", text == "BUY 65 N24000PE", text)
    real, BT._same_account = BT._same_account, lambda a, b: True
    KC.before("ORB_V1")
    br.fill(other.place_market_sell(PE, 130))
    LEGS.pop()
    out, _ = looked("ORB_V1", after=5)
    check("TC-ACCG-0291b and KILL on another strategy with the same contract reports no difference", out == {"left": [], "known": True}, out)
    was, KC._reserved = KC._reserved, lambda sid: sid == "HA_V1"
    once = KC.left("ORB_V1", once=True)
    KC._reserved = was
    check("TC-ACCG-0291c while the other one is in the middle of an entry there, nothing is claimed", once == {"left": [], "known": False}, once)
    BT._same_account = real
    br = fresh(TMA_V2="LIVE")                                         # a pair: the short is bought back, then the app starts again
    ex = facade("TMA_V2")
    for oid in (elsewhere(ex.place_buy, CE, 1, 130)[0], elsewhere(ex.place_sell_entry, PE, 1, 130)[0], elsewhere(ex.place_buy_exit, PE, 130)):
        br.fill(oid)
    LEGS.extend([(PE, "TMA_V2", -130), (CE, "TMA_V2", 130)])
    ON._reset_for_tests(), KC._reset_for_tests()
    text = KC.open_text("TMA_V2")
    check("TC-ACCG-0291d after a restart the short that was bought back is not named again", text == "BUY 130 N24000CE", text)


def t_closing_rests():
    """The price ran away from a closing order. KILL sends no second one: it gives that one a fresh price."""
    def begin(sid="ORB_V1", able=True):
        br = fresh(**{sid: "LIVE"})
        ex = facade(sid)
        gid = bought(ex)[1]
        if able:
            reprices(br)
        return br, ex, gid
    br, ex, _ = begin()
    own = elsewhere(ex.place_market_sell, PE, 130)
    out, took = timed("ORB_V1")
    mine = closes(ex)
    check("TC-ACCG-0285 its own exit rests: KILL gives it a fresh price, it fills, and nothing is sold twice",
          br.did("modify") == [f"modify {own}"] and 3 <= took <= 7 and "another closing order" in mine and net() == 0, (out, took, mine, br.calls))
    br, ex, _ = begin(able=False)
    own = elsewhere(ex.place_market_sell, PE, 130)
    out, took = timed("ORB_V1")
    check("TC-ACCG-0285b a broker that cannot do that: it stays as it is, and KILL waits 45 seconds at most", br.orders[own]["status"] == "OPEN" and 45 <= took <= 50, (out, took))
    br, ex, gid = begin()
    oid = rests(gid)
    out, took = timed("ORB_V1")
    mine = closes(ex)
    check("TC-ACCG-0286 its stop has fired and that order rests: the same, and KILL sends none beside it",
          br.did("modify") == [f"modify {oid}"] and took <= 50 and "another closing order" in mine and net() == 0, (out, took, mine, br.calls))
    br, ex, gid = begin()
    oid = rests(gid, filled=65)
    timed("ORB_V1")
    mine = closes(ex)
    check("TC-ACCG-0286b half of the stop's order is filled: only the other half is still to go", br.orders[oid]["status"] == "COMPLETE" and "another closing order" in mine and net() == 0, (mine, net()))
    br, ex, gid = begin()
    own = elsewhere(ex.place_market_sell, PE, 130)
    pause(1)
    oid = rests(gid)
    timed("ORB_V1")
    check("TC-ACCG-0287 its own exit and its stop's order both rest: one is cancelled, the other fills",
          (br.orders[own]["status"], br.orders[oid]["status"], net()) == ("COMPLETE", "CANCELLED", 0), (br.orders, net()))
    # Bobbin's trade has two halves, each with its own stop
    br = fresh(BB_V1="LIVE")
    ex = facade("BB_V1")
    oid = elsewhere(ex.place_buy, PE, 1, 130)[0]
    br.fill(oid), elsewhere(ex.get_order_fill, oid), LEGS.extend([(PE, "BB_V1", 65)] * 2)
    two = [elsewhere(ex.place_gtt_sl_only_long, PE, 65, 80.0) for _ in range(2)]
    pause(200), reprices(br)
    sent = [rests(g, qty=65) for g in two]
    timed("BB_V1")
    check("TC-ACCG-0287b two stops of 65 for a trade of 130: both orders are needed, neither is cancelled",
          [br.orders[o]["status"] for o in sent] == ["COMPLETE"] * 2 and net() == 0, (br.orders, net()))
    br, ex, _ = begin("BB_V1")
    KC.before("BB_V1")
    oid, seen = closes(ex), []
    for _ in range(3):                                                # KILL asks the book every two seconds, and the strategy keeps the row until the fill
        KC.push("BB_V1"), seen.append(net()), pause(2)
    check("TC-ACCG-0288d KILL waits for the fill of the order it has just caused: after three seconds that one gets a fresh price", seen == [130, 130, 0] and br.did("modify") == [f"modify {oid}"], (seen, br.calls))
    # found only after KILL has closed
    br, ex, gid = begin("SCALP_V1")
    KC.before("SCALP_V1")
    oid = closes(ex)
    LEGS.clear(), br.gtts[gid].update(status="deleted")
    out, _ = looked("SCALP_V1")
    check("TC-ACCG-0288 KILL's own closing order rests: it gets a fresh price too, and then nothing is left to tell", br.did("modify") == [f"modify {oid}"] and net() == 0 and out == {"left": [], "known": True}, (out, br.calls))
    br, ex, gid = begin("SCALP_V1")
    KC.before("SCALP_V1")
    first = closes(ex)
    second = rests(gid)
    LEGS.clear()
    out, _ = looked("SCALP_V1")
    check("TC-ACCG-0288b its stop fires in the same moment, and both rest: one is cancelled, the other fills", {br.orders[first]["status"], br.orders[second]["status"]} == {"COMPLETE", "CANCELLED"}
          and net() == 0 and out["left"] == [], (out, br.orders))
    br, ex, gid = begin("VET_V1")
    KC.before("VET_V1")
    closes(ex)
    LEGS.clear(), br.gtts[gid].update(status="deleted")
    looked("VET_V1")
    check("TC-ACCG-0288c a strategy with several legs prices its orders itself: KILL's look does not", br.did("modify") == [], br.calls)


def t_stop_fired():
    """What the order of a stop that has fired means for KILL."""
    def begin(sid="SCALP_V3"):
        br = fresh(**{sid: "LIVE"}, ORB_V1="LIVE")
        ex, other = facade(sid), facade("ORB_V1")
        br.fill(elsewhere(other.place_buy, PE, 1, 130)[0])            # Outrider holds the same contract
        LEGS.append((PE, "ORB_V1", 130))
        return br, ex, bought(ex)[1]
    br, ex, gid = begin()
    fires(gid)
    out, took = timed("SCALP_V3")
    mine, names, told = closes(ex), KC.open_text("SCALP_V3"), KC.closed_text("SCALP_V3")
    check("TC-ACCG-0289 its stop has sold its lots and it has not noticed: KILL does not sell the other strategy's",
          "another closing order" in mine and net() == 130 and 40 <= took <= 43, (mine, net(), took))
    check("TC-ACCG-0289b nothing is called open, and the user is told not to close it again", names == "" and told.startswith("BUY 130 N24000PE: closed at the broker") and "do not close it a second time" in told, (names, told))
    check("TC-ACCG-0289c the other strategy's open trade is named as before, without that", KC.open_text("ORB_V1") == "BUY 130 N24000PE" and KC.closed_text("ORB_V1") == "")
    br, ex, gid = begin()
    fires(gid)
    ON._reset_for_tests(), KC._reset_for_tests()                      # the app starts again: the strategy itself knows its stop's number
    real, KC._own_gtts = KC._own_gtts, lambda sid: [(PE, gid)]
    timed("SCALP_V3")
    KC._own_gtts = real
    mine = closes(ex)
    check("TC-ACCG-0289d the same after a restart of the app", "another closing order" in mine and net() == 130, (mine, net()))
    real, KC._own_gtts = KC._own_gtts, lambda sid: 1 / 0
    out, _ = timed("SCALP_V3")
    KC._own_gtts = real
    check("TC-ACCG-0289e those numbers cannot be read: KILL goes on", out["run"], out)
    br, ex, gid = begin()
    br.gtts[gid].update(status="triggered", orders=[{"result": {"order_result": {"order_id": "", "status": "failed"}}}])
    out, took = timed("SCALP_V3")
    mine = closes(ex)
    check("TC-ACCG-0290 its stop fired and Kite refused the order: the trade has no stop, so KILL closes it at once", took <= 1 and mine in br.orders, (took, mine))
    br, ex, gid = begin()
    br.gtts[gid].update(status="triggered", orders=[{"result": None}])
    out, took = timed("SCALP_V3")
    mine = closes(ex)
    check("TC-ACCG-0290b it fired and no order of it appears: five seconds, then KILL closes", 5 <= took <= 7 and mine in br.orders, (took, mine))
    br, ex, gid = begin()
    br.gtts[gid].update(status="triggered", orders=[{"result": None}])
    br.at(2, lambda: fires(gid))
    timed("SCALP_V3")
    mine = closes(ex)
    check("TC-ACCG-0290c the order appears two seconds later: KILL sells nothing more", "another closing order" in mine and net() == 130, (mine, net()))
    # the strategy takes its stop away as it closes, and that one has fired already
    br = fresh(SCALP_V3="LIVE")
    ex = facade("SCALP_V3")
    gid = bought(ex)[1]
    br.cancel_gtt_verified, br.gtt_last_state = lambda g, retries=2: True, lambda g: br.gtts[g]["status"]
    KC.before("SCALP_V3")
    oid = rests(gid)
    ex.cancel_gtt_verified(gid)
    br.fill(closes(ex))
    LEGS.clear()
    out, _ = looked("SCALP_V3")
    check("TC-ACCG-0292 its stop fired as KILL took it away, and that order rests with nothing left to close: it is cancelled, or it would open a short",
          br.orders[oid]["status"] == "CANCELLED" and net() == 0 and out == {"left": [], "known": True}, (out, br.orders))


def t_own_gtts():
    """Where each strategy keeps the number of its stop order: the real tables, in a data file of their own."""
    from app.core import engine_registry as ER
    from app.db import scalp_v3_repo as V3, scalpv5_repo as V5, sqlite as DB, trades_repo as TR
    from app.db.migrations.runner import run_migrations
    from types import SimpleNamespace as NS
    real, DB.DB_PATH, DB._local = (DB.DB_PATH, DB._local), TMP / "own.db", threading.local()
    try:
        c = DB._create_connection()
        run_migrations(c)
        for paper, x in ((False, "a"), (True, "b")):
            V3.insert_v3_trade(v3_trade_id=f"v3{x}", paper=paper, signal_symbol=CE, signal_token=1, signal_side="CE", signal_entry_price=1, signal_sl=1, signal_tp=1, signal_candle_ts=1,
                               hedge_symbol=PE, hedge_token=2, hedge_side="PE", hedge_qty=130, hedge_entry_price=100, hedge_sl=80)
            V3.link_hedge_gtt(v3_trade_id=f"v3{x}", gtt_id=f"3{x}")
            V5.insert_v5_trade(v5_trade_id=f"v5{x}", paper=paper, symbol=PE, token=2, side="PE", qty=130, entry_price=100, sl_price=80, tp_price=140, entry_candle_ts=1)
            V5.link_v5_gtt(v5_trade_id=f"v5{x}", gtt_id=f"5{x}")

        def put(table, **row):                                        # what else the table wants gets a plain value
            must = [r for r in c.execute(f"PRAGMA table_info({table})") if r[3] and r[4] is None and not (r[5] and "INT" in r[2])]
            row = {**{r[1]: 0 if "INT" in r[2] or "REAL" in r[2] else "x" for r in must}, **row}
            c.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        put("trades", trade_id="h1", tp_mode="GTT", strategy_id="HA_V1", symbol=PE, state="PROTECTED", sl_order_id="71")
        put("trades", trade_id="h2", tp_mode="GTT", strategy_id="HA_V1", symbol=PE, state="CLOSED", sl_order_id="72", exit_time=5)
        for i, (mode, state) in enumerate((("LIVE", "OPEN"), ("PAPER", "OPEN"), ("LIVE", "CLOSED"))):
            put("paper_trades", side="PE", paper_trade_id=f"b{i}", strategy_name="BRK_V1", trade_mode=mode, state=state, symbol=PE, trade_class=f"GTT:8{i}")
        leg = lambda g: NS(symbol=PE, gtt_id=g)
        ER.BB_ENGINE_REGISTRY.append(NS(ce_state=None, pe_state=NS(strategy_id="BB_V1", active_trade=leg("91"), active_trade_leg2=leg("92"))))
        got, fine = {}, {}
        for s in KC.ONE_LEG:                                          # the strategy closes in the same thread right after, with the same connection
            got[s] = KC._own_gtts(s)
            fine[s] = DB.get_conn().execute("SELECT 1").fetchone()[0]
        ER.BB_ENGINE_REGISTRY.pop()
    finally:
        DB.DB_PATH, DB._local = real
    check("TC-ACCG-0293 after a restart KILL finds the number of each strategy's stop where that strategy keeps it, of its open LIVE trades only",
          fine == dict.fromkeys(KC.ONE_LEG, 1) and got == {"SCALP_V1": [], "SCALP_V3": [(PE, "3a")], "SCALP_V5": [(PE, "5a")], "HA_V1": [(PE, "71")], "BB_V1": [(PE, "91"), (PE, "92")], "BB_V2": [], "ORB_V1": [], "EMC_V1": [], "BRK_V1": [(PE, "80")], "BB_V3": [], "SNX_V1": []}, got)   # ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ──


def t_restart():
    br = fresh(ORB_V1="LIVE", EMC_V1="LIVE")
    ex, other = facade("ORB_V1"), facade("EMC_V1")
    a, b = elsewhere(ex.place_buy, PE, 1, 130)[0], elsewhere(other.place_buy, CE, 1, 65)[0]
    ON._reset_for_tests(), KC._reset_for_tests()                      # the app starts again: its memory is empty
    out, took = timed("ORB_V1")
    check("TC-ACCG-0250 after a restart KILL finds the strategy's waiting entry order again and cancels it, and no other strategy's",
          br.orders[a]["status"] == "CANCELLED" and br.orders[b]["status"] == "OPEN" and out["run"] and took < 8, (out, took, br.calls))
    br.fill(b, 20)
    ON._reset_for_tests(), KC._reset_for_tests()
    br.can_cancel = False
    out, _ = timed("EMC_V1")
    n = ON.unresolved("EMC_V1")[0]
    check("TC-ACCG-0250b with side, quantity and what has filled", (n.text(), n.filled, n.opens) == ("BUY 65 N24000CE", 20, True) and "BUY 65 N24000CE" in out["texts"][0], out)
    # restarted in the morning, KILL two hours after the next trade: what was before the restart is older than all since
    br = fresh(BRK_V1="LIVE")
    ex = facade("BRK_V1")
    elsewhere(ex.cancel_gtt_verified, bought(ex)[1])
    br.fill(elsewhere(ex.place_market_sell, PE, 130))
    LEGS.clear(), ON._reset_for_tests(), KC._reset_for_tests()
    gid = bought(ex)[1]
    pause(7200)
    fires(gid)
    br.at(12, LEGS.clear)
    out, took = timed("BRK_V1")
    check("TC-ACCG-0284 a contract was traded before the restart and again after it, and the stop of that second trade has just filled two hours later: "
          "KILL waits until the strategy has booked it, and sells nothing more", 12 <= took <= 14, (out, took))
    br = fresh(VET_V1="LIVE")
    ex = facade("VET_V1")
    for sell in (ex.place_sell_entry, None):
        br.fill(elsewhere(sell, PE, 1, 65)[0] if sell else elsewhere(ex.place_buy_exit, PE, 65))
    ON._reset_for_tests(), KC._reset_for_tests()
    br.fill(elsewhere(ex.place_sell_entry, PE, 1, 65)[0])
    LEGS.append((PE, "VET_V1", -65))
    pause(7200)
    KC.left("VET_V1", once=True)                                      # an earlier look has found the orders of before the restart
    text = KC.open_text("VET_V1")
    check("TC-ACCG-0284b sold, bought back, restarted, and sold again: the open one is named", text == "SELL 65 N24000PE", text)
    # its list of orders comes back empty after the restart
    br, ex = closed(sold=65)
    BT.note_order_owner("O-before", "ORB_V1", True)
    ON._reset_for_tests(), KC._reset_for_tests()
    br.get_orders, real, BT.app_order_ids = (lambda: []), BT.app_order_ids, lambda: {"O-before"}
    out = KC.left("ORB_V1", once=True)
    BT.app_order_ids = real
    BT._APP_ORDERS_OWNER.pop("O-before", None)
    check("TC-ACCG-0250c after a restart too an empty list of orders is no answer, when the app has sent some today", out == {"left": [], "known": False}, out)
    # the day file
    d = Path(tempfile.mkdtemp(dir=TMP))
    f = d / "app_orders.txt"
    real, BT._app_orders_file = BT._app_orders_file, lambda: (DAY[0], d / f"app_orders{DAY[0]}.txt")
    DAY = ["1"]
    try:
        BT.note_app_order("77001")
        BT.note_order_owner("77001", "ORB_V1", True)
        BT.note_order_owner("77002", "ORB_V1", False)
        f = d / "app_orders1.txt"
        t0 = time.time()
        while time.time() - t0 < 5 and (not f.exists() or f.read_text().count("\n") < 3):
            time.sleep(0.02)
        text = f.read_text()
        BT._APP_ORDERS_DAY[0] = ""
        got = BT.order_owners(), "77001" in BT.app_order_ids(), len(BT.app_order_ids())
        check("TC-ACCG-0251 whose order it was is kept in the day file and read again after a restart",
              got == ({"77001": ("ORB_V1", True), "77002": ("ORB_V1", False)}, True, 1), (got, text))
        check("TC-ACCG-0251b an older version reads the same file and still finds every order number", "77001" in {x.strip() for x in text.splitlines()}, text)
        DAY[0] = "2"
        check("TC-ACCG-0251c the next day starts empty", BT.order_owners() == {} and BT.app_order_ids() == set(), BT.order_owners())
    finally:
        BT._app_orders_file, BT._APP_ORDERS_DAY[0] = real, ""


def t_raw_positions():
    from app.execution.execution_router import ExecutionRouter
    from app.execution.zerodha_executor import ZerodhaOrderExecutor
    z = ZerodhaOrderExecutor.__new__(ZerodhaOrderExecutor)
    raw = {"net": [{"tradingsymbol": PE, "quantity": 0, "day_buy_quantity": 65, "day_sell_quantity": 65, "exchange": "NFO"}], "day": []}

    class Kite:
        def positions(self): return raw
    z._kite = lambda: Kite()
    r = ExecutionRouter(z)
    a = r.get_positions_raw_or_none(), KC._positions(r)
    z._kite = lambda: None
    KC._SEEN.clear()
    b = r.get_positions_raw_or_none(), KC._positions(r)

    def dead():
        raise RuntimeError("TokenException")
    Kite.positions = lambda self: dead()
    z._kite = lambda: Kite()
    KC._SEEN.clear()
    c = KC._positions(r)
    check("TC-ACCG-0252 what is flat by now stays in the broker's list, with what was bought and sold today",
          a[0] is raw and a[1]["flow"] == {PE: (65, 65)} and not a[1]["net"].get(PE), a)
    check("TC-ACCG-0252b no session, or a read that fails: not known, never an empty list", b == (None, None) and c is None, (b, c))


def t_every_strategy():
    legs = {"TMA_V1", "TMA_V2", "VET_V1", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2"}
    check("TC-ACCG-0253 every strategy with a KILL button has one leg per trade or several, and KILL knows which: a new one must be added here and in kill_check.py",
          set(KS.KILL_STRATEGIES) == set(KC.ONE_LEG) | legs and not set(KC.ONE_LEG) & legs, set(KS.KILL_STRATEGIES) ^ (set(KC.ONE_LEG) | legs))


if __name__ == "__main__":
    for fn in (t_notes, t_no_kill, t_no_new_trade, t_one_exit, t_second_trade, t_not_flat, t_next_morning, t_before, t_before_stop, t_before_legs, t_before_silent,
               t_left, t_left_orders, t_left_stops, t_left_unknown, t_others_between, t_names, t_part_closed, t_closing_rests, t_stop_fired, t_own_gtts, t_restart, t_raw_positions,
               t_every_strategy):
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
    print("\nALL KILL CHECK TESTS PASSED")
