# backend/app/engine/ic/test_ic_adjust_part.py
#
# ── ADJ_PART_FILL_20270102 ── (TD-456, DEF-446) Icarus and Icefield on LIVE: the adjustment buy is filled only in part, or Zerodha
# does not say how it ended. What was bought is a leg of the condor, with its own stop order, and is sold like any other; before, the
# app dropped the adjustment and those units stayed in the account, seen by nobody. The REAL condor manager and its stop monitor
# behind the real order facade on the Fleet's one Kite-shaped account (as test_ic_same_strike.py).
#   TC-ADJP-0001…0009  a part is bought and the rest is over
#   TC-ADJP-0010…0019  several orders (more units than one order may have); the condor's own entry
#   TC-ADJP-0020…0039  an order that is neither filled nor cancelled: the app follows it until it is
#   TC-ADJP-0040…0049  what stays as it was
#   TC-ADJP-0060…0099  a close, a sale by hand or a restart in the middle of it; two closes at once
# Run:  python3 scripts/run_suites.py backend/app/engine/ic/test_ic_adjust_part.py
import json
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_ic_same_strike as SS                                   # noqa: E402
from app.engine.ic import ic_carry_store                           # noqa: E402
from app.engine.ic import ic_group_manager as ICM                  # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, G_OPEN, L_CLOSED, L_OPEN  # noqa: E402
from app.event_bus import alert_words as AW                        # noqa: E402
from app.execution import broker_truth as BT                       # noqa: E402

FAILS = []
S, P, X, Q = SS.S, SS.P, SS.X, SS.Q                                # the condor's shorts, the adjustment's option, 195 units of each leg
quiet, leg, gtts, out, books = SS.quiet, SS.leg, SS.gtts, SS.out, SS.books


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:900]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def begin(sid="IC_V2", freeze=1800, tigris=False):
    """L1 was stopped at the broker; its adjustment buy is due at the next look."""
    f = SS.fleet(sid=sid, tigris=tigris, freeze=freeze)
    k = f.kite
    f.rows, f.closed, f.said = [], [], []
    ICM.insert_trade = lambda **kw: f.rows.append(kw)
    ICM.close_trade = lambda **kw: f.closed.append(kw)
    ICM.notify_trade_entry = lambda d: f.said.append(d)
    k.set_px(P, 60.0), k.set_px(S, 140.0)
    quiet(f.ic_sweep)
    assert leg(f, "L1").state == L_CLOSED and "L1" in f.ic._pending_adjust
    f.n0, f.alerts, f.t = len(k.orders), [], int(time.time()) + 61
    return f


def later(f, s=6):
    """The engine's next look, s seconds later."""
    f.t += s
    f.kite.clock.t += s
    quiet(f.ic.process_due, f.t)


def buy(f, part=65, **kw):
    """The adjustment buy goes out; `part` of its 195 are filled, the rest rests out of reach."""
    if part:
        f.kite.partial_once[X] = part
    quiet(f.ic.process_due, f.t)
    return f


def adj(f):
    return f.ic.current_group().legs.get("L1A")


def parts(f):
    """Every leg that came from the adjustment buy of L1: a later part of it is a leg of its own."""
    return {i: l.qty for i, l in f.ic.current_group().legs.items() if l.is_adjust and l.adjust_of == "L1"}


def stops(f):
    return [(g["side"], g["qty"], g["trigger"]) for g in f.kite.active_gtts() if g["symbol"] == X]


def rest_of(f):
    return next(o for o in f.kite.orders if o["tradingsymbol"] == X and o["status"] == "OPEN")


def ends(f, filled, how="CANCELLED"):
    """The resting order ends at the exchange with `filled` units in all."""
    o, k = rest_of(f), f.kite
    k.net[X] = k.net.get(X, 0) + filled - o["filled_quantity"]
    o.update(status=how, filled_quantity=filled, pending_quantity=0, average_price=k.px[X] if filled else 0.0)


def unsure(part=65, **kw):
    """`part` is filled, and the order can neither be read as over nor be cancelled."""
    f = begin(**kw)
    f.kite.cancel_ok = False
    if not part:                                                   # (nothing of it is filled)
        real, tick = f.kite._new_order, f.kite.tick
        f.kite._new_order = lambda s, *a, **k: real(s, *a, **dict(k, match=False) if s == X else k)
        f.kite.tick = lambda: None
        buy(f, None)
        f.kite._new_order, f.kite.tick = real, tick
        rest_of(f)["price"] = 0.05                                 # (the market does not reach it)
        return f
    buy(f, part)
    return f


def fills(f, units):
    """The resting order fills up to `units` at the exchange, and goes on resting."""
    o, k = rest_of(f), f.kite
    k.net[X] = k.net.get(X, 0) + units - o["filled_quantity"]
    o.update(filled_quantity=units, pending_quantity=Q - units, average_price=k.px[X])


def two_orders(f):
    """130 in one order, filled; the second one, for 65 more, hangs with nothing filled."""
    k = f.kite
    k.cancel_ok = False
    real, n = k._new_order, [0]

    def hangs(s, txn, qty, px, **kw):
        n[0] += s == X and txn == "BUY"
        return real(s, txn, qty, px, **dict(kw, match=False)) if s == X and txn == "BUY" and n[0] == 2 else real(s, txn, qty, px, **kw)
    k._new_order = hangs
    tick, k.tick = k.tick, lambda: None if n[0] >= 2 else tick()
    buy(f, None)
    k.tick = tick
    rest_of(f)["price"] = 0.05                                     # (the market does not reach it)
    return f


def codes(f):
    return [c for c, _ in f.alerts]


# ── a part is bought and the rest is over ───────────────────────────────────
def t_part():
    for sid in ("IC_V2", "IC_V4"):
        f = buy(begin(sid)); k = f.kite
        a = adj(f)
        check(f"TC-ADJP-0001 {sid}: the adjustment buys 65 of its 195 and the rest is cancelled: the 65 are a leg of the condor",
              a is not None and a.state == L_OPEN and a.qty == 65 and k.net[X] == 65 and f.ic._rt["L1A"]["slices"] == [65] and books(f)[0], (a, k.net, f.alerts))
        if a is None:
            return
        check(f"TC-ADJP-0002 {sid}: ...with one stop order at Zerodha, for 65, 30% under the price they were bought at", stops(f) == [("SELL", 65, 42.0)] and a.entry_price == 60.0, (stops(f), a))
        check(f"TC-ADJP-0003 {sid}: ...in the trade book and in the message with 65 units, one lot, not 195",
              [(r["symbol"], r["qty"]) for r in f.rows] == [(X, 65)] and [d["quantity"] for d in f.said] == [65], (f.rows, f.said))
        words = [m for c, m in f.alerts if c == "IC_ADJ_PART"]
        check(f"TC-ADJP-0004 {sid}: ...and the user is told once: 65 of 195, and no 'dropped'",
              len(words) == 1 and "65" in words[0] and "195" in words[0] and "IC_ADJ_DROPPED" not in codes(f), f.alerts)
        k.set_px(X, 41.9)
        quiet(f.ic_sweep)
        check(f"TC-ADJP-0005 {sid}: ...the price falls to the stop: exactly 65 are sold, once, and the leg is booked",
              k.net[X] == 0 and [(o["transaction_type"], o["quantity"]) for o in k.orders[f.n0:] if o["tradingsymbol"] == X] == [("BUY", Q), ("SELL", 65)]
              and adj(f).state == L_CLOSED and books(f)[0], (k.net, adj(f)))

    f = buy(begin()); k = f.kite
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-ADJP-0006 closed by the app instead: one sale of 65, no stop order is left, the condor is done",
          out(f, X) == [("BUY", X, Q), ("SELL", X, 65)] and not k.active_gtts() and f.ic.current_group().state == G_CLOSED and not any(k.net.values()), (out(f, X), k.net))

    f = buy(begin())
    SS.restart(f)
    a = adj(f)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-ADJP-0007 the app is started again: the leg comes back with 65 units and its stop order, and is sold with 65",
          a is not None and a.qty == 65 and out(f, X)[-1] == ("SELL", X, 65) and not any(f.kite.net.values()), (a, out(f, X)))

    f = buy(begin())
    ok = quiet(f.ic.commit_carry, "LIVE")
    saved = ic_carry_store.load_carry("IC_V2") or {}
    row = next((x for x in saved.get("legs", []) if x["leg_id"] == "L1A"), {})
    check("TC-ADJP-0008 held overnight: 65 units are saved for the morning sale", ok and row.get("qty") == 65 and saved["rt"]["L1A"]["slices"] == [65], saved)

    f = begin(); k = f.kite
    SS.Ember(f, X)                                                 # 130 of the same option
    f.n0 = len(k.orders)
    buy(f)
    quiet(f.ic.force_square_off_all, "EOD")
    check("TC-ADJP-0009 Ember holds 130 of the same option: the condor sells its own 65, Ember's stay", out(f, X) == [("BUY", X, Q), ("SELL", X, 65)] and k.net[X] == 130 and books(f)[0], (out(f, X), k.net))


# ── several orders ──────────────────────────────────────────────────────────
def second_order(f, sym, n, how):
    """The broker's answer to the n-th order for `sym`: refused, or none at all."""
    k, real, seen = f.kite, f.kite._new_order, [0]

    def place(s, *a, **kw):
        if s == sym:
            seen[0] += 1
            if seen[0] == n:
                e = RuntimeError("Insufficient funds")
                if how == "no answer":
                    e = ICM._NA.NotKnownYet("no answer")
                raise e
        return real(s, *a, **kw)
    k._new_order = place


def t_orders():
    for how in ("refused", "no answer"):
        f = begin(freeze=130); k = f.kite
        second_order(f, X, 2, how)
        buy(f, None)
        a = adj(f)
        check(f"TC-ADJP-0010 the buy goes out in two orders, the first (130) is filled, the second is {how}: the 130 are a leg with their stop order",
              a is not None and a.qty == 130 and [s[:2] for s in stops(f)] == [("SELL", 130)] and [r["qty"] for r in f.rows] == [130] and books(f)[0], (a, stops(f), f.alerts))
        if a:
            quiet(f.ic.force_square_off_all, "EOD")
            check(f"TC-ADJP-0011 ...({how}) and are sold with 130", k.net[X] == 0 and out(f, X)[-1] == ("SELL", X, 130), out(f, X))

    f = begin(freeze=65); k = f.kite
    real, n = k._new_order, [0]

    def third(s, *a, **kw):
        n[0] += s == X
        if s == X and n[0] == 3:
            k.reject[X] = "margin"
        return real(s, *a, **kw)
    k._new_order = third
    buy(f, None)
    a = adj(f)
    check("TC-ADJP-0012 three orders, the last one is rejected by the exchange: 130 in two parts, each with its stop order",
          a is not None and a.qty == 130 and f.ic._rt["L1A"]["slices"] == [65, 65] and [s[:2] for s in stops(f)] == [("SELL", 65)] * 2, (a, stops(f)))

    for sym, side, name in ((S, "SELL", "sold leg"), (SS.W, "BUY", "bought wing")):
        f = SS.A.fleet(SS.Kite(SS.F.prices())); k = f.kite
        k.clock.t = time.time()
        f.alerts = []
        ICM.record_alert = lambda code, msg="", f=f, **kw: f.alerts.append((code, msg))
        cfg = ICM.load_strategy_config
        ICM.load_strategy_config = lambda s, cfg=cfg: dict(cfg(s), freeze_qty=130)
        second_order(f, sym, 2, "refused")
        ok = quiet(f.ic_enter)
        check(f"TC-ADJP-0013 the condor's own entry, a {name} in two orders, the second is refused: all of it is undone, the first 130 too",
              not ok and not any(k.net.values()), (ok, k.net))


# ── an order that is neither filled nor cancelled ───────────────────────────
def t_followed():
    f = unsure(); k = f.kite
    wings = [leg(f, w).state for w in ("L3", "L4")]
    for _ in range(3):
        later(f)
    held = BT.LEDGER.holders(X, me="VET_V1") or {}
    check("TC-ADJP-0020 65 are filled, the rest cannot be cancelled: the 65 are a leg with their stop order at once, no second buy goes out, the wings stay, and the option counts as the condor's",
          parts(f) == {"L1A": 65} and stops(f) == [("SELL", 65, 42.0)] and out(f, X) == [("BUY", X, Q)] and wings == [L_OPEN] * 2 == [leg(f, w).state for w in ("L3", "L4")] and "IC_V2" in held, (parts(f), stops(f), out(f, X), held))
    opened = [m for c, m in f.alerts if c == "IC_ADJ_OPEN"]
    check("TC-ADJP-0021 ...the user is told that the app goes on asking, once in these seconds, and not that it was dropped",
          len(opened) == 1 and X in opened[0] and "65 are known" in opened[0] and "IC_ADJ_DROPPED" not in codes(f), f.alerts)
    k.cancel_ok = True
    later(f)
    a = adj(f)
    check("TC-ADJP-0022 ...Zerodha takes the cancel at last: it stays at the 65, with one stop order, one row, and now the message that it was a part",
          a is not None and a.qty == 65 and stops(f) == [("SELL", 65, 42.0)] and [r["qty"] for r in f.rows] == [65] and "IC_ADJ_PART" in codes(f) and books(f)[0], (a, stops(f), f.alerts))
    later(f), later(f)
    check("TC-ADJP-0023 ...and that happens once", len(f.rows) == 1 and len(stops(f)) == 1 and not k.open_orders(), (f.rows, stops(f)))

    f = unsure(); k = f.kite
    ends(f, Q, "COMPLETE")
    later(f)
    a = parts(f)
    check("TC-ADJP-0024 the order fills completely after all: the other 130 are a second leg with their own stop order, and no word of a part",
          a == {"L1A": 65, "L1AA": 130} and sorted(s[1] for s in stops(f)) == [65, 130] and [r["trade_class"] for r in f.rows] == ["L1A", "L1AA"] and "IC_ADJ_PART" not in codes(f) and "IC_ADJUST" in codes(f) and books(f)[0], (a, stops(f), f.alerts))

    f = unsure(0); k = f.kite
    later(f)
    ends(f, 0)
    later(f)
    check("TC-ADJP-0025 nothing of it was filled, and it is over: no leg, the user is told that nothing was bought, and the wings may go",
          adj(f) is None and k.net[X] == 0 and codes(f).count("IC_ADJ_DROPPED") == 1 and not f.ic._adj_open and "L1A" not in f.ic._rt and not (BT.LEDGER.holders(X, me="VET_V1") or {}), (f.alerts, f.ic._rt.keys()))

    f = unsure(); k = f.kite
    read = k.get_order_fill
    k.get_order_fill = lambda oid: {"status": None, "avg_price": 0.0, "filled_qty": 0, "found": False}
    later(f), later(f)
    dark = parts(f)
    k.get_order_fill = read
    ends(f, 130)
    later(f)
    check("TC-ADJP-0026 the list of orders cannot be read for a while, and meanwhile 130 were filled: nothing is guessed, then the other 65 join",
          dark == {"L1A": 65} and parts(f) == {"L1A": 65, "L1AA": 65} and [s[:2] for s in stops(f)] == [("SELL", 65)] * 2, (dark, parts(f)))

    f = unsure(); k = f.kite
    SS.restart(f)
    later(f)
    still = dict(f.ic._adj_open)
    k.cancel_ok = True
    later(f)
    check("TC-ADJP-0027 the app is started again meanwhile: it goes on asking until the order is over, and the 65 stay one leg with one stop order",
          list(still) == ["L1"] and not f.ic._adj_open and parts(f) == {"L1A": 65} and stops(f) == [("SELL", 65, 42.0)] and out(f, X) == [("BUY", X, Q)], (still, adj(f), out(f, X)))

    f = begin(freeze=130); k = f.kite                              # 130 filled, then the order for 65 more hangs with nothing filled
    k.cancel_ok = False
    real, n = k._new_order, [0]

    def hangs(s, txn, qty, px, **kw):
        n[0] += s == X
        return real(s, txn, qty, px, **dict(kw, match=False)) if s == X and n[0] == 2 else real(s, txn, qty, px, **kw)
    k._new_order = hangs
    tick, k.tick = k.tick, lambda: None if n[0] >= 2 else tick()
    buy(f, None)
    first = parts(f)
    k.tick = tick
    ends(f, 65, "COMPLETE")
    later(f)
    check("TC-ADJP-0028 two orders, the second one hangs: once it is filled, the units of both are legs, each with its stop order",
          first == {"L1A": 130} and parts(f) == {"L1A": 130, "L1AA": 65} and sorted(s[1] for s in stops(f)) == [65, 130], (first, adj(f), stops(f)))


def t_closed_meanwhile():
    for how in ("square off", "KILL"):
        f = unsure(); k = f.kite
        quiet(f.ic.force_square_off_all, "MANUAL") if how == "square off" else quiet(f.ic.kill_all)
        none = parts(f)
        flat = not any(k.net.values())
        ends(f, 130)
        later(f)
        check(f"TC-ADJP-0030 {how} while the order hangs: everything is closed, the 65 that are known too; when the order is over with 130, the other 65 are sold at once",
              none == {"L1A": 65} and flat and k.net[X] == 0 and out(f, X)[1:] == [("SELL", X, 65)] * 2 and not k.active_gtts() and f.ic.current_group().state == G_CLOSED, (none, k.net, out(f, X)))
        check(f"TC-ADJP-0031 ...({how}) and booked: a row for each, closed as MANUAL", [r["qty"] for r in f.rows] == [65, 65] and f.closed[-1]["exit_reason"] == "MANUAL" and ic_carry_store.load_session("IC_V2") is None, (f.rows, f.closed))

        f = unsure(); k = f.kite
        k.cancel_ok = True                                         # (now Zerodha takes it)
        quiet(f.ic.force_square_off_all, "MANUAL") if how == "square off" else quiet(f.ic.kill_all)
        check(f"TC-ADJP-0032 {how}, and now the order can be cancelled: its 65 are sold with the rest", not any(k.net.values()) and not k.active_gtts() and not k.open_orders()
              and f.ic.current_group().state == G_CLOSED, k.net)

    f = unsure(); k = f.kite
    quiet(f.ic.force_square_off_all, "MANUAL")
    SS.restart(f)
    ends(f, 130)
    asked = f.ic.has_open_group() or f.ic.second_pending()
    later(f)
    check("TC-ADJP-0033 closed by hand while the order hangs, and the app is started again: the engine still asks for it, and sells the 65 that were filled since",
          asked and k.net[X] == 0 and len(out(f, X)) == 3 and out(f, X)[-1] == ("SELL", X, 65), (asked, k.net, out(f, X)))


def t_evening():
    f = unsure(); k = f.kite
    f.now = f.now.replace(hour=15, minute=45, second=31)
    first = quiet(f.ic.commit_carry, "LIVE")
    ends(f, 65)                                                    # the exchange has ended the day's orders
    second = quiet(f.ic.commit_carry, "LIVE")
    saved = ic_carry_store.load_carry("IC_V2") or {}
    check("TC-ADJP-0034 the evening comes: the night's list waits until the order is over, then it has the 65 too",
          first is False and second is True and {x["leg_id"]: x["qty"] for x in saved["legs"]}.get("L1A") == 65, (first, second, saved))

    f = unsure()
    f.now = f.now.replace(hour=15, minute=56)
    ok = quiet(f.ic.commit_carry, "LIVE")
    gone = [m for c, m in f.alerts if c == "IC_ADJ_UNKNOWN"]
    night = {x["leg_id"]: x["qty"] for x in (ic_carry_store.load_carry("IC_V2") or {"legs": []})["legs"]}
    check("TC-ADJP-0035 Zerodha does not say it until 15:55: the 65 that are known to be bought are saved for the morning with the other legs, with their stop order, "
          "and the user is told once to look in Kite for more", ok is True and len(gone) == 1 and X in gone[0] and not f.ic._adj_open and night.get("L1A") == 65 and len(night) == 4
          and stops(f) == [("SELL", 65, 42.0)], (ok, night, f.alerts))

    f = unsure()                                                   # the app is ended while the order hangs, and started again the next morning
    m = SS.manager(f)
    assert quiet(m.restore_session_payload, ic_carry_store.load_session("IC_V2"), adopt_as_carry=True)
    f.now = f.now + timedelta(days=1)
    later(f), later(f)
    check("TC-ADJP-0036 the next day, when that order is in no list any more: the user is told once, and nothing is sent before the morning sale",
          codes(f).count("IC_ADJ_UNKNOWN") == 1 and not f.ic._adj_open and out(f, X) == [("BUY", X, Q)] and adj(f).carried, (f.alerts, out(f, X), adj(f)))
    quiet(f.ic.morning_square_off)
    check("TC-ADJP-0036b ...and that sells the 65", out(f, X)[-1] == ("SELL", X, 65) and f.kite.net[X] == 0 and adj(f).state == L_CLOSED, (out(f, X), adj(f)))

    f = unsure()                                                   # everything else is closed by hand, and nobody says how the order ended
    quiet(f.ic.force_square_off_all, "MANUAL")
    f.now = f.now.replace(hour=15, minute=56)
    later(f)
    n = len(f.alerts)
    later(f, 301), later(f, 301)
    check("TC-ADJP-0039 the condor is closed and Zerodha does not say it until 15:55: the user is told then, and not every five minutes until midnight",
          codes(f).count("IC_ADJ_UNKNOWN") == 1 and not f.ic._adj_open and len([c for c in codes(f)[n:] if c == "IC_ADJ_OPEN"]) == 0, f.alerts[-4:])


# ── what stays as it was ────────────────────────────────────────────────────
def t_as_before():
    f = buy(begin(), None); k = f.kite
    check("TC-ADJP-0040 filled completely: a leg of 195, one stop order, one row, one message, no word of a part",
          adj(f).qty == Q and stops(f) == [("SELL", Q, 42.0)] and [r["qty"] for r in f.rows] == [Q] and codes(f) == ["IC_MTC", "IC_ADJUST"], (adj(f), f.alerts))

    f = begin(); k = f.kite
    k.reject[X] = "Insufficient funds"
    buy(f, None)
    check("TC-ADJP-0041 rejected, nothing bought: dropped with one message, as before", adj(f) is None and codes(f) == ["IC_MTC", "IC_ADJ_DROPPED"] and "L1A" not in f.ic._rt and not k.net.get(X), f.alerts)

    f = unsure()                                                   # the texts as the app really sends them, as an alert and on Telegram
    f.now = f.now + timedelta(days=1)
    later(f)
    g, h = unsure(0), unsure(0)
    for x in (g, h):
        fills(x, 65)
    g.kite.hand(X, "SELL", 65)
    h.ic._adj_open["L1"]["leg"].expiry, h.now = h.now.strftime("%Y-%m-%d"), h.now.replace(hour=15, minute=31)
    for x in (g, h):
        x.kite.cancel_ok = True
        ICM._now_ist = lambda x=x: x.now
        ICM.record_alert = lambda code, msg="", x=x, **kw: x.alerts.append((code, msg))
        later(x)
    said = dict(f.alerts + g.alerts + h.alerts + buy(begin()).alerts)
    for code, kind in (("IC_ADJ_PART", "adj_part"), ("IC_ADJ_OPEN", "adj_open"), ("IC_ADJ_UNKNOWN", "adj_lost"), ("IC_ADJ_BY_HAND", "adj_hand"), ("IC_ADJ_EXPIRED", "expired_kite")):
        kinds = [AW.kind_of(code, said[code])] + [AW.kind_of("CRITICAL", said[code])] * (code != "IC_ADJ_PART")
        check(f"TC-ADJP-0042 {code} has its own words for the user", set(kinds) == {kind}, (kinds, said[code]))


# ── found while the change was read again ───────────────────────────────────
def t_same_second():
    for how in ("square off", "KILL"):
        f = unsure(0); k = f.kite
        ends(f, 65)
        real, box, seen = f.ic._protect_adjust_long, [], []

        def slow(*a, **kw):                                            # the button is pressed while the engine takes the 65 over
            t = threading.Thread(target=lambda: f.ic.force_square_off_all("MANUAL") if how == "square off" else f.ic.kill_all())
            t.start()
            box.append(t)
            t.join(0.2)
            seen.append(out(f, X))
            return real(*a, **kw)
        f.ic._protect_adjust_long = slow
        later(f)
        box[0].join(20)
        check(f"TC-ADJP-0050 {how} in the second in which the app takes the 65 over: they get their row first, then they are sold once, and no stop order is left",
              seen == [[("BUY", X, Q)]] and out(f, X) == [("BUY", X, Q), ("SELL", X, 65)] and k.net[X] == 0 and not k.active_gtts() and len(f.rows) == 1
              and [c["exit_reason"] for c in f.closed][-1:] == ["MANUAL"] and not box[0].is_alive(), (seen, out(f, X), k.net, k.active_gtts()))


def t_expiry():
    f = unsure(); k = f.kite
    day = adj_expiry = "2026-11-17"
    f.ic._adj_open["L1"]["leg"].entry_date = day                   # (the condor was entered on its expiry day)
    for a in f.ic.current_group().legs.values():
        a.entry_date = day
    f.ic._adj_open["L1"]["day"] = day
    f.now = datetime(2026, 11, 17, 15, 28, 5, tzinfo=f.now.tzinfo)
    quiet(f.ic.expiry_square_off, adj_expiry)
    flat = all(q == 0 for s, q in k.net.items() if s != X)
    asks = f.ic.second_pending()
    ends(f, 65)
    later(f)                                                       # the engine's next look: it asks, then it closes what expires today
    quiet(f.ic.expiry_square_off, adj_expiry)
    check("TC-ADJP-0037 15:28 on the expiry day while the order hangs: the other legs are closed; the 65 are sold at the look at which they are known",
          flat and asks and not any(k.net.values()) and not k.active_gtts() and f.ic.current_group().state == G_CLOSED, (flat, asks, k.net, f.ic.current_group().state))


def t_second_side():
    """The other side is stopped as well while the first adjustment's order hangs."""
    f = unsure(); k = f.kite
    k.set_px(P, 98.0)                                              # (its stop is at its cost, 97, by now)
    quiet(f.ic_sweep)
    later(f, 70), later(f)
    stopped, wings = leg(f, "L2").state == L_CLOSED, [leg(f, w).state for w in ("L3", "L4")]
    ends(f, 65)
    later(f)
    check("TC-ADJP-0038 the other sold leg is stopped too while the order hangs: the wings wait for it, then the 65 join and the wings are sold",
          stopped and wings == [L_OPEN] * 2 and [leg(f, w).state for w in ("L3", "L4")] == [L_CLOSED] * 2 and adj(f) is not None and adj(f).qty == 65 and f.ic.current_group().state == G_OPEN and books(f)[0], (stopped, wings, [(a.leg_id, a.state) for a in f.ic.current_group().legs.values()], codes(f), f.now, k.open_orders()))



# ── found by the review of the change (TC-ADJP-0060…0079) ───────────────────
def t_review_kill():
    f = unsure(); k = f.kite                                       # the other side is stopped too, and its adjustment is due in a minute
    k.set_px(P, 98.0)
    quiet(f.ic_sweep)
    f.ic._pending_adjust["L2"] = f.t + 60
    quiet(f.ic.force_square_off_all, "MANUAL")
    later(f, 70), later(f)
    check("TC-ADJP-0060 closed by hand while one adjustment's order hangs and the other side's adjustment is due: nothing more is bought",
          not [o for o in out(f) if o[0] == "BUY" and o[1] not in (X, P)] and "L2A" not in f.ic.current_group().legs, (out(f), f.ic.pending_view()))

    for how in ("square off", "KILL"):
        for end in ("hangs", "part", "full"):
            f = begin(); k = f.kite
            close = (lambda f=f: f.ic.force_square_off_all("MANUAL")) if how == "square off" else (lambda f=f: f.ic.kill_all())
            real = f.ic._place_and_confirm
            k.cancel_ok = end != "hangs"

            def while_out(lg):                                     # everything is closed while the adjustment's order is out
                t = threading.Thread(target=close)
                t.start(), t.join(10)
                return real(lg)
            f.ic._place_and_confirm = while_out
            buy(f, None if end == "full" else 65)
            f.ic._place_and_confirm = real
            k.cancel_ok = True
            later(f)
            want = Q if end == "full" else 65
            check(f"TC-ADJP-0061 {how} while the adjustment's order is out (it then {end}): what it bought is sold at once, nothing stays open",
                  not any(k.net.values()) and out(f, X) == [("BUY", X, Q), ("SELL", X, want)] and not k.active_gtts() and f.ic.current_group().state == G_CLOSED, (k.net, out(f, X)))

    for what in ("is read", "cannot be read"):
        f = begin()
        chain = f.ic._chain_provider

        def closing(f=f):                                          # everything is closed while the option prices are fetched
            t = threading.Thread(target=lambda: f.ic.force_square_off_all("MANUAL"))
            t.start(), t.join(10)
            if what == "cannot be read":
                raise RuntimeError("timed out")
            return chain()
        f.ic._chain_provider = closing
        later(f)
        f.ic._chain_provider = chain
        later(f, 61), later(f)
        check(f"TC-ADJP-0079 closed by hand while the prices for the adjustment are fetched (the list {what}): nothing is bought any more", not [o for o in out(f) if o[0] == "BUY" and o[1] == X]
              and not f.ic._pending_adjust and f.ic.current_group().state == G_CLOSED and "L1A" not in f.ic._rt, (out(f), f.ic._pending_adjust))

    f = unsure(); k = f.kite
    k.cancel_gtt_verified = lambda gid, retries=4: False           # L2's stop order cannot be taken off: KILL stops before it sells anything
    r = quiet(f.ic.kill_all)
    ends(f, 65)
    later(f)
    check("TC-ADJP-0062 KILL stops because a stop order cannot be taken off, the user is to press it again: when the order ends, the condor is not closed by itself",
          r["ok"] is False and leg(f, "L2").state == L_OPEN and adj(f).state == L_OPEN and k.net[P] == -Q and not f.ic._pending_adjust, (r, k.net))

    for how in ("square off", "KILL"):
        f = unsure(); k = f.kite
        k.clock.t += 6
        t0, at, real = k.clock.t, [], k._new_order
        k._new_order = lambda s, txn, *a, **kw: (at.append((s, txn, round(k.clock.t - t0, 1))), real(s, txn, *a, **kw))[1]
        quiet(f.ic.force_square_off_all, "MANUAL") if how == "square off" else quiet(f.ic.kill_all)
        check(f"TC-ADJP-0063 {how} while the order hangs: the sold option is bought back at once, it does not wait for that order", at and at[0][:2] == (P, "BUY") and at[0][2] < 1, at)


def t_review_hand():
    for tail in ("ends", "hangs on", "hangs until 15:55"):
        f = unsure(0); k = f.kite
        read = k.get_order_fill                                    # for a while the order cannot be read; in that time 65 are filled, and the user sells them
        k.get_order_fill = lambda oid: {"status": None, "avg_price": 0.0, "filled_qty": 0, "found": False}
        later(f)
        fills(f, 65)
        k.hand(X, "SELL", 65)
        later(f)
        k.get_order_fill = read
        if tail == "ends":
            ends(f, 65)
        elif tail == "hangs until 15:55":
            f.now = f.now.replace(hour=15, minute=56)
        k.net[X] = 0
        later(f), later(f)
        check(f"TC-ADJP-0064 the user has sold the 65 in Kite before the app knew of them (the order {tail}): no stop order is placed, no leg, and the user is told",
              not stops(f) and not parts(f) and codes(f).count("IC_ADJ_BY_HAND") == 1 and not f.rows, (stops(f), parts(f), codes(f)))

    for then in ("the stop fires", "15:20"):
        f = unsure(0); k = f.kite
        fills(f, 130)
        k.set_px(X, 70.0)
        k.hand(X, "SELL", 65)
        ends(f, 130)
        k.net[X] = 65
        later(f)
        check("TC-ADJP-0065 ...or 65 of 130: a leg of the other 65 with its stop order", parts(f) == {"L1A": 65} and [x[:2] for x in stops(f)] == [("SELL", 65)]
              and codes(f).count("IC_ADJ_BY_HAND") == 1 and k.net[X] == 65, (parts(f), stops(f), k.net))
        if then == "the stop fires":
            k.unnamed = 2                                          # its order is not named at once
            k.set_px(X, 41.9)
            for _ in range(3):
                quiet(f.ic_sweep)
        else:
            f.ic.executor.get_gtt_status, keep = (lambda gid: None), f.ic.executor.get_gtt_status
            k.set_px(X, 55.0)
            quiet(f.ic.force_square_off_all, "EOD")
        px = adj(f).exit_price
        check(f"TC-ADJP-0085 ...and then {then}: the sale by hand at 70 is not taken for the sale of the other 65", adj(f).state == L_CLOSED and px and px < 60 and k.net[X] == 0, (adj(f), k.net))

    f = unsure(); k = f.kite
    k.behind = {X: 0}                                              # the positions do not show the purchase yet, and nobody has sold
    k.cancel_ok = True
    later(f)
    check("TC-ADJP-0066 the positions lag behind the purchase: no sale explains that, so the leg is taken over with its stop order", adj(f) is not None and adj(f).qty == 65
          and stops(f) == [("SELL", 65, 42.0)], (adj(f), stops(f)))


def t_review_restart():
    for at in ("_protect_adjust_long", "_insert_row", "_say_adjust"):
        f = unsure(0); k = f.kite
        ends(f, 65)

        def dies(*a, **kw):
            raise KeyboardInterrupt                                # the app is ended here
        setattr(f.ic, at, dies)
        try:
            later(f)
        except KeyboardInterrupt:
            pass
        sent = len(k.active_gtts())
        SS.restart(f)
        later(f), later(f)
        a = adj(f)
        check(f"TC-ADJP-0067 the app is ended while it takes the 65 over (before {at}): after the start there is one leg and never a second stop order", a is not None and a.qty == 65
              and len(parts(f)) == 1 and len(stops(f)) <= 1 and len(k.active_gtts()) == sent and "L1" not in f.ic._adj_open and not a.carried, (a, stops(f), sent))
        quiet(f.ic.force_square_off_all, "EOD")
        check(f"TC-ADJP-0068 ...({at}) and they are sold once", k.net[X] == 0 and out(f, X) == [("BUY", X, Q), ("SELL", X, 65)], out(f, X))

    f = unsure()
    SS.restart(f)
    f.kite.cancel_ok = True
    later(f)
    check("TC-ADJP-0069 the app is started again while the order hangs: the leg is one of today, not one held overnight", adj(f) is not None and not adj(f).carried, adj(f))

    from app.engine.ic import ic_engine as ICE
    for days in (0, 1):
        f = unsure()
        quiet(f.ic.force_square_off_all, "MANUAL")
        said = []
        e = object.__new__(ICE.ICEngine)
        e.sid, e.gm = "IC_V2", SS.manager(f)
        keep = ICE.record_alert, ICE.now_ist
        ICE.record_alert, ICE.now_ist = (lambda code, *a, **kw: said.append(code)), (lambda: f.now + timedelta(days=days))
        try:
            quiet(e._restore_session_if_any)
        finally:
            ICE.record_alert, ICE.now_ist = keep
        check(f"TC-ADJP-0070 the condor was closed while the order hung, and the app is started again {'the next day' if days else 'that day'}: no word of an open position that it "
              "would close", said == [] and bool(e.gm._adj_open), said)


def t_review_orders():
    f = begin(); k = f.kite
    read = k.get_order_fill
    k.get_order_fill = lambda oid: dict(read(oid), avg_price=0.0 if read(oid)["status"] != "COMPLETE" else read(oid)["avg_price"])
    buy(f)
    check("TC-ADJP-0071 Zerodha names the 65 units and no price: they are a leg all the same, at the price they were picked at", adj(f) is not None and adj(f).qty == 65
          and adj(f).entry_price > 0 and len(stops(f)) == 1, (adj(f), codes(f)))

    f = begin(freeze=130); k = f.kite
    real, n = k._new_order, [0]

    def dearer(s, *a, **kw):
        n[0] += s == X
        if s == X and n[0] == 2:
            k.set_px(X, 63.0)
            k.partial_once[X] = 65
        return real(s, *a, **dict(kw))
    k._new_order = dearer
    f.ic._place_wing_buy                                           # (two orders: 130 at 60, 65 at 63)
    buy(f, None)
    a = adj(f)
    check("TC-ADJP-0072 two orders at two prices: the leg's price is the average by units, and the stop goes from there", a is not None and a.qty == Q
          and abs(a.entry_price - 61.0) < 0.01 and abs(a.sl - 42.7) < 0.06, (a, k.orders[-2:]))

    f = unsure(); k = f.kite
    for _ in range(40):
        later(f)                                                   # four minutes: longer than a claim lasts
    held = BT.LEDGER.holders(X, me="VET_V1") or {}
    check("TC-ADJP-0073 the order hangs for four minutes: the option still counts as the condor's for the others", "IC_V2" in held, held)
    for _ in range(12):
        later(f)
    check("TC-ADJP-0074 ...and after five minutes the user is told once more", codes(f).count("IC_ADJ_OPEN") == 2, codes(f))

    f = begin(freeze=130); k = f.kite                              # 130 are filled, the order for 65 more hangs until the evening
    k.cancel_ok = False
    real2, m = k._new_order, [0]

    def hangs(s, txn, qty, px, **kw):
        m[0] += s == X
        return real2(s, txn, qty, px, **dict(kw, match=False)) if s == X and m[0] == 2 else real2(s, txn, qty, px, **kw)
    k._new_order = hangs
    tick, k.tick = k.tick, lambda: None if m[0] >= 2 else tick()
    buy(f, None)
    f.now = f.now.replace(hour=15, minute=56)
    later(f)
    k.tick = tick
    check("TC-ADJP-0075 130 are bought for certain, the order for 65 more has no end until 15:55: the 130 are a leg with their stop order", adj(f) is not None and adj(f).qty == 130
          and [s[:2] for s in stops(f)] == [("SELL", 130)] and codes(f).count("IC_ADJ_UNKNOWN") == 1, (adj(f), stops(f), codes(f)))

    f = unsure(0); k = f.kite                                      # its contract ends today, and the order is over only after that
    f.ic._adj_open["L1"]["leg"].expiry = f.now.strftime("%Y-%m-%d")
    f.now = f.now.replace(hour=15, minute=31)
    ends(f, 65)
    later(f), later(f)
    check("TC-ADJP-0076 the option stopped trading at 15:30 and only then the order is over: no leg that nobody could sell, the user is told once", adj(f) is None and not stops(f)
          and codes(f).count("IC_ADJ_EXPIRED") == 1 and not f.ic._adj_open, (adj(f), codes(f)))

    f = unsure(0)
    f.ic._adj_open["L1"]["entry_ts"] -= 1800                       # the order hung for half an hour
    ends(f, 65)
    later(f)
    check("TC-ADJP-0077 the trade book has the time at which they were bought, not the one at which the app knew", f.rows and f.rows[0].get("entry_time") == f.ic._rt["L1A"]["entry_ts"]
          and time.time() - f.rows[0]["entry_time"] > 1700, f.rows)



# ── found by the second review (TC-ADJP-0080…) ──────────────────────────────
def t_second_review():
    for late in (False, True):                                     # the app is ended while the adjustment's order is out
        f = begin(); k = f.kite
        keep = ICM.confirm_wing
        ICM.confirm_wing = lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt())
        if late:                                                   # …before its number could be noted
            f.ic._persist_session, save = (lambda: None if f.ic._rt.get("L1A", {}).get("order_ids") else save()), f.ic._persist_session
        try:
            quiet(f.ic.process_due, f.t)
        except KeyboardInterrupt:
            pass
        ICM.confirm_wing = keep
        BT.LEDGER.release("IC_V2"), BT.LEDGER.unclaim("IC_V2")
        SS.restart(f)
        later(f), later(f)
        check(f"TC-ADJP-0080 the app is ended while the adjustment's order is out{', before its number is noted' if late else ''}, and started again: it is not bought a second time, "
              "and what was bought is a leg with its stop order", out(f, X) == [("BUY", X, Q)] and k.net[X] == Q and parts(f) == {"L1A": Q} and [x[:2] for x in stops(f)] == [("SELL", Q)],
              (out(f, X), parts(f), stops(f), codes(f)))

    f = begin(); k = f.kite                                        # ended after the note and before the order
    real = f.ic._place_and_confirm
    f.ic._place_and_confirm = lambda lg: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        quiet(f.ic.process_due, f.t)
    except KeyboardInterrupt:
        pass
    BT.LEDGER.release("IC_V2"), BT.LEDGER.unclaim("IC_V2")
    SS.restart(f)
    later(f), later(f)
    check("TC-ADJP-0081 ...ended just before the order: nothing is bought, the user is told that it was dropped, and nothing waits for it", not out(f, X) and not parts(f)
          and codes(f).count("IC_ADJ_DROPPED") == 1 and not f.ic._adj_open, (out(f, X), codes(f)))

    for who in ("sold leg", "adjustment"):                         # close by hand and KILL at the same moment
        f = buy(begin(), None); k = f.kite
        lid = "L2" if who == "sold leg" else "L1A"
        ex, off, inside, go = f.ic.executor, f.ic.executor.cancel_gtt_verified, threading.Event(), threading.Event()

        class Slow:
            def __getattr__(self, n):
                return wait if n == "cancel_gtt_verified" else getattr(ex, n)

        def wait(gid, *a, **kw):
            r = off(gid, *a, **kw)
            if threading.current_thread() is first and str(gid) in f.ic._rt[lid]["gtt_ids"]:
                inside.set(), go.wait(5)
            return r
        f.ic.executor = Slow()
        first = threading.Thread(target=lambda: f.ic.force_square_off_all("MANUAL"))
        first.start(), inside.wait(5)
        kill = threading.Thread(target=f.ic.kill_all)
        kill.start(), kill.join(1), go.set(), first.join(10), kill.join(10)
        f.ic.executor = ex
        for _ in range(3):
            later(f, 21)
        check(f"TC-ADJP-0082 closed by hand, and KILL is pressed in the moment in which the stop order of the {who} is taken off: everything is closed in the end", not any(k.net.values())
              and f.ic.current_group().state == G_CLOSED and not k.active_gtts(), (k.net, [(i, x.state, f.ic._rt[i].get("_exiting")) for i, x in f.ic.current_group().legs.items()]))

    for how in ("square off", "KILL"):
        f = buy(begin("IC_V4"), None); k = f.kite                  # Icefield: both sides stopped, all else sold, the second condor is due later
        f.ic._pending_adjust.clear()
        quiet(f.ic.force_square_off_all, "SL")
        f.ic._second = {"due": f.t + 1800}
        r = quiet(f.ic.force_square_off_all, "MANUAL") if how == "square off" else quiet(f.ic.kill_all)
        check(f"TC-ADJP-0083 Icefield, the condor is closed and its second one is still to come: {how} takes that off too", f.ic._second is None and not f.ic.second_pending(), (r, f.ic._second))

    for how in ("square off", "KILL"):
        for state in ("fully filled", "followed"):
            f = begin() if state == "fully filled" else unsure(0); k = f.kite
            if state == "followed":
                ends(f, 65)
            real, at, inside = f.ic._protect_adjust_long, [], threading.Event()
            f.ic._protect_adjust_long = lambda lg: (inside.set(), time.sleep(1.5), real(lg))[2]
            new = k._new_order
            engine = threading.Thread(target=lambda: f.ic.process_due(f.t + 6))
            engine.start(), inside.wait(5)
            t0 = time.time()
            k._new_order = lambda sy, txn, *a, **kw: (at.append((sy, txn, round(time.time() - t0, 2))), new(sy, txn, *a, **kw))[1]
            quiet(f.ic.force_square_off_all, "MANUAL") if how == "square off" else quiet(f.ic.kill_all)
            engine.join(20)
            check(f"TC-ADJP-0084 {how} while Zerodha takes long to accept the stop order of the adjustment ({state}): the sold option is bought back at once, and the adjustment is sold "
                  "after it has its stop order", at[0][:2] == (P, "BUY") and at[0][2] < 1 and not any(k.net.values()) and not k.active_gtts() and len(f.rows) == 1, (at, k.net, k.active_gtts()))

    f = unsure(0); k = f.kite                                      # the other side is being stopped in the second in which everything is closed
    sold, arm = f.ic._close_leg, f.ic._schedule_adjust
    f.ic._close_leg = lambda lid, **kw: (arm("L2", f.t) if lid == "L3" else None, sold(lid, **kw))[1]
    quiet(f.ic.force_square_off_all, "MANUAL")
    f.ic._close_leg = sold
    later(f, 70), later(f)
    check("TC-ADJP-0086 closed by hand in the second in which the other side's stop is booked: its adjustment is not bought any more", not [o for o in out(f) if o[0] == "BUY" and o[1] not in (X, P)]
          and not f.ic._pending_adjust, (out(f), f.ic._pending_adjust))

    f = begin(freeze=130)
    real, n = f.ic._place_wing_buy, [0]

    def lost(sy, *a, **kw):                                        # (what the order layer answers then)
        n[0] += sy == X
        if sy == X and n[0] == 2:
            e = RuntimeError("timed out")
            e.unanswered, e.unclear = object(), True
            raise e
        return real(sy, *a, **kw)
    f.ic._place_wing_buy = lost
    f.alerts = []
    buy(f, None)
    words = [m for c, m in f.alerts if c == "IC_ADJ_PART"]
    check("TC-ADJP-0087 two orders, and the second has no answer: the message does not say that the rest was not bought, for nobody knows", len(words) == 1 and "nobody can say yet" in words[0]
          and "was not filled" not in words[0], words)

    for how in ("KILL", "15:28 on the expiry day"):
        f = two_orders(begin(freeze=130)); k = f.kite
        before = (parts(f), [x[:2] for x in stops(f)])
        if how == "KILL":
            r = quiet(f.ic.kill_all)
        else:
            day = "2026-11-17"
            for x in f.ic.current_group().legs.values():
                x.entry_date = day
            f.now = datetime(2026, 11, 17, 15, 28, 5, tzinfo=f.now.tzinfo)
            f.ic._adj_open["L1"]["day"] = day
            r = quiet(f.ic.expiry_square_off, day)
        check(f"TC-ADJP-0088 130 are bought for certain, the order for 65 more hangs: the 130 have a stop order at once, and {how} sells them without waiting for the other order",
              before == ({"L1A": 130}, [("SELL", 130)]) and not any(k.net.values()) and not k.active_gtts(), (before, k.net))
        if how == "KILL":
            from app.execution import kill_switch as KS
            from app.engine.ic import ic_runtime as RT
            keep, RT.get_ic_manager = RT.get_ic_manager, lambda sid: f.ic
            rows, KS._open_trades_rows = KS._open_trades_rows, lambda sid: 0
            n, can = KS._v_ic("IC_V2")(), KS._ic_live_group_open("IC_V2")
            RT.get_ic_manager, KS._open_trades_rows = keep, rows
            check("TC-ADJP-0089 ...KILL does not call the strategy flat while that order has no end, and can be pressed again", r["ok"] is False and r["remaining"] == 1 and n == 1 and can, (r, n, can))

    f = unsure(0); k = f.kite                                      # more is filled, and the app is ended before the order is over
    fills(f, 130)
    later(f)
    saved = ic_carry_store.load_session("IC_V2")
    check("TC-ADJP-0090 what the app learns of a hanging order is saved at once", '"L1A"' in json.dumps(saved) and [v[0] for v in saved["adj_open"]["L1"]["taken"].values()] == [130], saved)

    f = unsure(0)                                                  # expiry day, nothing known to be bought, and no end
    f.ic._adj_open["L1"]["leg"].expiry, f.now = f.now.strftime("%Y-%m-%d"), f.now.replace(hour=15, minute=56)
    later(f)
    check("TC-ADJP-0091 nothing is known to be bought and the order never ends: the user is not told that something was bought", "IC_ADJ_EXPIRED" not in codes(f) and codes(f).count("IC_ADJ_UNKNOWN") == 1,
          codes(f))
    f = unsure(0)
    quiet(f.ic.force_square_off_all, "MANUAL")
    f.alerts = []
    later(f, 301)
    said = [m for c, m in f.alerts if c == "IC_ADJ_OPEN"]
    check("TC-ADJP-0092 after a close the reminder says that what was bought is sold, not that it gets a stop order", len(said) == 1 and "sells what it has bought" in said[0] and "stop order" not in said[0], said)

    from app.db import trades_repo as TR
    got = {}
    keep, TR._shadow = TR._shadow, type("S", (), {"mirror_open": staticmethod(lambda **kw: got.update(kw))})
    conn, TR.get_conn = TR.get_conn, lambda: type("C", (), {"execute": lambda *a: None, "commit": lambda *a: None, "rollback": lambda *a: None, "close": lambda *a: None})()
    try:
        TR.insert_trade(trade_id="t", strategy_id="IC_V2", slot="s", symbol=X, token=1, entry_price=60.0, qty=65, buy_order_id="o", sl_price=1.0, tp_price=2.0, tp_mode="GTT", entry_time=1234)
    finally:
        TR._shadow, TR.get_conn = keep, conn
    check("TC-ADJP-0093 the paper copy of such a trade has the same time as the real one", got.get("candle_ts") == 1234, got)



# ── found by the third review (TC-ADJP-0100…) ───────────────────────────────
def icefield():
    """Icefield with its second condor on; the adjustments are off the list."""
    f = begin("IC_V4")
    f.ic._pending_adjust.clear()
    cfg = ICM.load_strategy_config
    ICM.load_strategy_config = lambda s: dict(cfg(s), second_condor={"enabled": True, "delay_min": 30, "cutoff": "23:59"})
    return f


def press(f, how):
    return f.ic.force_square_off_all("MANUAL") if how == "square off" else f.ic.kill_all()


def aside(f, how, wait=20):
    t = threading.Thread(target=press, args=(f, how))
    t.start(), t.join(wait)
    return t


def lowest(f):
    """After each order from here on: is a sold option without its wing?"""
    k, bare, new = f.kite, [], f.kite._new_order

    def rec(*a, **kw):
        r = new(*a, **kw)
        for t in ("CE", "PE"):
            if sum(q for s, q in k.net.items() if s.endswith(t)) < 0:
                bare.append({s: q for s, q in k.net.items() if q})
        return r
    k._new_order = rec
    return bare


def t_third_review():
    for named in (True, False):                                    # the stop order of the first part has fired, and its own sale is no sale by hand
        for also in (False, True):
            f = unsure(); k = f.kite
            ends(f, Q)
            if also:
                k.hand(X, "SELL", 65)                              # (the user has sold 65 as well)
            k.unnamed = 0 if named else 1
            k.set_px(X, 41.9)
            later(f)                                               # the engine looks before the stop monitor does
            for _ in range(3):
                quiet(f.ic_sweep)
                later(f)
            left = Q - 65 - (65 if also else 0)
            quiet(f.ic.force_square_off_all, "MANUAL")
            check(f"TC-ADJP-0100 65 are a leg and its stop order has fired{'' if named else ' (Zerodha does not name its sale yet)'}, the other 130 turn out to be bought"
                  f"{', and the user has sold 65 in Kite' if also else ''}: nothing is left in the account, nothing is sold short, and a sale by hand is only told when there was one",
                  not any(k.net.values()) and codes(f).count("IC_ADJ_BY_HAND") == int(also) and f.ic.current_group().state == G_CLOSED, (left, k.net, parts(f), codes(f)))

    for how in ("square off", "KILL"):                             # the app is ended in the middle of a close
        for n in (1, 2):
            f = buy(begin(), None); k = f.kite
            real, c = f.ic._flatten_live, [0]

            def dies(lg, **kw):
                c[0] += 1
                if c[0] == n:
                    raise KeyboardInterrupt
                return real(lg, **kw)
            f.ic._flatten_live = dies
            try:
                quiet(press, f, how)
            except KeyboardInterrupt:
                pass
            saved = ic_carry_store.load_session("IC_V2")
            check(f"TC-ADJP-0102 ...its file says why everything was closed ({how}, leg {n})", saved.get("closing_reason") == "MANUAL", saved.get("closing_reason"))
            if n == 2:
                saved.pop("closing_reason", None)                  # (a file without the reason goes on too)
                ic_carry_store.save_session("IC_V2", saved)
            SS.restart(f)
            for _ in range(4):
                later(f, 30)
            check(f"TC-ADJP-0101 the app is ended in the middle of {how} (at leg {n}) and started again: the close goes on by itself", not any(k.net.values())
                  and f.ic.current_group().state == G_CLOSED and not k.active_gtts(), (k.net, f.ic.current_group().state, k.active_gtts()))

    f = begin(); k = f.kite                                        # two starts before the list of orders can be read
    keep = ICM.confirm_wing
    ICM.confirm_wing = lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt())
    f.ic._persist_session, save = (lambda: None if f.ic._rt.get("L1A", {}).get("order_ids") else save()), f.ic._persist_session
    try:
        quiet(f.ic.process_due, f.t)
    except KeyboardInterrupt:
        pass
    ICM.confirm_wing = keep
    BT.LEDGER.release("IC_V2"), BT.LEDGER.unclaim("IC_V2")
    SS.restart(f)
    f.ic._persist_session()
    SS.restart(f)
    later(f), later(f)
    check("TC-ADJP-0103 ...and ended once more before it has asked for it: what was bought is still a leg with its stop order", parts(f) == {"L1A": Q} and [x[:2] for x in stops(f)] == [("SELL", Q)]
          and out(f, X) == [("BUY", X, Q)], (parts(f), stops(f), codes(f)))

    f = unsure(0); k = f.kite                                      # expiry day: the other side is stopped at 15:27, one buy still hangs
    day = "2026-11-17"
    for a in list(f.ic.current_group().legs.values()) + [f.ic._adj_open["L1"]["leg"]]:
        a.entry_date = day
    f.ic._adj_open["L1"]["day"] = day
    f.now = datetime(2026, 11, 17, 15, 27, 10, tzinfo=f.now.tzinfo)
    k.set_px(P, 98.0), quiet(f.ic_sweep)
    f.now = f.now.replace(minute=28, second=2)
    quiet(f.ic.expiry_square_off, day)
    n = len(k.orders)
    f.now = f.now.replace(second=20)
    later(f, 70)
    check("TC-ADJP-0104 15:28 on the expiry day while a buy hangs and the other side was stopped a minute ago: its adjustment is not bought any more",
          not [o for o in k.orders[n:] if o["transaction_type"] == "BUY"], [(o["transaction_type"], o["tradingsymbol"]) for o in k.orders[n:]])
    ends(f, 65)
    later(f)
    check("TC-ADJP-0105 ...and what the hanging order has bought is sold at the look at which it is known", not any(k.net.values()) and not k.active_gtts(), (k.net, k.active_gtts()))

    f = unsure(0); k = f.kite                                      # Telegram is slow
    quiet(f.ic.force_square_off_all, "MANUAL")
    ends(f, 65)
    order, say = [], ICM.notify_trade_entry
    ICM.notify_trade_entry = lambda d: order.append(("message", k.net[X]))
    later(f)
    ICM.notify_trade_entry = say
    check("TC-ADJP-0106 after a close, what fills late is sold before the message about its purchase goes out", order == [("message", 0)] and k.net[X] == 0, order)

    f = SS.A.fleet(SS.Kite(SS.F.prices())); f.n0, k = 0, f.kite
    f.alerts = []
    real = f.ic._place_and_confirm

    def hooked(lg):
        if lg.leg_id == "L2":
            aside(f, "square off", 10)
            k.reject[P] = "Insufficient funds"
        return real(lg)
    f.ic._place_and_confirm = hooked
    quiet(f.ic_enter)
    check("TC-ADJP-0107 square off while the condor is being entered, and that entry fails: no file with its legs is left for the next start", ic_carry_store.load_session("IC_V2") is None
          and not any(k.net.values()), (k.net, ic_carry_store.load_session("IC_V2")))

    for how in ("square off", "KILL"):                             # Icefield's second condor, and everything is closed meanwhile
        for leg4 in ("L3N", "L4N", "L1N", "L2N"):
            f = icefield(); k = f.kite
            k.set_px(P, 140.0), quiet(f.ic_sweep)
            k.set_px(S, 90.0), k.set_px(P, 60.0)
            due, real = int(f.ic._second["due"]), f.ic._place_and_confirm

            def during(lg):
                if lg.leg_id != leg4:
                    return real(lg)
                f.ic._place_and_confirm = real
                aside(f, how)
                return real(lg)                                    # (this order was on its way already)
            f.ic._place_and_confirm = during
            bare = lowest(f)
            quiet(f.ic.process_due, due)
            check(f"TC-ADJP-0108 {how} while the second condor's {leg4} is being ordered: no option is sold without its wing at any moment, and everything that was opened is closed again",
                  not bare and not any(k.net.values()) and not k.active_gtts() and f.ic.current_group().state == G_CLOSED, (bare, k.net, f.ic.current_group().state, codes(f)))

        for where in ("og_entry_skip", "_margin_ok"):
            f = icefield(); k = f.kite
            k.set_px(P, 140.0), quiet(f.ic_sweep)
            k.set_px(S, 90.0), k.set_px(P, 60.0)
            due, real2, n = int(f.ic._second["due"]), getattr(f.ic, where), len(k.orders)
            setattr(f.ic, where, lambda *a, **kw: (aside(f, how), real2(*a, **kw))[1])
            quiet(f.ic.process_due, due)
            check(f"TC-ADJP-0109 {how} while the second condor waits for Zerodha's answer ({where}): it is not opened, and does not come up again", not any(k.net.values())
                  and f.ic._second is None and not [o for o in k.orders[n:] if o["transaction_type"] == "SELL" and o["tradingsymbol"] in (S, P)], (k.net, f.ic._second))

        f = icefield(); k = f.kite                                 # the message about the last stop takes long, and the user closes meanwhile
        k.set_px(P, 140.0)
        say, inside, go = ICM.notify_sl_exit, threading.Event(), threading.Event()
        ICM.notify_sl_exit = lambda d: (inside.set(), go.wait(20))
        mon = threading.Thread(target=f.icmon._sweep)
        mon.start(), inside.wait(5)
        quiet(press, f, how)
        go.set(), mon.join(10)
        ICM.notify_sl_exit = say
        check(f"TC-ADJP-0110 {how} while the message about the second stop is being sent: no second condor and no adjustment is put on the list afterwards", f.ic._second is None
              and not f.ic._pending_adjust and not any(k.net.values()), (f.ic._second, f.ic._pending_adjust, k.net))

    from app.trading import paper_lots as PL
    from app.trust import trust_core as TC
    role = [TC.leg_role({"strategy": "IC_V2", "leg": x, "direction": "LONG"}) for x in ("L1A", "L1AA", "L2AAA", "L3")]
    check("TC-ADJP-0111 the report LIVE against backtest knows a later part as an adjustment too", role == ["ADJ", "ADJ", "ADJ", "WING"], role)
    cfg = {"adjust": {"L1": {"lots": 3}}, "paper_lots": {"adjust/L1/lots": 10}}
    got = [PL.resolve_twin_lots("IC_V2", n, trade_class=x, cfg=cfg) for n, x in ((3, "L1A"), (1, "L1A"), (2, "L1AA"))]
    check("TC-ADJP-0112 the paper copies of two parts have the paper lots together", got[0][0] == 10 and got[1][0] + got[2][0] == 10 and {g[1] for g in got} == {"adjust.L1.lots"}, got)


def second_due(f):
    """Both sides were stopped; the adjustment of the first one still rides; the second condor is due. Returns when."""
    k, cfg = f.kite, ICM.load_strategy_config
    ICM.load_strategy_config = lambda s: dict(cfg(s), second_condor={"enabled": True, "delay_min": 30, "cutoff": "23:59"})
    quiet(f.ic.process_due, f.t)
    k.set_px(P, 98.0), quiet(f.ic_sweep)
    f.ic._pending_adjust.clear(), f.ic._pending_mtc.clear()
    f.now = f.now.replace(hour=11, minute=0)
    quiet(f.ic.process_due, f.t + 5)
    k.set_px(S, 90.0), k.set_px(P, 60.0)
    return int(f.ic._second["due"])


def blind(f):
    """Zerodha's list of stop orders cannot be read; the manager's clock goes with the test's. Returns what makes it readable again."""
    k, t0, base, read, one = f.kite, f.t, time.time(), f.kite.get_gtts_or_none, f.kite.get_gtt_status
    f.ic._clock = lambda: base + (f.t - t0)
    k.get_gtts_or_none, k.get_gtt_status = (lambda: None), (lambda g: None)

    def again():
        k.get_gtts_or_none, k.get_gtt_status = read, one
    return again


def remind(f):
    """The five-minute reminder while units are bought and not taken over."""
    g = unsure(); k = g.kite
    ends(g, Q, "COMPLETE"), k.hand(X, "SELL", 130)
    blind(g)
    for _ in range(70):
        later(g)
    last = [m for c, m in g.alerts if c == "IC_ADJ_OPEN"][-1]
    return "130" in last and "no stop order" in last and "neither filled nor cancelled" not in last


def after(f, n=4):
    f.t = max(f.t, int(time.time()) + 1900)
    for _ in range(n):
        later(f, 21), quiet(f.ic_sweep)


def t_fourth_review():
    for how in ("square off", "KILL"):
        f = begin("IC_V4"); k = f.kite                             # two threads, one leg
        due = second_due(f)
        place, flat, wing, ts = f.ic._place_and_confirm, f.ic._flatten_live, threading.Event(), []
        main = threading.current_thread()
        bare, n = lowest(f), len(k.orders)
        rec = k._new_order

        def slow(s, txn, *a, **kw):
            if threading.current_thread() is main and txn == "SELL" and s == SS.W:
                wing.set(), time.sleep(0.15)                       # (on its way to Zerodha)
            return rec(s, txn, *a, **kw)

        def pl(lg):
            if lg.leg_id == "L1N":
                ts.append(threading.Thread(target=press, args=(f, how)))
                ts[0].start(), time.sleep(0.3)
            return place(lg)

        def fl(lg, **kw):
            r = flat(lg, **kw)
            if threading.current_thread() is not main and lg.leg_id == "L1A":
                wing.wait(3)
            return r
        k._new_order, f.ic._place_and_confirm, f.ic._flatten_live = slow, pl, fl
        quiet(f.ic.process_due, due)
        [t.join(20) for t in ts]
        after(f)
        sold = [o["transaction_type"] for o in k.orders[n:] if o["tradingsymbol"] == S]
        check(f"TC-ADJP-0113 {how} while the second condor's first option is being sold, and the close is still busy with the adjustment: each leg is closed once, by one of the two, and nothing is left",
              not any(k.net.values()) and not bare and sold == ["SELL", "BUY"] and f.ic.current_group().state == G_CLOSED and not k.active_gtts(), (k.net, bare, sold, f.ic.current_group().state))

        f = begin("IC_V4"); k = f.kite                             # Zerodha refuses to buy it back, twice
        due = second_due(f)
        bare, no, real, rec = lowest(f), [0], f.ic._place_and_confirm, k._new_order

        def refuses(s, txn, *a, **kw):
            if s == S and txn == "BUY" and no[0] < 2:
                no[0] += 1
                raise RuntimeError("Too many requests")
            return rec(s, txn, *a, **kw)
        k._new_order = refuses

        def during(lg):
            if lg.leg_id == "L1N":
                f.ic._place_and_confirm = real
                aside(f, how)
            return real(lg)
        f.ic._place_and_confirm = during
        quiet(f.ic.process_due, due)
        after(f)
        check(f"TC-ADJP-0114 {how} in that moment, and Zerodha refuses twice to buy the option back: its wing is kept, and the app goes on until it is bought back", no[0] == 2 and not bare
              and not any(k.net.values()) and f.ic.current_group().state == G_CLOSED, (no, bare, k.net, f.ic.current_group().state))

        f = begin("IC_V4"); k = f.kite                             # the trade book
        due = second_due(f)
        f.rows.clear(), f.closed.clear()
        real = f.ic._place_and_confirm

        def last(lg):
            if lg.leg_id == "L2N":
                f.ic._place_and_confirm = real
                aside(f, how)
            return real(lg)
        f.ic._place_and_confirm = last
        quiet(f.ic.process_due, due)
        after(f)
        done = {x["trade_id"] for x in f.closed}
        check(f"TC-ADJP-0115 {how} while the second condor's last option is being sold: every leg has its row in the trade book, and every row is closed",
              sorted(r["slot"] for r in f.rows) == [f"IC_V4_L{i}N" for i in (1, 2, 3, 4)] and all(r["trade_id"] in done for r in f.rows), [(r["slot"], r["trade_id"] in done) for r in f.rows])

        for where in ("_anchor_on_fill", "_protect_short", "_insert_row"):      # its orders are in; now come the stop orders and the rows
            f = begin("IC_V4"); k = f.kite
            due = second_due(f)
            f.rows.clear(), f.closed.clear()
            bare, step = lowest(f), getattr(f.ic, where)

            def presses(lg, *a, _s=step, _w=where, _f=f, **kw):
                if lg.leg_id == "L1N":
                    setattr(_f.ic, _w, _s)
                    aside(_f, how)
                return _s(lg, *a, **kw)
            setattr(f.ic, where, presses)
            quiet(f.ic.process_due, due)                           # (no later look: it is closed by the same one)
            done = {x["trade_id"] for x in f.closed}
            check(f"TC-ADJP-0125 {how} after the second condor's last order, while it gets its stop orders and rows ({where}): everything is closed, no stop order is left, and every row is closed",
                  not any(k.net.values()) and not bare and not k.active_gtts() and f.ic.current_group().state == G_CLOSED and len(f.rows) == 4 and all(r["trade_id"] in done for r in f.rows),
                  (bare, k.net, k.active_gtts(), f.ic.current_group().state, [(r["slot"], r["trade_id"] in done) for r in f.rows]))

        f = begin("IC_V4"); k = f.kite                             # the last order is refused while the close buys the first option back
        due = second_due(f)
        main, inside, ts, real, rec, n = threading.current_thread(), threading.Event(), [], f.ic._place_and_confirm, k._new_order, len(k.orders)

        def new(s, txn, *a, **kw):
            if s == S and txn == "BUY":
                if threading.current_thread() is not main:
                    inside.set()
                time.sleep(0.25)
            return rec(s, txn, *a, **kw)

        def refused(lg):
            if lg.leg_id != "L2N":
                return real(lg)
            ts.append(threading.Thread(target=press, args=(f, how)))
            ts[0].start(), inside.wait(5)
            return False
        k._new_order, f.ic._place_and_confirm = new, refused
        quiet(f.ic.process_due, due)
        [t.join(20) for t in ts]
        after(f)
        sold = [o["transaction_type"] for o in k.orders[n:] if o["tradingsymbol"] == S]
        check(f"TC-ADJP-0130 {how} buys the second condor's first option back while Zerodha refuses its last one: it is bought back once, nothing is left", sold == ["SELL", "BUY"] and not any(k.net.values())
              and f.ic.current_group().state == G_CLOSED, (sold, k.net, f.ic.current_group().state))

        f = begin("IC_V4"); k = f.kite                             # its first sale has no end, and everything is closed meanwhile
        due = second_due(f)
        ts, said, rec, tick, crit = [], [], k._new_order, k.tick, ICM.notify_critical

        def hangs(s, txn, *a, **kw):
            one = f.ic._core.legs.get("L1N")
            mine = txn == "SELL" and one is not None and s == one.symbol and not ts
            if mine:
                k.cancel_ok, k.tick = False, lambda: None
            r = rec(s, txn, *a, **(dict(kw, match=False) if mine else kw))
            if mine:
                ts.append(threading.Thread(target=press, args=(f, how)))
                ts[0].start(), time.sleep(0.3)
            return r

        def note(d):
            if "KEPT on purpose" in d["message"]:
                got = []
                t = threading.Thread(target=lambda: got.append(f.ic._mutex.acquire(timeout=0.05)) or (got[0] and f.ic._mutex.release()))
                t.start(), t.join()
                said.append(got[0])
        k._new_order, ICM.notify_critical = hangs, note
        quiet(f.ic.process_due, due)
        [t.join(40) for t in ts]
        k.tick, ICM.notify_critical = tick, crit
        check(f"TC-ADJP-0131 {how} while nobody knows whether the second condor's first option was sold: the message that its bought leg is kept comes once, and no other thread waits for it", said == [True], said)

        f = icefield(); k = f.kite                                 # a stop is booked after the close has begun, and its message takes long
        save, did, ts, inside, go, say = f.ic._persist_session, [], [], threading.Event(), threading.Event(), ICM.notify_sl_exit
        ICM.notify_sl_exit = lambda d: (inside.set(), go.wait(20))

        def persist():
            save()
            if not did and f.ic.current_group().state == "CLOSING":
                did.append(1), k.set_px(P, 140.0)
                ts.append(threading.Thread(target=lambda: f.ic.on_backstop_leg_exit(leg_id="L2", exit_price=98.0, reason="SL")))
                ts[0].start(), inside.wait(5)
        f.ic._persist_session = persist
        quiet(press, f, how)
        go.set(), [t.join(20) for t in ts]
        ICM.notify_sl_exit = say
        check(f"TC-ADJP-0116 a stop that is booked while {how} is at work: no second condor and no adjustment follows it", did and f.ic._second is None and not f.ic._pending_adjust
              and not f.ic.second_pending(), (did, f.ic._second, f.ic._pending_adjust))

    for at in (1, 3, 4):                                           # the paper book of Icefield
        f = begin("IC_V4"); k = f.kite
        due = second_due(f)
        quiet(f.ic._close_leg, "L1A", reason="TP", force=True)
        f.ic._paper, rows, shut, keep = True, [], [], (ICM.insert_paper_trade, ICM.close_paper_trade)

        def put(_at=at, _f=f, **kw):
            rows.append(kw["paper_trade_id"])
            if len(rows) == _at:
                aside(_f, "square off", 5)
        ICM.insert_paper_trade, ICM.close_paper_trade = put, lambda **kw: shut.append(kw["paper_trade_id"])
        quiet(f.ic.process_due, due)
        ICM.insert_paper_trade, ICM.close_paper_trade = keep
        check(f"TC-ADJP-0132 Icefield on PAPER, closed by hand while row {at} of the second condor is written: all four legs and rows are closed", len(rows) == 4 and sorted(shut) == sorted(rows)
              and f.ic.current_group().state == G_CLOSED, (len(rows), len(shut), f.ic.current_group().state))

    for known in (65, 0):                                          # the user's own stop order
        f = unsure(known); k = f.kite
        read = k.get_order_fill
        k.get_order_fill = lambda o: {"status": None, "avg_price": 0.0, "filled_qty": 0}
        later(f)
        ends(f, Q, "COMPLETE")
        k._gtt(X, Q - known, 55.0, "SELL", 1.05)
        k.set_px(X, 54.5)
        k.get_order_fill = read
        later(f), later(f)
        k.set_px(X, 41.9), quiet(f.ic_sweep)
        check(f"TC-ADJP-0117 {known or 'none'} known to be bought, the rest was sold by a stop order of the user's own in Kite: that is a sale by hand, and no stop order goes on it", k.net[X] == 0
              and "IC_ADJ_BY_HAND" in codes(f), (k.net, parts(f), codes(f)))

    for n, once in ((130, False), (65, False), (130, True), (65, True)):      # the positions cannot be read at that look (once: one failed call)
        f = unsure(); k = f.kite
        ends(f, Q, "COMPLETE"), k.hand(X, "SELL", n)
        real, calls = k.get_open_positions_or_none, []
        k.get_open_positions_or_none = lambda: (calls.append(1), None if len(calls) == 1 or not once else real())[1]
        later(f)
        k.get_open_positions_or_none = real
        later(f), quiet(f.ic_sweep)
        k.set_px(X, 41.9), quiet(f.ic_sweep)
        check(f"TC-ADJP-0118 the user has sold {n} in Kite, and the positions cannot be read at the first look{' (one failed call)' if once else ''}: the app looks again, and nothing is sold short", k.net[X] == 0
              and codes(f).count("IC_ADJ_BY_HAND") == 1, (k.net, parts(f), codes(f)))

    for back in (True, False):                                     # the list of stop orders cannot be read
        f = unsure(); k = f.kite
        ends(f, Q, "COMPLETE"), k.set_px(X, 41.9), k.set_px(X, 60.0)
        again = blind(f)
        later(f), later(f)
        waits = parts(f)
        if not back:
            for _ in range(12):
                later(f)
        sure = sum(stop[1] for stop in stops(f))
        again(), later(f), quiet(f.ic_sweep), later(f)
        check(f"TC-ADJP-0119 the first part's stop order has fired, and the list of stop orders cannot be read{'' if back else ' for more than a minute'}: "
              f"{'the other 130 are a leg as soon as it can' if back else 'after that minute what is there for certain (65) gets its stop order, the rest when it can be read'}, and no sale by hand is told",
              waits == {"L1A": 65} and sure == (0 if back else 65) and sum(parts(f).values()) == Q and k.net[X] == 130 and sum(x[1] for x in stops(f)) == 130 and "IC_ADJ_BY_HAND" not in codes(f),
              (waits, sure, parts(f), stops(f), codes(f)))

    for n in (65, 130, 195):                                       # ...and the user has sold some meanwhile; the first stop order has not fired
        f = unsure(); k = f.kite
        ends(f, Q, "COMPLETE"), k.hand(X, "SELL", n)
        again, much = blind(f), []
        for _ in range(14):
            later(f)
            much.append(sum(x[1] for x in stops(f)))
        texts = [m for c, m in f.alerts if c == "IC_ADJ_BY_HAND"]
        again(), later(f), later(f), quiet(f.ic_sweep), later(f)
        told = [m for c, m in f.alerts if c == "IC_ADJ_BY_HAND"]
        if n < Q:                                                  # (the first 65 sold by hand too: a leg with its stop, as any other)
            k.set_px(X, 41.9), quiet(f.ic_sweep)
        check(f"TC-ADJP-0126 the user has sold {n} of 195 in Kite while the list of stop orders cannot be read for more than a minute: never stop orders for more units than the account has beside the first 65, nothing is guessed, and nothing is sold short",
              max(much) <= max(65, Q - n) and not texts and len(told) >= 1 and k.net[X] == 0, (much, texts, told, k.net[X], parts(f)))

    f = unsure(); k = f.kite                                       # nobody has sold anything; the positions lag
    k.behind = {X: 65}
    ends(f, Q, "COMPLETE")
    again = blind(f)
    for _ in range(14):
        later(f)
    lag = parts(f)
    k.behind = None
    again(), later(f), later(f)
    check("TC-ADJP-0127 nobody has sold anything, the positions lag and the list of stop orders cannot be read for more than a minute: no sale by hand is told, and then all 195 are legs with stop orders",
          lag == {"L1A": 65} and sum(parts(f).values()) == Q and sum(x[1] for x in stops(f)) == Q and "IC_ADJ_BY_HAND" not in codes(f), (lag, parts(f), stops(f), codes(f)))
    wait = [m for c, m in f.alerts if c == "IC_ADJ_OPEN"]
    check("TC-ADJP-0128 ...and a reminder in that time says that units are bought and have no stop order yet, not that the order has no end", remind(f), wait)

    f = unsure(); k = f.kite                                       # the first part's stop has fired and is booked; the positions lag
    k.set_px(X, 41.9), quiet(f.ic_sweep), k.set_px(X, 60.0)
    booked = [l.state for l in f.ic.current_group().legs.values() if l.leg_id == "L1A"]
    k.behind = {X: 0}
    ends(f, Q, "COMPLETE"), later(f)
    k.behind = None
    later(f), later(f)
    check("TC-ADJP-0133 the first part was sold by its stop order and is booked, then the other 130 turn out to be bought while the positions lag: its sale is not taken for a sale by hand, and the 130 are a leg with a stop order",
          booked == [L_CLOSED] and parts(f).get("L1AA") == 130 and sum(x[1] for x in stops(f)) == 130 and "IC_ADJ_BY_HAND" not in codes(f), (booked, parts(f), stops(f), codes(f)))

    def ember_sells(f, e, k):
        quiet(e.ex.place_exit, X, 65, "EMC")
        e.qty = 65

    def positions_lag(f, e, k):
        k.behind = {X: 65 + 130}
    for what, left, before, then in (
            ("Ember has sold 65 of its own meanwhile", 65, ember_sells, lambda k: None),
            ("Ember is just buying more of it", 130, lambda f, e, k: BT.LEDGER.reserve("EMC_V1", {X: 65}), lambda k: BT.LEDGER.release("EMC_V1")),
            ("the positions lag by one look", 130, positions_lag, lambda k: setattr(k, "behind", None))):
        for n in (130, 65, 0):
            if not n and left == 65:
                continue                                           # (nobody has sold by hand and Ember has sold: see the next test)
            f = unsure(); k = f.kite
            e = SS.Ember(f, X)
            k.cancel_ok = False
            k.clock.t += 5
            ends(f, Q, "COMPLETE")
            if n:
                k.hand(X, "SELL", n)
            before(f, e, k)
            later(f)
            then(k)
            for _ in range(6):
                later(f, 30), quiet(f.ic_sweep)
            much = sum(x[1] for x in stops(f))
            k.set_px(X, 41.9), quiet(f.ic_sweep), later(f)
            check(f"TC-ADJP-0134 Ember has the same option, {what}, and the user has sold {n} of the condor's 130 new units in Kite: never stop orders for more than the condor's units, Ember's {left} stay",
                  much <= Q - n and (n or much == Q) and k.net[X] == left, (much, k.net[X], parts(f), codes(f)))

    for known, lag in ((65, 130), (0, 0), (65, None)):             # the last look of the day, and the list of stop orders cannot be read
        f = unsure(known); k = f.kite
        f.now = f.now.replace(hour=15, minute=55)
        k.set_px(X, 60.0), ends(f, Q, "COMPLETE"), blind(f)
        if lag is None:
            k.positions_readable = False
        k.behind, n = {X: lag}, len(f.alerts)
        f.now = f.now.replace(hour=15, minute=56)
        later(f)
        new = f.alerts[n:]
        said = [m for c, m in new if c == "IC_ADJ_UNKNOWN"]
        names = [c for c, _ in new]
        if lag is None:
            check("TC-ADJP-0135 the last look of the day, and neither the stop orders nor the positions can be read: everything that was bought gets a leg and a stop order", sum(parts(f).values()) == Q
                  and sum(x[1] for x in stops(f)) == Q and not f.ic._adj_open, (parts(f), stops(f), names))
        else:
            check(f"TC-ADJP-0136 the last look of the day, and the account shows only {lag} of 195: stop orders for those and no more, and the user is told that the app does not watch the other {Q - lag}",
                  sum(parts(f).values()) == lag and sum(x[1] for x in stops(f)) == lag and len(said) == 1 and str(Q - lag) in said[0] and "bought" in said[0]
                  and "IC_ADJ_DROPPED" not in names and "IC_ADJ_PART" not in names and not f.ic._adj_open, (parts(f), stops(f), new))

    f = unsure(); k = f.kite                                       # the later units at another price, taken over in two steps
    o = rest_of(f)
    k.net[X] += 130
    o.update(status="COMPLETE", filled_quantity=Q, pending_quantity=0, average_price=200 / 3)
    k.behind = {X: 130}
    again = blind(f)
    for _ in range(13):
        later(f)
    k.behind = None
    again(), later(f), later(f)
    legs = [l for l in f.ic.current_group().legs.values() if l.symbol == X]
    check("TC-ADJP-0137 65 are bought at 60 and 130 at 70, and those 130 become legs in two steps: each has its own price and a stop from there",
          [(l.qty, round(l.entry_price, 2), round(l.sl, 2)) for l in legs] == [(65, 60.0, 42.0), (65, 70.0, 49.0), (65, 70.0, 49.0)], [(l.leg_id, l.qty, l.entry_price, l.sl) for l in legs])

    f = unsure(); k = f.kite                                       # closed by hand while units wait
    ends(f, Q, "COMPLETE"), k.hand(X, "SELL", 65)
    again = blind(f)
    k.positions_readable = False
    later(f), press(f, "square off")
    for _ in range(70):
        later(f)
    told = [m for c, m in f.alerts if c == "IC_ADJ_OPEN"][-1]
    k.positions_readable = True
    again()
    for _ in range(6):
        later(f, 30), quiet(f.ic_sweep)
    check("TC-ADJP-0138 closed by hand while nobody can say how many of the new units are still there: the reminder says that they are not sold, and as soon as it can be told the rest is sold, nothing more",
          "not sold" in told and k.net[X] == 0 and not [l for l in f.ic.current_group().open_legs() if l.symbol == X] and not [x for x in stops(f)], (told, k.net[X], parts(f), stops(f)))

    for what in ("positions", "gtts", "orders", "its own stop order has just fired"):
        f = unsure(); k = f.kite
        SS.Ember(f, X)
        k.cancel_ok = False
        ends(f, Q, "COMPLETE")
        if what.startswith("its"):
            k.set_px(X, 41.9), k.set_px(X, 60.0)
        k.hand(X, "SELL", 130)
        name = {"positions": "get_open_positions_or_none", "gtts": "get_gtts_or_none", "orders": "get_orders"}.get(what)
        if name:
            real = getattr(k, name)
            setattr(k, name, lambda: None)
        later(f)
        if name:
            setattr(k, name, real)
        for _ in range(6):
            later(f, 30), quiet(f.ic_sweep)
        k.set_px(X, 41.9), quiet(f.ic_sweep), later(f, 30)
        check(f"TC-ADJP-0129 Ember has 130 of the same option and the user has sold 130 of the condor's in Kite; at the look {what if what.startswith('its') else 'the ' + what + ' cannot be read'}: Ember's 130 stay",
              k.net[X] == 130, (k.net[X], parts(f), codes(f)))

    f = unsure(); k = f.kite                                       # its stop order fired, and Zerodha refused the sale; the user sold those 65
    ends(f, Q, "COMPLETE")
    read, mine = k.get_gtts_or_none, [str(x) for x in f.ic._rt["L1A"]["gtt_ids"]]

    def rows():
        got = read()
        for g in got or []:
            if str(g.get("id")) in mine:
                g["status"], g["orders"] = "triggered", [{"result": {"order_result": {"status": "failed", "order_id": "", "rejection_reason": "margin"}}}]
        return got
    k.get_gtts_or_none = rows
    k.hand(X, "SELL", 65)
    later(f)
    check("TC-ADJP-0120 a stop order that fired but whose sale Zerodha refused does not hold the others up: they are a leg at the next look", sum(parts(f).values()) >= 130 and len(parts(f)) == 2, (parts(f), codes(f)))

    f = begin(); k = f.kite                                        # filled, and Zerodha does not say how many
    read = k.get_order_fill
    k.get_order_fill = lambda o: dict(read(o), filled_qty=0)
    later(f, 0)
    check("TC-ADJP-0121 the order is complete and Zerodha gives no quantity with it: it counts as the whole order", parts(f) == {"L1A": Q} and [x[:2] for x in stops(f)] == [("SELL", Q)], (parts(f), stops(f), codes(f)))
    f = unsure(0); k = f.kite
    ends(f, Q, "COMPLETE")
    k.get_order_fill = lambda o: {"status": "COMPLETE", "avg_price": 60.0, "filled_qty": 0}
    later(f)
    check("TC-ADJP-0122 ...also when that is only known at a later look", parts(f) == {"L1A": Q} and [x[:2] for x in stops(f)] == [("SELL", Q)], (parts(f), stops(f), codes(f)))

    from app.trust import trust_core as TC
    day = datetime(2026, 11, 13, 10, 31)

    def row(name, qty, **kw):
        return dict({"strategy": "IC_V2", "leg": name, "symbol": X, "direction": "LONG", "qty": qty, "entry_px": 60.0, "exit_px": 90.0, "entry_dt": day,
                     "exit_dt": day.replace(hour=14), "reason": "TP", "condition": "", "gross": None, "charges": None}, **kw)
    bt = [row("ADJ", 65, condition="ADJ")]
    two = TC.pair_legs([row("L1AA", 130), row("L1A", 65)], bt)
    lines, _ = TC.bridge([row("L1A", 65), row("L1AA", 130)], {"IC_V2": bt}, {}, TC._charges_mod(), lambda *a: 3)
    tot = list(lines.values())[0]
    check("TC-ADJP-0123 the report LIVE against backtest compares both parts with the backtest's one purchase: no part is a trade the backtest never had", sorted(two[0]) == [(0, 0, "MATCHED"), (1, 0, "MATCHED")]
          and not two[1] and not two[2] and abs(tot["G"]) < 1 and not tot["extra"], (two, dict(tot)))
    other = TC.pair_legs([row("L1A", 65), row("L2AA", 130)], bt)
    check("TC-ADJP-0124 ...a later part of the other side's purchase is not taken for it", other[1] == [1], other)


if __name__ == "__main__":
    for fn in (t_part, t_orders, t_followed, t_closed_meanwhile, t_evening, t_expiry, t_second_side, t_same_second, t_review_kill, t_review_hand, t_review_restart, t_review_orders, t_second_review, t_third_review, t_fourth_review, t_as_before):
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
    print("\nALL ADJUSTMENT PART-FILL CHECKS PASSED")
