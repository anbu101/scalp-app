# backend/app/engine/tma2/test_tma2_same_strike.py
#
# ── SAME_STRIKE_20270101 ── (DEF-437, DEF-439) Timberwolf and Velvet are short of the same strike and long of the same wing on one Kite
# account, and a part of that line is closed by hand in a way that does not say whose lots they were. Timberwolf's exit never sends more
# than Kite still shows; where nothing is left it sends nothing. And its stop order that fires while the app takes it off is the exit: no
# second buy-back beside it. The REAL managers behind the real order facade (the frame of test_tma2_own_lots.py). Every case looks at
# every order sent, at the account at the end, and at the book.
#   TC-STRK-0290…0293  195 of the 260 closed by hand; nothing left and nothing explains it; an exit where nothing is missing
#   TC-STRK-0294…0297  lots missing without an order, a refused order, positions that cannot be read, the other one books meanwhile
#   TC-STRK-0298…0299  the stop order fires while it is being taken off
#   TC-STRK-0300…0304  weekend trade, slow lists, a restart, KILL
#   TC-STRK-0355…0362  a closing that needed two orders, and a restart after it; 0360b…g: an order that is confirmed only a minute later
# Run:  python3 scripts/run_suites.py backend/app/engine/tma2/test_tma2_same_strike.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_tma2_own_lots as L                                     # noqa: E402
from test_tma2_own_lots import A, BT, F, OURS, S, TM, W, booked, fleet, leave, minute, out, quiet, restart   # noqa: E402

from app.engine.scalp_common import live_exit as LX                # noqa: E402

FAILS = []
_fleet = fleet


def fleet():
    f = _fleet()
    LX._TOLD.clear()
    LX.record_alert = TM.record_alert                              # (both tell the same user)
    return f


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:900]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def flat(f):
    return not any(f.kite.net.values())


def count_reads(f):
    """What the exit asks Kite, and how long it waits."""
    k, n = f.kite, {"positions": 0, "orders": 0, "stops": 0}
    for name, fn in (("positions", "get_open_positions_or_none"), ("orders", "get_orders"), ("stops", "get_gtts_or_none")):
        def ask(real=getattr(k, fn), name=name):
            n[name] += 1
            return real()
        setattr(k, fn, ask)
    return n


# ── a part of the line closed by hand ──────────────────────────────────────
def t_part_of_the_line():
    f = fleet(); k = f.kite
    p = k.px[S]
    k.hand(S, "BUY", 195)
    k.set_px(S, p + 10)
    leave(f)
    check("TC-STRK-0290 the user bought back 195 of the 260 that Timberwolf and Velvet are short of, Timberwolf leaves first: it buys the 65 that Kite still shows, not its 130; the account is not long, the hedge is kept",
          out(f) == [("BUY", S, 65)] and k.net == {S: 0, W: 260} and f.t2.group is not None and booked(f)[0] == "OPEN", (out(f), k.net, booked(f)))
    check("TC-STRK-0290b the user is told what Kite shows, what the app did, and to send no order for it by hand; nobody tells him to buy it back",
          any("shows only 65 of the 260" in m for _, m in f.alerts) and any("send no order for it by hand" in c and "being KEPT" in c for c in f.crit)
          and not any("BUY " in c or "STILL OPEN" in c for c in f.crit), (f.alerts, f.crit))
    minute(f, (13, 32))
    check("TC-STRK-0290c the next minute the order by hand explains the rest: booked at the average of both (65 at each price), the hedge is sold, no more is bought",
          out(f) == [("BUY", S, 65), ("SELL", W, 130)] and booked(f) == ("CLOSED", p + 5) and f.t2.group is None, (out(f), booked(f)))
    quiet(f.vet_exit)
    check("TC-STRK-0290d Velvet then leaves: the account is flat", flat(f), k.net)

    f = fleet(); k = f.kite
    k.hand(W, "SELL", 195)
    leave(f)
    check("TC-STRK-0291 the same with the wing, 195 of 260 sold by hand: the short is closed in full, and of the wing only the 65 are sold that Kite still shows, no naked short",
          out(f) == [("BUY", S, 130), ("SELL", W, 65)] and k.net == {S: -130, W: 0} and f.t2.group is not None, (out(f), k.net))
    minute(f, (13, 32))
    check("TC-STRK-0291b the next minute the wing is booked, and nothing more is sent", len(out(f)) == 2 and f.t2.group is None and booked(f, "BUY") == ("CLOSED", k.px[W]), (out(f), booked(f, "BUY")))
    quiet(f.vet_exit)
    check("TC-STRK-0291c Velvet then leaves: the account is flat", flat(f), k.net)

    f = fleet(); k = f.kite
    k.lag = (k.hand(S, "BUY", 130),)                                # (the list of orders shows it a moment later than the positions)
    sleep = f.t2._sleep
    f.t2._sleep = lambda s: (sleep(s), setattr(k, "lag", ()))[0]
    leave(f)
    check("TC-STRK-0291d Timberwolf's 130 were bought back by hand, and Kite's list of orders shows that only after the app has asked once: no order, booked at the price of that order, Velvet's 130 stay",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None and booked(f)[0] == "CLOSED", (out(f), k.net, booked(f)))


def t_nothing_left():
    for sym, legs, name in ((S, ("SELL", "the short"), "0292"), (W, ("BUY", "the wing"), "0292b")):
        f = fleet(); k = f.kite
        k.net[sym] = 0                                              # and no order says why
        leave(f)
        first, state = out(f, sym), booked(f, legs[0])[0]
        kept = out(f, W) == []
        msg = [c for c in f.crit if "Kite shows nothing of this contract" in c]
        minute(f, (13, 32))
        second = f.t2.group is not None and booked(f, legs[0])[0] == "OPEN"
        minute(f, (13, 33))
        check(f"TC-STRK-{name} Kite shows nothing of {legs[1]} any more and no order explains it: no order, the user is told; still open after the second look, booked after the third, two minutes later",
              first == [] and out(f, sym) == [] and state == "OPEN" and kept and len(msg) == 1 and second and f.t2.group is None
              and booked(f, legs[0])[0] == "CLOSED" and k.net[sym] == 0, (out(f), state, second, f.crit, k.net, booked(f, legs[0])))
        if sym == S:
            check("TC-STRK-0292c … the hedge is sold only then", out(f) == [("SELL", W, 130)] and k.net[W] == 130, (out(f), k.net))

    f = fleet(); k = f.kite                                         # one empty answer
    real = k.get_open_positions_or_none
    k.get_open_positions_or_none = lambda: []
    leave(f)
    first = out(f)
    k.get_open_positions_or_none = real
    minute(f, (13, 32))
    check("TC-STRK-0292d Kite answers once with an empty list of positions: nothing is booked on it, and the next minute both legs are closed as always",
          first == [] and out(f) == OURS and k.net == {S: -130, W: 130} and f.t2.group is None, (first, out(f), k.net))


    f = fleet(); k = f.kite                                         # the same, and the stop order of another strategy has filled in that option before
    k.hand(S, "SELL", 130), k.hand(S, "BUY", 130)
    for o in k.orders[-2:]:
        o.pop("exchange_timestamp", None)
    f.n0 = len(k.orders)
    k.get_open_positions_or_none, real = (lambda: []), k.get_open_positions_or_none
    leave(f)
    first = out(f), f.t2.group is not None, booked(f)[0]
    k.get_open_positions_or_none = real
    minute(f, (13, 32))
    check("TC-STRK-0292e one empty answer, and the list of orders has a buy order in that option that the app did not send and that has no time: it is no proof that Timberwolf's lots are closed, nothing is booked; the next minute both legs are closed",
          first == ([], True, "OPEN") and out(f) == OURS and k.net == {S: -130, W: 130} and f.t2.group is None, (first, out(f), k.net))


def t_as_before():
    seen = {}
    for how in ("before", "now"):
        f = fleet(); k = f.kite
        if how == "before":
            f.t2._room = lambda *a: (None, False)                            # (the exit without the new question)
        n, t0 = count_reads(f), k.clock.t
        leave(f)
        seen[how] = (out(f), k.clock.t - t0, n, k.net, f.alerts, f.crit)
    (o0, t0, n0, *_), (o1, t1, n1, net, alerts, crit) = seen["before"], seen["now"]
    check("TC-STRK-0293 nothing is missing, both legs are shared with Velvet: the same orders after the same time, nothing is told, and for each leg the positions are asked at most once more, the other lists not at all",
          o0 == o1 == OURS and t0 == t1 and net == {S: -130, W: 130} and not alerts and not crit
          and n1["positions"] - n0["positions"] <= 2 and (n1["orders"], n1["stops"]) == (n0["orders"], n0["stops"]), seen)

    seen = {}
    for how in ("before", "now"):
        f = fleet(); k = f.kite
        quiet(f.vet_exit)
        f.n0 = len(k.orders)
        if how == "before":
            f.t2._room = lambda *a: (None, False)
        n, t0 = count_reads(f), k.clock.t
        leave(f)
        seen[how] = (out(f), k.clock.t - t0, n)
    check("TC-STRK-0293b nobody else holds them: the same orders, the same time, and not one question more", seen["before"] == seen["now"] and out(f) == OURS and flat(f), seen)


# ── what cannot be told ────────────────────────────────────────────────────
def t_cannot_tell():
    f = fleet(); k = f.kite
    k.net[S] += 65                                                  # 195 of 260 left, no order says why
    t0 = k.clock.t
    leave(f)
    check("TC-STRK-0294 65 of the line are missing and no order explains it, but Kite shows enough for Timberwolf: its own 130 are bought back as before, within seconds, and the user is told",
          out(f) == OURS and k.net[S] == -65 and f.t2.group is None and k.clock.t - t0 < 12 and any("cannot tell whose" in m for _, m in f.alerts),
          (out(f), k.net, k.clock.t - t0, f.alerts))

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 195)
    k.reject[S] = "RMS: blocked"
    leave(f)
    first = out(f, S), k.net[S], f.t2.group is not None
    words = [c for c in f.crit if "NOT FILLED" in c]
    k.reject.clear()
    minute(f, (13, 32)), minute(f, (13, 33))
    check("TC-STRK-0295 195 of 260 by hand and Kite refuses the order for the other 65: nothing is booked, the next minute the same 65 are sent again, never more",
          first == ([("BUY", S, 65)], -65, True) and out(f, S) == [("BUY", S, 65)] * 2 and k.net[S] == 0 and f.t2.group is None, (first, out(f), k.net))
    check("TC-STRK-0295a … and the alert names the 65 that are left, not 130", len(words) == 1 and " x65 NOT FILLED" in words[0], words)
    quiet(f.vet_exit)
    check("TC-STRK-0295b Velvet then leaves: the account is flat", flat(f), k.net)

    f = fleet(); k = f.kite
    k.reject[S] = "RMS: blocked"
    leave(f)
    k.net[S] = 0
    f.crit.clear()
    minute(f, (13, 32))
    check("TC-STRK-0295c Kite refuses the order, the user is told to buy it back by hand, and a minute later Kite shows nothing of it any more: he is told at once not to",
          out(f) == [("BUY", S, 130)] and len(f.crit) == 1 and "Kite shows nothing" in f.crit[0] and "BUY " not in f.crit[0], (out(f), f.crit))

    f = fleet(); k = f.kite
    k.net[S] = -65
    k.reject[S] = "RMS: blocked"
    leave(f)
    k.net[S] = -260                                                 # (that reading was late)
    minute(f, (13, 32))
    k.positions_readable = False
    k.reject.clear()
    minute(f, (13, 33))
    check("TC-STRK-0295d Kite shows too few, a minute later all of them, and then gives no answer: the last reading counts, all 130 are bought back",
          out(f, S)[-1] == ("BUY", S, 130) and k.net[S] == -130 and f.t2.group is None, (out(f), k.net))

    f = fleet(); k = f.kite
    quiet(f.vet_exit)
    f.n0 = len(k.orders)
    k.hand(S, "BUY", 65)
    place = k._new_order
    k._new_order = lambda *a, **kw: (place(*a, **kw), setattr(k, "positions_readable", False))[0]
    leave(f)
    minute(f, (13, 32))
    check("TC-STRK-0295e nobody else holds the option, 65 of 130 were bought back by hand, the app buys the other 65, and then Kite gives no answer: booked at once as before, nothing more is sent",
          out(f, S) == [("BUY", S, 65)] and k.net[S] == 0 and f.t2.group is None, (out(f), k.net))

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 195)
    leave(f)
    k.positions_readable = False
    for m in range(32, 45):
        minute(f, (13, m))
    held = out(f), f.t2.group is not None
    k.positions_readable = True
    minute(f, (13, 46))
    check("TC-STRK-0296 195 of 260 by hand, the last 65 are bought, and then Kite does not answer the question for the positions for 13 minutes: nothing more is sent on no answer; once it answers, the leg is booked",
          held == ([("BUY", S, 65)], True) and out(f) == [("BUY", S, 65), ("SELL", W, 130)] and k.net == {S: 0, W: 130} and f.t2.group is None, (held, out(f), k.net))

    f = fleet(); k = f.kite
    k.hand(W, "SELL", 195)
    leave(f)
    k.positions_readable = False
    for m in range(32, 45):
        minute(f, (13, m))
    held = out(f, W), f.t2.group is not None
    k.positions_readable = True
    minute(f, (13, 46))
    check("TC-STRK-0296c the same with the wing: no answer is no reading, it is booked only when Kite answers again", held == ([("SELL", W, 65)], True) and out(f, W) == [("SELL", W, 65)] and k.net[W] == 0 and f.t2.group is None,
          (held, out(f), k.net))

    f = fleet(); k = f.kite
    k.net[S] = 0
    leave(f)
    k.net[S] = -260                                                 # (that answer was wrong)
    k.positions_readable = False
    for m in (31, 32, 33, 34):
        minute(f, (13, m))
        if m == 32:
            held = out(f)
    check("TC-STRK-0296b Kite showed nothing once and then gives no answer for minutes: nothing is sent for two minutes, then the exit goes out once as before (never blocked for good), and the user is told",
          held == [] and out(f) == OURS and f.t2.group is None and any("cannot see any more" in m for _, m in f.alerts), (held, out(f), f.alerts))

    for no, sym, q, want in (("0297", S, 130, [("BUY", S, 130)]), ("0297b", S, 195, [("BUY", S, 65)]), ("0297c", W, -195, [("SELL", W, 65)])):
        f = fleet(); k = f.kite                                     # Velvet's 130 are out, and it books that while Timberwolf asks
        third = L.Third(f, {sym: -130 if sym == S else 130})
        quiet(f.vet_exit)
        f.n0 = len(k.orders)
        k.net[sym] += q
        ask = f.t2._count_closed_outside
        f.t2._count_closed_outside = lambda g, st, leg: (ask(g, st, leg), leg == ("SELL" if sym == S else "HEDGE") and third.legs.clear())[0]
        leave(f)
        minute(f, (13, 32)), minute(f, (13, 33))
        check(f"TC-STRK-{no} the other strategy books its exit while Timberwolf asks, {260 - abs(q)} of the {'short' if sym == S else 'wing'} are left: exactly those are closed",
              out(f, sym) == want and k.net[sym] == 0 and f.t2.group is None, (out(f), k.net, f.crit))


# ── the stop order fires while it is being taken off ───────────────────────
def races(f, px, unnamed=0.0, hidden=False):
    """The stop fires just before the cancel reaches Kite; for so many seconds the list does not say which order it placed."""
    k, gid = f.kite, str(f.t2.group["sell"]["gtt_id"])
    real, lists = k.cancel_gtt_verified, k.get_gtts_or_none
    for g in k.gtts.values():                                       # (Velvet's own stop is not the question here)
        if str(g["id"]) != gid and g["symbol"] == S:
            g["status"] = "deleted"

    def cancel(g, retries=4):
        if str(g) == gid and k.gtts[gid]["status"] == "active":
            k.set_px(S, px)
            f.fired = k.clock.t
            f.stop_oid = k.orders[-1]["order_id"]
            if hidden:
                k.lag = (f.stop_oid,)
        return real(g, retries)

    def rows():
        out_ = [dict(r) for r in lists() or []]
        for r in out_:
            if str(r["id"]) == gid and r["status"] == "triggered" and k.clock.t - f.fired < unnamed:
                r["orders"] = [dict(o, result=None) for o in r["orders"]]
        return out_
    k.cancel_gtt_verified, k.get_gtts_or_none = cancel, rows
    k.gtt_last_state = lambda g: (k.gtts.get(str(g)) or {}).get("status", "missing")


def t_stop_fires():
    f = fleet(); k = f.kite
    sl = f.t2.group["sell"]["sl"]
    races(f, sl + 0.5)
    quiet(f.t2._live_sl_detected, {"exit_ts": f.ts_of(13, 31), "exit_price": sl, "exit_reason": "SL", "ambiguous": False})
    first = out(f), k.net[S], f.t2.group is not None
    quiet(f.t2_sweep)
    check("TC-STRK-0298 the price reaches the stop, and it fires while the app is taking it off: the app sends no buy-back of its own, Velvet's 130 stay",
          first == ([], -130, True) and out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130}, (first, out(f), k.net))
    px = next(o for o in k.orders if o["order_id"] == f.stop_oid)["average_price"]
    check("TC-STRK-0298b it is booked at the price of the stop's own order, and the hedge is sold", booked(f)[0] == "CLOSED" and abs(booked(f)[1] - px) < 0.01 and f.t2.group is None, (booked(f), px))

    f = fleet(); k = f.kite                                         # …and the monitor is quicker than the app
    races(f, sl + 0.5)
    cancel = k.cancel_gtt_verified
    k.cancel_gtt_verified = lambda g, retries=4: (cancel(g, retries), quiet(f.t2_sweep))[0]
    quiet(f.t2._live_sl_detected, {"exit_ts": f.ts_of(13, 31), "exit_price": sl, "exit_reason": "SL", "ambiguous": False})
    check("TC-STRK-0298c the monitor books that stop while the app is still taking it off: one exit, and the stop of the next trade is not held back",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None and not f.t2._defer_to_gtt, (out(f), k.net, f.t2._defer_to_gtt))

    f = fleet(); k = f.kite
    races(f, sl + 0.5)
    k.clock.t = f.ts_of(13, 30)
    leave(f)
    check("TC-STRK-0299 the stop fires while another exit takes it off: its order is the exit, no second buy-back", out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (out(f), k.net))

    f = fleet(); k = f.kite
    races(f, sl + 0.5, unnamed=2.0, hidden=True)
    real = k.get_gtts_or_none

    def rows():
        if k.clock.t - getattr(f, "fired", k.clock.t) >= 2.0:
            k.lag = ()
        return real()
    k.get_gtts_or_none = rows
    leave(f)
    check("TC-STRK-0299b … and for two seconds Kite neither names that order nor lists it: the app waits for it, no second buy-back",
          out(f) == [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None and k.clock.t - f.fired < 10, (out(f), k.net))

    f = fleet(); k = f.kite
    races(f, sl + 0.5, unnamed=1e9, hidden=True)
    leave(f)
    check("TC-STRK-0299c … and Kite never does: after a few seconds the exit goes on as before, and the user is told that it may have been bought back twice and what to do",
          k.clock.t - f.fired < 20 and f.t2.group is None and any("does not show which order it placed" in c and "sell them again once" in c for c in f.crit), (out(f), k.net, f.crit))

    f = fleet(); k = f.kite                                         # nobody else holds the option
    quiet(f.vet_exit)
    f.n0 = len(k.orders)
    races(f, sl + 0.5, unnamed=1e9, hidden=True)
    leave(f)
    check("TC-STRK-0299d nobody else holds the option and Kite never names the stop's order: the position shows that the short is gone, no second buy-back, and nobody is told of one",
          out(f, S) == [] and k.net[S] == 0 and not any("twice" in c for c in f.crit), (out(f), k.net, f.crit))

    for no, unnamed, what in (("0299e", 2.0, "after two seconds: no second buy-back"), ("0299f", 1e9, "never: the exit goes on as before, and the user is told")):
        f = fleet(); k = f.kite
        cancel, k.cancel_gtt_verified = k.cancel_gtt_verified, lambda g, retries=4: False
        k.reject[S] = "RMS: blocked"
        leave(f)                                                    # nothing worked: neither the stop is off nor the short bought back
        k.reject.clear(), f.crit.clear()
        k.cancel_gtt_verified = cancel
        f.n0 = len(k.orders)
        k.clock.t = f.ts_of(13, 32)
        races(f, sl + 0.5, unnamed=unnamed, hidden=True)
        rows_ = k.get_gtts_or_none
        k.get_gtts_or_none = lambda: (setattr(k, "lag", ()) if k.clock.t - getattr(f, "fired", k.clock.t) >= unnamed else None, rows_())[1]
        minute(f, (13, 32))
        told = any("sell them again once" in c for c in f.crit)
        check(f"TC-STRK-{no} the stop order fires while the app takes it off at the SECOND try of an exit, and Kite names its order {what}",
              f.t2.group is None and ((out(f, S) == [] and k.net[S] == -130 and not told) if unnamed < 9 else told), (out(f), k.net, f.crit))


# ── weekend trade, slow lists, restart, KILL ───────────────────────────────
def kick(f, sym, qty=65):
    f.t2.kick = {"group_id": "TMAK-S", "mode": "LIVE", "symbol": sym, "qty": qty, "entry": 100.0, "entry_ts": f.ts_of(13, 0), "side": "PE",
                 "entry_day": TM.ist_day_start(f.ts_of(13, 0)), "db_id": None, "exit_state": None, "order_id": "OLD", "sell_min": 560}


def t_weekend():
    f = fleet(); k = f.kite
    sym = F.sym(25000, "PE")
    k.net[sym] = 130
    kick(f, sym, 130)
    other = lambda: {sym: 130}                                      # noqa: E731
    BT.LEDGER.register("IC_V2", other)
    k.net[sym] = 65                                                 # of the 260 of both only 65 are left, and no order says why
    quiet(f.t2._wk_sell_inner, f.t2.kick, f.ts_of(13, 31), f.chain, "KILL")
    first = out(f, sym), k.net[sym], f.t2.kick is not None
    told = [c for c in f.crit if "weekend" in c]
    for m in (32, 33, 34):
        k.clock.t = f.ts_of(13, m)
        if f.t2.kick:
            quiet(f.t2._wk_sell_inner, f.t2.kick, f.ts_of(13, m), f.chain, "KILL")
    check("TC-STRK-0300 the weekend trade shares its option with another strategy and Kite shows only 65: those are sold and no more, no naked short; it is booked when nothing is left for two minutes",
          first == ([("SELL", sym, 65)], 0, True) and out(f, sym) == [("SELL", sym, 65)] and k.net[sym] == 0 and f.t2.kick is None, (first, out(f, sym), k.net, f.t2.kick))
    check("TC-STRK-0300b the user is not told to sell it", told and "send no order for it by hand" in told[0] and "SELL it manually" not in told[0], told)

    f = fleet(); k = f.kite                                         # long 65 of the strike that it is short of: -130 -130 +65
    kick(f, S)
    k.net[S] = -195
    t0 = k.clock.t
    quiet(f.t2._exit_sell_leg, f.t2.group, L.st_new(f))
    check("TC-STRK-0301 the weekend trade is long 65 of the strike that Timberwolf and Velvet are short of, and nothing is missing: the 130 are bought back at once as before, nobody is told that lots are missing",
          out(f) == [("BUY", S, 130)] and k.net[S] == -65 and k.clock.t - t0 < 2 and not f.alerts, (out(f), k.net, k.clock.t - t0, f.alerts))

    for no2, left in (("0301b", 0), ("0301c", 65)):
        f = fleet(); k = f.kite
        kick(f, S)
        k.net[S] = left
        leave(f), minute(f, (13, 32)), minute(f, (13, 33)), minute(f, (13, 34))
        check(f"TC-STRK-{no2} … and KILL closes both, with {left} in the line: nothing is left, on neither side", k.net[S] == 0 and f.t2.group is None and f.t2.kick is None, (out(f), k.net))


def t_slow():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 195)
    answer = k.get_open_positions_or_none

    def slow():
        k.clock.t += 4
        return answer()
    k.get_open_positions_or_none = slow
    t0 = k.clock.t
    sent = []
    real = k._new_order
    k._new_order = lambda *a, **kw: (sent.append(k.clock.t - t0), real(*a, **kw))[1]
    leave(f)
    check("TC-STRK-0302 Kite takes 4 seconds to show the positions: also then not more than the 65 that are left are bought, after one more look",
          out(f, S) == [("BUY", S, 65)] and k.net[S] == 0 and sent[0] < 10, (out(f), k.net, sent))

    f = fleet(); k = f.kite
    L.Third(f, {S: 195})                                            # one that is long of it: its lots hide ours in the net
    k.get_open_positions_or_none = slow
    answer = type(k).get_open_positions_or_none.__get__(k)
    leave(f)
    check("TC-STRK-0302b Kite is as slow, nothing is missing, and a third strategy is LONG of the option (the line reads 65): all 130 are bought back as before",
          out(f, S) == [("BUY", S, 130)] and k.net[S] == 65 and f.t2.group is None, (out(f), k.net))


def killed(f):
    """The app is killed in the middle of the exit: its order is out, and nothing of it is noted. Then it is started again."""
    f.t2._settle_leg_order = lambda st, leg, *a: None if st["working"].get(leg) else False
    leave(f)
    ok = restart(f)
    f.alerts.clear(), f.crit.clear()
    f.kite.clock.t += 90
    return ok


def t_restart():
    f = fleet(); k = f.kite
    p = k.px[S]
    k.hand(S, "BUY", 65)
    k.set_px(S, p + 10)
    ok = killed(f)
    first = out(f)
    leave(f, (13, 40)), minute(f, (13, 42))
    check("TC-STRK-0303 65 of Timberwolf's 130 were closed by hand, the app buys the other 65 and is killed before it notes that: after the restart that order is taken up, nothing more is bought, booked at the average of both",
          ok and first == [("BUY", S, 65)] and out(f) == [("BUY", S, 65), ("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None and booked(f) == ("CLOSED", p + 5),
          (ok, first, out(f), k.net, booked(f), f.crit))

    f = fleet(); k = f.kite
    ok = killed(f)
    t0 = k.clock.t
    leave(f, (13, 40))
    check("TC-STRK-0303b nothing by hand, and the app is killed after its full buy-back went out: it is taken up after the restart as before, nobody is told that lots are missing, and nothing waits",
          ok and out(f) == OURS and k.net == {S: -130, W: 130} and f.t2.group is None and not f.alerts and k.clock.t - t0 < 5, (ok, out(f), k.net, f.alerts, k.clock.t - t0))


def t_restart_two_orders():
    """── SAME_STRIKE_20270101 ── (DEF-439) The closing needed two orders (the first one filled only in part), and then the app is started again: what it had
    counted is forgotten, and the note of the exit names only the last order."""
    def stuck(f, sym):                                              # the first order fills 65 of 130 and is taken back
        f.kite.partial_once[sym], f.kite.modify_ok = 65, False
        leave(f)
        f.kite.modify_ok = True
        f.kite.set_px(sym, f.kite.px[sym] + 10)

    def again(f):
        ok = restart(f)
        f.alerts.clear(), f.crit.clear()
        f.kite.clock.t += 90
        leave(f, (13, 40)), minute(f, (13, 41)), minute(f, (13, 42))
        return ok
    two = [("BUY", S, 130), ("BUY", S, 65)]

    f = fleet(); k = f.kite
    p = k.px[S]
    stuck(f, S)
    real, f.t2._settle_leg_order = f.t2._settle_leg_order, lambda st, leg, *a: None if st["working"].get(leg) else False
    minute(f, (13, 32))                                             # …the other 65 are out, and the app is killed before it notes that
    first = out(f), k.net[S]
    ok = again(f)
    check("TC-STRK-0355 the buy-back filled 65 of 130, the other 65 are bought a minute later, and the app is started again before it has noted that: both orders are counted, nothing is bought a third time, Velvet's 130 stay",
          ok and first == (two, -130) and out(f) == two + [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (ok, first, out(f), k.net))
    check("TC-STRK-0355b … booked at the average of both orders, and nobody is told that something is missing or not confirmed", booked(f) == ("CLOSED", p + 5) and not f.alerts and not any("NOT CONFIRMED" in c for c in f.crit),
          (booked(f), p, f.alerts, f.crit))

    f = fleet(); k = f.kite
    k.reject[W] = "RMS: blocked"
    stuck(f, S)
    minute(f, (13, 32))
    first = out(f), k.net[S]
    k.reject.clear()
    ok = again(f)
    check("TC-STRK-0356 the short is bought back in two orders, Kite refuses the sale of the hedge, and the app is started again: nothing is bought a third time, only the hedge is sold, Velvet's 130 stay",
          ok and first == (two + [("SELL", W, 130)], -130) and out(f) == two + [("SELL", W, 130)] * 2 and k.net == {S: -130, W: 130} and f.t2.group is None
          and not any("NOT CONFIRMED" in m or "cannot tell" in m or "STILL OPEN" in m for m in [m for _, m in f.alerts] + f.crit), (ok, first, out(f), k.net, f.alerts, f.crit))

    f = fleet(); k = f.kite
    stuck(f, W)                                                     # (the short is closed in full before it)
    f.t2._settle_leg_order = lambda st, leg, *a: None if st["working"].get(leg) else False
    minute(f, (13, 32))
    ok = again(f)
    check("TC-STRK-0357 the same with the wing, sold in two orders before the restart: no third sale, Velvet's 130 stay",
          ok and out(f) == [("BUY", S, 130), ("SELL", W, 130), ("SELL", W, 65)] and k.net == {S: -130, W: 130} and f.t2.group is None, (ok, out(f), k.net))

    f = fleet(); k = f.kite
    stuck(f, S)
    k.net[S] += 65                                                  # 65 more are gone, and no order says why
    minute(f, (13, 32))
    check("TC-STRK-0358 no restart: 65 of 130 are bought, and then 65 of the line are missing without an order: the first order is not counted a second time, the other 65 are bought as before, and the user is told",
          out(f, S) == two and k.net[S] == -65 and f.t2.group is None and any("cannot tell whose" in m for _, m in f.alerts), (out(f), k.net, f.alerts))

    def unanswered(f, miss):                                        # started again, and one question for the orders gets no answer (0: every one does)
        ok, k = restart(f), f.kite
        k.clock.t += 90
        asked, real = [0], k.get_orders

        def orders():
            asked[0] += 1
            if asked[0] == miss:
                raise ConnectionError("no answer")
            return real()
        k.get_orders = orders
        leave(f, (13, 40)), minute(f, (13, 41)), minute(f, (13, 42))
        return ok
    bad = []
    for miss in range(0, 9):
        f = fleet(); k = f.kite
        stuck(f, S)
        ok = unanswered(f, miss)
        if not (ok and out(f) == two + [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None):
            bad.append((miss, out(f), dict(k.net), f.t2.group is not None))
    check("TC-STRK-0359 65 of 130 are bought, the app is started again, and any one of its questions for the orders gets no answer: the 65 are counted once, the other 65 are bought once", not bad, bad)

    f = fleet(); k = f.kite
    k.net[S] = -65                                                  # a late answer: in truth all 260 are there
    f.t2._settle_leg_order = lambda st, leg, *a: None if st["working"].get(leg) else False
    leave(f)
    first = out(f)
    k.net[S] = -195
    ok = again(f)
    check("TC-STRK-0360 Kite showed too few, so only 65 of 130 were bought, and the app is started again: that order is not taken for the whole buy-back, the other 65 follow before the hedge is sold",
          ok and first == [("BUY", S, 65)] and out(f) == [("BUY", S, 65)] * 2 + [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None, (ok, first, out(f), k.net))

    f = fleet(); k = f.kite
    stuck(f, S)
    k.reject[W] = "RMS: blocked"
    minute(f, (13, 32))
    k.reject.clear()
    for o in k.orders:
        if o["tradingsymbol"] == S and o["transaction_type"] == "BUY":
            o["average_price"] = 0
    ok = again(f)
    check("TC-STRK-0361 the same as 0356, and Kite lists both buy-backs without a price: the exit is not stopped by that, nothing is bought again, the short is booked at the app's own price",
          ok and out(f, S) == two and k.net == {S: -130, W: 130} and f.t2.group is None and booked(f)[0] == "CLOSED" and booked(f)[1] > 0, (ok, out(f), k.net, booked(f)))

    bad = []
    for miss in range(0, 9):
        f = fleet(); k = f.kite
        k.partial_once[S] = 65
        f.t2._settle_leg_order = lambda st, leg, *a: None if st["working"].get(leg) else False
        leave(f)                                                    # 65 of 130 are bought, the order still works, and the app is killed
        first = out(f), k.net[S]
        ok = unanswered(f, miss)
        if not (ok and first == ([("BUY", S, 130)], -195) and k.net == {S: -130, W: 130} and out(f, W) == [("SELL", W, 130)] and f.t2.group is None):
            bad.append((miss, first, out(f), dict(k.net), f.t2.group is not None))
    check("TC-STRK-0362 the app is killed while its buy-back has 65 of 130 and still works, and is started again (also when any one of its questions for the orders gets no answer): that order is taken up, in all 130 are bought, Velvet's 130 stay", not bad, bad)


def t_confirmed_later():
    """── SAME_STRIKE_20270101 ── (DEF-439) The closing order can be neither confirmed nor cancelled in its own minute, and it has filled when the app
    looks at it in the next one. Was it for the whole leg, or only for as many lots as Kite showed?"""
    def late(f, sym, shows=None, unpriced=False):
        """Minute 1: the order rests, and Kite shows only so many of the line (shows: a wrong answer). Then it fills, and Kite answers rightly."""
        k, txn = f.kite, "BUY" if sym == S else "SELL"
        real = k.get_open_positions_or_none
        if shows is not None:
            k.get_open_positions_or_none = lambda: [dict(r, quantity=shows) if r["tradingsymbol"] == sym else r for r in real()]
        k.cancel_ok = k.modify_ok = False
        k.stale_ltp[sym] = k.px[sym] + (-20 if txn == "BUY" else 20)
        leave(f)
        first = out(f, sym), f.t2.group is not None
        k.get_open_positions_or_none = real
        k.cancel_ok = k.modify_ok = True
        k.stale_ltp.clear()
        o = next(o for o in reversed(k.orders) if o["tradingsymbol"] == sym)
        k.set_px(sym, o["price"] + (-1 if txn == "BUY" else 1))
        if unpriced:
            o["average_price"] = 0
        return first, o["status"]

    f = fleet(); k = f.kite
    was = late(f, S, shows=-65)
    minute(f, (13, 32)), minute(f, (13, 33))
    check("TC-STRK-0360b Kite showed too few for a moment, so only 65 of 130 were bought, and that order is confirmed a minute later: it is not taken for the whole buy-back, the other 65 follow before the hedge is sold, Velvet's 130 stay",
          was == (([("BUY", S, 65)], True), "COMPLETE") and out(f) == [("BUY", S, 65)] * 2 + [("SELL", W, 130)] and k.net == {S: -130, W: 130} and f.t2.group is None and booked(f)[0] == "CLOSED",
          (was, out(f), k.net, booked(f)))
    quiet(f.vet_exit)
    check("TC-STRK-0360c Velvet then leaves: the account is flat, no short is left without its hedge", flat(f), k.net)

    f = fleet(); k = f.kite
    was = late(f, W, shows=65)
    minute(f, (13, 32)), minute(f, (13, 33))
    check("TC-STRK-0360d the same with the wing: the other 65 are sold too, Velvet's 130 stay",
          was == (([("SELL", W, 65)], True), "COMPLETE") and out(f) == [("BUY", S, 130)] + [("SELL", W, 65)] * 2 and k.net == {S: -130, W: 130} and f.t2.group is None, (was, out(f), k.net))

    bad = []
    for sym in (S, W):
        for unpriced in (False, True):
            f = fleet(); k = f.kite
            was = late(f, sym, unpriced=unpriced)
            if unpriced:
                k.book_down = "raises"                              # (and the list of orders gives no answer in that minute)
            minute(f, (13, 32))
            k.book_down = None
            minute(f, (13, 33))
            if not (was[1] == "COMPLETE" and out(f) == OURS and k.net == {S: -130, W: 130} and f.t2.group is None):
                bad.append((sym, unpriced, was, out(f), dict(k.net), f.t2.group is not None))
    check("TC-STRK-0360e the order was for all 130, of the short or of the wing, and is confirmed a minute later, also without a price and while the list of orders gives no answer: nothing is sent a second time, Velvet's 130 stay", not bad, bad)

    f = fleet(); k = f.kite
    k.hand(S, "BUY", 195)
    was = late(f, S)
    minute(f, (13, 32)), minute(f, (13, 33))
    check("TC-STRK-0360f the user had really bought back 195 of the 260, and the order for the other 65 is confirmed a minute later: nothing more is bought, the account is not long",
          was == (([("BUY", S, 65)], True), "COMPLETE") and out(f) == [("BUY", S, 65), ("SELL", W, 130)] and k.net == {S: 0, W: 130} and f.t2.group is None, (was, out(f), k.net))

    f = fleet(); k = f.kite                                         # nobody else holds the option
    quiet(f.vet_exit)
    f.n0 = len(k.orders)
    k.hand(S, "BUY", 65)
    was = late(f, S)
    k.positions_readable = False
    minute(f, (13, 32))
    k.positions_readable = True
    minute(f, (13, 33))
    check("TC-STRK-0360g nobody else holds the option, 65 of 130 were bought back by hand, the order for the other 65 is confirmed a minute later and the positions cannot be read then: nothing more is bought, the account is flat",
          was == (([("BUY", S, 65)], True), "COMPLETE") and out(f) == [("BUY", S, 65), ("SELL", W, 130)] and flat(f) and f.t2.group is None, (was, out(f), k.net))


def t_kill():
    f = fleet(); k = f.kite
    k.hand(S, "BUY", 195), k.hand(W, "SELL", 195)
    with A.kill_button(f) as b:
        b.kill("TMA_V2")
        for _ in range(3):
            b.now[0] += 60
            k.clock.t += 60
            b.kill("TMA_V2")
    check("TC-STRK-0304 KILL after 195 of 260 of both legs were closed by hand, pressed again until it is done: 65 and 65 are closed, never more, no open position the other way round",
          out(f) == [("BUY", S, 65), ("SELL", W, 65)] and k.net == {S: 0, W: 0} and f.t2.group is None, (out(f), k.net, f.crit))
    quiet(f.vet_exit)
    check("TC-STRK-0304b Velvet then leaves: nothing is sent for it, the account is flat", flat(f) and len(out(f)) == 2, (out(f), k.net))


if __name__ == "__main__":
    for fn in (t_part_of_the_line, t_nothing_left, t_as_before, t_cannot_tell, t_stop_fires, t_weekend, t_slow, t_restart, t_restart_two_orders, t_confirmed_later, t_kill):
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
    print("\nALL TIMBERWOLF SAME-STRIKE CHECKS PASSED")
