# backend/app/engine/test_fleet_pause.py
#
# ── PAUSE_EXITS_20261224 ── (DEF-243, DEF-210, DEF-246) THE FLEET WHILE TRADING IS PAUSED.
#
# The Trading switch (global trade_on; /pause on Telegram) stops NEW trades. Open
# trades keep their stops and still exit. Before: the executor refused every
# order while the switch was off, so a paused machine could not exit, could not
# place or move a stop, and KILL closed nothing.
#
# The four REAL managers and both REAL GTT monitors of test_fleet_live trade here
# through the REAL ExecutionRouter AND the REAL ZerodhaOrderExecutor (that suite
# uses a fake executor, which has no switch), down to a KiteConnect-shaped fake
# over the same single fake account. Nothing leaves the process.
#   Icarus (IC_V2) 0001–0005 · Timberwolf (TMA_V2) 0006–0009 · Tigris (TSG_V1)
#   0010–0013 · Velvet (VET_V1) 0014–0017 · all together 0018–0020 · the lost
#   answer of a two-sided GTT, end to end 0021 · Scala (SCALP_V1) 0022–0023, 0031–0038
# Run:  PYTHONPATH=backend python3 backend/app/engine/test_fleet_pause.py
from __future__ import annotations

import os
import sys
import time
import types
from datetime import datetime
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/app/engine")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import requests                                                      # noqa: E402

import test_fleet_live as F                                          # noqa: E402
import app.config.global_loader as GL                                # noqa: E402
import app.execution.zerodha_executor as ZE                          # noqa: E402
from app.execution import broker_truth as BT                         # noqa: E402
from app.execution.execution_router import ExecutionRouter           # noqa: E402
from app.engine.ic import ic_group_manager as ICM                    # noqa: E402
from app.engine.ic.ic_live_core import G_CLOSED, L_CLOSED, L_OPEN    # noqa: E402
from app.engine.tsg.tsg_live_core import D_CLOSED                    # noqa: E402
from app.marketdata.ltp_store import LTPStore                        # noqa: E402

S_VT, S_IC_CE, S_IC_PE = F.S_VT, F.S_IC_CE, F.S_IC_PE
PASSED, FAILS = [0], []


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
    else:
        FAILS.append(name)
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {detail}" if detail and not cond else ""))


# ── the Trading switch, as the app reads it (never the real config file) ─────
SWITCH = {"trade_on": True}
GL.load_global_config = lambda: dict(SWITCH)
ZE._load_relay_config = lambda: None                 # straight to the (fake) Kite
ZE._LOT_CSV_DONE.set()                               # no lot list from the disk


class RawKite:
    """The KiteConnect calls ZerodhaOrderExecutor makes, answered by the fleet's
    one fake account (FleetKite: positions, orders, GTTs, fills)."""
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML = "BUY", "SELL", "NRML"
    GTT_TYPE_SINGLE, GTT_TYPE_OCO = "single", "two-leg"
    api_key, access_token = "k", "t"

    def __init__(self, acct):
        self.a = acct
        self.on_order = None                         # called after an accepted order

    def place_order(self, *, variety, exchange, tradingsymbol, transaction_type, quantity,
                    order_type, price, product, tag=None):
        oid = self.a._new_order(tradingsymbol, transaction_type, quantity, price)
        next(o for o in self.a.orders if o["order_id"] == oid)["tag"] = tag or ""
        if self.on_order:
            self.on_order(tradingsymbol, transaction_type)
        return oid

    def modify_order(self, *, variety, order_id, price):
        if self.a.modify_order(order_id, price) is None:
            raise RuntimeError("order cannot be modified")
        return order_id

    def cancel_order(self, *, variety, order_id):
        self.a.cancel_order(order_id)
        return order_id

    def orders(self):
        self.a._need()
        return self.a.get_orders()

    def positions(self):
        if not self.a.positions_readable:
            raise RuntimeError("positions unavailable")
        return self.a.positions()

    def ltp(self, key):
        self.a._need()
        return {key: {"last_price": self.a.px.get(key.split(":")[1], 0.0)}}

    quote = ltp

    def basket_order_margins(self, params, consider_positions=True):
        return {"final": {"total": self.a.margin_required}}

    def margins(self, segment):
        return {"available": {"live_balance": self.a.margin_available}}

    def place_gtt(self, *, trigger_type, tradingsymbol, exchange, trigger_values, last_price, orders):
        side, qty = orders[0]["transaction_type"], orders[0]["quantity"]
        i = len(trigger_values) - 1 if side == "BUY" else 0      # the stop side of the pair
        gid = self.a._gtt(tradingsymbol, qty, trigger_values[i], side, 1.0)
        self.a.gtts[gid].update(limit=orders[i]["price"], raw_triggers=list(trigger_values),
                                raw_orders=[dict(o) for o in orders])
        return {"trigger_id": int(gid)}

    def get_gtts(self):
        self.a._need()
        return [{"id": int(g["id"]), "status": g["status"],
                 "condition": {"tradingsymbol": g["symbol"], "trigger_values": list(g["raw_triggers"])},
                 "orders": [dict(o, result=g["orders"][0].get("result")) for o in g["raw_orders"]]}
                for g in self.a.gtts.values() if g["status"] != "deleted"]

    def delete_gtt(self, gid):
        self.a.cancel_gtt(str(gid))


class PauseFleet(F.Fleet):
    """The fleet of test_fleet_live on the real executor."""

    def __init__(self, **kw):
        SWITCH["trade_on"] = True
        super().__init__(**kw)
        a = self.kite
        ZE._LOT_CACHE.update({s: 65 for s in a.px})
        ZE._LOT_SRC.update({s: "kite" for s in a.px})
        self.raw = RawKite(a)
        bm = types.SimpleNamespace(is_trade_ready=lambda: a.logged_in, refresh=lambda: None,
                                   get_trade_kite=lambda: self.raw, get_data_kite=lambda: self.raw)
        self.ex = ZE.ZerodhaOrderExecutor(bm)
        self.ex._GTT_VERIFY_GAPS, self.ex._GTT_VERIFY_WINDOW_S = (0.0,), 0.0
        self.ex._AMBIG_GAPS = (0.0,)
        r = ExecutionRouter(self.ex)
        self.ic.executor = self.icmon.executor = r
        self.t2.executor = self.t2mon.executor = r
        self.ts.executor = self.vet.executor = r
        ICM.load_global_config = GL.load_global_config   # Icarus reads the switch at entry too

    def px(self, s, p):
        LTPStore.update(s, p)
        self.kite.set_px(s, p)

    def orders_sent(self):
        return [o for o in self.kite.orders if o["src"] == "APP"]

    def clean(self):
        """Flat, no GTT armed, no order working."""
        k = self.kite
        left = {s: q for s, q in k.net.items() if q}
        return (not left and not k.active_gtts() and not k.open_orders(),
                f"net {left} gtts {[(g['symbol'], g['qty']) for g in k.active_gtts()]} "
                f"working {[o['order_id'] for o in k.open_orders()]}")


def pause():
    SWITCH["trade_on"] = False


def stops(f, sym):
    return [g for g in f.kite.active_gtts() if g["symbol"] == sym]


def refused(fn):
    """(refused by the Trading switch, what happened)"""
    try:
        return False, repr(fn())
    except ZE.TradingDisabledError as e:
        return True, repr(e)
    except Exception as e:
        return False, repr(e)


# ═══ Icarus ═════════════════════════════════════════════════════════════════
def t_icarus():
    f = PauseFleet()
    in_ = f.ic_enter()
    pause()
    f.ic.force_square_off_all(reason="EOD")
    ok, why = f.clean()
    check("TC-PAUSE-0001 Icarus, trading paused: the end-of-day exit closes all four legs, no GTT left",
          in_ and ok and f.ic.current_group().state == G_CLOSED, why)

    f = PauseFleet()
    in_ = f.ic_enter()
    armed = len(f.kite.active_gtts())
    pause()
    res = f.ic.kill_all()
    ok, why = f.clean()
    check("TC-PAUSE-0002 Icarus, trading paused: KILL closes everything and leaves no GTT",
          in_ and armed == 2 and ok and res["ok"] and res["remaining"] == 0, f"{res} {why}")

    f = PauseFleet()
    in_ = f.ic_enter()
    pause()
    old = {g["id"] for g in stops(f, S_IC_PE)}
    f.px(S_IC_PE, 60.0)
    f.px(S_IC_CE, 140.0)                             # the call side stops out at the broker
    f.ic_sweep()
    n0 = len(f.orders_sent())
    f.ic.process_due(int(time.time()) + 61)          # the put side moves to cost; the adjustment is due
    new = stops(f, S_IC_PE)
    check("TC-PAUSE-0003 Icarus, trading paused: the other side's stop is moved to cost (one GTT, the "
          "new one), the leg stays open", in_ and f.ic_legs()["L2"].state == L_OPEN and len(new) == 1
          and new[0]["id"] not in old and new[0]["trigger"] == 97.0 and f.kite.net.get(S_IC_PE) == -195,
          f"state {f.ic_legs()['L2'].state} stops {[(g['id'], g['trigger']) for g in new]} "
          f"net {f.kite.net.get(S_IC_PE)}")
    check("TC-PAUSE-0003b …and the adjustment, a NEW position, is not opened",
          "L1A" not in f.ic_legs() and len(f.orders_sent()) == n0, str(list(f.ic_legs())))

    f = PauseFleet()
    f.kite.gtt_fail = True                           # the broker takes no GTT at entry
    in_ = f.ic_enter()
    f.kite.gtt_fail = False
    none_yet = not f.kite.active_gtts()
    pause()
    f.kite.clock.sleep(f.ic.GTT_RETRY_S + 1)
    f.ic.retry_failed_protection()
    check("TC-PAUSE-0004 Icarus, trading paused: a stop GTT that failed at entry is placed on the retry "
          "(both shorts covered)", in_ and none_yet and len(stops(f, S_IC_CE)) == 1
          and len(stops(f, S_IC_PE)) == 1, f"{len(f.kite.active_gtts())} GTT(s)")

    f = PauseFleet()
    pause()
    in_ = f.ic_enter()
    check("TC-PAUSE-0005 Icarus, trading paused: a new entry is refused, nothing is sent",
          not in_ and not f.kite.orders, f"entered {in_} orders {len(f.kite.orders)}")


# ═══ Timberwolf ═════════════════════════════════════════════════════════════
def t_timberwolf():
    f = PauseFleet()
    f.t2_enter()
    in_ = f.t2.group is not None and len(stops(f, S_VT)) == 1
    pause()
    f.px(S_VT, 9.5)                                  # its target
    f.t2.on_minute(f.ts_of(13, 10), None, f.chain)
    ok, why = f.clean()
    check("TC-PAUSE-0006 Timberwolf, trading paused: its target exit closes the short and the hedge, "
          "no GTT left", in_ and ok and f.t2.group is None, why)

    f = PauseFleet()
    f.t2_enter()
    in_ = f.t2.group is not None and len(stops(f, S_VT)) == 1
    pause()
    f.t2.kill_close(f.ts_of(13, 30))
    ok, why = f.clean()
    check("TC-PAUSE-0007 Timberwolf, trading paused: KILL closes everything and leaves no GTT",
          in_ and ok and f.t2.group is None, why)

    f = PauseFleet()
    f.raw.on_order = lambda s, txn: txn == "SELL" and pause()    # the switch goes off as the short fills
    f.t2_enter()
    g = f.t2.group or {}
    mine = stops(f, S_VT)
    check("TC-PAUSE-0008 Timberwolf, paused between its short and the stop: the stop is still placed "
          "and tracked", len(mine) == 1 and mine[0]["qty"] == 130
          and str((g.get("sell") or {}).get("gtt_id")) == mine[0]["id"] and f.kite.net.get(S_VT) == -130,
          f"{len(mine)} GTT(s) group {bool(g)} net {f.kite.net.get(S_VT)}")

    f = PauseFleet()
    pause()
    f.t2_enter()
    check("TC-PAUSE-0009 Timberwolf, trading paused: a new entry is refused, nothing is sent",
          f.t2.group is None and not f.kite.orders, f"orders {len(f.kite.orders)}")


# ═══ Tigris (no GTT: its stops are in the app) ═══════════════════════════════
def t_tigris():
    f = PauseFleet()
    in_ = f.ts_enter()
    pause()
    f.ts.square_off_all("EOD")
    ok, why = f.clean()
    check("TC-PAUSE-0010 Tigris, trading paused: the end-of-day exit closes all four legs",
          in_ and ok and f.ts._core.state == D_CLOSED, why)

    f = PauseFleet()
    in_ = f.ts_enter()
    pause()
    f.ts.kill_all()
    ok, why = f.clean()
    check("TC-PAUSE-0011 Tigris, trading paused: KILL closes everything, no GTT", in_ and ok
          and f.ts._core.state == D_CLOSED, why)

    f = PauseFleet()
    in_ = f.ts_enter()
    pause()
    f.px(S_IC_CE, 127.0)
    f.px(S_IC_PE, 127.0)                             # −₹7,800: past its ₹6,000 basket stop
    f.ts.on_minute(f.now)
    ok, why = f.clean()
    check("TC-PAUSE-0012 Tigris, trading paused: its basket stop still works and closes everything",
          in_ and ok and f.ts._core.state == D_CLOSED, why)

    f = PauseFleet()
    pause()
    in_ = f.ts_enter()
    check("TC-PAUSE-0013 Tigris, trading paused: a new entry is refused, nothing is sent",
          not in_ and not f.kite.orders, f"entered {in_} orders {len(f.kite.orders)}")


# ═══ Velvet (no GTT: its stops are in the app) ═══════════════════════════════
def t_velvet():
    f = PauseFleet()
    in_ = f.vet_enter() is not None
    pause()
    f.vet_exit()
    ok, why = f.clean()
    check("TC-PAUSE-0014 Velvet, trading paused: its signal exit closes the short and the wing",
          in_ and ok and f.vet.pos is None, why)

    f = PauseFleet()
    in_ = f.vet_enter() is not None
    pause()
    f.vet.kill(ts=3000)
    ok, why = f.clean()
    check("TC-PAUSE-0015 Velvet, trading paused: KILL closes everything, no GTT",
          in_ and ok and f.vet.pos is None, why)

    f = PauseFleet()
    f.vet.cfg["sl_pct"] = 20.0                       # the stop its Settings can carry
    in_ = f.vet_enter() is not None
    pause()
    f.px(S_VT, 245.0)                                # sold at 200: past the 240 stop
    hit = f.vet.check_sltp(3000)
    ok, why = f.clean()
    check("TC-PAUSE-0016 Velvet, trading paused: its stop still works and closes everything",
          in_ and ok and f.vet.pos is None, f"hit {hit} {why}")

    f = PauseFleet()
    pause()
    f.vet_enter()
    check("TC-PAUSE-0017 Velvet, trading paused: a new entry is refused, nothing is sent",
          f.vet.pos is None and not f.kite.orders, f"orders {len(f.kite.orders)}")


# ═══ all four on one account ═════════════════════════════════════════════════
def t_all_together():
    f = PauseFleet()
    in_ = F.all_in(f)
    pause()
    f.vet.kill(ts=3000)
    f.t2.kill_close(f.ts_of(13, 30))
    f.ts.kill_all()
    f.ic.kill_all()
    ok, why = f.clean()
    check("TC-PAUSE-0018 all four open on shared strikes, trading paused: KILL one by one leaves the "
          "account flat, no GTT, no working order", in_ and ok, why)

    # the switch goes off half-way through an entry: what was bought is sold back
    left = {}
    for name, enter in (("Icarus", "ic_enter"), ("Timberwolf", "t2_enter"),
                        ("Tigris", "ts_enter"), ("Velvet", "vet_enter")):
        f = PauseFleet()
        f.raw.on_order = lambda s, txn: txn == "BUY" and pause()
        getattr(f, enter)()
        ok, why = f.clean()
        if not ok or not f.kite.orders or any(
                o["transaction_type"] == "SELL" and o["tradingsymbol"] in (S_VT, S_IC_CE, S_IC_PE)
                for o in f.kite.orders):
            left[name] = f"{why} orders {[(o['transaction_type'], o['tradingsymbol']) for o in f.kite.orders]}"
    check("TC-PAUSE-0019 paused between the wing and the short of an entry, each strategy: no short is "
          "opened and the wing already bought is sold back", not left, str(left))

    f = PauseFleet()
    r = f.ic.executor
    pause()
    got = {n: refused(fn) for n, fn in (
        ("place_buy", lambda: r.place_buy(S_IC_CE, 1, 65)),
        ("place_wing_buy", lambda: r.place_wing_buy(F.W_IC_CE, 1, 65)),
        ("place_sell_entry", lambda: r.place_sell_entry(S_IC_CE, 1, 65)))}
    check("TC-PAUSE-0020 trading paused: the three calls that open a position are refused by the executor, "
          "nothing reaches the broker", all(v[0] for v in got.values()) and not f.kite.orders, str(got))


# ═══ DEF-246 end to end: the answer of a two-sided GTT is lost ═══════════════
class LossyRelay:
    """Two relays; the first passes a GTT to the broker, then its answer is lost."""
    raw = None

    def __init__(self, url, secret, api_key, access_token):
        self.first = url.endswith("A")

    def place_order(self, **kw):
        return self.raw.place_order(**kw)

    def modify_order(self, **kw):
        return self.raw.modify_order(**kw)

    def cancel_order(self, **kw):
        return self.raw.cancel_order(**kw)

    def cancel_gtt(self, gid):
        return self.raw.delete_gtt(gid)

    def place_gtt(self, **kw):
        out = self.raw.place_gtt(**kw)
        if self.first and kw["trigger_type"] == RawKite.GTT_TYPE_OCO:
            raise requests.exceptions.ReadTimeout("Read timed out. (read timeout=10)")
        return out


def t_lost_oco_answer():
    real = ZE.RelayClient, ZE._load_relay_config, ZE._start_bg
    f = PauseFleet()
    LossyRelay.raw = f.raw
    ZE.RelayClient = LossyRelay
    ZE._load_relay_config = lambda: {"relays": [
        {"url": f"http://{x}", "host": x, "secret": "s", "is_primary": x == "A"} for x in "AB"]}
    ZE._start_bg = lambda fn, name: None
    try:
        adj = F._icarus_l1_stopped(f)                # the call side stopped: the adjustment is bought
        sym = adj.symbol if adj else ""
        mine = stops(f, sym)
        ids = [str(x) for x in (f.ic.leg_runtime("L1A").get("gtt_ids") or [])] if adj else []
        check("TC-PAUSE-0021 Icarus's adjustment, the relay's answer to its two-sided GTT is lost: exactly "
              "one GTT exists and it is the one the app tracks", adj is not None and len(mine) == 1
              and ids == [mine[0]["id"]] and len(mine[0]["raw_triggers"]) == 2,
              f"{sym} GTTs {[g['id'] for g in mine]} tracked {ids}")
        f.ic.kill_all()
        ok, why = f.clean()
        check("TC-PAUSE-0021b …and KILL afterwards leaves no GTT behind", ok, why)
    finally:
        ZE.RelayClient, ZE._load_relay_config, ZE._start_bg = real


# ═══ Scala: the end-of-day job is also what its KILL runs ════════════════════
def t_scala():
    import app.jobs.scalp_live_eod as E
    import app.execution.executor_factory as EF
    import app.execution.kill_switch as KS
    real = (E.TradeStateManager._REGISTRY, E.time, E.close_trade, EF.get_executor_for_strategy)
    closed = []

    def alerts(f):                                   # what the fleet's fake Telegram was given
        return [str(t) for t in f.sent["telegram"] if "notify_critical" in str(t[0])]

    def held(f, sym, direction, gtt=False):
        trade = types.SimpleNamespace(symbol=sym, qty=65, trade_id="T1", buy_price=97.0,
                                      trade_direction=direction, entry_time=time.time())
        f.kite.net[sym] = -65 if direction == "SHORT" else 65
        if gtt:                                      # its stop and target at the broker
            lo, hi = 48.0, 140.0
            trade.gtt_id = f.ex.place_gtt_oco(sym, 65, *((hi, lo) if direction == "SHORT" else (lo, hi)),
                                              last_price=97.0, direction=direction)
        m = types.SimpleNamespace(active_trade=trade, in_trade=True, selection_locked=True,
                                  _save_state=lambda: None)
        E.TradeStateManager._REGISTRY = {"SCALP_V1": {"CE_1": m}}
        EF.get_executor_for_strategy = lambda sid: ExecutionRouter(f.ex)
        return m
    try:
        E.time = types.SimpleNamespace(sleep=lambda s: None, time=time.time)
        E.close_trade = lambda **kw: closed.append(kw)
        f = PauseFleet()
        m = held(f, S_IC_CE, "SHORT")
        pause()
        n = E._squareoff_live_trades()
        ok, why = f.clean()
        check("TC-PAUSE-0022 Scala, trading paused: the end-of-day job buys back its open short and books "
              "the broker's fill", n == 1 and ok and m.active_trade is None and closed
              and closed[-1]["exit_order_id"] and closed[-1]["exit_price"] == 97.0, f"n={n} {why} {closed}")
        f = PauseFleet()
        m = held(f, S_IC_PE, "LONG")
        pause()
        res = KS._kill_scalp_v1()
        ok, why = f.clean()
        check("TC-PAUSE-0023 Scala, trading paused: KILL sells its open option", ok and m.active_trade is None,
              f"{res} {why}")

        bad = {}
        for name, paused, direction, run in (
                ("end of day, paused", True, "SHORT", E._squareoff_live_trades),
                ("KILL, paused", True, "LONG", KS._kill_scalp_v1),
                ("end of day, trading on", False, "SHORT", E._squareoff_live_trades)):
            f = PauseFleet()
            held(f, S_IC_CE, direction, gtt=True)
            armed = len(f.kite.active_gtts())
            if paused:
                pause()
            run()
            ok, why = f.clean()
            if not (armed == 1 and ok and not alerts(f)):
                bad[name] = f"armed before={armed} {why} alerts={alerts(f)}"
        check("TC-PAUSE-0031 Scala's stop-and-target GTT is cancelled when its end-of-day job or KILL closes the "
              "trade (paused or not): flat, no GTT left", not bad, str(bad))

        f = PauseFleet()
        m = held(f, S_IC_CE, "SHORT", gtt=True)
        gid = m.active_trade.gtt_id
        f.raw.delete_gtt = lambda g: None            # the broker says yes and keeps it armed
        pause()
        E._squareoff_live_trades()
        check("TC-PAUSE-0032 …the broker keeps that GTT armed: the trade is still closed, and an alert names the "
              "GTT to delete by hand", not f.kite.net.get(S_IC_CE) and m.active_trade is None
              and len(alerts(f)) == 1 and str(gid) in alerts(f)[0], f"net {f.kite.net.get(S_IC_CE)} alerts {alerts(f)}")

        def after(change, runs=(E._squareoff_live_trades, KS._kill_scalp_v1)):
            """`change` happens at the broker; then the job, or KILL, meets the trade: with trading on, and paused."""
            for run in runs:
                for paused in (False, True):
                    f = PauseFleet()
                    held(f, S_IC_CE, "SHORT", gtt=True)
                    LTPStore.update(S_IC_CE, 97.0)
                    change(f)
                    for o in f.kite.orders:          # Kite dates every order
                        o.setdefault("order_timestamp", kite_time())
                    if paused:
                        pause()
                    run()
                    yield f"{run.__name__} {'paused' if paused else 'on'}", f

        def kite_time(ago_s=0):
            return datetime.fromtimestamp(time.time() - ago_s, F.IST).strftime("%Y-%m-%d %H:%M:%S")

        def bought(f):                               # filled buys on the contract, whoever sent them
            return sum(o["filled_quantity"] for o in f.kite.orders if o["transaction_type"] == "BUY")

        for tid, what, change, price in (
                ("TC-PAUSE-0033", "its GTT has already bought it back and the app has not seen it yet",
                 lambda f: f.kite.set_px(S_IC_CE, 140.3), 140.3),
                ("TC-PAUSE-0034", "it was closed by hand a moment ago",
                 lambda f: f.kite.manual(S_IC_CE, "BUY", 65), 97.0)):
            bad = {}
            for name, f in after(change):
                ok, why = f.clean()
                if not (ok and bought(f) == 65 and closed[-1]["exit_price"] == price and not alerts(f)):
                    bad[name] = f"{why} bought {bought(f)} booked {closed[-1]['exit_price']} alerts {alerts(f)}"
            check(f"{tid} Scala, {what}: end of day and KILL send no second order (paused or not); flat, no "
                  "GTT left, booked at the broker's fill", not bad, str(bad))

        def empty(f):
            f.raw.positions = lambda: {"net": []}

        def reentered(f):                            # an earlier trade on the contract was bought back an hour ago
            f.kite.manual(S_IC_CE, "BUY", 65)
            f.kite.orders[-1]["order_timestamp"] = kite_time(3600)
            f.kite.net[S_IC_CE] = -65
            empty(f)

        bad = {}
        for what, change, n in (("cannot be read", lambda f: setattr(f.kite, "positions_readable", False), 65),
                                ("answer empty by mistake", empty, 65),
                                ("answer empty, and an earlier trade's buy is in the order list", reentered, 130)):
            for name, f in after(change):
                ok, why = f.clean()
                if not (ok and bought(f) == n):
                    bad[f"{what}, {name}"] = f"{why} bought {bought(f)}"
        check("TC-PAUSE-0035 Scala, the broker's positions cannot be read or answer empty by mistake (also with an "
              "earlier trade's exit on the contract today): that is no proof that the trade is closed, so the exit "
              "still goes", not bad, str(bad))

        def rests(f):                                # the price runs away from the exit's limit
            f.kite.set_px(S_IC_CE, 110.0)
            f.raw.ltp = f.raw.quote = lambda key: {key: {"last_price": 97.0}}

        bad = {}
        for what, change in (("cannot be placed", lambda f: f.kite.place_raises.update({S_IC_CE: "relay unreachable"})),
                             ("is rejected", lambda f: f.kite.reject.update({S_IC_CE: "RMS: outside the price band"})),
                             ("is not filled", rests)):
            for name, f in after(change):
                left = stops(f, S_IC_CE)
                if not (len(left) == 1 and f.kite.net.get(S_IC_CE) == -65 and len(alerts(f)) == 1
                        and left[0]["id"] in alerts(f)[0] and S_IC_CE in alerts(f)[0]):
                    bad[f"{what}, {name}"] = f"GTTs {len(left)} net {f.kite.net.get(S_IC_CE)} alerts {alerts(f)}"
        check("TC-PAUSE-0036 Scala, the exit order cannot be placed, is rejected or is not filled: its stop GTT stays at "
              "the broker, because the position is still open, and one alert says so", not bad, str(bad))

        bad = {}
        for name, f in after(lambda f: f.px(S_IC_CE, 150.0)):    # past the stop's trigger AND its limit: it rests
            if not (f.kite.net.get(S_IC_CE) == 0 and len(f.kite.open_orders()) == 1 and len(alerts(f)) == 1
                    and "fired as well" in alerts(f)[0]):
                bad[name] = f"net {f.kite.net.get(S_IC_CE)} working {len(f.kite.open_orders())} alerts {alerts(f)}"
        check("TC-PAUSE-0037 Scala, its GTT fired but its order is still waiting: the exit closes the trade, and one "
              "alert says to look for an extra order or position", not bad, str(bad))

        def slow_book(f):                            # the order book shows the fill only on the 6th read
            real_fill, n = f.ex.get_order_fill, [0]
            f.ex.get_order_fill = lambda oid: (n.__setitem__(0, n[0] + 1), real_fill(oid if n[0] > 5 else "none"))[1]

        bad = {}
        for name, f in after(slow_book):
            ok, why = f.clean()
            if not (ok and not alerts(f) and closed[-1]["exit_price"] == 97.0 and closed[-1]["exit_order_id"]):
                bad[name] = f"{why} alerts {alerts(f)} booked {closed[-1]}"
        check("TC-PAUSE-0038 Scala, the broker's order list shows the fill a few seconds late: the GTT still goes, the "
              "fill is booked, no alert", not bad, str(bad))
    finally:
        (E.TradeStateManager._REGISTRY, E.time, E.close_trade, EF.get_executor_for_strategy) = real


SCENARIOS = (t_icarus, t_timberwolf, t_tigris, t_velvet, t_all_together, t_lost_oco_answer, t_scala)

if __name__ == "__main__":
    only = sys.argv[1:]
    for fn in SCENARIOS:
        if only and fn.__name__ not in only:
            continue
        print(f"\n── {fn.__name__} ──")
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append(f"{fn.__name__} raised {e!r}")
    print(f"\n{PASSED[0]} checks passed, {len(FAILS)} failed")
    if FAILS:
        for x in FAILS:
            print("  FAILED:", x)
        sys.exit(1)
    print("ALL FLEET PAUSE CHECKS PASSED")
