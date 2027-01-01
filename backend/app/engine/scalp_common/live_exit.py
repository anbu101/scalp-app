# backend/app/engine/scalp_common/live_exit.py
#
# ── SCALP_EXIT_FILL_20261225 ── (DEF-267, DEF-300) how a LIVE trade of Scenic (SCALP_V3) or Scribe (SCALP_V5) is
# closed. Both have one bought option per trade with a stop order (GTT) at Kite, and both had the same fault: the stop
# order was taken off, the sale was sent, and whatever became of it the trade was marked closed. A sale that was
# refused or did not fill left the option open at Kite with no stop and with nobody watching.
#
# The rules (Harbor's since HA_EXIT_FILL_20261217):
#   * Only what was sold is booked. The row stays OPEN until all of it is sold.
#   * Never more is sold than this trade still holds: what its own stop order sold (or is selling) counts, what another
#     strategy holds in the same contract does not. A sale that is neither filled nor cancelled is remembered, and no
#     second one is sent while it can still fill.
#   * Another strategy (may) hold(s) the same contract: a sale the app did not send is this trade's exit only when it is that
#     of its own stop order: by the number Kite gives for it, or, while Kite has not named it, when that stop order is known
#     to have fired. A stop order taken off unfired sold nothing: then this trade sells its own lots (st.stop, _settled).
#   * Who tries again: an exit signal comes once, the end-of-day job runs once. So a trade whose closing did not get
#     through has a thread of its own (_keep) that goes on every PAUSE_S seconds, for at most TRIES failed sales in a
#     row, and never after the end of trading. After that it only looks (a sale by hand in Kite is booked). The stop order
#     is already off by then and is NOT set again: two sellers for one position is how it was sold twice (DEF-300).
#   * One closing at a time per trade (st.lock). close(wait=True), for the end-of-day job and KILL, answers when the
#     try is over; close(wait=False), for the thread that brings the prices, only starts the thread.
#   * After a restart: a note on disk (broker_truth.exit_intent_note, written before the stop order is touched) says
#     that a closing was going on. resume() goes on with it, after a look at today's orders.
#   * Not on Zerodha (Account 2, Angel One): positions, stop orders and the app's mark on an order cannot be read there, so
#     what is left after a sale without a confirmed fill is not known, and a second sale could open a new position. There: one
#     sale, then the trade is booked as v12.0.123 did, and a critical alert says where to look (_unconfirmed, ANGEL_ONE_TRY_20261226).
# PAPER does not come here.
#
# ── SAME_STRIKE_20270101 ── (DEF-439) closed_by_hand(), below, is for the other strategies too: Breaker, Outrider, Velvet, Tigris and
# Tigris 2 ask it before their own closing order goes out.
from __future__ import annotations

import threading
import uuid
from typing import Callable, Dict, Optional, Tuple

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import record_alert
from app.execution import broker_truth as BT
from app.execution import no_answer as NA                    # ── NO_ANSWER_20261228 ──
from app.execution.exit_order_driver import DEAD_STATUSES, drive_exit_order
from app.execution.fill_pick import order_ts
from app.utils import market_hours as MH

CHASE_S, REPEG_S, POLL_S, SETTLE_S = 25.0, 4.0, 1.0, 6.0      # one sale: moved to the buyers for 25 s, then taken back
PAUSE_S, TRIES = 15.0, 5
LOOK_S = 30.0                     # the pace once no more sales are sent
STOP_SALE_S = 5                   # a stop order has fired: how long to wait for Kite to show its sale
LOCK_S = 45.0                     # KILL / end of day: how long to wait for a closing that is under way
# after how many looks without a result the user gets a critical alert (15 s each; "gone" and "wait" are over
# within 150 s when nothing is wrong: broker_truth.flat_proven, CLAIM_TTL_S, the entry's own 50 s)
PAGE_AT = {"work": 2, "check": 8, "gone": 12, "wait": 12, "blind": 5, "book": 5}


def _spawn(fn: Callable[[], None], name: str) -> None:       # test seam
    threading.Thread(target=fn, daemon=True, name=name).start()


# ── SAME_STRIKE_20270101 BEGIN ── (DEF-439) Kite shows one line per contract for the whole account. Where another strategy holds the same
# contract, an exit could not see that the user had closed its lots in Kite already: it sent its whole quantity, and that took the
# other strategy's lots, or opened a naked position where the user had closed the whole line.
LAG_S, LOOKS = 2.0, 5                                         # Kite or a strategy's book may be a few seconds behind: how often to look
NOTHING_LEFT_WHY = ("Kite shows nothing of this contract any more, although another strategy holds it too in the app's books, and no order says why. NOT booked, and no "
                    "order sent: it would open a new position. Look at Positions and Orders in Kite; the app books it when this stays so for two minutes")
ONLY_SO_MANY_WHY = ("Kite showed only {} of it, and those are closed now. Nothing of it is left in Kite, so send no order for it by hand: that would open a new position. "
                    "The app books it when this stays so for two minutes")
_TOLD: set = set()                                            # what the user has been told already (an exit asks at every try)


def closed_by_hand(sid: str, ex, sym: str, short: bool, want: int, qty: int, *, entry_ts, entry_order_id=None, own_ids=(),
                   sleep: Callable, own_sales: bool = False) -> Tuple[int, Optional[float], list, Optional[int]]:
    """Asked just before a strategy's own closing order. want: what is still to be closed of the qty lots of this leg.
    -> (n, price, order ids, room)
      n     so many of them were closed in Kite by hand, at that price: count them, send no order for them. own_ids: orders by hand that
            are counted already. own_sales: count the strategy's own sales too (one that the app sent and was killed before it booked it).
      room  at most so many may be sent now: more would open a position the other way round. None: no limit is known.
    A contract that nobody else holds, or positions that cannot be read: (0, None, [], None), the exit goes as before. Costs one look at
    the positions; the lists of stops and orders are read only when lots are missing. What cannot be told apart is asked again for a few
    seconds, then the exit goes as before (but never beyond what the account still has), and the user is told. Never raises."""
    room = None
    try:
        if want <= 0 or not BT.LEDGER.shared(sym, sid):
            return 0, None, [], None
        sign, look = -1 if short else 1, 0

        def shown(rows) -> int:
            return sign * sum(int(p.get("quantity") or 0) for p in rows if str(p.get("tradingsymbol") or "") == str(sym) and BT._nrml(p))
        while True:
            look += 1
            rows = ex.get_open_positions_or_none()
            if rows is None:
                break
            net = shown(rows)
            held = BT.LEDGER.settled(sym, sid)
            if not held:                                      # None: another strategy is opening a trade here right now, nobody knows whose the lots are
                if net < want and look < (LOOKS if held is None else 2):
                    sleep(LAG_S)
                    continue
                # {}: the other one has booked its exit while we asked, so what Kite shows is all there is. Without this limit our whole
                # quantity went into a contract that the user had emptied. (It was read twice: the other one may have been on the other side.)
                return 0, None, [], (None if held is None else max(0, net))
            theirs = [sign * q for q in held.values()]
            room = None if any(q < 0 for q in theirs) else max(0, net)            # (one that holds the other side hides ours in the net)
            missing = want + sum(theirs) - net
            if missing <= 0:
                break
            n, px, ids = _outside(ex, sid, sym, short, want, entry_ts, entry_order_id, own_ids, net == 0)
            if n:
                _tell_by_hand(sid, sym, short, n, qty, want - n, px, ids)
                return n, px, ids, room
            mine, by_app, by_user = _closings(ex, sid, sym, short, entry_ts, entry_order_id, own_ids)
            if own_sales and mine:                            # sold, and not booked: the app was stopped in between
                q = min(want, missing, sum(x[1] for x in mine))
                v = sum(x[1] * x[2] for x in mine) / sum(x[1] for x in mine) * q
                n, px, ids, room = closed_by_hand(sid, ex, sym, short, want - q, qty, entry_ts=entry_ts, entry_order_id=entry_order_id,
                                                  own_ids=own_ids, sleep=sleep) if q < want else (0, None, [], room)
                write_audit_log(f"[{sid}][EXIT][SOLD_BEFORE] {sym}: {q} of {want} are closed by its own order(s) {[x[0] for x in mine]} of before")
                return q + n, (v + n * (px or 0)) / (q + n) or None, [x[0] for x in mine] + ids, room
            if not by_user and by_app >= missing:             # the others are closing theirs now, only their book is behind
                break
            if look >= (LOOKS if by_user else 2):
                rows = ex.get_open_positions_or_none() if room else None              # the lists took a moment: the other one may have sold the rest in it
                if rows is not None:
                    net = shown(rows)
                    room = min(room, max(0, net))
                _tell_unclear(sid, sym, short, net, want + sum(theirs), want if room is None else min(want, room))
                break
            sleep(LAG_S)
    except Exception as e:                                    # nothing in here may keep a position from being closed
        write_audit_log(f"[{sid}][EXIT][OUTSIDE_ERR] {sym}: {e!r}")
    return 0, None, [], room


def _outside(ex, sid: str, sym: str, short: bool, want: int, entry_ts, entry_order_id, own_ids, all_gone: bool) -> Tuple[int, Optional[float], list]:
    """broker_truth.closed_outside(), without one case that proves nothing: an order by hand for MORE than what is missing of ours while the
    account still has lots (closed_outside claims only an order that is not). Its other lots were somebody's, maybe of a strategy that has
    counted them and still lists them until its trade is finished: then ours are the ones that are left, and nobody would close them."""
    n, px, ids = BT.closed_outside(ex, sym, sid, short, want=want, entry_ts=entry_ts, entry_order_id=entry_order_id, own_ids=own_ids)
    if not n or not px or not (all_gone or all(BT.order_owners().get(str(i)) == (sid, False) for i in ids)):
        return 0, None, []
    return n, px, ids


def _closings(ex, sid: str, sym: str, short: bool, entry_ts, entry_order_id, own_ids) -> Tuple[list, int, int]:
    """Who has closed lots of this contract since the leg was opened: ([(order id, quantity, price)] of this strategy itself, the quantity of
    other orders of the app and of stop orders, the quantity of the user's own orders)."""
    fired = {str(r.get("order_id") or (r.get("order_result") or {}).get("order_id") or "")
             for g in BT.read_gtts(ex) or [] for r in [o.get("result") or {} for o in g.get("orders") or []]}
    book, ours, owners = BT.read_orders(ex) or [], BT.app_order_ids(), BT.order_owners()
    since = next((order_ts(o) for o in book if entry_order_id and str(o.get("order_id")) == str(entry_order_id)), None) or entry_ts or 0
    mine, by_app, by_user, counted = [], 0, 0, {str(i) for i in own_ids}
    for o in book:
        oid, n = str(o.get("order_id") or ""), int(o.get("filled_quantity") or 0)
        if (str(o.get("tradingsymbol") or "") != str(sym) or str(o.get("transaction_type") or "").upper() != ("BUY" if short else "SELL")
                or n <= 0 or oid in counted or (order_ts(o) or since) < since or not BT._nrml(o)):
            continue
        who, app = owners.get(oid), BT._app_tag(o)
        if app and who == (sid, False):
            mine.append((oid, n, float(o.get("average_price") or 0)))
        elif app or oid in fired or (oid in ours and who != (sid, False)):
            by_app += n
        else:
            by_user += n
    return mine, by_app, by_user


def _once(sid: str, sym: str, *what) -> bool:
    key = (MH._now_ist().date(), sid, sym, *what)
    new = key not in _TOLD
    _TOLD.add(key)
    return new


def _tell_by_hand(sid: str, sym: str, short: bool, n: int, qty: int, rest: int, px: float, ids) -> None:
    try:
        from app.config.strategy_display import codename
        msg = (f"{codename(sid)}: {n} of its {qty} {sym} were already {'bought back' if short else 'sold'} in Kite, not by the app, at ₹{px:.2f}. "
               + (f"The app closes only the other {rest}. " if rest else "The app sends no order for them and books that price. ")
               + "Another strategy still holds the same contract. Please check it in Kite.")
        write_audit_log(f"[{sid}][EXIT][CLOSED_IN_KITE] {msg}")
        if _once(sid, sym, *ids):
            record_alert("TMA_CLOSED_IN_KITE", msg, severity="warning", strategy_id=sid, mode="live", symbol=sym)
    except Exception:                                         # (what is counted stays counted)
        pass


def _tell_unclear(sid: str, sym: str, short: bool, net: int, of: int, sends: int) -> None:
    try:
        from app.config.strategy_display import codename
        msg = (f"{codename(sid)}: Kite shows only {max(0, net)} of the {of} {sym} that it and another strategy hold together. The app cannot tell whose "
               "lots are missing. " + (f"It {'buys back' if short else 'sells'} {sends} now. " if sends else "It sends no order, because that would open a new position. ")
               + "Please check this contract in Kite: it may have to be corrected there by hand.")
        write_audit_log(f"[{sid}][EXIT][UNCLEAR] {msg}")
        if _once(sid, sym, net, of):
            record_alert("RECONCILE_NEEDED", msg, severity="warning", strategy_id=sid, mode="live", symbol=sym)
    except Exception:
        pass
# ── SAME_STRIKE_20270101 END ──


class _Closing:
    """One trade that is being closed."""

    def __init__(self, tid: str, reason: str, day):
        self.tid, self.reason, self.day = tid, reason, day
        self.lock = threading.Lock()
        self.kept = False                                    # its thread is running
        self.selling = True                                  # False: no more sales, only looks
        self.first = self.fresh = True
        self.fills: Dict[str, Tuple[int, float, bool]] = {}  # order id -> (sold, price, a sale of the app?)
        self.at_work: Dict[str, Tuple[int, bool]] = {}       # order id -> (quantity, a sale of the app?): may still fill
        self.unsure: Optional[Tuple[str, float]] = None      # (mark of a sale nobody has an answer to, check it from)
        self.have: Optional[int] = None                      # less was bought than the row says
        self.stop_off: Optional[str] = None                  # the stop order that is known to be gone
        # what became of it. "off": Kite shows that it has not fired; "fired": it has, its sale is not found yet; "known": its sale is in
        # fills / at_work, or there was none; None: not known
        self.stop: Optional[str] = None
        self.fails = 0
        self.asked = self.asked_told = False                 # Angel One only: its one sale may have been sent; the user knows
        self.tried = False                                   # a try has failed: the user knows, and may sell it by hand
        self.looks: Dict[str, int] = {}
        self.last = ""                                       # the kind of trouble the last try met
        self.told: set = set()

    def again(self, day=None) -> None:
        """Somebody asks for it anew (end of day, KILL, the next day): the count starts again."""
        self.selling, self.first, self.fails, self.looks, self.told = True, True, 0, {}, set()
        if day is not None and day != self.day:              # orders live one day
            self.day, self.at_work, self.unsure, self.stop_off, self.stop = day, {}, None, None, None


class LiveExit:
    """read(trade id) -> None or {"open", "paper", "symbol", "qty", "gtt", "order_id", "entry_ts", "legs"} (legs: the prices
    of the stop order). book(trade id, price, order id, reason, by_stop): closes the row and tells the user; by_stop: no
    sale of the app had a part in it. sell(symbol, quantity) -> order id: the manager's own, next to where it tells the user of
    the exit. clock(): the module `time` of the manager (its tests replace it)."""

    def __init__(self, sid: str, executor: Callable, clock: Callable, read: Callable, sell: Callable, book: Callable):
        from app.config.strategy_display import codename
        self.sid, self.name = sid, codename(sid)
        self._ex, self._time, self._read, self._send, self._book_row = executor, clock, read, sell, book
        self.run = uuid.uuid4().hex
        self._mx = threading.Lock()
        self._all: Dict[str, _Closing] = {}

    # ── asked by the strategy ──────────────────────────────────────────

    def closing(self, tid) -> bool:
        """This trade is being closed, or its closing has given up for today."""
        st = self._all.get(str(tid))
        return st is not None and st.day == MH._now_ist().date()

    def close(self, tid, reason: str, wait: bool = True) -> None:
        tid, day = str(tid), MH._now_ist().date()
        with self._mx:
            st = self._all.get(tid)
            new = st is None or (st.day != day and not st.kept)
            if st is None:
                st = self._all[tid] = _Closing(tid, reason, day)
            elif new:
                st.again(day)
                st.reason = reason
        if not wait:
            if new:
                self._start(st, now=True)
            return
        if not st.lock.acquire(timeout=LOCK_S):
            self._log(f"[BUSY] {tid} reason={reason}: another closing of it has not ended after {LOCK_S:.0f}s")
            return
        try:
            if not new:
                st.again()
            done = self._go(st)
        finally:
            st.lock.release()
        if not done:
            self._start(st, now=False)

    def resume(self) -> None:
        """The app has just started: go on with a closing that an earlier run had begun."""
        for tid, rec in BT.exit_intents(self.sid).items():
            row = self._read(tid)
            if not row or not row["open"] or row["paper"]:
                BT.exit_intent_done(self.sid, tid)
                continue
            self._log(f"[RESUME] {tid} {row['symbol']}: an earlier run of the app was closing it")
            with self._mx:
                st = self._all[tid] = _Closing(tid, rec.get("reason") or "MANUAL", MH._now_ist().date())
                st.first, st.tried = False, True
            self._start(st, now=True)

    # ── the thread that goes on ────────────────────────────────────────

    def _start(self, st: _Closing, now: bool) -> None:
        with self._mx:
            if st.kept:
                return
            st.kept = True
        _spawn(lambda: self._keep(st, now), f"{self.sid.lower()}-close-{st.tid[:8]}")

    def _keep(self, st: _Closing, now: bool) -> None:
        try:
            while True:
                if not now:
                    self._time().sleep(PAUSE_S if st.selling else LOOK_S)
                now = False
                with st.lock:
                    over = None if st.first else self._over(st)      # (first: a signal of just now; not after a restart)
                    st.selling = st.selling and not over
                    if self._go(st):
                        return
                    if over:
                        self._tell_over(st, over)
                        return
        except Exception as e:
            self._log(f"[THREAD_ENDED] {st.tid} ERR={e!r}")
            self._page(f"{self.name}: closing its open trade has stopped because of a fault in the app ({e}). Look in Kite whether "
                       f"it is still open. If so, close it there and delete its stop order (GTT) if it has one.")
        finally:
            st.kept = False

    def _over(self, st: _Closing) -> Optional[str]:
        """Why no more orders make sense today, or None."""
        if not MH.is_market_open():
            return "the market is closed"
        try:
            from app.risk import gap_risk as GR
            sym = self._read(st.tid)["symbol"]
            exp, now = GR._listed_expiry(sym) or (GR.parse_symbol(sym) or {}).get("expiry"), MH._now_ist()
        except Exception:
            return None
        if exp and (exp < now.date() or (exp == now.date() and now.time() >= MH.FNO_EXPIRY_CLOSE)):
            return "this contract expires today and stopped trading at 15:30"
        return None

    # ── one try ────────────────────────────────────────────────────────

    def _go(self, st: _Closing) -> bool:
        """One try, st.lock held. True: the trade is closed."""
        try:
            got = self._try(st)
        except Exception as e:                               # never lose the trade over a fault in here
            got = ("sale", f"{e}")
            self._log(f"[ERR] {st.tid} {e!r}")
        st.first = False
        st.tried = st.tried or got is not None
        if got and got[0] != "book" and st.asked:            # ── ANGEL_ONE_TRY_20261226 ──
            got = self._unconfirmed(st, got[1])
        if got is None:
            with self._mx:
                if self._all.get(st.tid) is st:
                    del self._all[st.tid]
            return True
        self._tell(st, *got)
        return False

    # ── ANGEL_ONE_TRY_20261226 BEGIN ── (DEF-267)
    @staticmethod
    def _one_try(ex) -> bool:
        """A broker where it cannot be seen what a sale without an answer, or the stop order, has sold."""
        return getattr(ex, "broker", "ZERODHA") != "ZERODHA"

    def _unconfirmed(self, st: _Closing, why: str) -> Optional[Tuple[str, str]]:
        """Its one sale has no confirmed fill: tell the user, book the trade, send nothing more."""
        try:
            if not st.asked_told:
                what = self._what(st)[0]
                self._log(f"[ONE_TRY] {st.tid} {what}: not confirmed ({why}), booked, no second sale")
                self._page(f"{self.name}: the sale of {what} could not be confirmed at Angel One ({why.replace('Kite', 'Angel One')}). The "
                           f"app sends no second one and has booked the trade as closed. Look at Orders and Positions at Angel One now. If a "
                           f"sale still waits there, cancel it. If the position is still open, sell it there. Then delete its stop order (GTT) if it has one.")
                st.asked_told = True
            return self._book(st, self._read(st.tid))
        except Exception as e:
            return "book", str(e)
    # ── ANGEL_ONE_TRY_20261226 END ──

    @staticmethod
    def _left(st: _Closing, row: dict) -> int:
        return (row["qty"] if st.have is None else st.have) - sum(f[0] for f in st.fills.values())

    def _try(self, st: _Closing) -> Optional[Tuple[str, str]]:
        """None: closed. Else (what kind of trouble, why)."""
        row = self._read(st.tid)
        if not row or not row["open"]:
            BT.exit_intent_done(self.sid, st.tid)
            return None
        if self._left(st, row) <= 0:                         # sold; only the book was not written
            return self._book(st, row)
        ex, sym, qty, t = self._ex(), row["symbol"], row["qty"], self._time()
        if self._one_try(ex) and not st.asked:               # ── ANGEL_ONE_TRY_20261226 ── an earlier run may have sent the sale
            st.asked = (BT.exit_intents(self.sid).get(st.tid) or {}).get("run", self.run) != self.run
        if st.asked:
            return "sale", "the app was restarted while it was closing this trade"
        if not st.first and self._orders(ex, row) is None and BT.read_positions(ex) is None:
            return "blind", "Kite cannot be reached"         # not a failed sale, and no reason to touch anything

        rec = BT.exit_intents(self.sid).get(st.tid)
        if rec is None or rec.get("run") != self.run:        # on disk before anything changes at Kite
            if rec:
                st.unsure = (rec.get("tag"), float(rec.get("ts") or 0) + 60)
            BT.exit_intent_note(self.sid, st.tid, sym, "SELL", qty, st.reason, now=(BT.INTENT_CLOCK or t.time)(), run=self.run)
        self._stop_order_off(ex, st, row)
        orders = self._orders(ex, row)
        if st.unsure:
            tag, since = st.unsure
            o = next((o for o in orders or [] if tag and str(o.get("tag") or "") == tag), None)
            if o:
                self._mine(st, o.get("order_id"), int(o.get("quantity") or qty), True)
            elif orders is None or (BT.INTENT_CLOCK or t.time)() < since:
                return "check", ("Kite's list of orders cannot be read" if orders is None else
                                 "the app was restarted while it was closing this trade, and takes up to a minute to make sure that "
                                 "no sale of it is on its way")
            st.unsure = None
        today = {str(o.get("order_id") or "") for o in orders or []}
        if orders is not None and str(row["order_id"]) not in today:             # bought on an earlier day …
            for oid in [o for o, (_, app) in st.at_work.items() if not app and o not in today]:
                del st.at_work[oid]                          # … and its stop order fired then: Kite no longer shows what that
                st.stop = "fired"                            # sold, and nothing of it waits today: the positions tell
        shared = BT.LEDGER.shared(sym, self.sid)
        by_others, unclear = self._look(ex, st, row, orders, shared)

        if st.at_work:
            room, extra = self._left(st, row) + sum(st.fills[o][0] for o in st.at_work if o in st.fills), []
            for oid, (n, _) in st.at_work.items():
                if n > room:
                    extra.append(oid)
                else:
                    room -= n
            for oid in sorted(st.at_work, key=lambda o: o not in extra):         # what is too much is cancelled first
                self._follow(ex, st, sym, oid, 0.0 if oid in extra or st.looks.get("work") else CHASE_S)
            if self._left(st, row) <= 0 and not st.at_work:
                return self._book(st, row)
            if st.at_work:
                return "work", ", ".join(st.at_work)

        if st.stop == "fired" and orders is None:            # its sale IS the closing, or it was refused: only the orders tell
            return "check", "its stop order at Kite has fired, and Kite's list of orders cannot be read to see what it sold"
        own, net, others = self._own(ex, sym)
        shared = shared or others != 0
        named = self._other_stops(ex, row) if by_others else set()
        by_others.sort(key=lambda x: x[1] in named)          # (another stop order's sale is the last that can be this trade's)
        if shared and not st.tried and st.stop != "fired" and not self._one_try(ex) and any(x[1] not in named for x in by_others):
            self._count_by_hand(ex, st, row)                 # ── SAME_STRIKE_20270101 ── (DEF-439) on the first try too
            if self._left(st, row) <= 0:
                return self._book(st, row)
            own, net, others = self._own(ex, sym)
        if shared:                                           # whose sale it was cannot be seen, unless its own stop order fired
            by_hand = st.tried and st.stop != "fired" and any(x[1] not in named for x in by_others)
            by_others = self._stop_sale(row, by_others) if st.stop == "fired" else []
        if own is not None and own >= self._left(st, row) and by_others:
            t.sleep(2.0)                                     # a sale of a moment ago: the positions may be behind it
            own, net, others = self._own(ex, sym)
        unclear = unclear or bool(by_others) or orders is None
        if own is None:                                      # positions unreadable: only the stop order's own sale counts
            by_others = self._stop_sale(row, [x for x in by_others if x[1] not in named])
        short = self._left(st, row) - (own or 0)
        for _, oid, n, px in by_others:
            if short > 0:
                st.fills[oid] = (min(n, short), px, False)
                st.stop = "known" if st.stop == "fired" else st.stop
                self._claim(oid)
                short -= min(n, short)
        if self._left(st, row) <= 0:
            return self._book(st, row)
        if own is not None and own < self._left(st, row) and row["order_id"]:
            e = self._fill_of(ex, row["order_id"])
            s = str(e.get("status") or "").upper()
            if s in DEAD_STATUSES and 0 < int(e.get("filled_qty") or 0) < qty:
                st.have = int(e["filled_qty"])
                self._log(f"[PART_ENTRY] {st.tid} {sym}: only {st.have} of {qty} were bought")
                if self._left(st, row) <= 0:
                    return self._book(st, row)
            elif s and s not in DEAD_STATUSES and s != "COMPLETE":
                return "wait", "its entry order is still open at Kite"
            elif ((s == "COMPLETE" or (not s and row["order_id"] not in BT.app_order_ids()))        # (bought on an earlier day)
                  and net >= self._left(st, row) and (self._settled(st, row) if shared else not unclear)):
                # Bought, and its stop order did not sell it: it is there. The other strategy's lots are counted too early (its
                # order is on its way: CLAIM_TTL_S) or are sold already and not booked yet; they do not hold this sale up.
                if not (shared and by_hand):
                    own = self._left(st, row)
                elif own <= 0:                               # … but the user was told to sell it in Kite, and somebody did
                    return "check", ("another strategy holds the same contract and some of it was sold in Kite by hand; the app cannot "
                                     "see whose that was. It is clear once the other strategy has closed its trade")
        n = self._left(st, row) if own is None else min(own, self._left(st, row))
        if n <= 0:
            if net == 0 and others == 0 and BT.flat_proven(ex, sym, self.sid, False, not_before_ts=row["entry_ts"], clock=t.time,
                                                           log=write_audit_log):
                return self._book(st, row)
            return "gone", ("" if not others else f" beyond the {abs(others)} that another strategy holds" if others > 0 else "")
        if not st.selling:
            return "stopped", ""
        return self._sell(ex, st, row, n)

    def _count_by_hand(self, ex, st: _Closing, row: dict) -> None:
        """── SAME_STRIKE_20270101 ── (DEF-439) Another strategy holds the contract too, and somebody has sold some of it in Kite. What is
        proven to be of this trade counts as sold; before, the first try sold its whole quantity once more, out of the other's lots."""
        sym, want = row["symbol"], self._left(st, row)
        for look in (1, 2):
            n, px, ids = _outside(ex, self.sid, sym, False, want, row["entry_ts"], row["order_id"], list(st.fills), self._own(ex, sym)[1] == 0)
            if n:
                for i, oid in enumerate(ids):                # (all of it under the first order; the others are only known)
                    st.fills[str(oid)] = (0 if i else n, px, False)
                _tell_by_hand(self.sid, sym, False, n, row["qty"], want - n, px, ids)
                return
            if look == 1:
                self._time().sleep(LAG_S)                    # a sale of a moment ago: the positions may be behind it

    def _sell(self, ex, st: _Closing, row: dict, n: int) -> Optional[Tuple[str, str]]:
        sym = row["symbol"]
        st.asked = self._one_try(ex)                         # ── ANGEL_ONE_TRY_20261226 ──
        try:
            oid = BT.send_exit_once(self.sid, st.tid, ex, symbol=sym, txn="SELL", qty=n, reason=st.reason, run=self.run,
                                    place=lambda: self._send(sym, n), log=write_audit_log)
            if not oid or str(oid) == "None":
                raise RuntimeError("Kite gave no order number")
        except Exception as e:
            self._log(f"[SALE_NOT_SENT] {st.tid} {sym} qty={n} ERR={e!r}")
            if type(e).__name__ == "CloseRefused":           # (strategy_executor) KILL's own sale is ahead of this one
                return "wait", "KILL is closing it"
            tag = (BT.exit_intents(self.sid).get(st.tid) or {}).get("tag")
            o, _ = BT.find_tagged(ex, tag)                   # it may have reached Kite all the same
            if o is None:
                st.unsure = (tag, 0.0) if tag else None      # looked for once more before the next sale
                if isinstance(e, NA.NotKnownYet):            # ── NO_ANSWER_20261228 ── (DEF-369) nothing was sent: that is no failed sale
                    return "check", "Zerodha gave no answer to the first sale, and it takes up to a minute to make sure that it did not arrive"
                return "sale", str(e)
            oid = o.get("order_id")
        self._log(f"[SALE] {st.tid} {sym} qty={n} reason={st.reason} order={oid}")
        self._mine(st, oid, n, True)
        r = self._follow(ex, st, sym, str(oid), CHASE_S)
        if str(oid) in st.at_work:
            return "work", str(oid)
        if self._left(st, row) <= 0:
            return self._book(st, row)
        if str(oid) in st.fills:                             # part of it: that is progress
            st.fails = 0
            return ("gone", "") if r.outcome == "FILLED" else ("sale", f"only {st.fills[str(oid)][0]} of {n} found a buyer")
        return "sale", r.message or ("no buyer at the price" if r.status == "CANCELLED" else f"Kite: {r.status}")

    def _follow(self, ex, st: _Closing, sym: str, oid: str, chase_s: float):
        """Follow one order to its end. Whatever it sold is written down; it stays in at_work while it may still fill."""
        t = self._time()
        n, app = st.at_work[oid]
        r = drive_exit_order(ex, oid, symbol=sym, side="SELL", chase_s=chase_s, repeg_every_s=REPEG_S, poll_s=POLL_S,
                             settle_s=SETTLE_S, repeg=chase_s > 0, log=write_audit_log, sleep=t.sleep, clock=t.time)
        sold = int(r.filled_qty or 0) or (n if r.outcome == "FILLED" else 0)
        if sold:
            px = float(r.avg_price or 0) or self._num(lambda: ex.get_last_avg_price(oid)) or self._num(lambda: ex.resolve_ltp(sym))
            st.fills[oid] = (sold, px, app)
        if r.outcome != "UNRESOLVED":
            st.at_work.pop(oid)
        self._log(f"[ORDER] {st.tid} {sym} order={oid} {r.outcome} status={r.status} sold={sold} of {n} avg={r.avg_price}")
        return r

    def _book(self, st: _Closing, row: dict) -> Optional[Tuple[str, str]]:
        """All of it is sold: close the row at the average of the real sales."""
        ex = self._ex()
        now = self._read(st.tid) or row
        if now["gtt"] and now["gtt"] != st.stop_off:         # linked by the entry while the sale was going on
            self._stop_order_off(ex, st, now)
        sold = [f for f in st.fills.values() if f[1] > 0]
        n = sum(f[0] for f in sold)
        px = round(sum(f[0] * f[1] for f in sold) / n, 4) if n else self._num(lambda: ex.resolve_ltp(row["symbol"])) or None
        try:
            self._book_row(st.tid, px, next(reversed(st.fills), None), st.reason,
                           not st.asked and not any(f[2] for f in st.fills.values()))
            if (self._read(st.tid) or {}).get("open"):
                raise RuntimeError("the row is still open")
        except Exception as e:
            self._log(f"[BOOK_FAIL] {st.tid} ERR={e!r}")
            return "book", str(e)
        BT.exit_intent_done(self.sid, st.tid)
        return None

    # ── what Kite shows ────────────────────────────────────────────────

    def _own(self, ex, sym: str):
        """(lots Kite shows that are this strategy's, all lots, other strategies' lots). None: the positions cannot be read."""
        pos = BT.read_positions(ex)
        others = BT.LEDGER.others(sym, self.sid)
        if pos is None:
            return None, None, others
        net = int(pos.get(sym, 0))
        return max(0, min(net, net - (others or 0))), net, others

    def _orders(self, ex, row: dict) -> Optional[list]:
        """Kite's orders of today; None: cannot be read. (Without a login the list is empty: then today's own entry is missing.)"""
        try:
            out = ex.get_orders()
        except Exception:
            return None
        return None if out is None or (not out and row["order_id"] in BT.app_order_ids()) else list(out)

    def _look(self, ex, st: _Closing, row: dict, orders: Optional[list], shared: bool) -> Tuple[list, bool]:
        """Every sale of this contract since the entry that is not known yet. Its own go to at_work: those of an earlier run of
        the app, and a waiting one of its stop order. Returned, oldest first: filled ones the app did not send (the stop order,
        by hand), as (time, order id, sold, price); and whether there is a filled one that another strategy has counted as its own
        without having sent it (it could have been this trade's). The strategy may have bought this contract again seconds after
        the sale of its trade before: what was sold before this trade's own entry order (or in the same second: no exit comes that
        early) is never this trade's. Kite's clock against Kite's; only without that order the app's clock, with some slack."""
        out, rest, unclear, ours, owner = [], [], False, BT.app_order_ids(), BT.order_owners()
        entry = next((order_ts(o) for o in orders or [] if str(o.get("order_id") or "") == str(row["order_id"])), None)
        since = entry or (row["entry_ts"] or 0) - 6
        for o in orders or []:
            oid, ts = str(o.get("order_id") or ""), order_ts(o)
            if (str(o.get("tradingsymbol") or "") != row["symbol"] or str(o.get("transaction_type") or "").upper() != "SELL"
                    or not oid or oid in st.fills or oid in st.at_work or (ts and ts <= since)):
                continue
            s, n = str(o.get("status") or "").upper(), int(o.get("quantity") or 0)
            if oid in owner or oid in ours:
                if st.fresh and owner.get(oid) == (self.sid, False):
                    self._mine(st, oid, n, True)
                unclear = unclear or (oid not in owner and s == "COMPLETE")
            elif s == "COMPLETE":
                px, n = float(o.get("average_price") or 0), int(o.get("filled_quantity") or n)
                if px > 0 and n > 0:
                    out.append((ts or 0, oid, n, px))
            elif s not in DEAD_STATUSES and s and row["gtt"] and n == row["qty"] and self._near(row, float(o.get("price") or 0)):
                rest.append((oid, n))
        if rest and st.stop != "fired" and not shared:       # more lots than this trade's: somebody else's sale, then
            shared = (self._own(ex, row["symbol"])[1] or 0) > self._left(st, row)
        for oid, n in rest[:1] if shared else rest:
            if not shared or st.stop == "fired":
                self._mine(st, oid, n, False)
                st.stop = "known" if st.stop == "fired" else st.stop
        if orders is not None:
            st.fresh = False
        return sorted(out), unclear

    def _stop_sale(self, row: dict, sales: list) -> list:
        """The one of these filled sales that can be its stop order's, by quantity and price."""
        return [x for x in sales if row["gtt"] and x[2] == row["qty"] and self._near(row, x[3], done=True)][:1]

    @staticmethod
    def _other_stops(ex, row: dict) -> set:
        """The sales that Kite lists under other stop orders than this trade's (list unreadable or late: none, until the next look)."""
        out = {str((o.get("result") or {}).get("order_id") or ((o.get("result") or {}).get("order_result") or {}).get("order_id"))
               for g in BT.read_gtts(ex) or [] if str(g.get("id")) != str(row["gtt"]) for o in g.get("orders") or []}
        return out - {"None"}

    @staticmethod
    def _settled(st: _Closing, row: dict) -> bool:
        """Is it known what its own stop order sold? (What it sold is in st.fills.)"""
        return not row["gtt"] or st.stop in ("off", "known")

    @staticmethod
    def _near(row: dict, px: float, done: bool = False) -> bool:
        """Is this the price of a sale of its stop order? (the band of broker_truth.blind_stop_orders; a filled one may be higher)"""
        return any(leg * 0.75 <= px and (done or px <= leg * 1.10) for leg in row["legs"] if leg)

    def _stop_order_off(self, ex, st: _Closing, row: dict) -> None:
        """Take the stop order off first, so that it cannot sell beside the app. If it had fired, its sale IS the closing."""
        gid, sym, qty, t = row["gtt"], row["symbol"], row["qty"], self._time()
        if not gid or (st.stop_off == gid and st.stop in ("off", "known")):
            return
        again = st.stop_off == gid                           # it is gone, only what it sold is still looked for
        if not again:
            gone, state = True, None
            try:
                if hasattr(ex, "cancel_gtt_verified"):
                    gone = ex.cancel_gtt_verified(gid)
                else:
                    ex.cancel_gtt(gid)
                state = ex.gtt_last_state(gid) if hasattr(ex, "gtt_last_state") else None
            except Exception as e:                           # nothing in here may keep the position from being sold
                self._log(f"[STOP_CANCEL_WARN] {st.tid} gtt={gid} ERR={e!r}")
            if gone:
                st.stop_off = gid
            elif "armed" not in st.told:
                st.told.add("armed")
                self._log(f"[STOP_STILL_ARMED] {st.tid} gtt={gid}")
                self._page(f"{self.name}: its stop order {gid} on {sym} could not be cancelled and is still active at Kite. The trade "
                           f"is being closed now. DELETE THIS STOP ORDER in Kite (GTT tab), or it can sell a second time.")
            st.stop = "fired" if state == "triggered" else None if state in (None, "unreadable", "unknown") else "off"
            if state not in (None, "triggered"):
                return
        for _ in range(STOP_SALE_S if st.stop == "fired" and not again else 1):
            rows = BT.read_gtts(ex)
            g = next((g for g in rows or [] if str(g.get("id")) == str(gid)), None)
            if rows is not None and str((g or {}).get("status") or "").lower() != "triggered":
                st.stop = st.stop or "off"                   # (seen as fired and gone from the list since: it stays "fired")
                return
            if rows is not None:
                st.stop = "fired"
            # not named yet: a waiting sale of this quantity, but not where it can be another strategy's (_look asks for the price)
            shared = BT.LEDGER.shared(sym, self.sid)
            ids = BT.fired_gtt_orders(ex, gid, **({} if shared else dict(symbol=sym, short=False, qtys=(qty,)))) or []
            for oid in ids:
                if oid not in st.fills:
                    self._mine(st, oid, qty, False)
            if ids or any(str(((o.get("result") or {}).get("order_result") or {}).get("status") or "").lower() in ("failed", "rejected")
                          for o in (g or {}).get("orders") or []):
                st.stop = "known"
                return
            t.sleep(1.0)

    def _mine(self, st: _Closing, oid, n: int, app: bool) -> None:
        st.at_work[str(oid)] = (n, app)
        self._claim(str(oid))

    def _claim(self, oid: str) -> None:
        """This sale belongs to this trade: no other strategy counts it, and it is known after a restart."""
        BT.claim_orders([oid])
        BT.note_order_owner(oid, self.sid, False)

    @staticmethod
    def _fill_of(ex, oid) -> dict:
        try:
            return ex.get_order_fill(oid) or {}
        except Exception:
            return {}

    @staticmethod
    def _num(fn) -> float:
        try:
            return float(fn() or 0)
        except Exception:
            return 0.0

    # ── what the user hears ────────────────────────────────────────────

    def _log(self, msg: str) -> None:
        write_audit_log(f"[{self.sid}][EXIT]{msg}")

    def _page(self, msg: str) -> None:
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": "error", "strategy_id": self.sid, "mode": "LIVE"})
        except Exception as e:
            self._log(f"[ALERT_FAIL] {e!r}")

    def _what(self, st: _Closing) -> Tuple[str, str]:
        """("65 NIFTY…", what protects it)"""
        row = self._read(st.tid) or {"symbol": "its option", "qty": 0, "gtt": None}
        guard = ("It has no stop order at Kite" if not row["gtt"] else
                 "Its stop order at Kite has fired already" if st.stop in ("fired", "known") else
                 "Its stop order at Kite has already been taken off" if st.stop_off == row["gtt"] else
                 "Its stop order at Kite could not be confirmed as cancelled: if you sell the position yourself, delete it there too")
        return f"{self._left(st, row)} {row['symbol']}", guard

    def _tell(self, st: _Closing, kind: str, why: str) -> None:
        """A bell the first time, a critical alert when it lasts; never the same twice for one closing."""
        st.last = kind
        what, guard = self._what(st)
        # ── CLOSE_WORDS_20261225 ── a stop order that may still be there does protect it
        off = "could not be confirmed" not in guard
        only_app, bare, too = (", so nothing but the app protects it now", ": nothing protects it", "") if off else ("", "", " and delete its stop order (GTT)")
        self._log(f"[NOT_CLOSED] {st.tid} {what}: {kind} {why}")
        if kind == "stopped":
            return
        if kind == "sale":
            st.fails += 1
            page = st.fails >= TRIES
            st.selling = st.selling and not page
        else:
            st.looks[kind] = st.looks.get(kind, 0) + 1
            page = st.looks[kind] >= PAGE_AT[kind]
        bell, call = {
            "sale": (f"{self.name}: {what} could not be sold yet ({why}). {guard}{only_app}. The app tries "
                     f"again every {PAUSE_S:.0f} seconds, up to {TRIES} times in a row. Look at it in Kite.",
                     f"{self.name}: {what} is STILL OPEN. {TRIES} sales in a row did not go through (the last: {why}) and the app sends no "
                     f"more. {guard}{bare}. Sell it in Kite now, or press KILL on the {self.name} card, which tries once "
                     f"more. Once it is sold in Kite the app sees that and closes the trade by itself."),
            "work": (f"{self.name}: a sale of {what} is neither filled nor cancelled at Kite ({why}). It may still fill, so no second one is "
                     f"sent and the trade stays open in the app. The app looks again every {PAUSE_S:.0f} seconds.",
                     f"{self.name}: a sale of {what} is still neither filled nor cancelled at Kite ({why}). {guard}. Look at that order in "
                     f"Kite. If you cancel it there, the app sends a new sale by itself."),
            "check": (f"{self.name}: {what} is not closed yet: {why}. The app sends no sale until it knows, and looks again every "
                      f"{PAUSE_S:.0f} seconds.",
                      f"{self.name}: {what} is still not closed in the app: {why}. {guard}. Look in Kite: if it is still there and no "
                      f"sale of it is waiting, sell it there; the app then closes the trade by itself."),
            "gone": (f"{self.name}: Kite does not show its {what}{why}, and no sale explains it. Nothing is sold and the trade stays open in "
                     f"the app while it looks again.",
                     f"{self.name}: Kite still does not show its {what}{why}, and no sale explains it. The app sells nothing, because that "
                     f"could sell what is not this trade's. Look in Kite: if it is still there, sell it there{too}; the app then closes the trade."),
            "blind": (f"{self.name}: {what} is not sold yet: Kite cannot be reached. The app goes on as soon as it can.",
                      f"{self.name}: {what} is STILL OPEN and Kite cannot be reached. {guard}{bare}. Sell it in Kite, or "
                      f"check the app's Zerodha login: the app sells it as soon as it is back."),
            "wait": (None, f"{self.name}: {what} is still open: {why}. {guard}. Look at it in Kite."),
            "book": (f"{self.name}: its trade is sold, but the trade book could not be written ({why}). The app tries again.",
                     f"{self.name}: its trade is sold at Kite but still shows as open in the app: the trade book could not be written "
                     f"({why}). Restart the app. Nothing has to be done in Kite."),
        }[kind]
        if page and (kind, "page") not in st.told:
            st.told.add((kind, "page"))
            self._page(call)
        elif bell and not page and kind not in st.told:
            st.told.add(kind)
            try:
                record_alert("RECONCILE_NEEDED", bell, severity="error", strategy_id=self.sid, symbol=self._sym(st), mode="live")
            except Exception:
                pass

    def _sym(self, st: _Closing) -> str:
        return str((self._read(st.tid) or {}).get("symbol") or "")

    def _tell_over(self, st: _Closing, why: str) -> None:
        what, guard = self._what(st)
        self._log(f"[OVER] {st.tid} {what}: {why}")
        if st.last in ("check", "gone", "work", "blind"):    # ── ANGEL_ONE_TRY_20261226 ── (the words only) not known, so not said
            self._page(f"{self.name}: {what} may still be open: the app cannot tell, and {why}. The app sends no more orders for it today. "
                       + ("If it is open, the exchange settles it. Check the result in Kite." if "expires" in why else
                          f"{guard}. Look in Kite. If it is still there, sell it there when the market opens."))
            return
        self._page(f"{self.name}: {what} is STILL OPEN and {why}. The app sends no more orders for it today. "
                   + ("The exchange settles it. Check the result in Kite." if "expires" in why else
                      f"{guard}{': nothing protects it overnight' if 'could not be confirmed' not in guard else ''}. Look at it in Kite, and sell it there when the market opens."))
