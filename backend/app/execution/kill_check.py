# backend/app/execution/kill_check.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-339, DEF-265, DEF-266) the two looks around a KILL. The KILL itself is unchanged:
# kill_switch.py asks each strategy to close what it holds, as before.
#
# BEFORE it closes (before()). A strategy closes what it knows. An entry order that still waits at the broker is not
# in there: KILL said "closed", and the order filled later, in PAPER mode, with no stop. So what the strategy has on
# its way comes to an end first:
#   * one leg per trade (ONE_LEG): its waiting entry order is cancelled, and its orders, its order calls and the row
#     it writes after them get the time to end (WAIT). With nothing on its way, the normal case, there is no wait.
#     A closing order that rests, its own or the one its stop has sent, gets a fresh price: no second one goes out.
#   * several legs: the entry it is in the middle of is finished, or taken back, by the strategy itself.
# AFTER it closed (left()), the broker says what is left: positions that no trade in the app explains, orders that
# still wait, stop orders (GTT) without a position. The strategy's own entry order that still waits is cancelled, and
# so are an order and a GTT of its own with no position behind them (a stop order that fits what is still open there
# stays, and is named with it). Everything else is only NAMED: no order is sent from here.
#
# Every read is strict (a list that cannot be read is never "empty"), and bound in time.
from __future__ import annotations

import threading
import time
from typing import Dict, List, Optional

from app.execution import order_notes as ON

ONE_LEG = ("SCALP_V1", "SCALP_V3", "SCALP_V5", "HA_V1", "BB_V1", "BB_V2", "ORB_V1", "EMC_V1", "BRK_V1", "BB_V3", "SNX_V1")   # ── BB3_PAPER_20261226 ── BB_V3 ── SNX_V1_20261228 ── SNX_V1
FOLLOWS = ON.FOLLOWS                                       # ── SNX_LIVE_SAFE_20261228 ── these close although their entry order has not ended
# A short and its hedge. The short is bought back first, and stays in the book until the hedge is sold too.
PAIR = ("TMA_V1", "TMA_V2", "VET_V1")
# What KILL waits for, in this order, and how long at most. "order": an order without an end. "calls": its threads are
# still busy with one. "stop": its stop has filled at the broker, and the strategy books that by itself (Harbor looks
# every 30 seconds). "list": a fill that the broker's list of positions does not show yet, which reads as "flat".
WAIT = {"order": 45.0, "calls": 10.0, "stop": 40.0, "list": 20.0}
ORDER_WAIT_OPEN_S = 10.0            # for "order" when another trade of it is open: that one is not kept waiting
NO_ANSWER_S = 75.0                  # ── NO_ANSWER_20261228 ── for "order" when the broker gave no answer to one: a minute says whether it arrived
LEGS_WAIT_S = (90.0, 20.0)          # an entry of several legs: with nothing open yet, and with something open
RESERVED_OLD_S = 300.0              # no entry takes that long
LEFT_WAIT_S = 25.0
GRACE_S = 3.0                       # an entry order normally fills at once: it is not cancelled in its first seconds
CALM_S = 3.0                        # the strategies look at their orders every two seconds
ASK_AGAIN_S = 5.0
READ_S = 4.0
FRESH_S = 0.5
POLL_S, LOOK_S = 0.5, 1.5
STOP_ORDER_S = 5.0                  # a stop that has fired: its order is in the broker's list by then, or there is none
NOT_CHECKED = "The app could not check at the broker whether anything is left. Look there yourself."
# Said wherever the user is told to close something in Kite: the app's stop order knows nothing of that.
STOP_TOO = "Delete its stop order (GTT) there too, if it has one: left behind, it opens a new position when it fires."

_clock, _sleep = time.monotonic, time.sleep
_LOCK = threading.Lock()
_HELD: Dict[str, set] = {}          # the contracts each strategy had open when its last KILL began
_ASKED: Dict[str, dict] = {}        # what its KILL has asked the broker to change, and when
_SEEN: Dict[tuple, tuple] = {}      # (broker, list) -> (when it was asked, its answer)
_ASKING: Dict[tuple, threading.Lock] = {}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass


def _ex(sid: str):
    """The broker router the strategy trades through, without its facade: a look is not an order of the strategy."""
    from app.execution import executor_factory as EF
    ex = EF.get_executor_for_strategy(sid)
    return ex._router(ex.broker) if hasattr(type(ex), "_router") else ex


# ── the reads ──────────────────────────────────────────────────────────

def _read(fn, *args):
    """One call to the broker. None = it failed or took longer than READ_S: KILL goes on without it."""
    box: list = []

    def go():
        try:
            box.append(fn(*args))
        except Exception as e:
            _audit(f"[KILL][LOOK] {getattr(fn, '__name__', 'call')} failed: {e!r}")
    t = threading.Thread(target=go, name="kill-look", daemon=True)
    t.start()
    t.join(READ_S)
    return box[0] if box else None


def _account(ex) -> int:
    return id(getattr(ex, "_executor", ex))


def _ask(ex, name: str):
    """One of the broker's lists, or None. KILLs that run at the same time share an answer: Kite allows ten requests
    a second, and the strategies that are closing need them too."""
    key = (_account(ex), name)
    now = _clock()
    with _LOCK:
        lock = _ASKING.setdefault(key, threading.Lock())
    with lock:
        t, out = _SEEN.get(key, (-1e9, None))
        if now - t >= FRESH_S:
            t, out = _clock(), _read(getattr(ex, name))
            _SEEN[key] = (t, out)
        return out


def _can(ex, name: str) -> bool:
    """Does the broker behind this executor have the read at all? (Angel One has none for its stop orders.)"""
    return callable(getattr(getattr(ex, "_executor", ex), name, None))


def _can_check(ex) -> bool:
    """── ANGEL_STRICT_20261229 ── What is left can be checked only where positions AND stop orders are read strictly."""
    return _can(ex, "get_open_positions_or_none") and _can(ex, "get_gtts_or_none")


def _orders(ex) -> Optional[Dict[str, dict]]:
    """Today's orders at the broker, by id. An empty list, although the app has sent orders today (also before a restart),
    is no answer."""
    from app.execution import broker_truth as BT
    rows = _ask(ex, "get_orders")
    if not isinstance(rows, list) or (not rows and (ON.order_ids() or BT.app_order_ids())):
        return None
    out = {}
    for o in rows:
        st, qty = str(o.get("status") or "").upper(), int(float(o.get("quantity") or 0))
        done = int(float(o.get("filled_quantity") or o.get("filledshares") or 0))
        oid = str(o.get("order_id") or o.get("orderid") or "")
        out[oid] = {"id": oid, "symbol": str(o.get("tradingsymbol") or ""), "qty": qty, "status": st,
                    "side": str(o.get("transaction_type") or o.get("transactiontype") or "").upper(),
                    "filled": done or (qty if st == "COMPLETE" else 0), "works": st != "COMPLETE" and st not in ON.DEAD}
    return out


def _positions(ex) -> Optional[dict]:
    """{"net": {contract: quantity}, "flow": {contract: (bought, sold) today}}. flow None: this broker's list does
    not say, or leaves out what is flat."""
    from app.recon import recon_core as RC
    if _can(ex, "get_positions_raw_or_none"):
        raw = _ask(ex, "get_positions_raw_or_none")
        if not isinstance(raw, dict):
            return None
        return {"net": RC.broker_book(None, raw), "flow": {s: (f["bq"], f["sq"]) for s, f in RC.broker_day_flows(raw).items()}}
    rows = _ask(ex, "get_open_positions_or_none") if _can(ex, "get_open_positions_or_none") else None
    if rows is None:
        return None
    net: Dict[str, int] = {}
    for p in rows:
        s = str(p.get("tradingsymbol") or "")
        net[s] = net.get(s, 0) + int(p.get("quantity") or 0)
    return {"net": net, "flow": None}


def _shown(pos: dict, book: Dict[str, dict], sym: str) -> bool:
    """Does the list of positions have every fill of today that the list of orders has? (It can be seconds behind.)"""
    if pos["flow"] is None:
        return True
    done = [sum(o["filled"] for o in book.values() if o["symbol"] == sym and o["side"] == side) for side in ("BUY", "SELL")]
    return tuple(done) == tuple(pos["flow"].get(sym, (0, 0)))


def _gtts(ex) -> Optional[Dict[str, dict]]:
    """The broker's GTTs by id: {"symbol", "q": what it buys (+) or sells (-) when it fires, "on": still active, "fired",
    "orders": ids of the orders it sent then, "failed": the broker refused such an order}."""
    from app.recon import stop_audit as SA
    rows = _ask(ex, "get_gtts_or_none")
    if rows is None:
        return None
    out = {}
    for g in rows:
        res = [o.get("result") or {} for o in g.get("orders") or []]
        ids = [(r.get("order_result") or {}).get("order_id") or r.get("order_id") for r in res]
        st = str(g.get("status") or "").lower()
        out[str(g.get("id"))] = {"symbol": SA._gtt_sym(g), "q": SA._buys(g) or -SA._buys(g, "SELL"), "on": st == "active",
                                 "fired": st == "triggered", "orders": [str(i) for i in ids if i],
                                 "failed": any(str((r.get("order_result") or {}).get("status") or "").lower() == "failed" for r in res)}
    return out


def _legs(*sids: str) -> Optional[list]:
    """[(contract, strategy, signed quantity)] of these strategies' open LIVE legs in the app's book. None = it cannot be read."""
    from app.recon import recon_core as RC
    legs: list = []
    bad = RC.app_book(list(sids), legs)[2]
    return None if bad else legs


def _open(sid: str) -> set:
    return {leg[0] for leg in _legs(sid) or []}


def _what(sym: str, q: int) -> str:
    return f"{'BUY' if q > 0 else 'SELL'} {abs(q)} {sym}"


def _open_there(sid: str, legs: list) -> Dict[str, int]:
    """{contract: signed quantity} of the legs the strategy has open in the book, without what its closing orders have
    filled since: a PAIR's short stays in the book until its hedge is sold, and a trade that is closed in part or by its
    stop stays there whole. (Those with more legs write each one down as soon as it is closed.)"""
    out: Dict[str, int] = {}
    for sym, who, q in legs:
        if who == sid:
            out[sym] = out.get(sym, 0) + q
    for sym, q in out.items() if sid in ONE_LEG + PAIR else ():
        done = sum(n.filled for n in ON.trade(sid, sym) if not n.opens)
        out[sym] = min(0, q + done) if q < 0 else max(0, q - done)
    return out


def open_text(sid: str) -> str:
    """Its open LIVE legs, for a message: "SELL 65 …, BUY 65 …". What is closed at the broker by now is left out:
    whoever closes that once more by hand opens a new position."""
    legs = _legs(sid) or []
    try:
        _adopt(sid, _ex(sid))
        _learn(ON.unresolved(sid))
        return ", ".join(_what(sym, q) for sym, q in _open_there(sid, legs).items() if q)
    except Exception as e:
        _audit(f"[KILL][{sid}] every leg of the book is named: {e!r}")
        return ", ".join(_what(sym, q) for sym, _, q in legs)


def closed_text(sid: str) -> str:
    """Said instead when nothing of that is open at the broker any more, and the book still has it: "" = not so."""
    legs = _legs(sid) or []
    done = [_what(sym, q) for sym, _, q in legs] if legs and not any(_open_there(sid, legs).values()) else []
    return (f"{', '.join(done)}: closed at the broker, and the app has not written that down yet. "
            "Look in Kite, and do not close it a second time.") if done else ""


def _own_lots() -> Dict[str, int]:
    """Lots traded by hand, which the user has marked as their own on the broker check's page."""
    from contextlib import closing

    from app.recon import recon_core as RC
    try:
        with closing(RC.connect()) as c:
            return RC.ignores(c)
    except Exception:
        return {}


def _learn(notes: list) -> None:
    """Look up how these orders ended: one read per account."""
    for r in {id(n.router): n.router for n in notes if n.oid}.values():
        book = _orders(r) or {}
        for n in notes:
            if n.router is r and n.oid in book:
                ON.learn(n, book[n.oid]["status"], book[n.oid]["filled"])


def _adopt(sid: str, ex, book: Optional[Dict[str, dict]] = None) -> None:
    """The orders the strategy sent today before the app was restarted: the day file says which they are."""
    from app.execution import broker_truth as BT
    lost = {oid: opens for oid, (who, opens) in BT.order_owners().items() if who == sid}
    for oid in ON.order_ids():
        lost.pop(oid, None)
    if lost and book is None:
        book = _orders(ex)
    for oid, opens in lost.items():
        if oid in (book or {}):
            ON.adopt(sid, opens, book[oid], ex)


def _own_gtts(sid: str) -> list:
    """[(contract, id)] of the stop orders of its open LIVE trades, from where the strategy keeps them."""
    if sid == "SCALP_V3":
        from app.db.scalp_v3_repo import get_all_open_v3_trades
        return [(r.get("hedge_symbol"), r.get("hedge_gtt_id")) for r in get_all_open_v3_trades(paper=False)]
    if sid == "SCALP_V5":
        from app.db.scalpv5_repo import get_all_open_v5_trades
        return [(r.get("symbol"), r.get("gtt_id")) for r in get_all_open_v5_trades(paper=False)]
    if sid in ("BB_V1", "BB_V2"):
        from app.core.engine_registry import BB_ENGINE_REGISTRY
        states = [s for e in BB_ENGINE_REGISTRY for s in (getattr(e, "ce_state", None), getattr(e, "pe_state", None)) if s and s.strategy_id == sid]
        return [(t.symbol, t.gtt_id) for s in states for t in (s.active_trade, s.active_trade_leg2) if t]
    if sid == "BRK_V1":
        from app.db.sqlite import get_conn      # this thread's one connection: the strategy closes its trade with it next, so it stays open
        from app.db.live_rows import on_book    # ── LIVE_TRADES_TABLE_20261229 ──
        rows = get_conn().execute(on_book(get_conn(), "SELECT symbol, trade_class FROM paper_trades WHERE strategy_name = ? AND state = 'OPEN' AND trade_mode = 'LIVE'"), (sid,)).fetchall()
        return [(r[0], r[1][4:]) for r in rows if str(r[1] or "").startswith("GTT:")]
    from app.db.trades_repo import get_open_trades_for_strategy
    return [(r.get("symbol"), r.get("sl_order_id")) for r in get_open_trades_for_strategy(sid)]


def _adopt_gtts(sid: str, ex) -> None:
    """After a restart of the app order_notes.py knows none of its stop orders."""
    try:
        for sym, gid in _own_gtts(sid):
            if sym and gid:
                ON.adopt_gtt(sid, gid, sym, ex)
    except Exception as e:
        _audit(f"[KILL][{sid}] the numbers of its stop orders could not be read: {e!r}")


def _adopt_stops(sid: str, ex) -> None:
    """Its stops have fired: the orders they sent are closing orders of the trade in hand like its own ones, so that no
    second one goes out beside them. Only when they are for all it holds."""
    held: Dict[str, int] = {}
    for sym, _, q in _legs(sid) or []:
        held[sym] = held.get(sym, 0) + q
    for sym, q in held.items():
        mine = ON.stops(sid, sym)
        at = (_gtts(ex) or {}) if mine else {}
        ids = [i for g in mine for i in at.get(g["id"], {"orders": []})["orders"]]
        book = (_orders(ex) or {}) if ids else {}
        sent = [book[i] for i in ids if i in book]
        if sent and sum(o["qty"] if o["works"] else o["filled"] for o in sent) >= abs(q):
            for o in sent:
                if o["id"] not in ON.order_ids():
                    _audit(f"[KILL][{sid}] its stop has fired: {o['side']} {o['qty']} {sym} ({o['id']}), {o['status']}")
                    ON.adopt(sid, False, o, ex, old=False)


def _cancel(router, oid: str, what: str, asked: dict) -> None:
    if _clock() - asked.get(oid, -1e9) >= ASK_AGAIN_S:
        asked[oid] = _clock()
        _audit(f"[KILL] cancelling {what} ({oid})")
        _read(router.cancel_order, oid)


def _reprice(router, oid: str, side: str, sym: str, asked: dict) -> None:
    """A closing order that rests: the same order at a fresh price. (A broker that cannot do that leaves it as it is.)"""
    fresh = getattr(router, "fresh_buy_exit_limit" if side == "BUY" else "fresh_sell_exit_limit", None)
    modify, key = getattr(router, "modify_order", None), ("price", oid)
    if fresh and modify and _clock() - asked.get(key, -1e9) >= ASK_AGAIN_S:
        asked[key] = _clock()
        q = _read(fresh, sym)
        if q:
            _audit(f"[KILL] closing order {side} {sym} ({oid}) at a fresh price: {q[0]}")
            _read(modify, oid, q[0], sym)


# ── before the strategy closes ─────────────────────────────────────────

def _reserved(sid: str) -> bool:
    """Is it in the middle of an entry of several legs?"""
    from app.execution import broker_truth as BT
    since = BT.LEDGER.reserved_since(sid)
    return since is not None and time.time() - since < RESERVED_OLD_S


def entry_running(sid: str) -> bool:
    """Is an entry of this strategy still on its way? The broker is asked only when nobody has seen how one ended."""
    if _reserved(sid):
        return True
    late = [n for n in ON.unresolved(sid) if n.opens]
    if late:
        _learn(late)
    return any(n.status is None for n in late)


def _order_waits(sid: str, asked: dict) -> bool:
    late = ON.unresolved(sid)
    if late:
        _learn(late)
    waits: Dict[str, list] = {}
    for n in late:
        if n.status is None and n.oid and _clock() - n.t >= GRACE_S:
            if n.opens:
                _cancel(n.router, n.oid, f"{sid}'s entry order {n.text()}", asked)
            else:
                waits.setdefault(n.symbol, []).append(n)
    legs = (_legs(sid) or []) if waits else []
    for sym, ns in waits.items():               # its own exit rests, and its stop has fired as well: together they close no more than it holds
        trade = ON.trade(sid, sym)              # (a row that is closed too early says nothing: then what it had bought counts)
        had = abs(sum(q for s, _, q in legs if s == sym)) or sum(x.filled for x in trade if x.opens) - ON.booked(sid, sym)   # ── BB_WATCHER_20261225 ──
        room = had - sum(x.filled for x in trade if not x.opens)
        for i, n in enumerate(ns if had else ()):
            if n.qty - n.filled <= room:
                room -= n.qty - n.filled
                _reprice(n.router, n.oid, n.side, sym, asked)
            elif i or room <= 0:
                _cancel(n.router, n.oid, f"{sid}'s second closing order {n.text()}", asked)
    return any(n.status is None for n in late)


def _stop_waits(sid: str, ex, asked: dict) -> bool:
    """Everything it holds has been closed by its own stops, and the strategy has not booked that yet."""
    held = _open(sid)
    mine = {sym: ON.stops(sid, sym) for sym in held}
    at = (_gtts(ex) or {}) if any(mine.values()) else {}
    sent: list = []
    for gs in mine.values():
        own = [at[g["id"]] for g in gs if g["id"] in at]
        if not own or not own[-1]["fired"] or own[-1]["failed"] or any(g["on"] for g in own):
            return False
        if not own[-1]["orders"] and _clock() - asked.setdefault("stop", _clock()) >= STOP_ORDER_S:
            return False                        # no order came of it: the trade has no stop, so KILL closes it now
        sent += own[-1]["orders"]
    book = (_orders(ex) or {}) if held else {}
    return bool(held) and all(book[i]["status"] == "COMPLETE" for i in sent if i in book)


def _list_waits(sid: str, ex) -> bool:
    new = {n.symbol for n in ON.today(sid) if n.filled and _clock() - (n.ended or n.t) < ON.RECENT_S}
    pos, book = (_positions(ex), _orders(ex)) if new else (None, None)
    if pos is None or book is None:
        return False
    if pos["flow"] is None:
        return any(not pos["net"].get(s) for s in new & _open(sid))
    return any(not _shown(pos, book, s) for s in new)


def before(sid: str) -> dict:
    """Runs in KILL's own thread, right before the strategy closes. → "held": the contracts it has open; "texts": the
    entry orders that did not end; "run": False = there is nothing but such an order, so it must not close now: Scala
    would sell what was never bought. Never raises."""
    out: dict = {"held": set(), "run": True, "texts": []}
    ON.kill_begins(sid, sid in ONE_LEG)
    try:
        out["held"] = _open(sid)
        if sid in ONE_LEG:
            _settle(sid, out)
        else:
            t0 = _clock()
            while _reserved(sid) and _clock() - t0 < LEGS_WAIT_S[bool(out["held"])]:
                _sleep(POLL_S)
        out["held"] |= _open(sid)
    except Exception as e:
        _audit(f"[KILL][{sid}] not checked before closing: {e!r}")
    _HELD[sid] = out["held"]
    return out


def ended(sid: str) -> None:
    """KILL is over, closed or not."""
    ON.kill_ends(sid)


def watched(sid: str) -> None:
    """KILL did not get it flat, and goes on watching."""
    ON.kill_watched(sid, True)


def unwatched(sid: str) -> None:
    ON.kill_watched(sid, False)


def _settle(sid: str, out: dict) -> None:
    ex = _ex(sid)
    _adopt(sid, ex)
    _adopt_gtts(sid, ex)
    asked = _ASKED[sid] = {}
    since: dict = {}
    over: set = set()
    waits = {"order": lambda: _order_waits(sid, asked), "calls": lambda: ON.busy(sid, CALM_S),
             "stop": lambda: _stop_waits(sid, ex, asked), "list": lambda: _list_waits(sid, ex)}
    while True:
        _adopt_stops(sid, ex)
        why = next((w for w in WAIT if w not in over and waits[w]()), None)
        if why is None:
            break
        if why not in since:
            since[why] = _clock()
            _audit(f"[KILL][{sid}] waits: {why}")
        limit = ORDER_WAIT_OPEN_S if why == "order" and (sid in FOLLOWS or _open(sid) - {n.symbol for n in ON.unresolved(sid)}) else WAIT[why]      # ── SNX_LIVE_SAFE_20261228 ──
        if why == "order" and limit != ORDER_WAIT_OPEN_S and any(n.unanswered is not None and not n.oid for n in ON.unresolved(sid)):
            limit = NO_ANSWER_S                 # ── NO_ANSWER_20261228 ── (DEF-369) before that is over KILL can send nothing for it
        if _clock() - since[why] >= limit:
            over.add(why)
        else:
            _sleep(POLL_S)
    late = [n for n in ON.unresolved(sid) if n.opens]
    then = "Cancel it in Kite. The app sells at once what it still buys." if sid in FOLLOWS else "Cancel it in Kite, then press KILL again."      # ── SNX_LIVE_SAFE_20261228 ──
    out["texts"] = [f"The entry order {n.text()} still waits at the broker, and the app could not cancel it. {then}" if n.oid or n.unanswered is None else
                    f"Nobody can say yet whether the entry order {n.text()} reached the broker. Look there under Orders and Positions."      # ── NO_ANSWER_20261228 ──
                    for n in late]
    out["run"] = sid in FOLLOWS or not late or bool(_open(sid) - {n.symbol for n in late})


def push(sid: str) -> None:
    """The strategy has sent its closing order, and KILL waits for the fill: one that rests gets a fresh price."""
    if sid in ONE_LEG:
        _order_waits(sid, _ASKED.setdefault(sid, {}))


# ── after it closed ────────────────────────────────────────────────────

def _in_between(sid: str) -> set:
    """The contracts for which nobody can say what this strategy has right now: an order of it has no end yet, or has
    ended a moment ago and may not be written down."""
    return {n.symbol for n in ON.today(sid) if n.status is None or _reserved(sid) or _clock() - (n.ended or n.t) < CALM_S}


def _look(sid: str, ex, asked: dict) -> Optional[dict]:
    """{"left": [texts], "known": were the broker's lists complete?}, or None = one of them could not be read."""
    from app.execution import broker_truth as BT
    legs, book, pos, gtts = _legs(*{sid, *BT._db_sids()}), _orders(ex), _positions(ex), _gtts(ex)
    if book is None and not (_HELD.get(sid) or ON.today(sid) or sid in {who for who, _ in BT.order_owners().values()}):
        book = {}                               # it held nothing and has sent nothing today: only an older stop order can be left
    if legs is None or book is None or pos is None or gtts is None:
        return None
    _adopt(sid, ex, book)
    syms = _HELD.get(sid, set()) | {n.symbol for n in ON.today(sid)}
    known, texts = not ON.busy(sid, 0) and not any(n.unanswered is not None and not n.oid for n in ON.unresolved(sid)), []      # ── NO_ANSWER_20261228 ──
    others = set()                              # contracts on which another strategy is in the middle of something
    for s in ON.sids():
        for n in ON.unresolved(s):
            if n.oid in book:
                ON.learn(n, book[n.oid]["status"], book[n.oid]["filled"])
        if s != sid:
            others |= _in_between(s)
    # a list that lacks one of its orders is older than that order: it cannot say what is left
    known = known and not syms & others and not [n for n in ON.today(sid) if n.oid and _account(n.router) == _account(ex) and n.oid not in book]

    held = {s for s, _, _ in legs}
    for sym, q in _open_there(sid, legs).items():
        if q:                                   # KILL found it flat, and then this one was written down
            texts.append(f"Still open: {_what(sym, q)}. Set the strategy to LIVE and press KILL again, or close it in Kite. {STOP_TOO}")
    own, rest = _own_lots(), {}
    there = [_open_there(who, legs) for who in {who for _, who, _ in legs} if BT._same_account(sid, who)]
    for sym in syms - others:
        if _shown(pos, book, sym):
            rest[sym] = pos["net"].get(sym, 0) - own.get(sym, 0) - sum(t.get(sym, 0) for t in there)
        else:
            known = False

    mine = {n.oid: n for n in ON.today(sid)}
    closing: Dict[str, list] = {}               # the closing orders that are at work there: [how much of it, what it says]
    ours = {g["id"]: g for g in ON.gtts(sid)}
    fired = {i: gid in ours for gid, g in gtts.items() for i in g["orders"]}
    theirs = set(BT.order_owners()) | ON.order_ids()
    for o in book.values():
        if not o["works"] or o["symbol"] not in syms:
            continue
        what, oid, sym, todo = f"{o['side']} {o['qty']} {o['symbol']}", o["id"], o["symbol"], o["qty"] - o["filled"]
        if oid in mine and mine[oid].opens:
            _cancel(ex, oid, what, asked)
            texts.append(f"The entry order {what} still waits at the broker, and the app could not cancel it. Cancel it in Kite.")
        elif oid in mine or fired.get(oid):
            room = abs(rest[sym]) - sum(c[0] for c in closing.get(sym, [])) if sym in rest else None
            if room is not None and todo > room and (not rest[sym] or (sym in closing and sid in ONE_LEG)):     # nothing left that it could close: it would open a new position
                _cancel(ex, oid, what, asked)
                texts.append(f"The order {what} still waits at the broker, with nothing left to close, and the app could not cancel it. "
                             "Cancel it in Kite.")
            else:
                closing.setdefault(sym, []).append((todo, what))
                if sid in ONE_LEG and room is not None and todo <= room:
                    _reprice(ex, oid, o["side"], sym, asked)
        elif oid not in theirs and o["symbol"] not in held:
            texts.append(f"The order {what} waits at the broker, and no strategy follows it. Check it in Kite.")

    stay: Dict[str, list] = {}                  # the stop orders of what is still open at the broker: named with it below
    for gid, g in gtts.items():
        sym = g["symbol"]
        over = rest.get(sym, 0)
        if not g["on"] or (gid not in ours and (sym not in syms or sym in held)):
            continue
        if gid in ours:
            if any(s == ours[gid]["symbol"] and who == sid for s, who, _ in legs):
                continue
            if g["q"] * over < 0 and abs(g["q"]) <= abs(over) and sym not in closing:     # it closes that, and no more: its only protection
                stay.setdefault(sym, []).append(g["q"])
                continue
            if _read(ours[gid]["router"].cancel_gtt_verified, gid, 0):     # one try: the next look is the next one
                if getattr(ours[gid]["router"], "gtt_last_state", lambda g: None)(gid) != "triggered":
                    ON.gtt_gone(sid, gid)
                continue
        elif pos["net"].get(sym):
            if g["q"] * over < 0:
                stay.setdefault(sym, []).append(g["q"])
            continue
        texts.append(f"A stop order (GTT) for {sym} is still active at the broker, with no position behind it. "
                     "Delete it in Kite, or it opens a new position when it fires.")

    still = {g["id"] for g in ON.gtts(sid)}
    for sym, works in closing.items():
        bare = "" if any(g["on"] and g["symbol"] == sym and gid in still for gid, g in gtts.items()) else " No stop order (GTT) protects the position now."
        texts += [f"The closing order {what} has not filled yet. Check it in Kite.{bare}" for _, what in works]
    for sym, q in sorted(rest.items()):
        if q and sym not in closing:
            what, stops = _what(sym, q), ", ".join(_what(sym, g) for g in stay.get(sym, []))
            texts.append((f"Still open at the broker: {what}. Close it in Kite, unless these are your own lots." if pos["net"].get(sym, 0) == q else
                          f"The broker's position in {sym} differs from the app's trades by {what}. Check it in Kite.")
                         + (f" Its stop order (GTT) {stops} is still active: delete it there too, or it opens a new position when it fires." if stops else ""))
    return {"left": texts, "known": known}


def left(sid: str, once: bool = False) -> dict:
    """What is left at the broker of this strategy's contracts of today: {"left": [texts], "known": could the broker be
    read to the end?}. The broker's lists are behind the fills, so it looks again for LEFT_WAIT_S. Never raises."""
    out: dict = {"left": [], "known": False}
    try:
        from app.execution import broker_truth as BT
        if not _HELD.get(sid) and not ON.today(sid) and not ON.gtts(sid) and sid not in {who for who, _ in BT.order_owners().values()}:
            return {"left": [], "known": True}      # nothing of today, so nothing to ask the broker
        ex, t0, asked = _ex(sid), _clock(), {}
        while _can_check(ex):
            out = _look(sid, ex, asked) or {**out, "known": False}
            if (out["known"] and not out["left"]) or once or _clock() - t0 >= LEFT_WAIT_S:
                break
            _sleep(LOOK_S)
    except Exception as e:
        _audit(f"[KILL][{sid}] not checked after closing: {e!r}")
        out["known"] = False
    if out["left"] or not out["known"]:
        _audit(f"[KILL][{sid}] at the broker: {out}")
    return out


def can_ask(sid: str) -> bool:
    """Does its broker say what is left at all? Angel One does not: there "not checked" is the last word. False only when that is sure."""
    try:
        return _can_check(_ex(sid))
    except Exception:
        return True


def traded_today() -> List[str]:
    """Every strategy with an order of today."""
    from app.execution import broker_truth as BT
    return sorted({who for who, _ in BT.order_owners().values()} | {s for s in ON.sids() if ON.today(s)})


def _reset_for_tests() -> None:
    for d in (_HELD, _ASKED, _SEEN, _ASKING):
        d.clear()
