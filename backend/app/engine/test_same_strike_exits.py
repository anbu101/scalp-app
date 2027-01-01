# backend/app/engine/test_same_strike_exits.py
#
# ── SAME_STRIKE_20270101 ── (DEF-438, DEF-439) Two strategies hold the same contract on one Kite account. The exit of Breaker, Outrider,
# Velvet, Tigris, Tigris 2, Scenic and Scribe closes its own lots only: not those of the other strategy, also when the user has closed
# some in Kite by hand or the strategy's own stop order has fired. The REAL managers behind the real order facade on a Kite-shaped fake
# account; the other strategy is its book and its lots. Every case looks at every order sent, at the account at the end, and at the book.
#   TC-STRK-0040…0053  Breaker: its stop order, a sale by hand, a retry, a restart
#   TC-STRK-0054…0060  Outrider
#   TC-STRK-0061…0072  Velvet: main leg, wing, and the wing sold back after a failed entry
#   TC-STRK-0073…0085  Tigris and Tigris 2 (wing, short leg, noon buy)
#   TC-STRK-0086…0093  Scenic and Scribe: the first try
#   TC-STRK-0094…0099  the number of reads, KILL, the words, what cannot be read
#   TC-STRK-0240…0243  two exits in the same minute, a holder of the other side, an exit filled in part, what the user is told then
#   TC-STRK-0305…0312  Breaker: its stop has fired and its sale rests below the price: the app takes it off and sells the rest
#   TC-STRK-0327…0334  Breaker: the price comes back after its stop has fired; KILL in any second of an exit that is under way
# Run:  python3 scripts/run_suites.py backend/app/engine/test_same_strike_exits.py
import contextlib
import heapq
import io
import sqlite3
import sys
import tempfile
import threading
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_account_guard_fleet as A                                        # noqa: E402
import test_fleet_live as F                                                 # noqa: E402
import test_tsg_v2_live as H                                                # noqa: E402
from app.db import scalp_v3_repo as R3, scalpv5_repo as R5                  # noqa: E402
from app.db.live_rows import on_book                                        # noqa: E402
from app.db.migrations import runner as RN                                  # noqa: E402
from app.db.sqlite import get_conn                                          # noqa: E402
from app.engine.brk.brk_engine import BrkEngine                             # noqa: E402
from app.engine.brk.brk_live_core import BrkCore                            # noqa: E402
from app.engine.brk import brk_manager as B                                 # noqa: E402
from app.engine.orb import orb_manager as O                                 # noqa: E402
from app.engine.orb.orb_live_core import OrbLiveDay                         # noqa: E402
from app.engine.scalp_common import live_exit as LX                         # noqa: E402
from app.engine.scalp_v3 import scalp_v3_manager as M3                      # noqa: E402
from app.engine.scalpv5 import scalpv5_manager as M5                        # noqa: E402
from app.engine.tsg import tsg_manager as TS                                # noqa: E402
from app.engine.tsg import tsg_v2_manager as TS2                            # noqa: E402
from app.engine.vet.vet_common import VetRepo                               # noqa: E402
from app.engine.vet.vet_manager import VetManager                           # noqa: E402
from app.execution import broker_truth as BT, order_notes as ON             # noqa: E402
from app.execution.testkit_fake_kite import isolate                         # noqa: E402
from app.utils import market_hours as MH                                    # noqa: E402

IST = timezone(timedelta(minutes=330))
FAILS, BELLS, HOLD = [], [], []
X, OTHER = "NIFTY26D2925500CE", "NIFTY26D2925000PE"                         # they expire on 29 December
S, W, IC_CE = F.S_VT, F.W_SHARED, F.S_IC_CE                                 # Velvet's short, its and Tigris's wing, Tigris's short
E = 130                                                                     # what the other strategy holds
quiet = A.quiet
SPAWNED = []
LX._spawn = lambda fn, name: SPAWNED.append(fn)


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:900]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Clock:
    """The time of the managers. A sleep moves it on, and what is planned at Kite happens."""
    def __init__(self, t): self.t, self.slept = float(t), 0.0

    def __call__(self): return self.t
    time = monotonic = __call__

    def sleep(self, s):
        self.t, self.slept = self.t + float(s), self.slept + float(s)
        self.kite.tick()


class Kite(A.RawKite):
    """Orders carry the exchange's time. race: the price moves there just before the stop order is taken off. reads: what was asked."""

    def __init__(self, px, t):
        self.reads, self.plan, self.race, self.no_cancel, self.late, self.dark, self.mis = [], [], None, False, {}, None, {}
        super().__init__(px)
        self.clock = Clock(t)
        self.clock.kite = self

    def _new_order(self, *a, **k):
        had = len(self.orders)
        try:
            return super()._new_order(*a, **k)
        finally:
            for o in self.orders[had:]:
                o.setdefault("exchange_timestamp", int(self.clock()))

    def tick(self):
        for p in [p for p in self.plan if p[0] <= self.clock.t]:
            self.plan.remove(p)
            p[1]()
        super().tick()

    def cancel_gtt_verified(self, gid, retries=4):
        if self.race:
            p, self.race = self.race, None
            self.set_px(self.gtts[str(gid)]["symbol"], p)
        if self.no_cancel:
            self.dark = self.dark and "now"
            return False
        return super().cancel_gtt_verified(gid)

    def get_open_positions_or_none(self):
        self.reads.append("positions")
        out = super().get_open_positions_or_none()
        for p in out or []:                                         # (late: lots that the positions do not show as gone / there yet)
            p["quantity"] += self.late.get(p["tradingsymbol"], 0)
        return None if out is None else out + [dict(tradingsymbol=s, quantity=q, product="MIS") for s, q in self.mis.items()]

    def get_orders(self):
        self.reads.append("orders")
        return super().get_orders()

    def get_gtts_or_none(self):
        self.reads.append("stops")
        return None if self.dark == "now" else super().get_gtts_or_none()

    def get_gtt_status(self, gid):                                  # dark: Kite's list of stop orders cannot be read from the next cancel on
        return None if self.dark == "now" else super().get_gtt_status(gid)

    def hand(self, sym, n, px=None, txn="SELL"):
        """The user in Kite: n lots at px. No order of the app."""
        keep = self.px[sym]
        self.px[sym] = px or keep
        oid = self._new_order(sym, txn, n, self.px[sym] * (1.05 if txn == "BUY" else 0.95), src="HAND")
        self.px[sym] = keep
        return oid


def other(k, sym, q, sid="EMC_V1"):
    """Another strategy holds q of this contract: its lots in the account and its book."""
    legs = {sym: q}
    k.net[sym] = k.net.get(sym, 0) + q
    HOLD.append(lambda: legs)
    BT.LEDGER.register(sid, HOLD[-1])
    return legs


def listen():
    """Collect what the user is told."""
    BELLS.clear()
    for mod in (LX, B, O):
        mod.record_alert = lambda code="", msg="", **k: BELLS.append((code, msg))


def begin(k):
    """A new day on a new account."""
    A.guard()
    BT.reset_app_orders()
    BT.LEDGER.clear(), BT._INTENTS.clear(), BT._FLAT_SEEN.clear(), ON._reset_for_tests(), HOLD.clear(), SPAWNED.clear()
    BT.INTENT_DIR, BT.INTENT_CLOCK = Path(tempfile.mkdtemp(prefix="strk_")), k.clock
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    getattr(LX, "_TOLD", set()).clear()
    listen()
    return k


def out(k, n0=0, sym=None):
    """The orders the app has sent: [(BUY | SELL, contract, quantity)]"""
    return [(o["transaction_type"], o["tradingsymbol"], o["quantity"]) for o in k.orders[n0:]
            if o["src"] == "APP" and sym in (None, o["tradingsymbol"])]


def told(what="already"):
    return [m for c, m in BELLS if what in m]


def by_hand_told(name, n, of, px):
    """Once, by the app's name for the strategy, with the numbers."""
    m = told("in Kite, not by the app")
    return len(m) == 1 and m[0].startswith(f"{name}: {n} of its {of} ") and f"{px:.2f}" in m[0]


# ── Breaker ────────────────────────────────────────────────────────────────
isolate()
RN.run_migrations(get_conn())


def trade(sid):
    """(state, exit price) of the last trade in the app's own book."""
    c = get_conn()
    r = c.execute(on_book(c, "SELECT state, exit_price FROM paper_trades WHERE strategy_name=? ORDER BY entry_time DESC LIMIT 1"), (sid,)).fetchone()
    return None if r is None else (r[0], r[1])


def wipe():
    if get_conn().execute("SELECT 1 FROM sqlite_master WHERE name='trades'").fetchone() is None:
        RN.run_migrations(get_conn())                               # (isolate() of a case before has given the app a new, empty database)
    for t in ("trades", "paper_trades"):
        get_conn().execute(f"DELETE FROM {t}")
    get_conn().commit()


def brk_new(k, lots=1):
    m = B.BrkManager(A.facade(k, "BRK_V1"), cfg_fn=lambda: {"quantity": {"lots": lots, "lot_size": 65}, "sl_pts": 16, "tp_pts": 30},
                     mode_fn=lambda: "LIVE", quote_fn=lambda s: k.px[s])
    return m


def brk(ember=E, lots=1):
    """Breaker has bought X at 100, its stop order is at 84."""
    wipe()
    k = begin(Kite({X: 100.0}, datetime.now().timestamp()))
    B.time = k.clock
    if ember:
        other(k, X, ember)
    m = brk_new(k, lots)
    assert quiet(m.open_trade, symbol=X, token=1, side="CE", tag="BRK", ltp=100.0, sl_px=84.0, tp_px=130.0), BELLS
    k.clock.sleep(60)
    k.n0 = len(k.orders)
    k.reads.clear()
    return m, k


def t_brk_stop():
    m, k = brk()
    k.race = 83.9
    quiet(m.close_trade, reason="SL", ltp=83.0)
    check("TC-STRK-0040 Breaker's stop order fires while the app is taking it off, Ember holds 130 of the same option: the app sends no sale, Ember's 130 stay",
          out(k, k.n0) == [] and k.net[X] == E and m.pos is None, (out(k, k.n0), k.net))
    check("TC-STRK-0040b booked at the price of the stop's own sale (83.9), not at the last price (83.0)", trade("BRK_V1") == ("CLOSED", 83.9), trade("BRK_V1"))

    m, k = brk()
    k.set_px(X, 83.9)
    k.set_px(X, 90.0)
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0041 its stop order had fired before the exit: no sale, booked at the price of the stop's sale, Ember's 130 stay",
          out(k, k.n0) == [] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 83.9), (out(k, k.n0), k.net, trade("BRK_V1")))

    m, k = brk(ember=0)
    k.race = 83.9
    quiet(m.close_trade, reason="SL", ltp=83.0)
    check("TC-STRK-0042 the same without another strategy: no sale, nothing left, the same price", out(k, k.n0) == [] and k.net[X] == 0
          and trade("BRK_V1") == ("CLOSED", 83.9), (out(k, k.n0), k.net, trade("BRK_V1")))

    for dark in (None, "soon"):
        m, k = brk()
        k.no_cancel, k.dark = True, dark                            # the cancel cannot be confirmed, and the stop fires in that moment
        k.race = 83.9
        quiet(m.close_trade, reason="SL", ltp=83.0)
        first, k.dark = (out(k, k.n0), m.pos is not None), None
        k.clock.sleep(61)
        quiet(m.close_trade, reason="SL", ltp=83.0)
        check(f"TC-STRK-0043{'b' if dark else ''} the stop order could not be confirmed as taken off and has fired{', and the list of stop orders cannot be read' if dark else ''}: "
              f"no sale{', the app looks again a little later' if dark else ''}, booked at the stop's price, Ember's 130 stay",
              first == ([], bool(dark)) and out(k, k.n0) == [] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 83.9),
              (first, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))

    m, k = brk()
    k.no_cancel = True
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0044 the stop order cannot be taken off, but both strategies' lots are there: its own 65 are sold, as before",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None, (out(k, k.n0), k.net))

    m, k = brk()
    k.set_px(X, 60.0)                                               # a jump past the limit: the stop's sale rests at Kite
    quiet(m.close_trade, reason="SL", ltp=60.0)
    first = out(k, k.n0) == [] and m.pos is not None and bool(told("as filled yet"))
    k.set_px(X, 85.0)
    k.clock.sleep(61)
    quiet(m.close_trade, reason="SL", ltp=83.0)
    check("TC-STRK-0044b the stop has fired but its sale rests unfilled at Kite: no second sale, the trade stays open and the user is told; when it is filled it is booked at that price",
          first and out(k, k.n0) == [] and k.net[X] == E and m.pos is None and trade("BRK_V1") == ("CLOSED", k.orders[-1]["average_price"]),
          (first, out(k, k.n0), k.net, trade("BRK_V1"), k.orders[-1], BELLS))

    m, k = brk()
    k.set_px(X, 60.0)
    k.orders[-1].update(status="REJECTED", pending_quantity=0)      # Kite refuses the sale of the stop order
    quiet(m.close_trade, reason="SL", ltp=60.0)
    check("TC-STRK-0044c the stop has fired but Kite refused its sale: its own 65 are still there, so the app sells them, Ember's 130 stay",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 60.0), (out(k, k.n0), k.net, trade("BRK_V1"), BELLS))


    m, k = brk()
    k.gtts[str(m.pos.gtt_id)].update(status="triggered", orders=[])  # it reads as fired, but names no order, and the lots are all there
    quiet(m.close_trade, reason="SL", ltp=83.0)
    first = out(k, k.n0) == [] and m.pos is not None and bool(told("as filled yet"))
    for _ in range(3):
        k.clock.sleep(61)
        quiet(m.close_trade, reason="SL", ltp=83.0)
    check("TC-STRK-0044d the stop reads as fired, but Kite names no order of it and still shows all lots: no sale at first, the user is told; after three more looks its own 65 are sold once",
          first and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None, (first, out(k, k.n0), k.net, BELLS))


def rest(ember=E, lots=1, part=0, px=60.0):
    """Breaker's stop order has fired, the price is far below its limit: its sale rests at Kite (part: so many of it are sold, at px)."""
    m, k = brk(ember, lots)
    if part:
        k.partial_once[X] = part
    k.set_px(X, px)
    k.order = k.orders[-1]
    assert k.order["src"] == "GTT" and k.order["status"] == "OPEN" and k.order["filled_quantity"] == part, k.order
    return m, k


def again(m, k, n, reason="SL", px=46.8, s=1):
    """The engine asks for the exit at every price, n seconds long. -> for how many seconds the trade was still open"""
    k.set_px(X, px)
    t0 = k.clock.t
    while k.clock.t - t0 < n and m.pos is not None:
        quiet(m.close_trade, reason=reason, ltp=px)
        k.clock.sleep(s)
    return k.clock.t - t0


def t_brk_rests():
    for b, ember, reason in (("", E, "SL"), ("b", 0, "EOD")):
        m, k = rest(ember)
        early = again(m, k, 20, reason)
        waits = m.pos is not None and out(k, k.n0) == [] and k.order["status"] == "OPEN" and len(told("as filled yet")) == 1
        took = early + again(m, k, 300, reason)
        check(f"TC-STRK-0305{b} Breaker's stop has fired and its sale rests below the price{', Ember holds 130 of the same option' if ember else ', nobody else holds the option'}: "
              "after about half a minute the app takes that order off and sells its own 65 once; nothing of them is left, and it is booked at the app's sale",
              waits and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == ember and k.order["status"] == "CANCELLED" and not k.open_orders()
              and trade("BRK_V1") == ("CLOSED", 46.8) and took <= 60, (waits, took, out(k, k.n0), k.net, k.order, trade("BRK_V1"), BELLS))
        check(f"TC-STRK-0305{'d' if b else 'c'} ... and the user is told once that it waits, and once that the app has cancelled that order and closes the 65 now",
              len(BELLS) == 2 and "65" in BELLS[1][1] and "cancelled that order" in BELLS[1][1], BELLS)

    for b, ember in (("", E), ("b", 0)):
        m, k = rest(ember, lots=2, part=65, px=80.0)
        again(m, k, 300, px=60.0)
        check(f"TC-STRK-0306{b} the stop's sale has filled 65 of 130 (at 80) and rests{', Ember holds 130' if ember else ', alone in the option'}: only the other 65 are sold (at 60), booked at the average (70)",
              out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == ember and not k.open_orders() and trade("BRK_V1") == ("CLOSED", 70.0),
              (out(k, k.n0), k.net, k.order, trade("BRK_V1"), BELLS))

    m, k = rest()
    k.cancel_ok = False
    again(m, k, 900)
    n = len(told("could not be cancelled. Cancel it in Kite"))
    still = m.pos is not None and out(k, k.n0) == [] and k.net[X] == E + 65 and k.order["status"] == "OPEN"
    k.order.update(status="CANCELLED", pending_quantity=0)          # the user cancels it in Kite, as told
    again(m, k, 120)
    check("TC-STRK-0307 that order cannot be taken off for 15 minutes: no second sale in all that time, the trade stays open and the user is told to cancel it in Kite; when he has, the 65 are sold once",
          still and 1 <= n <= 3 and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None, (still, n, out(k, k.n0), k.net, BELLS))

    m, k = rest()
    k.cancel_ok = False
    again(m, k, 300)
    k.cancel_ok = True
    took = again(m, k, 120)
    check("TC-STRK-0307b ... or Kite answers again: the app tries again by itself, takes it off and sells the 65 once", out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E
          and m.pos is None and took <= 75 and not k.open_orders(), (took, out(k, k.n0), k.net, BELLS))

    for b, lots, fills, sold, price in (("", 1, 65, [], 83.6), ("b", 2, 65, [("SELL", X, 65)], 65.2)):
        m, k = rest(lots=lots)

        def race(order_id, symbol=""):                              # the order fills (all of it, or a part) just before the cancel arrives
            full = fills == k.order["quantity"]                     # noqa: B023
            k.order.update(status="COMPLETE" if full else "CANCELLED", filled_quantity=fills, pending_quantity=0, average_price=83.6)      # noqa: B023
            k.net[X] -= fills                                       # noqa: B023
            if full:                                                # noqa: B023
                raise RuntimeError("OrderException: the order cannot be cancelled, it is complete")
        k.cancel_order = race
        again(m, k, 300)
        check(f"TC-STRK-0308{b} the resting sale fills {'completely' if not sold else '65 of its 130'} in the moment in which the app takes it off: "
              f"{'nothing more is sent, booked at the price of that sale' if not sold else 'only the other 65 are sold, booked at the average'}",
              out(k, k.n0) == sold and k.net[X] == E and trade("BRK_V1") == ("CLOSED", price), (out(k, k.n0), k.net, k.order, trade("BRK_V1"), BELLS))

    m, k = rest()
    off = []

    def slow(order_id, symbol=""):                                  # Kite takes the cancel, and needs 20 seconds for it
        if not off:
            off.append(k.clock.t)
            k.order.update(status="CANCEL PENDING")
            k.plan.append((k.clock.t + 20, lambda: k.order.update(status="CANCELLED", pending_quantity=0)))
    k.cancel_order = slow
    at = []
    real = k.place_market_sell
    k.place_market_sell = lambda *a, **kw: (at.append((k.clock.t, k.order["status"])), real(*a, **kw))[1]
    again(m, k, 300)
    check("TC-STRK-0309 Kite needs 20 seconds to take the order off: until it says so nothing is sent, then the 65 are sold once",
          len(off) == 1 and [s for _, s in at] == ["CANCELLED"] and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None, (off, at, out(k, k.n0), k.net, BELLS))

    for b, what in (("", "orders"), ("b", "orders, and after the first look that of the stop orders")):
        m, k = rest()
        if b:
            again(m, k, 1)
            gtts = k.get_gtts_or_none
            k.get_gtts_or_none = lambda: None                       # (its status is still answered)
        k.get_order_fill = lambda oid: {"status": None, "avg_price": 0.0, "filled_qty": 0, "pending_qty": 0, "found": False, "status_message": ""}
        k.cancel_ok = False
        again(m, k, 600)
        still = m.pos is not None and out(k, k.n0) == [] and k.order["status"] == "OPEN"
        del k.get_order_fill
        k.cancel_ok = True
        if b:
            k.get_gtts_or_none = gtts
        again(m, k, 120)
        check(f"TC-STRK-0310{b} Kite's list of {what} cannot be read for ten minutes: nothing is sent while that sale may still fill; when it can be read, the order is taken off and the 65 are sold once",
              still and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None and not k.open_orders(), (still, out(k, k.n0), k.net, k.order, BELLS))

    m, k = rest()
    again(m, k, 10)
    k.gtts[str(m.pos.gtt_id)]["status"] = "deleted"                 # the user deletes the line of the fired stop order in Kite, its sale rests on
    k.cancel_ok = False
    again(m, k, 300)
    still = m.pos is not None and out(k, k.n0) == [] and k.order["status"] == "OPEN"
    k.cancel_ok = True
    again(m, k, 120)
    check("TC-STRK-0310c the fired stop order is gone from Kite's list while its sale still rests: the app remembers that sale, sends nothing beside it, and sells the 65 once when it is off",
          still and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None and not k.open_orders(), (still, out(k, k.n0), k.net, k.order, BELLS))

    m, k = rest()
    again(m, k, 15)
    m = brk_new(k)
    quiet(m.resume_from_db)
    early = again(m, k, 15)
    waits = m.pos is not None and out(k, k.n0) == [] and k.order["status"] == "OPEN"
    again(m, k, 300)
    check("TC-STRK-0311 the app is restarted while the sale rests: it waits again, then takes that order off and sells the 65 once",
          waits and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None and not k.open_orders(), (waits, early, out(k, k.n0), k.net, BELLS))

    m, k = rest()
    again(m, k, 10)
    k.set_px(X, 85.0)                                               # (the price comes back within the wait)
    again(m, k, 120, px=85.0)
    check("TC-STRK-0311b the price comes back while the app waits: the stop's own sale fills and is booked, nothing is sent", out(k, k.n0) == [] and k.net[X] == E
          and trade("BRK_V1") == ("CLOSED", 85.0) and len(BELLS) == 1, (out(k, k.n0), k.net, trade("BRK_V1"), BELLS))

    for b, ember, lots, hand in (("", 0, 1, 65), ("b", E, 1, 65), ("c", E, 3, 65)):
        m, k = rest(ember, lots, part=65 if lots == 3 else 0)
        again(m, k, 10)
        k.hand(X, hand, 46.8)                                       # the user reads the alert and sells in Kite himself
        again(m, k, 400)
        left = [("SELL", X, 65)] if lots == 3 else []
        check(f"TC-STRK-0312{b} the user sells 65 by hand while that sale rests{', Ember holds 130' if ember else ', alone in the option'}{', 65 of its 195 were sold by the stop' if lots == 3 else ''}: "
              f"the resting order is taken off, {'the app sells only the last 65' if left else 'the app sends nothing'}, no naked short",
              out(k, k.n0) == left and k.net[X] == ember and not k.open_orders() and m.pos is None, (out(k, k.n0), k.net, k.order, trade("BRK_V1"), BELLS))


def asks(m, k, n, quotes=True):
    """The real engine looks at the price every 2 seconds, n seconds long, at 11:00. -> for how many seconds the trade was still open"""
    e = object.__new__(BrkEngine)
    e.gm, e.core = m, BrkCore({})
    e._quote_many = lambda syms: {s: k.px[s] for s in syms} if quotes else {}
    now, t0 = datetime(2026, 12, 1, 11, 0, tzinfo=IST), k.clock.t
    while k.clock.t - t0 < n and m.pos is not None:
        quiet(e._tick_exits, now)
        k.clock.sleep(2)
    return k.clock.t - t0


def why():
    """The reason of the last exit in the book."""
    c = get_conn()
    return c.execute(on_book(c, "SELECT exit_reason FROM paper_trades WHERE strategy_name=? ORDER BY entry_time DESC LIMIT 1"), ("BRK_V1",)).fetchone()[0]


def t_brk_back():
    for b, ember in (("", E), ("b", 0)):
        bad = []
        for back in (1, 5, 7, 12, 20, 27):
            m, k = rest(ember)
            k.plan.append((k.clock.t + back, lambda: k.set_px(X, 87.0)))        # noqa: B023  (above the stop of 84: no price asks for an exit any more)
            took = asks(m, k, 1800)
            if not (took <= back + 12 and out(k, k.n0) == [] and k.net[X] == ember and not m.s1_open() and trade("BRK_V1") == ("CLOSED", 87.0) and why() == "SL"):
                bad.append((back, took, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))
        check(f"TC-STRK-0327{b} Breaker's stop has fired, its sale rests, and after 1 to 27 seconds the price is back above the stop, so that sale fills{' (Ember holds 130)' if ember else ''}: "
              "the engine keeps asking, and seconds later the trade is booked at that sale's price as a stop exit; nothing is sent, and the afternoon entry is free", not bad, bad)

    m, k = rest(lots=2, part=65, px=80.0)
    k.plan.append((k.clock.t + 5, lambda: k.set_px(X, 87.0)))
    k.order["price"] = 200.0                                        # (nobody takes the other 65 at this price either: that sale rests on)
    took = asks(m, k, 1800)
    check("TC-STRK-0328 the price is back above the stop, but 65 of its 130 stay unsold in the resting order: after about half a minute it is taken off and the other 65 are sold once, Ember's 130 stay",
          took <= 60 and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and not k.open_orders() and m.pos is None, (took, out(k, k.n0), k.net, k.order, BELLS))

    m, k = rest()
    asks(m, k, 2)
    k.set_px(X, 87.0)
    took = asks(m, k, 1800, quotes=False)
    check("TC-STRK-0329 after the first look no price can be read any more: the trade is still booked at the price of the stop's sale", took <= 20 and out(k, k.n0) == [] and k.net[X] == E
          and trade("BRK_V1") == ("CLOSED", 87.0), (took, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))

    m, k = brk()
    k.px[X] = 131.0                                                 # the other half of the same order: the target of 130 is reached, its sale rests, and the price falls back
    oid = k._new_order(X, "SELL", 65, 140.0, src="GTT", match=False)
    k.gtts[str(m.pos.gtt_id)].update(status="triggered", orders=[{"result": {"order_result": {"order_id": oid}}}])
    k.order, k.n0 = k.orders[-1], len(k.orders)
    k.plan.append((k.clock.t + 6, lambda: k.px.update({X: 120.0})))
    k.plan.append((k.clock.t + 7, lambda: (k.order.update(status="COMPLETE", filled_quantity=65, pending_quantity=0, average_price=130.0), k.net.update({X: E}))))
    took = asks(m, k, 1800)
    check("TC-STRK-0330 the same at the target: its sale fills while the price falls back below it: booked at that price, and as a target exit", took <= 20 and out(k, k.n0) == []
          and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 130.0) and why() == "TP", (took, out(k, k.n0), k.net, trade("BRK_V1"), m.pos and "open", BELLS))

    m, k = brk()
    k.no_cancel, k.dark, k.race = True, "soon", 83.9                # the stop fires while it is taken off, the cancel is not confirmed and Kite's list cannot be read
    k.px[X] = 84.0
    asks(m, k, 2)
    first, k.dark = m.pos is not None and out(k, k.n0) == [], None
    k.set_px(X, 87.0)
    took = asks(m, k, 1800)
    check("TC-STRK-0331 the stop order could not be read and has fired, and the price is back above the stop at the next look: the engine asks again, booked at the stop's price, nothing is sent",
          first and took <= 20 and out(k, k.n0) == [] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 83.9), (first, took, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))

    m, k = brk()
    m.pos.sl_px = 85.0                                              # (the app sees the price at the stop, the stop order at 84 has not fired yet)
    k.px[X] = 84.5
    real, k.get_gtt_status = k.get_gtt_status, lambda gid: None
    asks(m, k, 2)
    k.get_gtt_status = real
    k.set_px(X, 87.0)
    asks(m, k, 600)
    check("TC-STRK-0332 the stop order has NOT been touched (Kite did not answer) and the price is back above the stop: the trade goes on with its stop order, as before",
          m.pos is not None and out(k, k.n0) == [] and len(k.active_gtts()) == 1 and k.net[X] == E + 65, (out(k, k.n0), k.net, BELLS))


def two_at_once(k, *fns):
    """Each (after so many seconds, what) is a thread of its own. One runs at a time, and the other ones go on while it sleeps."""
    me, main, q, n, live = threading.local(), threading.Event(), [], [0], [len(fns)]

    def wait(s, ev):
        n[0] += 1
        heapq.heappush(q, (k.clock.t + s, n[0], ev))

    def sleep(s):
        me.ev.clear(), wait(float(s), me.ev), main.set()
        assert me.ev.wait(30)

    def run(ev, fn):
        me.ev = ev
        ev.wait(30)
        try:
            fn()
        finally:
            live[0] -= 1
            main.set()
    for at, fn in fns:
        ev = threading.Event()
        wait(at, ev)
        threading.Thread(target=run, args=(ev, fn), daemon=True).start()
    real, k.clock.sleep = k.clock.sleep, sleep
    try:
        while live[0]:
            t, _, ev = heapq.heappop(q)
            if t > k.clock.t:
                k.clock.t = t
                k.tick()
            main.clear(), ev.set()
            assert main.wait(30)
    finally:
        k.clock.sleep = real


def t_brk_two():
    for b, late, ember in (("", 1, E), ("b", 3, E), ("c", 1, 0)):
        bad = []
        for at in range(0, 46):
            m, k = rest(ember)
            k.px[X] = 46.0
            shown = k.get_open_positions_or_none

            def positions(k=k, shown=shown):                        # Kite shows a sale of the app `late` seconds after it
                new = sum(o["filled_quantity"] for o in k.orders[k.n0:] if o["src"] == "APP" and k.clock.t - o["sent"] < late)      # noqa: B023
                out_ = [p for p in shown() if p["tradingsymbol"] != X]
                return out_ + ([dict(tradingsymbol=X, quantity=k.net[X] + new, product="NRML")] if k.net[X] + new else [])
            sell = k.place_market_sell

            def sent(*a, k=k, sell=sell, **kw):
                n = len(k.orders)
                r = sell(*a, **kw)
                for o in k.orders[n:]:
                    o["sent"] = k.clock.t
                return r
            k.get_open_positions_or_none, k.place_market_sell = positions, sent
            e = object.__new__(BrkEngine)
            e.gm, e.core, e._quote_many = m, BrkCore({}), lambda syms, k=k: {s: k.px[s] for s in syms}
            now, t0 = datetime(2026, 12, 1, 11, 0, tzinfo=IST), k.clock.t

            def engine(m=m, k=k, e=e, t0=t0):
                while m.pos is not None and k.clock.t - t0 < 200:
                    e._tick_exits(now)                              # noqa: B023
                    k.clock.sleep(2)
            quiet(two_at_once, k, (0, engine), (at + .5, m.kill_all))
            if k.net[X] != ember or out(k, k.n0) != [("SELL", X, 65)] or m.pos is not None or k.open_orders():
                bad.append((at, k.net, out(k, k.n0), m.pos and "open"))
        check(f"TC-STRK-0333{b} Breaker's stop has fired and its sale rests; KILL is pressed in any of the 46 seconds in which the engine closes the trade{', Ember holds 130' if ember else ', alone in the option'}, "
              f"and Kite shows a sale {late} s late: its 65 are sold once, no naked short, and the trade is booked", not bad, (len(bad), bad[:3]))

    m, k = brk()                                                    # KILL while the engine's own exit is under way, and that exit fails
    real, n = k.place_market_sell, []

    def no(*a, **kw):
        n.append(1)
        if len(n) == 1:
            m.kill_all()
            k.set_px(X, 87.0)                                       # the price goes back: only KILL still wants out
            raise RuntimeError("Kite: too many requests")
        return real(*a, **kw)
    k.place_market_sell = no
    k.px[X] = 83.0
    took = asks(m, k, 600)
    check("TC-STRK-0334 KILL is pressed while the engine's own exit is under way, that exit is refused by Kite and the price goes back: the KILL is not forgotten, its 65 are sold once, Ember's 130 stay",
          took <= 20 and len(n) == 2 and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and m.pos is None and why() == "KILL", (took, len(n), out(k, k.n0), k.net, m.pos and "open", BELLS))


def t_brk_hand():
    m, k = brk()
    k.hand(X, 65, 90.0)
    quiet(m.close_trade, reason="EOD", ltp=95.0)
    check("TC-STRK-0045 Breaker's 65 were sold by hand in Kite, Ember holds 130: no second sale, Ember's 130 stay", out(k, k.n0) == [] and k.net[X] == E
          and m.pos is None, (out(k, k.n0), k.net))
    check("TC-STRK-0045b booked at the price of the sale by hand, and the user is told once", trade("BRK_V1") == ("CLOSED", 90.0)
          and by_hand_told("Breaker", 65, 65, 90.0), (trade("BRK_V1"), BELLS))

    m, k = brk()
    k.hand(X, 195, 90.0)
    quiet(m.close_trade, reason="EOD", ltp=95.0)
    check("TC-STRK-0046 the user closed the whole line (195) in Kite, Ember's book does not know it yet: nothing is sent, no naked short, booked at that price",
          out(k, k.n0) == [] and k.net[X] == 0 and trade("BRK_V1") == ("CLOSED", 90.0), (out(k, k.n0), k.net, trade("BRK_V1")))

    m, k = brk(lots=2)
    k.hand(X, 65, 90.0)
    quiet(m.close_trade, reason="EOD", ltp=95.0)
    check("TC-STRK-0047 65 of its 130 were sold by hand: only the other 65 are sold, booked at the average of both (95)",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 95.0), (out(k, k.n0), k.net, trade("BRK_V1")))

    m, k = brk(lots=2)
    k.hand(X, 65, 90.0)
    k.place_raises[X] = "RMS: blocked"
    quiet(m.close_trade, reason="EOD", ltp=95.0)
    still = m.pos is not None and k.net[X] == E + 65
    k.place_raises.clear()
    k.clock.sleep(61)
    quiet(m.close_trade, reason="EOD", ltp=95.0)
    check("TC-STRK-0048 … Kite refuses that sale: the trade stays open; the next try sells the same 65, the part by hand is counted once",
          still and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 95.0) and by_hand_told("Breaker", 65, 130, 90.0),
          (still, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))


def t_brk_same():
    m, k = brk()
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0049 nobody has touched anything: its own 65 are sold once, Ember's 130 stay, the user is told nothing more than before",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 100.0) and not BELLS and k.clock.slept <= 62,
          (out(k, k.n0), k.net, BELLS, k.clock.slept))

    for sold in ("by hand", "by the app, which was killed before it could book it"):
        m, k = brk()
        if sold == "by hand":
            k.hand(X, 65, 90.0)
        else:
            m.executor.place_market_sell(X, 65)
        k.n0 = len(k.orders)
        m = brk_new(k)
        quiet(m.resume_from_db)
        again = m.pos is not None and m.pos.mode == "LIVE"
        quiet(m.close_trade, reason="EOD", ltp=95.0)
        check(f"TC-STRK-0050{'' if sold == 'by hand' else 'b'} its 65 were sold {sold}; the app is restarted and closes the trade: nothing is sent, Ember's 130 stay, booked at that sale's price",
              again and out(k, k.n0) == [] and k.net[X] == E and trade("BRK_V1") == ("CLOSED", 90.0 if sold == "by hand" else 100.0),
              (again, out(k, k.n0), k.net, trade("BRK_V1"), BELLS))

    m, k = brk()
    k.net[X] -= 65                                                  # Kite shows 65 less, and no order says why
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0051 Kite shows fewer lots than both strategies hold and no order explains it: as before its own 65 are sold, and the user is told that the app cannot tell whose were missing",
          out(k, k.n0) == [("SELL", X, 65)] and m.pos is None and len(told("cannot tell whose")) == 1, (out(k, k.n0), BELLS))

    m, k = brk()
    k.net[X] = 0
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0052 Kite shows nothing of the option any more and no order explains it: nothing is sent (it would open a short)",
          out(k, k.n0) == [] and k.net[X] == 0 and m.pos is None, (out(k, k.n0), k.net))

    m, k = brk()
    k.net[X], k.mis[X] = 0, 65
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0052b … also when the user holds an intraday trade in it: that one is not touched", out(k, k.n0) == [] and m.pos is None, (out(k, k.n0), BELLS))

    m, k = brk()
    k.net[X] = -65
    quiet(m.close_trade, reason="EOD")
    check("TC-STRK-0053 the account is short of the option already: nothing is sold on top of it", out(k, k.n0) == [] and k.net[X] == -65, (out(k, k.n0), k.net))


# ── Outrider ───────────────────────────────────────────────────────────────
ORB_CFG = {"trade_execution_mode": "LIVE", "lot_size": 65, "orb_minutes": 15, "timeframe_minutes": 5, "trigger_source": "high", "breakout_buffer_pts": 0,
           "direction": "BOTH", "both_side_policy": "pessimistic", "spot_sl_mode": "points", "sl_dist_mode": "pct", "sl_points": 9.17, "spot_sl_trigger": "close",
           "target_mode": "pct", "target_value": 50, "entry_block_time": "12:00", "eod_square_off": "13:00", "max_trades_per_day": 2, "max_trades_per_side": 1,
           "premium_min": 50, "premium_max": 200}


def orb_new(k, lots=1):
    m = O.OrbManager(A.facade(k, "ORB_V1"), cfg_fn=lambda: dict(ORB_CFG, lots=lots), notifier=types.SimpleNamespace(
        notify_trade_entry=lambda p: None, notify_manual_exit=lambda p: None))
    m.day = OrbLiveDay(day_start_epoch=int(k.clock.t) // 86400 * 86400, cfg=dict(ORB_CFG, lots=lots))
    return m


def orb(ember=E, lots=1):
    wipe()
    k = begin(Kite({X: 100.0}, datetime.now().timestamp()))
    O.time = k.clock
    if ember:
        other(k, X, ember)
    m = orb_new(k, lots)
    m.day.pending_side = "CE"
    assert quiet(m.open_trade, symbol=X, token=1, side="CE", ltp=100.0, entry_spot=25500.0, sig_ts=int(k.clock.t) - 60), BELLS
    k.clock.sleep(60)
    k.n0 = len(k.orders)
    k.reads.clear()
    return m, k


def t_orb():
    for n, lots, sent, px, what in (
            (65, 1, [], 90.0, "TC-STRK-0054 Outrider's 65 were sold by hand in Kite: no second sale, booked at that price"),
            (195, 1, [], 90.0, "TC-STRK-0055 the user closed the whole line (195): nothing is sent, no naked short, booked at that price"),
            (65, 2, [("SELL", X, 65)], 95.0, "TC-STRK-0056 65 of its 130 were sold by hand: only the other 65 are sold, booked at the average"),
            (0, 1, [("SELL", X, 65)], 100.0, "TC-STRK-0057 nobody has touched anything: its own 65 are sold once, as before")):
        m, k = orb(lots=lots)
        if n:
            k.hand(X, n, 90.0)
        quiet(m.close_trade, reason="EOD", ltp=97.0)
        check(what + ", Ember's 130 stay", out(k, k.n0) == sent and k.net[X] == (0 if n == 195 else E) and trade("ORB_V1") == ("CLOSED", px) and m.pos is None
              and (by_hand_told("Outrider", min(n, 65), 65 * lots, 90.0) if n else not BELLS), (out(k, k.n0), k.net, trade("ORB_V1"), BELLS))

    for sold in ("by hand", "by the app, which was killed before it could book it"):
        m, k = orb()
        k.hand(X, 65, 90.0) if sold == "by hand" else m.executor.place_market_sell(X, 65)
        k.n0 = len(k.orders)
        m = orb_new(k)
        quiet(m.resume_from_db)
        m.adopt_resumed_position()
        again = m.pos is not None and m.pos.mode == "LIVE"
        quiet(m.close_trade, reason="EOD", ltp=97.0)
        check(f"TC-STRK-0058{'' if sold == 'by hand' else 'b'} its 65 were sold {sold}; the app is restarted and closes the trade: nothing is sent, Ember's 130 stay, booked at that sale's price",
              again and out(k, k.n0) == [] and k.net[X] == E and trade("ORB_V1") == ("CLOSED", 90.0 if sold == "by hand" else 100.0),
              (again, out(k, k.n0), k.net, trade("ORB_V1"), BELLS))

    m, k = orb()
    k.net[X] -= 65
    quiet(m.close_trade, reason="EOD", ltp=97.0)
    check("TC-STRK-0059 65 are missing in Kite and no order explains it: as before its own 65 are sold, and the user is told",
          out(k, k.n0) == [("SELL", X, 65)] and len(told("cannot tell whose")) == 1, (out(k, k.n0), BELLS))

    m, k = orb()
    k.net[X], k.mis[X] = 0, 65
    quiet(m.close_trade, reason="EOD", ltp=97.0)
    check("TC-STRK-0059b Kite shows none of the lots, only an intraday trade of the user: nothing is sent", out(k, k.n0) == [] and m.pos is None, (out(k, k.n0), BELLS))

    m, k = orb(lots=2)
    k.net[X] = 65
    quiet(m.close_trade, reason="EOD", ltp=97.0)
    check("TC-STRK-0060 Kite shows only 65, both hold 130 each, and no order explains it: not more than those 65 are sold, so no naked short",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == 0 and m.pos is None, (out(k, k.n0), k.net, BELLS))


# ── Velvet ─────────────────────────────────────────────────────────────────
DAY = datetime(2026, 11, 13, 13, 0, tzinfo=IST).timestamp()


def fleet():
    k = Kite(F.prices(), DAY)
    f = A.fleet(k)
    begin(k)
    for m, sid in ((f.vet, "VET_V1"), (f.ts, "TSG_V1")):
        BT.LEDGER.register(sid, m._ledger_view)
        m._sleep, m._clock = k.clock.sleep, k.clock
    f.now = datetime.fromtimestamp(DAY, IST)
    return f, k


def vet(theirs=((W, E),), enter=True):
    """Velvet is short 130 of S and long 130 of W."""
    f, k = fleet()
    for sym, q in theirs:
        other(k, sym, q, "EMC_V1" if q > 0 else "TMA_V2")
    if enter:
        quiet(f.vet_enter, int(DAY))
        assert f.vet.pos and k.net[S] == -130 + sum(q for s, q in theirs if s == S), (k.net, f.crit)
        k.clock.sleep(60)
        f.crit.clear()
    k.n0 = len(k.orders)
    k.reads.clear()
    return f, k


def vet_book(f):
    with contextlib.closing(sqlite3.connect(f.vet_db)) as c:
        return dict((r[0], (r[1], r[2])) for r in c.execute("SELECT leg_role, exit_price, exit_order_id FROM vet_trades WHERE exit_ts IS NOT NULL").fetchall())


def leave(f, k):
    quiet(f.vet_exit, int(k.clock.t))


def retry(f, k, s=60):
    k.clock.sleep(s)
    quiet(f.vet.retry_exit, int(k.clock.t))


def t_vet_hand():
    f, k = vet()
    k.hand(W, 130, 4.0)
    leave(f, k)
    check("TC-STRK-0061 Velvet's wing was sold by hand in Kite, Ember holds 130 of it: the short is bought back, the wing is not sold again, Ember's 130 stay",
          out(k, k.n0) == [("BUY", S, 130)] and k.net == {S: 0, W: E} and f.vet.pos is None, (out(k, k.n0), k.net, f.crit))
    check("TC-STRK-0061b the wing is booked at the price of the sale by hand, and the user is told once", vet_book(f).get("WING", (0,))[0] == 4.0
          and by_hand_told("Velvet", 130, 130, 4.0), (vet_book(f), BELLS))

    f, k = vet(theirs=((S, -130),))
    k.hand(S, 130, 190.0, "BUY")
    leave(f, k)
    check("TC-STRK-0062 Velvet's short was bought back by hand, Timberwolf is short of the same option: no second buy, Timberwolf's short stays, booked at that price",
          out(k, k.n0) == [("SELL", W, 130)] and k.net == {S: -130, W: 0} and vet_book(f).get("MAIN", (0,))[0] == 190.0, (out(k, k.n0), k.net, vet_book(f), BELLS))

    f, k = vet()
    k.hand(W, 260, 4.0)
    leave(f, k)
    check("TC-STRK-0063 the user closed the whole line of the wing (260): nothing is sold there, no naked short, booked at that price",
          out(k, k.n0, W) == [] and k.net == {S: 0, W: 0} and vet_book(f).get("WING", (0,))[0] == 4.0, (out(k, k.n0), k.net, vet_book(f)))

    f, k = vet()
    k.hand(W, 65, 4.0)
    leave(f, k)
    check("TC-STRK-0064 half of the wing was sold by hand: only the other half is sold, booked at the average (4.3)",
          out(k, k.n0, W) == [("SELL", W, 65)] and k.net == {S: 0, W: E} and abs(vet_book(f)["WING"][0] - 4.3) < 1e-6, (out(k, k.n0), k.net, vet_book(f)))

    f, k = vet(theirs=((S, -130), (W, E)))
    leave(f, k)
    check("TC-STRK-0065 nobody has touched anything, both legs are shared: order for order as before, nothing is told, no waiting",
          out(k, k.n0) == [("BUY", S, 130), ("SELL", W, 130)] and k.net == {S: -130, W: E} and not BELLS and not f.crit and k.clock.slept <= 62,
          (out(k, k.n0), k.net, BELLS, f.crit, k.clock.slept))


def t_vet_again():
    f, k = vet()
    k.hand(W, 65, 4.0)
    k.reject[W] = "RMS: blocked"
    leave(f, k)
    still = f.vet.pos is not None and not vet_book(f)
    k.reject.clear()
    retry(f, k)
    sold = [o["quantity"] for o in k.orders[k.n0:] if o["src"] == "APP" and o["tradingsymbol"] == W]
    check("TC-STRK-0066 half of the wing was sold by hand and Kite refuses the other half: nothing is booked; the next minute sells that half, the part by hand is counted once",
          still and sold == [65, 65] and k.net == {S: 0, W: E} and abs(vet_book(f)["WING"][0] - 4.3) < 1e-6 and by_hand_told("Velvet", 65, 130, 4.0),
          (still, sold, k.net, vet_book(f), BELLS))

    f, k = vet()
    k.hand(W, 65, 4.0)
    repo, f.vet.repo.close_leg = f.vet.repo.close_leg, lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt())
    with contextlib.suppress(KeyboardInterrupt):                    # the app is killed: its orders are filled, nothing is booked yet
        leave(f, k)
    first = out(k, k.n0)
    BT._INTENTS.clear(), BT._FLAT_SEEN.clear()
    v = f.vet
    BT.LEDGER.unregister("VET_V1")
    f.vet = VetManager(v.cfg, repo=VetRepo(f.vet_db), chain_fn=v.chain_fn, quote_fn=v.quote_fn, executor=A.facade(k, "VET_V1"), mode="LIVE")
    f.vet._sleep, f.vet._clock, f.vet._page, f.vet.notify_activity = k.clock.sleep, k.clock, v._page, False
    quiet(f.vet.resume_from_db)
    again, k.n0 = f.vet.pos is not None, len(k.orders)
    k.clock.sleep(90)
    leave(f, k)
    for _ in range(4):
        retry(f, k)
    check("TC-STRK-0067 half by hand, the other half by the app, which is killed before it books: after the restart nothing is sent again, booked at the average, Ember's 130 stay",
          first == [("BUY", S, 130), ("SELL", W, 65)] and again and out(k, k.n0) == [] and k.net == {S: 0, W: E} and f.vet.pos is None
          and abs(vet_book(f)["WING"][0] - 4.3) < 1e-6, (first, again, out(k, k.n0), k.net, vet_book(f), f.crit, BELLS))


def t_vet_unclear():
    f, k = vet()
    k.net[W] = 0
    leave(f, k)
    first = f.vet.pos is not None and out(k, k.n0, W) == [] and any(W in c and "no order" in c for c in f.crit)
    for _ in range(3):
        retry(f, k)
    check("TC-STRK-0068 Kite shows nothing of the wing and no order explains it: nothing is sent (it would open a short), the user is told, and after two minutes it is booked as closed",
          first and out(k, k.n0, W) == [] and k.net[W] == 0 and f.vet.pos is None, (first, out(k, k.n0), k.net, f.crit))

    f, k = vet()
    k.net[W] -= 130
    leave(f, k)
    check("TC-STRK-0069 130 of the wing are missing and no order explains it: as before its own 130 are sold, and the user is told that the app cannot tell whose were missing",
          out(k, k.n0, W) == [("SELL", W, 130)] and len(told("cannot tell whose")) == 1 and f.vet.pos is None, (out(k, k.n0), BELLS))

    f, k = vet()
    legs = HOLD[-1]()
    k._new_order(W, "SELL", 130, 1.0)                               # Ember's own sale is filled; its book is a moment behind
    BT.note_order_owner(k.orders[-1]["order_id"], "EMC_V1", False), BT.claim_orders([k.orders[-1]["order_id"]])
    k.n0 = len(k.orders)
    leave(f, k)
    check("TC-STRK-0070 Ember sells its own 130 in the same moment and its book is behind: Velvet sells its own 130 at once, without waiting, and nobody is told anything",
          legs == {W: E} and out(k, k.n0, W) == [("SELL", W, 130)] and k.net[W] == 0 and not BELLS and k.clock.slept <= 62, (out(k, k.n0), k.net, BELLS, k.clock.slept))

    f, k = vet()
    legs = other(k, W, 130, "TMA_V2")
    k.hand(W, 130, 4.0)
    k.clock.sleep(5)
    k._new_order(W, "SELL", 130, 1.0)
    BT.note_order_owner(k.orders[-1]["order_id"], "TMA_V2", False), BT.claim_orders([k.orders[-1]["order_id"]])
    k.n0 = len(k.orders)
    k.plan.append((k.clock.t + 5, legs.clear))                      # Timberwolf books its sale five seconds later
    leave(f, k)
    check("TC-STRK-0071 Velvet's wing was sold by hand, Ember holds 130, and Timberwolf sells its own 130 in the moment of Velvet's exit: the app waits a few seconds for "
          "Timberwolf's book, sends nothing and books the price of the sale by hand, Ember's 130 stay",
          out(k, k.n0, W) == [] and k.net[W] == E and f.vet.pos is None and vet_book(f)["WING"][0] == 4.0, (out(k, k.n0), k.net, BELLS, f.crit, vet_book(f)))


    f, k = vet()
    k.net[W] += 130                                                 # the user has 130 of his own in this option, and sells them and 130 more with one order
    k.hand(W, 260, 4.0)
    leave(f, k)
    check("TC-STRK-0071b one sale by hand for more than Velvet's lots (the user has some of his own), and the account still has 130: the app cannot tell whose they are. Velvet's own 130 "
          "are sold as before, because nobody else would sell them, and the user is told", out(k, k.n0, W) == [("SELL", W, 130)] and f.vet.pos is None
          and vet_book(f)["WING"][0] == k.px[W] and len(told("cannot tell whose")) == 1, (out(k, k.n0), k.net, BELLS, vet_book(f)))


def t_vet_unwind():
    for hand in (0, 130, 65):
        f, k = vet(enter=False)
        k.fail_symbol = None
        real = k.place_sell_entry

        def refused(symbol, token, qty):                            # Kite refuses the short; the user has sold (some of) the wing by then
            k.clock.sleep(5)
            if hand:
                k.hand(W, hand, 4.0)
            raise RuntimeError("InputException: insufficient funds")
        k.place_sell_entry = refused
        quiet(f.vet_enter, int(DAY))
        k.place_sell_entry = real
        rest = [("SELL", W, 130 - hand)] if hand < 130 else []
        check(f"TC-STRK-0072{ {0: '', 130: 'b', 65: 'c'}[hand] } Velvet's short is refused after its wing was bought, {f'{hand} of the wing were sold by hand' if hand else 'nobody has touched the wing'}: "
              f"the app sells back {130 - hand}, Ember's 130 stay, no alarm", out(k, k.n0) == [("BUY", W, 130)] + rest and k.net.get(W) == E and f.vet.pos is None
              and not [c for c in f.crit if "unwind" in c], (out(k, k.n0), k.net, f.crit))


# ── Tigris, Tigris 2 ───────────────────────────────────────────────────────
def tsg(theirs=((W, E),)):
    """Tigris is short 130 of IC_CE and a put, long 130 of W and a put."""
    f, k = fleet()
    for sym, q in theirs:
        other(k, sym, q, "EMC_V1" if q > 0 else "IC_V2")
    assert quiet(f.ts_enter), f.crit
    k.clock.sleep(60)
    f.crit.clear(), f.closes.clear()
    k.n0 = len(k.orders)
    k.reads.clear()
    return f, k


def leg_of(m, sym):
    return next(l for l in m._core.legs.values() if l.symbol == sym)


def minute(m, k, s=60):
    k.clock.sleep(s)
    with m._lock:
        quiet(m._drain_exits)


def t_tsg():
    f, k = tsg()
    k.hand(W, 130, 4.0)
    quiet(f.ts.square_off_all, "EOD")
    check("TC-STRK-0073 Tigris's wing was sold by hand in Kite, Ember holds 130 of it: the wing is not sold again, Ember's 130 stay, booked at that price",
          out(k, k.n0, W) == [] and k.net[W] == E and leg_of(f.ts, W).exit_price == 4.0 and f.ts._core.state == F.D_CLOSED and by_hand_told("Tigris", 130, 130, 4.0),
          (out(k, k.n0), k.net, leg_of(f.ts, W), BELLS))

    f, k = tsg(theirs=((IC_CE, -195),))
    k.hand(IC_CE, 130, 90.0, "BUY")
    quiet(f.ts.square_off_all, "EOD")
    check("TC-STRK-0074 Tigris's short was bought back by hand, Icarus is short of the same option: no second buy, Icarus's short stays, booked at that price",
          out(k, k.n0, IC_CE) == [] and k.net[IC_CE] == -195 and leg_of(f.ts, IC_CE).exit_price == 90.0 and f.ts._core.state == F.D_CLOSED,
          (out(k, k.n0), k.net, leg_of(f.ts, IC_CE), f.crit))

    f, k = tsg()
    k.hand(W, 260, 4.0)
    quiet(f.ts.square_off_all, "EOD")
    check("TC-STRK-0075 the user closed the whole line of the wing: nothing is sold there, no naked short", out(k, k.n0, W) == [] and k.net[W] == 0
          and leg_of(f.ts, W).exit_price == 4.0 and f.ts._core.state == F.D_CLOSED, (out(k, k.n0), k.net, leg_of(f.ts, W)))

    f, k = tsg(theirs=((W, E), (IC_CE, -195)))
    quiet(f.ts.square_off_all, "EOD")
    check("TC-STRK-0076 nobody has touched anything: each leg is closed once with its own quantity, as before, nothing is told, no waiting",
          sorted(out(k, k.n0)) == sorted([("BUY", IC_CE, 130), ("BUY", F.S_IC_PE, 130), ("SELL", W, 130), ("SELL", F.W_TS_PE, 130)])
          and k.net[W] == E and k.net[IC_CE] == -195 and not BELLS and not f.crit and k.clock.slept <= 62, (out(k, k.n0), k.net, BELLS, k.clock.slept))

    f, k = tsg()
    k.hand(W, 65, 4.0)
    k.reject[W] = "RMS: blocked"
    quiet(f.ts.square_off_all, "EOD")
    still, sent = leg_of(f.ts, W).state == F.L_OPEN, len(out(k, k.n0, W))
    BT._INTENTS.clear()
    BT.LEDGER.unregister("TSG_V1")
    m = TS.TsgManager(executor=f.ts.executor, quote_fn=f.ts.quote_fn) if hasattr(f.ts, "quote_fn") else TS.TsgManager(
        executor=f.ts.executor, quote_fn=lambda syms: {s: k.px[s] for s in syms if s in k.px})
    m._sleep, m._clock = k.clock.sleep, k.clock
    k.reject.clear()
    for _ in range(3):
        minute(m, k)
    ok = [o["quantity"] for o in k.orders[k.n0:] if o["src"] == "APP" and o["tradingsymbol"] == W and o["status"] == "COMPLETE"]
    check("TC-STRK-0077 half of the wing was sold by hand, Kite refuses the other half, and the app is restarted: that half is sold once, the part by hand is counted once (average 4.3)",
          still and sent == 1 and ok == [65] and k.net[W] == E and abs(leg_of(m, W).exit_price - 4.3) < 1e-6 and len(told("in Kite, not by the app")) == 1,
          (still, sent, ok, k.net, leg_of(m, W), BELLS, f.crit))

    f, k = tsg()
    k.hand(W, 65, 4.0)
    k.reject[W] = "RMS: blocked"
    quiet(f.ts.square_off_all, "EOD")
    k.clock.sleep(20)
    k.reject.clear()
    k.hand(W, 65, 3.0)                                              # the user sells the other half as well
    minute(f.ts, k)
    check("TC-STRK-0077b … and the user sells the other half by hand too, at another price: nothing more is sent, each sale is counted once (average 3.5)",
          len(out(k, k.n0, W)) == 1 and k.net[W] == E and leg_of(f.ts, W).exit_price == 3.5, ([o for o in k.orders[k.n0:] if o['tradingsymbol'] == W], leg_of(f.ts, W), BELLS))

    f, k = tsg()
    k.net[W] = 0
    quiet(f.ts.square_off_all, "EOD")
    first = leg_of(f.ts, W).state == F.L_OPEN and any(W in c for c in f.crit)
    for _ in range(3):
        minute(f.ts, k)
    check("TC-STRK-0078 Kite shows nothing of the wing and no order explains it: nothing is sent, the user is told, and after two minutes it is booked as closed",
          first and out(k, k.n0, W) == [] and k.net[W] == 0 and f.ts._core.state == F.D_CLOSED, (first, out(k, k.n0), k.net, f.crit))

    f, k = tsg()
    k.net[W] -= 65
    quiet(f.ts.square_off_all, "EOD")
    check("TC-STRK-0079 65 of the wing are missing and no order explains it: as before its own 130 are sold, and the user is told",
          out(k, k.n0, W) == [("SELL", W, 130)] and len(told("cannot tell whose")) == 1 and f.ts._core.state == F.D_CLOSED, (out(k, k.n0), BELLS))

    f, k = tsg()
    k.net[W] = 65
    quiet(f.ts.square_off_all, "EOD")
    first = out(k, k.n0, W) == [("SELL", W, 65)] and leg_of(f.ts, W).state == F.L_OPEN
    for _ in range(3):
        minute(f.ts, k)
    check("TC-STRK-0080 Kite shows only 65 of the wing, both strategies hold 130: not more than those 65 are sold; nothing is left then, and when that stays so for two minutes it is booked",
          first and out(k, k.n0, W) == [("SELL", W, 65)] and k.net[W] == 0 and f.ts._core.state == F.D_CLOSED, (first, out(k, k.n0), k.net, f.crit))


NOON = {"noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120, "noon_stop_pct": 40, "noon_be_pct": 50, "noon_check": "13:30",
        "noon_min_mtm_per_lot": 2000, "wing_max_away": 3.5, "adj_sl_expiry_only": True}


def noon(theirs=E):
    """Tigris 2 has made its noon buy: 65 of a put; Ember holds 130 of it."""
    k = Kite(dict(H.PX), datetime(2026, 12, 16, 9, 20, tzinfo=IST).timestamp())
    begin(k)
    A.CLOCK[0] = datetime(2026, 12, 16, 9, 20, tzinfo=IST)
    spot = [24000.0]
    m, _, d = quiet(H.setup, kite=k, cfg_over=NOON)
    BT.INTENT_DIR, BT.INTENT_CLOCK = d, k.clock
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
    m.executor = A.facade(k, "TSG_V2")
    listen()
    m.attach_spot_fn(lambda: spot[0])
    ch = H.chain()
    quiet(m.enter_day, ("2026-12-16", ch[1], ch[2]), mode="LIVE")
    spot[0] = 23900.0
    k.clock.t = datetime(2026, 12, 16, 12, 0, tzinfo=IST).timestamp()
    quiet(H.minute, m, 12, 0)
    n = m._core.legs.get("NOON")
    assert n is not None and n.state == H.L_OPEN, (sorted(m._core.legs), BELLS)
    other(k, n.symbol, theirs)
    k.clock.sleep(60)
    BELLS.clear()
    k.n0 = len(k.orders)
    return m, k, n, spot


def noon_exit(m, k, n):
    with m._lock:
        quiet(m._execute_exits, ["NOON"], "NOON_SL")


def t_noon():
    m, k, n, _ = noon()
    P, px = n.symbol, k.px[n.symbol]
    k.hand(P, 65, px - 2)
    noon_exit(m, k, n)
    check("TC-STRK-0081 Tigris 2's noon buy was sold by hand in Kite, Ember holds 130 of it: no second sale, Ember's 130 stay, booked at that price",
          out(k, k.n0) == [] and k.net[P] == E and n.state == H.L_CLOSED and n.exit_price == px - 2 and by_hand_told("Tigris 2", 65, 65, px - 2), (out(k, k.n0), k.net[P], n, BELLS))

    m, k, n, _ = noon()
    k.hand(P, 195, px - 2)
    noon_exit(m, k, n)
    check("TC-STRK-0082 the user closed the whole line (195): nothing is sent, no naked short", out(k, k.n0) == [] and k.net[P] == 0 and n.state == H.L_CLOSED
          and n.exit_price == px - 2, (out(k, k.n0), k.net[P], n))

    m, k, n, _ = noon()
    noon_exit(m, k, n)
    check("TC-STRK-0083 nobody has touched anything: its own 65 are sold once, as before", out(k, k.n0) == [("SELL", P, 65)] and k.net[P] == E and n.exit_price == px
          and not BELLS, (out(k, k.n0), k.net[P], n, BELLS))

    m, k, n, _ = noon()
    k.hand(P, 65, px - 2)
    real, m._book_exit = m._book_exit, lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt())
    with contextlib.suppress(KeyboardInterrupt):                    # the app is killed after the count, before it books
        noon_exit(m, k, n)
    BT._INTENTS.clear()
    BT.LEDGER.unregister("TSG_V2")
    m2 = TS2.TsgV2Manager(executor=m.executor, quote_fn=lambda syms: {s: k.px[s] for s in syms if s in k.px})
    m2._sleep, m2._clock = k.clock.sleep, k.clock
    n2 = m2._core.legs["NOON"]
    was = n2.state
    if "NOON" in m2._pending_exits:
        minute(m2, k)
    else:
        noon_exit(m2, k, n2)
    check("TC-STRK-0084 … and the app is killed after it has counted that, before it has booked it: after the restart nothing is sent, booked once at that price",
          was == H.L_OPEN and out(k, k.n0) == [] and k.net[P] == E and n2.state == H.L_CLOSED and n2.exit_price == px - 2, (was, out(k, k.n0), k.net[P], n2))

    m, k, n, _ = noon()
    k.net[P] = 0
    noon_exit(m, k, n)
    first = n.state == H.L_OPEN
    for _ in range(3):
        minute(m, k)
    check("TC-STRK-0085 Kite shows nothing of it and no order explains it: nothing is sent, and after two minutes it is booked as closed",
          first and out(k, k.n0) == [] and k.net[P] == 0 and n.state == H.L_CLOSED, (first, out(k, k.n0), k.net[P], n))


# ── Scenic, Scribe ─────────────────────────────────────────────────────────
BOOK = [0]


def scalp(sid, lots=1, ember=E):
    """Bought at 100, its stop order at 80."""
    isolate()
    RN.run_migrations(get_conn())
    BOOK[0] += 1
    k = begin(Kite({X: 100.0, OTHER: 100.0}, datetime(2026, 12, 28, 11, 0, tzinfo=IST).timestamp()))
    MH._now_ist = lambda: datetime.fromtimestamp(k.clock.t, IST)
    M3.time = M5.time = k.clock
    if ember:
        other(k, X, ember)
    v3, tid, qty = sid == "SCALP_V3", f"T{BOOK[0]}", 65 * lots
    for r in (R3, R5):
        r._ensure_schema()
    ex = A.facade(k, sid)
    m = (M3.ScalpV3Manager if v3 else M5.ScalpV5Manager)(ex)
    oid = ex.place_buy(X, 1, qty)[0]
    if v3:
        R3.insert_v3_trade(v3_trade_id=tid, paper=False, signal_symbol=OTHER, signal_token=2, signal_side="PE", signal_entry_price=100.0, signal_sl=120.0, signal_tp=80.0,
                           signal_candle_ts=1, hedge_symbol=X, hedge_token=1, hedge_side="CE", hedge_qty=qty, hedge_entry_price=101.0, hedge_sl=81.0, hedge_order_id=oid)
    else:
        R5.insert_v5_trade(v5_trade_id=tid, paper=False, symbol=X, token=1, side="CE", qty=qty, entry_price=101.0, sl_price=80.0, tp_price=130.0, entry_candle_ts=1, order_id=oid)
    for t, c in (("scalp_v3_trades", "v3_trade_id"), ("scalpv5_trades", "v5_trade_id")):
        get_conn().execute(f"UPDATE {t} SET entry_time=? WHERE {c}=?", (int(k.clock.t), tid))
    get_conn().commit()
    quiet(m._on_hedge_filled, tid, X, 100.0, qty, 20.0) if v3 else quiet(m._on_filled, tid, X, 100.0, qty, 80.0, 130.0)
    k.clock.sleep(60)
    listen()
    k.n0 = len(k.orders)

    def close():
        quiet(m.close_hedge_trade, v3_trade_id=tid, exit_reason="SIG_TP") if v3 else quiet(m.close_trade, v5_trade_id=tid, exit_reason="TP")

    def row():
        r = (R3.get_v3_trade_by_id if v3 else R5.get_v5_trade_by_id)(tid)
        return r["state"], r["exit_price"]
    return k, close, row


def t_scalp():
    for sid, name in (("SCALP_V3", "Scenic"), ("SCALP_V5", "Scribe")):
        b = "" if name == "Scenic" else "b"
        k, close, row = scalp(sid)
        k.hand(X, 65, 90.0)
        close()
        check(f"TC-STRK-0086{b} {name}'s 65 were sold by hand in Kite, Ember holds 130: already the first try sends nothing, Ember's 130 stay, booked at that price, told once",
              out(k, k.n0) == [] and k.net[X] == E and row() == ("CLOSED", 90.0) and by_hand_told(name, 65, 65, 90.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid)
        k.hand(X, 195, 90.0)
        close()
        check(f"TC-STRK-0087{b} {name}: the user closed the whole line (195): nothing is sent, no naked short, booked at that price",
              out(k, k.n0) == [] and k.net[X] == 0 and row() == ("CLOSED", 90.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid, lots=2)
        k.hand(X, 65, 90.0)
        close()
        check(f"TC-STRK-0088{b} {name}: 65 of its 130 were sold by hand: only the other 65 are sold, booked at the average",
              out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and row() == ("CLOSED", 95.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid)
        close()
        check(f"TC-STRK-0089{b} {name}: nobody has touched anything: its own 65 are sold once, as before", out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E
              and row() == ("CLOSED", 100.0) and not BELLS, (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid)
        oid = k._new_order(X, "SELL", 65, 90.0, src="GTT")
        g = k.place_gtt_oco(X, 65, 60.0, None)
        k.gtts[str(g)].update(status="triggered", orders=[{"result": {"order_result": {"order_id": oid}}}])
        close()
        check(f"TC-STRK-0090{b} {name}: a stop order of Ember has sold 65 of Ember's, its book is behind: that is not {name}'s exit, its own 65 are sold",
              out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E - 65 and row() == ("CLOSED", 100.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid)
        k.hand(X, 65, 90.0)
        k.late[X] = 65                                              # the positions do not show that sale yet
        k.plan.append((k.clock.t + 1, k.late.clear))
        close()
        check(f"TC-STRK-0091{b} {name}: it was sold by hand a moment ago and Kite's positions are a second behind: nothing is sent, booked at that price",
              out(k, k.n0) == [] and k.net[X] == E and row() == ("CLOSED", 90.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid)
        k.race = 79.0
        k.set_px(X, 81.0)
        close()
        check(f"TC-STRK-0092{b} {name}: its stop order fires while it is taken off: no sale, Ember's 130 stay, booked at the stop's price (as before)",
              out(k, k.n0) == [] and k.net[X] == E and row() == ("CLOSED", 79.0), (out(k, k.n0), k.net[X], row(), BELLS))

        k, close, row = scalp(sid, lots=2)
        k.hand(X, 65, 90.0)
        k.reject[X] = "Order price is outside the allowed range"
        close()
        first = row()[0]
        k.reject.clear()
        for _ in range(4):
            if SPAWNED and row()[0] == "OPEN":
                quiet(SPAWNED.pop(0))
        sold = [o["quantity"] for o in k.orders[k.n0:] if o["src"] == "APP" and o["status"] == "COMPLETE"]
        check(f"TC-STRK-0093{b} {name}: half by hand, Kite refuses the other half: the trade stays open; the next try sells that half once, booked at the average",
              first == "OPEN" and sold == [65] and k.net[X] == E and row() == ("CLOSED", 95.0), (first, sold, k.net[X], row(), BELLS))


# ── both strategies exit in the same minute, after a sale by hand ──────────
def together(first, hand, at, late=0):
    """Velvet and Tigris both hold 130 of W, the user has sold `hand` of them. Both exit; the second one does all of its exit at the
    at-th question of the first to Kite. → None: the first asks less often than that; else (lowest net of W, net of W at the end, lots the
    app sold, both booked?, their prices, the question it was)"""
    f, k = fleet()
    quiet(f.vet_enter, int(DAY)), k.clock.sleep(60)
    assert quiet(f.ts_enter) and k.net[W] == 260, (k.net, f.crit)
    k.clock.sleep(200)
    if hand:
        k.hand(W, hand, 4.0), k.clock.sleep(30)
    f.crit.clear(), BELLS.clear()
    k.n0, n, low = len(k.orders), [], []
    go = [lambda: leave(f, k), lambda: quiet(f.ts.square_off_all, "EOD")]
    if first == "Tigris":
        go.reverse()

    def wrap(name):
        real = getattr(k, name)

        def asked(*a, **kw):
            n.append(name)
            if len(n) == at:
                go[1]()
                if late:                                            # (Kite shows the second one's sale a little later)
                    k.late[W] = -k.net[W] + 130
                    k.plan.append((k.clock.t + late, k.late.clear))
            low.append(k.net[W])
            return real(*a, **kw)
        setattr(k, name, asked)
    for name in ("get_open_positions_or_none", "get_orders", "get_gtts_or_none", "place_market_sell", "place_buy_exit", "get_order_fill"):
        wrap(name)
    go[0]()
    if len(n) < at:
        return None
    for _ in range(5):
        if f.vet.pos:
            retry(f, k)
        if f.ts._core.state != F.D_CLOSED:
            minute(f.ts, k)
    sold = sum(o["filled_quantity"] for o in k.orders[k.n0:] if o["src"] == "APP" and o["tradingsymbol"] == W)
    low.append(k.net[W])
    px = vet_book(f).get("WING", (0,))[0], leg_of(f.ts, W).exit_price
    return min(low), k.net[W], sold, f.vet.pos is None and f.ts._core.state == F.D_CLOSED, px, n[at - 1]


def t_together():
    for b, hand, late, say in (("", 260, 0, "the user closed the whole line (260): neither sends a sale, no naked short, both are booked at that price"),
                               ("b", 195, 0, "195 of the 260 were sold by hand: the app sells the 65 that are left and not one more, both are booked"),
                               ("c", 0, 0, "nobody has touched anything: each sells its own 130 once"),
                               ("d", 0, 2, "nobody has touched anything, and Kite shows the other's sale two seconds later: each sells its own 130 once")):
        bad, points = [], 0
        for first in ("Velvet", "Tigris"):
            for at in range(1, 60):
                r = together(first, hand, at, late)
                if r is None:
                    break
                if hand == 195 and r[5].startswith("place"):        # (both orders are on their way in the same moment: neither can see the other)
                    continue
                points += 1
                if r[:4] != (0, 0, 260 - hand, True) or (hand == 260 and r[4] != (4.0, 4.0)):
                    bad.append((first, at, r))
        check(f"TC-STRK-0240{b} Velvet and Tigris hold 130 each of the same wing and exit in the same minute, one inside the exit of the other at every possible moment; {say}",
              points > 10 and not bad, (points, len(bad), bad))


def t_other_side():
    m, k = brk(ember=0)
    legs = other(k, X, -65, "IC_V2")                                # Icefield is short of it: Kite shows 0 for both together
    real = BT.LEDGER.settled

    def settled(sym, me):                                           # it buys its short back right after the first look at the positions
        if legs:
            legs.clear()
            k.net[X] += 65
        return real(sym, me)
    BT.LEDGER.settled = settled
    try:
        quiet(m.close_trade, reason="EOD")
    finally:
        BT.LEDGER.settled = real
    check("TC-STRK-0241 another strategy was short of the same option, so Kite showed 0, and buys it back in the moment of Breaker's exit: Breaker looks again and sells its own 65, they are not left open",
          not legs and out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == 0 and trade("BRK_V1")[0] == "CLOSED", (out(k, k.n0), k.net, trade("BRK_V1"), BELLS))


# ── an exit that filled in part ────────────────────────────────────────────
def part_fill(k, sym, n):
    """The app's first buy-back of sym fills n, the rest is cancelled at the end of its time."""
    real = k.place_buy_exit

    def place(symbol, qty, reason):
        oid = real(symbol, qty, reason)
        if symbol == sym:
            k.place_buy_exit = real
            next(o for o in k.orders if str(o["order_id"]) == str(oid)).update(status="CANCELLED", filled_quantity=n, pending_quantity=0)
            k.net[symbol] -= qty - n
        return oid
    k.place_buy_exit = place


def t_empty_answer():
    for b, name in (("", "Velvet"), ("b", "Tigris")):
        sym = S if name == "Velvet" else IC_CE
        f, k = vet(theirs=((S, -130),)) if name == "Velvet" else tsg(theirs=((IC_CE, -130),))
        part_fill(k, sym, 65)
        leave(f, k) if name == "Velvet" else quiet(f.ts.square_off_all, "EOD")
        first = k.net[sym] == -195
        real, till = k.get_open_positions_or_none, k.clock.t + 70
        k.get_open_positions_or_none = lambda: [] if k.clock.t < till else real()      # noqa: B023  (Kite answers, but with an empty list)
        retry(f, k) if name == "Velvet" else minute(f.ts, k)
        is_open = bool(f.vet.pos and not f.vet.pos["exit_state"]["main_done"]) if name == "Velvet" else leg_of(f.ts, sym).state == F.L_OPEN
        kept = is_open and k.net[sym] == -195
        for _ in range(2):
            retry(f, k) if name == "Velvet" else minute(f.ts, k)
        check(f"TC-STRK-0242{b} {name}'s buy-back filled only 65 of 130, and a minute later Kite answers the positions with an empty list for a moment: nothing is booked on that; "
              "the next minute buys the missing 65, the other strategy's short stays",
              first and kept and [q for _, _, q in out(k, k.n0, sym)] == [130, 65] and k.net[sym] == -130
              and (f.vet.pos is None if name == "Velvet" else leg_of(f.ts, sym).state == F.L_CLOSED), (first, kept, out(k, k.n0), k.net, f.crit, BELLS))


def t_gone_words():
    for b, name, by_hand in (("", "Tigris", True), ("b", "Velvet", False), ("c", "Velvet", True), ("d", "Tigris", False)):
        sym = S if name == "Velvet" else IC_CE
        f, k = vet(theirs=((S, -130),)) if name == "Velvet" else tsg(theirs=((IC_CE, -130),))
        if by_hand:
            k.hand(sym, 195, 90.0, "BUY")
        else:
            k.net[sym] = -65
        k.n0 = len(k.orders)
        leave(f, k) if name == "Velvet" else quiet(f.ts.square_off_all, "EOD")
        said = [str(c) for c in f.crit if sym in str(c)]
        for _ in range(4):
            retry(f, k) if name == "Velvet" else minute(f.ts, k)
        done = f.vet.pos is None if name == "Velvet" else leg_of(f.ts, sym).state == F.L_CLOSED
        check(f"TC-STRK-0243{b} 195 of the 260 that {name} and another strategy are short of were bought back {'by hand' if by_hand else 'and no order explains it'}: {name} buys the 65 that Kite still shows, "
              "and nobody is told to buy more (that would open a new position); it is booked when Kite goes on showing nothing, or at once where the sale by hand explains the rest",
              out(k, k.n0, sym) == [("BUY", sym, 65)] and k.net[sym] == 0 and done and (b == "c" or said and "showed only 65" in said[0])
              and not any(w in c for c in [str(c) for c in f.crit if sym in str(c)] for w in ("STILL OPEN", "BUY ", "FIRST")), (out(k, k.n0), k.net, done, said, f.crit, BELLS))

    f, k = vet(theirs=((S, -130),))
    k.reject[S] = "RMS: blocked"
    leave(f, k)
    check("TC-STRK-0243e Kite refuses the buy-back of a short that is really open: the user is still told that it is open and what to buy first",
          any("STILL OPEN" in str(c) and f"BUY {S} FIRST" in str(c) for c in f.crit) and k.net[S] == -260, (f.crit, k.net))


# ── reads, KILL, words ─────────────────────────────────────────────────────
def t_reads():
    n = {}
    for ember in (0, E):
        m, k = brk(ember)
        quiet(m.close_trade, reason="EOD")
        n["Breaker", ember] = list(k.reads)
        m, k = orb(ember)
        quiet(m.close_trade, reason="EOD", ltp=97.0)
        n["Outrider", ember] = list(k.reads)
        f, k = vet(theirs=((W, ember),) if ember else ())
        leave(f, k)
        n["Velvet", ember] = list(k.reads)
        f, k = tsg(theirs=((W, ember),) if ember else ())
        quiet(f.ts.square_off_all, "EOD")
        n["Tigris", ember] = list(k.reads)
    check("TC-STRK-0094 nothing is missing: for a shared contract the exit reads no list of orders or stops more than without another strategy, and the positions at most once more",
          all(n[s, E].count(w) <= n[s, 0].count(w) + (w == "positions") for s in ("Breaker", "Outrider", "Velvet", "Tigris") for w in ("positions", "orders", "stops")), n)
    check("TC-STRK-0095 no other strategy holds it: the exit of Breaker and Outrider asks for the positions once, as before",
          n["Breaker", 0].count("positions") == 1 and n["Outrider", 0].count("positions") == 1, n)


def t_kill():
    f, k = tsg()
    f.t2.group = f.vet.pos = None
    k.hand(W, 130, 4.0)
    with A.kill_button(f) as b:
        r = b.kill("TSG_V1")
    check("TC-STRK-0096 KILL on Tigris after its wing was sold by hand: nothing is sold there, Ember's 130 stay, and KILL says that nothing is left",
          out(k, k.n0, W) == [] and k.net[W] == E and r["ok"] is True and not r["left"], (out(k, k.n0), k.net, r))


def t_words():
    from app.event_bus.alert_words import kind_of
    m, k = brk()
    k.hand(X, 65, 90.0)
    quiet(m.close_trade, reason="EOD")
    m = told("in Kite, not by the app")
    check("TC-STRK-0097 the text says what happened, what the app did and what to do, without an id of the code", len(m) == 1 and "sends no order" in m[0]
          and "check" in m[0] and "_V1" not in m[0] and kind_of(BELLS[0][0], m[0]) == "closed_there", (m, BELLS))
    m, k = brk()
    k.net[X] -= 65
    quiet(m.close_trade, reason="EOD")
    m = told("cannot tell whose")
    check("TC-STRK-0097b … also when the app cannot tell whose lots are missing: what Kite shows, what the app does, and that the contract has to be checked",
          len(m) == 1 and "130 of the 195" in m[0] and "check" in m[0] and kind_of(BELLS[0][0], m[0]) == "mismatch", (m, BELLS))


def t_unknown():
    m, k = brk()
    BT.LEDGER.reserve("TMA_V2", {X: 130})
    quiet(m.close_trade, reason="EOD")
    BT.LEDGER.release("TMA_V2")
    check("TC-STRK-0098 another strategy is buying the same option in this moment, so nobody can say whose lots are whose: Breaker sells its own 65 at once, as before",
          out(k, k.n0) == [("SELL", X, 65)] and k.net[X] == E and not BELLS and k.clock.slept <= 62, (out(k, k.n0), k.net, BELLS, k.clock.slept))

    f, k = vet()
    k.net[W] = 0
    real, n = k.get_open_positions_or_none, []

    def once():                                                     # the first look at the wing shows nothing, then Kite does not answer any more
        if k.net[S] != 0:
            return real()
        n.append(1)
        return real() if len(n) <= 2 else None
    k.get_open_positions_or_none = once
    leave(f, k)
    k.get_open_positions_or_none = real
    check("TC-STRK-0099 Kite shows nothing of the wing, and the next look gets no answer: nothing is sent either (no naked short), the wing stays open in the book",
          out(k, k.n0, W) == [] and k.net[W] == 0 and f.vet.pos is not None, (out(k, k.n0), k.net, len(n), f.crit))


ALL = (t_brk_stop, t_brk_rests, t_brk_back, t_brk_two, t_brk_hand, t_brk_same, t_orb, t_scalp, t_vet_hand, t_vet_again, t_vet_unclear, t_vet_unwind, t_tsg, t_noon, t_together, t_other_side, t_empty_answer, t_gone_words, t_reads, t_kill, t_words, t_unknown)
if __name__ == "__main__":
    only = sys.argv[1:]
    for fn in ALL:
        if only and fn.__name__ not in only:
            continue
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__}: the cases could not be run", False, repr(e))
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
