# backend/app/engine/ic/test_ic_exit_again.py
#
# ── EXIT_AGAIN_20270102 ── (TD-460, DEF-493) Icarus and Icefield on LIVE: Zerodha refuses the order that closes a leg. Its stop order
# is off by then, so the exit is asked again until it is done, also when the price has gone back. Before, only the next touch of the
# same price asked again: a sold option stayed open without a stop order at Zerodha. The REAL condor manager and its stop monitor
# behind the real order facade on the Fleet's one Kite-shaped account (as test_ic_adjust_part.py).
#   TC-EXAG-0001…0009  one order is refused: each kind of exit
#   TC-EXAG-0010…0019  refused for longer: how often it is tried, what the user is told, the evening
#   TC-EXAG-0020…0029  a part is filled, an order hangs, the stop order stays or has fired
#   TC-EXAG-0030…0039  a restart, a close by hand or KILL in between; what follows the exit
# Run:  python3 scripts/run_suites.py backend/app/engine/ic/test_ic_exit_again.py
import sys
from datetime import timedelta
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_ic_adjust_part as AP                                   # noqa: E402
import test_ic_same_strike as SS                                   # noqa: E402
from app.engine.ic import ic_group_manager as ICM                  # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_CLOSED, L_OPEN  # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402

FAILS = []
S, P, X, Q = AP.S, AP.P, AP.X, AP.Q                                # the sold call and put, the adjustment's option, 195 units of each leg
quiet, leg, out = AP.quiet, AP.leg, AP.out


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:900]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def refuse(f, sym, txn, n=1, why="Too many requests"):
    """Zerodha refuses the app's next n orders of this kind. f.tries = when the app sent one."""
    k, real = f.kite, f.kite._new_order
    f.tries, f.left = [], n

    def order(s, t, *a, **kw):
        if s == sym and t == txn and kw.get("src", "APP") == "APP":
            f.tries.append(k.clock.t)
            if f.left > 0:
                f.left -= 1
                raise RuntimeError(why)
        return real(s, t, *a, **kw)
    k._new_order = order


class Clock:
    """The time module as the condor manager sees it, on the test's clock."""

    def __init__(self, f):
        self.time = lambda: f.kite.clock.t

    def __getattr__(self, name):
        return getattr(time, name)


def ready(f):
    """One clock for all, the real pause between two tries, no adjustments from here on, and the messages are kept."""
    f.kite.clock.t = f.t
    ICM.time, ICM._EXIT_RETRY_BACKOFF_S, BT.INTENT_CLOCK = Clock(f), 20, lambda: f.kite.clock.t
    f.ic._schedule_adjust = lambda *a, **kw: None
    f.told = []
    ICM.notify_critical = lambda d: f.told.append(d["message"])
    return f


def begin(sid="IC_V2", mtc=True, **kw):
    """The call L1 was stopped. The put L2 waits for its move to cost (mtc) or keeps its stop. No adjustment."""
    ICM.time = time
    f = AP.begin(sid, **kw)
    f.ic._pending_adjust.clear()
    if not mtc:
        f.ic._pending_mtc.clear()
    return ready(f)


def with_adj():
    """The adjustment buy L1A is a leg: bought at 60, stop 42, target 120. L2 keeps its stop."""
    ICM.time = time
    f = AP.begin()
    f.ic._pending_mtc.clear()
    AP.buy(f, None)
    return ready(f)


def run(f, seconds=60, step=5):
    """The engine's looks: what is due, each open leg's price, and the stop monitor."""
    for _ in range(seconds // step):
        f.kite.clock.t += step
        f.t = int(f.kite.clock.t)
        quiet(f.ic.process_due, f.t)
        g = f.ic.current_group()
        for l in list(g.open_legs()) if g else ():
            quiet(f.ic.on_tick, f.ic._rt[l.leg_id]["token"], f.kite.px[l.symbol])
        quiet(f.icmon._sweep)


def touch(f, lid, px, back):
    """The price touches `px` at one look of the engine, and is `back` at the next one."""
    l = leg(f, lid)
    f.kite.px[l.symbol] = px
    quiet(f.ic.on_tick, f.ic._rt[lid]["token"], px)
    f.kite.px[l.symbol] = back


def stops(f, sym):
    return [(g["side"], g["qty"], g["trigger"]) for g in f.kite.active_gtts() if g["symbol"] == sym]


def t_each_kind():
    for sid in ("IC_V2", "IC_V4"):
        for then in ("stays over cost", "goes back under cost"):
            f = begin(sid); k, l2 = f.kite, leg(f, "L2")
            k.set_px(P, l2.entry_price * 1.1)
            refuse(f, P, "BUY")
            run(f, 5)
            check(f"TC-EXAG-0001 {sid}: the put is at its cost a minute after the call's stop, and Zerodha refuses to buy it back: it is open, its stop order is off",
                  l2.state == L_OPEN and not stops(f, P) and len(f.tries) == 1, (l2, stops(f, P), f.tries))
            if then != "stays over cost":
                k.set_px(P, l2.entry_price * 0.9)
            run(f, 30)
            check(f"TC-EXAG-0002 {sid}: ...the price {then}: the app buys it back half a minute later, once", l2.state == L_CLOSED and l2.exit_reason == "MTC_MARKET_OUT"
                  and k.net[P] == 0 and len(f.tries) == 2, (l2, k.net, f.tries))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    refuse(f, P, "BUY")
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    run(f, 30)
    check("TC-EXAG-0003 the put touches its stop, the order is refused and the price goes back: it is bought back all the same, as a stop", l2.state == L_CLOSED and l2.exit_reason == "SL"
          and k.net[P] == 0 and len(f.tries) == 2, (l2, k.net, f.tries, stops(f, P)))

    for what, px in (("SL", 41.0), ("TP", 121.0)):
        f = with_adj(); k, a = f.kite, leg(f, "L1A")
        refuse(f, X, "SELL")
        touch(f, "L1A", px, 60.0)
        run(f, 30)
        check(f"TC-EXAG-0004 the adjustment touches its {'stop' if what == 'SL' else 'target'}, the sale is refused and the price goes back: it is sold all the same",
              a.state == L_CLOSED and a.exit_reason == what and k.net[X] == 0 and len(f.tries) == 2, (a, k.net, f.tries, stops(f, X)))

    f = begin(); k, l2 = f.kite, leg(f, "L2")                      # under cost: the stop is to be moved, and neither the new stop order nor the order is taken
    place = f.ic.executor.place_gtt_sl_only_short

    def no_stop(*a, **kw):
        raise RuntimeError("Too many requests")
    f.ic.executor.place_gtt_sl_only_short = no_stop
    refuse(f, P, "BUY")
    run(f, 5)
    f.ic.executor.place_gtt_sl_only_short = place
    run(f, 30)
    check("TC-EXAG-0005 the stop order at cost is refused, and the order that closes the put instead too: it is bought back half a minute later", l2.state == L_CLOSED
          and l2.exit_reason == "MTC_MARKET_OUT" and k.net[P] == 0 and not stops(f, P), (l2, k.net, stops(f, P)))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    run(f, 60)
    check("TC-EXAG-0006 nothing is refused: one order, and nothing is asked again", l2.state == L_CLOSED and out(f, P) == [("BUY", P, Q)], out(f, P))


def t_longer():
    f = begin(); k, l2 = f.kite, leg(f, "L2")
    k.set_px(P, l2.entry_price * 1.1)
    refuse(f, P, "BUY", 10 ** 6)
    run(f, 600)
    gaps = [round(b - a) for a, b in zip(f.tries, f.tries[1:])]
    check("TC-EXAG-0010 refused for ten minutes: the app tries every 20 seconds, not at every look", 25 <= len(f.tries) <= 31 and min(gaps or [0]) >= 20, (len(f.tries), gaps[:8]))
    check("TC-EXAG-0011 ...and the user gets one message in five minutes, not one a try", 1 <= len(f.told) <= 3 and "App retries automatically" in f.told[0], f.told)
    f.left = 0
    run(f, 30)
    check("TC-EXAG-0012 ...then Zerodha takes it: the put is bought back once and the user is told", l2.state == L_CLOSED and k.net[P] == 0 and "CONFIRMED" in f.told[-1], (l2, k.net, f.told[-1:]))

    f = begin(); k, l2 = f.kite, leg(f, "L2")
    k.set_px(P, l2.entry_price * 1.1)
    refuse(f, P, "BUY", 10 ** 6)
    run(f, 60)
    f.now = f.now.replace(hour=15, minute=31)
    f.told.clear()
    ok = quiet(f.ic.commit_carry, "LIVE")
    n = len(f.tries)
    run(f, 120)
    check("TC-EXAG-0013 the market has closed and the put is still open: it is held overnight, no order goes out in the evening", ok and len(f.tries) == n and l2.state == L_OPEN, (ok, n, len(f.tries)))
    check("TC-EXAG-0014 ...and the user is told once that it stays overnight without a stop order", sum("overnight" in m and P in m for m in f.told) == 1, f.told)

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    f.now = f.now.replace(hour=15, minute=31)
    quiet(f.ic.commit_carry, "LIVE")
    refuse(f, P, "BUY", 10 ** 6)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.told, told = [], f.told
    run(f, 120)
    check("TC-EXAG-0016 the put touches its stop after the legs were put by for the night: no order every 20 seconds all evening", len(f.tries) == 1, f.tries)
    f.told = [m for m in told if "overnight" in m]
    check("TC-EXAG-0015 ...nobody is told that when the put has its stop order", not f.told, f.told)


def t_between():
    f = begin(); k, l2 = f.kite, leg(f, "L2")                      # a part is filled, then nothing more is taken for a while
    k.set_px(P, l2.entry_price * 1.1)
    k.partial_once[P], k.modify_ok = 65, False
    refuse(f, P, "BUY", 0)
    real = k._new_order

    def then_refused(s, t, *a, **kw):
        r = real(s, t, *a, **kw)
        if s == P and t == "BUY" and len(f.tries) == 1:
            f.left = 2
        return r
    k._new_order = then_refused
    k.set_px(P, l2.entry_price * 1.1)
    run(f, 10)
    k.set_px(P, l2.entry_price * 0.9)
    assert k.net[P] == 65 - Q and l2.state == L_OPEN, (k.net, out(f, P))
    k.modify_ok = True
    run(f, 120)
    check("TC-EXAG-0020 65 of 195 are bought back and the next orders are refused: later only the other 130 are", l2.state == L_CLOSED and k.net[P] == 0
          and sum(o["filled_quantity"] for o in k.orders[f.n0:] if o["tradingsymbol"] == P and o["transaction_type"] == "BUY") == Q, (l2, k.net, out(f, P)))

    f = begin(); k, l2 = f.kite, leg(f, "L2")                      # the stop order cannot be taken off for a while
    k.set_px(P, l2.entry_price * 1.1)
    ex, keep = f.ic.executor, f.ic.executor.cancel_gtt_verified
    ex.cancel_gtt_verified = lambda gid: False
    refuse(f, P, "BUY", 0)
    run(f, 60)
    check("TC-EXAG-0021 the put's stop order cannot be taken off: no order beside it, the stop order protects the put", l2.state == L_OPEN and not f.tries and len(stops(f, P)) == 1,
          (l2, f.tries, stops(f, P)))
    ex.cancel_gtt_verified = keep
    run(f, 30)
    check("TC-EXAG-0022 ...as soon as it can be, the put is bought back", l2.state == L_CLOSED and k.net[P] == 0 and len(f.tries) == 1 and not stops(f, P), (l2, k.net, f.tries, stops(f, P)))

    f = begin(); k, l2 = f.kite, leg(f, "L2")                      # the stop fires while the app takes it off
    k.set_px(P, l2.entry_price * 1.1)
    k.fire[P] = l2.sl + 0.5
    refuse(f, P, "BUY", 0)
    run(f, 60)
    check("TC-EXAG-0023 the put's stop order fires while it is taken off: that was the exit, no second order", l2.state == L_CLOSED and k.net[P] == 0
          and l2.exit_reason == "SL" and not f.tries, (l2, k.net, f.tries))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # the exit of the put waits; then its move to cost comes up
    refuse(f, P, "BUY", 2)
    touch(f, "L2", l2.sl + 1, l2.entry_price * 0.8)
    f.ic._pending_mtc["L2"] = f.t
    run(f, 5)
    check("TC-EXAG-0024 a stop that was refused, and now the move to cost is due: no new stop order beside an exit that goes on", not stops(f, P) and l2.state == L_OPEN, (stops(f, P), l2))
    run(f, 60)
    check("TC-EXAG-0025 ...and the put is bought back once", l2.state == L_CLOSED and k.net[P] == 0 and not stops(f, P), (l2, k.net, stops(f, P)))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    refuse(f, P, "BUY", 3)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.ic._rt["L2"]["gtt_retry"] = [Q]                              # (a stop order that is still to be placed)
    quiet(f.ic.retry_failed_protection)
    check("TC-EXAG-0026 no stop order is placed for a put whose exit goes on", not stops(f, P), stops(f, P))


def t_then():
    for kind in ("MTC", "SL"):
        f = begin(mtc=kind == "MTC"); k, l2 = f.kite, leg(f, "L2")
        refuse(f, P, "BUY")
        if kind == "MTC":
            k.set_px(P, l2.entry_price * 1.1)
            run(f, 5)
            k.set_px(P, l2.entry_price * 0.9)
        else:
            touch(f, "L2", l2.sl + 1, l2.entry_price)
        SS.restart(f)
        f.ic._pending_adjust.clear()
        f.left = 0
        run(f, 45)
        check(f"TC-EXAG-0029 the app is started again before the second try ({kind}): for a minute it looks whether the first order has arrived after all", len(f.tries) == 1, f.tries)
        run(f, 45)
        l2 = leg(f, "L2")
        check(f"TC-EXAG-0030 the app is started again before the second try ({kind}): the put is bought back all the same, once", l2.state == L_CLOSED and k.net[P] == 0
              and l2.exit_reason == {"MTC": "MTC_MARKET_OUT"}.get(kind, kind), (l2, k.net, out(f, P)))

    for how in ("square off", "KILL"):
        f = begin(); k, l2 = f.kite, leg(f, "L2")
        k.set_px(P, l2.entry_price * 1.1)
        refuse(f, P, "BUY")
        run(f, 5)
        quiet(AP.press, f, how)
        run(f, 60)
        check(f"TC-EXAG-0031 {how} before the second try: everything is closed once and nothing follows", not any(k.net.values()) and f.ic.current_group().state == G_CLOSED
              and l2.state == L_CLOSED and not f.ic._second, (k.net, out(f, P)))

    f = begin(); k, l2 = f.kite, leg(f, "L2")                      # the user does it in Kite
    k.set_px(P, l2.entry_price * 1.1)
    refuse(f, P, "BUY", 2)
    run(f, 5)
    k.hand(P, "BUY", Q)
    run(f, 200)
    check("TC-EXAG-0032 the user buys the put back in Kite before the second try: the app sends nothing more and books it", l2.state == L_CLOSED and k.net[P] == 0, (l2, k.net, out(f, P)))

    for kind in ("MTC", "SL"):
        ICM.time = time
        f = ready(AP.icefield()); k, l2 = f.kite, leg(f, "L2")
        if kind == "SL":
            f.ic._pending_mtc.clear()
        refuse(f, P, "BUY")
        if kind == "SL":
            touch(f, "L2", l2.sl + 1, l2.entry_price)
        else:
            k.set_px(P, l2.entry_price * 1.1)
        run(f, 5)
        check(f"TC-EXAG-0033 Icefield, the put's exit is refused ({kind}): no second condor as long as the put is open", not f.ic._second, f.ic._second)
        run(f, 30)
        check("TC-EXAG-0034 ...once it is bought back, both sides have been stopped and the second condor is due", l2.state == L_CLOSED and bool(f.ic._second), (l2, f.ic._second))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # the wing is never sold before the put
    refuse(f, P, "BUY", 5)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    bare = AP.lowest(f)
    run(f, 300)
    check("TC-EXAG-0035 as long as the put is open its wing is kept", l2.state == L_CLOSED and not bare and not any(q < 0 for q in k.net.values()), (bare, k.net))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # a leg that was held overnight belongs to the sale at 09:16
    refuse(f, P, "BUY", 1)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    l2.carried = True
    n = len(f.tries)
    run(f, 60)
    check("TC-EXAG-0036 a leg held overnight is not touched here: the sale at 09:16 closes it", len(f.tries) == n, f.tries)


def dark(f, what, seconds):
    """For so many seconds from now Zerodha's list cannot be read ("gtts", "positions" or "orders"). Orders and cancels go through."""
    k, until = f.kite, f.kite.clock.t + seconds
    for name in {"gtts": ("get_gtts_or_none", "get_gtt_status"), "positions": ("get_open_positions_or_none",), "orders": ("get_orders",)}[what]:
        setattr(k, name, lambda *a, real=getattr(k, name): None if k.clock.t < until else real(*a))


def t_lists():
    for lid, sym, px, back, why in (("L2", P, None, None, "SL"), ("L1A", X, 41.0, 60.0, "SL"), ("L1A", X, 121.0, 60.0, "TP")):
        f = begin(mtc=False) if lid == "L2" else with_adj()
        k, l = f.kite, leg(f, lid)
        dark(f, "gtts", 15)
        touch(f, lid, px or l.sl + 1, back or l.entry_price)
        run(f, 60)
        check(f"TC-EXAG-0037 {lid} {why}: the stop order comes off, but the list cannot be read at that moment, and the price goes back: closed all the same, once",
              l.state == L_CLOSED and l.exit_reason == why and k.net[sym] == 0 and out(f, sym)[-1][2] == Q and len(out(f, sym)) == (1 if lid == "L2" else 2), (l, k.net, out(f, sym), stops(f, sym)))

    for tigris in (False, True):
        f = begin(mtc=False, **({"tigris": True} if tigris else {})); k, l2 = f.kite, leg(f, "L2")
        end = k.net[P] + Q
        refuse(f, P, "BUY")
        touch(f, "L2", l2.sl + 1, l2.entry_price)
        run(f, 10)
        k.hand(P, "BUY", Q)
        dark(f, "positions", 40)
        run(f, 30)
        check(f"TC-EXAG-0038 the user buys the put back in Kite, then the positions cannot be read{' (Tigris has the put too)' if tigris else ''}: the app does not buy it a second time",
              len(f.tries) == 1 and k.net[P] == end, (f.tries, k.net))
        run(f, 240)
        check("TC-EXAG-0039 ...and books it as soon as they can be read", l2.state == L_CLOSED and len(f.tries) == 1 and k.net[P] == end, (l2, f.tries, k.net))

    for what in ("gtts", "orders", "positions"):
        for px, why in ((41.0, "SL"), (121.0, "TP")):
            f = with_adj(); SS.Ember(f, X, qty=Q); k, a = f.kite, leg(f, "L1A")
            refuse(f, X, "SELL")
            touch(f, "L1A", px, 60.0)
            run(f, 5)
            k.hand(X, "SELL", Q)
            dark(f, what, 60)
            run(f, 45)
            f.told.clear()
            check(f"TC-EXAG-0050 Ember has as many of the adjustment's option; refused once ({why}), sold by hand in Kite, then the {what} cannot be read: not sold a second time",
                  len(f.tries) == 1 and k.net[X] == Q, (f.tries, k.net))
            run(f, 240)
            check("TC-EXAG-0051 ...and it is booked as soon as they can be read", a.state == L_CLOSED and len(f.tries) == 1 and k.net[X] == Q, (a, f.tries, k.net))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    refuse(f, P, "BUY")
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    dark(f, "positions", 1200)
    run(f, 1100)
    check("TC-EXAG-0052 refused, and then the positions cannot be read for 20 minutes: the user is reminded every five minutes that the put is open", 3 <= sum(P in m for m in f.told) <= 5 and len(f.tries) == 1, (f.told, f.tries))

    for px, why in ((41.0, "SL"), (121.0, "TP")):                  # the rule for too few lots in the account (TC-STRK-0233) goes on
        f = with_adj(); SS.Ember(f, X, qty=130); k, a = f.kite, leg(f, "L1A")
        refuse(f, X, "SELL", 0)
        k.behind = {X: 65}
        touch(f, "L1A", px, 60.0)
        k.behind = None
        dark(f, "positions", 600)
        run(f, 200)
        check(f"TC-EXAG-0053 the account showed too few lots at the {why}, then the positions cannot be read: after the two minutes the adjustment is sold, as the app has said", a.state == L_CLOSED and k.net[X] == 130, (a, k.net, f.tries))

    for lid, sym, why in (("L2", P, "SL"), ("L1A", X, "TP")):      # the stop order is known to be armed
        f = begin(mtc=False) if lid == "L2" else with_adj()
        k, l = f.kite, leg(f, lid)
        back, px, n = l.entry_price, (l.sl + 1 if lid == "L2" else 121.0), len(out(f, sym))
        cancel, k.cancel_gtt = k.cancel_gtt, lambda gid: (_ for _ in ()).throw(RuntimeError("Too many requests"))
        touch(f, lid, px, back)
        run(f, 300)
        k.cancel_gtt = cancel
        run(f, 120)
        check(f"TC-EXAG-0054 {lid} {why}: the stop order cannot be taken off and Zerodha's list shows it armed, the price goes back: the leg keeps it, and no order follows later",
              l.state == L_OPEN and len(stops(f, sym)) == 1 and len(out(f, sym)) == n, (l, stops(f, sym), out(f, sym)))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # Zerodha's list is behind: the stop order is off, and the list still shows it for ten seconds
    gid, real, until = f.ic._rt["L2"]["gtt_ids"][0], f.ic.executor.cancel_gtt_verified, k.clock.t + 10
    f.ic.executor.cancel_gtt_verified = lambda g, *a: real(g, *a) and k.clock.t > until
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.ic.executor.cancel_gtt_verified = real
    assert not stops(f, P) and l2.state == L_OPEN and f.ic._rt["L2"]["gtt_ids"] == [gid]
    run(f, 60)
    check("TC-EXAG-0056 the stop order is off, but Zerodha's list still shows it when the app looks: the put is bought back all the same", l2.state == L_CLOSED and k.net[P] == 0, (l2, k.net))

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # the price is at the stop: protecting the short comes first, as before
    refuse(f, P, "BUY")
    touch(f, "L2", l2.sl + 1, l2.sl + 1)
    dark(f, "positions", 40)
    run(f, 10)
    check("TC-EXAG-0040 the positions cannot be read and the put is still over its stop: it is bought back at once", l2.state == L_CLOSED and k.net[P] == 0, (l2, k.net, f.tries))


def t_parts_and_restart():
    for n in (0, 3):                                               # further tries that are refused before the app is started again
        for tigris in (False, True):
            f = begin(mtc=False, **({"tigris": True} if tigris else {})); k, l2 = f.kite, leg(f, "L2")
            end = k.net[P] + Q
            k.partial_once[P], k.modify_ok = 65, False
            refuse(f, P, "BUY", 0)
            touch(f, "L2", l2.sl + 1, l2.entry_price)
            f.left = 10 ** 6
            assert k.net[P] == end - 130 and l2.state == L_OPEN, (k.net, out(f, P))
            run(f, 25 * n)
            SS.restart(f)
            f.ic._pending_adjust.clear()
            f.left, k.modify_ok = 0, True
            run(f, 200)
            l2 = leg(f, "L2")
            got = sum(o["filled_quantity"] for o in k.orders[f.n0:] if o["tradingsymbol"] == P and o["transaction_type"] == "BUY")
            check(f"TC-EXAG-0041 65 of 195 are bought back, {n * 25} seconds of refusals, then the app is started again{' (Tigris has the put too)' if tigris else ''}: only the other 130",
                  got == Q and k.net[P] == end and l2.state == L_CLOSED, (got, k.net, out(f, P), l2))

    f = begin(mtc=False); k, v2 = f.kite, f.ic                      # Icarus and Icefield have sold the same put, and hold it overnight
    k.set_px(P, 97.0), k.set_px(S, 97.0)
    v4 = SS.manager(f, "IC_V4")
    v4._schedule_adjust = lambda *a, **kw: None
    assert quiet(f.ic_enter), f.alerts[-3:]
    k.clock.t += 300
    BT.LEDGER.unclaim("IC_V4")
    both = (v2, v4)
    assert k.net[P] == -2 * Q and all(m.current_group().legs["L2"].symbol == P for m in both), k.net
    f.now = f.now.replace(hour=15, minute=46)
    assert all(quiet(m.commit_carry, "LIVE") for m in both)
    f.now += timedelta(hours=65, minutes=30)
    k.clock.t += 65.5 * 3600
    f.t = int(k.clock.t)
    k.orders.clear()
    for m in both:
        quiet(m.premarket_cancel_gtts)
    f.now = f.now.replace(hour=9, minute=16)
    for n in range(60):
        k.clock.t += 5
        f.t = int(k.clock.t)
        for m in both:
            if n == 0:
                k.partial_once[P], k.modify_ok = 65, False
            quiet(m.process_due, f.t)
            quiet(m.morning_square_off)
            k.modify_ok = True
    check("TC-EXAG-0057 Icarus and Icefield hold the same put overnight, and each gets only 65 of its 195 back at first at 09:16: both close all of it, nothing stays in the account",
          k.net[P] == 0 and all(m.current_group() is None or m.current_group().legs["L2"].state == L_CLOSED for m in both), (k.net, out(f, P)))

    f = begin(mtc=False, tigris=True); k, l2 = f.kite, leg(f, "L2")
    k.partial_once[P], k.modify_ok = 65, False
    refuse(f, P, "BUY", 0)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.left = 10 ** 6
    run(f, 60)
    f.now = f.now.replace(hour=15, minute=31)
    quiet(f.ic.commit_carry, "LIVE")
    saved = ICM.ic_carry_store.load_carry("IC_V2")
    check("TC-EXAG-0042 a put of which 65 are bought back is held overnight: the note for the morning knows of the 65", sum(q for q, _ in saved["rt"]["L2"].get("exit_fills") or []) == 65, saved["rt"]["L2"])
    f.ic._core = None
    quiet(f.ic.restore_carry_payload, saved)
    check("TC-EXAG-0043 ...and so does the app that is started in the morning", sum(q for q, _ in f.ic._rt["L2"].get("exit_fills") or []) == 65, f.ic._rt["L2"])


def t_words():
    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # expiry day
    k.set_px(P, l2.entry_price)
    refuse(f, P, "BUY", 10 ** 6)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    run(f, 30)
    f.told.clear()

    def no_carry():
        raise RuntimeError("entered on its own expiry day")
    f.ic._core.carry_snapshot = no_carry
    quiet(f.ic.commit_carry, "LIVE")
    check("TC-EXAG-0044 the legs cannot be held overnight (they expire today): nobody is told that they are closed at the next open", f.told and not any("overnight" in m for m in f.told), f.told)
    n = len(f.tries)
    run(f, 60)
    check("TC-EXAG-0045 ...and no order goes out after that", len(f.tries) == n, f.tries)

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")
    refuse(f, P, "BUY", 10 ** 6)
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.now = f.now.replace(hour=15, minute=31)
    f.told.clear()
    save, ICM.ic_carry_store.save_carry = ICM.ic_carry_store.save_carry, lambda *a: False
    quiet(f.ic.commit_carry, "LIVE")
    ICM.ic_carry_store.save_carry = save
    quiet(f.ic.commit_carry, "LIVE")
    quiet(f.ic.commit_carry, "LIVE")
    check("TC-EXAG-0055 the note for the morning cannot be written at the first try: the user is still told once that the put has no stop order tonight", sum("overnight without" in m for m in f.told) == 1, f.told)

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # its stop order is spent: it has fired, and Zerodha refused the order it placed
    refuse(f, P, "BUY", 10 ** 6)
    gid = f.ic._rt["L2"]["gtt_ids"][0]
    touch(f, "L2", l2.sl + 1, l2.entry_price)
    f.ic._rt["L2"]["gtt_ids"] = [gid]
    assert not stops(f, P) and l2.state == L_OPEN
    f.now = f.now.replace(hour=15, minute=31)
    f.told.clear()
    quiet(f.ic.commit_carry, "LIVE")
    check("TC-EXAG-0058 the app still has the number of a stop order that is not armed any more: the user is told that the put has none tonight", sum("overnight without" in m for m in f.told) == 1, f.told)

    f = begin(mtc=False); k, l2 = f.kite, leg(f, "L2")             # the stop order fired, and Zerodha refused the order it placed
    k.gtts[f.ic._rt["L2"]["gtt_ids"][0]]["status"] = "triggered"
    k.unnamed = 10 ** 6
    refuse(f, P, "BUY", 10 ** 6)
    k.px[P] = l2.sl + 1
    f.alerts.clear()
    run(f, 300)
    k.px[P] = l2.entry_price
    a = len(f.alerts)
    run(f, 1200)
    n = sum(c == "IC_GTT_ALREADY_FIRED" for c, _ in f.alerts)
    check("TC-EXAG-0046 the stop fires, and its order and the app's are refused for 25 minutes: the bell says at most every five minutes that it has fired", n <= 6, (a, n))
    f.left = 0
    run(f, 60)
    check("TC-EXAG-0047 ...then Zerodha takes orders again: the put is bought back once", l2.state == L_CLOSED and k.net[P] == 0, (l2, k.net))

    f = begin(freeze=130); k, l2 = f.kite, leg(f, "L2")            # two stop orders: the first is moved to cost, the second is refused, the first cannot be taken off again
    place, n = f.ic.executor.place_gtt_sl_only_short, []

    def second_refused(*a, **kw):
        n.append(1)
        if len(n) > 1:
            raise RuntimeError("Too many requests")
        f.ic.executor.cancel_gtt_verified = lambda gid: False
        return place(*a, **kw)
    f.ic.executor.place_gtt_sl_only_short = second_refused
    refuse(f, P, "BUY", 10 ** 6)
    run(f, 600)
    m = [t for t in f.told if "DELETE THE GTT MANUALLY" in t]
    check("TC-EXAG-0048 the new stop order cannot be taken off and the exit is refused for ten minutes: at most one message in five minutes asks the user to delete it", 1 <= len(m) <= 3 and len(f.tries) > 20, (len(m), len(f.tries), f.told[:2]))


if __name__ == "__main__":
    for fn in (t_each_kind, t_longer, t_between, t_then, t_lists, t_parts_and_restart, t_words):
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
    print("\nALL EXIT-AGAIN CHECKS PASSED")
