#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_stop.py — ── SNX_BROKER_STOP_20261229 ── (TD-418) TC-SPH-0366…0404
#
# The stop of a real trade as an order at Zerodha (sphinx_stop.py), through the app's own code down to the HTTP of the relay, against the stand-in Zerodha
# of test_sphinx_orders_chain.py, which has GTTs: they fire when the option trades at their level, whether the app runs or not.
# In every case the ACCOUNT is asked in the end: nothing held, never less than nothing on the way, and no active GTT left. No network, no broker.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_stop.py
import json
import shutil
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.snx_v1.test_sphinx_orders_chain as C                            # noqa: E402
from app.engine.snx_v1.test_sphinx_engine import ALERTS, CLOCK, D1, NOTE, at, check, rows  # noqa: E402
from app.engine.snx_v1.test_sphinx_orders_chain import CUR, EVENTS, HOW, SYM, SYM2, ZE, chain, closed, codes, goes_on, kill, sent, state  # noqa: E402

STOP = NOTE.parent / "snx_v1_stop.json"


def app(**k):
    K, m, e, buy = chain(**k)
    K.fires = True
    return K, m, e, buy


def least(K):
    """The fewest units the account ever held: under 0 it was short."""
    return min([sum(f[2] for f in K.fills[:i + 1]) for i in range(len(K.fills))] or [0])


def clean(K, m):
    """Nothing held, never short, no GTT active, nothing left in the app's notes."""
    return K.account() == 0 and least(K) >= 0 and not K.active() and m.pos is None and m.stop is None and not STOP.exists() and not len(m._stops_left())


def watch(fn, name):
    """The executor's watch over a GTT that was sent without an answer (_watch_late): every 5 seconds for 2 minutes, on this clock. What it does when it finds one, the real code does."""
    cell = dict(zip(fn.__code__.co_freevars, (c.cell_contents for c in fn.__closure__)))

    def look(n=24):
        late = [x for x in (cell["find"]() or []) if str(x) != str(cell["resent_id"] or "")]
        if late:
            cell["self"]._settle_late(late[0], cell["op_name"], cell["symbol"], cell["resent_id"])
        elif n > 1:
            EVENTS.append((CLOCK.t + 5, lambda: look(n - 1)))
    EVENTS.append((CLOCK.t + 5, look))


def exits():
    return [(r["exit_price"], r["exit_reason"]) for r in rows() if r["trade_mode"] == "LIVE"]


def full():
    m, K = CUR["m"], CUR["z"]
    return {**state(), "gtts": [(g["status"], g["condition"]["trigger_values"], g["orders"][0]["quantity"]) for g in K.gtts], "stop": m.stop, "left": m._stops_left().ids(),
            "exits": exits(), "least": least(K), "log": C.AUDIT[-12:]}


def again(K, **k):
    """The app is started anew on the same account."""
    fires = K.fires
    out = chain(keep=True, **k)
    K.fires = fires
    return out


def a_day_ago(K):
    """The app is closed, the GTT fires, and it is the next morning: no order and no fill is listed any more."""
    g = K.active()[0]
    K.fire(g, 74.0)
    sold = K.account() == 0
    g["fired"] -= 86400
    g["updated_at"] = C.naive_ist(g["fired"])
    g["orders"][0]["result"]["timestamp"] = str(g["updated_at"])
    K.book, K.fills = [], [] if sold else [(t - 86400, s, n) for t, s, n in K.fills]
    C.T.BOOK.execute("UPDATE paper_trades SET candle_ts=candle_ts-86400, entry_time=entry_time-86400")
    d = json.loads(STOP.read_text())
    STOP.write_text(json.dumps(dict(d, sig_ts=d["sig_ts"] - 86400, sent=d["sent"] - 86400)))


def main():
    ZE.requests = types.SimpleNamespace(post=C.relay, delete=C.relay_delete, exceptions=ZE.requests.exceptions)
    ZE.time = types.SimpleNamespace(sleep=lambda s: setattr(CLOCK, "t", CLOCK.t + s), time=ZE.time.time, monotonic=ZE.time.monotonic)
    ZE.write_audit_log = C.SAY
    ZE._start_bg = watch

    print("the stop order goes to Zerodha")
    K, m, e, buy = app()
    buy()
    g = CUR["gtt"][0]
    note = STOP.exists()
    goes_on(e, 60, 100.0)
    check("TC-SPH-0366", "a real buy: in the same second its stop goes to Zerodha as a GTT that sells the 200 units at exactly 25% under the price paid, on BFO, NRML, limit 5% under it, "
          "one GTT and no more; its number is on the disk", len(CUR["gtt"]) == 1 and g["trigger_values"] == [75.0] and g["exchange"] == "BFO" and g["orders"][0]["quantity"] == 200
          and g["orders"][0]["price"] == 71.45 and g["orders"][0]["transaction_type"] == "SELL" and g["orders"][0]["product"] == "NRML" and note and m.stop_at_zerodha()
          and len(K.active()) == 1 and codes() == [], (g, full()))

    goes_on(e, 20, 74.0)
    check("TC-SPH-0367", "the option falls to the stop: Zerodha sells it, the app sends no order of its own, and the trade is booked as a stop at the price of Zerodha's order",
          sent() == [("BUY", 200)] and exits() == [(74.0, "SL")] and clean(K, m) and codes() == [], full())

    K, m, e, buy = app()
    m.open_trade(symbol=SYM, token=C.TOK[SYM], side="CE", leg="evening", ltp=100.0, sig_ts=(int(CLOCK.t) // 60 - 1) * 60, stop_frac=None, lot=20)
    goes_on(e, 60, 60.0)
    check("TC-SPH-0368", "a trade without a stop by design (evening, weekend) gets no stop order", CUR["gtt"] == [] and m.pos is not None and codes() == [], full())

    K, m, e, buy = app()
    m.cfg_fn = lambda: dict(C.core.FLAT_DEFAULTS, trade_execution_mode="PAPER")
    buy()
    goes_on(e, 30, 100.0)
    p = m.pos and (m.pos.mode, m.pos.sl)
    goes_on(e, 10, 70.0)
    check("TC-SPH-0369", "a PAPER trade: nothing at Zerodha, and its stop works as before", p == ("PAPER", 75.0) and CUR["gtt"] == [] == sent() and m.pos is None and not STOP.exists(), full())

    print("the app sells for another reason")
    got = []
    for why in ("TARGET", "EOD", "MANUAL"):
        K, m, e, buy = app()
        buy()
        goes_on(e, 5, 100.0)
        m.close_trade(reason=why, ltp=100.0)
        goes_on(e, 5, 100.0)
        got.append((sent(), [x[1] for x in exits()], clean(K, m), codes()))
    check("TC-SPH-0370", "target, a timed sale and \"Close this trade\": the GTT is taken off and seen to be gone, then one sale",
          got == [([("BUY", 200), ("SELL", 200)], [w], True, []) for w in ("TARGET", "EOD", "MANUAL")], (got, full()))

    got = []
    for why in ("TARGET", "EOD", "MANUAL", "SL"):
        for late, olate in ((0, 0), (3, 0), (0, 4), (3, 6)):
            K, m, e, buy = app()
            buy()
            goes_on(e, 5, 100.0)
            K.gtt_late, K.order_late = late, olate

            def fires_now(K_, gid, K=K):                   # it fires in the moment in which the delete arrives
                for x in K.active():
                    K.fire(x, 75.0)
                return C.Answer(200, {"ok": True})
            HOW["GTT_OFF"] = fires_now
            m.close_trade(reason=why, ltp=76.0)
            for _ in range(60):
                if m.pos is None:
                    break
                goes_on(e, 1, 76.0)
                if m.pos is not None and m.pos.leaving:
                    m.close_trade(reason=why, ltp=76.0, again=True)
            HOW.pop("GTT_OFF")
            goes_on(e, 60, 76.0)
            x = (sent(), exits(), clean(K, m))
            if x != ([("BUY", 200)], [(75.0, "MANUAL" if why == "MANUAL" else "SL")], True):
                got.append((why, late, olate, x, full()))
    check("TC-SPH-0371", "the GTT fires in the very moment in which the app takes it off, at a target, a timed sale, a manual close and at the stop, and Zerodha shows that at once, or its list still "
          "says \"active\", or its order is listed some seconds later: always one sale, Zerodha's, at its price; the account is never short", not got, got)

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    r, called = kill()
    goes_on(e, 40, 100.0)
    check("TC-SPH-0372", "KILL with an open trade and its GTT: one sale, no GTT left, Sphinx on PAPER", r["ok"] and sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m) and m.mode() == "PAPER"
          and closed() == [(200, "CLOSED", "KILL")], (r, full()))

    got = []
    for late in (0, 5):
        K, m, e, buy = app()
        buy()
        goes_on(e, 5, 100.0)
        K.gtt_late = late
        for x in K.active():
            K.fire(x, 74.0)
        r, called = kill()
        goes_on(e, 60, 100.0)
        got.append((sent(), K.account(), least(K), len(K.active()), m.pos, m.mode(), [x[0] for x in exits()]))
    check("TC-SPH-0373", "the GTT has fired just before KILL is pressed, seen at once or seen late: KILL sells nothing more", got == [([("BUY", 200)], 0, 0, 0, None, "PAPER", [74.0])] * 2, (got, full()))

    from app.services import still_working as SW
    K, m, e, buy = app()
    C.RT._MANAGER = m
    none = SW._stops_stand("SNX_V1")
    buy()
    has = SW._stops_stand("SNX_V1")
    m.close_trade(reason="EOD", ltp=100.0)
    check("TC-SPH-0392", "the \"still working\" watcher says that the stop orders at the broker still stand only while the GTT of the open trade is there", (none, has, SW._stops_stand("SNX_V1")) == (False, True, False), (none, has))

    print("it cannot be placed, or is gone")
    K, m, e, buy = app()
    HOW["GTT"] = [C.refused("InputException", 422, 400)] * 2 + [C.gtt_taken]
    buy()
    goes_on(e, 8, 100.0)
    said = [a[0] for a in ALERTS]
    goes_on(e, 30, 100.0)
    ok = len(K.active()) == 1 and m.stop_at_zerodha()
    check("TC-SPH-0374", "Zerodha refuses the GTT twice: that is said once, it is tried again, and when it is there that is said too", said == ["GTT_FAIL"] and ok and codes() == ["GTT_FAIL", "SNX_STOP_BACK"], full())

    K, m, e, buy = app()
    HOW["GTT"] = C.refused("InputException", 422, 400)
    buy()
    goes_on(e, 60, 100.0)
    n = len(CUR["gtt"])
    goes_on(e, 10, 70.0)
    check("TC-SPH-0375", "Zerodha refuses it for good: the app's own stop sells, as without it", 3 <= n <= 6 and sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m) and closed() == [(200, "CLOSED", "SL")]
          and codes().count("GTT_FAIL") == 1, full())

    got = []
    for arrives in (1, 4, 30, None):
        K, m, e, buy = app()
        HOW["GTT"] = [C.gtt_lost(arrives), C.gtt_taken]
        buy()
        goes_on(e, 90, 100.0)
        one = len(K.active()), m.stop_at_zerodha()
        goes_on(e, 20, 74.0)
        got.append((one, sent(), clean(K, m)))
    check("TC-SPH-0376", "no answer to the GTT, and it is there a second, 4 or 30 seconds later, or never: in the end there is exactly one, and it sells once", got == [((1, True), [("BUY", 200)], True)] * 4, (got, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 40, 100.0)
    K.gtts[0]["status"] = "deleted"
    goes_on(e, 40, 100.0)
    one = codes(), len(K.active())
    K.gtts[-1]["status"] = "disabled"
    goes_on(e, 40, 100.0)
    K.gtts[-1]["status"] = "deleted"
    goes_on(e, 60, 100.0)
    three = len(K.gtts), len(K.active())
    goes_on(e, 10, 70.0)
    check("TC-SPH-0377", "somebody deletes the GTT in Kite: said, and placed again; the third time it is left out, and the app's own stop sells", one == (["GTT_FAIL", "SNX_STOP_BACK"], 1) and three == (3, 0)
          and sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m), (one, three, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    K.gtt_blind = True
    goes_on(e, 120, 100.0)
    q = codes(), len(K.gtts)
    K.gtt_blind = False
    goes_on(e, 20, 74.0)
    check("TC-SPH-0378", "the list of GTTs cannot be read for two minutes: nothing is concluded from that, no second GTT, no alarm", q == ([], 1) and sent() == [("BUY", 200)] and clean(K, m), (q, full()))

    print("it fires, but does not sell")
    K, m, e, buy = app()
    K.gtt_fill = "none"
    buy()
    goes_on(e, 5, 100.0)
    HOW["SELL"] = C.at_once
    goes_on(e, 60, 60.0)
    check("TC-SPH-0379", "the price jumps past the limit: the order of the GTT rests at 71.45 while the option trades at 60. The app takes it over, takes it back after 25 seconds and sells the units itself: "
          "sold once", sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m) and closed() == [(200, "CLOSED", "SL")] and K.book[1]["status"] == "CANCELLED", full())

    K, m, e, buy = app()
    K.gtt_fill = 80
    buy()
    goes_on(e, 60, 74.0)
    check("TC-SPH-0380", "the order of the GTT sells 80 of 200 units and rests: the other 120 are sold by the app, and the price of the trade is the average",
          sent() == [("BUY", 200), ("SELL", 120)] and clean(K, m) and closed() == [(200, "CLOSED", "SL")] and exits()[0][0] < 90, full())

    K, m, e, buy = app()
    K.gtt_fill = "refused"
    buy()
    goes_on(e, 20, 74.0)
    check("TC-SPH-0381", "the GTT fires, and Zerodha refuses the order it sends: said, and the app sells at once", sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m)
          and "GTT_FAIL" in codes() and closed() == [(200, "CLOSED", "SL")], full())

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    K.fires = False                                        # Zerodha does not trade at the stop, the app sees the price
    t = CLOCK.t
    goes_on(e, 12, 74.9)
    check("TC-SPH-0382", "the app sees the stop price and the GTT does not fire: the app waits about 2 seconds for it, takes it off and sells", sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m)
          and K.fills[-1][0] - t <= 8 and closed() == [(200, "CLOSED", "SL")], (K.fills[-1][0] - t, full()))

    print("it cannot be taken off")
    got = []
    for blind, most in ((False, 36), (True, 75)):
        K, m, e, buy = app()
        buy()
        goes_on(e, 5, 100.0)
        K.fires, K.gtt_can_go, K.gtt_blind = False, False, blind
        t = CLOCK.t
        goes_on(e, 90, 70.0)
        took = K.fills[-1][0] - t
        said, left = codes().count("GTT_CANCEL_FAIL"), m._stops_left().ids()
        K.gtt_can_go, K.gtt_blind = True, False
        goes_on(e, 60, 70.0)
        got.append((sent(), took <= most, said >= 1, len(left), clean(K, m)))
    check("TC-SPH-0383", "Zerodha does not take the GTT off, or its list of GTTs cannot be read either (75 s): the sale does not wait much longer than half a minute (36 s at most); it is said, and the GTT is taken off as soon as "
          "that works", got == [([("BUY", 200), ("SELL", 200)], True, True, 1, True)] * 2, (got, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    K.fires = False
    keep = m._off
    m._off = lambda *a: 1 / 0
    goes_on(e, 15, 70.0)
    m._off = keep
    goes_on(e, 30, 70.0)
    check("TC-SPH-0384", "a fault in the code of the stop order: the app sells all the same, and the GTT is taken off", sent() == [("BUY", 200), ("SELL", 200)] and clean(K, m), full())

    print("units")
    K, m, e, buy = app()
    HOW["BUY"], K.can_cancel = C.rests(100, 60), False
    buy()
    goes_on(e, 5, 100.0)
    q1 = [g["orders"][0]["quantity"] for g in K.active()]
    goes_on(e, 70, 100.0)
    q2, n = [g["orders"][0]["quantity"] for g in K.active()], m.pos.qty
    goes_on(e, 20, 74.0)
    check("TC-SPH-0385", "half of the buy fills, the rest a minute later: the GTT covers 100 units, then a new one 200, never two at a time", q1 == [100] and q2 == [200] and n == 200
          and sent() == [("BUY", 200)] and clean(K, m) and codes().count("GTT_FAIL") == 0, (q1, q2, n, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 60, 100.0)
    K.fills.append((CLOCK.t, SYM, -200))                   # sold in Kite
    K.book.append(dict(K.book[0], order_id="hand", transaction_type="SELL", tag=None, price=100.0, order_timestamp=C.naive_ist(CLOCK.t)))
    goes_on(e, 90, 100.0)
    check("TC-SPH-0386", "the user sells it in Kite: the GTT is taken off within a minute or two, for it would open a new position", not K.active() and K.account() == 0 and "BROKER_FLAT" in codes(), full())      # ── SAME_STRIKE_20270101 ── (WAS SNX_NOT_THERE: now it is booked at the price got in Kite)

    print("the app is closed")
    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    CLOCK.t += 600
    K, m, e, buy = again(K, t0="12:20", t1="12:22")
    goes_on(e, 30, 100.0)
    one = len(K.gtts), len(K.active()), m.stop_at_zerodha()
    goes_on(e, 20, 74.0)
    check("TC-SPH-0387", "the app is started again with an open trade: its GTT is found again, no second one, and it sells", one == (1, 1, True) and sent() == [("BUY", 200)] and clean(K, m), (one, full()))

    got = []
    for fill, late in (("all", 0), ("none", 0)):
        K, m, e, buy = app()
        buy()
        goes_on(e, 5, 100.0)
        CLOCK.t += 300
        K.gtt_fill = fill
        K.market(SYM, 74.0)
        K, m, e, buy = again(K, t0="12:20", t1="12:22")
        goes_on(e, 60, 60.0)
        got.append((sent(), exits()[0][1], clean(K, m), exits()[0][0]))
    check("TC-SPH-0388", "the GTT fires while the app is closed: after the start the trade is booked as a stop at the price Zerodha got for it; when its order still rests, the app takes it over and sells",
          got[0] == ([("BUY", 200)], "SL", True, 74.0) and got[1][:3] == ([("BUY", 200), ("SELL", 200)], "SL", True), (got, full()))

    got = []
    for lose in (STOP, None):
        K, m, e, buy = app()
        HOW["GTT"] = [C.gtt_lost(2), C.gtt_taken]
        real = m._not_placed
        m._not_placed = lambda *a: None                    # the app is closed right after it was sent
        buy()
        CLOCK.t += 30
        if lose:
            lose.write_text("{broken")
        K, m, e, buy = again(K, t0="12:05", t1="12:06")
        goes_on(e, 40, 100.0)
        one = len(K.active()), m.stop_at_zerodha()
        goes_on(e, 20, 74.0)
        got.append((one, sent(), clean(K, m)))
    check("TC-SPH-0389", "the app is closed after the GTT was sent and before its number is known, and also when the note is damaged: after the start it is found in Zerodha's list, not placed twice",
          got == [((1, True), [("BUY", 200)], True)] * 2, (got, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    K.fires, K.gtt_can_go = False, False
    goes_on(e, 60, 70.0)
    K.gtt_can_go = True
    K, m, e, buy = again(K, t0="12:20", t1="12:22")
    goes_on(e, 60, 70.0)
    check("TC-SPH-0390", "a GTT that could not be taken off, and the app is closed: after the start it is taken off", clean(K, m), full())

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    row = rows("state='OPEN'")[0]
    C.T.BOOK.execute("UPDATE paper_trades SET state='CLOSED', exit_time=?, exit_price=100, exit_reason='MANUAL' WHERE paper_trade_id=?", (int(CLOCK.t), row["paper_trade_id"]))
    K, m, e, buy = again(K, t0="12:20", t1="12:22")
    goes_on(e, 60, 100.0)
    check("TC-SPH-0391", "the trade is closed in the book, and its GTT is still active at Zerodha (an orphan): after the start it is taken off", not K.active() and m.stop is None and not STOP.exists(), full())

    print("what the independent review found")
    K, m, e, buy = app()
    HOW["BUY"], K.can_cancel = C.rests(100, 60), False
    buy()
    goes_on(e, 30, 100.0)
    K.gtt_can_go, off = False, m._take_off

    def dark(p, s):                                        # the lists fail in the middle of the change
        m._listed = lambda: None
        try:
            return off(p, s)
        finally:
            del m._listed
    m._take_off = dark
    goes_on(e, 90, 100.0)
    two, said = len(K.active()), codes().count("GTT_FAIL")
    m._take_off, K.gtt_can_go = off, True
    goes_on(e, 30, 100.0)
    q = [g["orders"][0]["quantity"] for g in K.active()]
    goes_on(e, 20, 74.0)
    check("TC-SPH-0393", "more units came in, and the old GTT can neither be taken off nor read: no second one is placed beside it, that is said, and later one for all units takes its place",
          two == 1 and said == 1 and q == [200] and sent() == [("BUY", 200)] and clean(K, m), (two, said, q, full()))

    got = []
    for lag, fill in ((25, "all"), (0, "none"), (0, "all")):
        K, m, e, buy = app()
        ZE._start_bg = lambda fn, name: None               # (its watch cannot reach the relay either)
        HOW["GTT"] = [C.gtt_lost(None), C.gtt_lost(3), C.gtt_taken]
        buy()
        K.lag, K.gtt_fill = lag, fill
        EVENTS.append((CLOCK.t + 3, lambda K=K: K.market(SYM, 74.0)))
        goes_on(e, 4, 100.0)
        fired = K.gtts[0]["status"]
        goes_on(e, 90, 74.0)
        goes_on(e, 60, 74.0)
        ZE._start_bg = watch
        got.append((fired, K.account(), least(K), m.pos, len(K.active()), exits()[0][1]))
    K, m, e, buy = app()
    ZE._start_bg = lambda fn, name: None
    HOW["GTT"] = [C.gtt_lost(None), C.gtt_lost(20), C.gtt_taken]
    buy()
    K.fires = False
    goes_on(e, 60, 74.0)
    ZE._start_bg = watch
    check("TC-SPH-0400", "a GTT without an answer reaches Zerodha only after the app has sold at the stop: it is found and taken off", sent() == [("BUY", 200), ("SELL", 200)] and len(K.gtts) == 1 and clean(K, m), full())
    check("TC-SPH-0394", "a GTT whose answer was lost fires before the app knows its number, with holdings that are 25 seconds behind, or with an order that rests: it is recognised, one sale",
          got == [("triggered", 0, 0, None, 0, "SL")] * 3, (got, full()))

    got = []
    for fill in ("all", "none"):
        K, m, e, buy = app()
        ZE._start_bg = lambda fn, name: None
        HOW["GTT"] = [C.gtt_lost(None), C.gtt_lost(2), C.gtt_taken]
        buy()
        CLOCK.t += 30
        C.happens(CLOCK.t)
        K.gtt_fill = fill
        K.market(SYM, 74.0)
        n = len(K.gtts)
        K, m, e, buy = again(K, t0="12:05", t1="12:06")
        goes_on(e, 90, 74.0)
        ZE._start_bg = watch
        got.append((n, len(K.gtts), sent()[1:], exits()[0][1], clean(K, m)))
    check("TC-SPH-0395", "the same, and the app was closed meanwhile: after the start the trade is booked as a stop, no second GTT is placed",
          got == [(1, 1, [], "SL", True), (1, 1, [("SELL", 200)], "SL", True)], (got, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 60, 100.0)
    K.gtt_late = K.order_late = 40
    goes_on(e, 120, 74.0)
    check("TC-SPH-0396", "the GTT has sold, and both lists of Zerodha are 40 seconds behind while its holdings show it at once: the app sends no sale, and books Zerodha's price when it is listed",
          sent() == [("BUY", 200)] and clean(K, m) and exits() == [(74.0, "SL")], full())
    free = [who for who in ("SNX_V1", "EMC_V1", "VET_V1") if C.BT.LEDGER.block(SYM, who, "BUY") is None]      # ── OWN_STOP_20270102 ── (DEF-494)
    check("TC-STRK-0438", "...that stop order was let go of before the lists came, so the app took it for an old one that has fired. Its sale is booked as this trade's: the option is free for the next trade, "
          "of Sphinx and of the others, and the user is not told of an unintended trade", "SNX_STOP_LATE" not in codes() and len(free) == 3, (free, codes()))      # ── LATE_STOPS_20270102 ── (DEF-501: was told)

    K, m, e, buy = app()
    buy()
    goes_on(e, 60, 100.0)
    K.gtt_blind = K.blind = True
    goes_on(e, 90, 74.0)
    K.gtt_blind = K.blind = False
    goes_on(e, 260, 100.0)
    told = [a[1] for a in ALERTS if "has TRIGGERED" in str(a[1])]
    check("TC-LSTOP-0065", "both lists cannot be read for 90 seconds, and the stop order sells the option in that time: the app sends no sale, the trade is closed once, and the user is not told of an unintended trade",
          sent() == [("BUY", 200)] and clean(K, m) and len(exits()) == 1 and not told, (told, codes(), full()))

    K, m, e, buy = app()
    HOW["GTT"] = C.refused("InputException", 422, 400)
    buy()
    goes_on(e, 40, 100.0)
    m.close_trade(reason="EOD", ltp=100.0)
    goes_on(e, 5, 100.0)
    ALERTS.clear()
    buy(SYM2)
    goes_on(e, 20, 100.0)
    second = codes()
    HOW.clear()
    m.close_trade(reason="EOD", ltp=100.0)
    ALERTS.clear()
    goes_on(e, 5, 100.0)
    buy()
    goes_on(e, 20, 100.0)
    check("TC-SPH-0397", "the GTT of one trade is refused, and that of the next one too: said for each. A third one that is placed at once says nothing", second.count("GTT_FAIL") == 1 and codes() == []
          and m.stop_at_zerodha(), (second, full()))

    K, m, e, buy = app()
    HOW["GTT"] = [C.gtt_lost(None), C.gtt_lost(None), C.gtt_taken]
    K.gtt_blind = True
    buy()
    m.close_trade(reason="EOD", ltp=100.0)
    goes_on(e, 70, 100.0)
    ALERTS.clear()
    buy(SYM2)
    goes_on(e, 60, 100.0)
    a = codes()
    K.gtt_blind = False
    goes_on(e, 60, 100.0)
    check("TC-SPH-0398", "an earlier GTT without an answer, and the list of GTTs cannot be read: that the new trade has no stop order is said, and it gets one when the list is back",
          a.count("GTT_FAIL") == 1 and m.stop_at_zerodha() and len(K.active()) == 1 and "SNX_STOP_BACK" in codes(), (a, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 5, 100.0)
    g = K.gtts[0]
    K.market(SYM, 74.0)
    g["updated_at"] = C.naive_ist(CLOCK.t - 86400)
    m._stops_left().add("7999", SYM, "x")
    m._stops_left().add(str(g["id"]), SYM, "x")
    m._take_left_off(CLOCK.t, True)
    check("TC-SPH-0399", "a left-over GTT that fired on an earlier day: nothing to take off, and no alarm that its order is still open", not m._stops_left().ids() and "SNX_STOP_OPEN" not in codes(), full())
    m.stop = None

    print("what its second look found")
    got = []
    for fill in ("all", "none"):
        K, m, e, buy = app()
        buy()
        goes_on(e, 5, 100.0)
        K.gtt_fill = fill
        a_day_ago(K)
        K, m, e, buy = again(K, t0="09:06", t1="09:08")
        goes_on(e, 900, 60.0)
        got.append((sent()[1:], exits(), K.account(), m.pos, "BROKER_UNREADABLE" in codes()))
    check("TC-SPH-0401", "the GTT fired yesterday while the app was closed, and today's list of orders is empty. It had sold: booked at the stop's price, no sale. Its order had rested "
          "unsold: the app sells the 200 units today", got[0] == ([], [(75.0, "SL")], 0, None, False) and got[1][0] == [("SELL", 200)] and got[1][2:] == (0, None, False)
          and len(got[1][1]) == 1, (got, full()))

    got = []
    for why in ("SL", "EOD"):
        K, m, e, buy = app()
        if why == "EOD":
            ZE._start_bg = lambda fn, name: None
            HOW["GTT"] = C.gtt_lost(None)
        buy()
        goes_on(e, 40, 100.0)
        K.gtt_can_go = K.fires = False
        real, t0 = K.positions, CLOCK.t
        K.positions = lambda: {"net": [], "day": []} if CLOCK.t < t0 + 600 else real()
        if why == "EOD":
            m.close_trade(reason="EOD", ltp=100.0)
        goes_on(e, 300, 74.0 if why == "SL" else 100.0)
        ZE._start_bg = watch
        got.append((sent()[1:], K.account(), exits()[0][1], [f[0] - t0 for f in K.fills if f[2] < 0][0] < 120))
    check("TC-SPH-0402", "its GTT cannot be taken off (or never answered), and Zerodha shows no holdings at all by mistake: after a minute the list of orders counts again, the option is "
          "sold, never booked as gone", got == [([("SELL", 200)], 0, "SL", True), ([("SELL", 200)], 0, "EOD", True)], (got, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 60, 100.0)
    K.gtt_can_go = False
    m.close_trade(reason="EOD", ltp=100.0)
    goes_on(e, 60, 100.0)
    ALERTS.clear()
    no = buy()
    said = codes()
    other = buy(SYM2)
    m.close_trade(reason="EOD", ltp=100.0)
    goes_on(e, 60, 100.0)
    K.gtt_can_go = True
    yes = buy()
    goes_on(e, 5, 100.0)
    check("TC-SPH-0403", "the GTT of a trade that is over cannot be taken off: the same option is not bought again, and that is said; another one is; once it is off, the same one too",
          no is None and "NO_NEW_TRADES" in said and other is not None and yes is not None and len([g for g in K.active() if g["condition"]["tradingsymbol"] == SYM]) == 1, (no, said, other, yes, full()))

    K, m, e, buy = app()
    buy()
    goes_on(e, 60, 100.0)
    K.gtt_late, K.order_late, K.lag = 20, 20, 25
    goes_on(e, 240, 74.0)
    check("TC-SPH-0404", "the GTT has sold, and Zerodha shows it nowhere for 20 seconds, the holdings for 25: one sale", sent() == [("BUY", 200)] and clean(K, m) and exits() == [(74.0, "SL")], full())

    print(f"\n{'FAILED: ' + ', '.join(C.T.FAILS) if C.T.FAILS else 'all passed'}")
    return 1 if C.T.FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(C.T.TMP, ignore_errors=True)
    sys.exit(rc)
