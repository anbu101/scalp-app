#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_orders_rare.py — ── ORDER_FAULTS_20270101 ── (TD-441) TC-EMF-0311…
#
# The rare faults of the order code that Sphinx, Beacon and Ember share (snx_v1/sphinx_orders.py, sphinx_manager.py, execution/broker_truth.py):
#   * sold by hand in Kite within the same seconds in which the app sells, while Zerodha's positions are behind (DEF-429); at what price it is booked (DEF-432)
#   * the positions cannot be read, and another LIVE strategy holds the same option (DEF-433)
#   * two strategies buy the same option in the same moment (DEF-434)
#   * the contract of a real trade has ended while the app was closed (DEF-435)
# and that nothing changes where nobody has sold by hand. The account, the relay and the helpers are those of test_ember_orders.py.
# What must hold in the end is what the ACCOUNT holds. Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/emc/test_ember_orders_rare.py
import shutil
import sys
import threading
import types
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import app.engine.snx_v1.test_sphinx_live as L                                   # noqa: E402


def name_of(self, ix, d, K, side):
    """The made-up market's options under the names that Zerodha gives them: SENSEX26DEC86100PE for the last expiry of a month, NIFTY2710525850PE for the others."""
    e = self.expiry(ix, d)
    code = f"{e:%b}".upper() if (e + timedelta(days=7)).month != e.month else f"{'123456789OND'[e.month - 1]}{e:%d}"
    return f"{ {'S': 'SENSEX', 'N': 'NIFTY', 'B': 'BANKNIFTY'}[ix]}{e:%y}{code}{K:.0f}{L.core.SIDES[side]}"


next(c for c in vars(L).values() if isinstance(c, type) and "sym" in vars(c)).sym = name_of      # (before the others: they make their lists from it)
from app.engine.emc.test_ember_orders import (ALERTS, BT, C, CLOCK, CUR, E, FAILS, FIRST, FRI, HOW, T, THU, at, check, closed, codes, core, hhmm, in_kite, live,   # noqa: E402
                                              mm, next_day, only, price, rows, run, sent, start, state)
from app.engine.snx_v1.sphinx_manager import SphinxManager                       # noqa: E402

OTHER = "ST0123456789ABCDEF"                                                     # the tag of an order that another strategy of the app has sent
ALONE = {"its stop": "SL", "the button": "MANUAL", "15:01": "EOD", "KILL": "KILL"}


def leave(how):
    """The trade has to go now."""
    m = CUR["m"]
    if how == "its stop":
        price(m.pos.symbol, round(m.pos.sl - 1, 2))
    elif how == "the button":
        m.close_by_hand()
    elif how == "KILL":
        m.close_trade(reason="KILL", again=True)
    else:
        m.pos.leaving = "EOD"


def moves(to):
    """The option trades at so many times its buying price from now on. -> that price"""
    m = CUR["m"]
    px = round(m.pos.entry_px * to, 1)
    price(m.pos.symbol, px)
    return px


def seconds(n):
    run(CUR["e"], CLOCK.t, CLOCK.t + n)


def orders_of(sym):
    return [(o["transaction_type"], o["quantity"], bool(o["tag"])) for o in CUR["z"].book if o["tradingsymbol"] == sym]


def near(a, b):
    return a is not None and abs(a - b) < .011


# ───────────────────────────── sold by hand in the same seconds (DEF-429), and its price (DEF-432) ─────────────────────────────
def same_seconds():
    print("sold by hand in Kite in the same seconds in which the app sells")
    for ix, (d, t, part) in FIRST.items():
        unit, got = 10 * T.LOT[ix], {}
        for how in ALONE:
            for before, lag in ((1, 5), (3, 20), (12, 28)):
                K, m, e = start(d, core.hm(mm(t) + 2), fires=False, **only(part))
                sym, K.lag = m.pos.symbol, lag
                px = moves(.95)
                in_kite(K, sym, "SELL", unit)
                seconds(before)
                moves(.9)
                leave(how)
                seconds(90)
                r = rows()[0]
                got[how, before, lag] = (K.account(sym), sent(), r["state"], r["exit_price"] == px, r["exit_reason"], sorted(set(codes()) - {"BROKER_FLAT"}))
        bad = {k: v for k, v in got.items() if v != (0, [("BUY", unit)], "CLOSED", True, ALONE[k[0]] if k[0] in ("KILL", "the button") else "BROKER_FLAT", [])}
        check("TC-EMF-0311", f"{E.EN.SAY[ix]}: the user sells the {unit} units in Kite, and 1 to 12 seconds later Ember has to sell them too (its stop, the button, 15:01, KILL) while Zerodha's positions still show them: no second sale is sent, the "
              "account ends flat, and the trade is booked at the price got in Kite, not at the later one", not bad, bad)

    d, t, part = FIRST["N"]
    got = {}
    for how in ALONE:
        for lag in (0, 20):
            K, m, e = start(d, "10:12", fires=False, **only("trend"))
            sym, K.lag = m.pos.symbol, lag
            px = moves(.95)
            in_kite(K, sym, "SELL", 260)
            seconds(2)
            moves(.9)
            leave(how)
            seconds(90)
            r = rows()[0]
            own = [o for o in K.book if o["transaction_type"] == "SELL" and o["tag"]]
            got[how, lag] = (K.account(sym), sent(), r["state"], len(own) == 1 and near(r["exit_price"], (260 * px + 390 * own[0]["average_price"]) / 650), r["exit_reason"])
    check("TC-EMF-0312", "the user has sold 260 of the 650 units: only the other 390 are sold by the app, whether Zerodha's positions are up to date or 20 seconds behind, and the trade's price is made of both sales",
          all(v == (0, [("BUY", 650), ("SELL", 390)], "CLOSED", True, ALONE[k[0]]) for k, v in got.items()), got)

    got = {}
    for lag in (0, 20):
        K, m, e = start(d, "10:12", fires=False, **only("trend"))
        sym, K.lag = m.pos.symbol, lag
        want = 0.0
        for n, to in ((195, .85), (455, 1.0)):
            want += n * moves(to) / 650
            in_kite(K, sym, "SELL", n)
            seconds(1)
        moves(1.1)
        leave("15:01")
        seconds(90)
        r, said = rows()[0], [x[1] for x in ALERTS if x[0] == "BROKER_FLAT"]
        got[lag] = (K.account(sym), sent(), near(r["exit_price"], want), len(said) == 1 and "sold in Kite" in said[0] and f"{want:,.2f}" in said[0] and "not known" not in said[0])
    check("TC-EMF-0313", "sold in Kite with two orders at two prices: the trade is booked at their average, and the text names that price and does not ask the user to take it from Kite", all(v == (0, [("BUY", 650)], True, True) for v in got.values()), (got, ALERTS))

    got = {}
    for lag in (0, 10, 20):
        for before in (1, 8):
            K, m, e = start(d, "10:12", fires=False, **only("trend"))
            sym, K.lag = m.pos.symbol, lag
            in_kite(K, sym, "BUY", 130, tag=OTHER)
            BT.LEDGER.register("TMA_V2", lambda sym=sym: {sym: 130})
            seconds(35)
            px = moves(.95)
            in_kite(K, sym, "SELL", 650)
            seconds(before)
            price(sym, round(m.pos.sl - 1, 2))
            seconds(60)
            r = rows()[0]
            got[lag, before] = (K.account(sym), sent(), r["state"], r["exit_price"] == px, [x for x in codes() if x not in ("BROKER_FLAT", "GTT_CANCEL_FAIL", "SNX_NOT_THERE")])
    check("TC-EMF-0314", "the same while another LIVE strategy holds 130 units of the option: not one of them is sold, and Ember's trade is booked at the price got in Kite as soon as Zerodha's positions show that sale",
          all(v == (130, [("BUY", 650)], "CLOSED", True, []) for v in got.values()), got)

    got = {}
    for lag in (0, 20):
        for when in ("after the app's buy", "before it"):
            K, m, e = start(d, "10:09" if when == "before it" else "10:12", fires=False, **only("trend"))
            sym = m.pos.symbol if m.pos else M_SYM[0]                              # (the option that this signal buys every time)
            in_kite(K, sym, "BUY", 130)                                            # the user's own units, bought by hand
            if when == "before it":
                run(e, CLOCK.t, at(d, "10:12"))
            M_SYM[:] = [sym]
            seconds(40)
            K.lag = lag
            in_kite(K, sym, "SELL", 130)                                           # …and sold again
            seconds(2)
            leave("its stop")
            seconds(60)
            got[lag, when] = (K.account(sym), sent(), m.pos is None and rows()[0]["exit_reason"], [x for x in codes() if x != "GTT_CANCEL_FAIL"])
    check("TC-EMF-0315", "the user has units of the same option of their own, bought in Kite, and sells just those: Ember still sells its 650, no more and no less",
          all(v == (0, [("BUY", 650), ("SELL", 650)], "SL", []) for v in got.values()), got)


M_SYM = [None]


def no_change():
    print("where nobody has sold by hand")
    d, t, part = FIRST["N"]
    got = {}
    for how in ALONE:
        K, m, e = start(d, "10:12", fires=False, **only("trend"))
        sym, K.lag = m.pos.symbol, 20
        real, asked = K.orders, []
        K.orders = lambda: (asked.append(CLOCK.t), real())[1]
        t0, K.blind = CLOCK.t, how == "15:01"                                      # (once with a list of orders that cannot be read)
        C.EVENTS.append((CLOCK.t + 75, lambda K=K: setattr(K, "blind", False)))
        leave(how)
        seconds(120)
        r = rows()[0]
        got[how] = (K.account(sym), orders_of(sym), r["exit_reason"], not m.minus)
    check("TC-EMF-0316", "nobody else has touched the option: one sale of 650, also while the positions are 20 seconds behind, and also when Zerodha's list of orders cannot be read at that moment",
          all(v == (0, [("BUY", 650, True), ("SELL", 650, True)], ALONE[k], True) for k, v in got.items()), (got, state()))

    K, m, e = start(FRI, "10:12", fires=False, **only("trend"))
    sym = m.pos.symbol
    next_day(older=True)
    K, m, e = start(FRI, "09:15", keep=True, fires=False, **only("trend"))         # a real trade of the session before
    a = m.pos is not None and m.pos.carried
    K.lag = 20
    run(e, CLOCK.t, at(FRI, "09:15", 57))
    px = moves(.95)
    in_kite(K, sym, "SELL", 650)
    run(e, CLOCK.t, CLOCK.t + 2)
    moves(.9)
    run(e, CLOCK.t, at(FRI, "09:20"))
    r = rows()[0]
    check("TC-EMF-0317", "a trade of the day before is sold in Kite three seconds before the app sells it at 09:16: nothing is sent, and the price got in Kite is booked", a and K.account(sym) == 0 and sent() == [("BUY", 650)]
          and (r["state"], r["exit_price"], r["exit_reason"]) == ("CLOSED", px, "BROKER_FLAT"), (a, K.account(sym), state(), closed(rows()), r["exit_price"]))

    K, m, e = start(FRI, "10:12", fires=False, how={"SELL": C.refused("InputException", 422, 400)}, **only("trend"))
    sym, K.lag = m.pos.symbol, 20
    px = moves(.95)
    in_kite(K, sym, "SELL", 260)
    seconds(2)
    moves(.9)
    leave("the button")
    seconds(3)
    part1 = (m.pos.sold_units, K.account(sym))
    K, m, e = start(FRI, hhmm(CLOCK.t + 60), since=hhmm(CLOCK.t), keep=True, fires=False, **only("trend"))
    HOW.clear()
    K.lag = 20
    seconds(90)
    r, own = rows()[0], [o for o in K.book if o["transaction_type"] == "SELL" and o["tag"]]
    check("TC-EMF-0318", "260 of 650 were sold in Kite, the sale of the rest is refused, and the app is started again: what was counted once is not counted again, the other 390 are sold, and both prices are in the trade",
          part1 == (260, 390) and K.account(sym) == 0 and sent()[-1] == ("SELL", 390) and len(own) == 1 and near(r["exit_price"], (260 * px + 390 * own[0]["average_price"]) / 650), (part1, state(), r["exit_price"]))


# ───────────────────────────── the positions cannot be read (DEF-433) ─────────────────────────────
def unreadable():
    print("the positions cannot be read at the exit, and another strategy holds the option too")
    d, t, part = FIRST["N"]

    def dark(K, s):
        real, until = K.positions, CLOCK.t + s

        def positions():
            if CLOCK.t < until:
                raise RuntimeError("positions: 502")
            return real()
        K.positions = positions
    got = {}
    for sold in (650, 260, 0):
        for older in (False, True):
            K, m, e = start(d, "10:12", fires=False, **only("trend"))
            sym = m.pos.symbol
            in_kite(K, sym, "BUY", 130, tag=OTHER)
            if older:                                                              # the other strategy has bought it on the day before: today's orders do not show it
                K.book.pop()
            BT.LEDGER.register("TMA_V2", lambda sym=sym: {sym: 130})
            seconds(35)
            px = moves(.95)
            if sold:
                in_kite(K, sym, "SELL", sold)
            seconds(2)
            moves(.9)
            dark(K, 25)
            t0 = CLOCK.t
            leave("the button")
            seconds(90)
            r = rows()[0]
            own = [o for o in K.book if o["transaction_type"] == "SELL" and o["tag"]]
            px = (sold * px + sum(o["quantity"] * o["average_price"] for o in own)) / 650
            got[sold, older] = (K.account(sym), sum(o["quantity"] for o in own), r["state"], near(r["exit_price"], px), r["exit_time"] is not None and r["exit_time"] - t0 <= (3 if not sold else 60))
    check("TC-EMF-0319", "the other strategy's 130 units stay, whatever was sold in Kite (all 650, 260, nothing) and whether the 130 were bought today or the day before; with nothing sold by hand Ember's 650 are sold at once, not when the positions can be read again",
          all(v == (130, 650 - k[0], "CLOSED", True, True) for k, v in got.items()), got)


# ───────────────────────────── two strategies in the same moment (DEF-434) ─────────────────────────────
def same_moment():
    print("two strategies choose the same option in the same moment")
    got = {}
    for first in ("EMC_V1", "SNX_V1"):
        K, m, e = start(THU, "09:19", **only("morning"))
        sym = M_OPT(THU)
        sent_by = []

        def taker(sid):
            def place_buy(symbol, token, qty, **k):
                sent_by.append(sid)
                raise RuntimeError("INVALID_TEST: this stand-in sends nothing")
            return types.SimpleNamespace(place_buy=place_buy, place_market_sell=None, get_order_fill=None, cancel_order=None, get_open_positions_or_none=lambda: [], get_orders=lambda: [])
        m.executor = taker("EMC_V1")
        sp = SphinxManager(taker("SNX_V1"), cfg_fn=lambda: {"trade_execution_mode": "LIVE", "lots": 1}, clock=CLOCK, sleep=lambda s: None)
        for x in (m, sp):
            x._no_order = lambda symbol: False
        who = {"EMC_V1": m, "SNX_V1": sp}
        one, two = who[first], who["SNX_V1" if first == "EMC_V1" else "EMC_V1"]
        b = lambda: {"symbol": sym, "qty": 200, "token": 1, "sig_ts": int(CLOCK.t), "side": "PE", "leg": "morning", "lot_size": 20, "stop": .3, "target": None}      # noqa: E731
        real, threads, busy = BT.LEDGER.holders, [], [False]

        def holders(symbol, me=None, booked=False, one=one, two=two, real=real):
            out = real(symbol, me, booked)
            if me == one.SID and not busy[0]:                                      # the first has just been told that nobody holds it: now the other asks and claims
                busy[0] = True
                threads.append(threading.Thread(target=lambda: two._buy_live(b())))
                threads[0].start()
                threads[0].join(.5)
            return out
        BT.LEDGER.holders = holders
        try:
            one._buy_live(b())
        finally:
            del BT.LEDGER.holders
        threads[0].join(10)
        got[first] = (sent_by, [x for x in BT.LEDGER.snapshot() if x in who])
        BT.LEDGER.clear()
    check("TC-EMF-0327", "Ember and Sphinx find the same Sensex option free in the same half second: only one of them buys it, the other's signal is skipped", all(len(v[0]) == 1 and len(v[1]) == 1 for v in got.values()), got)

    K, m, e = start(THU, "09:19", **only("morning"))
    sym = M_OPT(THU)
    a = (BT.open_claim(sym, "EMC_V1", "BUY", 200, alone=True), BT.open_claim(sym, "EMC_V1", "BUY", 200, alone=True), BT.open_claim(sym, "TMA2_V1", "BUY", 130),
         BT.open_claim(sym, "SNX_V1", "BUY", 200, alone=True), BT.open_claim(sym, "TMA2_V1", "SELL", 130))
    BT.LEDGER.clear()
    check("TC-EMF-0328", "the strategy that has claimed it may ask again; a seller that only adds a bought wing beside it is let through as before; the next one that wants the option for itself is told who holds it; the opposite side stays refused",
          a[:3] == (None, None, None) and a[3] is not None and "EMC_V1" in a[3] and "TMA2_V1" in a[3] and "holds it on the same account" in a[3] and a[4] is not None, a)


def M_OPT(d):
    """A Sensex option of that day."""
    return next(s for s, k in T.KEY_OF.items() if k[0] == "S" and k[1] == E.M.expiry("S", d) and k[3] == 1)


# ───────────────────────────── the contract has ended (DEF-435) ─────────────────────────────
def ended():
    print("the contract of a real trade has ended while the app was closed")
    strike = lambda s: T.KEY_OF[s][2]                                             # noqa: E731
    last = E.M.ix[("S", THU)][345:375, 3]                                          # Sensex's minutes 15:00 to 15:29 of its expiry day
    for name in ("the sale failed until the end", "the app was closed at 10:00"):
        for side in ("worthless", "worth something"):
            K, m, e = start(THU, "09:21", fires=False, **only("morning"))
            sym = m.pos.symbol
            paid = m.pos.entry_px
            if side == "worthless":
                run(e, CLOCK.t, at(THU, "09:22"))
            if name[:3] == "the" and "failed" in name:
                HOW["SELL"] = C.refused("InputException", 422, 400)
                run(e, CLOCK.t, at(THU, "15:52"))
                HOW.clear()
            else:
                run(e, CLOCK.t, at(THU, "10:00") if m.pos else CLOCK.t)
            held = m.pos is not None
            next_day()
            for g in K.gtts:
                g["status"] = "deleted"                                            # (Zerodha takes the stop orders of an ended contract off)
            K.fills.clear()                                                        # …and the option out of the positions
            shift = -1500.0 if side == "worthless" else 1500.0
            real = T.FakeKite.historical_data

            def moved(self, instrument_token, from_date, to_date, interval, oi=False, real=real, shift=shift):
                out = real(self, instrument_token, from_date, to_date, interval, oi)
                return [dict(r, close=r["close"] - shift) for r in out] if int(instrument_token) == 265 and from_date.hour == 15 and from_date.minute == 0 else out
            T.FakeKite.historical_data = moved
            try:
                K, m, e = start(FRI, "09:25", keep=True, fires=False, **only("morning"))
            finally:
                T.FakeKite.historical_data = real
            r = rows()[0]
            want = max(.05, round(max(0.0, strike(sym) - (float(last.mean()) - shift)), 2))
            said = [x for x in ALERTS if sym in x[1] and x[0] not in ("GTT_FAIL", "BROKER_UNREADABLE")]      # (its stop order is gone, and Kite gives no price for it)
            check("TC-EMF-0329" if "failed" in name else "TC-EMF-0330", f"{name}; the Sensex put was {side} at the end: the next morning it is booked at what the exchange paid for it ({want:,.2f}, from Sensex's average of 15:00 to 15:30), not at its buying "
                  f"price ({paid:,.2f}), at 15:30 of its last day, and it is said; no order is sent", held and (r["state"], r["exit_reason"]) == ("CLOSED", "EXPIRED") and abs(r["exit_price"] - want) < .011 and r["exit_time"] == at(THU, "15:30")
                  and len(said) == 1 and "exchange" in said[0][1] and "STILL BE OPEN" not in said[0][1] and m.pos is None and [s for _, s, _ in CUR["sent"]].count("BUY") == 1 and CLOCK.t > at(FRI, "09:20"), (held, r["exit_price"], want, closed(rows()), said, state()))

    K, m, e = start(THU, "09:25", fires=False, **only("morning"))
    sym, paid = m.pos.symbol, m.pos.entry_px
    next_day()
    for g in K.gtts:
        g["status"] = "deleted"
    K.fills.clear()
    real = T.FakeKite.historical_data

    def nothing(self, instrument_token, from_date, to_date, interval, oi=False):
        if int(instrument_token) == 265 and (interval == "day" or from_date.hour == 15):
            raise RuntimeError("Gateway timeout")
        return real(self, instrument_token, from_date, to_date, interval, oi)
    T.FakeKite.historical_data = nothing
    try:
        K, m, e = start(FRI, "09:25", keep=True, fires=False, **only("morning"))
    finally:
        T.FakeKite.historical_data = real
    r, said = rows()[0], [x for x in ALERTS if sym in x[1]]
    check("TC-EMF-0331", "the same, and Sensex's prices of that day cannot be read: booked at the buying price as before, with the words that the price is not known and the result has to be taken from Kite", (r["state"], r["exit_price"]) == ("CLOSED", round(paid, 2))
          and r["exit_reason"] != "EXPIRED" and said and "not known" in said[-1][1] and "Kite" in said[-1][1], (r["exit_price"], paid, closed(rows()), said))

    from app.trading import expired_settle as ES
    import app.utils.market_hours as MH
    keep, MH.is_trading_day = MH.is_trading_day, lambda d=None: d.weekday() < 5 and d not in (date(2027, 1, 26), date(2026, 10, 20))
    try:
        a = {s: ES.expiry_of(s) for s in ("NIFTY2710526000PE", "SENSEX2710778000CE", "SENSEX26DEC85000PE", "NIFTY27JAN26000CE", "BANKNIFTY27FEB59000CE", "NIFTY26O2025000PE", "NIFTY26D2225000PE", "INFY27JAN1500CE", "NIFTY27JANFUT", "", None)}
    finally:
        MH.is_trading_day = keep
    check("TC-EMF-0332", "the last day of a contract from its name: the weekly ones say it, a monthly one ends on the month's last Tuesday (NIFTY, BankNifty) or Thursday (Sensex), a day earlier when that is a holiday; anything else is not told",
          a == {"NIFTY2710526000PE": date(2027, 1, 5), "SENSEX2710778000CE": date(2027, 1, 7), "SENSEX26DEC85000PE": date(2026, 12, 31), "NIFTY27JAN26000CE": date(2027, 1, 25), "BANKNIFTY27FEB59000CE": date(2027, 2, 23),
                "NIFTY26O2025000PE": date(2026, 10, 20), "NIFTY26D2225000PE": date(2026, 12, 22), "INFY27JAN1500CE": None, "NIFTY27JANFUT": None, "": None, None: None}, a)


# ───────────────────────────── an order by hand that still works, and a list with a strange value ─────────────────────────────
def by_hand_in_part():
    print("an order by hand in Kite that is filled in part and still works")
    d, got = FIRST["N"][0], {}
    for case in ("the rest fills", "the rest fills, positions 20 s behind", "the app is started again"):
        K, m, e = start(d, "10:12", fires=False, **only("trend"))
        sym = m.pos.symbol
        px = moves(.95)
        o = K.new(dict(tradingsymbol=sym, transaction_type="SELL", quantity=650, price=0.05, tag=None))
        K.fill(o, 260)
        seconds(40)
        K.lag = 20 if "behind" in case else 0
        HOW["SELL"] = C.refused("MarginException", 422, 400)                       # (the units are bound by the user's order)
        leave("the button")
        seconds(3)
        HOW.clear()
        if "again" in case:
            K, m, e = start(d, hhmm(CLOCK.t + 60), since=hhmm(CLOCK.t), keep=True, fires=False, **only("trend"))
            seconds(60)
        else:
            K.fill(o)
            seconds(60)
        r = rows()[0]
        got[case] = (K.account(sym), r["state"], m.pos is None, "SNX_SHORT" in codes(), o["status"] if "again" in case else r["exit_price"] == px)
    check("TC-EMF-0335", "the user's order in Kite for 650 has sold 260 and still works, and the sale of the other 390 is refused: when that order sells the rest, the trade is closed at its price and no second sale is sent; "
          "after a restart the app leaves that order alone and sells the 390", list(got.values()) == [(0, "CLOSED", True, False, True)] * 2 + [(0, "CLOSED", True, False, "OPEN")], got)

    got = {}
    for what, v in (("filled_quantity", "65.0"), ("average_price", "n/a")):
        K, m, e = start(d, "10:12", fires=False, **only("trend"))
        sym = m.pos.symbol
        in_kite(K, sym, "BUY", 65)
        in_kite(K, sym, "SELL", 65)
        seconds(40)
        K.book[-1][what] = v
        leave("the button")
        seconds(60)
        got[what] = (K.account(sym), rows()[0]["state"])
    check("TC-EMF-0336", "a value in Zerodha's list of orders that cannot be read as a number never holds up a sale: the app sells what the positions show", all(v == (0, "CLOSED") for v in got.values()), got)


# ───────────────────────────── Sphinx, whose code this is ─────────────────────────────
def sphinx_too():
    print("the same for Sphinx")
    K, m, e, _ = C.chain()
    m.open_trade(symbol=C.SYM, token=T.TOK[C.SYM], side="CE", leg="break", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=.25, lot=20)
    held, paid = m.pos is not None and m.pos.qty == K.account() == 200, C.rows()[0]["entry_price"]
    K.fills.clear()
    K.book.clear()
    for g in K.gtts:
        g["status"] = "deleted"
    BT.reset_app_orders()
    K, m, e, _ = C.chain(keep=True, t0="15:50", t1="15:51")
    C.run(e, at(FRI, "09:05"), at(FRI, "09:25"))
    r, last = C.rows()[0], E.M.ix[("S", THU)][345:375, 3]
    want = max(.05, round(max(0.0, float(last.mean()) - T.KEY_OF[C.SYM][2]), 2))
    check("TC-EMF-0334", f"Sphinx: a real option whose contract ended the evening before is booked at what the exchange paid for it ({want:,.2f}, bought at {paid:,.2f}), at 15:30 of that day, and no order is sent", held
          and (r["state"], r["exit_reason"]) == ("CLOSED", "EXPIRED") and abs(r["exit_price"] - want) < .011 and r["exit_time"] == at(THU, "15:30") and [x[0] for x in C.sent()] == ["BUY"] and m.pos is None,
          (held, r["exit_price"], want, r["exit_reason"], C.sent(), ALERTS[-4:]))


# ───────────────────────────── what is left as it is, and who says it ─────────────────────────────
def left_as_it_is():
    print("what the order code does not say, the broker check does")
    import app.recon.recon_core as RC
    d, t, part = FIRST["N"]
    K, m, e = start(d, "10:12", fires=False, **only("trend"))
    sym = m.pos.symbol
    in_kite(K, sym, "BUY", 1300, tag=OTHER)
    BT.LEDGER.register("TMA_V2", lambda: {sym: 1300})
    seconds(35)
    K.lag = 20
    m.close_by_hand()
    in_kite(K, sym, "SELL", 650)                                                   # by hand, in the half second after the app's order was sent: nobody can know it before
    seconds(200)
    quiet = [x for x in codes() if x in ("SNX_SHORT", "SNX_SOLD_TWICE")]
    keep = {k: getattr(RC, k) for k in ("app_book", "zerodha_strategies", "any_live_mode", "connect", "_alert", "settling", "trading_day")}
    told, db = [], T.TMP / "recon_rare.db"
    RC.db_path = lambda: db
    later = {m.pos.symbol: m.pos.qty} if m.pos is not None else {}               # (Ember has bought another option since)
    RC.app_book = lambda sids, legs_out=None: ({sym: 1300, **later}, {sym: {"TMA_V2": 1300}, **{s: {"EMC_V1": n} for s, n in later.items()}}, [])
    RC.zerodha_strategies, RC.any_live_mode, RC._alert, RC.settling, RC.trading_day = (lambda: ["EMC_V1", "TMA_V2"]), (lambda s: True), (lambda text, *a, **k: told.append(text)), (lambda k, now: set()), (lambda d: True)
    RC._STATE.update(pending={}, last=None, vpending={})
    try:
        t0 = CLOCK.t
        for i in range(4):
            RC.run_once(int(t0 + 45 * i), kite=K)
            if told:
                break
    finally:
        for k, f in keep.items():
            setattr(RC, k, f)
    check("TC-EMF-0333", "a double sale that the units of another strategy hide (1,300 of theirs, 650 are left): the order code sees no minus; the broker check, which compares the books of all strategies with the account every 45 seconds, says it at its second look",
          quiet == [] and K.account(sym) == 650 and len(told) == 1 and sym in told[0] and "650" in told[0].replace(",", "") and i == 1, (quiet, K.account(sym), told, i))


def main():
    for part in (by_hand_in_part, ended, sphinx_too, left_as_it_is, same_seconds, no_change, unreadable, same_moment):
        part()
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
