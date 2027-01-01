#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_same_strike.py — ── SAME_STRIKE_20270101 ── (TD-443) TC-STRK-0100…0179, 0255…0264, 0337…0342
#
# "An order of Ember must not close any other strategy's legs, if the same strike is chosen by both." The order code that Ember, Sphinx and Beacon share
# (snx_v1/sphinx_orders.py, sphinx_stop.py, sphinx_manager.py) in an option that another LIVE strategy buys AFTER it:
#   * DEF-440: the user has sold this trade's units by hand in Kite; what another strategy has bought since is never sold, by no exit and by no stop order
#   * DEF-441: the others see what this strategy holds, also when its row could not be written and while a buy is not settled; it buys nothing into a sale at work
#   * DEF-442: the smaller ones (an order by hand that still works, a stop order of another strategy that has just fired, units of yesterday, MIS, late lists …)
# The account, the relay and the helpers are those of test_ember_orders.py. What must hold in the end is what the ACCOUNT holds, and what the trade book says.
# Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/emc/test_ember_same_strike.py
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import app.engine.emc.test_ember_orders_rare as R                                # noqa: E402  (imported first: it puts the market's names in place)
from app.engine.emc.test_ember_orders_rare import (ALERTS, BT, C, CLOCK, CUR, E, FAILS, FIRST, FRI, HOW, OTHER, T, THU, at, check, closed, codes, hhmm, in_kite, leave,   # noqa: E402
                                                   moves, near, next_day, only, price, rows, seconds, start, state)
from app.engine.emc.test_ember_orders import BODIES, NOTES                       # noqa: E402
import app.engine.snx_v1.sphinx_manager as SMG                                   # noqa: E402

W = "IC_V4"                                                                       # the other LIVE strategy: it buys its wing in the option that Ember holds
BOOK = {}                                                                         # what stands in its book
DAY = FIRST["N"][0]
WAYS = ("its stop", "the button", "15:01", "KILL")


def view():
    return dict(BOOK)


def begin(until="10:12", **kw):
    """Ember holds a real trade: 650 units of a NIFTY put, bought at 10:10. The other strategy runs and holds nothing."""
    BOOK.clear()
    K, m, e = start(DAY, until, **dict(dict(fires=False), **kw), **only("trend"))
    BT.LEDGER.register(W, view)
    return K, m, e, m.pos and m.pos.symbol


def again(K, sym, until=60, **kw):
    """The app is started again a minute later."""
    K, m, e = start(DAY, hhmm(CLOCK.t + until), since=hhmm(CLOCK.t), keep=True, fires=False, **kw, **only("trend"))
    BT.LEDGER.register(W, view)
    return K, m, e


def wing(K, sym, n=650, booked=True, side="BUY"):
    """The other strategy's own order: filled, and its number is known to the app."""
    if side == "BUY":
        BT.open_claim(sym, W, "BUY", n)
    o = in_kite(K, sym, side, n, tag=OTHER)
    BT.note_app_order(o["order_id"])
    BT.note_order_owner(str(o["order_id"]), W, side == "BUY")
    if booked:
        BOOK[sym] = BOOK.get(sym, 0) + (n if side == "BUY" else -n)
        BT.LEDGER.unclaim(W)                                                       # (its claim has run out, or its book speaks now)
    return o


own = lambda sym: [(b["transaction_type"], b["quantity"]) for _, w, b in BODIES if w == "place_order" and b["tradingsymbol"] == sym]      # noqa: E731  (Ember's own orders in it)
stops = lambda K, sym: [g["orders"][0]["quantity"] for g in K.active() if g["condition"]["tradingsymbol"] == sym]                            # noqa: E731
got_for = lambda K, sym: [(o["filled_quantity"], o["average_price"]) for o in K.book if o["tradingsymbol"] == sym and o["transaction_type"] == "SELL" and o["tag"] and o["tag"] != OTHER]      # noqa: E731
said = lambda *c: [x[1] for x in ALERTS if x[0] in c]                            # noqa: E731


def first():
    return rows()[0]


# ───────────────────────────── DEF-440: sold by hand, and then another strategy buys the same option ─────────────────────────────
def booked_when_seen():
    print("sold by hand in Kite, and the trade is not at its exit yet (DEF-440)")
    got = {}
    for how, lag in (("its stop", 0), ("the button", 20), ("15:01", 0), ("KILL", 20)):
        K, m, e, sym = begin()
        K.lag, t0 = lag, CLOCK.t
        px = moves(.95)
        in_kite(K, sym, "SELL", 650)
        seconds(50)
        r = first()
        a = (m.pos is None, r["state"], r["exit_price"] == px, r["exit_reason"], r["exit_time"] is not None and r["exit_time"] - t0 <= lag + 12, stops(K, sym))
        wing(K, sym, booked=False)                                                 # its book does not list the wing for a while
        moves_to = round(px * .97, 1)
        price(sym, moves_to)
        seconds(3)
        if m.pos is not None:
            leave(how)
        seconds(60)
        got[how, lag] = a + (K.account(sym), own(sym))
    check("TC-STRK-0100", "the user sells Ember's 650 units in Kite: within ten seconds of Zerodha's positions showing it the trade is booked as closed at the price got in Kite, and its stop order is gone. Another strategy buys 650 of the same option a minute later: Ember sells none of them",
          all(v == (True, "CLOSED", True, "BROKER_FLAT", True, [], 650, [("BUY", 650)]) for v in got.values()), got)

    K, m, e, sym = begin()
    px = moves(.95)
    in_kite(K, sym, "SELL", 260)
    seconds(15)
    a = (m.pos is not None and (m.pos.qty, m.pos.sold_units), stops(K, sym), first()["state"])
    wing(K, sym, 260, booked=False)
    seconds(3)
    leave("15:01")
    seconds(40)
    r, mine = first(), got_for(K, sym)
    check("TC-STRK-0101", "260 of the 650 are sold in Kite: they are booked within fifteen seconds and the stop order is replaced by one for the 390 that are left; another strategy buys 260, and Ember's exit sells its 390, not 650; the price in the book is made of both sales",
          a == ((650, 260), [390], "OPEN") and own(sym) == [("BUY", 650), ("SELL", 390)] and K.account(sym) == 260 and r["state"] == "CLOSED" and len(mine) == 1 and near(r["exit_price"], (260 * px + 390 * mine[0][1]) / 650),
          (a, own(sym), K.account(sym), r["exit_price"], state()))

    K, m, e, sym = begin()
    px = moves(.95)
    wing(K, sym)
    seconds(40)
    o = in_kite(K, sym, "SELL", 1300)                                              # Kite's own "Exit" closes the whole line
    seconds(20)
    r = first()
    check("TC-STRK-0102", "the user presses Exit in Kite, which sells Ember's 650 and the other strategy's 650 in one order: Ember books its 650 at that price and sends nothing, and the order stays free as the proof for the other strategy", K.account(sym) == 0
          and (r["state"], r["exit_price"], r["exit_reason"]) == ("CLOSED", px, "BROKER_FLAT") and own(sym) == [("BUY", 650)] and str(o["order_id"]) not in BT.app_order_ids(), (r["state"], r["exit_price"], px, state()))

    K, m, e, sym = begin()
    in_kite(K, sym, "BUY", 130)
    seconds(35)
    in_kite(K, sym, "SELL", 130)
    seconds(40)
    a = (m.pos is not None and (m.pos.qty, m.pos.sold_units), stops(K, sym), codes(), first()["state"])
    leave("the button")
    seconds(20)
    check("TC-STRK-0103", "the user buys 130 units of the same option by hand and sells them again: nothing of Ember's trade is booked as sold, its stop order stays for 650, nothing is said, and the button sells its 650", a == ((650, 0), [650], [], "OPEN")
          and own(sym) == [("BUY", 650), ("SELL", 650)] and K.account(sym) == 0, (a, state()))

    got = {}
    for gone in (0, 20):
        K, m, e, sym = begin()
        px = moves(.95)
        in_kite(K, sym, "SELL", 650)
        CLOCK.t += 20 + gone                                                       # the app is closed meanwhile
        wing(K, sym)
        K, m, e = again(K, sym)
        seconds(30)
        r = first()
        got[gone] = (K.account(sym), own(sym), r["state"], r["exit_price"] == px, stops(K, sym))
    check("TC-STRK-0104", "sold in Kite while the app was closed, and another strategy has bought the option since: after the start Ember's trade is booked at the price got in Kite, no order is sent and no stop order of Ember is left", all(v == (650, [("BUY", 650)], "CLOSED", True, []) for v in got.values()), got)

    K, m, e, sym = begin()
    seconds(40)
    real, asked, real_p, seen = K.orders, [], K.positions, []
    K.orders = lambda: (asked.append(CLOCK.t), real())[1]
    K.positions = lambda: (seen.append(CLOCK.t), real_p())[1]
    seconds(200)
    check("TC-STRK-0105", "nobody touches the option for 200 seconds: the list of orders is not asked for at all and the positions at most twice in ten seconds, so the check costs next to nothing; the trade stays open", len(asked) == 0 and len(seen) <= 42
          and m.pos is not None and codes() == [], (len(asked), len(seen), codes()))


def same_seconds():
    print("sold by hand, bought by the other strategy and sold by Ember within the same seconds (DEF-440)")
    got = {}
    for how in WAYS:
        for lag in (0, 20):
            K, m, e, sym = begin()
            seconds(7)
            K.lag = lag
            px = moves(.95)
            in_kite(K, sym, "SELL", 650)
            seconds(1)
            wing(K, sym, booked=False)
            seconds(2)
            if m.pos is not None:
                leave(how)
            seconds(20)
            BOOK[sym] = 650
            seconds(200)
            r = first()
            got[how, lag] = (K.account(sym), own(sym), r["state"], r["exit_price"] == px, stops(K, sym))
    check("TC-STRK-0106", "the user sells Ember's 650 in Kite, a second later another strategy buys 650 of the same option (its book shows them twenty seconds later), and two seconds after that Ember has to sell (its stop, the button, 15:01, KILL; positions up to date or 20 s behind): "
          "not one of the other's units is sold, and Ember's trade is booked at the price got in Kite", all(v == (650, [("BUY", 650)], "CLOSED", True, []) for v in got.values()), got)

    got = {}
    for gap in (1, 4, 8):
        K, m, e, sym = begin()
        seconds(6)
        px = moves(.95)
        in_kite(K, sym, "SELL", 650)
        wing(K, sym)                                                               # its book shows the wing at once
        seconds(gap)
        if m.pos is not None:
            leave("15:01")
        seconds(100)
        got[gap] = (K.account(sym), own(sym), first()["state"], first()["exit_price"] == px)
    check("TC-STRK-0107", "the same, and the other's book shows its units at once: Ember does not go by its own answer of some seconds ago that nobody else holds the option", all(v == (650, [("BUY", 650)], "CLOSED", True) for v in got.values()), got)

    K, m, e, sym = begin()
    K.fires = True
    moves(.95)
    for g in K.active():
        g["status"] = "deleted"                                                    # the user takes the stop order off as well
    in_kite(K, sym, "SELL", 650)
    seconds(1)
    wing(K, sym, booked=False)
    wrong = set()
    for _ in range(30):
        seconds(1)
        wrong |= set(stops(K, sym))
        if m.pos is not None and _ == 12:
            price(sym, round(m.pos.sl - 1, 2))
    seconds(60)
    check("TC-STRK-0108", "the user sells the 650 and deletes the stop order, and another strategy buys 650 at once: Ember places no new stop order on the other's units, and when the price falls through Ember's stop they are all still there", wrong == set() and K.account(sym) == 650
          and own(sym) == [("BUY", 650)] and first()["state"] == "CLOSED", (wrong, K.account(sym), state()))


def unknown():
    print("sold by hand, and what the others hold cannot be read (DEF-440)")
    K, m, e, sym = begin()
    wing(K, sym)
    seconds(41)
    px = moves(.95)
    dark = lambda: 1 / 0                                                           # noqa: E731
    BT.LEDGER.register("VET_V1", dark)
    in_kite(K, sym, "SELL", 650)
    seconds(1)
    leave("15:01")
    seconds(15)
    a = (K.account(sym), m.pos is not None)
    BT.LEDGER.unregister("VET_V1")
    seconds(60)
    r = first()
    check("TC-STRK-0109", "the user sells Ember's 650, the book of some other strategy gives an error for fifteen seconds, and Ember's exit comes in that time: it waits, and then books its trade at the price got in Kite; the other strategy keeps its 650", a == (650, True) and K.account(sym) == 650
          and own(sym) == [("BUY", 650)] and (r["state"], r["exit_price"]) == ("CLOSED", px), (a, r["exit_price"], px, state()))

    K, m, e, sym = begin()
    BT.LEDGER.register("VET_V1", dark)
    px, t0 = moves(.95), CLOCK.t
    in_kite(K, sym, "SELL", 260)
    seconds(1)
    leave("its stop")
    seconds(60)
    r, mine = first(), got_for(K, sym)
    check("TC-STRK-0110", "the same with 260 sold by hand, and that book stays unreadable: the exit waits half a minute, no longer, says it, and sells the 390 that are left", K.account(sym) == 0 and own(sym) == [("BUY", 650), ("SELL", 390)] and r["state"] == "CLOSED" and r["exit_time"] - t0 <= 45
          and near(r["exit_price"], (260 * px + 390 * mine[0][1]) / 650) and any("other strategies" in x for x in said("BROKER_UNREADABLE")), (r["exit_time"] and r["exit_time"] - t0, state()))

    K, m, e, sym = begin()
    BT.LEDGER.register("VET_V1", dark)
    t0 = CLOCK.t
    leave("the button")
    seconds(5)
    check("TC-STRK-0111", "nobody has sold by hand, and that book cannot be read: Ember's 650 are sold at once, as before", K.account(sym) == 0 and own(sym) == [("BUY", 650), ("SELL", 650)] and first()["exit_time"] - t0 <= 1 and codes() == [], state())


def never_arrived():
    print("Ember's buy never reached Zerodha, and another strategy buys that option (DEF-440)")
    BOOK.clear()
    K, m, e = start(DAY, "10:09", fires=True, how={"BUY": C.lost(None)}, **only("trend"))
    BT.LEDGER.register(W, view)
    seconds(65)
    b = m.late
    sym = b and b["symbol"]
    HOW.clear()
    K.blind = True                                                                 # …and its list of orders cannot be read
    seconds(20)
    BOOK[sym] = 650
    in_kite(K, sym, "BUY", 650, tag=OTHER)
    seconds(200)
    a = (m.pos and m.pos.symbol, stops(K, sym), rows())
    K.blind = False
    seconds(400)
    mine = [r for r in rows() if r["symbol"] == sym]
    check("TC-STRK-0112", "no answer came to Ember's buy, the order never arrived, Zerodha's list of orders cannot be read, and meanwhile another strategy buys 650 of it: they are not taken for Ember's trade, no stop order stands on them, and later the buy is settled as: nothing was bought",
          a == (None, [], []) and mine == [] and K.account(sym) == 650 and m.late is None and any("nothing was bought" in x for x in said("SNX_ORDER_SETTLED")), (a, mine, said("SNX_ORDER_SETTLED"), state()))

    def filled(K, kw):                                                             # taken and filled, and its answer is lost
        C.at_once(K, kw)
        CLOCK.t += 10
        raise C.ZE.requests.exceptions.ReadTimeout("read timed out")
    K, m, e, _ = begin("10:09", how={"BUY": filled})
    K.blind = True
    seconds(70)
    sym = m.late and m.late["symbol"]
    seconds(150)
    p = m.pos
    check("TC-STRK-0113", "the same, but the order did arrive and nobody else has the option: the holdings tell it as before, it is the trade with its stop order", p is not None and (p.symbol, p.qty) == (sym, 650) and stops(K, sym) == [650] and K.account(sym) == 650, state())


def sphinx_too():
    print("the same for Sphinx, whose code this is")
    sym, got = C.SYM, {}
    for stop in (.25, None):
        K, m, e, _ = C.chain()                                                     # (its engine has no market here: the seconds run on the order code itself)
        BOOK.clear()
        BT.LEDGER.clear()
        BT.LEDGER.register("EMC_V1", view)

        def goes_on(s, m=m):
            for _ in range(s):
                C.happens(CLOCK.t)
                m.follow()
                if m.pos is not None and m.pos.leaving:
                    m.close_trade(reason=m.pos.leaving, again=True)
                CLOCK.t += 1
        m.open_trade(symbol=sym, token=C.TOK[sym], side="CE", leg="break" if stop else "evening", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=stop, lot=20)
        goes_on(40)
        o = K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=200, price=.05, tag=None))
        K.fill(o, px=91.0)
        goes_on(15)
        o = K.new(dict(tradingsymbol=sym, transaction_type="BUY", quantity=200, price=101.0, tag=OTHER))
        K.fill(o)
        if m.pos is not None:
            m.close_trade(reason="TIME")
        goes_on(60)
        r = C.rows()[0]
        got[stop] = (K.account(), C.sent(), r["state"], r["exit_price"], len(K.active()), m.pos)
    BT.LEDGER.clear()
    check("TC-STRK-0114", "Sphinx, a trade with a stop order and an evening trade without one: sold by hand in Kite, booked at that price within fifteen seconds, and the 200 units that another strategy buys then are not touched", all(v == (200, [("BUY", 200)], "CLOSED", 91.0, 0, None) for v in got.values()), got)


# ───────────────────────────── DEF-441: what the others see of it ─────────────────────────────
def seen_by_others():
    print("what the other strategies see of Ember (DEF-441)")
    see = lambda sym: (BT.LEDGER.holders(sym, "VET_V1") or {}).get("EMC_V1", 0)   # noqa: E731
    K, m, e, sym = begin()
    a = [see(sym)]
    in_kite(K, sym, "SELL", 260)
    seconds(15)
    a.append(see(sym))
    leave("the button")
    seconds(5)
    BT.LEDGER.unclaim("EMC_V1")
    a.append(see(sym))
    BT._DB_BOOK.update(bad=["EMC_V1"])                                             # …its rows cannot be read: its own view answers
    b = BT._db_unknown("VET_V1", set(BT.LEDGER._providers))
    BT._DB_BOOK.update(bad=[])
    check("TC-STRK-0120", "the other strategies see Ember's real units at once, without its row in the trade book: 650, then 390 when 260 were sold in Kite, then none; and an unreadable row of Ember stops nobody while Ember itself answers", a == [650, 390, 0] and b is None, (a, b, state()))

    K, m, e, _ = begin(trade_execution_mode="PAPER")
    BT._DB_BOOK.update(bad=["EMC_V1"])
    keep, BT._mode_of = BT._mode_of, lambda sid: "LIVE" if sid == "EMC_V1" else "PAPER"
    try:
        a = (m.pos.mode, see(m.pos.symbol), "EMC_V1" in BT.LEDGER._providers, BT._db_unknown("VET_V1", set(BT.LEDGER._providers)))
    finally:
        BT._mode_of = keep
        BT._DB_BOOK.update(bad=[])
    check("TC-STRK-0121", "a paper trade is never shown to the others; and an Ember that has no real trade in its hands yet (before its rows are taken up after a start) does not answer for them: when its rows cannot be read, the others still hear that", a[:3] == ("PAPER", 0, False) and a[3] is not None, a)

    K, m, e, sym = begin()
    K, m, e = again(K, sym)
    a = see(sym)
    BT.LEDGER.unclaim("EMC_V1")
    check("TC-STRK-0122", "after a restart the real trade that was taken up is shown to the others as well", a == see(sym) == 650 and m.pos is not None, (a, see(sym), state()))


def not_settled():
    print("a buy that is not settled stays claimed (DEF-441)")
    clock, BT.LEDGER._clock = BT.LEDGER._clock, CLOCK
    try:
        K, m, e, _ = begin("10:09", how={"BUY": C.lost(None)})
        seconds(65)
        sym, no = m.late["symbol"], []
        HOW.clear()
        sold_short = lambda: BT.open_claim(sym, "VET_V1", "SELL", 650)             # noqa: E731
        for s in (100, 100, 60):                                                   # a claim lasts 150 seconds
            seconds(s)
            no.append((m.late is not None, sold_short() is not None))
        K, m, e = again(K, sym)
        no.append((m.late is not None, sold_short() is not None))
        while m.late is not None and CLOCK.t < at(DAY, "10:25"):
            seconds(1)
        free = (m.late, BT.LEDGER.holders(sym, "VET_V1"), sold_short())
        check("TC-STRK-0123", "Ember's buy has no end for five minutes, over a restart too: the whole time no other strategy may sell that option short, for a late fill would net with it; when it is over (nothing was bought) the option is free at once", no == [(True, True)] * 4
              and free == (None, {}, None), (no, free, state()))
        BT.LEDGER.unclaim("VET_V1")
    finally:
        BT.LEDGER._clock = clock


def not_stored():
    print("a real trade that cannot be written into the trade book (DEF-441)")
    good, grow = SMG.insert_paper_trade, SMG.grow_open_trade

    def full(**k):
        raise RuntimeError("database or disk is full")
    try:
        SMG.insert_paper_trade = full
        K, m, e, sym = begin()
        a = (m.pos is not None and m.pos.row_id, rows(), codes(), NOTES["buy"].exists())
        t0, px, gid = m.pos.entry_ts, m.pos.entry_px, m.stop["id"]
        n_stop, set_stop = [], SMG.SphinxManager._stop_row
        SMG.SphinxManager._stop_row = lambda self, s, g: n_stop.append((self.pos.row_id is not None, g))
        seconds(70)
        SMG.insert_paper_trade = good
        seconds(40)
        SMG.SphinxManager._stop_row = set_stop
        r = rows()
        b = (len(r), r and (r[0]["symbol"], r[0]["qty"], r[0]["trade_mode"], r[0]["state"], r[0]["entry_price"], r[0]["entry_time"]), m.pos.row_id == (r and r[0]["paper_trade_id"]), NOTES["buy"].exists(), codes().count("LIVE_ROW_FAIL"))
        leave("the button")
        seconds(10)
        check("TC-STRK-0124", "the disk is full when a real buy is to be written into the trade book: said once, tried again every half minute, and a minute later the trade stands there once, with its units, its price and the time it was bought, and the number of its stop order; then it is sold and closed there",
              a == (None, [], ["LIVE_ROW_FAIL"], True) and b == (1, (sym, 650, "LIVE", "OPEN", px, t0), True, False, 1) and (True, gid) in n_stop and [(x["state"], x["exit_reason"]) for x in rows() if x["symbol"] == sym] == [("CLOSED", "MANUAL")] and K.account(sym) == 0,
              (a, b, t0, n_stop, closed(rows()), state()))

        def half(**k):                                                             # written, and then something after it fails
            good(**k)
            raise RuntimeError("the paper twin could not be stored")
        SMG.insert_paper_trade = half
        K, m, e, sym = begin()
        SMG.insert_paper_trade = good
        seconds(40)
        a = (len(rows()), m.pos.row_id is not None)
        leave("the button")
        seconds(10)
        check("TC-STRK-0125", "the row was written, and the answer was an error all the same: it is found again, there is no second row, and the sale closes it", a == (1, True) and [(x["state"], x["exit_reason"]) for x in rows()] == [("CLOSED", "MANUAL")], (a, closed(rows())))

        SMG.insert_paper_trade = full
        K, m, e, sym = begin()
        seconds(5)
        SMG.insert_paper_trade = good
        leave("the button")
        seconds(5)
        r = first() if rows() else {}
        check("TC-STRK-0126", "the trade is sold before it could be stored: it is stored at the sale, so the trade book has it with both prices", len(rows()) == 1 and (r["state"], r["qty"], r["exit_reason"]) == ("CLOSED", 650, "MANUAL") and K.account(sym) == 0, (rows(), state()))

        SMG.grow_open_trade = lambda *a, **k: 1 / 0
        K, m, e, _ = begin("10:10", how={"BUY": C.rests(325, 60)})
        K.can_cancel = False
        seconds(150)
        a = (m.pos.qty, m.pos.stored, first()["qty"])
        SMG.grow_open_trade = grow
        seconds(35)
        check("TC-STRK-0127", "the second half of a buy came in and the trade book could not be told: tried again every half minute until its row has all 650 units", a == (650, False, 325) and m.pos.stored and (len(rows()), first()["qty"]) == (1, 650) and codes().count("LIVE_ROW_FAIL") == 1, (a, rows(), codes()))
    finally:
        SMG.insert_paper_trade, SMG.grow_open_trade = good, grow


def free_to_buy():
    print("an option in which something else is still at work is not bought (DEF-441)")
    K, m, e, sym = begin()                                                         # (the option that this signal buys every time)
    got = {}
    for what in ("a sale of the app", "the user's own", "finished"):
        BOOK.clear()
        K, m, e = start(DAY, "10:09", fires=False, **only("trend"))
        o = K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=650, price=1e5, tag=None if "user" in what else OTHER))
        if what == "finished":
            o["status"] = "CANCELLED"
        seconds(70)
        got[what] = (own(sym), m.pos and m.pos.symbol, "NO_NEW_TRADES" in codes())
    check("TC-STRK-0128", "another strategy's order to sell this option is still open in today's list (its entry was not confirmed, and its claim has run out): Ember does not buy it, and says so; the order is over, or it is the user's own: Ember buys as before", got ==
          {"a sale of the app": ([], None, True), "the user's own": ([("BUY", 650)], sym, False), "finished": ([("BUY", 650)], sym, False)}, got)

    K, m, e = start(DAY, "10:09", fires=False, **only("trend"))
    left = BT.GttKillList("TMA2_V1")
    left.add("998877", sym, "could not be taken off")
    a = BT.leftover_stops(sym, "EMC_V1") if hasattr(BT, "leftover_stops") else None
    seconds(70)
    b = own(sym)
    left.drop("998877")
    check("TC-STRK-0129", "a stop order that Timberwolf could not take off still stands in this option: Ember does not buy it, for that order would sell Ember's units", a and b == [], (a, b, state()))


# ───────────────────────────── DEF-442: the smaller ones ─────────────────────────────
def works_by_hand(K, sym, n, done=0, px=None):
    """The user's own limit order to sell, filled in part."""
    o = K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=n, price=px or .05, tag=None))
    if done:
        K.fill(o, done)
    return o


def order_by_hand():
    print("the user's own order in Kite that still works (DEF-442)")
    got = {}
    for shared in (False, True):
        K, m, e, sym = begin()
        if shared:
            wing(K, sym, 130)
            seconds(35)
        p1 = moves(.95)
        o = works_by_hand(K, sym, 650, 260)
        HOW["SELL"] = C.refused("MarginException", 422, 400)
        leave("the button")
        seconds(25)
        HOW.clear()
        o["status"] = "CANCELLED"
        p2 = moves(.6)
        in_kite(K, sym, "SELL", 390)
        seconds(70)
        r = first()
        got[shared] = (K.account(sym), r["state"], near(r["exit_price"], (260 * p1 + 390 * p2) / 650), len([x for x in own(sym) if x[0] == "SELL"]) >= 1)
    check("TC-STRK-0140", "the user's order has sold 260 and still works, and Zerodha refuses the app's sale of the rest; he cancels it and sells the 390 at another price: each unit is counted once, at its own price, alone in the option and beside another strategy's 130",
          [v[:3] for v in got.values()] == [(0, "CLOSED", True), (130, "CLOSED", True)], got)

    K, m, e, sym = begin()
    p1 = moves(.95)
    o, a = works_by_hand(K, sym, 650, 130), []
    for _ in range(3):
        seconds(12)
        a.append((m.pos.sold_units, stops(K, sym)))
        K.fill(o, 130)
    seconds(12)
    a.append((m.pos.sold_units, stops(K, sym)))
    p2 = moves(.9)
    K.fill(o)                                                                      # (Zerodha gives one average price for the whole order)
    seconds(15)
    r, avg = first(), o["average_price"]
    check("TC-STRK-0141", "the user's limit order goes on filling, 130 units at a time: each part is counted once, the stop order is for what is left each time, and the trade is closed when the last part is sold, at that order's price", a == [(130, [520]), (260, [390]), (390, [260]), (520, [130])]
          and K.account(sym) == 0 and own(sym) == [("BUY", 650)] and r["state"] == "CLOSED" and near(r["exit_price"], avg) and stops(K, sym) == [], (a, r["exit_price"], avg, state()))

    got = {}
    for how in ("the button", "its stop"):
        K, m, e, sym = begin()
        o = works_by_hand(K, sym, 650, px=round(m.pos.entry_px * 1.2, 1))
        seconds(20)
        leave(how)
        seconds(6)
        a = (own(sym), m.pos is not None, len([x for x in said("SNX_EXIT_STUCK") if "your own order" in x]))
        K.fill(o)
        seconds(40)
        r = first()
        got[how] = a + (K.account(sym), own(sym), r["state"], r["exit_price"] == o["average_price"])
    check("TC-STRK-0142", "Ember has to sell while the user's own order for these 650 units is open in Kite: it says so and waits; the user's order sells them, so Ember sends none and books that price", all(v == ([("BUY", 650)], True, 1, 0, [("BUY", 650)], "CLOSED", True) for v in got.values()), got)

    K, m, e, sym = begin()
    o, t0 = works_by_hand(K, sym, 650, px=round(m.pos.entry_px * 1.2, 1)), CLOCK.t
    leave("the button")
    seconds(40)
    a = (K.account(sym), own(sym), first()["state"], first()["exit_time"] is not None and 10 <= first()["exit_time"] - t0 <= 20, o["status"], any("Cancel it in Kite" in x for x in said("SNX_EXIT_STUCK")))
    K, m, e, sym = begin()
    in_kite(K, sym, "BUY", 130)
    seconds(35)
    works_by_hand(K, sym, 130, px=round(m.pos.entry_px * 1.2, 1))                  # the user has 130 of his own and his order is for those
    t0 = CLOCK.t
    leave("the button")
    seconds(5)
    b = (K.account(sym), own(sym), first()["exit_time"] is not None and first()["exit_time"] - t0 <= 1, codes())
    check("TC-STRK-0143", "that order stays open: after fifteen seconds Ember sells its 650 as before and has told the user to cancel his; an order for units of the user's own holds nothing up", a == (0, [("BUY", 650), ("SELL", 650)], "CLOSED", True, "OPEN", True)
          and b == (130, [("BUY", 650), ("SELL", 650)], True, []), (a, b))


def their_stop(K, sym, n, px):
    """The other strategy's stop order at Zerodha."""
    return K.new_gtt(dict(exchange="NFO", tradingsymbol=sym, trigger_values=[px], last_price=px * 1.1, orders=[dict(transaction_type="SELL", quantity=n, price=round(px / 1.05, 1), order_type="LIMIT", product="NRML")]))


def other_stop_fires():
    print("another strategy's stop order has just fired (DEF-442)")
    got = {}
    for n in (130, 650):
        for lag, gtt_late in ((0, 30), (10, 30), (20, 30)):
            K, m, e, sym = begin()
            wing(K, sym, n)
            seconds(35)
            px = moves(.9)
            g = their_stop(K, sym, n, px)
            K.lag, K.gtt_late = lag, gtt_late
            K.fire(g, px)
            C.EVENTS.append((CLOCK.t + 25, lambda s=sym: BOOK.update({s: 0})))
            seconds(1)
            leave("15:01")
            seconds(230)
            r, mine = first(), got_for(K, sym)
            got[n, lag] = (K.account(sym), sum(q for q, _ in mine), r["state"], r["exit_reason"], near(r["exit_price"], sum(q * p for q, p in mine) / max(1, sum(q for q, _ in mine))))
    check("TC-STRK-0144", "another strategy's stop order sells its own units (130 or 650) a second before Ember's exit, and Zerodha's positions and list of stop orders are behind: that is no sale by hand of Ember's units; all 650 of Ember are sold, at their own price, and nothing is left in the account",
          all(v == (0, 650, "CLOSED", "EOD", True) for v in got.values()), got)

    K, m, e, sym = begin()
    K.fires = True
    wing(K, sym)
    seconds(35)
    K.lag = 20
    price(sym, round(m.pos.sl - 1, 2))
    seconds(60)
    r = first()
    check("TC-STRK-0145", "Ember's own stop order fires: it is booked as the stop, at its price, not as a sale by hand, and the other strategy keeps its 650", (r["state"], r["exit_reason"]) == ("CLOSED", "SL") and K.account(sym) == 650 and own(sym) == [("BUY", 650)]
          and not said("BROKER_FLAT", "SNX_PART_FILL"), (r["exit_reason"], state()))

    got = {}
    for lag, late in ((20, 20), (30, 30)):
        for how in ("15:01", "the button"):
            K, m, e, sym = begin()
            wing(K, sym)
            seconds(35)
            K.lag, K.order_late, K.gtt_late = lag, late, late
            g = next(g for g in K.active() if g["condition"]["tradingsymbol"] == sym)
            K.fire(g, g["condition"]["trigger_values"][0])
            leave(how)
            seconds(150)
            got[lag, late, how] = (K.account(sym), own(sym), first()["state"])
    check("TC-STRK-0146", "Ember's stop order fires in the very moment of another exit while all of Zerodha's lists are 20 to 30 seconds behind, in an option that another strategy holds too: Ember waits longer than that before it sells by itself, so the units are sold once",
          all(v == (650, [("BUY", 650)], "CLOSED") for v in got.values()), got)


def stop_comes_late():
    print("Ember's own stop order reaches Zerodha minutes late (DEF-442)")
    got = {}
    for how, name in (([C.gtt_lost(None), C.gtt_taken], "a later try is taken"), ([C.refused("InputException", 422, 400)], "the next ones are refused")):
        for late in (20, 200, 500):
            K, m, e, sym = begin("10:10", how={"GTT": [C.gtt_lost(late)] + how})
            seconds(12 if len(how) == 1 else 60)
            sym = m.pos.symbol
            m.close_trade(reason="MANUAL")
            seconds(30)
            a = m.pos is None
            m.cfg_fn = lambda: dict(trade_execution_mode="PAPER")                  # (no other real trade)
            seconds(late + 40)
            got[name, late] = (a, K.account(sym), stops(K, sym), len([g for g in K.gtts if g["condition"]["tradingsymbol"] == sym]) > 0)
    check("TC-STRK-0153", "no answer comes to Ember's stop order, the trade is sold soon after, and the stop order reaches Zerodha 20, 200 or 500 seconds late: it is found and taken off within half a minute, so it cannot sell what another strategy buys there later",
          all(v == (True, 0, [], True) for v in got.values()), got)


def days_before():
    print("units of the day before, and intraday units (DEF-442)")

    def own_day(K, sym, before):
        """Zerodha's positions with an overnight part: today's bought and sold units count today's orders only."""
        K.fills.insert(0, (at(THU, "15:00"), sym, before))
        real, t0 = K.positions, at(DAY, "00:00")

        def positions():
            out = real()
            for p in out["net"]:
                day = [n for t, s, n in K.fills if s == p["tradingsymbol"] and t0 <= t <= CLOCK.t - K.lag]
                p.update(day_buy_quantity=sum(n for n in day if n > 0), day_sell_quantity=-sum(n for n in day if n < 0))
            return out
        K.positions = positions
        o = in_kite(K, sym, "SELL" if before > 0 else "BUY", abs(before), tag=OTHER)
        BT.note_app_order(o["order_id"])
        BT.note_order_owner(str(o["order_id"]), W, False)
    got = {}
    for hand in (650, 260):
        for lag in (0, 20):
            K, m, e, sym = begin("10:10")
            seconds(8)
            sym = m.pos.symbol
            own_day(K, sym, -130)                                                  # a seller was short 130 over night and has bought them back this morning
            seconds(50)
            K.lag = lag
            moves(.95)
            in_kite(K, sym, "SELL", hand)
            seconds(2)
            if m.pos is not None:
                leave("its stop")
            seconds(90)
            got[hand, lag] = (K.account(sym), sum(n for s, n in own(sym) if s == "SELL"), first()["state"], "SNX_SHORT" in codes())
    check("TC-STRK-0147", "a seller was short 130 of the option over night and bought them back this morning; the user sells Ember's 650 (or 260 of them) in Kite: Ember sells nothing (or the other 390), and the account does not end short",
          all(v == (0, 650 - k[0], "CLOSED", False) for k, v in got.items()), got)

    K, m, e, sym = begin("10:10")
    seconds(8)
    sym = m.pos.symbol
    own_day(K, sym, 130)                                                           # another strategy had 130 over night and has sold them this morning
    seconds(60)
    real, until = K.positions, CLOCK.t + 20

    def dark():
        if CLOCK.t < until:
            raise RuntimeError("positions: 502")
        return real()
    K.positions = dark
    leave("its stop")
    seconds(60)
    r = first()
    check("TC-STRK-0148", "another strategy sold 130 units of yesterday this morning, and the positions cannot be read when Ember's stop comes: all 650 of Ember are sold, none is left behind unwatched", K.account(sym) == 0 and sum(n for s, n in own(sym) if s == "SELL") == 650 and (r["state"], r["exit_reason"]) == ("CLOSED", "SL"),
          (K.account(sym), own(sym), r["exit_reason"], state()))

    K, m, e, sym = begin()
    o = K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=650, price=.05, tag=None))
    o.update(status="COMPLETE", filled_quantity=650, pending_quantity=0, average_price=90.0, product="MIS")
    real_p = K.positions

    def with_mis():
        out = real_p()
        out["net"].append({"tradingsymbol": sym, "exchange": "NFO", "product": "MIS", "quantity": -650, "average_price": 90.0, "day_buy_quantity": 0, "day_sell_quantity": 650})
        return out
    K.positions = with_mis
    seconds(40)
    a = (m.pos is not None and m.pos.sold_units, stops(K, sym))
    leave("the button")
    seconds(40)
    r = first()
    check("TC-STRK-0149", "the user sells 650 of the same option as an intraday (MIS) order, which Zerodha keeps as a line of its own: Ember's units are not taken for sold; its stop order stays, and the button sells its 650", a == (0, [650]) and own(sym) == [("BUY", 650), ("SELL", 650)]
          and K.account(sym) == 0 and (r["state"], r["exit_reason"]) == ("CLOSED", "MANUAL"), (a, own(sym), r["exit_reason"], state()))


def book_behind():
    print("the other strategy has sold its units, and its book still lists them (DEF-442)")
    got = {}
    for late in (60, 150, 400):
        K, m, e, sym = begin()
        wing(K, sym)
        seconds(40)
        wing(K, sym, side="SELL", booked=False)
        C.EVENTS.append((CLOCK.t + late, lambda s=sym: BOOK.update({s: 0})))
        seconds(2)
        leave("15:01")
        for _ in range(300):
            if m.pos is not None:                                                  # (not as far as the next buy)
                seconds(1)
        r, mine = first(), got_for(K, sym)
        got[late] = (K.account(sym), own(sym), r["state"], r["exit_reason"], len(mine) == 1 and near(r["exit_price"], mine[0][1]))
    check("TC-STRK-0150", "the other strategy's sale of its 650 stands in today's orders, but its book lists them for 60, 150 or 400 seconds more: Ember waits two minutes at most and then sells its own 650; it does not close its trade in the book while the units are still at Zerodha",
          all(v == (0, [("BUY", 650), ("SELL", 650)], "CLOSED", "EOD", True) for v in got.values()), got)


def settled_late():
    print("the price of an ended contract (DEF-442)")
    last, real = E.M.ix[("S", THU)][345:375, 3], T.FakeKite.historical_data
    got = {}
    for fails in (1, 10 ** 6):
        K, m, e = start(THU, "09:25", fires=False, **only("morning"))
        sym, n = m.pos.symbol, [fails]
        next_day()
        for g in K.gtts:
            g["status"] = "deleted"
        K.fills.clear()

        def flaky(self, instrument_token, from_date, to_date, interval, oi=False, n=n):
            if int(instrument_token) == 265 and interval == "day":
                return [{"date": from_date, "open": 1.0, "high": 1.0, "low": 1.0, "close": float(last.mean()) - 500.0}]
            if int(instrument_token) == 265 and from_date.hour == 15 and n[0] > 0:
                n[0] -= 1
                raise RuntimeError("Too many requests")
            return real(self, instrument_token, from_date, to_date, interval, oi)
        T.FakeKite.historical_data = flaky
        try:
            K, m, e = start(FRI, "09:25", keep=True, fires=False, **only("morning"))
        finally:
            T.FakeKite.historical_data = real
        r, k = first(), T.KEY_OF[sym][2]
        want = [max(.05, round(max(0.0, k - x), 2)) for x in (float(last.mean()), float(last.mean()) - 500.0)]
        got[fails] = (r["state"], r["exit_reason"], near(r["exit_price"], want[0]), near(r["exit_price"], want[1]), own(sym), sum("approximate" in x for x in said("BROKER_FLAT")))
    check("TC-STRK-0151", "the contract of a real trade has ended, and the first reading of Sensex's last half hour fails: it is asked for again, and the right average is booked, not the day's close; when it fails for two minutes, the close is booked and called approximate; no order is sent",
          list(got.values()) == [("CLOSED", "EXPIRED", True, False, [("BUY", 200)], 0), ("CLOSED", "EXPIRED", False, True, [("BUY", 200)], 1)], got)

    import app.engine.bb_v3.beacon_engine as BE
    from app.engine.bb_v3.beacon_manager import BeaconManager
    m, kite = BeaconManager(None, cfg_fn=lambda: {}, clock=CLOCK), object()
    BE.BeaconEngine(m, feed=BE.BeaconFeed(lambda: kite), clock=CLOCK)
    check("TC-STRK-0152", "Beacon's order code gets Kite from its engine as Ember's and Sphinx's do", callable(m.kite_fn) and m.kite_fn() is kite, m.kite_fn)


# ───────────────────────────── the findings of the review of this change ─────────────────────────────
def out(m, n=200):
    """The seconds go on until the trade is sold (not as far as the next buy)."""
    for _ in range(n):
        if m.pos is not None:
            seconds(1)


def book_later(sym, n, late):
    """The other strategy's book shows n units, `late` seconds from now."""
    C.EVENTS.append((CLOCK.t + late, lambda: BOOK.update({sym: n})))


def fails_once(K, what, g, nth=1, error="502"):
    """The nth reading of this list after the stop order g has fired fails, all others work."""
    real, n = getattr(K, what), [0]

    def read():
        if g["fired"]:
            n[0] += 1
            if n[0] == nth:
                raise RuntimeError(f"{what}: {error}")
        return real()
    setattr(K, what, read)


def no_gtt_list():
    print("another strategy's stop order fires, and Zerodha's list of stop orders cannot be read (review of the change)")
    got = {}
    for dark in ("one reading", 15, 100):
        K, m, e, sym = begin()
        wing(K, sym)
        seconds(35)
        px = moves(.9)
        g = their_stop(K, sym, 650, px)
        seconds(12)
        if dark == "one reading":
            fails_once(K, "get_gtts", g)
        else:
            K.gtt_blind = True
            C.EVENTS.append((CLOCK.t + dark, lambda K=K: setattr(K, "gtt_blind", False)))
        K.fire(g, px)
        book_later(sym, 0, 15)
        seconds(60)
        a = (m.pos is not None and m.pos.qty - m.pos.sold_units, first()["state"], stops(K, sym), said("BROKER_FLAT"))
        if m.pos is not None:
            leave("15:01")
        out(m)
        got[dark] = a + (K.account(sym), own(sym), first()["exit_reason"])
    check("TC-STRK-0255", "another strategy's stop order sells its own 650, its book shows that fifteen seconds later, and in that time Zerodha's list of stop orders cannot be read (once, for 15 or for 100 seconds): that is not booked as a sale by hand of Ember's units; "
          "Ember's trade stays open with its stop order, and its exit sells its 650", all(v == (650, "OPEN", [650], [], 0, [("BUY", 650), ("SELL", 650)], "EOD") for v in got.values()), got)

    got = {}
    for how in ("15:01", "KILL"):
        K, m, e, sym = begin()
        wing(K, sym)
        seconds(35)
        px = moves(.9)
        g = their_stop(K, sym, 650, px)
        seconds(12)
        next(x for x in K.gtts if x is not g)["status"] = "deleted"                # (Ember has no stop order of its own in the way)
        K.gtt_blind = True
        K.fire(g, px)
        book_later(sym, 0, 25)
        C.EVENTS.append((CLOCK.t + 60, lambda K=K: setattr(K, "gtt_blind", False)))
        seconds(1)
        t0 = CLOCK.t
        leave(how)
        out(m)
        got[how] = (K.account(sym), own(sym), first()["state"], first()["exit_reason"], CLOCK.t - t0 <= 100)
    check("TC-STRK-0256", "the same in the second before Ember's exit: the exit waits for the list, no longer than the app's other waits, and then sells Ember's 650; none is left behind unwatched", all(v[:3] == (0, [("BUY", 650), ("SELL", 650)], "CLOSED") and v[4] for v in got.values())
          and [v[3] for v in got.values()] == ["EOD", "KILL"], got)

    got = {}
    for dark in (10, 400):
        K, m, e, sym = begin()
        wing(K, sym)
        seconds(35)
        px = moves(.95)
        next(iter(K.active()))["status"] = "deleted"
        K.gtt_blind = True
        C.EVENTS.append((CLOCK.t + dark, lambda K=K: setattr(K, "gtt_blind", False)))
        in_kite(K, sym, "SELL", 650)
        seconds(1)
        if m.pos is not None:
            leave("15:01")
        t0 = CLOCK.t
        out(m, 300)
        got[dark] = (K.account(sym), own(sym), first()["state"], dark > 300 or first()["exit_price"] == px, CLOCK.t - t0)
    check("TC-STRK-0257", "the user has really sold Ember's 650 in Kite, beside another strategy's 650, and the list of stop orders cannot be read for 10 or for 400 seconds: no order of Ember touches the other's units, and the trade is closed in the book, at the price got in Kite when the list came back in time",
          all(v[:4] == (650, [("BUY", 650)], "CLOSED", True) for v in got.values()) and got[10][4] <= 75 and got[400][4] <= 240, got)      # (400 s: a minute for its own stop order, half a minute for the list, two for the units)


def users_own_units():
    print("the user's own units, and the other strategy's book is late (review of the change)")
    got = {}
    for late, at_exit in ((6, False), (12, False), (45, False), (12, True), (45, True), (400, True)):
        K, m, e, sym = begin()
        in_kite(K, sym, "BUY", 650)
        seconds(20)
        in_kite(K, sym, "SELL", 650)                                               # the user's own round trip: it stays in today's list of orders
        seconds(40)
        wing(K, sym)
        seconds(40)
        wing(K, sym, side="SELL", booked=False)                                    # the other strategy sells by the app
        book_later(sym, 0, late)
        seconds(2 if at_exit else 60)
        a = (first()["state"], said("BROKER_FLAT"))
        if m.pos is not None:
            leave("15:01")
        t0 = CLOCK.t
        out(m, 300)
        got[late, at_exit] = a + (K.account(sym), own(sym), first()["exit_reason"], CLOCK.t - t0 <= 150)
    check("TC-STRK-0258", "the user has bought and sold 650 of his own in Kite; later another strategy sells its 650 by the app and its book lists them 6 to 400 seconds more: the user's old order does not count as a sale of Ember's units, neither while the trade is open nor at its exit; Ember's own 650 are sold at its exit, after two minutes at the most",
          all(v == ("OPEN", [], 0, [("BUY", 650), ("SELL", 650)], "EOD", True) for v in got.values()), got)

    K, m, e, sym = begin()
    wing(K, sym)
    seconds(35)
    wing(K, sym, side="SELL")
    seconds(5)
    wing(K, sym)
    seconds(35)
    px, t0 = moves(.95), CLOCK.t
    in_kite(K, sym, "SELL", 650)
    out(m, 30)
    r = first()
    check("TC-STRK-0259", "another strategy has bought, sold and bought again 650 and its book is right; then the user sells Ember's 650 in Kite: that is booked as soon as it is seen, as ever, at the price got in Kite, and the other strategy keeps its 650", (r["state"], r["exit_reason"], r["exit_price"]) == ("CLOSED", "BROKER_FLAT", px)
          and CLOCK.t - t0 <= 15 and K.account(sym) == 650 and own(sym) == [("BUY", 650)], (r["state"], r["exit_price"], px, CLOCK.t - t0, state()))

    K, m, e, sym = begin()
    K.fills.insert(0, (at(THU, "15:00"), sym, 650))                                # the other strategy has 650 of yesterday
    BOOK[sym], real, day0 = 650, K.positions, at(DAY, "00:00")

    def positions():
        rows_ = real()
        for p in rows_["net"]:
            day = [n for t, s, n in K.fills if s == p["tradingsymbol"] and day0 <= t <= CLOCK.t - K.lag]
            p.update(day_buy_quantity=sum(n for n in day if n > 0), day_sell_quantity=-sum(n for n in day if n < 0))
        return rows_
    K.positions = positions
    seconds(35)
    wing(K, sym, 260, side="SELL")                                                 # …and sells 260 of them; its book says 390, which is right
    seconds(40)
    px = moves(.95)
    in_kite(K, sym, "SELL", 650)
    seconds(15)
    if m.pos is not None:
        leave("15:01")
    out(m)
    r = first()
    check("TC-STRK-0260", "another strategy holds 650 of yesterday and has sold 260 of them today; the user sells Ember's 650 in Kite: no order of Ember touches the 390 that are left, and Ember's trade is booked at the price got in Kite", K.account(sym) == 390 and own(sym) == [("BUY", 650)]
          and (r["state"], r["exit_price"]) == ("CLOSED", px), (K.account(sym), r["state"], r["exit_price"], px, state()))


def own_stop_known():
    print("the trade's own stop order has fired (review of the change)")
    got = {}
    for shared in (False, True):
        for what in ("raised in Kite", "raised, and the list of stop orders 20 s behind", "raised, and the list of stop orders fails for 12 s", "orders fail once", "raised, sells in two parts, and the list of stop orders fails for 12 s"):
            K, m, e, sym = begin()
            if shared:
                wing(K, sym)
            seconds(45)
            g = next(x for x in K.active() if x["condition"]["tradingsymbol"] == sym)
            up = g["condition"]["trigger_values"][0]
            if "raised" in what:                                                   # the user has edited the stop order
                up = round(m.pos.entry_px * .97, 1)
                moves(.975)
                g["condition"]["trigger_values"], g["orders"][0]["price"] = [up], round(up / 1.05, 1)
                seconds(20)
            K.gtt_late = 20 if "behind" in what else 0
            if "fails" in what:
                K.gtt_blind = True
                C.EVENTS.append((CLOCK.t + 12, lambda K=K: setattr(K, "gtt_blind", False)))
            if "orders fail" in what:
                fails_once(K, "orders", g, 2)
            if "parts" in what:
                K.gtt_fill = 260
                C.EVENTS.append((CLOCK.t + 14, lambda K=K, up=up: K.fill(K.book[-1], None, up)))
            K.fire(g, up)
            out(m, 100)
            r = first()
            seconds(200 if not shared else 100)
            got[shared, what] = (r["state"], r["exit_reason"] == "SL" or "fails" in what, near(r["exit_price"], next(o["average_price"] for o in K.book if o["order_id"] == g["orders"][0]["result"]["order_result"]["order_id"])), K.account(sym) >= 0, [x for x in own(sym) if x[0] == "SELL"], said("SNX_SOLD_TWICE", "SNX_SHORT"), bool(said("BROKER_FLAT")) and "fails" not in what)
    check("TC-STRK-0261", "Ember's own stop order has fired, and it is not recognised at the first look (the user had raised it in Kite; a list fails or is behind; it sells in two parts), alone in the option and beside another strategy: it is booked once, at its price, no order is sent, and nobody is told that units were sold twice",
          all(v == ("CLOSED", True, True, True, [], [], False) for v in got.values()), {k: v for k, v in got.items() if v != ("CLOSED", True, True, True, [], [], False)})


def not_their_units():
    print("the other strategy has sold and bought again, and Ember's own units are gone without an order (review of the change)")
    K, m, e, sym = begin()
    wing(K, sym)
    seconds(40)
    wing(K, sym, side="SELL")
    seconds(40)
    wing(K, sym)
    seconds(40)
    real, hid, n = K.orders, {}, [0]
    K.orders = lambda: [o for o in real() if CLOCK.t >= hid.get(o["order_id"], 0)]

    def lost(K, kw):                                                               # filled, its answer is lost, and Zerodha lists it four minutes late
        o = K.new(kw)
        K.fill(o, px=90.0)
        n[0] += 1
        if n[0] > 1:
            return C.Answer(200, {"order_id": o["order_id"]})
        hid[o["order_id"]] = CLOCK.t + 240
        CLOCK.t += 10
        raise C.ZE.requests.exceptions.ReadTimeout("read timed out")
    HOW["SELL"] = lost
    leave("15:01")
    out(m, 400)
    HOW.clear()
    a = (K.account(sym), own(sym), first()["state"])
    m.cfg_fn = lambda: dict(trade_execution_mode="PAPER")
    seconds(200)
    check("TC-STRK-0262", "another strategy has bought 650, sold them and bought 650 again, and its book is right; Ember's sale is filled, but its answer is lost and Zerodha lists it four minutes late: Ember does not sell a second time, so the other strategy's 650 stay, and nothing is reported as sold twice",
          a == (650, [("BUY", 650), ("SELL", 650)], "CLOSED") and K.account(sym) == 650 and not said("SNX_SOLD_TWICE", "SNX_SHORT"), (a, K.account(sym), state()))

    K, m, e, sym = begin()
    wing(K, sym)
    seconds(40)
    wing(K, sym, side="SELL")
    seconds(40)
    wing(K, sym)
    seconds(40)
    in_kite(K, sym, "SELL", 650, tag="ST9999999999ABCDEF")
    seconds(15)
    leave("15:01")
    out(m, 300)
    check("TC-STRK-0263", "the same, and Ember's 650 were sold by an order that carries a tag of the app which this app does not know: the other strategy's 650 stay, and Ember's trade is closed in the book", K.account(sym) == 650 and own(sym) == [("BUY", 650)] and first()["state"] == "CLOSED", (K.account(sym), own(sym), state()))

    got = {}
    for late in (150, 400):
        K, m, e, sym = begin()
        wing(K, sym)
        seconds(35)
        wing(K, sym, side="SELL")
        seconds(5)
        wing(K, sym)
        seconds(40)
        wing(K, sym, side="SELL", booked=False)
        book_later(sym, 0, late)
        seconds(2)
        leave("15:01")
        out(m, 300)
        got[late] = (K.account(sym), own(sym), first()["exit_reason"])
    check("TC-STRK-0264", "another strategy has bought and sold 650 twice, and after the second sale its book still lists them for 150 or 400 seconds: today's orders show that they are gone, so Ember's own 650 are sold after two minutes at the most", all(v == (0, [("BUY", 650), ("SELL", 650)], "EOD") for v in got.values()), got)


def free_again():
    print("the trade is over by a sale by hand: the strategy may buy again, and the message says so (DEF-440)")
    more = lambda name: f" {name} buys again at the next signal; set {name} to PAPER if you do not want that."      # noqa: E731
    got = {}
    for how in ("LIVE", "PAPER", "KILL", "260 of 650"):
        K, m, e, sym = begin()
        moves(.95)
        if how == "PAPER":
            e.flat.update(trade_execution_mode="PAPER")
        elif how == "KILL":
            m.kill_pressed()                                                       # (pressed; its own sale has not begun yet)
        in_kite(K, sym, "SELL", 260 if how == "260 of 650" else 650)
        seconds(15)
        got[how] = (m.pos is None, K.account(sym), own(sym), [(x.endswith("sends no order." + more("Ember")), "buys again" in x) for x in said("BROKER_FLAT")])
        m.kill_pressed(False)
    check("TC-STRK-0337", "the user sells Ember's 650 units in Kite while Ember is on LIVE: the message says that the trade is booked and no order is sent, and also that Ember buys again at the next signal unless it is set to PAPER", got["LIVE"] == (True, 0, [("BUY", 650)], [(True, True)]), got)
    check("TC-STRK-0338", "the same when Ember is on PAPER already, or KILL is running: nothing is said of buying again, for no real buy would follow; and when only 260 of the 650 are sold the trade goes on, so nothing is said of it either",
          all(got[x] == (True, 0, [("BUY", 650)], [(False, False)]) for x in ("PAPER", "KILL")) and got["260 of 650"][:2] == (False, 390) and not any("buys again" in x[1] for x in ALERTS), got)

    K, m, e, _ = C.chain()                                                         # (as in sphinx_too)
    BOOK.clear()
    BT.LEDGER.clear()
    sym = C.SYM

    def buy(x):
        m.open_trade(symbol=x, token=C.TOK[x], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)

    buy(sym)

    def goes_on(s):
        for _ in range(s):
            C.happens(CLOCK.t)
            m.follow()
            CLOCK.t += 1
    goes_on(40)
    K.fill(K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=200, price=.05, tag=None)), px=91.0)
    goes_on(15)
    a = (m.pos is None, [x.endswith(more("Sphinx")) for x in said("BROKER_FLAT")], C.sent())
    buy(C.SYM2)
    b = (m.pos is not None and m.pos.symbol == C.SYM2, C.sent())
    BT.LEDGER.clear()
    check("TC-STRK-0339", "the same for Sphinx, whose name stands in its message; and the message is right: the next signal is bought with a real order", a == (True, [True], [("BUY", 200)]) and b == (True, [("BUY", 200), ("BUY", 200)]), (a, b, said("BROKER_FLAT")))


def nothing_special():
    print("the ordinary exit: the look for sales by hand goes through, and the phone waits for the end of the sale")
    faults = lambda: [x for x in E.LOG if "[HOLDINGS][ERR]" in x]                 # noqa: E731
    got = {}
    for other in (0, 650):
        for how in WAYS:
            K, m, e, sym = begin()
            if other:
                wing(K, sym)
            seconds(40)
            leave(how)
            seconds(20)
            got[how, other] = (m.pos, first()["state"], K.account(sym) - other, own(sym), stops(K, sym), faults())
    check("TC-STRK-0340", "nobody has sold anything by hand, and Ember sells at its stop, by the button, at 15:01 and by KILL, alone in the option or beside another strategy's 650: one sale of its 650, and the log shows no fault in reading what is held",
          all(v == (None, "CLOSED", 0, [("BUY", 650), ("SELL", 650)], [], []) for v in got.values()), got)

    got = {}
    for why in ("TARGET", "MANUAL", "TIME", "KILL"):
        K, m, e, _ = C.chain()                                                     # (as in sphinx_too)
        BOOK.clear()
        BT.LEDGER.clear()
        m.open_trade(symbol=C.SYM, token=C.TOK[C.SYM], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)
        for s in range(100):
            C.happens(CLOCK.t)
            m.follow()
            if s >= 60 and m.pos is not None:
                m.close_trade(reason=why, ltp=100.0, again=s > 60)
            CLOCK.t += 1
        got[why] = (m.pos, [(r["state"], r["exit_reason"]) for r in C.rows()], K.account(), C.sent(), len(K.active()), faults())
    check("TC-STRK-0341", "the same for Sphinx at its target, by the button, at its time and by KILL", all(v == (None, [("CLOSED", why)], 0, [("BUY", 200), ("SELL", 200)], 0, []) for why, v in got.items()), got)

    got = {}
    for other in (0, 650):
        K, m, e, sym = begin()
        if other:
            wing(K, sym)
        seconds(40)
        phone = []

        class Phone:
            def __getattr__(self, n, m=m, phone=phone):
                return lambda d: phone.append((n, "not settled" if "no clear answer" in d.get("message", "") else "", m._deep))
        m.notifier = Phone()
        HOW["SELL"] = [C.lost(5), C.at_once]
        leave("the button")
        seconds(60)
        HOW.clear()
        got[other] = ([x for x in phone if x[0] == "notify_critical"], [x for x in phone if x[2]], K.account(sym) - other, own(sym), first()["state"])
    check("TC-STRK-0342", "the sale gets no clear answer, which is an urgent message: also beside another strategy it goes to the phone when the app is through with that step, never in the middle of it; the units are sold once",
          all(v == ([("notify_critical", "not settled", 0)], [], 0, [("BUY", 650), ("SELL", 650)], "CLOSED") for v in got.values()), got)


def main():
    parts = (booked_when_seen, same_seconds, unknown, never_arrived, sphinx_too, seen_by_others, not_settled, not_stored, free_to_buy, order_by_hand, other_stop_fires, stop_comes_late, days_before, book_behind, settled_late, no_gtt_list, users_own_units, own_stop_known, not_their_units, free_again, nothing_special)
    for part in [p for p in parts if not sys.argv[1:] or p.__name__ in sys.argv[1:]]:
        part()
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
