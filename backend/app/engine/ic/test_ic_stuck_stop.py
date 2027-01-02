# backend/app/engine/ic/test_ic_stuck_stop.py
#
# ── STUCK_STOP_20270101 ── (TD-452, DEF-462) Icarus and Icefield close a leg although its stop order could not be taken off at
# Zerodha. That stop order stays armed, and when it fires it closes the trade of whoever is in that option then. So from that
# moment on no other strategy may open a trade there, and since OWN_STOP_20270102 the condor itself may not either. The REAL
# condor manager on the Fleet's one Kite-shaped account (the helpers of test_ic_same_strike.py); the account guard is asked at
# EVERY step of the close: each log line, alert, order and pause.
#   TC-STRK-0363…0368  a forced close during the day
#   TC-STRK-0369…0375  the morning after, before and during the 09:16 close; a restart
#   TC-STRK-0376…0380  what stays as it was: the condor's own exit, a stop order that has fired, an ordinary stop, Paper, another account
#   TC-STRK-0381…0385  who is asked and when, and what one that cannot answer does; Icarus and Icefield at the same time
# The same morning with the real engine of Tigris 2 beside the condor: TC-ONTIME-0117, 0118 in ../test_entry_on_time.py.
# Run:  python3 scripts/run_suites.py backend/app/engine/ic/test_ic_stuck_stop.py
import gc
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_ic_same_strike as T                                    # noqa: E402  (sets the other paths)
from app.engine.ic import ic_carry_store                           # noqa: E402
from app.engine.ic import ic_group_manager as ICM                  # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_CLOSED, L_OPEN  # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402

FAILS = T.FAILS
check, quiet, S, P, Q = T.check, T.quiet, T.S, T.P, T.Q
SELLERS = [("VET_V1", "SELL"), ("TMA_V2", "SELL"), ("TSG_V2", "SELL")]      # same side as the condor's shorts: allowed on an ordinary day
OTHERS = SELLERS + [("EMC_V1", "BUY")]
IST = T.F.IST
FRI, MON = datetime(2026, 11, 13, 9, 20, tzinfo=IST), datetime(2026, 11, 16, 9, 15, 40, tzinfo=IST)


def free(sym):
    """Who may open a trade in this option now."""
    return [o for o in OTHERS if BT.open_block(sym, *o) is None]


def answer(sym, seconds=5):
    """The same, or None when the guard does not answer in time: it may wait for nobody."""
    got = []
    t = threading.Thread(target=lambda: got.append(free(sym)), daemon=True)
    t.start()
    t.join(seconds)
    return got[0] if got else None


def busy(lock):
    """Somebody else holds this lock until the event is set."""
    held, release = threading.Event(), threading.Event()

    def hold():
        with lock:
            held.set()
            release.wait(60)
    threading.Thread(target=hold, daemon=True).start()
    assert held.wait(5)
    return release


def condor(sid="IC_V2", **kw):
    """The condor is in (195 of each leg) and alone on the account. Nothing is left over from the last case."""
    for name in ("_KILL_NOW", "_KILL_READ", "_KILL_TRIED"):
        getattr(BT, name).clear()
    return T.fleet(sid, tigris=False, **kw)


def down(f, blind=False, only=None):
    """Zerodha's stop-order service does not work: no stop order comes off (only: this one). blind: its list cannot be read either."""
    k, real = f.kite, type(f.kite).cancel_gtt

    def refused(gid):
        if only is None or str(gid) == str(only):
            f.tries.append(str(gid))
            raise RuntimeError("HTTP 502 Bad Gateway")
        return real(k, gid)
    f.tries, k.cancel_gtt = [], refused
    if blind:
        k.get_gtts_or_none = lambda: None
        k.get_gtt_status = lambda gid: None


def up(f):
    for name in ("cancel_gtt", "get_gtts_or_none", "get_gtt_status"):
        f.kite.__dict__.pop(name, None)


def watch(f, *syms):
    """Ask the guard at every step of the condor. -> [(what happens, {option: who may open there}, legs still open, its list)]"""
    seen, k, ic = [], f.kite, f.ic

    def look(what):
        g = ic.current_group()
        seen.append((str(what)[:120], {s: free(s) for s in syms}, [l.leg_id for l in g.open_legs()], list(ic._gtt_kill.ids())))

    def hook(owner, name, word):
        real = getattr(owner, name)

        def call(*a, **kw):
            look(f"{word} {a[0] if a else kw}")
            return real(*a, **kw)
        setattr(owner, name, call)
    hook(ICM, "write_audit_log", "log")
    hook(ICM, "record_alert", "bell")
    hook(ICM, "notify_critical", "message")
    hook(ICM, "close_trade", "booked")
    hook(ic, "_sleep", "pause")
    order = k._new_order
    k._new_order = lambda s, txn, *a, **kw: (look(f"order {txn} {s}"), order(s, txn, *a, **kw))[1]
    tried = k.cancel_gtt

    def cancel(gid):
        try:
            return tried(gid)
        finally:
            look(f"cancel {gid}")
    k.cancel_gtt = cancel
    return seen


REAL_ICM = {n: getattr(ICM, n) for n in ("write_audit_log", "record_alert", "notify_critical", "close_trade")}


def unwatch():
    for n, v in REAL_ICM.items():
        setattr(ICM, n, v)


def since(seen, word):
    """The looks from the first one on that says this."""
    i = next((i for i, x in enumerate(seen) if word in x[0]), None)
    return [] if i is None else seen[i:]


def stop_of(f, lid):
    return T.gtts(f, lid)[0]


def overnight(sid="IC_V2", now=MON, **kw):
    """Friday's condor is carried over the weekend. -> Monday, 09:15:40"""
    f = condor(sid, **kw)
    assert quiet(f.ic.commit_carry, "LIVE")
    f.now = now
    f.ic.set_carry_hold(True)
    return f


# ── a forced close during the day ───────────────────────────────────────────
def t_forced():
    for sid, name in (("IC_V2", "Icarus"), ("IC_V4", "Icefield")):
        f = condor(sid); k = f.kite
        g1, g2 = stop_of(f, "L1"), stop_of(f, "L2")
        before = free(S), free(P)
        down(f)
        seen = watch(f, S, P)
        quiet(f.ic.force_square_off_all, "MTM")
        unwatch()
        one, two = since(seen, f"cancel {g1}")[1:], since(seen, f"cancel {g2}")[1:]
        check(f"TC-STRK-0363 {name}: its loss limit closes everything and Zerodha takes off no stop order: from the failed try on, at every step until the condor is done, nobody else may open a trade in the option of the "
              "first short (on an ordinary day the sellers may)", before == (SELLERS, SELLERS) and len(one) > 15 and not any(x[1][S] for x in one), (before, len(one), [x for x in one if x[1][S]][:3]))
        at_order = next(x for x in seen if x[0] == f"order BUY {S}")
        check(f"TC-STRK-0364 {name}: ...so also before the app's own exit order for it is out, and in the time between that leg's close and the second short's, when nobody holds the option any more",
              at_order[1][S] == [] and "L1" in at_order[2] and any(x[1][S] == [] and "L1" not in x[2] and "L2" in x[2] for x in one), at_order)
        check(f"TC-STRK-0365 {name}: ...and the second short's the same from its own failed try on", len(two) > 8 and not any(x[1][P] for x in two), [x for x in two if x[1][P]][:3])
        check(f"TC-STRK-0366 {name}: the condor is closed, each stop order is on its list and is named once; when Zerodha takes them off, both options are free",
              f.ic.current_group().state == G_CLOSED and f.ic._gtt_kill.ids() == [g1, g2] and BT.leftover_stops(S) == [(sid, g1)] and BT.leftover_stops(P) == [(sid, g2)]
              and g1 in BT.open_block(S, "VET_V1", "SELL") and not f.ic._stuck_stops()
              and (up(f), quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True))[1] == 0 and free(S) == OTHERS and free(P) == OTHERS,
              (f.ic._gtt_kill.ids(), BT.leftover_stops(S), BT.open_block(S, "VET_V1", "SELL"), f.ic._stuck_stops(), free(S)))

    f = T.adjusted(); k = f.kite                                   # (a bought leg: its stop order sells)
    gid = stop_of(f, "L1A")
    down(f)
    seen = watch(f, T.X)
    quiet(f.ic.force_square_off_all, "EOD")
    unwatch()
    bought = since(seen, f"cancel {gid}")[1:]
    check("TC-STRK-0367 the bought adjustment leg, closed by force beside its stop order: nobody may buy or sell that option from the failed try on",
          len(bought) > 8 and not any(x[1][T.X] for x in bought) and T.leg(f, "L1A").state == L_CLOSED, [x for x in bought if x[1][T.X]][:3])

    f = condor(); k = f.kite                                       # the broker refuses the exit as well
    gid = stop_of(f, "L1")
    down(f)
    T.app_refused(k, S)
    f.crit.clear()
    quiet(f.ic.force_square_off_all, "MTM")
    open_ = T.leg(f, "L1").state == L_OPEN and T.gtts(f, "L1") == [gid] and free(S) == [] and gid not in f.ic._gtt_kill.ids()
    told = [m for m in f.crit if "position is closed" in m and gid in m]
    del k._new_order
    k.reject.clear()
    up(f)
    k.clock.t += 30
    quiet(f.ic.process_due, int(time.time()) + 90)
    check("TC-STRK-0368 Zerodha refuses the exit order too, so the leg stays open: nobody may open a trade in its option, its stop order is not on the list of closed legs (the app would take it off behind the open leg's "
          "back and say that the position is closed); the next try closes it, and the option is free at once",
          open_ and not told and T.leg(f, "L1").state == L_CLOSED and free(S) == OTHERS and not k.active_gtts(), (open_, told, T.state(f, "L1"), BT.open_block(S, "VET_V1", "SELL")))


# ── the morning after ───────────────────────────────────────────────────────
def t_morning():
    for sid, name in (("IC_V2", "Icarus"), ("IC_V4", "Icefield")):
        f = overnight(sid, now=FRI.replace(hour=15, minute=50))
        evening = free(S), free(P)
        f.now = MON
        quiet(f.ic.premarket_cancel_gtts)
        check(f"TC-STRK-0369 {name}: on Friday evening its stop orders belong to its open legs, and on Monday they come off before the open: the sellers may sell the same strikes, as before",
              evening == (SELLERS, SELLERS) and free(S) == SELLERS and free(P) == SELLERS and not f.ic._stuck_stops(), (evening, free(S), free(P)))

        for blind in (False, True):
            f = overnight(sid); k = f.kite
            g1, g2 = stop_of(f, "L1"), stop_of(f, "L2")
            down(f, blind)
            quiet(f.ic.premarket_cancel_gtts)
            early = free(S), free(P), g2 in str(BT.open_block(P, "TSG_V2", "SELL"))
            seen = watch(f, S, P)
            left = quiet(f.ic.morning_square_off)
            unwatch()
            check(f"TC-STRK-0370 {name}, Monday, Zerodha takes off no stop order{' and its list cannot be read' if blind else ''}: nobody may open a trade in the options of BOTH shorts, already before the 09:16 close has begun",
                  early == ([], [], True), early)
            check(f"TC-STRK-0371 {name}{' (list not readable)' if blind else ''}: ...and at no step of the close, which has not come to the second short yet when the first is closed",
                  left == 0 and len(seen) > 20 and not any(x[1][S] or x[1][P] for x in seen) and any("L1" not in x[2] and "L2" in x[2] for x in seen)
                  and not free(S) and not free(P) and sorted(f.ic._gtt_kill.ids()) == sorted([g1, g2]), (left, [x for x in seen if x[1][S] or x[1][P]][:3], f.ic._gtt_kill.ids()))

    f = overnight(); k = f.kite
    down(f)
    quiet(f.ic.premarket_cancel_gtts)
    was = free(S)
    up(f)
    done = quiet(f.ic.premarket_cancel_gtts)
    check("TC-STRK-0372 the first try fails, the second works, still before 09:16: the strikes are free for the sellers at once", was == [] and done and free(S) == SELLERS and free(P) == SELLERS, (was, done, free(S)))

    f = overnight(); k = f.kite
    gid = stop_of(f, "L1")
    down(f, only=gid)
    quiet(f.ic.premarket_cancel_gtts)
    check("TC-STRK-0373 only one stop order does not come off: only its option is refused", free(S) == [] and free(P) == SELLERS, (free(S), free(P)))

    for what, edit, later in (("", lambda p: p, False), (", after it has bought back the first short", lambda p: p, True),
                              (" (a saved file without its date: the engine closes it at once)", lambda p: dict(p, entry_date=None), False)):
        f = overnight()
        old, old_mon = f.ic, f.icmon
        down(f)
        pay = edit(ic_carry_store.load_carry("IC_V2"))
        if later:
            quiet(old._close_leg, "L1", reason="NEXT_OPEN", force=True, strict=True)
            assert not f.kite.net[S] and f.kite.net[P] == -Q and not len(old._gtt_kill)
        BT.LEDGER.clear()                                          # a new process
        m = T.manager(f)
        nobody = free(S)
        assert quiet(m.restore_carry_payload, pay)
        check(f"TC-STRK-0374 the app is started again in the middle of such a morning{what}: as soon as the condor is back, both options are refused",
              nobody == OTHERS and m is not old and free(S) == [] and free(P) == [], (nobody, free(S), free(P), m._carry_entry_date))

    f = overnight(); k = f.kite                                    # the app was not there at 09:14: nothing has been tried yet
    seen = watch(f, S, P)
    left = quiet(f.ic.morning_square_off)
    unwatch()
    gone = since(seen, f"order BUY {S}")
    check("TC-STRK-0375 nothing was tried before 09:16, and the stop orders come off during the close: each option is free for the sellers as soon as its own is off",
          left == 0 and seen[0][1][S] == [] and gone and all(x[1][S] in (SELLERS, OTHERS) for x in gone) and free(S) == OTHERS and free(P) == OTHERS, (left, [x for x in gone if x[1][S] not in (SELLERS, OTHERS)][:3]))


# ── what stays as it was ────────────────────────────────────────────────────
def t_as_before():
    f = overnight(); k = f.kite
    g1, g2 = stop_of(f, "L1"), stop_of(f, "L2")
    down(f)
    f.n0 = len(k.orders)
    f.crit.clear()
    seen = watch(f, S)
    quiet(f.ic.morning_square_off)
    unwatch()
    during = [x for x in seen if x[2]]
    check("TC-STRK-0376 the condor's own exit beside two stop orders that do not come off: one order for each leg, shorts first; each stop order is tried once for its leg, and nothing else tries it while a leg is still "
          "open (the list stays empty so long, or its tries would hold up the next exit)", T.out(f) == [("BUY", S, Q), ("BUY", P, Q), ("SELL", T.W, Q), ("SELL", T.F.W_IC_PE, Q)]
          and f.tries[:2] == [g1, g2] and during and not any(x[3] for x in during) and not any("STILL ARMED" in x[0] for x in during), (T.out(f), f.tries, [x for x in during if x[3]][:2]))
    say = [m for m in f.crit if g1 in m]
    check("TC-STRK-0376b ...the user gets the same messages as before: one at the exit (delete it in Kite), the other two when the condor is done",
          len(say) == 3 and "DELETE THE GTT MANUALLY" in say[0] and "STILL ARMED although its position is closed" in say[1] and "could NOT cancel" in say[2], f.crit)

    f = condor(); k = f.kite                                       # somebody sends a message with the list in his hand, and Telegram hangs
    down(f)
    sent, order = threading.Event(), k._new_order
    k._new_order = lambda *a, **kw: (sent.set(), order(*a, **kw))[1]
    release = busy(f.ic._gtt_kill._lock)
    t = threading.Thread(target=lambda: quiet(f.ic.force_square_off_all, "MTM"), daemon=True)
    t.start()
    in_time, asked = sent.wait(5), answer(S)
    release.set()
    t.join(20)
    check("TC-STRK-0377 the list of left-over stop orders is busy (a message about it hangs): the exit order goes out all the same, and the guard answers at once",
          in_time and asked == [] and not t.is_alive() and f.ic.current_group().state == G_CLOSED, (in_time, asked, t.is_alive()))
    f = overnight()
    down(f)
    release = busy(f.ic._mutex)
    asked = answer(S)
    release.set()
    check("TC-STRK-0377b ...and so it does while the condor itself is busy: it asks for no lock (the order of another strategy waits for the answer)", asked == [], asked)

    f = overnight(); k = f.kite                                    # L1's stop has fired after 09:15: its own order is the exit
    g2 = stop_of(f, "L2")
    down(f)
    quiet(f.ic.premarket_cancel_gtts)
    k.set_px(S, 139.0)
    f.n0 = len(k.orders)
    f.crit.clear()
    seen = watch(f, S, P)
    left = quiet(f.ic.morning_square_off)
    unwatch()
    shut = [x for x in seen if "L1" not in x[2] and "L2" in x[2]]
    check("TC-STRK-0378 a stop order that has FIRED is its leg's exit and no left-over: as soon as that leg is closed, its option is free, while the other short's stays refused; no second order, and no alarm about a trade "
          "that nobody wanted", left == 0 and T.out(f, S) == [] and len(shut) > 3 and all(x[1][S] == OTHERS and x[1][P] == [] for x in shut) and BT.leftover_stops(S) == [] and BT.leftover_stops(P) == [("IC_V2", g2)]
          and not [m for m in f.crit if "unintended" in m or "TRIGGERED" in m], (left, T.out(f, S), [x for x in shut if x[1][S] != OTHERS or x[1][P]][:3], f.crit))

    f = condor(); k = f.kite                                       # it fires while nothing can be read
    gid = stop_of(f, "L1")
    px = T.leg(f, "L1").sl + 0.5
    k.set_px(S, px)
    f.n0 = len(k.orders)
    down(f, blind=True)
    booked = ICM.close_trade
    ICM.close_trade = lambda **kw: (booked(**kw), up(f))[0]        # …and the list can be read again when the legs are booked
    f.crit.clear()
    quiet(f.ic.force_square_off_all, "MTM")
    ICM.close_trade = booked
    for _ in range(3):
        quiet(f.ic._gtt_kill.retry, f.ic.executor, force=True)
    check("TC-STRK-0378b ...the same when it has fired unseen (Zerodha's list could not be read at the exit): its own order is counted, nothing is bought twice, no alarm about an unintended trade, and the option is free",
          T.out(f, S) == [] and not k.net[S] and T.leg(f, "L1").state == L_CLOSED and not [m for m in f.crit if "unintended" in m or "TRIGGERED" in m] and free(S) == OTHERS and gid not in f.ic._gtt_kill.ids(),
          (T.out(f), k.net, f.crit, BT.open_block(S, "VET_V1", "SELL")))

    f = condor(); k = f.kite                                       # the price is at the stop, and the app's look comes first
    gid = stop_of(f, "L1")
    down(f)
    T.tick(f, "L1", T.leg(f, "L1").sl + 0.1)
    check("TC-STRK-0379 an ordinary stop (not forced) whose stop order does not come off: that order is the exit, as before; the app sends none beside it, and the sellers may sell the strike as long as the leg is open",
          T.out(f) == [] and T.leg(f, "L1").state == L_OPEN and T.gtts(f, "L1") == [gid] and f.tries[:1] == [gid] and free(S) == SELLERS and not f.ic._stuck_stops(), (T.state(f, "L1"), f.tries, free(S)))

    f = overnight()
    f.ic._paper = True
    paper = f.ic._stuck_stops()
    f.ic._paper = False
    real = BT._same_account
    BT._same_account = lambda a, b: a == b
    try:
        elsewhere = BT.leftover_stops(S, "VET_V1")
    finally:
        BT._same_account = real
    check("TC-STRK-0380 a condor on Paper has no stop order at the broker; a strategy on another account is not concerned; the condor itself is, like every other one",      # ── OWN_STOP_20270102 ── (DEF-467) was: not by its own
          paper == {} and elsewhere == [] and BT.leftover_stops(S, "VET_V1") and BT.leftover_stops(S, "IC_V2") == BT.leftover_stops(S, "VET_V1"), (paper, elsewhere, BT.leftover_stops(S, "IC_V2")))


# ── who is asked ────────────────────────────────────────────────────────────
class Two:
    """A strategy that answers for its stop orders; `answer` may be a kind of error."""

    def __init__(self, sid, answer):
        self.answer = answer
        BT.LEDGER.register_stops(sid, self.stops)

    def stops(self):
        if isinstance(self.answer, type):
            raise self.answer("no answer")
        return self.answer


def t_who():
    f = condor()
    left = BT.GttKillList("TMA_V2")
    left.add("G1", S, "test")
    bad, good = Two("BRK_V1", RuntimeError), Two("IC_V1", {"G2": S, 77: P})
    check("TC-STRK-0381 one strategy cannot answer: the stop orders of the others, and those on the lists, are known all the same; a number is as good as a text",
          BT.leftover_stops(S) == [("TMA_V2", "G1"), ("IC_V1", "G2")] and BT.leftover_stops(P) == [("IC_V1", "77")] and bad is not None, (BT.leftover_stops(S), BT.leftover_stops(P)))
    good.answer = {"G2": S}
    BT.GttKillList("IC_V1").add("G2", S, "test")
    twice = [x for x in BT.leftover_stops(S) if x[0] == "IC_V1"]
    both = f.ic                                                    # (Icarus: registered by its manager)
    f.ic._stuck.add(stop_of(f, "L1"))
    known = ("IC_V2", stop_of(f, "L1")) in BT.leftover_stops(S)
    BT.LEDGER.unregister("IC_V2")
    off = [x for x in BT.leftover_stops(S) if x[0] == "IC_V2"]
    BT.GttKillList("IC_V1").drop("G2")
    del good
    gc.collect()
    dead = [x for x in BT.leftover_stops(S) if x[0] == "IC_V1"]
    last = Two("IC_V4", {"G3": P})
    had = BT.leftover_stops(P)
    BT.LEDGER.clear()
    check("TC-STRK-0382 on the list and answered for: named once; a strategy that has gone, is taken out, or a ledger that starts anew: no answer any more",
          twice == [("IC_V1", "G2")] and known and off == [] and dead == [] and had == [("IC_V4", "G3")] and BT.leftover_stops(P) == [] and both is f.ic and last is not None, (twice, known, off, dead, had))
    left.drop("G1")

    f = condor()
    gid = stop_of(f, "L1")
    f.ic._stuck.add(gid)
    answer, moved = f.ic._stuck_stops, []

    def moving():                                                  # the condor is done and puts it on its list in the moment in which it is asked
        if not moved:
            moved.append(1)
            f.ic._gtt_kill.add(gid, S, "test")
            T.gtts(f, "L1").clear()
        return answer()
    BT.LEDGER._stops["IC_V2"] = [lambda: moving]
    check("TC-STRK-0383 a stop order that goes from the condor's record to its list exactly while the guard looks: it is found", BT.leftover_stops(S) == [("IC_V2", gid)] and moved == [1], (BT.leftover_stops(S), moved))
    f.ic._gtt_kill.drop(gid)

    f = condor(); k, one = f.kite, f.ic                            # Icarus and Icefield have sold the same two strikes
    two = T.manager(f, "IC_V4")
    assert quiet(f.ic_enter) and k.net[S] == -2 * Q and quiet(one.commit_carry, "LIVE") and quiet(two.commit_carry, "LIVE")
    f.now = MON
    g1, g2 = one._rt["L1"]["gtt_ids"][0], two._rt["L1"]["gtt_ids"][0]
    down(f)
    for m in (one, two):
        quiet(m.premarket_cancel_gtts)
    all_, each = BT.leftover_stops(S), (BT.leftover_stops(S, "IC_V2"), BT.leftover_stops(S, "IC_V4"))
    down(f, only=g2)
    for m in (one, two):
        quiet(m.premarket_cancel_gtts)
    half = BT.leftover_stops(S), free(S)
    up(f)
    quiet(two.premarket_cancel_gtts)
    check("TC-STRK-0384 Icarus and Icefield on one account, neither stop order comes off: both are named, and each condor is refused on account of both; one comes off: still refused; both: free for the sellers",
          all_ == [("IC_V2", g1), ("IC_V4", g2)] and each == (all_, all_) and half == ([("IC_V4", g2)], []) and free(S) == SELLERS, (all_, each, half, free(S)))      # ── OWN_STOP_20270102 ── was: of the other's only

    f = overnight()
    gid, holds = stop_of(f, "L1"), f.ic
    down(f)
    T.manager(f)                                                   # a second object of the same strategy, with nothing in its book
    check("TC-STRK-0385 two objects of one strategy (a paper one beside the real one, or one that is being set up): each is asked, not just the newest", BT.leftover_stops(S) == [("IC_V2", gid)] and holds is not f.ic,
          BT.leftover_stops(S))


if __name__ == "__main__":
    for fn in (t_forced, t_morning, t_as_before, t_who):
        print(f"── {fn.__name__}")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
        finally:
            unwatch()
    if FAILS:
        print(f"\n{len(FAILS)} FAILED: {FAILS}")
        sys.exit(1)
    print("\nALL STUCK-STOP CHECKS PASSED")
