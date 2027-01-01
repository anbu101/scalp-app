#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_orders.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0250…
#
# Ember's real orders through the app's own code, end to end: EmberEngine -> EmberManager (Sphinx's order handling) -> StrategyExecutor ->
# ExecutionRouter -> ZerodhaOrderExecutor -> relay (its HTTP is a stand-in) -> a stand-in for Zerodha with orders, stop orders, fills and positions.
# The market is the made-up one of test_ember_live.py with NIFTY's and Sensex's expiry days, the account that of Sphinx's test_sphinx_orders_chain.py,
# which tests the order handling itself case by case. Here: that Ember's engine, names, ways in and BOTH exchanges go with it.
# What must hold in the end is what the ACCOUNT holds. Throw-away HOME, no network, no broker.
#
#   python3 backend/app/engine/emc/test_ember_orders.py
import asyncio
import json
import shutil
import sqlite3
import sys
import threading
import types
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import app.engine.snx_v1.test_sphinx_orders_chain as C                           # noqa: E402  (its account and relay; imported first: the next line puts Ember's market in place)
import app.engine.emc.test_ember_engine as E                                     # noqa: E402
from app.engine.emc.test_ember_engine import ALERTS, CLOCK, FAILS, FRI, LOG, M, SIDES, T, THU, TUE, at, check, closed, codes, core, hhmm, mm, only, rows, run, wipe  # noqa: E402
import app.engine.emc.emc_runtime as RT                                          # noqa: E402
import app.engine.snx_v1.sphinx_manager as SMG                                   # noqa: E402
import app.execution.strategy_executor as SE                                     # noqa: E402
from app.execution import broker_truth as BT, kill_check as KC, kill_switch as KS, order_notes as ON  # noqa: E402
from app.engine.emc.ember_manager import EmberManager                            # noqa: E402
from app.utils.fo_exchange import fo_exchange, quote_key                         # noqa: E402

ZE, HOW, EVENTS, CUR = C.ZE, C.HOW, C.EVENTS, C.CUR
ZE.requests = types.SimpleNamespace(post=lambda url, json=None, **k: relay(url, json, **k), delete=C.relay_delete, exceptions=ZE.requests.exceptions)
ZE.time = types.SimpleNamespace(sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), time=ZE.time.time, monotonic=ZE.time.monotonic)
ZE.write_audit_log = lambda s: None
SMG.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode"), k.get("strategy_id")))
KS._mode = lambda sid: CUR["m"].mode() if sid == "EMC_V1" else "PAPER"
ON._wall = CLOCK
BT.DB_FALLBACK = True                                                             # (what others hold is read from their open LIVE rows: here from start(others=…))
NOTES = {w: EmberManager._note_file(w) for w in ("buy", "sale", "kill", "stop", "day")}
BODIES, SAID = [], []                                                             # everything the relay was sent / everything the bell got
EXCH = {"N": "NFO", "S": "BFO"}


def relay(url, json=None, **k):
    if "/place_" in url:
        BODIES.append((int(CLOCK.t), url.rsplit("/", 1)[1], dict(json)))
    return C.relay(url, json, **k)


class Account(C.Zerodha):
    """The same account: a position is on its option's exchange, and prices are the market's: an order fills at the price of its moment, or at its limit."""

    def fill(self, o, n=None, px=None):
        super().fill(o, n, (min if o["transaction_type"] == "BUY" else max)(self.ltp(quote_key(o["tradingsymbol"]))[quote_key(o["tradingsymbol"])]["last_price"], o["price"]))

    def positions(self):
        out = super().positions()
        for p in out["net"]:
            p["exchange"] = fo_exchange(p["tradingsymbol"])
        return out

    def ltp(self, k):
        return {k: {"last_price": CUR["fk"].quote([k])[k]["last_price"]}}


def start(day, until, since="09:04", keep=False, fires=True, others=None, how=None, **cfg):
    """The app runs on this account. keep = it is started again: the account, the trade book and its own notes are those of before. fires = Zerodha carries out
    the stop orders. others = {contract: {strategy: units}}: what other LIVE strategies hold. how = what the relay answers, see C.relay."""
    SAID.extend(ALERTS)
    if not keep:
        wipe()
        CUR.update(z=Account(), sent=[], gtt=[])
        HOW.clear(), EVENTS.clear(), BODIES.clear()
    HOW.update(how or {})
    ON._reset_for_tests(), ALERTS.clear(), BT.LEDGER.clear()
    BT._DB_BOOK.update(ts=1e18, who=others or {})
    K = CUR["z"]
    K.fires = fires
    ZE._load_relay_config = lambda: {"relays": [{"url": f"http://{r}", "host": r, "secret": "s", "is_primary": r == "relay-1"} for r in ("relay-1", "relay-2")]}
    ze = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: K, get_data_kite=lambda: K))
    ze._ensure_trading_enabled, ze._get_lot_size, ze.EXIT_TICK_FRESH_S = lambda: None, lambda kite, symbol, qty: T.LOT[T.KEY_OF[symbol][0]], 1e18
    ex = SE.StrategyExecutor("EMC_V1", build=lambda b: C.ExecutionRouter(ze), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=T.TMP / "pin.json")
    m, e, fk = E.build(day, executor=ex, **dict({"trade_execution_mode": "LIVE"}, **cfg))
    SE._is_live = lambda sid: m.mode() == "LIVE"
    CUR.update(m=m, e=e, fk=fk, px=None)
    tick = e.tick

    def with_market(t):
        C.happens(t)
        p = m.pos
        x = fk.quote([quote_key(p.symbol)]).get(quote_key(p.symbol)) if p is not None else None
        if x:
            K.market(p.symbol, x["last_price"])
        tick(t)
    e.tick = with_market
    run(e, at(day, since, 30), at(day, until))
    return K, m, e


def goes_on(until, day=None):
    run(CUR["e"], CLOCK.t, at(day or T.date_of(CLOCK.t), until))


def price(sym, px):
    """The option trades at px from now on (None = the made-up market again)."""
    CUR["fk"].old.pop(sym, None)
    if px is not None:
        CUR["fk"].old[sym] = (px, 5, px)


sent = lambda: [(s, n) for _, s, n in CUR["sent"]]                               # noqa: E731
live = lambda: [(r["trade_class"], r["qty"], r["state"], r["exit_reason"]) for r in rows() if r["trade_mode"] == "LIVE"]      # noqa: E731


def state():
    m, K = CUR["m"], CUR["z"]
    return {"sent": CUR["sent"], "pos": m.pos and (m.pos.symbol, m.pos.qty, m.pos.sold_units, m.pos.leaving), "late": m.late and m.late.get("order"),
            "rows": live(), "alerts": [a[:2] for a in ALERTS][-6:], "gtts": [(g["status"], g["condition"]["trigger_values"]) for g in K.gtts]}


# ───────────────────────────── the cases ─────────────────────────────
def whole_days():
    print("whole days with real orders")
    for d, ix in ((TUE, "N"), (THU, "S"), (FRI, "N")):
        said = []
        for mode in ("PAPER", "LIVE"):
            K, m, e = start(d, "15:31", trade_execution_mode=mode)
            said.append([(r["symbol"], r["trade_class"], hhmm(r["entry_time"]), hhmm(r["exit_time"]), r["exit_reason"], r["qty"], r["lots"]) for r in rows()])
        got, unit, exch = rows(), 10 * T.LOT[ix], EXCH[ix]
        by_gtt = [g["orders"][0]["result"]["order_result"]["order_id"] for g in K.gtts if g["status"] == "triggered"]
        own = [o for o in K.book if o["order_id"] not in by_gtt]
        check("TC-EMF-0250", f"{d:%a %d %b}, a {E.EN.SAY[ix]} day: {len(got)} real trades are the paper trades (option, way in, minutes, reason, {unit} units); every one a LIVE row, one buy and one sale each at Zerodha "
              f"({len(by_gtt)} by its stop order there), and the account ends flat", said[0] == said[1] and got and {r["trade_mode"] for r in got} == {"LIVE"} and K.account(None) == 0 and not sum(f[2] for f in K.fills)
              and [(o["transaction_type"], o["quantity"]) for o in K.book] == [("BUY", unit), ("SELL", unit)] * len(got) and not K.active() and codes() == [], (said, state()))
        orders = [b for _, w, b in BODIES if w == "place_order"]
        stops = [b for _, w, b in BODIES if w == "place_gtt"]
        check("TC-EMF-0251", f"every order and every stop order of that day names {exch}, its option's own exchange, and NRML; the prices lie on steps of 5 paise, a buy at most 1% over the price of the moment",
              len(orders) == len(own) and len(stops) == len(got) and {b["exchange"] for b in orders + stops} == {exch} and {b["product"] for b in orders} | {o["product"] for b in stops for o in b["orders"]} == {"NRML"}
              and all(abs(p / .05 - round(p / .05)) < 1e-6 for b in orders for p in [b["price"]]) and all(1 <= b["price"] / r["entry_price"] < 1.0101 + .05 / r["entry_price"] for b, r in
                                                                                                       zip([b for b in orders if b["transaction_type"] == "BUY"], got)), (orders[:2], stops[:1], got[:1]))
        check("TC-EMF-0252", "the prices in the trade book are those Zerodha gave, in and out", all(any(o["tradingsymbol"] == r["symbol"] and o["transaction_type"] == s and abs(o["average_price"] - r[k]) < 1e-6 for o in K.book)
              for r in got for s, k in (("BUY", "entry_price"), ("SELL", "exit_price"))), got[:2])
        check("TC-EMF-0253", "right after each buy its stop stands at Zerodha as an order: the whole trade, 30% under the price paid; it is taken off again when the trade is sold another way",
              [(s["tradingsymbol"], s["orders"][0]["quantity"], s["orders"][0]["transaction_type"]) for s in stops] == [(r["symbol"], unit, "SELL") for r in got]
              and all(abs(s["trigger_values"][0] - r["entry_price"] * .7) <= .05 for s, r in zip(stops, got)) and len(K.gtts) == len(got), (stops, got))


# a day and its first trade: NIFTY's trend put is bought at 10:10, Sensex's morning put at 09:20
FIRST = {"N": (FRI, "10:10", "trend"), "S": (THU, "09:20", "morning")}


def buys():
    print("a real buy")
    for ix, (d, t, part) in FIRST.items():
        unit = 10 * T.LOT[ix]
        K, m, e = start(d, t, how={"BUY": [C.lost(30), C.at_once]})
        run(e, CLOCK.t, CLOCK.t + 20)
        blind = (m.pos, e.live.hold, m.late is not None, NOTES["buy"].exists())
        run(e, CLOCK.t, CLOCK.t + 60)
        p = m.pos
        held = p and (p.leg, p.qty, abs(p.sl - .7 * p.entry_px) <= .05, abs((p.tp or 0) - (2 * p.entry_px if part == "morning" else 0)) <= .05, hhmm(p.sig_ts), e.live.hold is not None, len(K.active()))
        run(e, CLOCK.t, at(d, "11:40"))
        r = [x for x in rows() if x["trade_class"] == part][:1]
        check("TC-EMF-0254", f"{E.EN.SAY[ix]}: the answer to a buy is lost, the order comes half a minute later and fills. It is not sent twice and nothing else is bought meanwhile; then it is the trade, with its way in, its "
              "signal minute, its stop (at Zerodha too) and its target, and it is sold as the rules say", blind == (None, None, True, True) and held == (part, unit, True, True, core.hm(mm(t) - 1), True, 1)
              and codes()[:2] == ["FILL_TIMEOUT", "SNX_ORDER_SETTLED"] and closed(r)[0][2] == {"N": "XOVER", "S": "SL"}[ix] and K.account(r[0]["symbol"]) == 0 and [o["transaction_type"] for o in K.book if o["tradingsymbol"] == r[0]["symbol"]] == ["BUY", "SELL"]
              and not NOTES["buy"].exists() and e.live.book.count[(part, 1)] == 1, (blind, held, closed(rows()), state()))

        K, m, e = start(d, t, fires=False, how={"BUY": C.rests(unit // 2 // T.LOT[ix] * T.LOT[ix], 150)})
        K.can_cancel = False
        run(e, CLOCK.t, CLOCK.t + 40)
        half = m.pos and (m.pos.qty, m.pos.symbol)
        price(half[1], 1.0)
        run(e, CLOCK.t, CLOCK.t + 20)
        one = (K.account(half[1]), live(), dict(e.live.book.losing))
        run(e, CLOCK.t, CLOCK.t + 200)
        two = [x for x in live() if x[0] == part]
        check("TC-EMF-0255", f"{E.EN.SAY[ix]}: half of a buy fills and is sold at its stop; the other half fills two minutes later and is sold at once. The account is flat, and the day counts one trade that lost, not two",
              half[0] == unit // 2 and one == (0, [(part, unit // 2, "CLOSED", "SL")], {part: 1}) and K.account(half[1]) == 0 and len(two) == 2 and {x[2] for x in two} == {"CLOSED"} and e.live.book.losing[part] == 1
              and e.live.book.count[(part, 1)] == 1, (half, one, two, e.live.book.__dict__, state()))

        K, m, e = start(d, t, how={"BUY": C.refused("MarginException", 422, 400)})
        run(e, CLOCK.t, CLOCK.t + 90)
        no = (rows(), m.pos, m.late, codes())
        HOW.clear()
        run(e, CLOCK.t, at(d, "10:16" if ix == "N" else "10:30"))
        check("TC-EMF-0256", f"{E.EN.SAY[ix]}: Zerodha refuses the buy (too little money): said, nothing is open, nothing is waited for; that signal is not tried again, and the next one is bought", no[:3] == ([], None, None)
              and no[3] == ["BUY_FAIL"] and "Ember" in ALERTS[0][1] + str(m.NAME) and [x[0] for x in live()] == ["trend"] and hhmm(rows()[0]["entry_time"]) > t, (no, closed(rows()), state()))

        K, m, e = start(d, core.hm(mm(t) - 1))
        for sym, key in T.KEY_OF.items():
            if key[0] == ix:
                C.LTPStore.update(sym, 1.0)                                       # (a price of long ago; the order's limit is worked out from the store)
        run(e, CLOCK.t, CLOCK.t + 80)
        b = BODIES[0][2]
        check("TC-EMF-0257", f"{E.EN.SAY[ix]}: an old price the app still has of that option does not set the limit of the order", len(sent()) == 1 and 1 <= b["price"] / rows()[0]["entry_price"] < 1.0101 + .05 / b["price"], (b, rows()))


def sales():
    print("its stop at Zerodha, and a real sale")                                 # (every case of the stop order itself: snx_v1/test_sphinx_stop.py)
    for ix, (d, t, part) in FIRST.items():
        unit = 10 * T.LOT[ix]
        K, m, e = start(d, core.hm(mm(t) + 5))
        p, gtt = m.pos, CUR["gtt"][-1]
        price(p.symbol, round(p.sl - 1, 2))
        run(e, CLOCK.t, CLOCK.t + 40)
        r = rows()[0]
        check("TC-EMF-0258", f"{E.EN.SAY[ix]}: the option falls through its stop: Zerodha sells it with the stop order on {EXCH[ix]}, the app sends no second sale and books Zerodha's price", gtt["exchange"] == EXCH[ix]
              and sent() == [("BUY", unit)] and live() == [(part, unit, "CLOSED", "SL")] and abs(r["exit_price"] - (p.sl - 1)) < .06 and K.account(p.symbol) == 0 and not K.active() and codes() == [], (gtt, r, state()))

        K, m, e = start(d, core.hm(mm(t) + 5))
        sym = m.pos.symbol
        price(sym, 1.0)
        run(e, CLOCK.t, CLOCK.t + 60)
        check("TC-EMF-0274", f"{E.EN.SAY[ix]}: the price falls at once far below the stop: Zerodha's stop order fires but its own limit is not met, so it sells nothing. The app takes that order back and sells the option itself: one sale, the account is flat",
              live() == [(part, unit, "CLOSED", "SL")] and [(o["transaction_type"], o["status"], o["filled_quantity"]) for o in K.book] == [("BUY", "COMPLETE", unit), ("SELL", "CANCELLED", 0), ("SELL", "COMPLETE", unit)]
              and sent() == [("BUY", unit), ("SELL", unit)] and K.account(sym) == 0 and not K.active(), (K.book, state()))

        K, m, e = start(d, core.hm(mm(t) + 1), fires=False, how={"GTT": C.refused("InputException", 422, 400)})
        HOW.pop("GTT")
        run(e, CLOCK.t, CLOCK.t + 60)
        there = len(K.active())
        K.gtt_can_go = False
        price(m.pos.symbol, 1.0)
        run(e, CLOCK.t, CLOCK.t + 60)
        K.gtt_can_go = True
        run(e, CLOCK.t, CLOCK.t + 60)
        check("TC-EMF-0259", f"{E.EN.SAY[ix]}: Zerodha refuses the stop order, takes it later, and at the sale it cannot be taken off for a while: each of that is said, there is one sale, and no stop order is left",
              there == 1 and codes()[:3] == ["GTT_FAIL", "SNX_STOP_BACK", "GTT_CANCEL_FAIL"] and sent() == [("BUY", unit), ("SELL", unit)] and not K.active() and K.account(rows()[0]["symbol"]) == 0, (there, state()))

        K, m, e = start(d, core.hm(mm(t) + 1), fires=False)
        sym = m.pos.symbol
        HOW["SELL"] = [C.refused("InputException", 422, 400)] * 3 + [C.at_once]
        price(sym, 1.0)
        run(e, CLOCK.t, CLOCK.t + 3)
        on = m.pos and m.pos.leaving
        price(sym, None)
        run(e, CLOCK.t, CLOCK.t + 60)
        r = rows()[0]
        lost = m.net_of(r["entry_price"], r["exit_price"], unit, sym) < 0
        check("TC-EMF-0260", f"{E.EN.SAY[ix]}: the sale at the stop is refused, and the price comes back over it: it stays due and is tried until it is through; the day counts it by what it made in the end", on == "SL"
              and live()[0] == (part, unit, "CLOSED", "SL") and K.account(sym) == 0 and sent().count(("SELL", unit)) == 4 and e.live.book.losing == ({part: 1} if lost else {}), (on, lost, e.live.book.losing, state()))


def next_day(older=False):
    """Zerodha's list of orders is empty the next morning. older = everything so far happened one day earlier (a trade of the session before, on a day of the market)."""
    CUR["z"].book.clear()
    if older:
        CUR["z"].fills = [(t - 86400, *x) for t, *x in CUR["z"].fills]
        T.BOOK.execute("UPDATE paper_trades SET candle_ts = candle_ts - 86400, entry_time = entry_time - 86400")
        NOTES["day"].unlink(missing_ok=True)


def last_minutes():
    print("a sale that Zerodha refuses to the end of the day")
    no = C.refused("InputException", 422, 400)
    unsold = lambda: [x[1] for x in ALERTS if x[0] == "SNX_UNSOLD"]              # noqa: E731
    K, m, e = start(THU, "10:12", fires=False, sensex_expiry_on=False, **only("trend"))
    sym = m.pos.symbol
    HOW["SELL"] = no
    run(e, CLOCK.t, at(THU, "15:16"))
    held = m.pos and m.pos.leaving
    before = len(sent())
    run(e, CLOCK.t, at(THU, "15:45"))
    n, said = len(sent()), unsold()
    run(e, CLOCK.t, at(THU, "15:52"))
    after = len(sent())
    HOW.clear()
    next_day()
    K, m, e = start(FRI, "09:15", keep=True, fires=False)
    early = (len(sent()), m.pos is not None)
    run(e, CLOCK.t, at(FRI, "10:12"))
    r = rows()
    check("TC-EMF-0261", "NIFTY, a contract that lives on: tried on until 15:44, then it is said how much is left and when it goes; not sent before the next morning's 09:16, when it is sold; that day trades as any other", held and before > 3
          and n > before and after == n == early[0] and early[1] and len(said) == 1 and "650 units" in said[0] and "sells them on the next trading day" in said[0] and closed(r)[0][2:] == ("XOVER", "09:16")
          and K.account(sym) == 0 and [x["trade_class"] for x in r[1:]] == ["trend"] and e.live.book.count == {("trend", 1): 1}, (held, before, n, after, early, said, closed(r), state()))

    K, m, e = start(THU, "09:21", fires=False, **only("morning"))
    HOW["SELL"] = no
    run(e, CLOCK.t, at(THU, "15:52"))
    said = unsold()
    HOW.clear()
    next_day()
    tries = len(CUR["sent"])                                                     # ── ORDER_FAULTS_20270101 ──
    K, m, e = start(FRI, "09:20", keep=True, fires=False)
    a = [x[:3] for x in ALERTS if x[0] not in ("GTT_FAIL", "BROKER_UNREADABLE")]
    check("TC-EMF-0262", "Sensex, on the day its contract ends: said that the exchange settles it. The next morning the contract is gone: the row is closed as settled by the exchange, that is said, and no order is sent, also when Zerodha still shows the units", len(said) == 1
          and "It expires today" in said[0] and closed(rows())[0][2] == "EXPIRED" and [x[0] for x in a] == ["BROKER_FLAT"] and "exchange has settled" in a[0][1] and len(CUR["sent"]) == tries and m.pos is None and e.phase() == "WAITING", (said, a, closed(rows()), state()))

    K, m, e = start(THU, "10:12", fires=False, sensex_expiry_on=False, **only("trend"))
    sym = m.pos.symbol
    next_day(older=True)
    K, m, e = start(THU, "09:18", keep=True, fires=False)
    a = (e.ix, closed(rows())[0][2:], K.account(sym), {b["exchange"] for _, w, b in BODIES if b["tradingsymbol"] == sym})
    K, m, e = start(THU, "10:12", fires=False, sensex_expiry_on=False, **only("trend"))
    next_day(older=True)
    K, m, e = start(THU, "15:52", keep=True, fires=False, how={"SELL": no})
    said = unsold()
    HOW.clear()
    check("TC-EMF-0263", "a NIFTY option of the day before, on Sensex's day: it is sold at 09:16 on NIFTY's exchange; when that fails all day, the text speaks of the end of its own contract, not of Sensex's", a == ("S", ("EOD", "09:16"), 0, {"NFO"})
          and len(said) == 1 and "sells them on the next trading day" in said[0] and e.ix == "S", (a, said, state()))


def shared():
    print("a contract that another LIVE strategy holds on the same account")
    for ix, (d, t, part) in FIRST.items():
        who, until, sig = ("TMA2_V1", core.hm(mm(t) + 1), mm(t) - 1) if ix == "N" else ("SNX_V1", core.hm(mm(t) + 1), mm(t) - 1)
        for name, wrong in (("out of the chain's answers", {}), ("asked for again: Kite gave no answer in that minute", {"no_quote": (at(d, t), at(d, t, 16))})):
            if wrong and part != "morning":
                continue                                       # (without that minute's option prices there is no trend signal at all)
            got = []
            for _ in range(3):
                had = [x[0] for x in got]
                K, m, e = start(d, core.hm(mm(t) - 1), others={s: {who: 130} for s in had})
                CUR["fk"].__dict__.update(wrong)
                run(e, CLOCK.t, at(d, until))
                r = (rows() or [{"symbol": None, "side": "PE", "candle_ts": 0}])[0]
                k = E.strike(ix, d, sig, SIDES.index(r["side"]), without=had)
                got.append((r["symbol"], M.sym(ix, d, k[0], SIDES.index(r["side"])), sent(), (r["candle_ts"] - E.day0(d)) // 60 - 555, [b["tradingsymbol"] for _, w, b in BODIES if w == "place_order"]))
            own = got[0][0]
            check("TC-EMF-0264", f"{E.EN.SAY[ix]}, the strike chosen {name}: nobody holds {got[0][0]}: bought. {who} holds it: {got[1][0]}. It holds that too: {got[2][0]}. Each time the rule's next strike, one order, the same signal",
                  all(x[0] == x[1] and x[2] == [("BUY", 10 * T.LOT[ix])] and x[3] == sig and x[4] == [x[0]] for x in got) and len({x[0] for x in got}) == 3, got)
        K, m, e = start(d, until, others={own: {who: 130}}, trade_execution_mode="PAPER")
        p = rows()[0]["symbol"]
        said, real = [], BT.open_refused
        BT.open_refused = lambda *a, **k: said.append(a) or real(*a, **k)
        K, m, e = start(d, core.hm(mm(t) - 1))
        BT.LEDGER.register(who, lambda: 1 / 0)
        run(e, CLOCK.t, at(d, until))
        BT.LEDGER.clear()
        BT.open_refused = real
        check("TC-EMF-0265", f"{E.EN.SAY[ix]}: on PAPER the strike is the same whatever {who} holds; and with real orders nothing is bought blind when it cannot be read what {who} holds: said, no order", p == own
              and rows() == [] and sent() == [] and said and said[0][:3] == ("EMC_V1", "BUY", own), (p, own, rows(), said, state()))


def restarts():
    print("the app is closed and started again")
    for ix, (d, t, part) in FIRST.items():
        unit = 10 * T.LOT[ix]
        K, m, e = start(d, core.hm(mm(t) + 5), fires=False)
        old = (m.pos.symbol, m.pos.sl, m.pos.tp, e.live.levels()["index_stop"], K.active()[0]["id"])
        K, m, e = start(d, core.hm(mm(t) + 10), core.hm(mm(t) + 6), keep=True, fires=False)
        p = m.pos
        new = p and (p.symbol, round(p.sl, 2), p.tp and round(p.tp, 2), e.live.levels()["index_stop"], [g["id"] for g in K.active()], p.mode, p.leg)
        K.fires = True
        price(p.symbol, round(p.sl - 1, 2))
        run(e, CLOCK.t, CLOCK.t + 30)
        check("TC-EMF-0266", f"{E.EN.SAY[ix]}: with a real trade open: taken up with its stop, its target and its levels of the index; its stop order at Zerodha is known again, no second one is sent, and that one sells it",
              new == (old[0], round(old[1], 2), old[2] and round(old[2], 2), old[3], [old[4]], "LIVE", part) and len(CUR["gtt"]) == 1 and live()[0] == (part, unit, "CLOSED", "SL") and sent()[:1] == [("BUY", unit)]
              and ("SELL", unit) not in sent() and K.account(old[0]) == 0, (old, new, state()))
        K, m, e = start(d, t, how={"BUY": C.lost(20)})
        run(e, CLOCK.t, CLOCK.t + 5)
        gone = (m.pos, m.late is not None)
        K, m, e = start(d, core.hm(mm(t) + 3), core.hm(mm(t) + 2), keep=True, fires=False)
        p = m.pos
        check("TC-EMF-0267", f"{E.EN.SAY[ix]}: closed while a buy has no answer: the next run finds the order by its tag; it is the trade, with its way in, its signal minute and its stop, and it counts in the day's book", gone == (None, True)
              and p is not None and (p.leg, p.qty, hhmm(p.sig_ts), p.mode) == (part, unit, core.hm(mm(t) - 1), "LIVE") and abs(p.sl - .7 * p.entry_px) <= .05 and sent() == [("BUY", unit)] and e.live.hold is not None
              and e.live.book.count == {(part, 1): 1}, (gone, state(), e.live.hold))


def waits(s):
    """KILL's own waits: the engine ticks meanwhile, as another thread."""
    end = CLOCK.t + s
    while CLOCK.t < end:
        t = CLOCK.t + min(1.0, end - CLOCK.t)
        if int(t) != int(CLOCK.t):
            C.WHO[0] = 2
            CUR["e"].tick(int(t))
            C.WHO[0] = 1
        CLOCK.t = max(CLOCK.t, t)


def kill():
    """The real KILL on this app. -> its report"""
    m, e, ex = CUR["m"], CUR["e"], CUR["m"].executor
    now = lambda: [r for r in rows() if r["trade_mode"] == "LIVE" and r["state"] == "OPEN"]                           # noqa: E731
    ON.threading = types.SimpleNamespace(get_ident=lambda: C.WHO[0], RLock=threading.RLock)
    KC._clock = ON._clock = KS._clock = lambda: CLOCK.t
    KC._sleep = KS._sleep = waits
    KC._ex, KC._own_lots = lambda sid: ex._router(ex.broker), lambda: {}
    KC._legs = lambda *sids: [(r["symbol"], "EMC_V1", r["qty"]) for r in now()] if "EMC_V1" in sids or not sids else []
    KS._flip_to_paper = lambda sid: e.flat.update(trade_execution_mode="PAPER") or True
    KS._book_left, KS._spawn, KS._notify_critical = lambda sid: len(now()), lambda fn: None, C.PHONE.append
    KS.record_alert = lambda code, msg, **k: ALERTS.append((code, msg, k.get("severity"), k.get("mode"), "EMC_V1"))
    KS.write_audit_log = lambda s: None
    RT._MANAGER, RT._ENGINE = m, e
    KS.register_adapter("EMC_V1", m.kill_adapter)
    KC._SEEN.clear()
    return KS.kill("EMC_V1")


def by_hand():
    print("KILL, the mode, closing by hand, the 15:17 check")
    for ix, (d, t, part) in FIRST.items():
        unit = 10 * T.LOT[ix]
        K, m, e = start(d, core.hm(mm(t) + 5), fires=False)
        sym = m.pos.symbol
        r = kill()
        run(e, CLOCK.t, at(d, "13:10"))
        real = [x for x in rows() if x["trade_mode"] == "LIVE"]
        check("TC-EMF-0268", f"{E.EN.SAY[ix]}: KILL with a real trade open: sold on {EXCH[ix]}, its stop order taken off, the account is flat, the mode is PAPER, and nothing real is bought after that", r["ok"] and live() == [(part, unit, "CLOSED", "KILL")]
              and K.account(sym) == 0 and not K.active() and m.mode() == "PAPER" and sent() == [("BUY", unit), ("SELL", unit)] and {b["exchange"] for _, _, b in BODIES} == {EXCH[ix]} and len(real) == 1, (r, state(), closed(rows())))

        K, m, e = start(d, t, fires=False, how={"BUY": C.rests(0, 120)})
        K.can_cancel = False
        run(e, CLOCK.t, CLOCK.t + 40)
        r = kill()
        p1 = (r["ok"], m.mode(), m.killed is not None, m.pos)
        run(e, CLOCK.t, CLOCK.t + 2100)
        check("TC-EMF-0269", f"{E.EN.SAY[ix]}: KILL while a real buy has no end: it says that it is not through; what still fills is sold at once, nothing else is bought, and then Ember is on PAPER", p1 == (False, "LIVE", True, None)
              and [x for x in live()] == [(part, unit, "CLOSED", "KILL")] and not sum(f[2] for f in K.fills) and m.late is None and m.mode() == "PAPER" and sent() == [("BUY", unit), ("SELL", unit)], (p1, state()))

        K, m, e = start(d, core.hm(mm(t) + 5))
        e.flat["trade_execution_mode"] = "PAPER"
        RT._MANAGER, RT._ENGINE = m, e
        can, sym = KS.eligibility()["EMC_V1"], m.pos.symbol
        price(sym, round(m.pos.sl - 1, 2))
        run(e, CLOCK.t, CLOCK.t + 20)
        a = (live(), K.account(sym), KS.eligibility()["EMC_V1"]["eligible"], codes())
        price(sym, None)
        run(e, CLOCK.t, at(d, "15:31"))
        paper = [x for x in rows() if x["trade_mode"] == "PAPER"]
        check("TC-EMF-0270", f"{E.EN.SAY[ix]}: set to PAPER while a real trade is open: KILL is still offered, its stop still sells it at Zerodha; what comes after it is on paper", can["eligible"] and a == ([(part, unit, "CLOSED", "SL")], 0, False, [])
              and len(sent()) == 1 and all(x["paper_trade_id"] for x in paper) and len(live()) == 1 and (ix == "N" or [x["trade_class"] for x in paper] == ["trend"]), (can, a, closed(rows()), state()))

    K, m, e = start(FRI, "10:12", trade_execution_mode="PAPER")
    e.flat["trade_execution_mode"] = "LIVE"
    m.close_by_hand()
    run(e, CLOCK.t, at(FRI, "10:16"))
    r = rows()
    check("TC-EMF-0271", "set to LIVE while a paper trade is open: that one stays on paper and is closed there; the next signal is a real order", [(x["trade_mode"], x["state"], hhmm(x["entry_time"])) for x in r] == [("PAPER", "CLOSED", "10:10"), ("LIVE", "OPEN", "10:15")]
          and sent() == [("BUY", 650)] and K.account(r[1]["symbol"]) == 650, (closed(r), state()))

    from app.api import emc_state_routes as RO
    K, m, e = start(FRI, "10:10", fires=False, how={"BUY": C.rests(325, 60)})
    K.can_cancel = False
    run(e, CLOCK.t, CLOCK.t + 40)
    RT._MANAGER, RT._ENGINE = m, e
    s1, ans = RO.emc_state(), RO.emc_square_off()
    run(e, CLOCK.t, CLOCK.t + 60)
    mine = [x for x in live() if x[0] == "trend"][:2]
    check("TC-EMF-0272", "\"Close this trade\" while half of a real buy is still on its way: what is there is sold, the answer says that the order has no end yet, and what it still buys is sold at once", s1["unsettled"] is not None
          and s1["position"]["qty"] == 325 and s1["position"]["guarded"] is True and ans == {"ok": True, "closed": 1, "waits": True, "sale": False} and mine == [("trend", 325, "CLOSED", "MANUAL")] * 2 and m.unsettled() is None
          and not sum(f[2] for f in K.fills if f[0] < at(FRI, "10:12")), (s1.get("unsettled"), s1.get("position"), ans, state()))

    import app.utils.market_hours as MH
    from app.jobs.emc_live_eod import emc_live_eod_job
    keep_day, MH.is_trading_day = MH.is_trading_day, lambda d: True
    for ix, (d, t, part) in FIRST.items():
        K, m, e = start(d, core.hm(mm(t) + 1), fires=False)
        sym = m.pos.symbol
        HOW["SELL"] = C.refused("InputException", 422, 400)
        run(e, CLOCK.t, at(d, "15:17"))
        RT._MANAGER, RT._ENGINE = m, e
        ALERTS.clear()
        emc_live_eod_job()
        no = [x[1] for x in ALERTS if x[0] == "EOD_BACKSTOP"]
        HOW.clear()
        CLOCK.t += 60                                                             # (a refused sale waits a little before the next)
        emc_live_eod_job()
        yes = [x[1] for x in ALERTS if x[0] == "EOD_BACKSTOP"][len(no):]
        emc_live_eod_job()
        again = [x for x in ALERTS if x[0] == "EOD_BACKSTOP"][len(no) + len(yes):]
        check("TC-EMF-0273", f"{E.EN.SAY[ix]}: the 15:17 check says what really happened: that it could not sell yet and the engine tries on, then that it sold; with nothing open it says nothing", len(no) == len(yes) == 1 and "could NOT sell it yet" in no[0]
              and "investigate" not in no[0] and "sold it" in yes[0] and K.account(sym) == 0 and again == [], (no, yes, again, state()))
    MH.is_trading_day = keep_day


# ── what the panel gets, and the start-up ──
KEYS = {"ok", "running", "strategy", "edition", "mode", "phase", "ready", "position", "spot", "usual", "day", "cfg", "heartbeat_ts", "trades", "refused", "signals", "seen", "picks",
        "expiry", "index", "size", "switches", "ways", "readings", "unsettled"}
HELD = {"symbol", "side", "mode", "entry", "qty", "lots", "sl", "tp", "entry_ts", "mark", "row_id", "leg", "carried", "index", "signal", "index_in", "index_now", "index_stop", "index_target", "out_by"}
READ = {"at", "quiet", "loud", "puts", "need", "history", "minutes", "missed", "note"}


def in_kite(K, sym, side, n, tag=None):
    """An order that is not Ember's: given in Kite (no tag), or by another strategy of the app. Filled at the market's price."""
    o = K.new(dict(tradingsymbol=sym, transaction_type=side, quantity=n, price=0.05 if side == "SELL" else 1e6, tag=tag))
    K.fill(o)
    return o


def other_hands():
    print("sold in Kite, and another LIVE strategy that bought the same option later")
    HEDGE = {"TMA_V2": 130}
    for ix, (d, t, part) in FIRST.items():
        unit, got = 10 * T.LOT[ix], []
        for first in (("SELL", 2, "GTT"), ("GTT", 3, "SELL")):
            K, m, e = start(d, core.hm(mm(t) + 2), fires=False)
            sym = m.pos.symbol
            for what in first:
                if what == "SELL":
                    in_kite(K, sym, "SELL", unit)
                elif what == "GTT":
                    for g in K.active():
                        g["status"] = "deleted"
                else:
                    run(e, CLOCK.t, CLOCK.t + what)
            run(e, CLOCK.t, CLOCK.t + 90)
            said = [x[1] for x in ALERTS]
            got.append((len(K.active()), [x[0] for x in ALERTS].count("SNX_NOT_THERE"), any("no units of this trade" in x for x in said), "places the order again" in " ".join(said[-1:]), m.pos is not None))
        check("TC-EMF-0293", f"{E.EN.SAY[ix]}: the user sells the option in Kite and deletes its stop order, whichever of the two comes first: the trade is booked as sold in Kite, and no new stop order is placed or promised",
              got == [(0, 0, False, False, False)] * 2 and [(r["state"], r["exit_reason"]) for r in rows()] == [("CLOSED", "BROKER_FLAT")], (got, state()))

    def shared(d, until, **kw):
        """Ember holds a real trade; then another strategy buys 130 units of the same option."""
        K, m, e = start(d, until, **kw)
        in_kite(K, m.pos.symbol, "BUY", 130, tag="ST0123456789ABCDEF")
        BT.LEDGER.register("TMA_V2", lambda sym=m.pos.symbol: {sym: HEDGE["TMA_V2"]})
        run(e, CLOCK.t, CLOCK.t + 40)
        return K, m, e, m.pos.symbol
    d, t, part = FIRST["N"]
    got = {}
    for name in ("the button", "its stop", "15:01"):
        K, m, e, sym = shared(d, "10:12", **only("trend") if name != "15:01" else dict(only("turn", "trend")))
        sold = in_kite(K, sym, "SELL", 650)
        run(e, CLOCK.t, CLOCK.t + 60)
        cover = [g["orders"][0]["quantity"] for g in K.active()]
        if name == "the button":
            m.close_by_hand()
        elif m.pos is None:                                                        # ── SAME_STRIKE_20270101 ── (booked already, when it was seen)
            pass
        elif name == "its stop":
            price(sym, round(m.pos.sl - 1, 2))
        else:
            m.pos.leaving = "EOD"
        run(e, CLOCK.t, CLOCK.t + 30)
        r = rows()[0]
        got[name] = (cover, K.account(sym), sent(), r["state"], r["exit_price"] is not None and abs(r["exit_price"] - sold["average_price"]) < .01, "sold in Kite" in " ".join(x[1] for x in ALERTS))
    check("TC-EMF-0294", "another LIVE strategy bought 130 units of Ember's option later as its hedge, and the user sells Ember's 650 in Kite: no stop order of Ember stands for what is left, and its sale (the button, its stop, 15:01) leaves the 130 alone "
          "and books the price got in Kite", all(x == ([], 130, [("BUY", 650)], "CLOSED", True, True) for x in got.values()), got)

    K, m, e, sym = shared(d, "10:12", **only("trend"))
    K.lag, K.order_late, K.gtt_late = 20, 90, 90
    price(sym, round(m.pos.sl - 1, 2))
    run(e, CLOCK.t, CLOCK.t + 240)
    a = (K.account(sym), sent(), live())
    K, m, e, sym = shared(d, "10:12", fires=False, **only("trend"))
    m.close_by_hand()
    run(e, CLOCK.t, CLOCK.t + 30)
    b = (K.account(sym), sent(), live(), codes())
    check("TC-EMF-0295", "the same, and its stop order sells Ember's 650 while every list of Zerodha is up to 90 seconds late: the 130 are left alone and the sale is booked when it shows; sold by the app while both are there: 650 and not one more",
          a == (130, [("BUY", 650)], [("trend", 650, "CLOSED", "SL")]) and b == (130, [("BUY", 650), ("SELL", 650)], [("trend", 650, "CLOSED", "MANUAL")], []), (a, b, state()))

    K, m, e, sym = shared(d, "10:12", fires=False, **only("trend"))
    in_kite(K, sym, "SELL", 130, tag="ST0123456789ABCDEF")                         # the other strategy sells its units, and books that eight seconds later
    C.EVENTS.append((CLOCK.t + 8, lambda: HEDGE.update(TMA_V2=0)))
    price(sym, 1.0)
    at0 = CLOCK.t
    run(e, CLOCK.t, CLOCK.t + 60)
    r = rows()[0]
    a = (K.account(sym), sent(), live(), r["exit_time"] and r["exit_time"] - at0 <= 20, [x for x in codes() if x != "GTT_CANCEL_FAIL"])
    HEDGE.update(TMA_V2=130)
    check("TC-EMF-0296", "the other strategy has just sold its units and its book still lists them for eight seconds: what is surely Ember's (520) is sold at once and the rest as soon as that book is right, all within twenty seconds; nothing is left behind and nothing is wrong",
          a == (0, [("BUY", 650), ("SELL", 520), ("SELL", 130)], [("trend", 650, "CLOSED", "SL")], True, []), (a, state()))
    K, m, e = start(d, "10:12", fires=False, **only("trend"))
    BT.LEDGER.register("TMA_V2", lambda: 1 / 0)
    m.close_by_hand()
    run(e, CLOCK.t, CLOCK.t + 30)
    a = (K.account(rows()[0]["symbol"]), live())
    BT.LEDGER.clear()
    check("TC-EMF-0297", "what the others hold cannot be read, and Ember's units are all there: they are sold as always", a == (0, [("trend", 650, "CLOSED", "MANUAL")]), (a, state()))

    # what another strategy only asked for is not held by it. (Every order to buy is claimed for 150 seconds, also one that is refused.)
    clock, BT.LEDGER._clock = BT.LEDGER._clock, CLOCK
    got = {}
    for name in ("its stop", "KILL", "no exit"):
        for units in (130, 650):
            K, m, e = start(d, "10:13", fires=False, **only("trend"))
            sym = m.pos.symbol
            SE.guard_open("HA_V1", "place_buy", (sym, 1, units), {})              # sent, and then refused by Zerodha
            run(e, CLOCK.t, CLOCK.t + 5)
            at0 = CLOCK.t
            if name == "its stop":
                price(sym, round(m.pos.sl - 1, 2))
            elif name == "KILL":
                m.close_trade(reason="KILL", again=True)
            cover = set()
            for _ in range(40):
                run(e, CLOCK.t, CLOCK.t + 5)
                cover |= {g["orders"][0]["quantity"] for g in K.active()}
            r = rows()[0]
            said = [x for x in codes() if x != "GTT_CANCEL_FAIL"]
            got[name, units] = (K.account(sym), sent()[1:], r["state"], cover, said) if name == "no exit" else (K.account(sym), sent()[1:2], r["state"], r["exit_reason"], bool(r["exit_time"]) and r["exit_time"] - at0 <= 5, said)
    want = {"no exit": (650, [], "OPEN", {650}, []), "its stop": (0, [("SELL", 650)], "CLOSED", "SL", True, []), "KILL": (0, [("SELL", 650)], "CLOSED", "KILL", True, [])}
    check("TC-EMF-0307", "another LIVE strategy's order to buy Ember's option was refused a moment ago: at the stop and on KILL all 650 units are sold within five seconds, and without an exit the stop order stands for all 650 the whole time",
          all(v == want[k[0]] for k, v in got.items()), got)

    got = {}
    for lag in (0, 3, 10, 20):
        for other, hand in ((130, 130), (650, 325)):
            K, m, e = start(d, "10:12", fires=False, **only("trend"))
            sym, K.lag = m.pos.symbol, lag
            book = {sym: other}
            SE.guard_open("HA_V1", "place_buy", (sym, 1, other), {})
            in_kite(K, sym, "BUY", other, tag="ST0123456789ABCDEF")
            view = lambda b=book: b                                                # noqa: E731
            BT.LEDGER.register("HA_V1", view)
            run(e, CLOCK.t, CLOCK.t + 35)
            in_kite(K, sym, "SELL", hand)
            run(e, CLOCK.t, CLOCK.t + 40)
            price(sym, round(m.pos.sl - 1, 2))
            run(e, CLOCK.t, CLOCK.t + 240)
            got[lag, other] = (K.account(sym), rows()[0]["state"])
    check("TC-EMF-0308", "the user sells a part of Ember's units in Kite, another strategy has just bought the same option, and the stop is hit while Zerodha's positions are up to 20 seconds late: the other strategy keeps every unit", all(v == (k[1], "CLOSED") for k, v in got.items()), got)

    got = []
    for late in range(1, 13):                                                      # the other strategy's book shows its purchase so many seconds before Ember's sale
        K, m, e = start(d, "10:12", fires=False, **only("trend"))
        sym, book = m.pos.symbol, {}
        view = lambda b=book: b                                                    # noqa: E731
        BT.LEDGER.register("TMA_V2", view)
        run(e, CLOCK.t, CLOCK.t + 40)
        in_kite(K, sym, "SELL", 650)
        in_kite(K, sym, "BUY", 1300, tag="ST0123456789ABCDEF")
        C.EVENTS.append((CLOCK.t + 20, lambda b=book, x=sym: b.update({x: 1300})))
        run(e, CLOCK.t, CLOCK.t + 20 + late)
        if m.pos is not None:                                                      # ── SAME_STRIKE_20270101 ── (else it is booked already)
            m.pos.leaving = "EOD"
        run(e, CLOCK.t, CLOCK.t + 30)
        got.append(K.account(sym))
    check("TC-EMF-0310", "Ember's units were sold in Kite, and another strategy's purchase of the same option stands in its book only since 1 to 12 seconds when Ember's sale comes: not one of its units is sold", got == [1300] * 12, got)

    K, m, e = start(d, "10:13", fires=False, **only("trend"))
    sym, asked, real, none = m.pos.symbol, [], BT.LEDGER.holders, lambda: {}
    BT.LEDGER.register("HA_V1", none)
    BT.LEDGER.holders = lambda *a, **k: (asked.append(CLOCK.t), real(*a, **k))[1]
    run(e, CLOCK.t, CLOCK.t + 60)
    while asked and CLOCK.t - asked[-1] < 3:
        run(e, CLOCK.t, CLOCK.t + 1)
    n0, n1 = len(asked), len(sent())
    price(sym, round(m.pos.sl - 1, 2))
    while len(sent()) == n1 and len(asked) == n0 and CLOCK.t < at(d, "10:30"):
        run(e, CLOCK.t, CLOCK.t + 1)
    a = (n0 > 2, len(asked) - n0, len(sent()) - n1)
    del BT.LEDGER.holders
    BT.LEDGER._clock = clock
    BT.LEDGER.clear()
    check("TC-EMF-0309", "what the others hold is asked every ten seconds while a trade is open; the sale at the stop uses that answer and does not wait for a new reading of the whole trade book", a == (True, 0, 1), a)

    import app.utils.market_hours as MH
    from app.jobs.emc_live_eod import emc_live_eod_job
    from app.risk import account_guard as AG
    keep_day, MH.is_trading_day = MH.is_trading_day, lambda d: True
    K, m, e = start(d, "10:12", fires=False, **only("trend"))
    RT._MANAGER, RT._ENGINE, real = m, e, m.close_trade

    def meanwhile(**k):                                                            # the job waits for the lock while the engine's own sale goes through
        real(reason="EOD", again=True)
        return real(**k)
    m.close_trade = meanwhile
    ALERTS.clear()
    emc_live_eod_job()
    m.close_trade, MH.is_trading_day = real, keep_day
    check("TC-EMF-0298", "the 15:17 check comes while the engine's own sale is running, which then goes through: nothing is wrong, so nothing is said", live() == [("trend", 650, "CLOSED", "EOD")] and sent() == [("BUY", 650), ("SELL", 650)] and ALERTS == [], (ALERTS, state()))

    real, AG.no_new_trades, rang, bell = AG.no_new_trades, lambda: "no new trades today (set at 09:30 by the Stop button)", [], AG._bell
    AG._bell = lambda code, msg, severity, sid: rang.append((code, severity, sid, msg))
    AG._said.clear()
    K, m, e = start(d, "13:05")
    a = (sent(), rows(), codes(), [x[:3] for x in rang], rang and rang[0][3])
    AG.no_new_trades, AG._bell = real, bell
    check("TC-EMF-0299", "the Stop button was pressed: Ember's signals of the day send no order, and that is said once, in plain words, not as an error at every signal", a[:4] == ([], [], [], [("NO_NEW_TRADES", "warning", "EMC_V1")]) and "Stop button" in a[4] and "Refused" not in a[4], a)


@contextmanager
def the_route():
    """The state route on this trade book and this clock. -> call(licence level)"""
    import app.db.sqlite as DBS
    from app.api import emc_state_routes as RO
    from app.license import license_state
    keep = DBS.get_conn, RO.datetime, license_state.ui_level
    DBS.get_conn, RO.datetime = (lambda: T.BOOK), types.SimpleNamespace(now=lambda tz: datetime.fromtimestamp(CLOCK.t, tz))

    def call(level="admin"):
        license_state.ui_level = lambda: level
        T.BOOK.row_factory = sqlite3.Row
        out = json.loads(json.dumps(RO.emc_state(), allow_nan=False))             # (what is not a number would stop it here)
        T.BOOK.row_factory = None
        return out
    try:
        yield call
    finally:
        DBS.get_conn, RO.datetime, license_state.ui_level = keep


def panel():
    print("what the panel gets")
    with the_route() as state_of:
        def now():
            RT._MANAGER, RT._ENGINE = CUR["m"], CUR["e"]
            return state_of()
        RT._MANAGER = RT._ENGINE = None
        off = state_of()
        got = {}
        K, m, e = start(FRI, "09:04", "09:03", trade_execution_mode="PAPER")
        got["PRE_OPEN"] = now()
        for at_, ph in (("09:14", "WAITING"), ("10:12", "IN_POSITION"), ("13:02", "NO_NEW_ENTRIES"), ("15:03", "DONE")):
            run(e, CLOCK.t, at(FRI, at_))
            got[ph] = now()
        K, m, e = start(FRI, "09:30", trade_execution_mode="PAPER", dte_lot_mult={"2": 0})
        got["REFUSED"] = now()
        wipe()
        m, e, fk = E.build(FRI, instruments=E.without("NFO"))
        run(e, at(FRI, "09:04", 30), at(FRI, "09:12"))
        CUR.update(m=m, e=e, fk=fk)
        got["BOOTING"] = now()
        bad = {ph: (x["phase"], KEYS ^ set(x), READ ^ set(x["readings"]), HELD - set(x["position"] or HELD)) for ph, x in got.items() if x["phase"] != ph or KEYS ^ set(x) or READ ^ set(x["readings"]) or HELD - set(x["position"] or HELD)}
        check("TC-EMF-0275", f"in every phase ({', '.join(got)}) and before the app is up, the answer has every field the panel reads, an unknown number is null, and it is plain JSON", not bad and off["phase"] == "OFFLINE" and off["running"] is False
              and set(off) == KEYS and set(off["readings"]) == READ and off["index"] is None and off["size"] is None and got["PRE_OPEN"]["index"] is None and got["BOOTING"]["index"] is None, (bad, KEYS ^ set(off), got["BOOTING"]))
        x, y = got["IN_POSITION"], got["REFUSED"]
        p = x["position"]
        check("TC-EMF-0276", "with NIFTY's trend put open: the index, its contract and the sessions left; the lots; the readings of the last minute with what they need; the way in, the signal minute, the index then, now and at its stop; sold by 15:01",
              x["index"] == {"key": "N", "name": "NIFTY", "why": None, "expiry": "2027-01-05", "left": 2} and x["size"] == {"lots": 10, "lot": 65, "tag": "base"} and x["readings"]["at"] == "10:10" and all(isinstance(x["readings"][k], float) for k in ("quiet", "loud", "puts"))
              and x["readings"]["need"] == {"quiet_in": 2.0, "quiet_out": .6, "loud_in": .3} and x["readings"]["history"] == {"N": 30, "S": 30} and x["readings"]["minutes"] == 56 and x["readings"]["missed"] == 0
              and (p["index"], p["leg"], p["signal"], p["out_by"], p["tp"], p["index_target"], p["lots"], p["qty"]) == ("N", "trend", "10:09", "15:01", None, None, 10, 650) and p["index_in"] < p["index_stop"] and p["index_now"] == x["spot"]["close"]
              and "guarded" not in p and [t["trade_class"] for t in x["trades"]] == ["trend"] and [s["at"] for s in x["signals"]] == ["10:09"] and x["signals"][0]["taken"] is True
              and x["day"]["entries"] == 1 and x["day"]["losing"] == 0 and x["day"]["max_losing"] == 2 and [w["taken"] for w in x["ways"] if w["key"] == "trend"] == [{"CE": 0, "PE": 1}], x)
        check("TC-EMF-0277", "a day of 0 lots by DTE x lots: refused as planned, 0 lots, tag skip, and the readings go on", y["refused"].startswith("DTE_SKIP") and y["size"] == {"lots": 0, "lot": 65, "tag": "skip"} and y["index"]["left"] == 2
              and y["readings"]["at"] == "09:28" and y["readings"]["note"] is None, y)
        K, m, e = start(THU, "09:25")
        z = now()
        q = z["position"]
        std = state_of("standard")
        leak = [k for k in ("signals", "seen", "picks", "refused", "index", "size", "readings", "ways", "switches", "spot", "usual", "edition") if std.get(k)] + [k for k in std["cfg"] if k not in ("lots", "lot_size")] + \
               [k for k in ("leg", "sl", "tp", "index", "signal", "index_in", "index_now", "index_stop", "index_target", "out_by") if std["position"].get(k) is not None] + [k for t in std["trades"] for k in ("trade_class", "sl_price", "tp_price") if k in t]
        check("TC-EMF-0278", "on Sensex's day with a real morning put open: Sensex and why, 20 units a lot, the target, its stop is at Zerodha too; only pause, trend and morning are for today, and the morning put is done for the day", z["index"]
              == {"key": "S", "name": "Sensex", "why": "Sensex's weekly contract ends today", "expiry": "2026-12-31", "left": 0} and z["size"] == {"lots": 10, "lot": 20, "tag": "base"} and (q["index"], q["leg"], q["guarded"]) == ("S", "morning", True)
              and abs(q["tp"] - 2 * q["entry"]) < .06 and {w["key"] for w in z["ways"] if w["today"]} == {"pause", "trend", "morning"} and [w["key"] for w in z["ways"] if w["full"]] == ["morning"] and z["mode"] == "LIVE", z)
        check("TC-EMF-0279", "a standard licence sees its trade and its rows on that day, and no rule, reading, index, level or way in", not leak and std["position"]["symbol"] == q["symbol"] and std["position"]["guarded"] is True and len(std["trades"]) == 1
              and std["phase"] == "IN_POSITION", (leak, std))


def next_morning():
    print("the panel on the next morning, before Ember looks at the day")
    with the_route() as state_of:
        def later(d, hhmm_):
            run(CUR["e"], CLOCK.t, CLOCK.t + 5)
            CLOCK.t = at(d, hhmm_)
            CUR["e"].tick(CLOCK.t)
            RT._MANAGER, RT._ENGINE = CUR["m"], CUR["e"]
            return state_of()
        K, m, e = start(THU, "15:03", trade_execution_mode="PAPER")
        RT._MANAGER, RT._ENGINE = m, e
        eve = [(x["phase"], x["index"]["key"], len(x["signals"]) > 0, x["day"]["entries"]) for x in (state_of(), later(THU, "22:00"))]
        got = {w: later(FRI + timedelta(days=n), t) for w, n, t in (("Friday 08:30", 0, "08:30"), ("Saturday", 1, "12:00"))}
        bad = {w: (x["phase"], x["index"], x["size"], x["refused"], x["spot"], x["usual"], x["expiry"], x["signals"], x["seen"], x["picks"], x["readings"], x["day"]) for w, x in got.items()
               if x["phase"] != "PRE_OPEN" or x["running"] is not True or x["mode"] != "PAPER" or KEYS ^ set(x) or READ ^ set(x["readings"]) or any(x[k] for k in ("index", "size", "refused", "spot", "usual", "expiry", "signals", "seen", "picks", "position"))
               or x["readings"]["at"] is not None or x["readings"]["minutes"] or x["readings"]["missed"] or x["day"]["entries"] or x["day"].get("losing") or any(w_["full"] or any(w_["taken"].values()) for w_ in x["ways"])}
        check("TC-EMF-0301", "the app stays open over night: in the evening the panel still shows the day, and from midnight to 09:05, on a Saturday or a holiday, it waits for the market and says nothing of the day before: no index, lots, reading, signal, "
              "trade count or reason", eve == [("DONE", "S", True, eve[0][3])] * 2 and eve[0][3] > 0 and not bad, (eve, bad))

        K, m, e = start(THU, "15:03", trade_execution_mode="PAPER", dte_lot_mult={"0": 0})
        RT._MANAGER, RT._ENGINE = m, e
        a = state_of()["phase"]
        x = later(FRI, "08:30")
        b = (x["phase"], x["refused"], x["day"].get("refused"))
        K, m, e = start(FRI, "10:12", fires=False, how={"SELL": C.refused("InputException", 422, 400)})
        run(e, CLOCK.t, at(FRI, "15:45"))
        x = later(FRI + timedelta(days=1), "08:30")
        p = x["position"]
        check("TC-EMF-0302", "a day without trades by DTE x lots is over at midnight too; an option that Zerodha did not let go stays on the panel, as one of the day before that is sold at 09:16",
              (a, b) == ("REFUSED", ("PRE_OPEN", None, None)) and x["phase"] == "IN_POSITION" and x["index"] is None and x["readings"]["at"] is None and (p["carried"], p["out_by"], p["signal"], p["qty"], p["leg"]) == (True, "09:16", None, 650, "trend"), (a, b, x))

        K, m, e = start(FRI, "10:30", trade_execution_mode="PAPER")
        chains, seen = type(e.feed).chains, []

        def asked(feed, day):                                    # (the contract lists are asked for in the first tick; that takes some seconds)
            RT._MANAGER, RT._ENGINE = CUR["m"], CUR["e"]
            seen.append(state_of())
            return chains(feed, day)
        type(e.feed).chains = asked
        try:
            start(FRI, "10:31", since="10:30", keep=True, trade_execution_mode="PAPER")
        finally:
            type(e.feed).chains = chains
        p = [(x["phase"], x["position"] and (x["position"]["carried"], x["position"]["out_by"])) for x in seen]
        check("TC-EMF-0306", "started again in the middle of the day with a trade open: also while the very first look of the app still runs the panel does not say that the trade is of the day before and goes at 09:16",
              p != [] and all(v in (("IN_POSITION", (False, None)), ("IN_POSITION", (False, "15:01"))) for v in p), p)


def start_up():
    print("the start-up")
    made, tries, naps = [], [], []

    class Engine:
        def __init__(self, *a):
            made.append(a)

        def start(self):
            made.append("started")

    def connection():
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("no connection yet")
        return "the order connection"

    async def nap(s):
        naps.append(s)
        if len(naps) > 6:
            raise asyncio.CancelledError
    keep = RT.EmberEngine, RT._executor, RT.asyncio, KS._ADAPTERS.get("EMC_V1")
    RT.EmberEngine, RT._executor, RT.asyncio, RT._MANAGER, RT._ENGINE = Engine, connection, types.SimpleNamespace(sleep=nap), None, None
    KS._ADAPTERS.pop("EMC_V1", None)
    for _ in range(2):
        try:
            asyncio.run(RT.emc_v1_runtime("the broker"))
        except asyncio.CancelledError:
            pass
    m = RT.get_emc_manager()
    there = "EMC_V1" in KS._ADAPTERS
    RT.EmberEngine, RT._executor, RT.asyncio = keep[:3]
    KS._ADAPTERS["EMC_V1"] = keep[3]
    check("TC-EMF-0280", "the app starts while Zerodha's order connection is not there: Ember's engine starts all the same, KILL knows it, and the connection is asked for once a minute until it is there; a second start does nothing",
          made == [(m, "the broker"), "started"] and m.executor == "the order connection" and len(tries) == 3 and naps[:4] == [0, 60, 60, 60] and there and naps.count(0) == 2, (made, tries, naps, there))
    RT._MANAGER = RT._ENGINE = None


def whose():
    print("whose it is")
    from app.config import account_bindings as AB
    K, m, e = start(FRI, "10:12")
    RT._MANAGER, RT._ENGINE = m, e
    one = KS._VERIFIERS["EMC_V1"]()
    there = {w for w, f in NOTES.items() if f.exists()}
    m.close_by_hand()
    check("TC-EMF-0281", "Ember trades live at Zerodha only: its account cannot be set to Angel One; the Stop button, the loss limit and KILL see its orders; KILL's count is 1 with a trade open and 0 after it",
          "EMC_V1" in AB.ZERODHA_ONLY_STRATEGIES and "EMC_V1" not in AB.BINDABLE_STRATEGIES and "EMC_V1" in ON.FOLLOWS and (one, KS._VERIFIERS["EMC_V1"]()) == (1, 0), (one, KS._VERIFIERS["EMC_V1"]()))
    check("TC-EMF-0282", "its notes about real orders are its own files, not Sphinx's", {f.name for f in NOTES.values()} == {f"emc_v1_{w}.json" for w in NOTES} and {"stop", "day"} <= there
          and not list(NOTES["buy"].parent.glob("snx_v1_*")), (there, sorted(f.name for f in NOTES["buy"].parent.iterdir())))
    SAID.extend(ALERTS)
    bad = [x for x in [a[1] for a in SAID] + [str(x) for x in LOG] if "Sphinx" in x or "Beacon" in x or "[SNX]" in x]
    sids = {a[4] for a in SAID}
    check("TC-EMF-0283", f"none of the {len(SAID)} texts the bell got names another strategy, and each goes out under Ember's name", len(SAID) >= 20 and not bad and sids == {"EMC_V1"}, (len(SAID), bad[:3], sids))


def main():
    for part in (whole_days, buys, sales, last_minutes, restarts, shared, by_hand, other_hands, panel, next_morning, start_up, whose):
        part()
    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(T.TMP, ignore_errors=True)
    sys.exit(rc)
