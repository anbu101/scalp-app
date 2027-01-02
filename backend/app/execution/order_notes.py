# backend/app/execution/order_notes.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-339, DEF-265, DEF-266) what each strategy has sent to its broker since the app
# started, and how it ended. The facade (strategy_executor) writes it down around every order call; KILL reads it
# (kill_check.py). In memory: nothing in here asks the broker or the book, and a fault in here never touches an
# order: the facade then goes on without it. Whose order it was is kept on disk too (broker_truth.note_order_owner),
# so that a KILL after a restart finds the orders of before it.
#
# Two rules hold for a strategy while its KILL runs and AFTER_KILL_S longer, never at any other time:
#   * no new entry (open_refused). An entry of several legs that was on its way before KILL is finished first. A KILL
#     that did not get flat keeps this up until its watch has seen the strategy flat (kill_watched). One that got it flat
#     and could not read its settings keeps this up until the strategy is on PAPER (kill_holds, ── SETTINGS_KEPT_20270102 ──).
#   * strategies with one leg per trade: one closing order per trade, the first one sent, and never for more than
#     was filled (close_refused). Their exits do not know of each other, and the strategy's own exit in the same
#     seconds as KILL sold twice. The order its own stop (GTT) has sent counts as one too, once KILL has seen it.
from __future__ import annotations

import itertools
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

OPEN_SIDE = {"place_buy": "BUY", "place_wing_buy": "BUY", "place_sell_entry": "SELL"}
CLOSE_SIDE = {"place_market_sell": "SELL", "place_exit": "SELL", "place_buy_exit": "BUY"}
POLLS = ("get_order_fill", "get_last_avg_price")
DEAD = ("REJECTED", "CANCELLED", "LAPSED")
AFTER_KILL_S = 120.0
RECENT_S = 60.0
# ── SNX_LIVE_SAFE_20261228 ── (DEF-343) These follow an entry order of theirs that does not end: they cancel it again and again, sell what it
# has filled, and at once what it still fills.
FOLLOWS = ("SNX_V1", "BB_V3", "EMC_V1")   # ── BB3_LIVE_20261229 ── (TD-409) Beacon, ── EMBER_F_20270101 ── (TD-438) Ember: the same order code

_IST = timezone(timedelta(minutes=330))
_LOCK = threading.RLock()
_SEQ = itertools.count(1)
_NOTES: Dict[str, List["Note"]] = {}
_GTTS: Dict[str, List[dict]] = {}           # {"id", "symbol", "router", "t", "gone"}
_CALLS: Dict[str, List[int]] = {}           # the threads that are inside an order call or a fill poll
_LAST: Dict[str, float] = {}                # when the last of these calls ended (KILL's own do not count)
_KILL: Dict[str, dict] = {}
_HOLD: set = set()                          # ── SETTINGS_KEPT_20270102 ── closed by KILL, and not on PAPER yet: see kill_holds
_BOOKED: Dict[str, List[dict]] = {}         # ── BB_WATCHER_20261225 ── {"id": closing order, "symbol", "qty", "t"}: see leg_booked

_clock = time.monotonic                     # test seams
_wall = time.time
_BORN = time.monotonic()                    # when this run of the app began


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, _IST).date().isoformat()


class Note:
    """One order. status: None = nobody has seen how it ended, "COMPLETE", or "DEAD" (then filled says how much of it
    was done before). oid: None = the order call has not come back yet."""
    __slots__ = ("sid", "opens", "side", "symbol", "qty", "ts", "t", "seq", "thread", "oid", "router", "status", "filled", "ended",
                 "unanswered")              # ── NO_ANSWER_20261228 ── the broker said neither yes nor no to it (no_answer.py)

    def __init__(self, sid: str, opens: bool, side: str, symbol: str, qty: int):
        self.sid, self.opens, self.side, self.symbol, self.qty = sid, opens, side, symbol, qty
        self.ts, self.t, self.seq, self.thread = _wall(), _clock(), next(_SEQ), threading.get_ident()
        self.oid = self.router = self.status = self.ended = self.unanswered = None
        self.filled = 0

    def text(self) -> str:
        return f"{self.side} {self.qty} {self.symbol}"


# ── written by the facade ──────────────────────────────────────────────

def _first(args, kwargs, name, i):
    return kwargs.get(name, args[i] if len(args) > i else None)


def begin(sid: str, name: str, args, kwargs, order_call: bool) -> Optional[dict]:
    """An order call or a fill poll starts. Written down before any question is asked and before anything is sent:
    whoever sets a stop first and then looks here finds every order that was not stopped."""
    if not order_call and name not in POLLS:
        return None
    call = {"sid": sid, "name": name, "thread": threading.get_ident(), "note": None, "arg": args[0] if args else None,
            "symbol": str(_first(args, kwargs, "symbol", 0) or "")}
    side = OPEN_SIDE.get(name) or CLOSE_SIDE.get(name)
    if side:
        try:
            qty = int(_first(args, kwargs, "qty", 2 if name in OPEN_SIDE else 1) or 0)
        except (TypeError, ValueError):
            qty = 0
        call["note"] = Note(sid, name in OPEN_SIDE, side, call["symbol"], qty)
    with _LOCK:
        _CALLS.setdefault(sid, []).append(call["thread"])
        if side:
            today = _day(_wall())
            _NOTES[sid] = [n for n in _NOTES.get(sid, []) if _day(n.ts) == today] + [call["note"]]
    return call


def end(call: Optional[dict], out, router, failed: bool) -> None:
    """The call came back with `out`, or raised. A placing that raised was not placed (the executor itself looks for
    an order whose answer was lost, and takes it back)."""
    if call is None:
        return
    sid, name, n = call["sid"], call["name"], call["note"]
    with _LOCK:
        if call["thread"] in _CALLS.get(sid, []):
            _CALLS[sid].remove(call["thread"])
        w = _KILL.get(sid)
        if not (w and w["ended"] is None and w["thread"] == call["thread"]):
            _LAST[sid] = _clock()
        if n is not None and failed and n.unanswered is not None:
            n.router = router               # ── NO_ANSWER_20261228 ── it may have been placed: it stays open until no_answer.py knows
        elif n is not None:
            oid = None if failed else out[0] if isinstance(out, (tuple, list)) and out else out
            n.router, n.oid = router, str(oid or "")
            if not oid:
                n.status, n.ended = "DEAD", _clock()
        elif failed:
            return
        elif name.startswith("place_gtt") and out:
            _GTTS[sid] = [g for g in _GTTS.get(sid, []) if not g["gone"]][-100:] + [
                {"id": str(out), "symbol": call["symbol"], "router": router, "t": _clock(), "gone": False}]
        elif name == "cancel_gtt_verified" and out and getattr(router, "gtt_last_state", lambda g: None)(call["arg"]) != "triggered":
            gtt_gone(sid, call["arg"])          # ("triggered" is a yes too: it has fired, and the order it sent can still be at work)
        elif name == "get_order_fill" and isinstance(out, dict) and out.get("found"):
            for x in reversed(_NOTES.get(sid, [])):
                if x.oid == str(call["arg"]):
                    learn(x, out.get("status"), out.get("filled_qty"))
                    break
    if n is not None and n.oid:                 # after the lock: the day file has its own
        from app.execution import broker_truth as BT
        BT.note_order_owner(n.oid, sid, n.opens)


def learn(n: Note, status, filled) -> None:
    """What the broker says about this order."""
    s = str(status or "").upper()
    with _LOCK:
        n.filled = max(n.filled, int(filled or 0))
        if n.status is None and (s == "COMPLETE" or s in DEAD):
            n.status, n.ended = ("DEAD" if s in DEAD else s), _clock()
            if s == "COMPLETE":
                n.filled = n.filled or n.qty


def gtt_gone(sid: str, gid) -> None:
    with _LOCK:
        for g in _GTTS.get(sid, []):
            if g["id"] == str(gid):
                g["gone"] = True


def leg_booked(sid: str, symbol: str, gid, oid, qty: int) -> None:
    """── BB_WATCHER_20261225 ── (DEF-296) one half of a trade is closed and booked, by order `oid` (None = not known), and
    the other half stays open. From here on the trade in hand is that half alone: this quantity, the order that closed it
    and its stop order count for nothing any more, neither for close_refused() nor for KILL's own sums."""
    if gid:
        gtt_gone(sid, gid)
    with _LOCK:
        rows, key = _BOOKED.setdefault(sid, []), str(oid or f"gtt:{gid}")
        if all(b["id"] != key for b in rows):      # (a booking that fails is tried again)
            rows[:] = rows[-50:] + [{"id": key, "symbol": symbol, "qty": int(qty), "t": _clock()}]


def booked(sid: str, symbol: str) -> int:
    """What of its trade in hand on this contract is booked as closed already."""
    since = max((n.t for n in trade(sid, symbol) if n.opens), default=-1e9)
    with _LOCK:
        return sum(b["qty"] for b in _BOOKED.get(sid, ()) if b["symbol"] == symbol and b["t"] >= since)


def adopt(sid: str, opens: bool, o: dict, router, old: bool = True) -> None:
    """An order of today from before the app was restarted (o: as kill_check._orders() has it): older than every order
    and stop of this run, however long that has been going on. old=False: the order its stop has just sent."""
    n = Note(sid, opens, o["side"], o["symbol"], o["qty"])
    router = router._router(router.broker) if hasattr(type(router), "_router") else router     # ── SNX_LIVE_SAFE_20261228 ── (a strategy hands in its facade)
    n.oid, n.router, n.thread, n.t = o["id"], router, 0, min(n.t, _BORN) - 3600 if old else n.t
    learn(n, o["status"], o["filled"])
    n.ended = n.t if n.status else None
    with _LOCK:
        if n.oid not in order_ids():
            _NOTES.setdefault(sid, []).append(n)


def adopt_gtt(sid: str, gid, symbol: str, router) -> None:
    """The stop order of a trade that was open before the app was restarted (the strategy keeps its number)."""
    router = router._router(router.broker) if hasattr(type(router), "_router") else router     # ── SNX_BROKER_STOP_20261229 ── (a strategy hands in its facade)
    with _LOCK:
        if not any(g["id"] == str(gid) for g in _GTTS.get(sid, [])):
            _GTTS.setdefault(sid, []).append({"id": str(gid), "symbol": symbol, "router": router, "t": _clock(), "gone": False})


# ── read by KILL ───────────────────────────────────────────────────────

def today(sid: str) -> List[Note]:
    """The strategy's orders of today. (An order lives one day, and so does the broker's list of orders.)"""
    with _LOCK:
        d = _day(_wall())
        return [n for n in _NOTES.get(sid, []) if _day(n.ts) == d]


def unresolved(sid: str) -> List[Note]:
    return [n for n in today(sid) if n.status is None]


def trade(sid: str, symbol: str) -> List[Note]:
    """The orders of its trade in hand on this contract: its last entry there that was filled, or may be, and what came
    after it. What is older belongs to a trade that is over, also one that its stop at the broker has closed: that sale
    is no order of the app. (No strategy with one leg per trade holds a contract twice.)"""
    with _LOCK:
        over = {b["id"] for b in _BOOKED.get(sid, ())}      # ── BB_WATCHER_20261225 ── (DEF-296)
    ns = sorted((n for n in today(sid) if n.symbol == symbol and n.oid not in over), key=lambda n: n.t)
    return ns[max((i for i, n in enumerate(ns) if n.opens and (n.status is None or n.filled)), default=0):]


def order_ids() -> set:
    with _LOCK:
        return {n.oid for sid in list(_NOTES) for n in today(sid) if n.oid}


def sids() -> List[str]:
    with _LOCK:
        return sorted(set(_NOTES) | set(_GTTS))


def gtts(sid: str) -> List[dict]:
    """Its GTTs that nobody has seen to be gone."""
    with _LOCK:
        return [g for g in _GTTS.get(sid, []) if not g["gone"]]


def stops(sid: str, symbol: str) -> List[dict]:
    """Those of its trade in hand on this contract: the stop of an earlier one there may have fired long ago."""
    since = max((n.t for n in trade(sid, symbol) if n.opens), default=-1e9)
    return [g for g in gtts(sid) if g["symbol"] == symbol and g["t"] >= since]


def busy(sid: str, calm_s: float) -> bool:
    """Another thread of the strategy is inside an order call or a fill poll, or was a moment ago."""
    me = threading.get_ident()
    with _LOCK:
        return any(t != me for t in _CALLS.get(sid, ())) or _clock() - _LAST.get(sid, -1e9) < calm_s


# ── while a KILL runs ──────────────────────────────────────────────────

def kill_begins(sid: str, one_leg: bool) -> None:
    with _LOCK:
        _KILL[sid] = {"thread": threading.get_ident(), "ts": _wall(), "t": _clock(), "one_leg": one_leg, "ended": None, "watched": False}


def kill_ends(sid: str) -> None:
    with _LOCK:
        if sid in _KILL:
            _KILL[sid]["ended"] = _clock()


def kill_watched(sid: str, on: bool) -> None:
    """KILL did not get flat, and its watch switches the strategy to PAPER as soon as it is (on), or has ended (off)."""
    with _LOCK:
        if sid in _KILL:
            _KILL[sid]["watched"] = on


def kill_holds(sid: str, on: bool) -> None:
    """── SETTINGS_KEPT_20270102 ── (DEF-466) KILL has closed it, and its settings cannot be read, so it cannot be set to PAPER yet (on). Off once it
    is, however long that takes. Also right after a start of the app, without a KILL in this run."""
    with _LOCK:
        (_HOLD.add if on else _HOLD.discard)(sid)


def _window(sid: str) -> Optional[dict]:
    w = _KILL.get(sid)
    return w if w and (w["ended"] is None or _clock() - w["ended"] < AFTER_KILL_S) else None


def open_refused(sid: str, reserved_since: Optional[float], live) -> Optional[str]:
    """Why this strategy may not send an opening order now, or None. reserved_since: when the entry it is in the middle
    of began. live(): is it in LIVE mode? (Asked only after a KILL: switched to LIVE again, it may trade.)"""
    with _LOCK:
        if sid in _HOLD:                    # ── SETTINGS_KEPT_20270102 ──
            return "KILL has closed this strategy, and it is not on PAPER yet"
        if (_KILL.get(sid) or {}).get("watched"):
            return "KILL has not got this strategy flat yet"
        w = _window(sid)
        if w is None:
            return None
        if w["ended"] is None:
            on_way = reserved_since is not None and reserved_since <= w["ts"]
            return None if on_way else "KILL is closing this strategy"
    return None if live() else "KILL has just closed this strategy"


def close_refused(n: Note) -> Optional[str]:
    """Why this closing order may not be sent, or None. Both callers have written their order down before they ask, so
    of two at the same moment the later one is refused, never both."""
    with _LOCK:
        w = _window(n.sid)
        if w is None or not w["one_leg"]:
            return None
        before = [x for x in trade(n.sid, n.symbol) if x.seq < n.seq]
        if n.thread == w["thread"] and any(x.opens and x.status is None for x in before):
            # ── SNX_LIVE_SAFE_20261228 ── (DEF-343) KILL sells what the entry order has filled so far, never more: only for a strategy that goes on following it
            sure = sum(x.filled for x in before if x.opens) - booked(n.sid, n.symbol) - sum(x.filled if x.status == "DEAD" else x.qty for x in before if not x.opens)
            return None if n.sid in FOLLOWS and sure >= n.qty else "its entry order has not ended yet"
        bought = sum(x.filled if x.status else x.qty for x in before if x.opens) - booked(n.sid, n.symbol)   # ── BB_WATCHER_20261225 ──
        closing = sum(x.filled if x.status == "DEAD" else x.qty for x in before if not x.opens)
        if bought - closing >= n.qty:
            return None
        if any(x.opens and x.status == "DEAD" and x.filled for x in before):
            return f"only {bought} of its entry order was filled"
        ahead = any(not x.opens and x.status != "DEAD" and x.thread != n.thread
                    and (x.status is None or x.t >= w["t"] - RECENT_S) for x in before)
        return "another closing order for this trade was sent before it" if ahead else None


def _reset_for_tests() -> None:
    with _LOCK:
        for d in (_NOTES, _GTTS, _CALLS, _LAST, _KILL, _BOOKED, _HOLD):
            d.clear()
