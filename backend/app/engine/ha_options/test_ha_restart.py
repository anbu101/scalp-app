# backend/app/engine/ha_options/test_ha_restart.py
#
# ── HA_RESTART_20261225 ── (DEF-295, DEF-260) After a restart of the app Harbor
# (HA_V1) watches its open LIVE trade again: stop on the candle close, close at the
# day's end, KILL, loss limit. Before, the trade stayed a row in the trades table and
# HATradeManager._live was empty, so nothing but the target order could close it.
# The rig of test_ha_exit_fill.py is used: the real chain down to a fake Kite, a fake
# clock (nothing waits), a throw-away HOME. A "restart" is a new manager on the same
# broker and the same database.
#   TC-CLOSE-0050 … 0109, 0300 … 0318: the ids are printed beside each check.
# Run:  cd backend && PYTHONPATH=$PWD python3 app/engine/ha_options/test_ha_restart.py
import asyncio
import json
import sys
import threading
import types
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.ha_options.test_ha_exit_fill as H               # noqa: E402  (sets HOME first)
from app.engine.ha_options.test_ha_exit_fill import (             # noqa: E402
    BT, HTM, LOT, SENT, SYM, Rig, alerts, audit, check, fire_gtt, get_conn, insert_trade, later, pages, row)
import app.engine.ha_options.ha_tick_engine as HTE                # noqa: E402
import app.engine.ha_options.ha_runtime as RT                     # noqa: E402
import app.event_bus.alert_words as AW                            # noqa: E402
import app.execution.kill_switch as KS                            # noqa: E402
import app.risk.risk_mtm_guard as MTM                             # noqa: E402
import app.db.sqlite as DBS                                       # noqa: E402
from app.core.ha_engine_registry import HA_ENGINE_REGISTRY        # noqa: E402
from app.engine.ha_options.ha_signal_engine import HACandle, HASignalEngine   # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 21, 11, 0, tzinfo=IST).timestamp()        # SYM expires on 23 Dec 2026
SL, TP = 80.35, 101.35
HTE.get_ws_engines = lambda: []


def mode(m, trade_on=True):
    (H.APP / "strategies" / "HA_V1.json").write_text(json.dumps({"trade_execution_mode": m}))
    H.trading(trade_on)


def rig():
    HTM.time.t = NOW
    mode("LIVE")
    r = Rig()
    HA_ENGINE_REGISTRY.clear()
    BT._FLAT_SEEN.clear()
    BT.reset_app_orders()
    BT._INTENTS.clear()
    for f in Path(BT.INTENT_DIR).glob("*exit_intent*"):
        f.unlink()
    r.m = None
    return r


def trade(r, *, state="PROTECTED", qty=LOT, side="CE", sym=SYM, oid="E1", age=600, bought=True, tp=TP):
    """What the run before the restart left: the row, the buy at the broker and, for a
    PROTECTED row, its target order."""
    if bought:
        r.k.outside(oid, "BUY", qty, 89.95) if sym == SYM else None
    tid = str(uuid.uuid4())
    insert_trade(trade_id=tid, strategy_id="HA_V1", slot=side, symbol=sym, token=0,
                 entry_price=92.65 if state == "BUY_PLACED" else 89.95, qty=qty, buy_order_id=oid,
                 sl_price=SL, tp_price=tp, tp_mode="GTT")
    c = get_conn()
    c.execute("UPDATE trades SET entry_time=? WHERE trade_id=?", (int(HTM.time.t - age), tid))
    if state == "PROTECTED":
        gid = target(r, qty=qty)
        c.execute("UPDATE trades SET sl_order_id=?, state='PROTECTED' WHERE trade_id=?", (str(gid), tid))
    c.commit()
    return tid


def target(r, qty=LOT, px=TP, **kw):
    return r.k.place_gtt(trigger_type="single", tradingsymbol=SYM, trigger_values=[px], last_price=90.0,
                         orders=[{"transaction_type": "SELL", "quantity": qty, "price": 101.05}], **kw)["trigger_id"]


def restart(r, executor="same", old=None):
    """A new process: a new manager, nothing in memory."""
    r.sig = HASignalEngine(max_trades_per_side=10)
    r.m = HTM.HATradeManager(strategy_id="HA_V1", trade_mode="LIVE",
                             executor=r.ex if executor == "same" else executor, signal_engine=r.sig,
                             config={"risk_reward_ratio": 2.0, "quantity": {"lots": 1, "lot_size": LOT}})
    return r.m


def cycle(r, n=1, step=30):
    """The engine's 30 s loop."""
    for _ in range(n):
        later(step)
        r.m.reconcile_gtt_exits()


def close(r, px):
    """A one-minute candle of the contract closed at px."""
    r.k.px[SYM] = px
    r.m.check_sl_on_close(SYM, px)


def is_open(tid):
    return row(tid).get("exit_time") is None


def engine(r, executor="same"):
    e = HTE.HAOptionsTickEngine(executor=r.ex if executor == "same" else executor,
                                config={"quantity": {"lots": 1, "lot_size": LOT}}, trade_mode="LIVE")
    r.m = e._trade_manager
    return e


class Stop(BaseException):
    pass


# ── the fault itself ──────────────────────────────────────────────────────────
def t_loaded():
    r = rig()
    tid = trade(r)
    m = restart(r)
    t = m._live.get("CE")
    got = t and (t.trade_id, t.symbol, t.side, t.qty, t.entry_price, t.sl_price, t.tp_price,
                 t.entry_order_id, t.tp_gtt_id, t.fill_confirmed)
    check("TC-CLOSE-0050 after a restart the open LIVE trade is in the manager again, whole: contract, "
          "side, quantity, entry, stop, target, buy order, target order",
          got == (tid, SYM, "CE", LOT, 89.95, SL, TP, "E1", "901", True), got)
    close(r, 84.0)
    check("TC-CLOSE-0050b …a candle above the stop sells nothing", not r.sells() and is_open(tid), r.sells())
    close(r, 79.0)
    db = row(tid)
    check("TC-CLOSE-0051 the first candle at or below the stop after the restart sells the lot once and books "
          "it as SL at its fill; the target order is gone", len(r.sells()) == 1 and r.k.net[SYM] == 0
          and db.get("exit_reason") == "SL" and db.get("exit_price") == 76.65 and not r.k.gtts
          and not m._live, (r.sells(), db, r.k.gtts))
    close(r, 78.0)
    cycle(r, 2)
    check("TC-CLOSE-0051b …nothing more is sold afterwards", len(r.sells()) == 1, r.sells())


def t_eod_modes():
    for md, on in (("LIVE", True), ("PAPER", True), ("OFF", True), ("PAPER", False), ("LIVE", False)):
        r = rig()
        tid = trade(r)
        mode(md, on)
        m = restart(r)
        loaded = "CE" in m._live
        m.eod_squareoff()
        db = row(tid)
        tc = "TC-CLOSE-0052" if (md, on) == ("LIVE", True) else "TC-CLOSE-0053"
        check(f"{tc} [{md}, Trading {'on' if on else 'off'}] the day's end after a restart sells the "
              f"open LIVE trade and books it", loaded and len(r.sells()) == 1 and r.k.net[SYM] == 0
              and db.get("exit_reason") == "EOD_SQUARE_OFF" and db.get("exit_time"), (loaded, r.sells(), db))
    r = rig()
    tid = trade(r)
    mode("PAPER")
    m = restart(r)
    r.k.sells_do = "reject"
    m.eod_squareoff()
    check("TC-CLOSE-0053b [PAPER] the sell is refused: the trade stays open and the signal engine still knows it",
          is_open(tid) and "CE" in m._live and r.sig.ce_in_trade is True, (row(tid), r.sig.ce_in_trade))
    r = rig()
    tid = trade(r)
    mode("PAPER")
    m = restart(r)
    close(r, 79.0)
    check("TC-CLOSE-0053c [PAPER] the stop works too", len(r.sells()) == 1 and not is_open(tid), r.sells())


def t_no_session():
    r = rig()
    tid = trade(r)
    m = restart(r, executor=None)
    ok = "CE" in m._live
    for _ in range(7):
        close(r, 79.0)
        later(60)
    check("TC-CLOSE-0054 the app starts before the broker login: the trade is loaded; at the stop nothing can "
          "be sent, the side is not given up, the user is told once",
          ok and is_open(tid) and not m._exit_halted and len(pages()) == 1, (ok, m._exit_halted, pages()))
    m.executor = r.ex
    cycle(r)
    check("TC-CLOSE-0054b …once logged in it sells within half a minute, once", len(r.sells()) == 1
          and row(tid).get("exit_reason") == "SL", (r.sells(), row(tid)))


# ── the buy ───────────────────────────────────────────────────────────────────
def t_fill_unconfirmed():
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    m = restart(r)
    ok = "CE" in m._live
    cycle(r)
    db = row(tid)
    check("TC-CLOSE-0055 the buy had filled but the app restarted before reading it: entry corrected to the "
          "fill, one target order placed and linked", ok and db.get("entry_price") == 89.95
          and db.get("state") == "PROTECTED" and len(r.k.gtts) == 1 and db.get("sl_order_id") == "901",
          (db, r.k.gtts))
    cycle(r, 3)
    check("TC-CLOSE-0055b …and no second one later", len(r.k.gtts) == 1, r.k.gtts)
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0055c …nor after another restart", len(r.k.gtts) == 1
          and r.m._live["CE"].tp_gtt_id == "901", r.k.gtts)


def t_target_already_there():
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    gid = target(r)
    other = target(r, px=120.0)                      # not Harbor's: another price
    real = r.k.get_gtts
    r.k.get_gtts = lambda: [dict(id=g["id"], status=g["status"], orders=g["orders"], condition={
        "tradingsymbol": g["tradingsymbol"], "trigger_values": g["trigger_values"]}) for g in real()]
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0056 the target order was placed just before the restart but not yet written down: it is "
          "linked, not placed a second time", set(r.k.gtts) == {gid, other}
          and row(tid).get("sl_order_id") == str(gid), (r.k.gtts, row(tid)))


def t_exit_before_link():
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    target(r)
    restart(r)
    r.m.eod_squareoff()                              # before the first 30 s look
    db = row(tid)
    check("TC-CLOSE-0088 the exit comes before that target order was linked: it is found and removed (it would later "
          "sell lots that are gone), one sell, the entry booked at its fill", not r.k.gtts and len(r.sells()) == 1
          and r.k.net[SYM] == 0 and db.get("entry_price") == 89.95 and db.get("exit_time"), (r.k.gtts, r.sells(), db))
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    r.k.get_gtts = lambda: (_ for _ in ()).throw(RuntimeError("gtt: 504"))
    restart(r)
    r.m.eod_squareoff()
    check("TC-CLOSE-0088b …the list cannot be read: the exit still goes out (once), and the user is told to delete "
          "the order in Kite", len(r.sells()) == 1 and not is_open(tid) and "delete it" in str(pages()),
          (r.sells(), pages()))


def t_targets_unreadable():
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    good = r.k.get_gtts

    def bad():
        raise RuntimeError("gtt: 504")
    r.k.get_gtts = bad
    restart(r)
    cycle(r, 2)
    none = not r.k.gtts and r.m._live.get("CE") is not None
    r.k.get_gtts = good
    cycle(r, 2)
    check("TC-CLOSE-0057 the broker's target orders cannot be read: none is placed blind; once readable, "
          "exactly one", none and len(r.k.gtts) == 1 and row(tid).get("state") == "PROTECTED", (none, r.k.gtts))
    r = rig()
    tid = trade(r, state="BUY_PLACED")
    r.k.outside("M1", "SELL", LOT, 95.0)             # sold by hand while the app was down
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0057b the lots were sold by hand meanwhile: no target order is placed (it would open a "
          "short)", "CE" in r.m._live and not r.k.gtts and not r.sells(), (r.k.gtts, r.sells()))
    r.m.eod_squareoff()
    db = row(tid)
    check("TC-CLOSE-0057c …the day's end books it at the hand's price, without a sell", not r.sells()
          and db.get("exit_time") and db.get("exit_price") == 95.0, db)


def t_buy_working():
    r = rig()
    tid = trade(r, state="BUY_PLACED", bought=False)
    r.k._new("E1", SYM, "BUY", LOT, 92.65)
    restart(r)
    cycle(r, 3)
    check("TC-CLOSE-0058 the buy is still working at the broker: the trade stays, no target order, nothing sold",
          "CE" in r.m._live and is_open(tid) and not r.k.gtts and not r.sells(), (row(tid), r.k.gtts))
    r.k.fill("E1", price=90.10)
    cycle(r)
    check("TC-CLOSE-0058b …it fills later: price corrected, target order placed", row(tid).get("entry_price") == 90.1
          and len(r.k.gtts) == 1, (row(tid), r.k.gtts))
    r = rig()
    tid = trade(r, state="BUY_PLACED", bought=False)
    r.k._new("E1", SYM, "BUY", LOT, 92.65)
    restart(r)
    close(r, 79.0)
    db = row(tid)
    check("TC-CLOSE-0059 the stop comes while the buy is still working: the buy is cancelled (it could fill after "
          "the close), nothing is sold, the trade is taken off as never bought",
          r.k.o("E1")["status"] == "CANCELLED" and not r.sells() and db.get("exit_reason") == "ENTRY_REJECTED"
          and "CE" not in r.m._live, (r.k.book, db))


def t_buy_dead():
    r = rig()
    tid = trade(r, state="BUY_PLACED", bought=False)
    r.k._new("E1", SYM, "BUY", LOT, 92.65)["status"] = "REJECTED"
    restart(r)
    cycle(r)
    db = row(tid)
    check("TC-CLOSE-0060 the buy was rejected while the app was down: taken off as never bought, nothing sold, no "
          "target order, the side free again", db.get("exit_reason") == "ENTRY_REJECTED" and db.get("exit_price") is None
          and not r.sells() and not r.k.gtts and not r.m._has_open_trade() and r.sig.can_enter("CE")[0], db)
    r = rig()
    tid = trade(r, state="BUY_PLACED", qty=2 * LOT, bought=False)
    r.k._new("E1", SYM, "BUY", 2 * LOT, 92.65)
    r.k.fill("E1", LOT, price=90.0)
    r.k.o("E1").update(status="CANCELLED", pending_quantity=0)
    restart(r)
    cycle(r)
    gq = [g["orders"][0]["quantity"] for g in r.k.gtts.values()]
    check("TC-CLOSE-0061 the buy ended half filled: the half is kept and protected, the user told", is_open(tid)
          and "CE" in r.m._live and gq == [LOT] and any("65 of 130" in a for a in alerts()), (gq, alerts()))
    close(r, 79.0)
    check("TC-CLOSE-0061b …and only that half is sold", [s["quantity"] for s in r.sells()] == [LOT]
          and r.k.net[SYM] == 0 and not is_open(tid), r.sells())


def t_earlier_day():
    r = rig()
    tid = trade(r, state="BUY_PLACED", age=3 * 86400)
    r.k.book.clear()                                 # the broker's book is a new day's
    restart(r)
    cycle(r)
    check("TC-CLOSE-0062 bought on an earlier day (not in today's book), the lots are in Kite: watched, one target "
          "order, not taken for a dead buy", is_open(tid) and "CE" in r.m._live and len(r.k.gtts) == 1,
          (row(tid), r.k.gtts))
    close(r, 79.0)
    check("TC-CLOSE-0062b …and the stop sells it", len(r.sells()) == 1 and r.k.net[SYM] == 0, r.sells())
    r = rig()
    tid = trade(r, state="BUY_PLACED", age=3 * 86400)
    r.k.book.clear()
    r.k.net.clear()                                  # and nothing is held
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0063 …but Kite does not show the lots: no order of any kind, not booked by itself, the user "
          "told once", "CE" in r.m._live and is_open(tid) and not r.sells() and not r.k.gtts and len(pages()) == 1,
          (row(tid), pages()))
    r.m.eod_squareoff()
    first = is_open(tid)
    cycle(r, 5)
    db = row(tid)
    check("TC-CLOSE-0063b …asked to close: one flat answer books nothing; it is booked once it stayed flat for two "
          "minutes, without a made-up price, and still nothing is sold", first and db.get("exit_time")
          and db.get("exit_price") is None and not r.sells(), (first, db))


# ── closed while the app was down ─────────────────────────────────────────────
def t_closed_meanwhile():
    for md in ("LIVE", "PAPER", "OFF"):
        r = rig()
        tid = trade(r)
        fire_gtt(r, 901)
        mode(md)
        restart(r)
        cycle(r)
        db = row(tid)
        check(f"TC-CLOSE-0064 [{md}] the target order filled while the app was down: booked GTT_TP at its price, "
              f"nothing sold, the side free again", db.get("exit_reason") == "GTT_TP" and db.get("exit_price") == TP
              and not r.sells() and not r.m._has_open_trade() and not r.sig.ce_in_trade, (db, r.sells()))
    r = rig()
    tid = trade(r)
    r.k.outside("A1", "SELL", LOT, 70.0)             # an older sell of the same contract, before this trade
    r.k.outside("A0", "BUY", LOT, 60.0)
    r.k.book[1]["order_timestamp"] = "2026-12-21 09:20:00"
    r.k.outside("M1", "SELL", LOT, 95.0)             # sold by hand
    r.k.book[-1]["order_timestamp"] = "2026-12-21 10:55:00"
    restart(r)
    close(r, 79.0)
    db = row(tid)
    check("TC-CLOSE-0065 sold by hand while the app was down: the stop sells nothing, the trade is booked at the "
          "hand's price (not an older sell's), the armed target order is removed", not r.sells() and r.k.net[SYM] == 0
          and db.get("exit_time") and db.get("exit_price") == 95.0 and not r.k.gtts, (r.sells(), db, r.k.gtts))


def t_empty_answer():
    r = rig()
    tid = trade(r)
    held = dict(r.k.net)
    r.k.net.clear()                                  # read empty around the login
    restart(r)
    close(r, 79.0)
    quiet = not pages()
    cycle(r)
    check("TC-CLOSE-0066 empty positions answers after the restart are no proof: not booked, the target order "
          "kept, nothing sold; the user is told when the second look finds the same", is_open(tid) and "CE" in r.m._live
          and not r.sells() and 901 in r.k.gtts and quiet and len(pages()) == 1, (row(tid), r.k.gtts, pages()))
    r.k.net.update(held)
    cycle(r)
    check("TC-CLOSE-0066b …the lots show again: the stop's sell goes out, once", len(r.sells()) == 1
          and row(tid).get("exit_reason") == "SL" and r.k.net[SYM] == 0, (r.sells(), row(tid)))


def t_unreadable():
    r = rig()
    tid = trade(r)
    r.k.positions_down = True
    restart(r)
    cycle(r, 2)
    ok = "CE" in r.m._live and is_open(tid)
    for _ in range(6):
        close(r, 79.0)
        later(60)
    check("TC-CLOSE-0067 the broker's positions cannot be read since the start: the trade is watched, no blind sell "
          "(it may have been sold meanwhile), the side is not given up, told once", ok and not r.sells()
          and is_open(tid) and not r.m._exit_halted and len(pages()) == 1, (ok, r.sells(), r.m._exit_halted, pages()))
    r.k.positions_down = False
    cycle(r)
    check("TC-CLOSE-0067b …readable again: sold once", len(r.sells()) == 1 and not is_open(tid), r.sells())
    r = rig()
    tid = trade(r)
    restart(r)
    r.k.sells_do = "reject"
    close(r, 79.0)                                   # the lots were seen, the sell refused
    r.k.sells_do, r.k.positions_down = "fill", True
    later(60)
    close(r, 78.0)
    check("TC-CLOSE-0067c positions seen once since the start, unreadable later: the exit goes out, as before",
          len(r.sells()) == 2 and not is_open(tid), r.sells())


def t_shared():
    r = rig()
    tid = trade(r)
    r.other_holds(LOT)
    restart(r)
    close(r, 79.0)
    check("TC-CLOSE-0068 another strategy holds the same contract: after the restart Harbor sells its own lot only",
          [s["quantity"] for s in r.sells()] == [LOT] and r.k.net[SYM] == LOT and not is_open(tid), r.sells())
    r = rig()
    tid = trade(r)
    r.other_holds(LOT)
    r.k.outside("M1", "SELL", LOT, 95.0)             # Harbor's lot sold by hand while the app was down
    restart(r)
    r.m.eod_squareoff()
    cycle(r, 12)
    check("TC-CLOSE-0068b …and when Harbor's own lot is gone it sells nothing, however often it looks",
          "CE" in r.m._live and not r.sells() and r.k.net[SYM] == LOT, (r.sells(), r.k.net))


def t_two_rows():
    r = rig()
    a = trade(r, age=900)
    get_conn().execute("DROP INDEX IF EXISTS uniq_open_trade_per_slot")
    try:
        b = trade(r, age=300, oid="E2")
        restart(r)
        cycle(r, 2)
        check("TC-CLOSE-0069 two open rows on one side: the first is watched, the user told about the second (once)",
              r.m._live.get("CE") is not None and r.m._live["CE"].trade_id == a and len(pages()) == 1
              and "two open CE" in str(pages()), (r.m._live, pages()))
        close(r, 79.0)
        cycle(r)
        ok = "CE" in r.m._live and r.m._live["CE"].trade_id == b
        close(r, 78.0)
        check("TC-CLOSE-0069b …once the first is closed the second is taken over and gets its own sell",
              ok and [s["quantity"] for s in r.sells()] == [LOT, LOT] and r.k.net[SYM] == 0
              and not is_open(a) and not is_open(b), (ok, r.sells()))
    finally:
        get_conn().execute("DELETE FROM trades")
        get_conn().execute("CREATE UNIQUE INDEX uniq_open_trade_per_slot ON trades(slot) WHERE exit_time IS NULL")


# ── a sell sent just before the restart ───────────────────────────────────────
def crash_in_exit(r, do):
    """The run before: the SL sell goes out and the app dies before it learns more."""
    tid = trade(r)
    restart(r)
    r.k.sells_do = do
    real = HTM.drive_exit_order

    def die(*a, **k):
        raise Stop()
    HTM.drive_exit_order = die
    try:
        close(r, 79.0)
    except Stop:
        pass
    finally:
        HTM.drive_exit_order = real
        r.k.sells_do = "fill"
    return tid


def t_sell_before_crash():
    r = rig()
    tid = crash_in_exit(r, "rest")
    later(5)
    restart(r)
    r.m.eod_squareoff()                              # the earlier sell is settled: cancelled, nothing filled
    n = [o for o in r.k.book if o["transaction_type"] == "SELL"]
    cycle(r)
    left = [o["status"] for o in r.k.book if o["transaction_type"] == "SELL"]
    check("TC-CLOSE-0070 a sell was still working when the app died: after the restart it is taken up and ended "
          "before another is sent; never two that can fill", len(n) == 1 and n[0]["status"] == "CANCELLED"
          and left == ["CANCELLED", "COMPLETE"] and r.k.net[SYM] == 0 and not is_open(tid), (n, left, row(tid)))
    r = rig()
    tid = crash_in_exit(r, "fill")
    later(5)
    restart(r)
    cycle(r)
    db = row(tid)
    check("TC-CLOSE-0071 that sell had filled before the app died: booked from it, as SL at its price, no second "
          "sell", len(r.sells()) == 1 and db.get("exit_reason") == "SL" and db.get("exit_price") == 76.65
          and r.k.net[SYM] == 0 and not r.m._live, (r.sells(), db))
    r = rig()
    tid = crash_in_exit(r, "rest")
    later(5)
    restart(r)
    good, r.k.orders = r.k.orders, lambda: (_ for _ in ()).throw(RuntimeError("orders: 504"))
    r.m.eod_squareoff()
    cycle(r, 3)
    check("TC-CLOSE-0072 that sell cannot be looked up: no second one goes out, the trade stays open, the user told",
          len(r.sells()) == 1 and is_open(tid) and len(pages()) == 1, (r.sells(), pages()))
    r.k.orders = good
    cycle(r, 3)
    check("TC-CLOSE-0072b …once it can: settled, the rest sold, booked", r.k.net[SYM] == 0 and not is_open(tid)
          and sum(o["filled_quantity"] for o in r.k.book if o["transaction_type"] == "SELL") == LOT, r.k.book)
    r = rig()
    tid = crash_in_exit(r, "rest")
    r.k.book = [o for o in r.k.book if o["transaction_type"] != "SELL"]    # it never got to the broker
    n0 = len(r.sells())
    later(5)
    restart(r)
    r.m.eod_squareoff()
    waits = len(r.sells()) == n0
    cycle(r, 3)
    check("TC-CLOSE-0073 that sell never reached the broker: the app waits a minute for it to show, then sells",
          waits and len(r.sells()) == n0 + 1 and not is_open(tid) and r.k.net[SYM] == 0, (waits, r.sells()))
    r = rig()
    tid = trade(r, qty=2 * LOT)
    restart(r)
    r.k.sells_do, r.k.part = "part", LOT
    real = HTM.drive_exit_order
    HTM.drive_exit_order = lambda *a, **k: (_ for _ in ()).throw(Stop())
    try:
        close(r, 79.0)
    except Stop:
        pass
    HTM.drive_exit_order = real
    r.k.sells_do = "fill"
    restart(r)
    r.m.eod_squareoff()
    cycle(r)
    check("TC-CLOSE-0073b that sell was half filled: the half counts, only the rest is sold",
          [o["filled_quantity"] for o in r.k.book if o["transaction_type"] == "SELL"] == [LOT, LOT]
          and r.k.net[SYM] == 0 and not is_open(tid), r.k.book)


# ── no second trade ───────────────────────────────────────────────────────────
def t_gate():
    r = rig()
    trade(r)
    m = restart(r)
    check("TC-CLOSE-0074 the signal engine and the one-trade gate know the trade; the day's count is not touched",
          r.sig.can_enter("CE") == (False, "CE_ALREADY_IN_TRADE") and r.sig.ce_trades_today == 0
          and m.ha_is_occupied() and not m.arm_pending(), (r.sig.__dict__, m.ha_is_occupied()))
    e = engine(r)
    n = [0]

    async def sleep(s):
        n[0] += 1
        raise Stop()
    real_dt, real_aio = RT.datetime, RT.asyncio
    RT.datetime = types.SimpleNamespace(now=lambda: datetime(2026, 12, 21, 11, 0))
    RT.asyncio = types.SimpleNamespace(sleep=sleep)
    try:
        asyncio.run(RT._daily_reset_loop(e))
    except Stop:
        pass
    finally:
        RT.datetime, RT.asyncio = real_dt, real_aio
    check("TC-CLOSE-0074b …also after the day's reset, which runs right after the start", n[0] == 1
          and e._signal_engine.can_enter("CE")[0] is False, e._signal_engine.__dict__)


def t_expired():
    """As Timberwolf and Velvet (app/trading/expired_settle.py): booked at the settlement."""
    import app.trading.expired_settle as ES
    real_kite, real_px = getattr(HTM.HATradeManager, "_index_kite", None), ES.nifty_settle_on
    HTM.HATradeManager._index_kite = staticmethod(lambda: None)
    spot = [26000.0]
    ES.nifty_settle_on = lambda kite, d: (spot[0], "15:00–15:30 average")

    def old_row(sym="NIFTY26D1525900CE", spot_=26000.0):     # expired on 15 Dec
        r = rig()
        spot[0] = spot_
        tid = trade(r, sym=sym, age=7 * 86400)
        r.k.gtts.clear()
        restart(r)
        return r, tid
    try:
        r, tid = old_row()
        cycle(r)
        db = row(tid)
        check("TC-CLOSE-0075 an open row whose option has expired: booked at the exchange's settlement (100.00), on the "
              "expiry day, no order, told once, the side free again", not r.k.attempts and not r.k.gtts
              and db.get("exit_price") == 100.0 and db.get("exit_reason") == "EXPIRED"
              and db.get("exit_time") == int(datetime(2026, 12, 15, 15, 30, tzinfo=IST).timestamp())
              and len(pages()) == 1 and not r.m._unmanaged, (db, pages()))
        r, tid = old_row(spot_=25000.0)
        cycle(r)
        check("TC-CLOSE-0075c …expired worthless: one tick, the smallest price the table takes",
              row(tid).get("exit_price") == 0.05, row(tid))
        r, tid = old_row("NIFTY26NOV25900CE")                # monthly: the month's last expiry
        cycle(r)
        want = int(datetime(2026, 11, 23, 15, 30, tzinfo=IST).timestamp())     # Tuesday 24 Nov is a holiday
        check("TC-CLOSE-0075d …a monthly contract: settled on its own last day (a holiday moves it)",
              row(tid).get("exit_time") == want, (row(tid), want))
        r, tid = old_row()
        r.k.net["NIFTY26D1525900CE"] = LOT
        cycle(r, 3)
        held = is_open(tid)
        r.k.net.clear()
        r.k.positions_down = True
        cycle(r, 11)
        unread = is_open(tid)
        r.k.positions_down = False
        cycle(r, 11)
        check("TC-CLOSE-0075e …not while Kite still shows the lots or cannot be read; afterwards, by itself",
              held and unread and not is_open(tid) and not r.k.attempts, (held, unread, row(tid)))
        r, tid = old_row(spot_=None)                         # the settlement cannot be read
        cycle(r)
        quiet = not pages()
        cycle(r, 25)
        restart(r)
        cycle(r, 25)
        r.m.eod_squareoff()
        check("TC-CLOSE-0075f …the settlement cannot be read: no made-up price, the row stays, the user told once a day, "
              "also over a restart", quiet and is_open(tid) and not r.k.attempts and len(pages()) == 1
              and "expired" in str(pages()), (row(tid), pages()))
        later(86400)
        cycle(r, 25)
        check("TC-CLOSE-0075g …and again on the next day", len(pages()) == 2, pages())
        n = len(alerts())
        ok = [r.m._enter_live(SYM, "CE", 90.0, 80.0, 110.0, LOT) for _ in range(4)]
        check("TC-CLOSE-0075b …no new LIVE trade on that side meanwhile (it could not be recorded, and the next restart "
              "would lose it); said once, not at every signal", not any(ok) and not r.k.attempts
              and len(alerts()) == n + 1, (ok, r.k.attempts, alerts()[n:]))
    finally:
        ES.nifty_settle_on = real_px
        if real_kite:
            HTM.HATradeManager._index_kite = staticmethod(real_kite)


def t_db_down():
    r = rig()
    tid = trade(r)
    good = DBS.get_conn

    def bad():
        raise RuntimeError("database is locked")
    DBS.get_conn = bad
    try:
        restart(r)
    finally:
        DBS.get_conn = good
    held = r.m._has_open_trade()
    cycle(r)
    check("TC-CLOSE-0076 the trades table cannot be read at the start: no new trade until it is; then the open one is "
          "loaded", held and "CE" in r.m._live and is_open(tid), (held, r.m._live))


# ── the engine around it ──────────────────────────────────────────────────────
def run_sl_loop(e, passes):
    left = [passes]

    def sleep(s):
        if left[0] <= 0:
            raise Stop()
        left[0] -= 1
    real = HTE.time
    HTE.time = types.SimpleNamespace(sleep=sleep, time=HTM.time.time)
    try:
        e._sl_monitor_loop()
    except Stop:
        pass
    finally:
        HTE.time = real


def t_stored_candle():
    r = rig()
    tid = trade(r)
    e = engine(r)
    st = e._states[SYM] = HTE.SymbolState(SYM, 1)
    real = HTE.fetch_recent_ha_candles
    HTE.fetch_recent_ha_candles = lambda **k: [dict(ts=int(NOW) - 86400, ha_open=75, ha_high=76, ha_low=74, ha_close=75)]
    try:
        st.warmup_from_db()
    finally:
        HTE.fetch_recent_ha_candles = real
    run_sl_loop(e, 2)
    old = not r.sells() and is_open(tid) and "CE" in r.m._live
    st.last_ha = HACandle(ts=int(NOW), open=79, high=80, low=78, close=79.0)
    r.k.px[SYM] = 79.0
    run_sl_loop(e, 1)
    check("TC-CLOSE-0077 a stored candle from before the restart (here yesterday's) sells nothing; the first new "
          "candle at the stop does", old and len(r.sells()) == 1 and not is_open(tid), (old, r.sells()))


def t_second_engine():
    r = rig()
    tid = trade(r)
    e1 = engine(r)
    m1 = r.m
    r.k.sells_do = "stuck"
    close(r, 79.0)
    had = bool(m1._live.get("CE") and m1._live["CE"].exit_working)
    m1.signal_engine.pe_trades_today = 3
    e2 = engine(r)                                   # the runtime makes a new one after an error
    check("TC-CLOSE-0078 a second engine in the same run takes over: one manager, the sell in progress and the day's "
          "counts kept; ticks, day's end and KILL reach the new one", had and e2._trade_manager is m1
          and e2._signal_engine.pe_trades_today == 3 and HA_ENGINE_REGISTRY == [e2] and m1._engine is e2
          and bool(m1._live["CE"].exit_working), (had, HA_ENGINE_REGISTRY))
    t = threading.Thread(target=run_sl_loop, args=(e1, 3))
    t.start()
    t.join(5)
    check("TC-CLOSE-0078b …the old one stops", getattr(e1, "_retired", False) and not t.is_alive())
    later(60)
    e2.eod_squareoff()
    check("TC-CLOSE-0078c …and no second sell goes out while the first can still fill", len(r.sells()) == 1
          and is_open(tid), r.sells())


def t_kill():
    r = rig()
    tid = trade(r)
    engine(r)
    out = KS._kill_ha()
    check("TC-CLOSE-0079 KILL after a restart closes the trade: sold once, booked, none remaining",
          len(r.sells()) == 1 and r.k.net[SYM] == 0 and not is_open(tid) and out.get("remaining") == 0,
          (r.sells(), out))


def t_loss_limit():
    r = rig()
    tid = trade(r)
    mode("PAPER")
    e = engine(r)
    seen = []
    real = HTE.mtm_breach_ha
    HTE.mtm_breach_ha = lambda trade_mode, trade_manager, executor=None: (
        seen.append(MTM.has_open_positions_ha(trade_mode, trade_manager)), "MTM_MAX_LOSS")[1]
    try:
        e._maybe_mtm_squareoff()
    finally:
        HTE.mtm_breach_ha = real
    check("TC-CLOSE-0080 [PAPER] the loss limit counts the open LIVE trade and closes it", seen == [True]
          and len(r.sells()) == 1 and not is_open(tid), (seen, r.sells()))


def boot(ready, md="LIVE"):
    """start_ha_runtime with a fake broker session; returns (engine started?, executors handed over)."""
    made, laps = [], [0]

    class E:
        def __init__(self, executor, config, trade_mode):
            self.executor = executor
            self._trade_manager = types.SimpleNamespace(executor=executor, mark_live_in_trade=lambda: None)
            self._signal_engine = types.SimpleNamespace(reset_daily=lambda: None)
            made.append(self)

        def start(self):
            pass

        def reset_watched_today(self):
            pass

    async def sleep(s):
        laps[0] += 1
        if laps[0] >= 4:
            raise Stop()
    bm = types.SimpleNamespace(is_data_ready=lambda: True, get_data_kite=lambda: None,
                               is_trade_ready=lambda: laps[0] >= ready)
    saved = RT.HAOptionsTickEngine, RT.asyncio, RT.get_executor_for_strategy
    RT.HAOptionsTickEngine, RT.get_executor_for_strategy = E, lambda sid: "EXEC"
    RT.asyncio = types.SimpleNamespace(sleep=sleep)
    mode(md)
    err = None
    try:
        asyncio.run(RT.start_ha_runtime(bm))
    except Stop:
        pass
    except Exception as e:
        err = str(e)
    finally:
        RT.HAOptionsTickEngine, RT.asyncio, RT.get_executor_for_strategy = saved
    return made, err


def t_runtime():
    r = rig()
    made, err = boot(ready=2, md="PAPER")
    check("TC-CLOSE-0081 the broker login comes after Harbor has started: the executor is handed to the running "
          "engine", len(made) == 1 and made[0]._trade_manager.executor == "EXEC", (made, err))
    trade(r)
    made, err = boot(ready=2)
    check("TC-CLOSE-0082 set to LIVE, no broker login yet, a LIVE trade open: Harbor starts and watches it, the "
          "executor follows", len(made) == 1 and made[0]._trade_manager.executor == "EXEC" and err is None, (made, err))
    get_conn().execute("DELETE FROM trades")
    made, err = boot(ready=2)
    check("TC-CLOSE-0082b …without an open trade it refuses to start LIVE, as before", not made
          and "trade session not ready" in str(err), (made, err))


# ── the target order fired at the same moment ─────────────────────────────────
def t_target_fired_at_exit():
    r = rig()
    tid = trade(r)
    g = r.k.gtts[901]
    g["status"] = "triggered"
    g["orders"][0]["result"] = {"order_result": {"order_id": "G1", "status": "success"}}
    r.k._new("G1", SYM, "SELL", LOT, 101.05)         # fired, its limit rests: the price fell back
    r.k.delete_gtt = lambda gid: None
    restart(r)
    close(r, 79.0)
    check("TC-CLOSE-0083 the target order had fired and its sell still rests when the stop comes: that sell is ended "
          "first, then the lot is sold once", r.k.o("G1")["status"] == "CANCELLED" and len(r.sells()) == 1
          and r.k.net[SYM] == 0 and row(tid).get("exit_reason") == "SL", (r.k.book, row(tid)))
    r = rig()
    tid = trade(r)
    restart(r)
    real = r.k.delete_gtt

    def fires(gid):                                  # it fires just as the exit cancels it
        fire_gtt(r, int(gid))
        raise RuntimeError("GTT already triggered")
    r.k.delete_gtt = fires
    close(r, 79.0)
    r.k.delete_gtt = real
    db = row(tid)
    check("TC-CLOSE-0084 the target order fires and fills between the check and the cancel: no second sell, booked "
          "from it", not r.sells() and r.k.net[SYM] == 0 and db.get("exit_reason") == "GTT_TP"
          and db.get("exit_price") == TP, (r.sells(), r.k.net, db))


def t_two_threads():
    r = rig()
    tid = trade(r)
    restart(r)
    gate = threading.Barrier(2, timeout=0.4)
    real = r.k.positions

    def positions():
        out = real()
        try:
            gate.wait()                              # both have read "still held"
        except threading.BrokenBarrierError:
            pass
        return out
    r.k.positions = positions
    ts = [threading.Thread(target=r.m._exit_live, args=("CE", why)) for why in ("SL", "EOD_SQUARE_OFF")]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    check("TC-CLOSE-0085 the stop and the day's end reach the same trade together: one sell, never two",
          len(r.sells()) == 1 and r.k.net[SYM] == 0 and not is_open(tid), (r.sells(), r.k.net))


def t_same_run_untouched():
    r = rig()
    restart(r)
    r.m._spawn_fill_confirm = lambda *a: None
    r.k.sells_do = "fill"
    ok = r.m._enter_live(SYM, "CE", 87.35, SL, TP, LOT)
    t = r.m._live["CE"]
    cycle(r, 2)
    check("TC-CLOSE-0086 a trade entered in this run is not touched by the restart code (same record, no extra "
          "target order, no alert)", ok and r.m._live["CE"] is t and not getattr(t, "restored", False)
          and not r.k.gtts and not alerts() and is_open(t.trade_id), (r.k.gtts, alerts()))
    r = rig()
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0087 no open trade: nothing is loaded, nothing said, the gate is free", not r.m._live
          and not alerts() and not r.m._has_open_trade() and not r.k.app_orders, alerts())


# ── an exit that was asked for is carried out ─────────────────────────────────
def in_run(r):
    """A trade entered in this run, not one from before a restart."""
    restart(r)
    tid = trade(r)
    r.m._known_live.add(tid)
    r.m._live["CE"] = HTM._LiveTrade(trade_id=tid, symbol=SYM, side="CE", qty=LOT, entry_price=89.95, sl_price=SL,
                                     tp_price=TP, entry_order_id="E1", fill_confirmed=True, tp_gtt_id="901")
    return tid


def back(r):
    tid = trade(r)
    restart(r)
    return tid


def clock(h, m, day=21):
    HTM.time.t = datetime(2026, 12, day, h, m, tzinfo=IST).timestamp()


def dies_at(r, name, act):
    """The app dies inside `act`, when it gets to `name` (of the manager's module or of broker_truth)."""
    mod = HTM if hasattr(HTM, name) else BT
    real = getattr(mod, name)

    def die(*a, **k):
        raise Stop()
    setattr(mod, name, die)
    try:
        act()
    except Stop:
        pass
    finally:
        setattr(mod, name, real)


def all_sells(r):
    return [(o["order_id"], o["status"]) for o in r.k.book if o["transaction_type"] == "SELL"]


def t_wanted_over_restart():
    for who, ask in (("day's end", lambda r: r.m.eod_squareoff()), ("stop", lambda r: close(r, 79.0))):
        r = rig()
        tid = back(r)
        r.k.sells_do = "rest"
        dies_at(r, "drive_exit_order", lambda: ask(r))
        r.k.sells_do = "fill"
        r.k.px[SYM] = 95.0                           # the price is above the stop again
        later(40)
        restart(r)
        cycle(r, 4)
        check(f"TC-CLOSE-0089 [{who}] its sell still works when the app dies; the job does not run again: after the restart "
              f"it is cancelled and the lot sold by a new one, once", [x[1] for x in all_sells(r)] == ["CANCELLED", "COMPLETE"]
              and r.k.net[SYM] == 0 and not is_open(tid), (all_sells(r), row(tid)))
    r = rig()
    tid = back(r)
    dies_at(r, "send_exit_once", lambda: r.m.eod_squareoff())    # the target order is gone, no sell was sent
    gone = not r.k.gtts
    restart(r)
    cycle(r, 4)
    check("TC-CLOSE-0090 the app dies between cancelling the target order and the sell: the close is still carried out "
          "after the restart, once", gone and len(r.sells()) == 1 and not is_open(tid) and not r.k.gtts,
          (all_sells(r), row(tid), r.k.gtts))


def t_wanted_fails_once():
    for name, make in (("after a restart", back), ("same run", in_run)):
        r = rig()
        tid = make(r)
        r.k.refuse = "503"
        r.m.eod_squareoff()
        r.k.refuse = None
        cycle(r, 3)
        check(f"TC-CLOSE-0091 [{name}] the day's-end sell fails once (503): the 30 s loop sells, once, and books it",
              len(r.sells()) == 1 and r.k.net[SYM] == 0 and row(tid).get("exit_reason") == "EOD_SQUARE_OFF",
              (all_sells(r), row(tid)))
        r = rig()
        tid = make(r)
        r.k.sells_do = "reject"
        r.m.eod_squareoff()
        cycle(r, 30)
        # Two pages, not one, and at most one of each kind: the first says that the app tries again, so a user who trusts it
        # waits. Without the second he is never told that the app has STOPPED, and the lot stays open overnight.
        said = [p[1][0]["message"] for p in pages()]
        check(f"TC-CLOSE-0092 [{name}] the day's-end sell is refused every time: five tries, not more; open in the app; one "
              f"page that it is still open and tried again, then one that the app has stopped", len(r.sells()) == 5
              and is_open(tid) and [("tries again every" in m, "FAILED 5x and is HALTED" in m) for m in said]
              == [(True, False), (False, True)], (all_sells(r), said))
        check(f"TC-CLOSE-0315 [{name}] …the words shown for the two: 'still trying', then 'the app has stopped trying'",
              [AW.kind_of("CRITICAL", m) for m in said] == ["stuck", "stuck_halt"]
              and "stopped trying" in AW.KINDS["stuck_halt"][2], [AW.kind_of("CRITICAL", m) for m in said])
        r = rig()
        tid = make(r)
        r.k.sells_do = "reject"
        close(r, 79.0)
        r.k.sells_do = "fill"
        r.k.px[SYM] = 95.0
        cycle(r, 2)
        check(f"TC-CLOSE-0093 [{name}] the stop's sell is refused, then the price recovers: still sold (its target order is "
              f"off), once", len(r.sells()) == 2 and r.k.net[SYM] == 0 and row(tid).get("exit_reason") == "SL",
              (all_sells(r), row(tid)))


def t_day_end_during_stop():
    for first in ("CANCELLED", "COMPLETE"):
        r = rig()
        tid = in_run(r)
        r.k.sells_do = "rest"
        real, th = HTM.drive_exit_order, []

        def drive(ex, oid, **k):
            if not th:
                r.k.sells_do = "fill"
                th.append(threading.Thread(target=r.m.eod_squareoff))
                th[0].start()
                th[0].join(0.3)                      # the day's end comes while the stop's sell rests
                if first == "COMPLETE":
                    r.k.fill(oid)
            return real(ex, oid, **k)
        HTM.drive_exit_order = drive
        try:
            close(r, 79.0)
        finally:
            HTM.drive_exit_order = real
        th[0].join(10)
        want = [first] if first == "COMPLETE" else [first, "COMPLETE"]
        check(f"TC-CLOSE-0094 no restart: the day's end comes while the stop's sell rests, and that one ends {first}: the "
              f"lot is sold once, at once, and booked", [x[1] for x in all_sells(r)] == want and r.k.net[SYM] == 0
              and not is_open(tid), (all_sells(r), r.k.net, row(tid)))


def t_trading_end():
    for day, h, m, end in ((21, 15, 44, "15:45"), (23, 15, 29, "15:30")):
        r = rig()
        clock(h, m, day)
        tid = in_run(r)
        r.k.refuse = "503"
        r.m.eod_squareoff()
        n = r.k.attempts
        later(31)
        cycle(r, 4)
        r.k.refuse = None
        cycle(r, 10)
        check(f"TC-CLOSE-0095 [{'expiry day' if day == 23 else 'other day'}] a close that failed is not tried any more after "
              f"{end}; one page", r.k.attempts <= n + 1 and not r.sells() and is_open(tid) and len(pages()) == 1
              and "ended for today" in str(pages()), (r.k.attempts, all_sells(r), pages()))
    r = rig()
    clock(15, 44)
    tid = in_run(r)
    r.k.refuse = "503"
    r.m.eod_squareoff()
    r.k.refuse = None
    clock(9, 20, 22)
    cycle(r, 4)
    check("TC-CLOSE-0097 on the next day yesterday's close is not carried out by itself", not r.sells() and is_open(tid),
          all_sells(r))
    r.m.eod_squareoff()
    check("TC-CLOSE-0097b …that day's own close is", len(r.sells()) == 1 and not is_open(tid), all_sells(r))


def t_stopped_is_said():
    r = rig()
    tid = in_run(r)
    r.k.sells_do = "rest"                            # every sell is taken but none fills
    r.m.eod_squareoff()
    cycle(r, 30)
    said = [p[1][0]["message"] for p in pages()]
    kinds = [AW.kind_of("CRITICAL", m) for m in said]
    check("TC-CLOSE-0316 the day's-end sells rest unfilled every time: the last page says that the app has stopped, no page comes "
          "twice, nothing is left working", is_open(tid) and kinds == ["stuck", "stuck_halt"]
          and {x[1] for x in all_sells(r)} == {"CANCELLED"} and "CE" in r.m._exit_halted, (kinds, said, all_sells(r)))
    r = rig()
    tid = in_run(r)
    r.k.sells_do = "reject"
    for _ in range(60):                              # the loss limit asks on every tick
        r.m.eod_squareoff()
        later(3)
    cycle(r, 20)
    kinds = [AW.kind_of("CRITICAL", p[1][0]["message"]) for p in pages()]
    check("TC-CLOSE-0317 the loss limit asks every 3 s and each sell is refused: the page that the app has stopped is never "
          "followed by one that it still tries", is_open(tid) and len(r.sells()) == 5 and kinds[-1:] == ["stuck_halt"]
          and kinds.count("stuck_halt") == 1, (kinds, all_sells(r)))


def t_stopped_words():
    for msg in ("Insufficient funds. Required margin is 12000.00 but available margin is 500.00.", "RMS:Margin is short by 500",
                "RMS: order rejected by the exchange", "Your IP address is not allowed to place orders", "not logged in"):
        r = rig()
        tid = in_run(r)
        real = r.k.place_order

        def refused(**kw):
            real(**kw)
            r.k.book[-1]["status_message"] = msg
            return r.k.book[-1]["order_id"]
        r.k.sells_do, r.k.place_order = "reject", refused
        r.m.eod_squareoff()
        cycle(r, 30)
        page = pages()[-1][1][0]["message"]
        bell = [a for a in alerts("RECONCILE_NEEDED") if "HALTED" in a]
        kinds = [AW.kind_of("CRITICAL", page)] + [AW.kind_of("RECONCILE_NEEDED", a) for a in bell]
        check(f"TC-CLOSE-0318 [{msg[:36]}] the app has stopped after five refused sells: page and bell say so, whatever words "
              f"the broker's answer holds", is_open(tid) and msg in page and kinds == ["stuck_halt", "stuck_halt"], (kinds, page))


def t_own_tries():
    r = rig()
    tid = in_run(r)
    r.k.refuse = "503"
    close(r, 79.0)
    cycle(r, 12)                                     # the broker is away for six minutes
    r.k.refuse = None
    stopped = r.k.attempts
    cycle(r, 4)
    calm = r.k.attempts == stopped == 5
    close(r, 79.0)
    check("TC-CLOSE-0096 the loop's five tries are used up in an outage: it stops, but the next stop candle still gets its "
          "own try, as before", calm and len(r.sells()) == 1 and not is_open(tid), (stopped, all_sells(r)))
    r = rig()
    tid = in_run(r)
    r.k.refuse = "503"
    r.m.eod_squareoff()                              # KILL in the outage
    cycle(r, 12)
    r.k.refuse = None
    r.m.eod_squareoff()                              # the day's end
    check("TC-CLOSE-0096b …so does the day's end after a KILL that failed", len(r.sells()) == 1 and not is_open(tid),
          all_sells(r))


# ── a fired target order ──────────────────────────────────────────────────────
def fired_resting(r):
    g = r.k.gtts[901]
    g["status"] = "triggered"
    g["orders"][0]["result"] = {"order_result": {"order_id": "G1", "status": "success"}}
    r.k._new("G1", SYM, "SELL", LOT, 101.05)

    def deny(gid):
        raise RuntimeError("already triggered")
    r.k.delete_gtt = deny


def fails(r, name, when):
    real, n = getattr(r.k, name), [0]

    def f():
        n[0] += 1
        if when(n[0]):
            raise RuntimeError("504")
        return real()
    setattr(r.k, name, f)
    return real


def t_fired_unreadable():
    for name, make in (("after a restart", back), ("same run", in_run)):
        for which in ("get_gtts", "orders"):
            for nth in range(1, 7):
                r = rig()
                tid = make(r)
                fired_resting(r)
                fails(r, which, lambda n: n == nth)
                r.m.eod_squareoff()
                if r.k.o("G1")["status"] == "OPEN":
                    r.k.fill("G1")
                cycle(r, 4)
                ok = r.k.net[SYM] == 0 and not is_open(tid)
                if not ok:
                    break
            check(f"TC-CLOSE-0098 [{name}] the target order fired and its sell rests when the exit comes; any one read of "
                  f"{'the target orders' if which == 'get_gtts' else 'the order book'} fails: sold once, never twice", ok,
                  (nth, all_sells(r), r.k.net, row(tid)))
    r = rig()
    tid = in_run(r)
    fired_resting(r)
    good = fails(r, "orders", lambda n: True)
    r.m.eod_squareoff()
    quiet = not pages()
    cycle(r, 4)
    held = not r.sells() and is_open(tid) and len(pages()) == 1
    r.k.orders = good
    cycle(r, 4)
    check("TC-CLOSE-0099 …the order book stays unreadable: no second sell, open, one page; readable again: sold once and "
          "booked", quiet and held and r.k.net[SYM] == 0 and not is_open(tid), (quiet, held, all_sells(r), pages()))
    r = rig()
    tid = in_run(r)
    r.k.gtts[901]["status"] = "triggered"            # fired, and Kite never made an order of it
    r.k.delete_gtt = lambda gid: None
    r.m.eod_squareoff()
    check("TC-CLOSE-0099b …a clean read shows no order of it at work: the app sells at once", len(r.sells()) == 1
          and not is_open(tid), all_sells(r))


def t_buy_unreadable():
    r = rig()
    tid = trade(r, state="BUY_PLACED", qty=2 * LOT, bought=False)
    r.k._new("E1", SYM, "BUY", 2 * LOT, 92.65)
    r.k.fill("E1", LOT, price=90.0)
    restart(r)
    cycle(r)
    good = fails(r, "orders", lambda n: True)
    r.m.eod_squareoff()
    held = not r.sells() and is_open(tid) and r.k.o("E1")["status"] == "OPEN"
    r.k.orders = good
    cycle(r, 3)
    check("TC-CLOSE-0100 a half filled buy still works and the order book cannot be read when the exit comes: nothing is sold "
          "or booked until it can; then the buy is cancelled first, and what was bought is sold",
          held and r.k.o("E1")["status"] == "CANCELLED" and r.k.net[SYM] == 0 and not is_open(tid), (held, r.k.book))
    r = rig()
    tid = trade(r, state="BUY_PLACED", bought=False)
    r.k._new("E1", SYM, "BUY", LOT, 92.65)
    restart(r)
    real, at = r.k.orders, []
    r.k.cancel_order = lambda variety=None, order_id=None, **k: at.append(HTM.time.t + 0.5) or order_id

    def orders():
        if at and HTM.time.t > at[0]:
            r.k.o("E1").update(status="CANCELLED", pending_quantity=0)
        return real()
    r.k.orders = orders
    close(r, 79.0)
    check("TC-CLOSE-0104 the cancel of the buy shows half a second later: no page that it could not be cancelled",
          row(tid).get("exit_reason") == "ENTRY_REJECTED" and "could not be cancelled" not in str(pages()), pages())


def t_target_missing():
    r = rig()
    tid = trade(r)
    r.k.gtts.clear()
    restart(r)
    cycle(r, 4)
    left = [g for g in r.k.gtts.values() if g["status"] == "active"]
    check("TC-CLOSE-0101 the target order in the row is no longer at Zerodha while the lots are: placed again, once, linked, "
          "the user told", len(left) == 1 and row(tid).get("sl_order_id") == str(left[0]["id"])
          and "placed it again" in str(alerts()) and not pages(), (r.k.gtts, alerts()))
    r = rig()
    tid = trade(r)
    r.k.gtts.clear()
    r.k.net.clear()
    restart(r)
    cycle(r, 2)
    check("TC-CLOSE-0101b …not when the lots are gone too", not r.k.gtts, r.k.gtts)


def t_seen_by_loop():
    r = rig()
    tid = back(r)
    cycle(r, 4)
    r.k.positions_down = True
    r.m.eod_squareoff()
    check("TC-CLOSE-0102 the 30 s loop has read the lots since the restart; positions fail at the day's end: the sell goes "
          "out, as for any trade", len(r.sells()) == 1 and not is_open(tid) and not pages(), (all_sells(r), pages()))


def t_normal_day():
    r = rig()
    tid = trade(r)
    for _ in range(3):                               # restarted by hand, three times
        restart(r)
        cycle(r, 4)
        close(r, 90.0)
    calm = is_open(tid) and not r.k.app_orders and len(r.k.gtts) == 1 and not pages()
    restart(r)
    held = dict(r.k.net)
    r.k.net.clear()                                  # read empty once around the login, just at the stop
    close(r, 79.0)
    r.k.net.update(held)
    cycle(r)
    check("TC-CLOSE-0105 restarts by hand on a normal day page nobody: not while the trade runs, nor when the first look at "
          "the stop is empty", calm and len(r.sells()) == 1 and not is_open(tid) and not pages(), (calm, pages()))


def t_tick_starts_nothing():
    r = rig()
    tid = in_run(r)
    r.k.refuse = "503"
    close(r, 79.0)
    r.k.refuse = None
    later(60)
    r.m.check_tp_on_tick(SYM, TP + 1)
    none = not r.sells() and is_open(tid)
    cycle(r)
    check("TC-CLOSE-0106 a price tick at the target starts no exit (it would hold up the prices); the 30 s loop does",
          none and len(r.sells()) == 1, all_sells(r))


def t_answer_lost():
    r = rig()
    tid = in_run(r)
    r.k.sells_do = "rest"
    real, late = r.k.place_order, []

    def lost(**kw):
        late.append(kw)
        raise RuntimeError("timed out")
    r.k.place_order = lost
    r.m.eod_squareoff()
    r.k.place_order = real
    real(**late[0])                                  # it had reached the broker after all, and rests
    r.k.sells_do = "fill"
    cycle(r, 4)
    done = sum(o["filled_quantity"] for o in r.k.book if o["transaction_type"] == "SELL")
    check("TC-CLOSE-0107 the answer to the sell is lost and the order shows up later: it is found by its tag and ended "
          "before another goes out; one lot sold", done == LOT and r.k.net[SYM] == 0 and not is_open(tid)
          and all_sells(r)[0][1] == "CANCELLED", (all_sells(r), r.k.net))


# ── the target order after a cancel that could not be checked ─────────────────
def outage(r, names=("orders", "positions", "get_gtts", "delete_gtt", "place_order", "ltp", "cancel_order")):
    """Kite answers nothing; call the result to end it."""
    was = {n: getattr(r.k, n) for n in names}

    def down(*a, **k):
        raise RuntimeError("504 gateway timeout")
    for n in names:
        setattr(r.k, n, down)
    return lambda: [setattr(r.k, n, f) for n, f in was.items()]


def armed(r):
    return [g["id"] for g in r.k.gtts.values() if g["status"] == "active"]


def t_cancel_unchecked():
    for name, make in (("after a restart", back), ("same run", in_run)):
        r = rig()
        tid = make(r)
        over = outage(r)
        r.m.eod_squareoff()
        later(20)
        over()
        cycle(r, 6)
        check(f"TC-CLOSE-0108 [{name}] Kite answers nothing for 20 s at the day's end, then works: the lot is sold once and its "
              f"target order is cancelled too, nobody is paged", len(r.sells()) == 1 and r.k.net[SYM] == 0
              and not is_open(tid) and not armed(r) and not pages(), (all_sells(r), r.k.gtts, pages()))
        r = rig()
        tid = make(r)
        fired_resting(r)
        over = outage(r)
        r.m.eod_squareoff()
        later(20)
        over()
        cycle(r, 6)
        if r.k.o("G1")["status"] == "OPEN":
            r.k.fill("G1")
        cycle(r, 2)
        check(f"TC-CLOSE-0109 [{name}] the same, and the target order had fired and its sell rests: that one is ended first, the "
              f"lot is sold once", r.k.net[SYM] == 0 and not is_open(tid), (all_sells(r), r.k.net))
    for name, hand in (("sold by the app", False), ("sold by hand", True)):
        r = rig()
        tid = in_run(r)
        if hand:
            r.k.outside("M1", "SELL", LOT, 95.0)
        r.k.delete_gtt = lambda gid: (_ for _ in ()).throw(RuntimeError("503"))
        r.m.eod_squareoff()
        check(f"TC-CLOSE-0300 [{name}] the target order cannot be cancelled at all: the trade is booked, and one page says to "
              f"delete that order in Kite", not is_open(tid) and len(r.sells()) == (0 if hand else 1) and len(pages()) == 1
              and "delete it there" in str(pages()), (all_sells(r), row(tid), pages()))
    r = rig()
    tid = in_run(r)
    real = r.k.place_order

    def placed_late(**kw):                           # the fill thread's target order arrives while the exit sells
        r.m._live["CE"].tp_gtt_id = str(target(r))
        return real(**kw)
    r.k.gtts.clear()
    r.m._live["CE"].tp_gtt_id = None
    r.k.place_order = placed_late
    r.m.eod_squareoff()
    check("TC-CLOSE-0301 the target order is placed while the exit already sells: it is removed when the trade is booked",
          not is_open(tid) and not armed(r) and len(r.sells()) == 1, r.k.gtts)
    r = rig()
    restart(r)
    r.m._spawn_fill_confirm = lambda *a: None
    HTM.LTPStore.update(SYM, 87.35)
    r.k.sells_do = "fill"
    r.m._enter_live(SYM, "CE", 87.35, SL, TP, LOT)
    t = r.m._live["CE"]
    real = r.k.place_gtt

    def slow(**kw):
        r.m.eod_squareoff()                          # the whole exit happens while Kite takes the order
        return real(**kw)
    r.k.place_gtt = slow
    r.m._confirm_fill_worker("CE", t.trade_id, t.entry_order_id, SYM)
    check("TC-CLOSE-0301b …also when the trade was already booked by then", not is_open(t.trade_id) and not armed(r)
          and len(all_sells(r)) == 1, (r.k.gtts, all_sells(r)))


def t_answer_lost_blind():
    for name, make in (("after a restart", back), ("same run", in_run)):
        r = rig()
        tid = make(r)
        cycle(r)
        real = r.k.place_order

        def lost(**kw):
            real(**kw)
            raise RuntimeError("read timed out")
        r.k.place_order = lost
        over = outage(r, ("orders", "positions", "get_gtts"))
        close(r, 79.0)
        r.k.place_order = real
        for _ in range(3):
            later(60)
            close(r, 79.0)
        n = len(all_sells(r))
        over()
        cycle(r, 2)
        check(f"TC-CLOSE-0302 [{name}] the stop's sell filled but its answer was lost, and the order book cannot be read: the next "
              f"stop candles send no second sell; readable again, it is booked", n == 1 and len(all_sells(r)) == 1
              and r.k.net[SYM] == 0 and row(tid).get("exit_reason") == "SL", (all_sells(r), r.k.net, row(tid)))


def t_started_after_the_close():
    r = rig()
    tid = trade(r)
    clock(15, 30)
    restart(r)
    said = str(alerts())
    cycle(r, 30)
    check("TC-CLOSE-0303 the app is started at 15:30 with the trade open: today's close has passed, the app does not promise "
          "it, sells nothing by itself, and one page says to sell in Kite before 15:45", "today's has passed" in said
          and is_open(tid) and not r.sells() and len(pages()) == 1 and "before 15:45" in str(pages()), (said, pages()))
    for name, day, h, m in (("at 15:20", 21, 15, 20), ("at 16:10", 21, 16, 10), ("on a Sunday", 20, 15, 30)):
        r = rig()
        tid = trade(r)
        clock(h, m, day)
        restart(r)
        cycle(r, 6)
        check(f"TC-CLOSE-0303b …started {name}: nobody is paged", is_open(tid) and not pages(), pages())
    r = rig()
    clock(15, 25)
    tid = back(r)
    dies_at(r, "send_exit_once", lambda: r.m.eod_squareoff())
    clock(15, 27)
    restart(r)
    said = alerts()[-1]
    cycle(r, 3)
    check("TC-CLOSE-0303c …the day's close was under way when the app stopped: it is finished, and nobody is paged",
          not is_open(tid) and len(r.sells()) == 1 and not pages() and "finished now" in said, (said, all_sells(r), pages()))


def working_buy(r, got):
    """A buy of this run, 130 ordered, `got` of them bought, the rest still working."""
    restart(r)
    r.m._spawn_fill_confirm = lambda *a: None
    r.k.sells_do = "rest"
    real = r.k.place_order

    def buy(**kw):
        oid = real(**kw)
        o = r.k.o(oid)
        r.k.net[SYM] = got
        o.update(status="OPEN", filled_quantity=got, pending_quantity=2 * LOT - got, average_price=90.0 if got else 0.0)
        return oid
    r.k.place_order = buy
    assert r.m._enter_live(SYM, "CE", 90.0, SL, TP, 2 * LOT)
    r.k.place_order, r.k.sells_do = real, "fill"
    return r.m._live["CE"]


def t_own_buy_working():
    for refused in (False, True):
        r = rig()
        t = working_buy(r, LOT)
        r.k.refuse = "503" if refused else None
        r.m.eod_squareoff()
        r.k.refuse = None
        cycle(r, 4)
        check(f"TC-CLOSE-0304 [{'first sell refused' if refused else 'sold at once'}] a buy of this run is half filled and still "
              f"works when the exit comes: the rest of it is cancelled first, the half is sold once, then it is booked",
              r.k.o(t.entry_order_id)["status"] == "CANCELLED" and [x["quantity"] for x in r.sells()] == [LOT]
              and r.k.net[SYM] == 0 and not is_open(t.trade_id), (r.k.book, row(t.trade_id)))
    r = rig()
    t = working_buy(r, 0)
    close(r, 79.0)
    check("TC-CLOSE-0305 …nothing bought yet: the buy is cancelled, nothing is sold, taken off as never bought",
          r.k.o(t.entry_order_id)["status"] == "CANCELLED" and not r.sells()
          and row(t.trade_id).get("exit_reason") == "ENTRY_REJECTED", (r.k.book, row(t.trade_id)))
    r = rig()
    t = working_buy(r, LOT)
    r.k.o(t.entry_order_id).update(status="CANCELLED", pending_quantity=0)
    r.m._confirm_fill_worker("CE", t.trade_id, t.entry_order_id, SYM)
    check("TC-CLOSE-0306 a buy of this run ends half filled: the half stays watched, with a target order for that half (it was "
          "dropped as never bought)", is_open(t.trade_id) and r.m._live.get("CE") is t and t.qty == LOT
          and [g["orders"][0]["quantity"] for g in r.k.gtts.values()] == [LOT], (row(t.trade_id), r.k.gtts))
    r = rig()
    t = working_buy(r, LOT)
    r.k.fill(t.entry_order_id)                       # filled whole; the app has not read it yet
    over = outage(r, ("orders",))
    close(r, 79.0)
    sold = [x["quantity"] for x in r.sells()]
    over()
    cycle(r, 3)
    check("TC-CLOSE-0307 the order book cannot be read but the broker shows all the lots: the buy is filled, the stop sells at "
          "once, once", sold == [2 * LOT] and r.k.net[SYM] == 0 and not is_open(t.trade_id), (sold, all_sells(r)))


def t_refused_quiet():
    for wait in (3, 28):
        r = rig()
        tid = in_run(r)
        r.k.refuse = "503"
        r.m.eod_squareoff()
        r.k.refuse = None
        cycle(r, 1, wait)
        cycle(r, 3)
        check(f"TC-CLOSE-0308 one refused day's-end sell while everything can be read (first look after {wait} s): sold a little "
              f"later, nobody is paged", len(r.sells()) == 1 and not is_open(tid) and not pages(), pages())


def t_fired_after_the_sell():
    r = rig()
    tid = in_run(r)
    fired_resting(r)
    over = outage(r, ("get_gtts",))
    real = r.k.place_order

    def sells(**kw):
        over()                                       # the target orders can be read again once the sell is out
        return real(**kw)
    r.k.place_order = sells
    r.m.eod_squareoff()
    check("TC-CLOSE-0309 the app could not see that the target order had fired and sold itself: seen when the trade is booked, "
          "the resting order is cancelled before it sells a second lot, and one page says to look", not is_open(tid)
          and r.k.o("G1")["status"] == "CANCELLED" and r.k.net[SYM] == 0 and len(pages()) == 1
          and "has fired too" in str(pages()), (all_sells(r), r.k.net, pages()))


def t_dies_after_booking():
    real = HTM.close_trade
    for name, bad in (("cannot be cancelled", True), ("can be cancelled", False)):
        r = rig()
        tid = in_run(r)
        cancel, tries = r.k.delete_gtt, []

        def delete(gid):
            tries.append(gid)
            if bad or len(tries) <= 1:               # the exit's own cancel fails either way
                raise RuntimeError("503")
            return cancel(gid)
        r.k.delete_gtt = delete
        if not bad:                                  # the exit's own check says "still there"; the next cancel works
            r.ex_cancel = r.m._cancel_tp
            r.m._cancel_tp = lambda t: setattr(r.m, "_cancel_tp", r.ex_cancel) or False

        def booked_then_dead(**kw):
            real(**kw)
            raise Stop()
        HTM.close_trade = booked_then_dead
        try:
            r.m.eod_squareoff()
        except Stop:
            pass
        finally:
            HTM.close_trade = real
        restart(r)
        cycle(r, 3)
        ok = r.k.net[SYM] == 0 and len(r.sells()) == 1 and not is_open(tid)
        if bad:
            check("TC-CLOSE-0313 the target order cannot be cancelled, the lot is sold, and the app dies the moment the trade is "
                  "booked: the user was already told to delete that order in Kite", ok and len(armed(r)) == 1
                  and len(pages()) == 1 and "delete it there" in str(pages()), (all_sells(r), armed(r), pages()))
        else:
            check("TC-CLOSE-0313b …the second cancel works: nothing stays armed and nobody is paged", ok and not armed(r)
                  and not pages(), (all_sells(r), armed(r), pages()))
    r = rig()
    tid = in_run(r)
    r.k.delete_gtt = lambda gid: (_ for _ in ()).throw(RuntimeError("503"))

    def dead(t, sold=False):                         # dies while the target order is ended, before the row is closed
        raise Stop()
    r.m._end_tp = dead
    try:
        r.m.eod_squareoff()
    except Stop:
        pass
    still = is_open(tid)
    later(40)
    restart(r)
    cycle(r, 4)
    check("TC-CLOSE-0314 the app dies just before that: the trade is still open in the app; after the restart its sell is found and "
          "booked, nothing is sold again, and the user is told of the target order", still and not is_open(tid)
          and len(r.sells()) == 1 and r.k.net[SYM] == 0 and row(tid).get("exit_reason") == "EOD_SQUARE_OFF"
          and "delete it there" in str(pages()), (still, all_sells(r), row(tid), pages()))


def t_day_end_after_spent_stop():
    r = rig()
    tid = in_run(r)
    r.k.sells_do = "rest"
    dies_at(r, "drive_exit_order", lambda: close(r, 79.0))
    oid = all_sells(r)[0][0]
    r.k.sells_do = "fill"
    r.m._live["CE"].exit_working = {"oid": oid, "qty": LOT, "reason": "SL", "px": 79.0, "looks": 1}
    r.m._exit_fail_count["CE"], r.m._exit_fail_at["CE"] = 5, HTM.time.t      # the stop has used up its tries
    r.m._exit_halted.add("CE")
    r.m._live["CE"].asked_fails = 5
    r.m.eod_squareoff()
    cycle(r, 3)
    check("TC-CLOSE-0310 the stop's five tries are used up and its last sell still rests when the day's end comes: that sell is "
          "ended, and the day's end sells with its own tries, once", [x[1] for x in all_sells(r)] == ["CANCELLED", "COMPLETE"]
          and r.k.net[SYM] == 0 and not is_open(tid), (all_sells(r), row(tid)))


def t_part_sold_over_restart():
    r = rig()
    tid = trade(r, qty=2 * LOT)
    restart(r)
    r.k.sells_do = "rest"
    dies_at(r, "drive_exit_order", lambda: r.m.eod_squareoff())
    r.k.fill(all_sells(r)[0][0], LOT)                # half of it fills, the rest is cancelled after the restart
    later(70)
    restart(r)
    r.k.sells_do = "fill"
    cycle(r)
    part = [(o["status"], o["filled_quantity"]) for o in r.k.book if o["transaction_type"] == "SELL"]
    over = outage(r, ("orders",))                    # the next sell cannot be checked, so it is not sent
    cycle(r)
    over()
    cycle(r, 3)
    sold = sum(o["filled_quantity"] for o in r.k.book if o["transaction_type"] == "SELL")
    check("TC-CLOSE-0311 a sell from before the restart had filled half: that half is counted once, also when the order book "
          "fails for a while after it; the other half is sold before the trade is booked", part == [("CANCELLED", LOT)]
          and sold == 2 * LOT and r.k.net[SYM] == 0 and not is_open(tid), (part, all_sells(r), r.k.net, row(tid)))


def t_part_sold_then_blind():
    r = rig()
    tid = trade(r, qty=2 * LOT)
    r.k.outside("OLD", "SELL", LOT, 85.0)            # half of it was sold in an earlier run; the row says 130
    restart(r)
    cycle(r)
    r.k.positions_down = True
    r.m.eod_squareoff()
    r.k.positions_down = False
    check("TC-CLOSE-0312 half of the trade was sold before the restart, and positions cannot be read at the day's end: only the "
          "lots Kite showed last are sold, not the quantity in the row", [x["quantity"] for x in r.sells()] == [LOT]
          and r.k.net[SYM] == 0, (r.sells(), r.k.net))
    cycle(r, 2)
    check("TC-CLOSE-0312b …and the trade is booked", not is_open(tid) and r.k.net[SYM] == 0, row(tid))


if __name__ == "__main__":
    for fn in (t_loaded, t_eod_modes, t_no_session, t_fill_unconfirmed, t_target_already_there, t_exit_before_link,
               t_targets_unreadable, t_buy_working, t_buy_dead, t_earlier_day, t_closed_meanwhile,
               t_empty_answer, t_unreadable, t_shared, t_two_rows, t_sell_before_crash, t_gate, t_expired,
               t_db_down, t_stored_candle, t_second_engine, t_kill, t_loss_limit, t_runtime,
               t_target_fired_at_exit, t_two_threads, t_same_run_untouched, t_wanted_over_restart,
               t_wanted_fails_once, t_day_end_during_stop, t_trading_end, t_own_tries, t_fired_unreadable,
               t_buy_unreadable, t_target_missing, t_seen_by_loop, t_normal_day, t_tick_starts_nothing,
               t_answer_lost, t_cancel_unchecked, t_answer_lost_blind, t_started_after_the_close,
               t_own_buy_working, t_refused_quiet, t_fired_after_the_sell, t_day_end_after_spent_stop,
               t_part_sold_over_restart, t_part_sold_then_blind, t_stopped_is_said, t_stopped_words, t_dies_after_booking):
        try:
            fn()
        except BaseException as e:                   # a crash is a failure, never a pass
            if isinstance(e, KeyboardInterrupt):
                raise
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} ran without raising", False, repr(e))
        finally:
            BT.LEDGER.clear()
    print(f"\n{'FAIL' if H.FAILS else 'PASS'}: HA after a restart — {len(H.FAILS)} failing")
    sys.exit(1 if H.FAILS else 0)
