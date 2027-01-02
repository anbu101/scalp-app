# backend/app/execution/broker_truth.py
#
# ── BROKER_TRUTH_20261114 ── ONE place that decides what the app may believe
# about the broker. Written after 13 Nov 2026 (three live strategies on one
# account) exposed two assumptions baked into every exit path and monitor:
#
#   1. "An empty answer means nothing is there."  get_gtts() / get_open_
#      positions() return [] when they CANNOT read (stale morning token, 05:00
#      session flush, network). The GTT monitors read [] as "GTTs gone AND
#      position gone" and booked BROKER_EXIT on live shorts that were still
#      open — at 07:43 on app start, and again at 05:00 the next morning.
#   2. "The broker's net position on a symbol is MY position."  True only
#      while one strategy holds that contract. Velvet and Timberwolf were
#      both short 25050 CE: Velvet's exit saw "still short" after its own
#      buy-back had filled, bought again, and closed Timberwolf's short.
#
# The rules, used by Icarus, Timberwolf, Tigris and Velvet:
#
#   * read_positions() / read_gtts()  — None means UNREADABLE. Never [].
#   * session_open()                  — broker-side events (a GTT firing, a
#                                       fill) only happen 09:15–15:40 on a
#                                       trading day. Outside it a monitor
#                                       infers nothing, whatever it reads.
#   * LEDGER                          — every live manager registers a view of
#                                       the legs it holds, and reserves the
#                                       symbols of an entry before its first
#                                       order. `others(symbol, me)` is what
#                                       OTHER strategies hold there.
#   * own_net_qty()                   — the broker's net quantity for a symbol
#                                       ONLY when this strategy is its sole
#                                       holder; None when unreadable OR shared.
#                                       Every caller already treats None as
#                                       "trust my own orders' fills" — which
#                                       is exactly right for a shared contract.
#   * open_block() / open_claim()     — OPEN_GUARD_20261217: an OPENING order
#                                       never takes the other side of a
#                                       contract this account already holds
#                                       (another strategy's or its own), and
#                                       never opens blind (see below).
#
# Pure helpers, no I/O of their own, never raise.
from __future__ import annotations

import threading
import weakref
import json as json
import os as os
import time as time
from datetime import datetime, timedelta as _td, timezone as _tz
from pathlib import Path
from typing import Callable, Dict, List, Optional

FENCE = "BROKER_TRUTH_20261114"


# ── strict reads ───────────────────────────────────────────────────────────
def is_angel(executor) -> bool:
    """── ANGEL_STRICT_20261229 ── Angel One: only its positions are read in the app's form. Its orders carry no tag."""
    return bool(getattr(getattr(executor, "_executor", executor), "IS_ANGEL", False))


def read_positions(executor) -> Optional[Dict[str, int]]:
    """{tradingsymbol: net qty} from a SUCCESSFUL read; None = unreadable.
    An executor without a strict read is unreadable by definition."""
    fn = getattr(executor, "get_open_positions_or_none", None)
    if not callable(fn):
        return None
    try:
        pos = fn()
    except Exception:
        return None
    if pos is None:
        return None
    out: Dict[str, int] = {}
    try:
        for p in pos:
            s = str(p.get("tradingsymbol") or "")
            if s:
                out[s] = out.get(s, 0) + int(p.get("quantity") or 0)
    except Exception:
        return None
    return out


def read_gtts(executor) -> Optional[List[dict]]:
    """The broker's GTT list from a SUCCESSFUL read; None = unreadable."""
    fn = getattr(executor, "get_gtts_or_none", None)
    if not callable(fn):
        return None
    try:
        g = fn()
    except Exception:
        return None
    return None if g is None else list(g)


# ── STRICT_READS_ALL_20261115 ── the same truth for every other strategy ────
# The strategies outside the core four (and the older slot reconciliation
# job) still called get_open_positions() / get_gtts(), which answer [] when
# the session is not ready — "nothing is there" — and then closed LIVE trades
# on it (the 13/14 Nov shape). Every one of those call sites already treats an
# EXCEPTION as "cannot tell → do nothing this cycle", so the drop-in readers
# below turn an unreadable answer into exactly that exception.
#   * a broker with strict readers (Zerodha): None → BrokerUnreadable;
#   * a broker without them (Dhan, test stubs): the old call, unchanged. Angel One reads its positions strictly
#     since ANGEL_STRICT_20261229; its GTT list has no strict reader, and through the account facade it stays unreadable;
#   * in_session_only=True (the periodic monitors): outside the derivatives
#     session nothing may be inferred — a GTT cannot fire then.
class BrokerUnreadable(Exception):
    """The broker's answer could not be read — nothing may be concluded."""


def _strict_capable(executor, name: str) -> bool:
    raw = getattr(executor, "_executor", executor)
    return callable(getattr(raw, name, None))


def infer_allowed(executor) -> bool:
    """False when a strict-capable broker is outside the derivatives session."""
    if not _strict_capable(executor, "get_open_positions_or_none"):
        return True
    return session_open()


def positions_strict(executor, *, in_session_only: bool = False) -> list:
    """Drop-in for executor.get_open_positions(): the same list, or raises
    BrokerUnreadable instead of returning an empty list it cannot vouch for."""
    if not _strict_capable(executor, "get_open_positions_or_none"):
        return list(executor.get_open_positions() or [])
    if in_session_only and not session_open():
        raise BrokerUnreadable("outside the derivatives session — nothing inferred")
    pos = executor.get_open_positions_or_none()
    if pos is None:
        raise BrokerUnreadable("positions unreadable (session not ready or call failed)")
    return list(pos)


def gtts_strict(executor, *, in_session_only: bool = False) -> list:
    """Drop-in for executor.get_gtts(): the same list, or raises BrokerUnreadable."""
    if not _strict_capable(executor, "get_gtts_or_none"):
        # ── ANGEL_STRICT_20261229 ── (TD-414) Angel One: its get_gtts() raises when it cannot read, and the session rule
        # of the monitors holds for it as for every broker whose positions are read strictly.
        if in_session_only and _strict_capable(executor, "get_open_positions_or_none") and not session_open():
            raise BrokerUnreadable("outside the derivatives session — nothing inferred")
        return list(executor.get_gtts() or [])
    if in_session_only and not session_open():
        raise BrokerUnreadable("outside the derivatives session — nothing inferred")
    g = executor.get_gtts_or_none()
    if g is None:
        raise BrokerUnreadable("GTT list unreadable (session not ready or call failed)")
    return list(g)


def session_open() -> bool:
    """True only while the derivatives session is open (holiday-aware).
    Fail CLOSED: if the calendar cannot be read, nothing may be inferred."""
    try:
        from app.utils.market_hours import is_market_open
        return bool(is_market_open())
    except Exception:
        return False


# ── GTT_MONITOR_PROOF_20261115 ── which orders did THIS APP place? ──────────
# "A COMPLETE exit-side order on the contract" is the evidence the monitors
# use when a GTT has not listed its own order, and the proof that a leg which
# reads flat really was closed by the broker or by hand. But on one account
# that order can be ANOTHER strategy's exit (Icarus booked Tigris's buy-back
# as its own stop fill). A GTT's order and a manual order are never placed by
# the app, so: every order the ExecutionRouter places is noted here, and that
# evidence may only come from orders that are NOT in this set.
# An order a strategy has CLAIMED — a GTT fill a monitor booked, a GTT order a
# forced exit adopted, a manual exit accepted as proof for one leg — is noted
# too, so the same order can never serve a second strategy.
# In memory, and appended to a small per-day file so a restart keeps today's.
_APP_ORDERS: set = set()
_APP_ORDERS_DAY: List[str] = [""]
_APP_ORDERS_LOCK = threading.Lock()
_APP_ORDERS_OWNER: Dict[str, tuple] = {}       # ── ACCOUNT_GUARD_20261224 ── {order id: (strategy, does it open a trade?)}


# ── TEST_RUN_GUARD_20261126 ── (DEF-105 / DEF-044) a test run never touches the real
# ~/.scalp-app/state. SCALP_TEST_MODE=1 (set by run_suites / the master suite) was the only
# switch, so a suite run BY HAND (python3 test_x.py, pytest, test_ic_gtt_strict.py's own
# runner) wrote its fake order ids into the real app_orders_<day>.txt, and every later run
# that day read them back as the app's own orders (DEF-044). A pytest process or a script
# named test_*.py now counts as a test run too. The live app is neither.
def _test_run() -> bool:
    import os
    import sys
    tm = os.environ.get("SCALP_TEST_MODE")
    if tm in ("1", "0"):                       # explicit: "1" test, "0" behave as live (path checks)
        return tm == "1"
    main = os.path.basename(sys.argv[0]) if getattr(sys, "argv", None) else ""
    return "pytest" in sys.modules or main.startswith("test_")


def _app_orders_file():
    import os  # noqa: F401
    import time as _t
    from pathlib import Path
    day = _t.strftime("%Y%m%d")
    if _test_run():
        return day, None                      # tests: memory only
    return day, Path.home() / ".scalp-app" / "state" / f"app_orders_{day}.txt"


def _app_orders_roll() -> None:
    day, f = _app_orders_file()
    if _APP_ORDERS_DAY[0] == day:
        return
    _APP_ORDERS_DAY[0] = day
    _APP_ORDERS.clear()
    _APP_ORDERS_OWNER.clear()
    try:
        if f is not None and f.exists():
            for x in f.read_text().splitlines():
                w = x.split()
                if x.startswith("@") and len(w) == 3:              # ── ACCOUNT_GUARD_20261224 ── "@id strategy open|close"
                    _APP_ORDERS_OWNER[w[0][1:]] = (w[1], w[2] == "open")
                elif w:
                    _APP_ORDERS.add(x.strip())
    except Exception:
        pass


def note_app_order(order_id) -> None:
    """Called by the ExecutionRouter for every order it places. Never raises."""
    try:
        oid = order_id[0] if isinstance(order_id, (tuple, list)) else order_id
        if oid in (None, ""):
            return
        oid = str(oid)
        with _APP_ORDERS_LOCK:
            _app_orders_roll()
            if oid in _APP_ORDERS:
                return
            _APP_ORDERS.add(oid)
            _day, f = _app_orders_file()
        # ── EXIT_LATENCY_20261115 ── the day file is written by a background
        # thread: nothing on the order path waits for the disk (this ran
        # between two legs of an entry). Memory is updated at once, above.
        if f is not None:
            _app_orders_persist(f, oid)
    except Exception:
        pass


# ── ACCOUNT_GUARD_20261224 ── (TD-339) whose order it is, for a KILL after a restart: the strategy's own notes
# (order_notes.py) are in memory only. In the same day file, on a line of its own that an older version ignores.
def note_order_owner(order_id: str, sid: str, opens: bool) -> None:
    with _APP_ORDERS_LOCK:
        _app_orders_roll()
        _APP_ORDERS_OWNER[order_id] = (sid, opens)
        _day, f = _app_orders_file()
    if f is not None:
        _app_orders_persist(f, f"@{order_id} {sid} {'open' if opens else 'close'}")


def order_owners() -> Dict[str, tuple]:
    """{order id: (strategy, does it open a trade?)} of today's orders."""
    with _APP_ORDERS_LOCK:
        _app_orders_roll()
        return dict(_APP_ORDERS_OWNER)


_APP_ORDERS_Q: list = []
_APP_ORDERS_WRITER: list = [None]


def _app_orders_persist(f, oid: str) -> None:
    with _APP_ORDERS_LOCK:
        _APP_ORDERS_Q.append((f, oid))
        t = _APP_ORDERS_WRITER[0]
        if t is None or not t.is_alive():
            t = threading.Thread(target=_app_orders_drain, daemon=True, name="AppOrdersWriter")
            _APP_ORDERS_WRITER[0] = t
            t.start()


def _app_orders_drain() -> None:
    import time as _t
    idle = 0
    while idle < 50:                                  # exits after ~5 s with nothing to write
        with _APP_ORDERS_LOCK:
            batch = list(_APP_ORDERS_Q)
            del _APP_ORDERS_Q[:]
        if not batch:
            idle += 1
            _t.sleep(0.1)
            continue
        idle = 0
        try:
            by_file: Dict[object, List[str]] = {}
            for f, oid in batch:
                by_file.setdefault(f, []).append(oid)
            for f, oids in by_file.items():
                f.parent.mkdir(parents=True, exist_ok=True)
                with open(f, "a") as fh:
                    fh.write("".join(o + "\n" for o in oids))
        except Exception:
            pass


def claim_orders(order_ids) -> None:
    """Note order id(s) — a list, or the comma-joined form the managers keep."""
    try:
        if isinstance(order_ids, str):
            order_ids = order_ids.split(",")
        for oid in order_ids or []:
            if oid:
                note_app_order(str(oid).strip())
    except Exception:
        pass


def reset_app_orders() -> None:      # tests: a new fake broker reuses order ids
    with _APP_ORDERS_LOCK:
        _APP_ORDERS.clear()
        _APP_ORDERS_OWNER.clear()
    LEDGER._fired.clear()            # ── OWN_STOP_20270102 ── (…and has nothing of the last one's in its account)


def app_order_ids() -> set:
    """Ids of today's orders placed by this app (all strategies)."""
    try:
        with _APP_ORDERS_LOCK:
            _app_orders_roll()
            return set(_APP_ORDERS)
    except Exception:
        return set()


# ── who holds what (live books only) ───────────────────────────────────────
class LiveLedger:
    """Process-wide view of the LIVE legs each strategy holds.

    A provider returns {tradingsymbol: signed qty} (short negative) for the
    strategy's open live legs — it may OVER-report (a leg mid-exit), never
    under-report. A reservation covers the gap between choosing an entry's
    contracts and the manager's own state showing them."""

    def __init__(self):
        self._lock = threading.RLock()
        # sid -> providers. Several manager objects can exist for one strategy
        # (a restore builds a new one; a paper instance beside the live one):
        # every live object is asked, a dead one drops out by itself, and a
        # paper instance simply answers {} — it can never hide a live holding.
        self._providers: Dict[str, list] = {}
        self._reserved: Dict[str, Dict[str, int]] = {}
        self._reserved_at: Dict[str, float] = {}      # ── ACCOUNT_GUARD_20261224 ── when the running order sequence began
        # ── OPEN_GUARD_20261217 ── {sid: {symbol: (signed qty, expires at)}}:
        # a contract a strategy has CHOSEN and is about to open. Unlike a
        # reservation it outlives release(): it covers the gap from the pick
        # to the order sequence, and from release() to the manager's own
        # state showing the leg. It runs out by itself (CLAIM_TTL_S).
        self._claims: Dict[str, Dict[str, tuple]] = {}
        self._stops: Dict[str, list] = {}             # ── STUCK_STOP_20270101 ── sid -> who answers for its stop orders (stuck_stops)
        self._fired: List[tuple] = []                 # ── OWN_STOP_20270102 ── (strategy, GTT id, contract, its orders, noticed at): see note_fired
        self._clock = time.time

    def register(self, sid: str, provider: Callable[[], Dict[str, int]]) -> None:
        try:
            ref = weakref.WeakMethod(provider)        # bound method: don't keep the manager alive
        except TypeError:
            ref = (lambda p=provider: p)              # plain function
        with self._lock:
            self._providers.setdefault(str(sid), []).append(ref)

    # ── STUCK_STOP_20270101 BEGIN ── (DEF-462)
    def register_stops(self, sid: str, provider: Callable[[], Dict[str, str]]) -> None:
        """`provider` (a bound method; the manager is not kept alive) answers {GTT id: contract}: the stop orders of `sid` at the broker that
        would outlive their leg and are not on its list (GttKillList) yet. It only reads what it has in memory."""
        with self._lock:
            self._stops.setdefault(str(sid), []).append(weakref.WeakMethod(provider))

    def stuck_stops(self) -> List[tuple]:
        """[(strategy, GTT id, contract)] as the strategies answer now. One that cannot answer does not hide the others."""
        out = []
        for sid, refs in list(self._stops.items()):
            for ref in list(refs):
                try:
                    fn = ref()
                    out += [(sid, str(g), str(s)) for g, s in (fn() if fn is not None else {}).items()]
                except Exception:
                    continue
        return out
    # ── STUCK_STOP_20270101 END ──

    def note_fired(self, sid: str, gtt_id: str, symbol: str, orders=()) -> None:
        """── OWN_STOP_20270102 ── (DEF-494) An old stop order of `sid` has fired although its trade was closed (GttKillList.retry): the account
        holds what it bought or sold, and no strategy knows of it. A new trade on the other side would be netted with that, and its strategy
        would believe in a leg that the account does not have. The app is not told when the user closes it in Kite, so block() keeps the
        contract shut for FIRED_S (in memory: a restart forgets it).
        `orders`: what it has sent and what was filled. When the app books all of them as the exit of that trade (claim_orders), it was no old
        stop order: Zerodha's lists were behind, and it was let go too early. Then this does not count. That can happen before this, or later as
        long as `sid` still has the trade in its book. Once it has not, only another strategy can take such an order for its own exit: its leg can
        be smaller, and the rest stays in the account. So this counts then, and also when no number is known."""
        sid, sym, ids = str(sid), str(symbol), frozenset(map(str, orders))
        with self._lock:
            if not ids <= app_order_ids() and not (self._view(sid, True) or {}).get(sym) and not (_db_holders().get(sym) or {}).get(sid):
                ids = frozenset()
            self._fired.append((sid, str(gtt_id), sym, ids, self._clock()))

    def note_over(self, sid: str, symbol: str) -> None:
        """── LATE_STOPS_20270102 ── (DEF-495) The exit of `sid` and its old stop order have BOTH filled, together more than the leg had. The rest is in
        the account and belongs to no strategy, so block() keeps the contract shut as after note_fired(). There a note does not count once its
        orders are booked as the exit; here they are booked, so this one names none."""
        with self._lock:
            self._fired.append((str(sid), "", str(symbol), frozenset(), self._clock()))

    def unregister(self, sid: str) -> None:
        with self._lock:
            self._providers.pop(str(sid), None)
            self._reserved.pop(str(sid), None)
            self._claims.pop(str(sid), None)          # ── OPEN_GUARD_20261217 ──
            self._stops.pop(str(sid), None)           # ── STUCK_STOP_20270101 ──

    def reserve(self, sid: str, legs: Dict[str, int]) -> None:
        with self._lock:
            if not self._reserved.get(str(sid)):      # ── ACCOUNT_GUARD_20261224 ──
                self._reserved_at[str(sid)] = time.time()
            cur = self._reserved.setdefault(str(sid), {})
            for s, q in (legs or {}).items():
                if s:
                    cur[str(s)] = cur.get(str(s), 0) + int(q or 0)

    def release(self, sid: str, legs: Optional[Dict[str, int]] = None) -> None:
        """── LEDGER_BOOT_20261115 ── with `legs`, only those contracts are
        released; another order sequence of the same strategy keeps its own
        reservation. Without `legs` everything is released (as before)."""
        with self._lock:
            if legs is None:
                self._reserved.pop(str(sid), None)
                return
            cur = self._reserved.get(str(sid))
            if not cur:
                return
            for s in legs:
                cur.pop(str(s), None)
            if not cur:
                self._reserved.pop(str(sid), None)

    def reserved_since(self, sid: str) -> Optional[float]:
        """── ACCOUNT_GUARD_20261224 ── (TD-338) when the order sequence `sid` is
        in the middle of began (epoch), or None when it is not placing any."""
        with self._lock:
            return self._reserved_at.get(str(sid)) if self._reserved.get(str(sid)) else None

    def _view(self, sid: str, booked: bool = False) -> Optional[Dict[str, int]]:
        """Holdings of one strategy; None when its provider failed (unknown). booked = without what it has only chosen or asked for."""
        out: Dict[str, int] = {}
        alive = []
        for ref in list(self._providers.get(sid) or []):
            fn = ref()
            if fn is None:
                continue                              # manager object is gone
            alive.append(ref)
            try:
                for s, q in (fn() or {}).items():
                    q = int(q or 0)
                    # two objects describing the same position must not double it
                    if s and q and abs(q) > abs(out.get(str(s), 0)):
                        out[str(s)] = q
            except Exception:
                return None
        if sid in self._providers:
            self._providers[sid] = alive
        if booked:                                    # ── EMBER_F_20270101 ── (an order to buy may be refused: its claim stays for CLAIM_TTL_S)
            return out
        for s, q in (self._reserved.get(sid) or {}).items():
            if s not in out and q:
                out[s] = int(q)
        # ── OPEN_GUARD_20261217 ── a claimed contract counts as held
        cl = self._claims.get(sid)
        if cl:
            now = self._clock()
            for s, (q, exp) in list(cl.items()):
                if exp <= now:
                    cl.pop(s, None)                   # ran out
                elif s not in out and q:
                    out[s] = int(q)
            if not cl:
                self._claims.pop(sid, None)
        return out

    # ── SAME_STRIKE_20270101 ── (DEF-439) a claim lasts 150 seconds, and for so long settled() could not say whose lots are whose, although the
    # trade was bought and booked long ago: an exit in that time sold its whole quantity, also when the user had just closed the line in Kite.
    def _arrived(self, sid: str, sym: str, q: int, exp: float) -> bool:
        """Is the order behind this claim of `sid` over, all of it bought or sold? Then its own state shows it. The claim is dropped (when the trade
        ends, nobody could tell any more). An open row in the trade book says it too, a minute after the claim: some rows are written
        before the order has filled, and the book is read every few seconds only. In the middle of its orders (reserved): no."""
        if self._reserved.get(sid):
            return False
        have = int((self._view(sid, True) or {}).get(sym, 0))
        if have * q > 0 and abs(have) >= abs(q):
            self.unclaim(sid, [sym])
            return True
        if self._clock() < exp - CLAIM_TTL_S + 60:
            return False
        have = int((_db_holders().get(sym) or {}).get(sid) or 0)
        return have * q > 0 and abs(have) >= abs(q)

    def holders(self, symbol: str, me: Optional[str] = None, booked: bool = False) -> Optional[Dict[str, int]]:
        """{strategy: signed qty} of every OTHER strategy holding `symbol`.
        None = some provider could not answer (treat the symbol as shared).
        booked = only what stands in their books (── EMBER_F_20270101 ──)."""
        with self._lock:
            for sid, cl in list(self._claims.items()):        # ── SAME_STRIKE_20270101 ── (DEF-439) those whose trade is in hand now
                if str(symbol) in cl:
                    self._arrived(sid, str(symbol), *cl[str(symbol)])
            sids = set(self._providers) | set(self._reserved) | set(self._claims)   # ── OPEN_GUARD_20261217 ──
            out: Dict[str, int] = {}
            for sid in sids:
                if me is not None and sid == str(me):
                    continue
                if me is not None and not _same_account(str(me), sid):
                    continue                      # a different broker account
                v = self._view(sid, booked)
                if v is None:
                    return None
                q = v.get(str(symbol), 0)
                if q:
                    out[sid] = q
            # Strategies that do not register a view (anything outside the
            # four core ones) are read from their OPEN LIVE rows instead, so
            # a contract they hold is still known to be shared.
            # ── LEDGER_BOOT_20261115 ── …and so is a REGISTERED strategy whose
            # view shows nothing on this contract while its database row is
            # open: at start-up a manager registers before it has restored its
            # position (and a replaced manager object answers nothing). Until
            # the view shows the leg, the open row speaks for it. The cost is
            # a contract read as shared for a few seconds after a close —
            # the cautious side.
            if me is not None:
                for sid, q in (_db_holders().get(str(symbol)) or {}).items():
                    if sid == str(me) or sid in out or not q:
                        continue
                    if sid in (_DB_BOOK.get("old") or ()) and self._providers.get(sid):
                        continue                      # ── SAME_STRIKE_20270101 ── (DEF-441) read earlier, not now: its own view knows better
                    if _same_account(str(me), sid):
                        out[sid] = int(q)
            return out

    def others(self, symbol: str, me: str) -> Optional[int]:
        """Signed quantity other strategies hold on `symbol`; None = unknown."""
        h = self.holders(symbol, me)
        return None if h is None else sum(h.values())

    def settled(self, symbol: str, me: str) -> Optional[Dict[str, int]]:
        """── TMA2_OWN_LOTS_20261225 ── (DEF-302) holders(), but None also when
        another strategy is choosing or entering this contract, or when the
        open rows of one could not be read: then the broker's net cannot be
        split into theirs and ours."""
        sym, me = str(symbol), str(me)
        with self._lock:
            now = self._clock()
            for sid in set(self._reserved) | set(self._claims):
                q, exp = (self._claims.get(sid) or {}).get(sym, (0, 0.0))
                if sid != me and _same_account(me, sid) and (
                        sym in (self._reserved.get(sid) or {})      # 0 lots = noted only: on its way too
                        or (exp > now and not self._arrived(sid, sym, q, exp))):      # ── SAME_STRIKE_20270101 ── (DEF-439)
                    return None
            if _db_unknown(me, set(self._providers)):
                return None
            return self.holders(sym, me)

    def shared(self, symbol: str, me: str) -> bool:
        """True when another strategy holds (or is entering) `symbol`, or when
        that cannot be ruled out."""
        h = self.holders(symbol, me)
        return h is None or bool(h)

    def opposite(self, symbol: str, me: str, side: str) -> Optional[str]:
        """Name of another strategy that holds `symbol` on the OPPOSITE side
        of a new `side` ("BUY" / "SELL") leg, else None.

        Two strategies on the same side of a contract simply add up. On
        OPPOSITE sides they cancel at the broker: no margin is held for the
        short, and whichever leg is closed later turns the netted quantity
        into a fresh position the broker must margin — an exit that can be
        REJECTED for funds. New legs therefore avoid such a contract (the
        next candidate is taken). Unknown holdings never block an entry."""
        h = self.holders(symbol, me)
        if not h:
            return None
        buy = str(side).upper() == "BUY"
        for sid, q in h.items():
            if (q < 0) if buy else (q > 0):
                return sid
        return None

    # ── OPEN_GUARD_20261217 BEGIN ──────────────────────────────────────
    def block(self, symbol: str, me: str, side: str, own: bool = True, alone: bool = False) -> Optional[str]:
        """Why `me` must NOT open a `side` ("BUY" / "SELL") leg on `symbol`
        now; None = free. Blocked when any strategy on this account — `me`
        included — holds (or has claimed, or is entering) the OTHER side of
        the contract: the broker would net the two and both books would
        still list their legs. A reason starting with OPEN_UNKNOWN means a
        holder could not be read: never open blind (opposite() let such an
        entry through; this does not). own=False: other strategies only,
        for a path whose own legs a rule of the strategy already keeps
        apart (TMA2's stuck-kicker rule); an old stop order of `me` counts
        all the same (── OWN_STOP_20270102 ──). alone=True: nobody else may have
        anything of it, on whatever side (── ORDER_FAULTS_20270101 ──, DEF-434)."""
        sym, me = str(symbol or ""), str(me)
        buy = str(side).upper() == "BUY"
        with self._lock:
            h = self.holders(sym, me)
            if h is None:
                return f"{OPEN_UNKNOWN}: another strategy's live legs could not be read"
            if alone and h:
                return f"{', '.join(sorted(h))} holds it on the same account"
            why = _db_unknown(me, set(self._providers))
            if why:
                return f"{OPEN_UNKNOWN}: {why}"
            for sid in sorted(h):
                q = int(h[sid] or 0)
                if (q < 0) if buy else (q > 0):
                    return f"{sid} {'is short' if q < 0 else 'holds'} {sym} ({q:+d})"
            # ── SAME_STRIKE_20270101 ── (DEF-441) a stop order that outlived its trade would close this new position when it fires.
            # On either side: the list does not say which way that order goes. ── OWN_STOP_20270102 ── (DEF-467) `me`'s own count as well.
            for sid, gid in leftover_stops(sym, me):
                return (f"an old stop order of {sid} (GTT {gid}) in {sym} could not be taken off at Zerodha yet, and it would close "
                        "this trade when it fires. Delete it in Kite (GTT tab)")
            for sid, gid, s, ids, at in self._fired:          # ── OWN_STOP_20270102 ── …and what one that has fired left in the account (note_fired)
                if s == sym and self._clock() - at < FIRED_S and _same_account(me, sid) and not (ids and ids <= app_order_ids()):
                    if not gid:                               # ── LATE_STOPS_20270102 ── (note_over)
                        return (f"the exit of {sid} and its old stop order in {sym} have both filled. What is too much belongs to no strategy, and Zerodha "
                                "would net this trade with it. Look under Positions in Kite. The app opens nothing in this option until the evening, also "
                                "when you have closed that position")
                    return (f"an old stop order of {sid} (GTT {gid}) in {sym} has fired although its trade was closed. What it bought or sold "
                            "belongs to no strategy, and Zerodha would net this trade with it. Look under Positions in Kite. The app opens nothing in this option "
                            "until the evening, also when you have closed that position")
            if not own:
                return None
            mine = self._view(me)
            if mine is None:
                return f"{OPEN_UNKNOWN}: {me}'s own live legs could not be read"
            q = int(mine.get(sym, 0) or 0)
            if not q and sym:                         # not shown yet (a restart): its open row
                q = int(((_db_holders().get(sym) or {}).get(me)) or 0)
            if (q < 0) if buy else (q > 0):
                return f"{me} itself {'is short' if q < 0 else 'holds'} {sym} ({q:+d})"
        return None

    def claim(self, symbol: str, me: str, side: str, qty: int,
              ttl: Optional[float] = None, own: bool = True, alone: bool = False) -> Optional[str]:
        """block() and, when free, mark `symbol` as being opened by `me` —
        in ONE step under the ledger lock, so two strategies choosing in the
        same instant can never both take opposite sides of one contract.
        None = claimed; else the reason it was refused."""
        return self.claim_many(me, [(symbol, side, qty)], ttl, own, alone)[0]

    def claim_many(self, me: str, legs, ttl: Optional[float] = None, own: bool = True, alone: bool = False):
        """All or nothing: (None, None) when every (symbol, side, qty) is
        claimed, else (reason, symbol) of the first refusal and nothing is
        claimed by this call. Legs of one entry see each other (a basket
        never sells and buys one contract)."""
        me = str(me)
        with self._lock:
            exp = self._clock() + float(CLAIM_TTL_S if ttl is None else ttl)
            prev = dict(self._claims.get(me) or {})
            for symbol, side, qty in legs:
                sym = str(symbol or "")
                why = self.block(sym, me, side, own, alone)
                if why:
                    if prev:
                        self._claims[me] = prev
                    else:
                        self._claims.pop(me, None)
                    return why, sym
                q = max(1, abs(int(qty or 0)))
                self._claims.setdefault(me, {})[sym] = (-q if str(side).upper() == "SELL" else q, exp)
            return None, None

    def unclaim(self, me: str, symbols=None) -> None:
        with self._lock:
            if symbols is None:
                self._claims.pop(str(me), None)
                return
            cur = self._claims.get(str(me))
            if not cur:
                return
            for s in symbols:
                cur.pop(str(s), None)
            if not cur:
                self._claims.pop(str(me), None)
    # ── OPEN_GUARD_20261217 END ────────────────────────────────────────

    def snapshot(self) -> Dict[str, Dict[str, int]]:
        with self._lock:
            out = {}
            for sid in set(self._providers) | set(self._reserved) | set(self._claims):
                v = self._view(sid)
                if v:
                    out[sid] = v
            return out

    def clear(self) -> None:          # tests
        with self._lock:
            self._providers.clear()
            self._reserved.clear()
            self._claims.clear()                      # ── OPEN_GUARD_20261217 ──
            self._stops.clear()                       # ── STUCK_STOP_20270101 ──
            self._fired.clear()                       # ── OWN_STOP_20270102 ──


# ── holdings of strategies without a registered view (from their DB rows) ──
DB_FALLBACK = True
_DB_BOOK: Dict[str, object] = {"ts": 0.0, "who": {}}
_DB_TTL_S = 3.0
# ── SAME_STRIKE_20270101 ── (DEF-441) what the last good read showed of a strategy with open LIVE legs: {strategy: (when, {symbol: signed qty})}.
# While its rows cannot be read it still holds them, for _DB_KEEP_S: shorter than the two minutes after which a strategy books a part
# it misses as gone (FLAT_MIN_SPAN_S), so that an old read never closes a trade in the book. And nothing is opened while that is so
# (_db_unknown), whatever its mode is now, for _DB_SEEN_S: a leg can be carried over a long weekend.
_DB_LAST: Dict[str, tuple] = {}
_DB_KEEP_S = 100.0
_DB_SEEN_S = 4 * 86400.0


def _db_holders() -> Dict[str, Dict[str, int]]:
    """{symbol: {strategy: signed qty}} of OPEN LIVE legs on the Zerodha
    account, read through the broker-check's own reader. Cached briefly;
    a failure reads as what the last good read showed (_DB_LAST), then as
    "nothing known" (the registered views still apply)."""
    if not DB_FALLBACK:
        return {}
    import time as _t
    now = _t.time()
    if now - float(_DB_BOOK["ts"]) < _DB_TTL_S:
        return _DB_BOOK["who"]                        # type: ignore[return-value]
    who: Dict[str, Dict[str, int]] = {}
    bad: List[str] = []
    err = ""
    try:
        from app.recon import recon_core as _RC
        _qty, who, bad = _RC.app_book(_db_sids())
    except Exception as e:
        who, err = {}, f"{type(e).__name__}: {e}"[:160]
    # ── OPEN_GUARD_20261217 ── what could NOT be read is kept, not dropped
    _DB_BOOK["bad"] = sorted({str(b).split(":", 1)[0].strip() for b in (bad or [])} - {""})
    _DB_BOOK["err"] = err
    # ── SAME_STRIKE_20270101 ── (DEF-441) an open real leg stays known while it cannot be read
    who, old = {s: dict(h) for s, h in (who or {}).items()}, set()
    for sid in [x for x in list(_DB_LAST) if not err and x not in _DB_BOOK["bad"]]:      # type: ignore[operator]
        _DB_LAST.pop(sid, None)                       # read now: what follows is what it holds
    for sid in {x for h in who.values() for x in h}:
        _DB_LAST[sid] = (now, {s: h[sid] for s, h in who.items() if sid in h})
    for sid, (at, legs) in list(_DB_LAST.items()):
        if (err or sid in _DB_BOOK["bad"]) and 0 <= _t.time() - at <= _DB_KEEP_S:        # type: ignore[operator]
            old.add(sid)
            for s, q in legs.items():
                who.setdefault(s, {})[sid] = q
    _DB_BOOK["old"] = old
    _DB_BOOK["ts"], _DB_BOOK["who"] = now, who
    return _DB_BOOK["who"]                            # type: ignore[return-value]


# ── OPEN_GUARD_20261217 BEGIN ──────────────────────────────────────────
# Zerodha nets positions per contract (and product — every strategy trades
# NRML). A BUY on a contract another book, or the same strategy, is SHORT
# closes that short at the broker while both books still list their legs; a
# SELL on a contract someone holds long does the same to the long. The
# broker check cannot see it (the books still add up to the broker's net),
# and the later exit opens a fresh position the broker must margin — an
# order that can be REJECTED for funds. Every OPENING order therefore asks
# here first: the strategies when they choose a strike (they take the next
# one), and the order layer (StrategyExecutor) as the backstop for all.
OPEN_UNKNOWN = "UNKNOWN"
CLAIM_TTL_S = 150.0              # pick → order sequence → own state shows the leg
FIRED_S = 12 * 3600.0            # ── OWN_STOP_20270102 ── until the evening (LiveLedger.note_fired)
_LIVE_MODES = ("LIVE", "PAPER_LIVE")


class OpenRefused(RuntimeError):
    """An opening order the account-wide rule refused (nothing was sent)."""


def _db_sids() -> List[str]:
    """Every strategy, on ANY account (was: the Zerodha-bound ones only);
    holders() keeps the same-account ones. ── SAME_STRIKE_20270101 ── (DEF-441)
    Whatever the licence says now: it decides what may START (and can end while
    the app runs); who holds a contract is a fact, and the strategy goes on."""
    from app.api import fleet_today_routes as F
    return list(F.FLEET_IDS)


def _mode_of(sid: str) -> Optional[str]:
    try:
        from app.config.strategy_loader import load_strategy_config
        return str((load_strategy_config(sid) or {}).get("trade_execution_mode") or "OFF").upper()
    except Exception:
        return None                                    # unreadable


def _db_unknown(me: str, registered) -> Optional[str]:
    """A strategy on this account that may hold LIVE legs, whose rows could
    not be read and whose manager is not here to answer for it."""
    if not DB_FALLBACK:
        return None
    _db_holders()
    bad = list(_DB_BOOK.get("bad") or [])
    err = _DB_BOOK.get("err") or ""
    if err:
        try:
            # ── EMBER_F_20270101 ── (TD-438) those of account 1 only (Sphinx, Beacon, now Ember) can hold LIVE legs too
            from app.config.account_bindings import BINDABLE_STRATEGIES as _ALL, ZERODHA_ONLY_STRATEGIES as _ONE
            bad = sorted(set(bad) | set(_ALL) | set(_ONE))
        except Exception:
            return f"open legs could not be read ({err})"
    for sid in bad:
        if not sid or sid == me or sid in registered or not _same_account(me, sid):
            continue
        m = _mode_of(sid)
        # ── SAME_STRIKE_20270101 ── (DEF-441) set to PAPER or OFF, it keeps its real position until the exit: one seen at the last
        # good read counts as well. One that never had a LIVE leg stops nobody.
        if m is None or m in _LIVE_MODES or time.time() - (_DB_LAST.get(sid) or (0.0,))[0] <= _DB_SEEN_S:
            return f"{sid}'s open legs could not be read" + (f" ({err})" if err else "")
    return None


def is_unknown(why: Optional[str]) -> bool:
    return bool(why) and str(why).startswith(OPEN_UNKNOWN)


def open_block(symbol: str, me: str, side: str, own: bool = True) -> Optional[str]:
    """LEDGER.block() that never raises (a failure reads as unknown)."""
    try:
        return LEDGER.block(symbol, me, side, own)
    except Exception as e:
        return f"{OPEN_UNKNOWN}: the open-order check failed ({type(e).__name__}: {e})"


def open_claim(symbol: str, me: str, side: str, qty: int,
               ttl: Optional[float] = None, own: bool = True, alone: bool = False) -> Optional[str]:
    try:
        return LEDGER.claim(symbol, me, side, qty, ttl, own, alone)
    except Exception as e:
        return f"{OPEN_UNKNOWN}: the open-order check failed ({type(e).__name__}: {e})"


def open_claim_legs(me: str, legs, ttl: Optional[float] = None, own: bool = True):
    """[(symbol, side, qty)], all or nothing → (None, None) or
    (reason, symbol). Never raises."""
    try:
        return LEDGER.claim_many(me, list(legs or []), ttl, own)
    except Exception as e:
        return f"{OPEN_UNKNOWN}: the open-order check failed ({type(e).__name__}: {e})", ""


def open_claim_map(me: str, legs: Dict[str, int], ttl: Optional[float] = None):
    """{symbol: signed qty} (short negative), all or nothing →
    (None, None) or (reason, symbol)."""
    return open_claim_legs(me, [(s, "SELL" if int(q or 0) < 0 else "BUY", abs(int(q or 0)))
                                for s, q in (legs or {}).items() if s], ttl)


def open_pick(cands, me: str, side: str, qty: int, choose, *, live: bool = True,
              log=None, tag: str = "", ttl: Optional[float] = None):
    """The strategy's own rule, `choose(cands)` → a candidate or None,
    applied to the candidates left after every contract that is blocked
    for `me` (a candidate is (..., symbol, ...) with the symbol found by
    `_cand_sym`). The pick is claimed; a contract claimed by someone else
    in the same instant is dropped and the rule re-applied — the next
    strike. Returns (pick, why): why is set only when nothing may be
    opened at all (an unreadable holder) or every eligible strike was
    blocked. Paper (`live` False): the rule alone, nothing claimed."""
    if not live:
        return choose(list(cands)), None
    pool = list(cands)
    dropped: List[str] = []
    for _ in range(len(pool) + 1):
        pick = choose(pool)
        if pick is None:
            return None, (f"every eligible strike was blocked ({', '.join(dropped[:4])}"
                          f"{' …' if len(dropped) > 4 else ''})" if dropped else None)
        sym = _cand_sym(pick)
        why = open_claim(sym, me, side, qty, ttl)
        if not why:
            return pick, None
        if is_unknown(why):
            return None, why
        dropped.append(f"{sym}: {why}")
        if log is not None:
            try:
                log(f"[OPEN_GUARD]{tag} {side} {sym} skipped — {why}; next strike")
            except Exception:
                pass
        pool = [c for c in pool if _cand_sym(c) != sym]
    return None, "no strike left"


def _cand_sym(c) -> str:
    """(symbol, px) · (strike, symbol, px) · objects with .symbol · dicts."""
    if isinstance(c, dict):
        return str(c.get("tradingsymbol") or c.get("symbol") or "")
    s = getattr(c, "symbol", None)
    if s:
        return str(s)
    if isinstance(c, (tuple, list)):
        if len(c) >= 3 and isinstance(c[1], str):
            return c[1]
        return str(c[0])
    return str(c)


_REFUSED_SEEN: set = set()
_UNKNOWN_SPELL: Dict[tuple, tuple] = {}     # (IST day, sid) → (spell start, last refusal), monotonic
UNKNOWN_CONFIRM_S = 5.0                     # a retried entry still blind this long → paged
UNKNOWN_SPELL_GAP_S = 120.0                 # no unknown refusal this long → the spell is over


def open_refused(me: str, side: str, symbol: str, why: str, *, where: str = "",
                 page: bool = False, final: bool = False) -> None:
    """Audit every refusal; one in-app alert per strategy, contract and kind
    each day. A page (Telegram critical) only when it is confirmed (CL-06):
    `page` (an order the strategy had decided, refused at the order layer),
    or holdings unknown on a refusal that is `final` (no retry follows: the
    trade is lost) or still unknown UNKNOWN_CONFIRM_S after the first refusal
    of this blind spell (a retried entry still blind) — once a day each."""
    unknown = is_unknown(why)
    msg = (f"{me}: {side} {symbol or '(entry)'} not opened{(' — ' + where) if where else ''} — "
           f"{why}" + (" (never opened blind)" if unknown else ""))
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[OPEN_GUARD][{me}] {msg}")
    except Exception:
        pass
    day = datetime.now(_tz(_td(hours=5, minutes=30))).date().isoformat()
    key = (day, me, symbol if not unknown else "", side, unknown)
    sev = "error" if (unknown or page) else "warning"
    if len(_REFUSED_SEEN) > 2000:
        _REFUSED_SEEN.clear()
    if key not in _REFUSED_SEEN:
        _REFUSED_SEEN.add(key)
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("OPEN_GUARD_UNKNOWN" if unknown else "OPEN_GUARD_BLOCKED", msg,
                         severity=sev, strategy_id=me, mode="live")
        except Exception:
            pass
    confirmed = page
    if unknown and not page:
        now = time.monotonic()
        start, last = _UNKNOWN_SPELL.get((day, me), (now, now))
        if now - last > UNKNOWN_SPELL_GAP_S:            # an earlier spell ended: a new one
            start = now
        if len(_UNKNOWN_SPELL) > 500:
            _UNKNOWN_SPELL.clear()
        _UNKNOWN_SPELL[(day, me)] = (start, now)
        confirmed = final or (now - start) >= UNKNOWN_CONFIRM_S
    if not confirmed or key + ("page",) in _REFUSED_SEEN:
        return
    _REFUSED_SEEN.add(key + ("page",))
    try:
        from app.api.telegram_api import notify_critical
        notify_critical({"message": msg, "severity": sev, "strategy_id": me, "mode": "live"})
    except Exception:
        pass

def _accounts(sid: str) -> set:
    """The broker accounts `sid` can be trading on right now: its binding
    and, while ACCT_SWITCH keeps an open position on the old account, the
    account its executor actually sends orders to."""
    out = set()
    from app.config.account_bindings import resolve_broker
    b = resolve_broker(sid)
    if b:
        out.add(str(b).upper())
    try:
        import sys as _sys
        ef = _sys.modules.get("app.execution.executor_factory")
        se = (getattr(ef, "_strategy_executors", None) or {}).get(sid) if ef is not None else None
        a = getattr(se, "broker", None) if se is not None else None
        if isinstance(a, str) and a:
            out.add(a.upper())
    except Exception:
        pass
    return out
# ── OPEN_GUARD_20261217 END ────────────────────────────────────────────


def _same_account(a: str, b: str) -> bool:
    """Two strategies can only share a position when they trade through the
    same broker account. Unknown → assume they do (the cautious answer).
    ── OPEN_GUARD_20261217 ── the account a pinned open position is on
    counts too (a binding switched mid-position moves only once flat)."""
    try:
        aa, bb = _accounts(a), _accounts(b)
        return (not aa) or (not bb) or bool(aa & bb)
    except Exception:
        return True


LEDGER = LiveLedger()


# ── GTT_KILL_LIST_20261115 ── GTTs the app could NOT confirm cancelled ──────
# A forced exit (EOD, kill, square-off) flattens the position even when the
# leg's GTT cannot be cancelled or verified — correct, the position matters
# more. But the GTT id was then dropped (Timberwolf) or left to a sweep that
# skips any contract another strategy still holds (Icarus). An armed GTT on a
# closed leg is the 12 Nov failure: it fires later and trades a flat — or
# someone else's — contract. Reproduced in test_adv_gtt_kill.py.
#   * every such id is kept here, on disk, until the broker CONFIRMS it gone;
#   * the owner retries (verified cancel) about twice a minute and at boot;
#   * while one is still armed the user is paged, and again every 10 minutes;
#   * if it FIRED before it could be cancelled the user is told to check Kite.
def _kill_dir():
    import os
    from pathlib import Path
    if _test_run():                                    # never the real state dir (TEST_RUN_GUARD_20261126)
        import tempfile
        global _KILL_TMP
        try:
            return _KILL_TMP
        except NameError:
            _KILL_TMP = Path(tempfile.mkdtemp(prefix="gtt_kill_"))
            return _KILL_TMP
    return Path.home() / ".scalp-app" / "state"


def fired_gtt_orders(executor, gtt_id, *, symbol: Optional[str] = None,
                     short: Optional[bool] = None, qtys=None) -> Optional[List[str]]:
    """Order ids a TRIGGERED GTT placed, from a successful read of the GTT
    list; None when the list is unreadable or the GTT does not list them yet.
    A forced exit ADOPTS these orders (drives them to filled / cancelled)
    instead of placing a second order next to a limit that may still rest.

    With `symbol` (+ `short`, `qtys`): when the GTT is listed but has not
    named its order yet (a known broker lag), the order book is searched for
    a WORKING exit-side order on the contract, of one of the leg's
    quantities, that this app did not place — that is the GTT's resting
    limit."""
    rows = read_gtts(executor)
    if rows is None:
        return None
    row = next((g for g in rows if str(g.get("id")) == str(gtt_id)), None)
    if row is None:
        return None
    out = []
    for o in row.get("orders") or []:
        res = (o.get("result") or {})
        oid = ((res.get("order_result") or {}).get("order_id")) or res.get("order_id")
        if oid:
            out.append(str(oid))
    if out or not symbol or short is None:
        return out or None
    side = "BUY" if short else "SELL"
    want = {int(q) for q in (qtys or []) if q}
    ours = app_order_ids()
    try:
        book = executor.get_orders() or []
    except Exception:
        return None
    for o in book:
        try:
            if (str(o.get("tradingsymbol") or "") == str(symbol)
                    and str(o.get("transaction_type") or "").upper() == side
                    and str(o.get("status") or "").upper() not in
                    ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED", "")
                    and str(o.get("order_id") or "") not in ours
                    and (not want or int(o.get("quantity") or 0) in want)):
                out.append(str(o.get("order_id")))
        except Exception:
            continue
    return out or None


# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-438)
def fired_before_today(executor, gtt_id) -> Optional[str]:
    """── LATE_STOPS_20270102 ── (DEF-500) The day ("2027-01-04") on which a stop order has fired, when that was before today; else None (also when
    nobody can say). The order it sent ended that evening: it cannot wait any more, and today's list of orders does not show it."""
    import time as _t
    from datetime import datetime
    row = next((g for g in read_gtts(executor) or [] if str(g.get("id")) == str(gtt_id)), None)
    if row is None or str(row.get("status") or "").lower() != "triggered":
        return None
    when = [str((o.get("result") or {}).get("timestamp") or "")[:10] for o in row.get("orders") or []]
    day = max([d for d in when if d], default="") or str(row.get("updated_at") or "")[:10]
    try:
        return day if datetime.strptime(day, "%Y-%m-%d").date() < datetime.fromtimestamp(_t.time(), _IST).date() else None
    except ValueError:
        return None


def stop_fired(executor, gtt_id) -> bool:
    """cancel_gtt_verified() answers True also for a stop order that has FIRED while it was being taken off. True = the last
    look of that call found it triggered: its own order closes the leg, and another one would close somebody else's lots."""
    try:
        return str(executor.gtt_last_state(gtt_id) or "").lower() == "triggered"
    except Exception:
        return False                                  # (an executor without it: as before)


def foreign_exit_fill(executor, symbol: str, short: bool, *, want_qty: int = 0,
                      not_before_ts=None):
    """(quantity, vwap) of COMPLETE exit-side orders on `symbol` that this app
    did NOT place (a fired GTT's order, a manual exit), earliest first, up to
    `want_qty`. (0, None) when there is none or the book cannot be read."""
    side = "BUY" if short else "SELL"
    try:
        orders = executor.get_orders() or []
    except Exception:
        return 0, None
    ts_of = None
    try:
        from app.execution import fill_pick as _fp
        ts_of = _fp.order_ts
    except Exception:
        ts_of = None
    ours = app_order_ids()
    got_q, got_v, used = 0, 0.0, []
    for o in orders:
        try:
            if (str(o.get("tradingsymbol") or "") != str(symbol)
                    or str(o.get("transaction_type") or "").upper() != side
                    or str(o.get("status") or "").upper() != "COMPLETE"
                    or str(o.get("order_id") or "") in ours):
                continue
            px = float(o.get("average_price") or 0)
            q = int(o.get("filled_quantity") or o.get("quantity") or 0)
            if px <= 0 or q <= 0:
                continue
            if not_before_ts and ts_of is not None:
                t = ts_of(o)
                if t is not None and t < int(not_before_ts) - 5:
                    continue
            take = q if not want_qty else min(q, int(want_qty) - got_q)
            if take <= 0:
                break
            got_q += take
            got_v += take * px
            used.append(str(o.get("order_id") or ""))
        except Exception:
            continue
    claim_orders(used)                        # counted once, for one strategy
    return (got_q, round(got_v / got_q, 4)) if got_q else (0, None)


# ── BLIND_STOP_20261115 ── O1. The stop GTT can be neither read nor cancelled
# and a forced exit is about to buy the leg back: had the stop already fired?
# ONE order-book read. A match must be: exit side, on the contract, NOT placed
# by this app (any strategy), exactly one of the leg's quantities, after the
# leg opened, and priced like the stop: a working order within -10% .. +25%
# of its trigger (mirrored for a sell); a filled one no worse than that. Working matches are adopted, filled ones
# counted — so the exit buys only what is really still open.
def blind_stop_orders(executor, symbol: str, short: bool, *, qtys, want_qty: int,
                      stop_px=None, not_before_ts=None):
    """(working order ids, filled qty, vwap). ([], 0, None) when nothing
    matches or the order book cannot be read (the exit then goes as before)."""
    side = "BUY" if short else "SELL"
    want = {int(q) for q in (qtys or []) if q}
    try:
        orders = executor.get_orders() or []
    except Exception:
        return [], 0, None
    try:
        from app.execution import fill_pick as _fp
        ts_of = _fp.order_ts
    except Exception:
        ts_of = None
    lo = hi = None
    try:
        if stop_px and float(stop_px) > 0:
            sp = float(stop_px)
            lo, hi = (sp * 0.90, sp * 1.25) if short else (sp * 0.75, sp * 1.10)
    except Exception:
        lo = hi = None
    ours = app_order_ids()
    working, used, got_q, got_v = [], [], 0, 0.0
    for o in orders:
        try:
            oid = str(o.get("order_id") or "")
            st = str(o.get("status") or "").upper()
            if (not oid or oid in ours
                    or str(o.get("tradingsymbol") or "") != str(symbol)
                    or str(o.get("transaction_type") or "").upper() != side
                    or int(o.get("quantity") or 0) not in want
                    or st in ("REJECTED", "CANCELLED", "LAPSED", "")):
                continue
            if not_before_ts and ts_of is not None:
                t = ts_of(o)
                if t is not None and t < int(not_before_ts) - 5:
                    continue
            if st == "COMPLETE":
                px = float(o.get("average_price") or 0)
                q = int(o.get("filled_quantity") or o.get("quantity") or 0)
            else:
                px = float(o.get("price") or 0)
                q = 0
            # a working stop order sits at the stop's limit; a filled one can
            # be at any price up to that limit (a resting limit fills lower).
            if lo is not None and px > 0:
                if st != "COMPLETE" and not (lo <= px <= hi):
                    continue
                if st == "COMPLETE" and ((px > hi) if short else (px < lo)):
                    continue
            if q and got_q + q > int(want_qty):
                continue
            if st == "COMPLETE":
                if q <= 0 or px <= 0:
                    continue
                got_q += q
                got_v += q * px
            else:
                working.append(oid)
            used.append(oid)
        except Exception:
            continue
    claim_orders(used)                        # counted once, for one strategy
    return working, got_q, (round(got_v / got_q, 4) if got_q else None)


# ── EXIT_INTENT_20261115 ── "an exit order may be on its way". Written just
# before the order is sent, under the tag the order will carry; read back
# after a restart. An app killed between sending an exit and saving its order
# id used to send the exit AGAIN after the restart (on a shared strike that
# buys another strategy's short back). A tiny file, no fsync: it must survive
# the app being killed, not a power cut. Costs well under a millisecond.
_IST = _tz(_td(hours=5, minutes=30))
INTENT_DIR: Optional[Path] = None             # tests point this elsewhere
INTENT_CLOCK = None                           # tests: a simulated clock; else time.time
_INTENTS: Dict[str, dict] = {}
_INTENT_LOCK = threading.RLock()


def _intent_file(sid: str) -> Path:
    d = INTENT_DIR
    if d is None and _test_run():                     # tests never touch the real folder (TEST_RUN_GUARD_20261126)
        import tempfile
        d = Path(tempfile.gettempdir()) / f"scalp_intent_{os.getpid()}"
    d = d or (Path.home() / ".scalp-app" / "state")
    return Path(d) / f"{sid}_exit_intent.json"


def _intent_load(sid: str) -> dict:
    with _INTENT_LOCK:
        if sid not in _INTENTS:
            try:
                _INTENTS[sid] = json.loads(_intent_file(sid).read_text())
            except Exception:
                _INTENTS[sid] = {}
        return _INTENTS[sid]


def _intent_save(sid: str) -> None:
    try:
        f = _intent_file(sid)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(_INTENTS.get(sid) or {}))
        os.replace(tmp, f)
    except Exception:
        pass


def exit_intent_note(sid: str, key: str, symbol: str, txn: str, qty: int,
                     reason: str = "", now: Optional[float] = None,
                     run: str = "") -> Optional[str]:
    """Write the note and return the tag to send the order under."""
    try:
        from app.execution import instance_guard as _IG, no_answer as _NA
        old = _intent_load(sid).get(str(key)) or {}
        if _NA.waits(old.get("tag")):      # ── NO_ANSWER_20261228 ── nobody knows yet whether that one arrived, and nothing is sent before
            return old["tag"]              # it is known: after a restart it has to be found under this tag
        tag = _IG.new_order_tag()
        if not tag:                 # ── EMPTY_TAG_GUARD_20261220 ── (TD-309) no tag, no note
            return None
        with _INTENT_LOCK:
            d = _intent_load(sid)
            d[str(key)] = {"tag": tag, "symbol": symbol, "txn": txn, "qty": int(qty),
                           "reason": reason, "ts": float(now if now is not None else time.time()),
                           "run": run,
                           "day": datetime.now(_IST).date().isoformat()}
            _intent_save(sid)
        return tag
    except Exception:
        return None


def exit_intent_retag(sid: str, old: str) -> Optional[str]:
    """── NO_ANSWER_20261228 ── the exit noted under the tag `old` never arrived, and a new one goes out in the same call: the note goes on
    under a new tag. → that tag; None: no note has the old one."""
    try:
        from app.execution import instance_guard as _IG
        with _INTENT_LOCK:
            rec = next((r for r in _intent_load(sid).values() if old and r.get("tag") == old), None)
            if rec is None:
                return None
            rec.update(tag=_IG.new_order_tag(), ts=float((INTENT_CLOCK or time.time)()))
            _intent_save(sid)
            return rec["tag"]
    except Exception:
        return None


def exit_intents(sid: str) -> Dict[str, dict]:
    try:
        today = datetime.now(_IST).date().isoformat()
        with _INTENT_LOCK:
            return {k: dict(v) for k, v in _intent_load(sid).items() if v.get("day") == today}
    except Exception:
        return {}


def exit_intent_done(sid: str, key: str) -> None:
    try:
        with _INTENT_LOCK:
            d = _intent_load(sid)
            if d.pop(str(key), None) is not None:
                _intent_save(sid)
    except Exception:
        pass


def find_tagged(executor, tag: str):
    """(order or None, readable). Never raises."""
    # ── EMPTY_TAG_GUARD_20261220 ── (TD-309) an empty tag names no order: it must never
    # adopt the first UNTAGGED order in the book (a manual one) as "the exit sent before
    # the restart"
    if tag is None or not str(tag).strip():
        return None, True
    try:
        orders = executor.get_orders()
    except Exception:
        return None, False
    if orders is None:
        return None, False
    for o in orders or []:
        if str(o.get("tag") or "") == str(tag):
            return dict(o), True
    return None, True


# ── EXIT_ONCE_ALL_20261115 ── the same write-ahead note, as one call for any
# strategy: send_exit_once(...) returns the id of the order to drive.
class ExitCheckPending(Exception):
    """An exit noted by an EARLIER run of the app cannot be checked yet (order
    book unreadable, or noted under a minute ago): send nothing this time."""


def send_exit_once(sid: str, key: str, executor, *, symbol: str, txn: str, qty: int,
                   reason: str, place, run: str, now: Optional[float] = None,
                   log=None, net_based: bool = False) -> str:
    """Before an exit order for `key` (stable across restarts: group + leg [+ slice]):
      * a note from an EARLIER run for this key whose order is in today's book
        → that order's id is returned (nothing sent; the caller drives it);
      * such a note that cannot be checked yet → ExitCheckPending;
      * otherwise a new note is written and the order sent under its tag.
    Cost on a normal exit: one small file write."""
    try:
        now = float(now if now is not None else (INTENT_CLOCK or time.time)())
        rec = exit_intents(sid).get(str(key))
    except Exception:
        return place()
    if rec and rec.get("run") != run:
        o, readable = find_tagged(executor, rec.get("tag"))
        _st = str((o or {}).get("status") or "").upper()
        if o is not None and net_based and _st in ("COMPLETE", "CANCELLED", "REJECTED", "LAPSED"):
            # the quantity to close was read from the net position, which
            # already shows that order's fill: adopting it would count it twice
            if log:
                log(f"[{sid}][EXIT][INTENT_SETTLED] {key} {symbol}: order {o.get('order_id')} "
                    f"({_st}) from before the restart is already in the position")
            o = None
            readable, rec = True, dict(rec, ts=0)
        if o is not None:
            with _INTENT_LOCK:
                d = _intent_load(sid)
                if str(key) in d:
                    d[str(key)]["run"] = run           # this run owns it now
                    _intent_save(sid)
            claim_orders([str(o.get("order_id"))])
            if log:
                log(f"[{sid}][EXIT][INTENT_FOUND] {key} {symbol}: order {o.get('order_id')} "
                    f"({o.get('status')}) was sent before the restart — driving it, not "
                    f"sending another")
            return str(o.get("order_id"))
        if not readable or now - float(rec.get("ts") or 0) < 60:
            if log:
                log(f"[{sid}][EXIT][INTENT_PENDING] {key} {symbol}: an exit sent before "
                    f"the restart cannot be checked yet — nothing sent")
            raise ExitCheckPending(f"exit for {key} sent before the restart not checked yet")
    try:
        from app.execution import instance_guard as _IG
        tag = exit_intent_note(sid, key, symbol, txn, qty, reason, now=now, run=run)
        ctx = _IG.order_tag(tag) if tag else None
    except Exception:
        ctx = None
    if ctx is None:
        return place()
    with ctx:
        return place()


class GttKillList:
    RETRY_GAP_S = 25.0
    REPAGE_S = 600.0
    WAIT_S, AGREE_S = 600.0, 50.0             # ── LATE_STOPS_20270102 ── (_look, _was_exit, _twice)

    def __init__(self, sid: str, path=None):
        self.sid = str(sid)
        self._lock = threading.RLock()
        self._path = path
        self._items: Dict[str, dict] = {}
        self._last = 0.0
        self.trade_open: Optional[Callable] = None     # ── LATE_STOPS_20270102 ── (_was_exit)
        self._load()

    def _file(self):
        from pathlib import Path
        return Path(self._path) if self._path else _kill_dir() / f"{self.sid}_gtt_kill.json"

    def _load(self) -> None:
        try:
            import json
            f = self._file()
            if f.exists():
                self._items = {str(k): dict(v) for k, v in json.loads(f.read_text()).items()}
        except Exception:
            self._items = {}
        self._note()

    def _note(self) -> None:
        """── SAME_STRIKE_20270101 ── (DEF-441) The same list for leftover_stops(), in memory: also when the disk is full."""
        try:
            _KILL_NOW[str(self._file())] = (self.sid, {g: str(v.get("symbol")) for g, v in self._items.items() if not v.get("spent") or v.get("look")})
        except Exception:
            pass

    def _save(self) -> None:
        self._note()
        try:
            import json
            f = self._file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._items))
            tmp.replace(f)
        except Exception:
            pass

    def __len__(self) -> int:
        return len(self._items)

    def ids(self) -> List[str]:
        with self._lock:
            return list(self._items)

    def symbols(self) -> set:
        """── SNX_BROKER_STOP_20261229 ── The contracts that still have one."""
        with self._lock:
            return {str(v.get("symbol")) for v in self._items.values()}

    def drop(self, gtt_id) -> None:
        """── SNX_BROKER_STOP_20261229 ── It needs no more taking off (it fired on an earlier day)."""
        with self._lock:
            if self._items.pop(str(gtt_id), None) is not None:
                self._save()

    def unwatch(self, gtt_id) -> None:
        """── LATE_STOPS_20270102 ── (DEF-486) Its trade runs again. Only for one that was watched; any other stays on the list."""
        with self._lock:
            if (self._items.get(str(gtt_id)) or {}).get("watch"):
                self.drop(gtt_id)

    SPENT_MAX_TRIES = 20

    def add(self, gtt_id, symbol: str, why: str = "", *, spent: bool = False, told: bool = False, look: bool = False, watch: bool = False) -> None:
        """spent=True: the leg's OWN stop GTT that has already triggered. It
        is listed only so that an order it may have left RESTING (gap past
        the limit, id not listed at close time) is cancelled; a normal filled
        stop is dropped silently.
        ── LATE_STOPS_20270102 ── told=True: the user has just been asked to delete it; the list says so again only after REPAGE_S.
        look=True (with spent): was that the exit of its leg, or did it come on top of it? Asked once its order is finished (_look).
        watch=True: never taken off and never told, its strategy has stopped and it may still protect a part. Its option stays shut until it is gone."""
        import time as _t
        with self._lock:
            if look and str(gtt_id) in self._items:        # ── LATE_STOPS_20270102 ── (on the list as a fired one already)
                if self._items[str(gtt_id)].get("spent"):
                    self._items[str(gtt_id)]["look"] = True; self._save()
                return
            if not gtt_id or str(gtt_id) in self._items:
                return
            self._items[str(gtt_id)] = {"symbol": str(symbol), "why": str(why)[:120],
                                        "since": _t.time(), "paged": _t.time() if told else 0.0, "tries": 0, **({"look": True} if look else {}), **({"watch": True} if watch else {}),
                                        "spent": bool(spent)}
            self._save()

    # ── LATE_STOPS_20270102 BEGIN ──
    @staticmethod
    def _over(executor, gid, _log) -> Optional[str]:
        """(DEF-500) Asked only when its order seems to wait: the day on which the stop order fired, when that was not today."""
        try:
            return fired_before_today(executor, gid)
        except Exception as e:
            _log(f"[GTT_KILL] the day of fired GTT {gid} could not be read: {e!r}")
            return None

    def _nobodys(self, executor, sym) -> Optional[int]:
        """How many units of this option are in the account that no strategy has in its books? None = nobody can say."""
        try:
            n = lots_left(executor, sym, self.sid, False)
            with LEDGER._lock:
                mine = LEDGER._view(self.sid)
            return None if n is None or mine is None else n - int(mine.get(sym, 0))
        except Exception:
            return None

    def _unintended(self, gid, sym, filled, day=None) -> str:
        if day:                                            # (DEF-500)
            return (f"{self.sid}: GTT {gid} on {sym} — left armed after its position was "
                    f"closed — has TRIGGERED on {day}, when the app did not look any more. It may have "
                    f"opened a position that no strategy knows of. Check Positions in Kite for {sym} NOW.")
        return (f"{self.sid}: GTT {gid} on {sym} — left armed after its position was "
                f"closed — has TRIGGERED"
                + (f" and filled {filled}" if filled else "")
                + f". Check Kite Orders and Positions for an "
                  f"unintended trade on {sym} NOW.")

    def _expired(self, meta, now: float) -> bool:
        """WAIT_S is over, and it was looked at all the while: after a night without the app the wait begins again."""
        if now - float(meta.get("last") or 0) > self.WAIT_S:
            meta["wait"] = now
        meta["last"] = now
        return now - meta["wait"] >= self.WAIT_S

    def _twice(self, meta, n, now: float) -> bool:
        """Zerodha's positions can be some seconds behind its orders: `n` counts only when it was the same AGREE_S ago."""
        seen = meta.get("seen")
        if n is not None and (not seen or seen[0] != n):
            meta["seen"] = [n, now]
            return False
        return n is not None and now - seen[1] >= self.AGREE_S

    def _look(self, executor, sym, sent, meta, now: float) -> str:
        """A stop order has fired, its order is finished and nothing of it waits; `sent`: the orders that filled something. Was it the "exit" of its leg,
        does what it filled belong to "nobody", or can that not be said yet ("wait", WAIT_S at most)?"""
        if sent and set(sent) <= app_order_ids():
            return "exit"                                  # (the app has booked it; when that was too much, the exit has said so: note_over)
        n = self._nobodys(executor, sym)
        if self._twice(meta, n, now):
            return "nobody" if n else "exit"
        return "nobody" if self._expired(meta, now) else "wait"

    def _was_exit(self, executor, sym, sent, meta, now: float) -> str:
        """(DEF-501) An old stop order that stayed armed has sold: "exit" when the app has booked all its orders as the exit of a trade. Sphinx, Ember and Beacon
        write down whose it was. The others do not: then the account has to show as well that nothing is left over (another strategy can have taken them
        for its own exit, and that leg can be smaller). "wait": not yet, WAIT_S at most; its option stays shut meanwhile."""
        owners = order_owners()
        if set(sent) <= app_order_ids():
            if all(owners.get(str(o)) == (self.sid, False) for o in sent):
                return "exit"
            n = self._nobodys(executor, sym)
            if n == 0:
                return "exit" if self._twice(meta, n, now) else "wait"
        try:                                               # (its trade is still open, says its strategy, and may book that sale in a moment)
            if self.trade_open is not None and self.trade_open(meta["gid"]):
                return "nobody" if self._expired(meta, now) else "wait"
        except Exception:
            pass
        return "nobody"
    # ── LATE_STOPS_20270102 END ──

    @staticmethod
    def _settle_fired(executor, gid, _log, sent=None):
        """A listed GTT has fired. Cancel whatever its order still has resting.
        Returns (order ids STILL working, filled quantity or None if unknown).
        ── OWN_STOP_20270102 ── `sent`: a list that gets the ids of its orders that have filled something. An order that Zerodha has refused
        ("failed", without an id) has filled nothing."""
        try:
            rows = read_gtts(executor)
            row = next((g for g in (rows or []) if str(g.get("id")) == str(gid)), None)
        except Exception:
            row = None
        if row is None:
            return [], None
        oids, refused = [], []
        for o in row.get("orders") or []:
            res = (o.get("result") or {})
            oid = ((res.get("order_result") or {}).get("order_id")) or res.get("order_id")
            if oid:
                oids.append(str(oid))
            refused.append(not oid and str((res.get("order_result") or {}).get("status") or "").lower() == "failed")      # ── OWN_STOP_20270102 ──
        if not oids:
            return [], 0 if refused and all(refused) else None
        resting, filled = [], 0
        for oid in oids:
            try:
                info = executor.get_order_fill(oid) or {}
                st = (info.get("status") or "").upper()
                if st and st not in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED"):
                    try:
                        executor.cancel_order(oid)
                    except Exception as e:
                        _log(f"[GTT_KILL] cancel of fired GTT order {oid} raised {e!r}")
                    info = executor.get_order_fill(oid) or {}
                    st = (info.get("status") or "").upper()
                if not st:
                    return [oid], None                    # unreadable: assume it rests
                if st not in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED"):
                    resting.append(oid)
                filled += int(info.get("filled_qty") or 0)
                if sent is not None and int(info.get("filled_qty") or 0):      # ── OWN_STOP_20270102 ──
                    sent.append(oid)
            except Exception:
                return [oid], None
        return resting, filled

    def retry(self, executor, *, log=None, page=None, force: bool = False) -> int:
        """One verified-cancel attempt per listed GTT. Returns how many are
        still on the list. Never raises."""
        import time as _t
        with self._lock:
            if not self._items or executor is None:
                return len(self._items)
            now = _t.time()
            if not force and now - self._last < self.RETRY_GAP_S:
                return len(self._items)
            self._last = now
            _KILL_TRIED[str(self._file())] = now      # ── SAME_STRIKE_20270101 ── (DEF-441) its owner is at work (retry_left_stops)
            todo = list(self._items.items())

        def _log(m):
            if log is not None:
                try:
                    log(m)
                except Exception:
                    pass

        def _page(m, sev="error"):
            if page is not None:
                try:
                    page(m, sev)
                except Exception:
                    pass

        changed = False
        for gid, meta in todo:
            sym = meta.get("symbol", "")
            status = None
            try:
                fn = getattr(executor, "get_gtt_status", None)
                status = fn(gid) if callable(fn) else None
            except Exception:
                status = None
            if meta.get("watch"):                 # ── LATE_STOPS_20270102 ── (DEF-486) only: is it still there?
                if status not in (None, "active"):
                    if status == "triggered":      # (what it filled belongs to nobody)
                        LEDGER.note_fired(self.sid, gid, sym)
                    with self._lock:
                        changed = self._items.pop(gid, None) is not None or changed
                    _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: the stop order of a trade that could not be taken up is {status}")
                continue
            if meta.get("spent"):
                # the leg's own fired stop: only a RESTING order matters
                n_before = None
                try:
                    ids = fired_gtt_orders(executor, gid)
                    n_before = [o for o in (ids or [])
                                if ((executor.get_order_fill(o) or {}).get("status") or "").upper()
                                not in ("COMPLETE", "REJECTED", "CANCELLED", "LAPSED", "")]
                except Exception:
                    ids, n_before = None, None
                sent: list = []
                resting, _dq = self._settle_fired(executor, gid, _log, sent) if ids else ([], None)
                # ── LATE_STOPS_20270102 BEGIN ── (no lock here: an exit that adds to this list must not wait for Zerodha's answer or a message)
                day = self._over(executor, gid, _log) if resting else None       # (DEF-500)
                if day:
                    resting, n_before = [], []
                was, tell = None, False
                if meta.get("look") and not resting:                             # (DEF-506) its order is finished now. Was it the exit?
                    if ids and (_dq or day):
                        meta["fired"] = [sent, _dq, day]
                    if meta.get("fired") or ids and _dq is None or not ids and int(meta.get("tries") or 0) + 1 >= self.SPENT_MAX_TRIES:
                        sent, _dq, day = meta.get("fired") or [[], None, None]
                        was = self._look(executor, sym, sent, meta, now)
                        if was == "nobody":
                            LEDGER.note_fired(self.sid, gid, sym, sent)          # (first: from here on it is off the list)
                # ── LATE_STOPS_20270102 END ──
                with self._lock:
                    cur = self._items.get(gid)
                    if cur is None:
                        continue
                    changed = True
                    if resting:
                        if now - float(cur.get("paged") or 0) >= self.REPAGE_S:
                            cur["paged"] = now
                            _page(f"{self.sid}: the stop GTT {gid} on {sym} triggered but its "
                                  f"order {', '.join(resting)} is still OPEN after the position "
                                  f"was closed, and could not be cancelled. CANCEL IT IN KITE "
                                  f"(Orders → Open) now.")
                        continue
                    if ids or was:
                        if was != "wait":                                        # ── LATE_STOPS_20270102 ──
                            tell = self._items.pop(gid, None) is not None and was == "nobody"
                        if n_before:
                            _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: resting order(s) "
                                 f"{n_before} of the fired stop cancelled after the close")
                            _page(f"{self.sid}: a resting order of the fired stop GTT on {sym} "
                                  f"was still open after the position closed — it is now "
                                  f"CANCELLED. Verify in Kite.", "warning")
                    else:
                        cur["tries"] = int(cur.get("tries") or 0) + 1
                        if cur["tries"] >= self.SPENT_MAX_TRIES:
                            self._items.pop(gid, None)
                            _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym}: fired stop never "
                                 f"listed its order — dropped")
                if tell:                                                         # ── LATE_STOPS_20270102 ──
                    _page(self._unintended(gid, sym, _dq, day))
                continue
            if status == "triggered" or meta.get("fired"):
                # It fired before it could be cancelled. Its order may still be
                # RESTING (a gap past the limit): cancel that, so it cannot
                # fill later; whatever already filled is an unintended trade.
                sent: list = []                       # ── OWN_STOP_20270102 ──
                resting, done_q = self._settle_fired(executor, gid, _log, sent)
                # ── LATE_STOPS_20270102 BEGIN ──
                before = self._over(executor, gid, _log) if resting else None      # (DEF-500) it fired on an earlier day: nothing waits any more
                if before:
                    resting, done_q = [], None
                    if self._nobodys(executor, sym) == 0:        # (and nothing is left of it in the account: its option stays open)
                        done_q = 0
                if not resting and done_q is None and meta.get("fired"):           # (it has gone from Zerodha's list while the message waited)
                    sent, done_q = meta["fired"][:2]
                if sent and done_q and not resting:                                # (DEF-501)
                    meta.update(fired=[sent, done_q, None], gid=gid)
                    was = self._was_exit(executor, sym, sent, meta, now)
                    if was == "exit":
                        with self._lock:
                            self._items.pop(gid, None)
                        _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} has fired, and that was the exit of the trade (its order(s): {sent})")
                    changed = True
                    if was != "nobody":
                        continue
                # ── LATE_STOPS_20270102 END ──
                if resting:
                    with self._lock:
                        cur = self._items.get(gid)
                        if cur is not None and now - float(cur.get("paged") or 0) >= self.REPAGE_S:
                            cur["paged"] = now
                            _page(f"{self.sid}: GTT {gid} on {sym} — left armed after its "
                                  f"position was closed — has TRIGGERED and its order "
                                  f"{', '.join(resting)} is still OPEN and could not be "
                                  f"cancelled. CANCEL IT IN KITE (Orders → Open) now.")
                    changed = True
                    continue
                if done_q != 0:
                    LEDGER.note_fired(self.sid, gid, sym, sent)      # ── OWN_STOP_20270102 ── (first: from here on it is off the list)
                with self._lock:
                    if self._items.pop(gid, None) is None:
                        continue                                     # (another try beside this one has said it)
                changed = True
                _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} FIRED before it could be "
                     f"cancelled (filled {done_q if done_q is not None else 'unknown'})")
                if done_q == 0 and not before:
                    _page(f"{self.sid}: GTT {gid} on {sym} — left armed after its position "
                          f"was closed — TRIGGERED, but its order did not fill and is now "
                          f"cancelled. No trade resulted; verify in Kite.", "warning")
                else:
                    _page(self._unintended(gid, sym, done_q, before))
                continue
            ok = False
            try:
                cv = getattr(executor, "cancel_gtt_verified", None)
                if callable(cv):
                    try:
                        ok = bool(cv(gid, retries=0))
                    except TypeError:
                        ok = bool(cv(gid))
            except Exception as e:
                _log(f"[GTT_KILL][{self.sid}] gtt={gid} cancel raised {e!r}")
            if ok and stop_fired(executor, gid):
                continue                                      # ── OWN_STOP_20270102 ── it has fired just now: not "cancelled". The next try says so
            with self._lock:
                if ok:
                    if self._items.pop(gid, None) is None:
                        continue                              # ── OWN_STOP_20270102 ── (another try beside this one has said it)
                    changed = True
                    _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} confirmed cancelled")
                    if meta.get("paged"):
                        _page(f"{self.sid}: GTT {gid} on {sym} is now CANCELLED "
                              f"(it had stayed armed after the position closed).", "warning")
                    continue
                cur = self._items.get(gid)
                if cur is None:
                    continue
                cur["tries"] = int(cur.get("tries") or 0) + 1
                changed = True
                if now - float(cur.get("paged") or 0) >= self.REPAGE_S:
                    cur["paged"] = now
                    _log(f"[GTT_KILL][{self.sid}] gtt={gid} on {sym} STILL ARMED on a closed leg")
                    _page(f"{self.sid}: GTT {gid} on {sym} is STILL ARMED although its "
                          f"position is closed, and could not be cancelled. DELETE IT IN "
                          f"KITE (GTT tab) now. The app keeps retrying.")
        if changed:
            with self._lock:
                self._save()
        return len(self._items)


# ── SAME_STRIKE_20270101 ── (DEF-441) whose stop orders may still be at the broker although their trade is closed? Such an order closes
# the units of whoever holds the contract when it fires. Asked before every opening order, so it reads no file: every list notes its
# contents here (GttKillList._note), and the lists of strategies that are not running are read once.
_KILL_NOW: Dict[str, tuple] = {}              # {the list's file: (strategy, {GTT id: contract})}, without those that have fired ("spent")
_KILL_READ: set = set()


def leftover_stops(symbol: str, me: Optional[str] = None) -> List[tuple]:
    """[(strategy, GTT id)] of the stop orders in `symbol` that could not be taken off yet, of every strategy on the
    account of `me` (me=None: of all). ── OWN_STOP_20270102 ── (DEF-467) `me` included: when such an order fires, it closes
    whatever is in that contract, and its own strategy's next trade there as well. Never raises."""
    try:
        home, out = _kill_dir(), []
        # ── STUCK_STOP_20270101 ── (DEF-462) a condor puts its stop orders on its list only when all its legs are closed: until then it is
        # asked itself. Asked first: one that goes from there to the list in this very moment is then found on the list.
        stuck = LEDGER.stuck_stops()
        if str(home) not in _KILL_READ:
            for f in home.glob("*_gtt_kill.json"):
                if str(f) not in _KILL_NOW:
                    GttKillList(f.name[:-len("_gtt_kill.json")])
            _KILL_READ.add(str(home))
        for path, (sid, gtts) in list(_KILL_NOW.items()):
            if symbol in gtts.values() and Path(path).parent == home and (me is None or _same_account(me, sid)):      # ── OWN_STOP_20270102 ──
                out += [(sid, g) for g, sym in gtts.items() if sym == symbol]
        for sid, g, sym in stuck:                         # ── STUCK_STOP_20270101 ──
            if sym == symbol and (me is None or _same_account(me, sid)) and (sid, g) not in out:      # ── OWN_STOP_20270102 ──
                out.append((sid, g))
        return out
    except Exception:
        return []


_KILL_TRIED: Dict[str, float] = {}            # {the list's file: when its strategy last tried}
KILL_IDLE_S = 150.0                           # (the slowest of them tries once a minute)


def retry_left_stops(executor_of, *, log=None, page=None) -> None:
    """── SAME_STRIKE_20270101 ── (DEF-441) Called by the broker check's job, never from an order. Each strategy takes its own old stop orders
    off. One that is OFF after a restart (or has lost its licence) does not run, so nobody tried: the stop order stayed armed, and its
    contract stayed refused to all others, also after the user had deleted it in Kite. A list that nobody has tried for a while is tried
    here. page(strategy, text, severity). Never raises."""
    import time as _t
    try:
        for f in _kill_dir().glob("*_gtt_kill.json"):
            now, sid = _t.time(), f.name[:-len("_gtt_kill.json")]
            at = _KILL_TRIED.setdefault(str(f), now)  # (after a start its strategy comes first)
            if now - at < KILL_IDLE_S or f.stat().st_size <= 2:      # ("{}")
                continue
            left = GttKillList(sid)                   # from the disk: what its strategy has written last
            if len(left):
                left.retry(executor_of(sid), log=log, page=lambda m, sev="error", sid=sid: page and page(sid, m, sev))
                _KILL_TRIED[str(f)] = at              # (that was not its strategy)
    except Exception as e:
        if log is not None:
            log(f"[GTT_KILL] old stop orders of strategies that do not run: {e!r}")


_SHARED_LOGGED: Dict[tuple, float] = {}


def own_net_qty(executor, symbol: str, me: str, *, log=None) -> Optional[int]:
    """Broker net quantity that is certainly THIS strategy's.

    Returns the broker's net qty for `symbol` (0 when absent) only when the
    positions were read AND no other strategy holds the contract. None when
    unreadable or shared — the caller then acts on its own orders alone
    (place exactly its own quantity; its own COMPLETE fill is the truth)."""
    if LEDGER.shared(symbol, me):
        if log is not None:
            try:
                import time as _t
                key = (str(me), str(symbol))
                if _t.time() - _SHARED_LOGGED.get(key, 0.0) > 600:      # once per 10 min
                    _SHARED_LOGGED[key] = _t.time()
                    h = LEDGER.holders(symbol, me)
                    log(f"[BROKER_TRUTH] {symbol} is also held by "
                        f"{', '.join(sorted(h)) if h else 'another strategy (unknown)'} — "
                        f"{me} acts on its own orders only (net position not used)")
            except Exception:
                pass
        return None
    pos = read_positions(executor)
    if pos is None:
        return None
    q = int(pos.get(str(symbol), 0))
    if q:                                   # ── FLAT_NEEDS_PROOF_20261115 ── an open
        _FLAT_SEEN.pop((str(me), str(symbol)), None)   # reading ends a run of flat ones
    return q


# ── FLAT_NEEDS_PROOF_20261115 ── "already flat" is a claim, not a fact ──────
# Every exit path skips its order when the broker shows the leg flat ("someone
# already closed it") and books the close. ONE positions answer decided that.
# A read that succeeds but is empty or stale (seen around login and the 05:00
# flush on 13/14 Nov, outside the session) would, inside the session, book a
# live short as closed with no order — after its GTT was already cancelled.
# Reproduced for Icarus, Timberwolf and Velvet in test_adv_flat_proof.py.
# A leg that reads flat WITHOUT any fill of our own is booked only when
#   * today's order book holds a COMPLETE exit-side order on the contract at
#     or after the leg's entry that this app did NOT place (a GTT, a manual
#     exit — real exits leave one; another strategy's exit does not count), or
#   * the position has read flat on FLAT_MIN_READS separate attempts spread
#     over at least FLAT_MIN_SPAN_S seconds (an exit on an earlier day leaves
#     no order today; a glitch does not last).
# Until then nothing is booked and NO order is sent (a buy on a truly flat
# leg would open a position): the leg stays open, the caller pages and retries.
FLAT_MIN_READS = 3
FLAT_MIN_SPAN_S = 120.0
FLAT_FORGET_S = 600.0
FLAT_UNPROVEN_WHY = ("Kite shows this leg FLAT but no exit order proves it — NOT booked, "
                     "no order sent. Check Kite Positions; the app re-checks and books "
                     "it only when the flat reading is confirmed")
_FLAT_SEEN: Dict[tuple, dict] = {}


NO_ORDER_PROVES = 2 ** 40          # ── SAME_STRIKE_20270101 ── as not_before_ts: no order of the list counts as proof (also one without a time)


def _exit_order_seen(executor, symbol: str, short: bool, not_before_ts=None) -> bool:
    if not_before_ts == NO_ORDER_PROVES:
        return False
    side = "BUY" if short else "SELL"
    try:
        orders = executor.get_orders() or []
    except Exception:
        return False
    ts_of = None
    try:
        from app.execution import fill_pick as _fp
        ts_of = _fp.order_ts
    except Exception:
        ts_of = None
    ours = app_order_ids()
    for o in orders:
        try:
            if str(o.get("tradingsymbol") or "") != str(symbol):
                continue
            if str(o.get("order_id") or "") in ours:
                continue                      # an app order (any strategy) proves nothing here
            if str(o.get("transaction_type") or "").upper() != side:
                continue
            if str(o.get("status") or "").upper() != "COMPLETE":
                continue
            if float(o.get("average_price") or 0) <= 0:
                continue
            if not_before_ts and ts_of is not None:
                t = ts_of(o)
                if t is not None and t < int(not_before_ts) - 5:
                    continue
            claim_orders([o.get("order_id")])   # this exit proves ONE leg, once
            return True
        except Exception:
            continue
    return False


def flat_proven(executor, symbol: str, me: str, short: bool, *, not_before_ts=None,
                clock=None, log=None) -> bool:
    """Call when the broker reads `symbol` flat for `me` and none of its own
    orders filled. True = the close may be booked. Never raises."""
    import time as _t
    now = float((clock or _t.time)())
    key = (str(me), str(symbol))
    if _exit_order_seen(executor, symbol, short, not_before_ts):
        _FLAT_SEEN.pop(key, None)
        return True
    rec = _FLAT_SEEN.get(key)
    if rec is None or now - rec["last"] > FLAT_FORGET_S:
        rec = _FLAT_SEEN[key] = {"first": now, "last": now, "n": 0}
    rec["n"] += 1
    rec["last"] = now
    if rec["n"] >= FLAT_MIN_READS and now - rec["first"] >= FLAT_MIN_SPAN_S:
        _FLAT_SEEN.pop(key, None)
        if log is not None:
            try:
                log(f"[BROKER_TRUTH][FLAT] {me} {symbol}: flat on {rec['n']} reads over "
                    f"{now - rec['first']:.0f}s, no exit order today — accepted as closed "
                    f"(exit on an earlier day or outside the app)")
            except Exception:
                pass
        return True
    if log is not None:
        try:
            log(f"[BROKER_TRUTH][FLAT_UNPROVEN] {me} {symbol}: reads flat, no exit order "
                f"in today's book (read {rec['n']}/{FLAT_MIN_READS}) — NOT booked")
        except Exception:
            pass
    return False


def expected_net(symbol: str, me: str, own_qty: int) -> Optional[int]:
    """What the broker should show on `symbol`: this strategy's quantity plus
    every other strategy's. None = another strategy's holding is unknown."""
    o = LEDGER.others(symbol, me)
    return None if o is None else int(own_qty) + int(o)


# ── TMA2_OWN_LOTS_20261225 BEGIN ── (DEF-302) a contract two strategies hold: whose lots are gone?
# own_net_qty() says None there, and the exit sent its whole quantity: after a close by hand in Kite that
# opened a new position. The strategy's own lots count as closed only on positive proof; anything that cannot
# be told apart is "not proven", and the exit then goes as before.
def read_orders(executor) -> Optional[List[dict]]:
    """Today's order book; None = it could not be read. The executor answers [] for both "no order yet today"
    and "session not ready": an empty answer counts only when the positions can be read, and is asked again."""
    try:
        book = executor.get_orders()
        if not book:
            if book is None or read_positions(executor) is None:
                return None
            book = executor.get_orders()
        return None if book is None else list(book)
    except Exception:
        return None


def _nrml(row: dict) -> bool:
    return str(row.get("product") or "NRML").upper() == "NRML"


def _app_tag(row: dict) -> bool:
    """Every order of the app carries such a tag (instance_guard), and the broker's list shows it with the fill: also
    while the answer to the order call is on its way or lost, and when another Scalp Terminal has sent it."""
    tag = str(row.get("tag") or "")
    return tag.startswith("ST") and tag.isalnum() and len(tag) >= 15


def _net_beside(executor, symbol: str, me: str):
    """(net position, {other strategy: its lots}) of a contract; None = they cannot be told, or an intraday (MIS)
    position is there: the broker keeps that apart from ours, and it neither holds nor closes our lots."""
    held = LEDGER.settled(symbol, me)
    try:
        rows = executor.get_open_positions_or_none() if held is not None else None
        if rows is None:
            return None
        rows = [p for p in rows if str(p.get("tradingsymbol") or "") == str(symbol) and int(p.get("quantity") or 0)]
        return (sum(int(p["quantity"]) for p in rows), held) if all(map(_nrml, rows)) else None
    except Exception:
        return None


def lots_left(executor, symbol: str, me: str, short: bool) -> Optional[int]:
    """How much of `symbol` is left at the broker for `me` once the lots of the other strategies are taken off
    (less than 0: more is gone than ours). None = it cannot be told."""
    seen = _net_beside(executor, symbol, me)
    if seen is None or LEDGER.settled(symbol, me) != seen[1]:
        return None
    left = seen[0] - sum(seen[1].values())
    return -left if short else left


def closed_outside(executor, symbol: str, me: str, short: bool, *, want: int, entry_ts,
                   entry_order_id=None, own_ids=()):
    """(quantity, vwap, order ids) of the `want` lots of `me` on a SHARED contract that were closed outside the app;
    (0, None, []) = not proven. All of this must hold:
      * the net position is what the other strategies hold plus what is left of ours (or it is 0 with every holder
        on our side: then nobody has anything left there);
      * COMPLETE closing orders at or after our entry, for at least the quantity that is gone, which neither the app
        nor any stop order (GTT) placed. A stop that has fired is its owner's: its strategy books it itself. What
        this strategy has counted before (own_ids) is not counted again; after a restart own_ids is empty, and the
        day file still says which orders by hand were ours;
        (Our entry: the broker's time of `entry_order_id` when today's book has it, else `entry_ts`.)
      * no strategy that still lists the contract has a closing order of the app or a fired stop there since our
        entry: its lots would be the missing ones, in its book until that exit is finished.
    What is used is claimed for `me`, so that it serves one leg of one strategy (an order for more than that stays free). The reads
    go positions, stops, orders: what the positions show is in the lists read after them. Never raises."""
    no = (0, None, [])
    try:
        want, sym, sign = int(want), str(symbol), -1 if short else 1
        net, held = _net_beside(executor, sym, me) or (0, None)
        if want <= 0 or not held or not entry_ts:
            return no                                 # cannot be told, or nobody else there: own_net_qty() answers
        left = sign * (net - sum(held.values()))
        all_gone = net == 0 and all(sign * q > 0 for q in held.values())
        gone = want if all_gone else want - left
        if gone <= 0 or (left < 0 and not all_gone):
            return no
        gtts = read_gtts(executor)
        book = read_orders(executor) if gtts is not None else None
        if not book or LEDGER.settled(sym, me) != held:
            return no

        from app.execution import fill_pick as _fp
        from app.execution import order_notes as _on
        fired = set()
        for g in gtts:
            res = [o.get("result") or {} for o in g.get("orders") or []]
            ids = [(r.get("order_result") or {}).get("order_id") or r.get("order_id") for r in res]
            fired |= {str(i) for i in ids if i}
            if (not any(ids) and str(g.get("status") or "").lower() == "triggered"
                    and str((g.get("condition") or {}).get("tradingsymbol") or sym) == sym
                    and not any(str((r.get("order_result") or {}).get("status") or "").lower() == "failed" for r in res)):
                return no                             # it has fired and does not say yet which order is its own
        listed = {str(g.get("id")) for g in gtts}
        if not all_gone and any(s["id"] not in listed for sid in held for s in _on.stops(sid, sym)):
            return no                                 # another strategy's stop is not in the list: fired or deleted?

        entry = next((o for o in book if entry_order_id and str(o.get("order_id")) == str(entry_order_id)), {})
        since = int(_fp.order_ts(entry) or entry_ts)
        ours, owners, own = app_order_ids(), order_owners(), {str(i) for i in own_ids}
        hand, have = [], 0
        for o in book:
            oid, st = str(o.get("order_id") or ""), str(o.get("status") or "").upper()
            if (str(o.get("tradingsymbol") or "") != sym or oid in own
                    or str(o.get("transaction_type") or "").upper() != ("BUY" if short else "SELL")):
                continue
            q = int(o.get("filled_quantity") or (o.get("quantity") if st == "COMPLETE" else 0) or 0)
            t = _fp.order_ts(o)
            who, opens = owners.get(oid) or (None, False)
            if _app_tag(o) or oid in fired or (oid in ours and (who != me or opens)):
                if (who == me or (t is not None and t < since)
                        or (st in ("REJECTED", "CANCELLED", "LAPSED") and not q)):
                    continue
                if opens or not (all_gone or (who and who not in held)):
                    return no
            elif st == "COMPLETE" and q > 0 and t is not None and t >= since and _nrml(o):
                hand.append(o)
                have += q
        if have < gone:
            return no
        px, ids = _fp.pick_exit_fill(hand, symbol=sym, exit_side="BUY" if short else "SELL", want_qty=gone)
        if not px:
            return no
        # An order for more than ours (Kite's own Exit closes the net position of all strategies) stays free: it is the
        # proof for the others too, and after a restart it is found again as the user's order that it is.
        if sum(int(o.get("filled_quantity") or o.get("quantity") or 0) for o in hand if str(o.get("order_id")) in ids) <= gone:
            claim_orders(ids)
            for i in ids:
                note_order_owner(i, me, False)
        return gone, px, ids
    except Exception:
        return no
# ── TMA2_OWN_LOTS_20261225 END ──
