# backend/app/execution/no_answer.py
#
# ── NO_ANSWER_20261228 ── (TD-396, DEF-369) an order to which the broker said neither yes nor no.
#
# WHAT WAS WRONG: when Kite's order system does not answer in time, the relay hands that on as 502 with
# kite_exception = NetworkException ("please check the order book"). The app took it for a refusal. The order could be in
# the market all the same: a trade that nobody watched, or an exit that the strategy sent a second time. (Angel One: an
# order whose answer was lost went out again through the next relay, and once more directly.)
#
# THE RULE NOW, for every strategy but Sphinx, Beacon and Ember (they follow their orders themselves: instance_guard.order_tag(follow=True)):
#   * the order is looked for in the broker's list of today. There → it IS the answer, and the strategy goes on with it.
#   * not there → it is not sent again, the user gets a critical alert, and a watch goes on looking for three minutes.
#   * an ENTRY that turns up after its strategy has given it up is cancelled, or, if it has filled, the user is told.
#     A sale that opens a short is looked for a whole minute first: its hedge must not be sold while it may still come.
#   * an EXIT: the strategy tries again, as after any failure. That next try is asked here first (there()): the first
#     order has turned up → the strategy gets that one; nobody knows yet → nothing is sent; a list that could be read has
#     not shown it for one minute → a new one goes out. Never sent again would leave a position open, sent again at once
#     could close it twice: one minute lies between, the same as after a restart (broker_truth.send_exit_once).
#   * two strategies never try an exit twice (ONE_SHOT), nor is an unwind after a failed entry tried again (last_try()).
#     There the call itself waits until it is known. Before it sends a second one it looks at the position: the alert has
#     sent the user to Kite, who may have closed it by hand meanwhile. (Every other exit looks before each of its tries.)
# A clear refusal (margin, wrong input, expired session, too many requests) never comes here. Nor does an order whose
# RELAY did not answer: that is ORDER_ONCE_20261115 (zerodha_executor.py), as before.
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional, Tuple

# what the executors call their orders → how long the call itself goes on looking before it gives up (seconds)
OPENS = {"BUY": 10.0, "SELL_ENTRY": 66.0}
CLOSES = ("BUY_EXIT", "SELL", "MARKET_SELL")
ONE_SHOT = ("SCALP_V1", "ORB_V1")               # they write the trade off after one failed exit (── EMBER_F_20270101 ── Ember sells until it is sold)
FIRST_GAPS, GAP_S, WATCH_GAP_S = (0.3, 0.7, 1.0), 2.0, 5.0
SURE_S = 60.0                   # this long not in a list that could be read = it never arrived
WATCH_S = 180.0
ONE_SHOT_S = 90.0
EXIT_AGAIN_S = 30.0             # BB_V1 and BB_V2 ask again themselves (bb_trade_manager._exit_later)
STILL_S, GIVE_UP_S = 300.0, 1800.0              # the list could not be read all that time: said once more; the watch ends
DEAD = ("REJECTED", "CANCELLED", "LAPSED")

_IST = timezone(timedelta(minutes=330))
_LOCK = threading.RLock()                       # for _ALL only; taken after an order's own lock, never before it
_ALL: List["Unanswered"] = []
_LOCAL = threading.local()
_NO_SALE: set = set()                           # (strategy, contract): its last sale that got no answer is not at the broker, or filled nothing


def _clock() -> float:                          # test seams
    return time.time()


def _sleep(s: float) -> None:
    time.sleep(s)


def _start_bg(fn: Callable, name: str) -> None:
    threading.Thread(target=fn, daemon=True, name=name).start()


def _start_after(s: float, fn: Callable, name: str) -> None:
    t = threading.Timer(s, fn)
    t.daemon, t.name = True, name
    t.start()


def _start_page(fn: Callable) -> None:          # (Telegram can take seconds: a closing order does not wait for it)
    threading.Thread(target=fn, daemon=True, name="no-answer-page").start()


def page(notify: Callable, alerts: list) -> None:
    """── OWN_STOP_20270102 ── (DEF-468) What an exit has to tell the user, one after the other and on a thread of its own: no order, booking or next leg
    waits for Telegram. Never raises."""
    def send():
        for a in alerts:
            _bell(a)
            try:
                notify(a)
            except Exception as e:
                _audit(f"[PAGE_ERR] {e!r}")
    if not alerts:
        return
    try:
        _start_page(send)
    except Exception as e:                      # (no thread to be had: the user is told all the same)
        _audit(f"[PAGE_ERR] {e!r}")
        send()


def _bell(alert: dict) -> None:
    """notify_critical leaves an alert out of the bell in the app when another critical one came less than three seconds before. These come one right after
    the other, so the bell gets such a one here."""
    try:
        from app.event_bus.inapp_events import recent_alert_within, record_alert
        sid = str(alert.get("strategy_id") or "")
        if recent_alert_within(sid, 3.0):
            record_alert("CRITICAL", str(alert.get("message", "")), severity=str(alert.get("severity") or "error"), strategy_id=sid)
    except Exception as e:
        _audit(f"[PAGE_ERR] {e!r}")


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[NO_ANSWER]{msg}")
    except Exception:
        pass


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, _IST).date().isoformat()


class NotKnownYet(RuntimeError):
    """Nothing was sent: an earlier order for this contract got no answer, and nobody knows yet whether it arrived."""

    def __init__(self, *a):
        super().__init__(*a)
        _tell(unsure=True)


class LastTry:
    """What last_try() learned. gone: the position is not there any more (closed by hand while the call waited). unsure: nobody can
    say what is left of it, so do not tell the user to close all of it."""
    left: Optional[int] = None
    unsure = False

    @property
    def gone(self) -> bool:
        return self.left is not None and self.left <= 0


def _tell(**what) -> None:
    t = getattr(_LOCAL, "last", None)
    if t is not None:
        t.__dict__.update(what)


@contextmanager
def last_try():
    """Around an exit that is sent only once (an unwind after a failed entry): its call waits, as for ONE_SHOT. → a LastTry."""
    before, _LOCAL.last = getattr(_LOCAL, "last", None), LastTry()
    try:
        yield _LOCAL.last
    finally:
        _LOCAL.last = before


def _only_once(sid: str) -> bool:
    return sid in ONE_SHOT or getattr(_LOCAL, "last", None) is not None


def row(o: dict) -> dict:
    """One line of a broker's list of orders, Zerodha's or Angel One's, in one form."""
    st, qty = str(o.get("status") or "").upper(), int(float(o.get("quantity") or 0))
    done = int(float(o.get("filled_quantity") or o.get("filledshares") or o.get("filledquantity") or 0))
    return {"id": str(o.get("order_id") or o.get("orderid") or ""), "status": st, "filled": done or (qty if st == "COMPLETE" else 0)}


class Unanswered:
    """One such order. find() → (its line in the broker's list or None, could the list be read?)."""

    def __init__(self, executor, op: str, symbol: str, find: Optional[Callable[[], Tuple[Optional[dict], bool]]],
                 tag: Optional[str] = None, at: str = "Zerodha", there_as: Optional[str] = None):
        self.ex, self.op, self.symbol, self.find, self.tag, self.at = executor, op, symbol, find, tag, at
        self.there_as = there_as or symbol      # the contract's name in the broker's lists
        self.opens = op in OPENS
        self.waiting = not self.opens and op not in CLOSES      # a stop, a target: what waits at the broker. Only said here
        self.side = "SELL" if op in ("SELL_ENTRY", "SELL", "MARKET_SELL") else "BUY"
        self.t = _clock()
        self.lock = threading.RLock()
        self.id: Optional[str] = None           # it is at the broker, under this number
        self.row: dict = {}
        self.never = False                      # one minute without it: it counts as never arrived
        self.over = False                       # somebody goes on with it, or it is settled
        self.stale = False                      # its trade is over: a new one has been opened on the contract
        self.last = False                       # nobody tries this exit again
        self.sid, self.qty, self.note, self.second = "", 0, None, None      # second: the order sent after `never`
        self.said: set = set()

    # ── looking ──
    def look(self) -> bool:
        """One look at the broker's list. → is it known now: .id (there) or .never? Never raises."""
        with self.lock:
            late = _clock() - self.t            # (the list is read after this moment)
            try:
                o, readable = self.find()
            except Exception as e:
                _audit(f"[LOOK_ERR] {self.op} {self.symbol}: {e!r}")
                o, readable = None, False
            if o is not None:
                self._found(o)
            elif readable and late >= SURE_S and not self.id and not self.never:
                self.never = True
                _audit(f"[NEVER] {self.sid} {self.op} {self.symbol}: not in {self.at}'s list {late:.0f}s after the answer")
                self._settle_note()
            self.mark_sale()
            return bool(self.id) or self.never

    def mark_sale(self) -> None:
        """For short_there(), where the broker's positions cannot be read (Angel One): did this sale open its short?"""
        if self.sid and self.op == "SELL_ENTRY":
            (_NO_SALE.add if self.dead() or (self.never and not self.id) else _NO_SALE.discard)((self.sid, self.symbol))

    def wait(self, secs: float) -> Optional[str]:
        """Look at growing distances for `secs`, or until it is known. → its id."""
        gaps = iter(FIRST_GAPS)
        while True:
            _sleep(next(gaps, GAP_S))
            if self.look() or _clock() >= self.t + secs:
                return self.id

    def _found(self, o: dict) -> None:
        new, self.row = row(o), row(o)
        if self.id is None:
            _audit(f"[THERE] {self.sid} {self.op} {self.symbol}: order {new['id']} {new['status']} filled={new['filled']}")
        self.id = new["id"]
        self._settle_note()

    def works(self) -> bool:
        return bool(self.id) and self.row["status"] != "COMPLETE" and self.row["status"] not in DEAD

    def dead(self) -> bool:
        return self.row.get("status") in DEAD and not self.row.get("filled")

    def _settle_note(self) -> None:
        """What KILL knows of it (order_notes.py): open until this moment."""
        n = self.note
        if n is None:
            return
        try:
            from app.execution import broker_truth as BT, order_notes as ON
            if self.id and n.oid != self.id:
                n.oid, n.status, n.ended = self.id, None, None      # (it may have counted as never arrived)
                BT.claim_orders([self.id])
                BT.note_order_owner(self.id, self.sid, self.opens)
            ON.learn(n, self.row.get("status") or ("CANCELLED" if self.never else None), self.row.get("filled"))
        except Exception as e:
            _audit(f"[NOTE_ERR] {e!r}")

    def _again(self) -> bool:
        """Has another order taken its place?"""
        n = self.second
        return self.stale or (n is not None and not (n.status == "DEAD" and not n.oid))

    # ── the watch ──
    def watch(self) -> None:
        try:
            _start_bg(self._watch, "no-answer-watch")
        except Exception as e:
            _audit(f"[WATCH_ERR] {e!r}")

    def _watch(self) -> None:
        try:
            while not self.over:
                _sleep(WATCH_GAP_S)
                with self.lock:
                    if self.over:
                        return
                    if not self.said:
                        self.say_unknown()      # sent past the facade, which says it otherwise
                    self.look()
                    age = _clock() - self.t
                    if self.id and self.dead() and not self.opens and not self._again():
                        no = f"the closing order {self.what()} was not carried out at {self.at} ({self.row['status'].lower()})"
                        if not self.last and age < WATCH_S:
                            self._page("refused", f"{no}. It closed nothing, and the app tries again.", "warning")
                            continue            # (until that try: it takes this one off the list)
                        self._page("not closed", f"{no}, and no new one has been sent. {self.symbol} may still be open. Look under Positions at {self.at} "
                                   f"now, and close it there if it is.", "error")
                        _drop(self)
                        return
                    if self.id:
                        if self.opens or self._again():
                            self.take_back()
                            _drop(self)
                        else:
                            self.say_there()    # stays in the list: the strategy's next try gets it
                        return
                    if self.never and age >= WATCH_S:
                        if self.opens and "not known" in self.said:
                            self._page("never", f"the order {self.what()} has not arrived at {self.at}: it is not in the list of orders after "
                                       f"{WATCH_S / 60:.0f} minutes. Nothing has to be done.", "warning")
                        elif not self.opens and not self._again():
                            self._page("not closed", f"the closing order {self.what()} has not arrived at {self.at}, and no new one has been sent in "
                                       f"{WATCH_S / 60:.0f} minutes. {self.symbol} may still be open. Look under Positions at {self.at} now, and close it there "
                                       f"if it is.", "error")
                        _drop(self)
                        return
                    if not self.never and age >= STILL_S:
                        self._page("still", f"it is still not known whether the order {self.what()} arrived at {self.at}: the list of orders cannot be "
                                   f"read. Look at {self.at} under Orders and under Positions now.", "error")
                    if age >= GIVE_UP_S:
                        if self.opens:
                            _drop(self)         # (a closing one stays: a second one is never sent blind)
                        return
        except Exception as e:
            _audit(f"[WATCH_ERR] {self.op} {self.symbol}: {e!r}")

    def take_back(self) -> None:
        """It came after it had been given up (an entry), or after a second one had been sent (an exit)."""
        if self.dead():
            if self.opens and self.said:
                self._page("late", f"the order {self.what()} is at {self.at} ({self.row['status'].lower()}), and nothing of it was filled. Nothing has to be "
                           f"done.", "warning")
            return
        for _ in range(4):
            if not self.works():
                break
            try:
                self.ex.cancel_order(self.id)
            except Exception as e:
                _audit(f"[CANCEL_ERR] {self.id}: {e!r}")
            _sleep(1.0)
            self.look()
        what = f"the {'' if self.opens else 'first closing '}order {self.what()}, to which {self.at} had given no answer, has arrived late"
        rest = " The rest of it still waits: cancel it under Orders." if self.works() else ""
        filled, at = self.row["filled"], self.at
        if filled and self.opens:
            self._page("late", f"{what} and has filled ({filled}). The app does not follow it, and it has no stop. Look under Positions at {at} now and "
                       f"{'sell' if self.side == 'BUY' else 'buy back'} {filled} {self.symbol} there.{rest}", "error")
        elif filled:
            self._page("late", f"{what} and has filled as well ({filled}). {self.symbol} may have been closed twice. Look under Positions at {at} now and "
                       f"close what is too much.{rest}", "error")
        elif self.works():
            self._page("late", f"{what}, and the app could not cancel it. Cancel it at {at} under Orders now, and look under Positions whether it has "
                       f"filled.", "error")
        else:
            self._page("late", f"{what}. The app has cancelled it before anything was filled. Nothing has to be done.", "warning")

    # ── the words ──
    def what(self) -> str:
        return f"{self.side} {self.qty} {self.symbol}" if self.qty else f"{self.side} {self.symbol}"

    def _page(self, kind: str, text: str, severity: str) -> None:
        if kind in self.said:
            return
        self.said.add(kind)
        name = ""
        try:
            from app.config.strategy_display import codename
            name = codename(self.sid) if self.sid else ""
        except Exception:
            name = self.sid
        msg = f"{name}: {text}" if name else text[:1].upper() + text[1:]
        _audit(f"[PAGE] {msg}")

        def send(alert={"message": msg, "severity": severity, "mode": "LIVE", **({"strategy_id": self.sid} if self.sid else {})}):
            try:
                from app.api.telegram_api import notify_critical
                notify_critical(alert)
            except Exception as e:
                _audit(f"[PAGE_ERR] {e!r}")
        try:
            _start_page(send)
        except Exception as e:
            _audit(f"[PAGE_ERR] {e!r}")

    def say_there(self) -> None:
        st = self.row["status"]
        how = "It has filled." if st == "COMPLETE" else f"It is {st.lower()}, {self.row['filled']} of it filled." if st in DEAD else "It has not filled yet."
        self._page("there", f"the closing order {self.what()} is at {self.at} after all. {how} The app sends no second one beside it. "
                   f"Look under Positions at {self.at} whether {self.symbol} is closed.", "warning")

    def say_unknown(self) -> None:
        """The critical alert: what is not known, and where to look."""
        at = self.at
        if self.waiting and self.op.startswith("GTT"):
            self._page("not known", f"{at} gave no answer to the stop or target order (GTT) for {self.symbol}, and it is not in {at}'s list of GTTs. The "
                       f"position may have no stop there. Look at {at} under GTT. If two of them for {self.symbol} show up there, delete one.", "error")
        elif self.waiting:
            self._page("not known", f"{at} gave no answer to the waiting order {self.what()}, and it is not in the list of orders. Look at {at} under "
                       f"Orders whether it is there.", "error")
        elif self.opens and self.never:
            self._page("given up", f"{at} gave no answer to the order {self.what()}, and it has not been in the list of orders for a whole minute. The app "
                       f"takes it as not placed and does not send it again. If it still arrives, the app cancels it, or tells you that it has filled. "
                       f"Look at {at} under Orders and under Positions whether {self.symbol} is there.", "error")
        elif self.opens:
            self._page("not known", f"{at} gave no answer to the order {self.what()}, and it is not in the list of orders so far. So it is not known whether "
                       f"it was placed. The app does not send it again. If it still arrives, the app cancels it, or tells you that it has filled. "
                       f"Look at {at} under Orders and under Positions whether {self.symbol} is there.", "error")
        else:
            self._page("not known", f"{at} gave no answer to the closing order {self.what()}, and it is not in the list of orders so far. So it is not known "
                       f"whether the position is closed or still open. The app keeps looking, and sends no second order before a whole minute has "
                       f"passed without this one. Look at {at} under Orders and under Positions. Before you close {self.symbol} by hand, make sure "
                       f"that no order for it is there.", "error")


# ── called by the executors ─────────────────────────────────────────────

def give_up(rec: Unanswered, e: Exception) -> None:
    """The executor has not found it: the exception it raises carries the order, and the watch begins."""
    e.unanswered, e.unclear = rec, not rec.never
    if not rec.waiting:
        rec.watch()


# ── called by the strategies ────────────────────────────────────────────

def unknown(e) -> bool:
    """After an entry order that raised e: may it still be at the broker, or arrive there? (Its list could not be read.)"""
    return getattr(e, "unanswered", None) is not None and bool(getattr(e, "unclear", False))


def no_answer(e) -> bool:
    """Did this order call end without an answer, or was nothing sent because an earlier order for the contract had none?"""
    return isinstance(e, NotKnownYet) or getattr(e, "unanswered", None) is not None


def short_there(executor, sid: str, symbol: str) -> bool:
    """An order for this short of `sid` (its sale, or its buy-back) had no answer. Can the short be open at the broker? Its hedge is
    not sold until this says no. (True too when nobody can tell.)"""
    with _LOCK:
        if any(r.sid == sid and r.symbol == symbol and not (r.never and not r.id) and not r.dead() for r in _ALL):
            return True
    from app.execution import broker_truth as BT
    n = BT.own_net_qty(executor, symbol, sid)
    left = BT.lots_left(executor, symbol, sid, True) if n is None else -n      # (another strategy can hold the contract too)
    return (sid, symbol) not in _NO_SALE if left is None else left > 0


# ── called by the facade (strategy_executor), around every order of a strategy ───────────────

def _drop(rec: Unanswered) -> None:
    rec.over = True
    with _LOCK:
        if rec in _ALL:
            _ALL.remove(rec)


def _take(rec: Unanswered) -> str:
    """The strategy goes on with this order: from now on it belongs to the call that got it."""
    from app.execution import broker_truth as BT
    n = rec.note
    if n is not None:
        n.oid, n.status, n.filled = None, "DEAD", 0
    BT.claim_orders([rec.id])
    _drop(rec)
    rec.say_there()
    _audit(f"[TAKEN] {rec.sid} {rec.op} {rec.symbol}: the strategy goes on with order {rec.id}, nothing is sent")
    return str(rec.id)


def _same_tag(rec: Unanswered) -> bool:
    """Would the new order carry the old one's tag? (exit_intent_note kept it while nobody knew.) Two orders never share one."""
    from app.execution import instance_guard as IG
    return bool(rec.tag) and getattr(IG._HINT, "tag", None) == rec.tag


def _before_entry(rec: Unanswered, note) -> None:
    if not rec.look():
        raise NotKnownYet(f"{note.text()} not sent: {rec.at} gave no answer to an earlier order for {rec.symbol}, and nobody knows yet whether it arrived")
    rec.stale = True                            # (a closing one: its trade is over)
    if rec.id:
        if rec.opens or rec.works():
            rec.take_back()
        _drop(rec)
        if rec.opens and rec.row["filled"]:
            raise NotKnownYet(f"{note.text()} not sent: an earlier order for {rec.symbol} has just arrived late, and has filled")


def _left(rec: Unanswered) -> Optional[int]:
    """How much there still is to close at the broker. None: it cannot be told."""
    from app.execution import broker_truth as BT
    n = BT.own_net_qty(rec.ex, rec.symbol, rec.sid)
    if n is None:                               # (another strategy holds the contract too)
        return BT.lots_left(rec.ex, rec.symbol, rec.sid, rec.side == "BUY")
    return n if rec.side == "SELL" else -n


def _closed_by_hand(rec: Unanswered) -> Optional[int]:
    """How much of the contract orders that are not the app's have closed since this one was sent. None: the list cannot be read."""
    from app.execution import broker_truth as BT, fill_pick as FP
    book, ours = BT.read_orders(rec.ex), BT.app_order_ids() | set(getattr(rec.ex, "_known_ids", ()))       # (Angel One gives no tag back)
    return None if book is None else sum(
        row(o)["filled"] for o in book
        if o.get("tradingsymbol") == rec.there_as and str(o.get("transaction_type") or o.get("transactiontype") or "").upper() == rec.side
        and not BT._app_tag(o) and row(o)["id"] not in ours and (FP.order_ts(o) or rec.t) >= rec.t - 5)


def _still_open(rec: Unanswered, note) -> None:
    """Before the only try sends a second order: raises NotKnownYet when the position is gone, or not all there any more."""
    left = None
    for look in range(3):                       # (one answer can be late)
        if look:
            _sleep(GAP_S)
        left = _left(rec)
        if left is not None and left >= note.qty:
            return
    if left is None:
        if _closed_by_hand(rec) == 0:
            return
        rec._page("not again", f"the closing order {rec.what()} has not arrived at {rec.at}, and the app cannot tell whether {rec.symbol} has been closed "
                  f"by hand meanwhile. So it sends no new one. Look under Positions at {rec.at} now, and close it there if it is open.", "error")
    else:
        rec.stale = True                        # (should it still come: it is taken back)
        _tell(left=left)
        rec._page("not again", f"the closing order {rec.what()} has not arrived at {rec.at}, but {rec.symbol} is not open there as it was: "
                  f"{max(left, 0)} of {note.qty} are left. The app sends no new one. Look under Positions at {rec.at}"
                  f"{', and close the rest there' if left > 0 else ''}.", "error" if left > 0 else "warning")
    raise NotKnownYet(f"{note.text()} not sent: " + ("it cannot be told whether the position is still open" if left is None else
                      f"{max(left, 0)} of it are still open at {rec.at}"))


def _before_exit(rec: Unanswered, note, once: bool = False, now: bool = False) -> Optional[str]:
    known = rec.look()
    if not known:
        raise NotKnownYet(f"{note.text()} not sent: {rec.at} gave no answer to the first closing order, and nobody knows yet whether it arrived "
                          f"(that takes up to a minute)")
    if rec.id and not rec.dead():
        return _take(rec)                       # (part of a leg closed in slices: it counts once, for one of them)
    if rec.id:
        _drop(rec)
    if _same_tag(rec) and not now:
        raise NotKnownYet(f"{note.text()} not sent yet: the first closing order is settled now, the next try sends a new one")
    if once:
        _still_open(rec, note)
    if not rec.id:
        rec.second = note                       # sent anew now; the watch takes the first one back if it still comes
        rec._page("again", f"the closing order {rec.what()} has not arrived at {rec.at}: it is not in the list of orders after a whole minute. The app "
                  f"sends a new one now.", "warning")
    return None


def there(sid: str, note) -> Optional[str]:
    """Before an order of `sid` is sent. → None: send it. An order id: this one is at the broker already, go on with it.
    Raises NotKnownYet: send nothing now."""
    if note is None:
        return None
    with _LOCK:
        recs = [r for r in _ALL if r.sid == sid and r.symbol == note.symbol]
    once = not note.opens and _only_once(sid)
    for r in recs:
        same = not note.opens and not r.opens and r.side == note.side and not r._again()
        if same and once:
            _sit_out(r)
        with r.lock:
            if same and (r.over or r._again()):
                raise _other_call(r, note)
            if r.over:
                continue
            if _day(r.t) != _day(_clock()):     # an order lives one day
                _drop(r)
            elif note.opens:
                _before_entry(r, note)
            elif same:
                oid = _before_exit(r, note, once)
                if oid:
                    return oid
    return None


def _begin(sid: str, e: Exception, note) -> Unanswered:
    rec = e.unanswered
    with rec.lock:
        rec.sid, rec.qty = sid, note.qty if note is not None else 0
        _NO_SALE.discard((sid, rec.symbol))     # (whatever was known of an earlier one)
        rec.mark_sale()
        if not rec.waiting:
            with _LOCK:
                _ALL.append(rec)
        rec.say_unknown()
    return rec


def _other_call(rec: Unanswered, note) -> NotKnownYet:
    return NotKnownYet(f"{note.text()} not sent: another call goes on with the first closing order, or has sent a new one")


def _sit_out(rec: Unanswered) -> None:
    """For an exit that is tried only once: wait until it is known (ONE_SHOT_S at most)."""
    while not rec.look() and not rec.over and _clock() < rec.t + ONE_SHOT_S:
        _sleep(GAP_S)


def _anew(rec: Unanswered, again: Callable):
    """Send the closing order once more, under a tag of its own; the note that a restart reads goes along."""
    from app.execution import broker_truth as BT, instance_guard as IG
    with IG.order_tag(BT.exit_intent_retag(rec.sid, rec.tag)):
        return again()


def keep(sid: str, e: Exception, note, again: Callable):
    """The order call of `sid` ended with e, without an answer. Tells the user, and raises e. For an exit that is tried only
    once it waits instead, and returns what the call would have returned."""
    rec = _begin(sid, e, note)
    if note is not None and rec.op in CLOSES and _only_once(sid):
        _sit_out(rec)
        with rec.lock:
            if rec.over or rec._again():
                raise _other_call(rec, note)
            known = bool(rec.id) or rec.never
            oid = _before_exit(rec, note, once=True, now=True) if known else None
        if oid:
            return oid
        if known:
            try:
                return _anew(rec, again)
            except Exception as e2:
                if getattr(e2, "unanswered", None) is None:
                    raise
                e, rec = e2, _begin(sid, e2, note)
    if note is not None and not rec.waiting:
        with rec.lock:
            note.unanswered, rec.note = rec, note       # (end() then leaves the note open)
            if rec.id or rec.never:
                rec._settle_note()
            rec.last = rec.op in CLOSES and _only_once(sid)
        _tell(unsure=True)
    raise e


def waits(tag: Optional[str]) -> bool:
    """Can the order with this tag still be the one to go on with? (broker_truth.exit_intent_note then keeps its tag.)"""
    with _LOCK:
        rec = next((r for r in _ALL if tag and r.tag == tag), None)
    if rec is None:
        return False
    rec.look()
    return not (rec.over or rec.dead() or (rec.never and not rec.id))


def _reset_for_tests() -> None:
    with _LOCK:
        for r in _ALL:
            r.over = True
        _ALL.clear()
    _NO_SALE.clear()
