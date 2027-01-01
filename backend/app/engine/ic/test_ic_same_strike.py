# backend/app/engine/ic/test_ic_same_strike.py
#
# ── SAME_STRIKE_20270101 ── (TD-443) the condors (Icarus, Icefield) in one contract with another strategy: no order of a
# condor closes what the other one holds. The REAL condor manager and its stop monitor behind the real order facade on the
# Fleet's one Kite-shaped account; the other seller is the REAL Tigris (short of the same two strikes). Ember is its book,
# its orders and its stop order. Every case ends with the account against the books, and with each order that was sent.
#   TC-STRK-0001…0019  (DEF-437) the leg's own stop order fires in the moment in which the app takes it off
#   TC-STRK-0020…0036  (DEF-439) the user closed the leg by hand in Kite (only it, or the whole line of both strategies)
#   TC-STRK-0037…0039  what stays as it was; a wing bought only in part; the app ended in the middle of an exit
#   TC-STRK-0230…0239  found by the review: an entry order that cannot be confirmed; positions that cannot be read, or are behind;
#                      the price goes back; a stop that fires and rests
#   TC-STRK-0317…0321  found by the second review: after an own part fill the rest goes out at once, unless somebody else closed lots too
#   TC-STRK-0322…0326  found by the second review: a fired stop that does not name its order yet, and somebody else's order rests in the contract
#   TC-STRK-0313…0316  (DEF-441) a stop order that is left when the condor has closed: who takes it off, and when the strike is free again
# Run:  python3 scripts/run_suites.py backend/app/engine/ic/test_ic_same_strike.py
import sys
import time
import types
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_account_guard_fleet as A                               # noqa: E402
import test_fleet_live as F                                        # noqa: E402
from app.engine.ic import ic_carry_store                           # noqa: E402
from app.engine.ic import ic_engine as IE                          # noqa: E402
from app.engine.ic import ic_group_manager as ICM                  # noqa: E402
from app.engine.ic import ic_gtt_monitor as ICMON                  # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_CLOSED, L_OPEN  # noqa: E402
from app.event_bus import alert_words as AW                        # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402
from app.execution import executor_factory as EF                   # noqa: E402
from app.execution import order_notes as ON                        # noqa: E402
from app.recon import recon_core as RC                             # noqa: E402
from app.utils import market_hours as MH                           # noqa: E402

FAILS = []
S, P = F.S_IC_CE, F.S_IC_PE                                        # the condor's shorts L1 and L2; Tigris is short of both
W = F.W_IC_CE                                                      # its CE wing L3
X = F.sym(25450, "CE")                                             # the adjustment buy L1A (dearest CE up to 85)
Q, T = 195, 130                                                    # the condor's lots, Tigris's
quiet = A.quiet


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:900]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Kite(A.RawKite):
    """Orders carry the exchange's time, as Kite's do. fire: {contract: price}, its stop order is still listed as active, and the
    price is there just before the app's order to take it off arrives. unnamed: for this many reads the list does not say yet
    which order a fired stop has placed."""
    unnamed = 0
    book_down = False
    behind = None                                                  # {contract: net} as the positions still show it

    def __init__(self, px):
        super().__init__(px)
        self.fire, self.products = {}, {}

    def _new_order(self, *a, **k):
        had = len(self.orders)
        try:
            return super()._new_order(*a, **k)
        finally:
            for o in self.orders[had:]:
                o.setdefault("exchange_timestamp", int(self.clock()))

    def cancel_gtt(self, gid):
        g = self.gtts.get(str(gid)) or {}
        if g.get("status") == "active" and g["symbol"] in self.fire:
            px = self.fire.pop(g["symbol"])
            g["trigger"] = px                                      # (this one, whatever the others wait for)
            self.set_px(g["symbol"], px)
        return super().cancel_gtt(gid)

    def _gtt_rows(self):
        rows = super()._gtt_rows()
        if self.unnamed and any(r["status"] == "triggered" for r in rows):
            self.unnamed -= 1
            for r in rows:
                if r["status"] == "triggered":
                    r["orders"] = [dict(r["orders"][0], result=None)]
        return rows

    def get_orders(self):
        return [] if self.book_down else super().get_orders()

    def get_open_positions_or_none(self):
        rows = super().get_open_positions_or_none()
        if rows is not None and self.behind:
            rows = [r for r in rows if r["tradingsymbol"] not in self.behind] + [
                {"tradingsymbol": s, "quantity": q} for s, q in self.behind.items() if q]
        return rows if rows is None else rows + [{"tradingsymbol": s, "quantity": q, "product": "MIS"} for s, q in self.products.items()]

    def hand(self, sym, txn, qty):
        """The user in Kite: no order of the app."""
        return self._new_order(sym, txn, qty, self.px[sym] * (1.05 if txn == "BUY" else 0.95), src="HAND")


class Ember:
    """Ember in the same option: its book, its orders through the order layer, and its stop order at the broker."""

    def __init__(self, f, sym, qty=T, stop=None):
        self.f, self.sym, self.qty, self.ex = f, sym, qty, A.facade(f.kite, "EMC_V1")
        quiet(self.ex.place_buy, sym, 1, qty)
        BT.LEDGER.unclaim("EMC_V1")                                # (the purchase was a while ago)
        self.view = lambda: {self.sym: self.qty} if self.qty else {}
        BT.LEDGER.register("EMC_V1", self.view)
        self.gtt = self.ex.place_gtt_sl_only_long(symbol=sym, qty=qty, sl_price=stop) if stop else None
        f.n0 = len(f.kite.orders)
        f.ember = self                                             # (the ledger keeps no reference)


def fleet(sid="IC_V2", tigris=True, freeze=1800, hand=False):
    """The condor is in (195 of each leg), and Tigris is short 130 of the same CE and the same PE."""
    ON._reset_for_tests()
    for p in BT._kill_dir().glob("*_gtt_kill.json"):               # stop orders that the last case left to be taken off
        p.unlink()
    f = A.fleet(Kite(F.prices()))
    k = f.kite
    k.clock.t = time.time()
    f.alerts = []
    ICM.record_alert = lambda code, msg="", **kw: f.alerts.append((code, msg))
    real = ICM.load_strategy_config
    ICM.load_strategy_config = lambda s: dict(real(s), freeze_qty=freeze)
    if sid != "IC_V2":
        BT.LEDGER.unregister("IC_V2")
        manager(f, sid)
    if tigris:
        quiet(f.ts_enter)
    assert quiet(f.ic_enter) and k.net[S] == -Q - (T if tigris else 0), k.net
    k.clock.t += 60
    f.n0 = len(k.orders)
    return f


def manager(f, sid="IC_V2"):
    """A new condor manager on the same account: another strategy id, or the app after a restart."""
    old = f.ic
    f.ic = ICM.ICGroupManager(strategy_id=sid, executor=A.facade(f.kite, sid), ltp_resolver=lambda s: f.kite.px.get(s))
    f.ic._sleep, f.ic._clock = f.kite.clock.sleep, f.kite.clock
    f.ic.attach_chain_provider(old._chain_provider)
    f.icmon = ICMON.ICGTTMonitor(f.ic.executor, f.ic)
    return f.ic


def restart(f):
    """The app is started again: nothing of the exit is in memory, the notes and the saved session are."""
    sid = f.ic.strategy_id
    for o in list(BT.LEDGER._providers.get(sid) or []):
        BT.LEDGER._providers[sid].remove(o)
    f.ic.attach_chain_provider(f.ic._chain_provider)
    m = manager(f, sid)
    assert quiet(m.restore_session_payload, ic_carry_store.load_session(sid))
    BT._INTENTS.clear()
    return m


def adjusted(f=None, **kw):
    """L1 was stopped and the adjustment buy L1A (195 of X) is open, with its own stop order."""
    f = f or fleet(**kw)
    k = f.kite
    k.set_px(P, 60.0), k.set_px(S, 140.0)
    quiet(f.ic_sweep)
    quiet(f.ic.process_due, int(time.time()) + 61)
    a = leg(f, "L1A")
    assert a.state == L_OPEN and a.symbol == X and k.net[X] == Q and gtts(f, "L1A"), (a, k.net)
    k.clock.t += 60
    f.n0, f.alerts = len(k.orders), []
    return f


def leg(f, lid):
    return f.ic.current_group().legs[lid]


def gtts(f, lid):
    return f.ic._rt[lid]["gtt_ids"]


def tick(f, lid, px):
    quiet(f.ic.on_tick, f.ic._rt[lid]["token"], px)


def out(f, sym=None, src="APP"):
    """The orders the app has sent since the setup: [(BUY | SELL, contract, quantity)]"""
    return [(o["transaction_type"], o["tradingsymbol"], o["quantity"]) for o in f.kite.orders[f.n0:]
            if o["src"] == src and sym in (None, o["tradingsymbol"])]


def books(f):
    """The account is what the strategies' books say, and no order works on."""
    return f.audit_quiet()


def told(f, *words):
    return [m for _, m in f.alerts if all(w in m for w in words)]


def booked(f, lid, px, reason, src=None):
    """Closed once at this price for this reason; src: by an order of that kind."""
    a = leg(f, lid)
    ids = str(f.ic._rt[lid].get("exit_order_id") or "").split(",")
    of = {o["order_id"]: o["src"] for o in f.kite.orders}
    return (a.state == L_CLOSED and abs(a.exit_price - px) < 0.011 and a.exit_reason == reason
            and (src is None or [of.get(i) for i in ids] == [src]))


def state(f, lid):
    a = leg(f, lid)
    return (a.state, a.exit_price, a.exit_reason, f.ic._rt[lid].get("exit_order_id"), out(f), {s: q for s, q in f.kite.net.items() if q}, f.alerts[-3:])


# ── DEF-437: the stop order fires while it is being taken off ───────────────
def t_short_stop():
    f = fleet(); k = f.kite
    gid = list(gtts(f, "L1"))
    k.fire[S] = 138.0
    tick(f, "L1", 138.0)
    check("TC-STRK-0001 the sold leg's stop order fires in the moment in which the app takes it off, Tigris is short of the same strike: the app sends no second buy, Tigris's 130 stay",
          out(f) == [] and k.net[S] == -T, state(f, "L1"))
    check("TC-STRK-0001b …the leg is not booked by guesswork: it stays open, and its stop order stays with it, for the stop monitor",
          leg(f, "L1").state == L_OPEN and gtts(f, "L1") == gid and f.ic._rt["L1"]["_exiting"] is False and [c for c, _ in f.alerts] == ["IC_GTT_ALREADY_FIRED"], state(f, "L1"))
    tick(f, "L1", 139.0)
    check("TC-STRK-0001c …the next price does not send anything either", out(f) == [] and k.net[S] == -T, state(f, "L1"))
    quiet(f.ic_sweep)
    check("TC-STRK-0001d …the next look of the monitor books it at the stop order's own price and order, and the cost stop and the adjustment of the other legs are armed",
          booked(f, "L1", 138.0, "SL", "GTT") and books(f)[0] and "L2" in f.ic._pending_mtc and "L1" in f.ic._pending_adjust, (state(f, "L1"), books(f)))


def t_bought_leg():
    f = adjusted(); k = f.kite
    Ember(f, X)
    px = leg(f, "L1A").sl - 0.1
    k.fire[X] = px
    tick(f, "L1A", px)
    check("TC-STRK-0002 the bought adjustment leg's stop order fires in that moment, Ember holds the same option: no second sale, Ember's 130 stay",
          out(f) == [] and k.net[X] == T and leg(f, "L1A").state == L_OPEN, state(f, "L1A"))
    quiet(f.ic_sweep)
    check("TC-STRK-0002b …booked once by the monitor, at the stop order's price", booked(f, "L1A", px, "SL", "GTT") and books(f)[0], (state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    px = leg(f, "L1A").tp + 0.5
    k.gtts[gtts(f, "L1A")[0]]["tp"] = True                         # (the target side of the same order)
    k.gtts[gtts(f, "L1A")[0]]["limit"] = round(px - 1, 1)
    k.fire[X] = px
    tick(f, "L1A", px)
    first = out(f) == [] and k.net[X] == T
    quiet(f.ic_sweep)
    check("TC-STRK-0003 the same at the target: the waiting order sells it, the app does not, and it is booked as the target",
          first and booked(f, "L1A", px, "TP", "GTT") and books(f)[0], (first, state(f, "L1A"), books(f)))


def t_forced():
    for how in ("EOD", "MTM", "KILL"):
        f = adjusted(); k = f.kite
        Ember(f, X)
        px, px2 = leg(f, "L1A").sl - 0.5, leg(f, "L2").sl + 0.5
        k.fire.update({X: px, P: px2})
        res = quiet(f.ic.kill_all) if how == "KILL" else quiet(f.ic.force_square_off_all, how)
        check(f"TC-STRK-0004 {how}: the stop orders of the sold leg L2 and of the bought leg L1A fire in that moment: their own orders are the exits, none is sent on top",
              out(f, X) == [] and out(f, P) == [] and k.net[X] == T and k.net[P] == -T and (how != "KILL" or (res["ok"] and res["remaining"] == 0)), (res, state(f, "L1A")))
        check(f"TC-STRK-0004b {how}: …both are booked at those prices, the group is closed, Ember and Tigris keep their lots",
              abs(leg(f, "L1A").exit_price - px) < 0.011 and abs(leg(f, "L2").exit_price - px2) < 0.011 and f.ic.current_group().state == G_CLOSED and books(f)[0]
              and not k.fire, (state(f, "L1A"), state(f, "L2"), books(f)))


def t_forced_resting_and_unnamed():
    f = adjusted(); k = f.kite
    Ember(f, X)
    gid = gtts(f, "L1A")[0]
    px = leg(f, "L1A").sl - 10                                     # far under the stop's limit: its order rests
    k.fire[X] = px
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0005 forced exit, the price is already past the fired stop's limit and its order rests: the app goes on with THAT order, it sends none beside it",
          k.gtts[gid]["status"] == "triggered" and out(f, X) == [] and k.net[X] == T and booked(f, "L1A", px, "EOD", "GTT") and books(f)[0], (state(f, "L1A"), books(f)))

    took = []
    for k_unnamed in (0, 3):
        f = adjusted(); k = f.kite
        Ember(f, X)
        px = leg(f, "L1A").sl - 0.1
        k.fire[X], k.unnamed, t0 = px, k_unnamed, k.clock.t
        quiet(f.ic.force_square_off_all, "EOD")
        took.append(k.clock.t - t0)
    check("TC-STRK-0006 forced exit, the fired stop does not say at once which order it has placed: the app waits a moment (3 seconds at most), then counts that order; no second sale",
          out(f, X) == [] and k.net[X] == T and booked(f, "L1A", px, "EOD", "GTT") and 1 <= took[1] - took[0] <= 3 and books(f)[0], (took, state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    px = leg(f, "L1A").sl - 0.5
    gid, t0 = gtts(f, "L1A")[0], k.clock.t
    k.gtts[gid]["status"], k.unnamed = "triggered", 10 ** 6        # fired, and the broker has placed no order (refused)
    k.set_px(X, px)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0007 forced exit, the fired stop never names an order and none is there: after that moment the leg is sold by the app, once, so it is not left behind",
          out(f, X) == [("SELL", X, Q)] and k.net[X] == T and booked(f, "L1A", px, "EOD", "APP") and k.clock.t - t0 <= 6, (k.clock.t - t0, state(f, "L1A")))
    say = told(f, "L1A", "Another strategy holds the same contract")
    check("TC-STRK-0007b …and the user is told once what is not known and what to look for", len(say) == 1 and AW.kind_of("IC_EXIT_STUCK", say[0]) == "unsure", f.alerts)


def t_two_slices():
    """195 in two parts (130 + 65), each with its own stop order."""
    f = fleet(freeze=130); k = f.kite
    a, b = gtts(f, "L1")
    off = k.cancel_gtt
    k.cancel_gtt = lambda gid: (k.fire.update({S: 138.0}) if str(gid) == b else None, off(gid))[1]     # the first is off already, the second fires
    tick(f, "L1", 138.0)
    del k.cancel_gtt
    check("TC-STRK-0008 the leg has two stop orders, the first is taken off and the second fires: the app buys back only the first part, and the leg is closed (nothing is left short behind a closed leg)",
          k.gtts[a]["status"] == "deleted" and out(f) == [("BUY", S, 130)] and k.net[S] == -T and leg(f, "L1").state == L_CLOSED and books(f)[0], (state(f, "L1"), books(f)))

    f = fleet(freeze=130); k = f.kite
    k.fire[S] = 138.0
    tick(f, "L1", 138.0)
    first = out(f) == [] and booked(f, "L1", 138.0, "SL") and books(f)[0]
    quiet(f.ic_sweep)
    check("TC-STRK-0008b …both fire: none is bought again, both orders are counted and the leg is booked once, at their price",
          first and out(f) == [] and k.net[S] == -T and len(f.closes) == 1 and books(f)[0], (first, f.closes, state(f, "L1"), books(f)))



def app_refused(k, sym):
    """The broker takes a stop's own order in this contract, and refuses the app's."""
    real = k._new_order

    def place(s, *a, **kw):
        k.reject.clear()
        if s == sym and kw.get("src", "APP") == "APP":
            k.reject[sym] = "RMS: blocked"
        return real(s, *a, **kw)
    k._new_order = place


def t_counted_once():
    f = fleet(freeze=130); k = f.kite
    off, b = k.cancel_gtt, gtts(f, "L1")[1]
    k.cancel_gtt = lambda gid: (k.fire.update({S: 138.0}) if str(gid) == b else None, off(gid))[1]
    app_refused(k, S)
    quiet(f.ic.force_square_off_all, "EOD")
    del k.cancel_gtt, k._new_order
    k.reject.clear()
    open_yet = leg(f, "L1").state == L_OPEN and k.net[S] == -T - 130
    quiet(f.ic_sweep)                                              # the monitor looks in between
    open_yet = open_yet and leg(f, "L1").state == L_OPEN
    f.n0 = len(k.orders)
    k.clock.t += 30
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0019 two parts, one is bought back by its fired stop and the broker refuses the app's order for the other: the leg stays open, and the next try buys just the other part (the fired one is counted once)",
          open_yet and out(f, S) == [("BUY", S, 130)] and k.net[S] == -T and leg(f, "L1").state == L_CLOSED and books(f)[0], (open_yet, state(f, "L1"), books(f)))

    f = fleet(); k = f.kite
    k.fire[S], k.partial_once[S], k.modify_ok = 138.0, 65, False   # the fired stop gets only 65 of the 195, the rest of it is taken off
    app_refused(k, S)
    quiet(f.ic.force_square_off_all, "EOD")
    del k._new_order
    k.reject.clear()
    k.modify_ok = True
    open_yet = leg(f, "L1").state == L_OPEN and k.net[S] == -T - 130
    f.n0 = len(k.orders)
    k.clock.t += 30
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0019b the fired stop buys back only 65 of the 195, and the broker refuses the app's order for the rest: the next try buys 130 (the 65 are counted once), Tigris's 130 stay",
          open_yet and out(f, S) == [("BUY", S, 130)] and k.net[S] == -T and leg(f, "L1").state == L_CLOSED and books(f)[0], (open_yet, state(f, "L1"), books(f)))


def t_rearm():
    f = fleet(); k = f.kite
    k.set_px(P, 60.0), k.set_px(S, 140.0)
    quiet(f.ic_sweep)                                              # L1 was stopped at the broker; L2 is to go to its cost
    f.n0 = len(k.orders)
    old, off = list(gtts(f, "L2")), k.cancel_gtt
    k.cancel_gtt = lambda gid: (k.set_px(P, 139.0), k.set_px(P, 60.0), off(gid))      # one jump of the price, and back
    quiet(f.ic.process_due, int(time.time()) + 61)
    del k.cancel_gtt
    check("TC-STRK-0009 the other sold leg goes to its cost stop, and its old stop order fires in that moment: no new stop is placed for what is gone, no order is sent, Tigris's 130 stay",
          out(f, P) == [] and k.net[P] == -T and not [g for g in k.active_gtts() if g["symbol"] == P] and gtts(f, "L2") == old, (state(f, "L2"), k.active_gtts()))
    quiet(f.ic_sweep)
    check("TC-STRK-0009b …the monitor books it as its stop, at that order's price", booked(f, "L2", 139.0, "SL", "GTT") and books(f)[0], (state(f, "L2"), books(f)))

    f = fleet(freeze=130); k = f.kite                              # two parts
    k.set_px(P, 60.0), k.set_px(S, 140.0)
    quiet(f.ic_sweep)
    f.n0, n = len(k.orders), [0]
    place = k.place_gtt_sl_only_short

    def second_fails(symbol, qty, sl_price, **kw):
        n[0] += 1
        if n[0] == 2:
            k.set_px(P, 98.0)                                      # the price jumps over the cost stop: the first new stop fires, the second is refused
        return place(symbol, qty, sl_price, **kw)
    k.place_gtt_sl_only_short = second_fails
    quiet(f.ic.process_due, int(time.time()) + 61)
    del k.place_gtt_sl_only_short
    check("TC-STRK-0010 two parts go to the cost stop, the first new stop fires while the second is refused: the app buys back only the other part",
          n[0] == 2 and out(f, P) == [("BUY", P, 65)] and out(f, P, "GTT") == [("BUY", P, 130)] and k.net[P] == -T and leg(f, "L2").state == L_CLOSED and books(f)[0],
          (n, state(f, "L2"), books(f)))

    f = fleet(freeze=130); k = f.kite
    k.set_px(P, 60.0), k.set_px(S, 140.0)
    quiet(f.ic_sweep)
    f.n0, n = len(k.orders), [0]
    f.crit.clear()
    off, new = k.cancel_gtt, []

    def second_refused(symbol, qty, sl_price, **kw):
        n[0] += 1
        if n[0] == 2:
            raise RuntimeError("GTT limit reached")
        new.append(str(place(symbol, qty, sl_price, **kw)))
        return new[0]
    place = k.place_gtt_sl_only_short
    k.place_gtt_sl_only_short = second_refused
    k.cancel_gtt = lambda gid: None if str(gid) in new else off(gid)      # the first new stop cannot be taken off again
    quiet(f.ic.process_due, int(time.time()) + 61)
    del k.place_gtt_sl_only_short, k.cancel_gtt
    check("TC-STRK-0010b …or the first new stop stays at the broker and cannot be taken off: the leg is bought back, the user is told to delete that stop, and the app goes on trying to take it off",
          out(f, P) == [("BUY", P, 130), ("BUY", P, 65)] and k.net[P] == -T and leg(f, "L2").state == L_CLOSED and [c for c in f.crit if new[0] in c and "DELETE" in c]
          and new[0] in f.ic._gtt_kill.ids(), (n, new, f.crit, f.ic._gtt_kill.ids(), state(f, "L2")))


def t_late_retry_stop():
    f = fleet(); k = f.kite
    rt = f.ic._rt["L1"]
    k.cancel_gtt(gtts(f, "L1")[0])
    rt["gtt_ids"], rt["gtt_retry"] = [], [Q]                       # its stop order had failed at the entry and is tried again
    place = k.place_gtt_sl_only_short

    def while_closing(*a, **kw):
        g = place(*a, **kw)
        rt["_exiting"] = True                                      # the exit begins in this moment…
        was = k.cancel_gtt
        k.cancel_gtt = lambda gid: (k.__dict__.pop("cancel_gtt"), k.set_px(S, 138.0), was(gid))      # …and the new stop fires while it is taken off
        return g
    k.place_gtt_sl_only_short = while_closing
    quiet(f.ic.retry_failed_protection)
    del k.place_gtt_sl_only_short
    check("TC-STRK-0011 a stop order that arrives while the leg is being closed fires before it is off: the user is told that it traded",
          len([m for m in told(f, "TRIGGERED") if S in m]) == 1, f.alerts)


def t_morning():
    f = fleet(); k = f.kite
    assert quiet(f.ic.commit_carry, "LIVE")
    k.fire[S] = 138.0
    quiet(f.ic.premarket_cancel_gtts)
    f.n0 = len(k.orders)
    left = quiet(f.ic.morning_square_off)
    check("TC-STRK-0012 the morning after: the stop order fires while it is taken off before the open: the 09:16 exit counts it and buys nothing back a second time",
          left == 0 and out(f, S) == [] and k.net[S] == -T and booked(f, "L1", 138.0, "NEXT_OPEN", "GTT") and books(f)[0], (left, state(f, "L1"), books(f)))

    f = fleet(); k = f.kite
    assert quiet(f.ic.commit_carry, "LIVE")
    k.fire[S] = 138.0                                              # the teardown did not run: the 09:16 exit takes the stop off itself
    left = quiet(f.ic.morning_square_off)
    check("TC-STRK-0013 …or it fires during the 09:16 exit itself: the same",
          left == 0 and out(f, S) == [] and k.net[S] == -T and booked(f, "L1", 138.0, "NEXT_OPEN", "GTT") and books(f)[0], (left, state(f, "L1"), books(f)))


def t_then():
    f = fleet(); k = f.kite
    k.fire[S] = 138.0
    tick(f, "L1", 138.0)
    restart(f)
    quiet(f.ic_sweep)
    check("TC-STRK-0014 the app is started again before the monitor has booked the fired stop: the leg still has its stop order, and is booked at its price, once",
          booked(f, "L1", 138.0, "SL", "GTT") and out(f) == [] and k.net[S] == -T and books(f)[0], (state(f, "L1"), books(f)))

    f = fleet(); k = f.kite
    k.fire[S] = 138.0
    tick(f, "L1", 138.0)
    quiet(f.ic.force_square_off_all, "MTM")
    check("TC-STRK-0015 the day's loss limit closes everything before the monitor has booked the fired stop: that stop is the exit, no second buy",
          out(f, S) == [] and k.net[S] == -T and booked(f, "L1", 138.0, "MTM", "GTT") and books(f)[0], (state(f, "L1"), books(f)))

    for sid in ("IC_V1", "IC_V4"):
        f = fleet(sid); k = f.kite
        k.fire[S] = 138.0
        tick(f, "L1", 138.0)
        first = out(f) == [] and k.net[S] == -T
        quiet(f.ic_sweep)
        check(f"TC-STRK-0016 {sid}: the same manager, the same answer", first and booked(f, "L1", 138.0, "SL", "GTT") and books(f)[0], (first, state(f, "L1"), books(f)))


def t_as_before():
    for tigris in (True, False):
        f = fleet(tigris=tigris); k = f.kite
        t0 = k.clock.t
        k.px[S] = 137.0
        tick(f, "L1", 138.0)
        check(f"TC-STRK-0017 {'two strategies in the strike' if tigris else 'alone in the strike'}, the stop order is taken off in time: the app buys back its own 195 at once, in one order",
              out(f) == [("BUY", S, Q)] and k.net[S] == (-T if tigris else 0) and k.clock.t - t0 < 1 and booked(f, "L1", 137.0, "SL", "APP") and books(f)[0]
              and not [c for c, _ in f.alerts], (k.clock.t - t0, state(f, "L1"), books(f)))
    f = fleet(tigris=False); k = f.kite
    k.fire[S] = 138.0
    tick(f, "L1", 138.0)
    quiet(f.ic_sweep)
    check("TC-STRK-0018 alone in the strike and the stop order fires in that moment: no second buy, booked at its price by the monitor",
          out(f) == [] and not k.net[S] and booked(f, "L1", 138.0, "SL", "GTT") and books(f)[0], (state(f, "L1"), books(f)))


# ── DEF-439: closed by hand in Kite ─────────────────────────────────────────
def t_by_hand():
    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", Q)
    px = k.px[X]
    k.set_px(X, px + 5)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0020 the user sold the condor's 195 by hand in Kite, Ember holds the same option: at the day's end the condor sends nothing for it, Ember's 130 stay",
          out(f, X) == [] and k.net[X] == T and books(f)[0], (state(f, "L1A"), books(f)))
    check("TC-STRK-0020b …booked at the price of the user's own order, with that order's number", booked(f, "L1A", px, "EOD", "HAND"), state(f, "L1A"))
    say = told(f, X, "already sold in Kite, not by the app")
    check("TC-STRK-0020c …and he is told once that no order was sent", len(say) == 1 and "195 of the 195" in say[0] and "sends no order" in say[0]
          and AW.kind_of(f.alerts[0][0], say[0]) == "closed_there", f.alerts)

    f = fleet(tigris=False); k = f.kite
    Ember(f, W)
    k.hand(W, "SELL", Q)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0021 the same with a wing", out(f, W) == [] and k.net[W] == T and booked(f, "L3", 4.0, "EOD", "HAND") and books(f)[0], (state(f, "L3"), books(f)))

    f = fleet(); k = f.kite
    k.hand(S, "BUY", Q)
    k.cancel_gtt(gtts(f, "L1")[0])                                 # with its stop order, as he should
    k.px[S] = 137.0
    tick(f, "L1", 138.0)
    check("TC-STRK-0022 the user bought back the sold leg by hand, Tigris is short of the same strike: when the price is at the stop the app buys nothing, Tigris's 130 stay",
          out(f) == [] and k.net[S] == -T and booked(f, "L1", 97.0, "SL", "HAND") and books(f)[0], (state(f, "L1"), books(f)))
    check("TC-STRK-0022b …told as bought back", len(told(f, S, "already bought back in Kite, not by the app")) == 1, f.alerts)

    f = fleet(); k = f.kite
    assert quiet(f.ic.commit_carry, "LIVE")
    quiet(f.ic.premarket_cancel_gtts)
    k.hand(S, "BUY", Q)
    left = quiet(f.ic.morning_square_off)
    check("TC-STRK-0023 a leg carried overnight and closed by hand before 09:16: the morning exit buys nothing for it",
          left == 0 and out(f, S) == [] and k.net[S] == -T and booked(f, "L1", 97.0, "NEXT_OPEN", "HAND") and books(f)[0], (left, state(f, "L1"), books(f)))


def t_part():
    f = adjusted(); k = f.kite
    Ember(f, X)
    px = k.px[X]
    k.hand(X, "SELL", 65)
    k.set_px(X, px + 6)
    quiet(f.ic.force_square_off_all, "EOD")
    say = told(f, X, "65 of the 195", "closes only the other 130")
    check("TC-STRK-0024 the user sold 65 of the 195 by hand: the app sells only the other 130, booked at the average of both",
          out(f, X) == [("SELL", X, 130)] and k.net[X] == T and abs(leg(f, "L1A").exit_price - (65 * px + 130 * (px + 6)) / 195) < 0.011 and len(say) == 1
          and AW.kind_of(f.alerts[0][0], say[0]) == "part_there"
          and books(f)[0], (state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", 65)
    k.reject[X] = "RMS: blocked"
    quiet(f.ic.force_square_off_all, "EOD")
    stays = leg(f, "L1A").state == L_OPEN and k.net[X] == T + 130
    k.reject.clear()
    f.n0 = len(k.orders)
    k.clock.t += 30
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0025 …the broker refuses the rest: the leg stays open, and the next try sends the 130 again, not the 195; the user is told once of his 65",
          stays and out(f, X) == [("SELL", X, 130)] and k.net[X] == T and len(told(f, "65 of the 195")) == 1 and books(f)[0], (stays, state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", 65)
    k.reject[X] = "RMS: blocked"
    quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
    k.reject.clear()
    restart(f)
    f.n0 = len(k.orders)
    k.clock.t += 90
    quiet(f.ic.force_square_off_all, "EOD")                        # (finds the refused order first…)
    k.clock.t += 90
    quiet(f.ic.process_due, int(time.time()) + 90)                 # (…and goes on)
    check("TC-STRK-0026 …and the app is started again in between: the user's 65 are found again, only the other 130 go out",
          out(f, X) == [("SELL", X, 130)] and k.net[X] == T and leg(f, "L1A").state == L_CLOSED and books(f)[0], (state(f, "L1A"), books(f)))

    f = adjusted(fleet(freeze=130)); k = f.kite                    # two parts: 130 + 65
    Ember(f, X)
    k.hand(X, "SELL", 65)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0027 a leg that goes out in two parts (130 + 65) of which 65 are sold by hand: 130 go out, not 195",
          sum(q for _, _, q in out(f, X)) == 130 and k.net[X] == T and leg(f, "L1A").state == L_CLOSED and books(f)[0], (state(f, "L1A"), books(f)))


def t_whole_line():
    f = adjusted(); k = f.kite
    e = Ember(f, X)
    px = k.px[X]
    k.hand(X, "SELL", Q + T)                                       # what Kite's own Exit does
    k.set_px(X, px + 5)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0028 Kite's Exit button sold the whole line, the condor's 195 and Ember's 130: no order goes out (never a naked short), booked at that price",
          out(f, X) == [] and k.net[X] == 0 and booked(f, "L1A", px, "EOD", "HAND"), state(f, "L1A"))
    check("TC-STRK-0028b …and that order is not used up: it proves Ember's own exit too, whose position reads 0 from now on",
          BT.own_net_qty(e.ex, X, "EMC_V1") == 0 and BT.flat_proven(e.ex, X, "EMC_V1", False) is True, BT.app_order_ids())

    def looks(f, n, gap=30):
        for _ in range(n):
            f.kite.clock.t += gap
            quiet(f.ic.process_due, int(time.time()) + 90)

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", Q + T)
    k.book_down = True                                             # …and the order list cannot be read: nothing proves whose sale it was
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0029 the same, but the order list cannot be read: the account has none of it, so nothing is sent; the leg stays open and the user is told to look at his positions",
          out(f, X) == [] and k.net[X] == 0 and leg(f, "L1A").state == L_OPEN and len(told(f, X, "Kite shows only 0 of the 195")) == 1
          and AW.kind_of("IC_EXIT_STUCK", told(f, "Kite shows only")[0]) == "mismatch", state(f, "L1A"))
    k.book_down = False
    looks(f, 1)
    check("TC-STRK-0029b …when the list can be read again the leg is booked at the user's price", out(f, X) == [] and booked(f, "L1A", k.px[X], "EOD", "HAND"), state(f, "L1A"))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", Q + T)
    k.book_down = True
    quiet(f.ic.force_square_off_all, "EOD")
    looks(f, 2)
    open_yet = leg(f, "L1A").state == L_OPEN
    looks(f, 3)
    check("TC-STRK-0030 …and it stays unreadable: after two minutes in which the account has shown none of it the leg is closed in the book without an order; it does not stay open for good",
          open_yet and out(f, X) == [] and k.net[X] == 0 and leg(f, "L1A").state == L_CLOSED and f.ic.current_group().state == G_CLOSED, (open_yet, state(f, "L1A")))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", Q + 65)                                      # the condor's 195 and half of Ember's: 65 are left
    quiet(f.ic.force_square_off_all, "EOD")
    first = out(f, X) == [] and leg(f, "L1A").state == L_OPEN
    looks(f, 5)
    check("TC-STRK-0031 260 were sold by hand, the condor's 195 and a part of Ember's (65 are left): no order goes out, the 65 stay for Ember, and the leg is closed in the book at the user's price",
          first and out(f, X) == [] and k.net[X] == 65 and booked(f, "L1A", k.px[X], "EOD", "HAND"), (first, state(f, "L1A")))


def t_not_by_hand():
    f = adjusted(); k = f.kite
    e = Ember(f, X, stop=55.0)
    k.gtts[gtts(f, "L1A")[0]]["trigger"] = 1.0                     # (ours is out of the way)
    k.set_px(X, 54.9)                                              # Ember's own stop has fired, and its book does not know it yet
    assert e.gtt and k.net[X] == Q and e.qty == T
    f.n0, t0 = len(k.orders), k.clock.t
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0032 Ember's own stop has just fired and Ember's book does not show it yet: that sale is not the condor's, its 195 are sold at once",
          out(f, X) == [("SELL", X, Q)] and k.net[X] == 0 and booked(f, "L1A", 54.9, "EOD", "APP") and k.clock.t - t0 < 2 and not told(f, "not by the app"), (k.clock.t - t0, state(f, "L1A")))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.products[X] = -(Q + T)                                       # the user's own intraday (MIS) trade in the same option: Zerodha keeps it apart
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0033 an intraday trade of the user's own hides the lots in the sum: the condor's 195 are still there, and they are sold",
          out(f, X) == [("SELL", X, Q)] and k.net[X] == T and leg(f, "L1A").state == L_CLOSED and books(f)[0], (state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.positions_readable = False
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0034 the positions cannot be read: the condor's own 195 go out, once, as before", out(f, X) == [("SELL", X, Q)] and k.net[X] == T and leg(f, "L1A").state == L_CLOSED, state(f, "L1A"))

    f = adjusted(); k = f.kite
    Ember(f, X)
    k.behind = {X: T}                                              # the positions do not show the purchase yet
    px = leg(f, "L1A").sl - 0.5
    k.gtts[gtts(f, "L1A")[0]]["trigger"] = 1.0
    k.set_px(X, px)
    tick(f, "L1A", px)
    held = out(f, X) == [] and leg(f, "L1A").state == L_OPEN
    k.behind = None
    k.clock.t += 20
    tick(f, "L1A", px)
    check("TC-STRK-0035 the positions are behind and show only Ember's lots: the app does not take that for closed, and sells the 195 as soon as they show",
          held and out(f, X) == [("SELL", X, Q)] and k.net[X] == T and booked(f, "L1A", px, "SL", "APP") and books(f)[0], (held, state(f, "L1A"), books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    t0 = k.clock.t
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0037 nobody touched anything: one order for the condor's 195, at once, and no word",
          out(f, X) == [("SELL", X, Q)] and k.net[X] == T and k.clock.t - t0 < 2 and not f.alerts and books(f)[0], (k.clock.t - t0, state(f, "L1A"), books(f)))


def t_restart_after_the_order():
    f = adjusted(); k = f.kite
    Ember(f, X)
    f.ic._drive_exit = lambda *a: (_ for _ in ()).throw(KeyboardInterrupt())      # the app dies right after its sale was sent (and filled)
    try:
        quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
    except KeyboardInterrupt:
        pass
    sent = out(f, X) == [("SELL", X, Q)] and k.net[X] == T
    restart(f)
    k.clock.t += 90
    px = k.px[X]
    k.set_px(X, px + 5)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0039 the app is ended right after it has sold its 195, before it could book them: after the start that sale is found and booked, no second one and no waiting",
          sent and out(f, X) == [("SELL", X, Q)] and k.net[X] == T and booked(f, "L1A", px, "EOD", "APP") and books(f)[0], (sent, state(f, "L1A"), books(f)))


def t_later():
    f = adjusted(); k = f.kite
    Ember(f, X)
    k.hand(X, "SELL", Q)
    quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
    f.ember.qty = 0                                                # Ember is out as well, by an order of its own
    f.ember.ex.place_market_sell(X, T)
    f.ic.current_group().legs.pop("L1A"), f.ic._rt.pop("L1A")
    f.ic._pending_adjust["L1"] = 1
    k.clock.t += 60
    quiet(f.ic.process_due, int(time.time()))                      # the option is bought once more today
    Ember(f, X)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0036 the same option is bought again later that day: the user's old order does not count for it, its 195 are sold",
          out(f, X) == [("SELL", X, Q)] and k.net[X] == T and booked(f, "L1A", k.px[X], "EOD", "APP"), state(f, "L1A"))


def t_part_bought():
    f = A.fleet(Kite(F.prices())); k = f.kite
    k.clock.t = time.time()
    f.alerts = []
    ICM.record_alert = lambda code, msg="", **kw: f.alerts.append((code, msg))
    Ember(f, W)
    k.partial_once[W] = 65                                         # the wing's purchase fills only 65 of 195, the rest is cancelled: the entry is undone
    ok = quiet(f.ic_enter)
    check("TC-STRK-0038 a wing is bought only in part (65 of 195) and the entry is undone, Ember holds the same option: only those 65 are sold again",
          not ok and out(f, W) == [("BUY", W, Q), ("SELL", W, 65)] and k.net[W] == T, (ok, out(f), k.net))


# ── found by the review of the change (TC-STRK-0230…0239) ───────────────────
def unconfirmed(tigris, late, seen=65):
    """The sale of L1 fills `seen` and rests, and the app's order to take it off is not confirmed. late: it fills completely
    1 while the user is told that it "could not be confirmed", 2 after the app has looked once more;
    None = it goes on resting, "dark" = it does, and can no longer be read."""
    f = A.fleet(Kite(F.prices())); k = f.kite
    k.clock.t = time.time()
    f.alerts, f.looks = [], 0
    if tigris:
        quiet(f.ts_enter)
    k.cancel_ok = False
    k.partial_once[S] = seen or 1
    real = k._new_order

    def place(s, *a, **kw):
        oid = real(s, *a, **kw)
        if s == S and not seen and not f.looks:                    # (nothing of it is filled)
            o = k.orders[-1]
            k.net[S] += o["filled_quantity"]
            o.update(filled_quantity=0, pending_quantity=Q, average_price=0.0)
            f.looks = -1
        return oid
    k._new_order = place

    def fills():
        o = next(o for o in k.orders if o["tradingsymbol"] == S and o["status"] == "OPEN" and o["quantity"] == Q)
        k.net[S] -= o["pending_quantity"]
        o.update(status="COMPLETE", filled_quantity=Q, pending_quantity=0, average_price=k.px[S])

    def said(code, msg="", **kw):
        f.alerts.append((code, msg))
        if late == 1 and "could not be confirmed filled OR cancelled" in msg and S in msg:
            fills()
        if late == "dark" and "could not be confirmed filled OR cancelled" in msg and S in msg:
            oid, read = k.orders[-1]["order_id"], k.get_order_fill
            k.get_order_fill = lambda o: {} if str(o) == oid else read(o)
    ICM.record_alert = said
    unwind = f.ic._unwind_after_dead
    f.ic._unwind_after_dead = lambda lid: (fills() if late == 2 else None, unwind(lid))[1]
    f.n0 = len(k.orders)
    f.ok = quiet(f.ic_enter)
    k.cancel_ok = True
    del k._new_order
    return f


def t_entry_unconfirmed():
    for tigris in (False, True):
        who = "Tigris is short of the same strike" if tigris else "alone in the strike"
        f = unconfirmed(tigris, 1); k = f.kite
        check(f"TC-STRK-0230 {who}: the sale of L1 fills 65 of 195, cannot be taken off for sure, and fills completely while the user is told: the app looks once more, sees it, and the condor is in (no part of the short is left without a wing)",
              f.ok and k.net[S] == -Q - (T if tigris else 0) and k.net[W] == Q and len(gtts(f, "L1")) == 1 and books(f)[0]
              and not [c for c in f.crit if "No live position is open" in c], (f.ok, k.net, f.crit, books(f)))

        f = unconfirmed(tigris, 2); k = f.kite
        left = k.net[S] + (T if tigris else 0)
        check(f"TC-STRK-0231 {who}: …or it fills after that second look: never a short without its wing, and never more bought back than the condor's own",
              not f.ok and left <= 0 and k.net[W] >= -left and sum(q for t, s, q in out(f, S) if t == "BUY") == (65 if tigris else Q), (f.ok, k.net, out(f)))
        page = [c for c in f.crit if "LIVE entry failed" in c]
        check(f"TC-STRK-0231b {who}: …and the report never says that no live position is open: it names L1 to be checked in Kite",
              len(page) == 1 and "No live position is open" not in page[0] and f"L1 SELL {S}" in page[0].split("NOT confirmed closed")[-1], f.crit)

        for seen in (65, 0):
            f = unconfirmed(tigris, None, seen); k = f.kite
            page = [c for c in f.crit if "LIVE entry failed" in c]
            check(f"TC-STRK-0232 {who}: the sale shows {seen} filled and goes on resting, nobody can take it off: only those {seen} are bought back, its wing is kept (the rest can still fill), the other wing is sold, and the user is told",
                  not f.ok and k.net[S] == (-T if tigris else 0) and out(f, S) == [("SELL", S, Q)] + ([("BUY", S, 65)] if seen else []) and k.net[W] == Q
                  and not k.net.get(F.W_IC_PE) and told(f, W, "KEPT on purpose") and len(page) == 1 and "No live position is open" not in page[0], (f.ok, k.net, out(f), f.crit))
        f = unconfirmed(tigris, "dark"); k = f.kite
        check(f"TC-STRK-0232b {who}: …and at the second look that order cannot be read at all: the 65 that were seen still count, they are bought back and no more, and the wing is kept",
              not f.ok and out(f, S) == [("SELL", S, Q), ("BUY", S, 65)] and k.net[S] == (-T if tigris else 0) and k.net[W] == Q, (f.ok, k.net, out(f)))


def t_few_unreadable():
    def first():
        f = adjusted(); k = f.kite
        Ember(f, X)
        k.hand(X, "SELL", Q + 65)                                  # 65 are left, and nothing proves whose
        k.book_down = True
        return f, k

    def look(f, gap=20, blind=False):
        f.kite.clock.t += gap
        f.kite.positions_readable = not blind
        quiet(f.ic.process_due, int(time.time()) + 90)
        f.kite.positions_readable = True
    f, k = first()
    quiet(f.ic.force_square_off_all, "EOD")
    look(f, blind=True)
    check("TC-STRK-0233 the account was just seen to have only 65 of the 195, and at the next look the positions cannot be read once: still nothing is sent (never a naked short), the leg stays open",
          out(f, X) == [] and k.net[X] == 65 and leg(f, "L1A").state == L_OPEN, state(f, "L1A"))
    for _ in range(5):
        look(f)
    check("TC-STRK-0233b …and the two minutes go on from the first look: then it is closed in the book, no order",
          out(f, X) == [] and k.net[X] == 65 and leg(f, "L1A").state == L_CLOSED, state(f, "L1A"))

    f, k = first()
    reads, short = k.get_open_positions_or_none, [0]

    def second_fails():
        if short[0]:
            return None
        rows = reads()
        short[0] += 1 if k.clock.t > k.t0 else 0                   # (the first look has paused once: from now on it fails)
        return rows
    k.t0 = k.clock.t
    k.get_open_positions_or_none = second_fails
    quiet(f.ic.force_square_off_all, "EOD")
    del k.get_open_positions_or_none
    check("TC-STRK-0233c …or the read fails a second after the shortage was seen: the same, nothing is sent", short[0] and out(f, X) == [] and leg(f, "L1A").state == L_OPEN, (short, state(f, "L1A")))

    f, k = first()
    k.hand(X, "BUY", Q + 65)                                       # (the lots are there after all)
    k.behind = {X: 65}
    quiet(f.ic.force_square_off_all, "EOD")
    k.behind = None
    for _ in range(4):
        look(f, blind=True)
    held = out(f, X) == [] and leg(f, "L1A").state == L_OPEN
    for _ in range(3):
        look(f, blind=True)
    check("TC-STRK-0233d seen short once, and then the positions stay unreadable for more than two minutes: the 195 go out as they did before, the leg is not left unsold for good, and the user is told",
          held and out(f, X) == [("SELL", X, Q)] and k.net[X] == T and leg(f, "L1A").state == L_CLOSED and len(told(f, X, "cannot be read", "all 195")) == 1, (held, state(f, "L1A"), f.alerts))


def t_few_words():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", Q + 65)                                       # 65 are left: Tigris's
    k.cancel_gtt(gtts(f, "L1")[0])
    k.px[S] = 137.0
    tick(f, "L1", 138.0)
    say = told(f, S, "Kite shows only 65 of the 195")
    check("TC-STRK-0234 the sold leg and too few lots in the account: the user is NOT told to buy the short by hand (those are Tigris's lots), but to look first whether the leg is still open",
          out(f) == [] and len(say) == 1 and "BUY the short first" not in say[0] and "Do not buy it back by hand" in say[0] and AW.kind_of("IC_EXIT_STUCK", say[0]) == "mismatch", f.alerts)
    f = fleet(); k = f.kite
    app_refused(k, S)
    quiet(f.ic.force_square_off_all, "EOD")
    del k._new_order
    k.reject.clear()
    check("TC-STRK-0234b …a buy-back that the broker refuses still says how to close it by hand", len(told(f, S, "BUY the short first")) == 1, f.alerts)


def t_few_price_back():
    f = adjusted(); k = f.kite
    Ember(f, X)
    k.behind = {X: T}                                              # the positions do not show the purchase yet
    px = leg(f, "L1A").sl - 0.5
    k.gtts[gtts(f, "L1A")[0]]["trigger"] = 1.0
    k.set_px(X, px)
    tick(f, "L1A", px)
    held = out(f, X) == [] and leg(f, "L1A").state == L_OPEN
    k.behind = None
    k.clock.t += 20
    k.set_px(X, px + 3)                                            # the price is back above the stop: no price asks for the exit any more
    tick(f, "L1A", px + 3)
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0235 the positions were behind when the price was at the stop, and the price goes back: the app itself looks again and closes the 195 (their stop order is off already), the leg does not stay without a stop",
          held and out(f, X) == [("SELL", X, Q)] and k.net[X] == T and booked(f, "L1A", px + 3, "SL", "APP") and books(f)[0], (held, state(f, "L1A"), books(f)))

    f = fleet(); k = f.kite
    k.hand(S, "BUY", Q + 65)
    k.cancel_gtt(gtts(f, "L1")[0])
    k.px[S] = 137.0
    tick(f, "L1", 138.0)
    k.px[S] = 120.0
    for _ in range(2):
        k.clock.t += 30
        tick(f, "L1", 120.0)
        quiet(f.ic.process_due, int(time.time()) + 90)
    open_yet = leg(f, "L1").state == L_OPEN
    for _ in range(3):
        k.clock.t += 30
        quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0235b the user bought back 260 by hand (65 are left, Tigris's) and the price goes back: after the two minutes the app has promised, the sold leg is closed in the book as its stop, no order, and what follows a stop follows (the adjustment)",
          open_yet and out(f, S) == [] and k.net[S] == -65 and leg(f, "L1").state == L_CLOSED and leg(f, "L1").exit_reason == "SL"
          and "L1A" in f.ic.current_group().legs, (open_yet, state(f, "L1")))

    f = fleet(); k = f.kite
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0235c nothing was touched: that look closes nothing", out(f) == [] and len(f.ic.current_group().open_legs()) == 4 and not f.alerts, (out(f), f.alerts))


def t_fired_and_resting():
    for tigris in (True, False):
        f = fleet(tigris=tigris); k = f.kite
        gid = gtts(f, "L1")[0]
        k.fire[S] = 160.0                                          # a jump over the stop and over its limit (144.65): its order rests
        t0 = k.clock.t
        tick(f, "L1", 160.0)
        check(f"TC-STRK-0236 {'Tigris is short of the same strike' if tigris else 'alone in the strike'}: the stop fires while it is taken off, with the price past its limit: the app goes on with THAT order at once (no 3 looks of the monitor), none is sent beside it",
              k.gtts[gid]["status"] == "triggered" and out(f, S) == [] and k.net[S] == (-T if tigris else 0) and k.clock.t - t0 <= 12 and booked(f, "L1", 160.0, "SL", "GTT")
              and "L2" in f.ic._pending_mtc and books(f)[0], (k.clock.t - t0, state(f, "L1"), books(f)))
        quiet(f.ic_sweep)
        check("TC-STRK-0236b …and the monitor books nothing a second time", len(f.closes) == 1 and out(f, S) == [] and books(f)[0], (f.closes, books(f)))

    f = adjusted(); k = f.kite
    Ember(f, X)
    px = leg(f, "L1A").sl - 10
    k.fire[X] = px
    tick(f, "L1A", px)
    check("TC-STRK-0236c the same with the bought leg, Ember holds the same option", out(f, X) == [] and k.net[X] == T and booked(f, "L1A", px, "SL", "GTT") and books(f)[0], (state(f, "L1A"), books(f)))

    f = fleet(); k = f.kite
    k.fire[S], k.modify_ok, k.cancel_ok = 160.0, False, False      # its order can be neither changed nor taken off
    tick(f, "L1", 160.0)
    check("TC-STRK-0236d …its order can be neither re-priced nor taken off: nothing is sent beside it, the leg stays open",
          out(f, S) == [] and leg(f, "L1").state == L_OPEN and k.net[S] == -Q - T, state(f, "L1"))
    k.modify_ok = k.cancel_ok = True
    tick(f, "L1", 160.0)
    check("TC-STRK-0236e …and the next price finishes that order", out(f, S) == [] and k.net[S] == -T and booked(f, "L1", 160.0, "SL", "GTT") and books(f)[0], (state(f, "L1"), books(f)))


def t_other_just_left():
    for late in (0, 3, 8):
        f = adjusted(); k = f.kite
        e = Ember(f, X, qty=65)
        k.hand(X, "SELL", 130)                                     # 130 are left: 65 of Ember, 65 of the condor
        k.clock.t += 300
        was = k.net[X]
        e.ex.place_market_sell(X, 65)                              # Ember is out in the same moment, and its book says so
        e.qty = 0
        until, reads, t0 = k.clock.t + late, k.get_open_positions_or_none, k.clock.t

        def behind():
            k.behind = {X: was} if k.clock.t < until else None
            return reads()
        k.get_open_positions_or_none = behind
        quiet(f.ic.force_square_off_all, "EOD")
        took = k.clock.t - t0
        k.clock.t += 30
        quiet(f.ic.process_due, int(time.time()) + 90)
        del k.get_open_positions_or_none
        check(f"TC-STRK-0237 the user sold 130 by hand, Ember sells its 65, and the condor exits in the same moment; the positions show Ember's sale {late} seconds later: the condor sells only the 65 that are left, never a naked short",
              out(f, X)[1:] == [("SELL", X, 65)] and not k.net[X] and leg(f, "L1A").state == L_CLOSED and took <= 15, (took, state(f, "L1A")))

    f = adjusted(); k = f.kite
    k.hand(X, "SELL", 130)
    k.clock.t += 300
    f.n0, t0 = len(k.orders), k.clock.t
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-STRK-0238 the user sold 130 by hand some minutes ago and nobody else was there: the other 65 are sold at once, as before",
          out(f, X) == [("SELL", X, 65)] and not k.net[X] and k.clock.t - t0 < 2 and leg(f, "L1A").state == L_CLOSED, (k.clock.t - t0, state(f, "L1A")))

    f = adjusted(); k = f.kite
    k.hand(X, "SELL", 65)                                          # 130 are left
    k.clock.t += 300
    k.partial_once[X], k.modify_ok = 65, False
    f.n0 = len(k.orders)
    quiet(f.ic._close_leg, "L1A", reason="SL", force=True)         # 65 of them go, 65 are left
    k.modify_ok = True
    k.orders[-1]["exchange_update_timestamp"] = int(k.clock.t)     # (Kite: the time of the last change of the order)
    k.behind = {X: 130}                                            # …and the positions do not show that yet
    until, reads = k.clock.t + 5, k.get_open_positions_or_none

    def behind_own():
        k.behind = {X: 130} if k.clock.t < until else None
        return reads()
    k.get_open_positions_or_none = behind_own
    quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
    del k.get_open_positions_or_none
    check("TC-STRK-0239 65 were sold by hand, the app's own order for the other 130 fills only 65, and the positions do not show that yet at the next try: it sells the 65 that are left, not 130 again",
          [q for _, _, q in out(f, X)] == [130, 65] and not k.net[X], state(f, "L1A"))


def timed(f):
    """A cancelled order carries the time of that change, as in Kite. -> the seconds from the last cancel to the order after it"""
    k, ids = f.kite, []
    real = k.cancel_order

    def cancel(oid, *a, **kw):
        r = real(oid, *a, **kw)
        for o in k.orders:
            if str(o["order_id"]) == str(oid):
                o["exchange_update_timestamp"] = int(k.clock.t)
                ids.append(k.clock.t)
        return r
    k.cancel_order = cancel
    return lambda: k.orders[-1]["exchange_timestamp"] - int(ids[-1]) if ids else None


def t_own_part_fill():
    for sid in ("IC_V2", "IC_V4"):
        f = fleet(sid, tigris=False); k = f.kite
        gap = timed(f)
        k.partial_once[S], k.modify_ok = 65, False
        k.set_px(S, 138.0)                                         # its stop fires, 65 of 195 are bought back, the rest rests
        fired = k.net[S]
        quiet(f.ic._short_stop_path, leg(f, "L1"), None, None, True)
        check(f"TC-STRK-0317 {sid}, alone in the strike: the stop order buys back only 65 of the 195 and the rest of it is taken off: the other 130 are bought back at once, the short does not stay open 10 seconds more",
              fired == -130 and out(f, S) == [("BUY", S, 130)] and not k.net[S] and gap() is not None and gap() <= 1 and leg(f, "L1").state == L_CLOSED, (fired, gap(), state(f, "L1")))

    f = fleet(tigris=False); k = f.kite
    gap = timed(f)
    for g in list(gtts(f, "L1")):
        k.cancel_gtt(g)
    f.ic._rt["L1"]["gtt_ids"] = []
    k.partial_once[S], k.modify_ok = 65, False
    got = [quiet(f.ic._flatten_live, leg(f, "L1"), reason="UNWIND", force=True)[0] for _ in range(2)]
    check("TC-STRK-0318 a failed entry is undone, alone in the strike: the first of the two tries buys back 65 of the 195, the second one the other 130 at once",
          got == ["FAIL", "FLAT"] and out(f, S) == [("BUY", S, 195), ("BUY", S, 130)] and not k.net[S] and gap() is not None and gap() <= 1, (got, gap(), out(f, S), k.net[S]))

    def second_try(late, entered=None, listed=True, by_hand=65):
        """The user has sold 65 of L1A; the app's own order for the rest fills 65; the positions show that only `late` seconds after the next try has begun."""
        f = adjusted(); k = f.kite
        gap = timed(f)
        if by_hand:
            k.hand(X, "SELL", by_hand)
            if not listed:
                k.orders.pop()                                     # (Kite lists only the orders of today)
        if entered:
            f.ic._rt["L1A"]["entry_ts"] = int(k.clock.t) - entered
        k.clock.t += 300
        k.partial_once[X], k.modify_ok = 65, False
        f.n0, was = len(k.orders), k.net[X]
        quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
        k.modify_ok = True
        until, reads = k.clock.t + late, k.get_open_positions_or_none

        def behind():
            k.behind = {X: was} if k.clock.t < until else None
            return reads()
        k.get_open_positions_or_none = behind
        quiet(f.ic._close_leg, "L1A", reason="SL", force=True)
        del k.get_open_positions_or_none
        return f, [q for _, _, q in out(f, X)], gap()

    f, sent, gap = second_try(8)
    check("TC-STRK-0319 65 were sold by hand today, the app's own order fills 65 of the other 130, and the positions show that 8 seconds later: the app waits for it and sells the 65 that are left, never a naked short",
          sent == [130, 65] and not f.kite.net[X], (sent, gap, state(f, "L1A")))
    f, sent, gap = second_try(2, entered=86400, listed=False)
    check("TC-STRK-0320 the same with a leg from yesterday, and the sale by hand was yesterday too (Kite does not list it any more): a short second look, and only the 65 that are left are sold",
          sent == [130, 65] and not f.kite.net[X] and gap <= 4, (sent, gap, state(f, "L1A")))
    f, sent, gap = second_try(8, by_hand=0)
    check("TC-STRK-0321 nobody sold by hand, the app's own order fills 65 of the 195, and the positions do not show that yet: the other 130 go out at once, not the 195 again",
          sent == [195, 130] and not f.kite.net[X] and gap <= 1, (sent, gap, state(f, "L1A")))


def unnamed_for(f, gid, seconds, listed=True):
    """For so long from now Kite does not say which order the fired stop `gid` has placed (listed=False: nor shows that order)."""
    k, until = f.kite, f.kite.clock.t + seconds
    own = k.gtts[gid]["orders"][0]["result"]["order_result"]["order_id"]
    rows, book = k._gtt_rows, k.get_orders

    def late():
        got = rows()
        for r in got:
            if str(r["id"]) == str(gid) and k.clock.t < until:
                r["orders"] = [dict(r["orders"][0], result=None)]
        return got
    k._gtt_rows = late
    if not listed:
        k.get_orders = lambda: [o for o in book() if o["order_id"] != own or k.clock.t >= until]
    return own


def order(f, oid):
    o = next(o for o in f.kite.orders if o["order_id"] == oid)
    return o["status"], o["price"]


def velvet(f, stop):
    """Velvet is short of the same strike with the same quantity, and has its own stop order. -> (GTT id, its book)"""
    ex, book = A.facade(f.kite, "VET_V1"), {S: -Q}
    quiet(ex.place_sell_entry, S, 1, Q)
    BT.LEDGER.unclaim("VET_V1")                                    # (the sale was a while ago)
    f.velvet = lambda: {s: q for s, q in book.items() if q}        # (the ledger keeps no reference)
    BT.LEDGER.register("VET_V1", f.velvet)
    gid = quiet(ex.place_gtt_sl_only_short, symbol=S, qty=Q, sl_price=stop, limit_buffer=1.02)
    f.n0 = len(f.kite.orders)
    return gid, book


def t_unnamed_and_foreign():
    f = fleet(tigris=False); k = f.kite
    gid, px = gtts(f, "L1")[0], leg(f, "L1").sl + 0.5
    mine = k._new_order(S, "BUY", Q, 50.0, src="HAND")
    f.n0 = len(k.orders)
    k.set_px(S, px)                                                # the stop fires and is filled
    own = unnamed_for(f, gid, 2)
    tick(f, "L1", px)
    first = out(f) == [] and order(f, mine) == ("OPEN", 50.0) and not k.net[S]
    k.clock.t += 20
    quiet(f.ic_sweep)
    check("TC-STRK-0322 the sold leg's stop has bought it back, Kite does not name that order yet, and the user's own order to buy 195 at 50 rests in the same option: the app does not touch the user's order, "
          "the account is flat, and the leg is booked at its stop's own order", first and order(f, mine) == ("OPEN", 50.0) and out(f, S) == [] and not k.net[S]
          and booked(f, "L1", k.orders[f.n0]["average_price"], "SL", "GTT") and f.ic._rt["L1"]["exit_order_id"] == own, (first, order(f, mine), own, state(f, "L1")))

    f = fleet(tigris=False); k = f.kite
    theirs, book = velvet(f, leg(f, "L1").sl - 1)
    gid = gtts(f, "L1")[0]
    px = max(g["limit"] for g in k.gtts.values() if g["symbol"] == S) + 5
    k.set_px(S, px)                                                # a gap over both limits: both stops have fired, both orders rest
    own, other = unnamed_for(f, gid, 2, listed=False), k.gtts[theirs]["orders"][0]["result"]["order_result"]["order_id"]
    was = order(f, other)
    tick(f, "L1", px)
    check("TC-STRK-0323 a gap over the limits of two stop orders in one option (the condor's and Velvet's, 195 each), and Kite does not show the condor's own order yet: Velvet's order is not touched, nothing is sent, the leg stays open",
          was[0] == "OPEN" and order(f, other) == was and out(f) == [] and k.net[S] == -2 * Q and leg(f, "L1").state == L_OPEN, (was, order(f, other), state(f, "L1")))
    k.clock.t += 3
    tick(f, "L1", px)
    check("TC-STRK-0324 ...three seconds later Kite names it: at the next price the app goes on with the condor's OWN order and buys its 195 back once; Velvet's short, and its order that still rests, stay as they are",
          order(f, own)[0] == "COMPLETE" and order(f, other) == was and out(f) == [] and k.net[S] == -Q and booked(f, "L1", px, "SL", "GTT")
          and f.ic._rt["L1"]["exit_order_id"] == own, (order(f, own), order(f, other), state(f, "L1")))

    for n, how in (("0325", "an ordinary stop of a leg in two parts"), ("0326", "a forced exit at the end of the day")):
        two = n == "0325"
        f = fleet(tigris=False, freeze=130 if two else 1800); k = f.kite
        gid, qty, px = gtts(f, "L1")[0], 130 if two else Q, leg(f, "L1").sl + 0.5
        mine = k._new_order(S, "BUY", qty, 50.0, src="HAND")
        if two:
            k.gtts[gtts(f, "L1")[1]]["trigger"] = 999.0            # (only the first part's stop fires)
        f.n0 = len(k.orders)
        k.set_px(S, px)
        unnamed_for(f, gid, 2)
        k.behind = {S: -Q}                                         # the positions do not show that purchase yet
        reads, until = k.get_open_positions_or_none, k.clock.t + 2

        def behind():
            k.behind = k.behind if k.clock.t < until else None
            return reads()
        k.get_open_positions_or_none = behind
        quiet(f.ic._short_stop_path, leg(f, "L1"), None, None, False) if two else quiet(f.ic.force_square_off_all, "EOD")
        check(f"TC-STRK-{n} {how}, the fired stop names its order 2 seconds late, and the user's own order to buy {qty} at 50 rests in the option: the app waits for the name, the user's order is not touched, nothing is bought twice",
              order(f, mine) == ("OPEN", 50.0) and out(f, S) == ([("BUY", S, 65)] if two else []) and not k.net[S] and leg(f, "L1").state == L_CLOSED, (order(f, mine), state(f, "L1")))


def left_behind(sid):
    """The condor closes for the day, and the stop order of L1 cannot be taken off. -> (fleet, GTT id)"""
    for name in ("_KILL_NOW", "_KILL_READ", "_KILL_TRIED"):
        getattr(BT, name).clear()
    f = fleet(sid, tigris=False)
    k, gid = f.kite, gtts(f, "L1")[0]
    real = k.cancel_gtt

    def stuck(g):
        if str(g) == str(gid):
            raise RuntimeError("relay timeout")
        return real(g)
    k.cancel_gtt = stuck
    quiet(f.ic.force_square_off_all, "MTM")
    del k.cancel_gtt
    assert f.ic.current_group().state == G_CLOSED and not k.net[S] and f.ic._gtt_kill.ids() == [gid], (f.ic.current_group().state, k.net, f.ic._gtt_kill.ids())
    return f, gid


def run_on(f, seconds, start=0, job=True):
    """The app runs on, its clock included: the REAL step of the condor's engine every 5 seconds, and the REAL job of the broker check every 45.
    start: so many seconds have gone by already. -> after how many seconds the strike was free for others (None: it is not)"""
    real, real_kite, t0 = time.time, (RC.now_ts, RC.trade_kite, EF.get_executor_for_strategy), time.time()
    day = IE.now_ist().replace(hour=11, minute=0, second=0, microsecond=0)
    eng = IE.ICEngine(f.ic, types.SimpleNamespace(get_data_kite=lambda: None, is_data_ready=lambda: True, is_ready=lambda: True, get_kite=lambda: None))
    eng._poll_ltps = lambda *a, **kw: None
    RC.trade_kite, EF.get_executor_for_strategy = (lambda: None), (lambda sid: f.ic.executor)
    try:
        for s in range(start, start + seconds, 5):
            time.time = lambda s=s: t0 + s
            quiet(eng._step, day + timedelta(seconds=s))
            if job and s % 45 == 0:
                RC.now_ts = lambda s=s: int((day + timedelta(seconds=s)).timestamp())
                quiet(RC.recon_job)
            if not any(BT.open_block(S, sid, side) for sid, side in OTHERS):
                return s - start
    finally:
        time.time = real
        RC.now_ts, RC.trade_kite, EF.get_executor_for_strategy = real_kite
    return None


OTHERS = (("VET_V1", "SELL"), ("EMC_V1", "BUY"), ("TMA_V2", "SELL"))


def t_left_when_closed():
    RC.trading_day = MH.is_trading_day = lambda d: True
    for sid in ("IC_V2", "IC_V4"):
        f, gid = left_behind(sid)
        before = [gid in str(BT.open_block(S, o, side)) for o, side in OTHERS]
        f.kite.gtts[gid]["status"] = "deleted"                     # the user has deleted it in Kite, as he was told
        took = run_on(f, 600)
        check(f"TC-STRK-0313 {sid}: a stop order of the closed condor could not be taken off, so its strike was refused to the others; the user deletes it in Kite: within four minutes the strike is free "
              "for Velvet, Ember and Timberwolf, without a new condor", before == [True] * 3 and took is not None and took <= 240, (before, took, BT._KILL_NOW))

        f, gid = left_behind(sid)
        k = f.kite
        took = run_on(f, 600)
        k.set_px(S, 400.0)                                         # where that stop order would have bought 195
        check(f"TC-STRK-0314 {sid}: ...or nobody touches it: the app takes it off itself within four minutes, the strike is free, and it never buys anything",
              took is not None and took <= 240 and not k.active_gtts() and not k.net[S] and out(f, src="GTT") == [], (took, k.active_gtts(), k.net))
        reads = []
        real = k.get_gtt_status
        k.get_gtt_status = lambda g: reads.append(g) or real(g)
        quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True)     # what the next condor does first
        check(f"TC-STRK-0315 {sid}: ...the condor's own list still has it then; its next look finds it gone and is done, the strike stays free", not len(f.ic._gtt_kill) and len(reads) == 1
              and not any(BT.open_block(S, o, side) for o, side in OTHERS), (f.ic._gtt_kill.ids(), reads))

    f, gid = left_behind("IC_V2")
    f.kite.cancel_gtt_verified = lambda g, retries=4: False
    took = run_on(f, 900)
    del f.kite.cancel_gtt_verified
    went = run_on(f, 300, start=900)
    check("TC-STRK-0316 Zerodha does not take it off for a quarter of an hour: the strike stays refused all that time (the order could still buy), and is free within a minute of the first time it works",
          took is None and went is not None and went <= 60 and not f.kite.active_gtts(), (took, went, f.kite.active_gtts()))


if __name__ == "__main__":
    for fn in (t_short_stop, t_bought_leg, t_forced, t_forced_resting_and_unnamed, t_two_slices, t_counted_once, t_rearm, t_late_retry_stop, t_morning, t_then, t_as_before,
               t_by_hand, t_part, t_whole_line, t_not_by_hand, t_restart_after_the_order, t_later, t_part_bought,
               t_entry_unconfirmed, t_few_unreadable, t_few_words, t_few_price_back, t_fired_and_resting, t_other_just_left, t_own_part_fill, t_unnamed_and_foreign, t_left_when_closed):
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
    print("\nALL CONDOR SAME-STRIKE CHECKS PASSED")
