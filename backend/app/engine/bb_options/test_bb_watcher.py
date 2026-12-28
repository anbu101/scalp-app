# backend/app/engine/bb_options/test_bb_watcher.py
#
# ── BB_WATCHER_20261225 ── (DEF-296) Bobbin (BB_V1) and Baobab (BB_V2), LIVE: the watcher that looks every 30 seconds
# whether a stop order (GTT) has fired. Since v11.5.2 every look ended in FETCH_FAIL, so a filled stop or target was
# never noticed, and with two targets the next exit after target 1 sold the whole quantity: a short position.
# The real chain is driven: GTTMonitor + BBTradeManager + the state files + the trade book → StrategyExecutor →
# ExecutionRouter → ZerodhaOrderExecutor → a fake Kite whose stop orders fire on the price, and whose sales can wait,
# part-fill, be refused, or not be named yet. The clock is a fake one: nothing really waits.
#   TC-CLOSE-0110…0119  start to end: one and two targets, stop, target 1, target 2, trailing; both strategies
#   TC-CLOSE-0120…0129  only a filled sale books: waiting, refused, part-filled, not named; no other sale is taken for it
#   TC-CLOSE-0130…0139  two targets and a stop: the second half's own stop order comes first
#   TC-CLOSE-0140…0149  the stop order is gone from Kite's list; another strategy holds the contract too
#   TC-CLOSE-0150…0159  the watcher and an exit at the same moment; a stop that fired just before an exit
#   TC-CLOSE-0160…0164  KILL after the first half is booked
#   TC-CLOSE-0165…0169  the trailing stop: never two stop orders for one half
#   TC-CLOSE-0170…0174  after a restart of the app; the loss limit
#   TC-CLOSE-0340…0344  a restart when one half is sold: the right half is booked
#   TC-CLOSE-0345…0352  an exit that had to hold back a half is repeated until the half is closed or the market is
#   TC-CLOSE-0353…0357  both halves gone; Kite's orders unreadable; a fired stop order that Kite lists no more
#   TC-CLOSE-0390…0399  Kite never names the sale of a fired stop order; all sold by hand while a sale waits; one odd positions answer
#   TC-NOANS-0064…0066, 0074  Kite gives no answer to the sale of an exit (NO_ANSWER_20261228)
#   TC-CLOSE-0400…0406  the trailing stop: another strategy's sale, or one by hand, is not taken for the old stop's own
# Run:  python3 scripts/run_suites.py backend/app/engine/bb_options/test_bb_watcher.py
import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time as _real_time
import types
from pathlib import Path

HOME = tempfile.mkdtemp(prefix="bb_watcher_")
atexit.register(shutil.rmtree, HOME, True)
os.environ["HOME"] = os.environ["USERPROFILE"] = HOME
os.environ["SCALP_TEST_MODE"] = "1"
for _k in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_LOG_DIR", "SCALP_STATE_DIR", "SCALP_CONFIG_DIR", "SCALP_ZERODHA_DIR"):
    os.environ.pop(_k, None)
APP = Path(HOME) / ".scalp-app"
(APP / "strategies").mkdir(parents=True)
(APP / "global_config.json").write_text(json.dumps({"trade_on": True}))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.engine.bb_options.bb_trade_manager as TM                  # noqa: E402
import app.engine.bb_options.bb_trade_state_manager as SM            # noqa: E402
import app.engine.bb_options.gtt_monitor as GM                       # noqa: E402
import app.execution.broker_truth as BT                              # noqa: E402
import app.execution.kill_check as KC                                # noqa: E402
import app.execution.order_notes as ON                               # noqa: E402
import app.execution.strategy_executor as SE                         # noqa: E402
import app.execution.zerodha_executor as ZE                          # noqa: E402
from app.api import fleet_today_routes as F                          # noqa: E402
from app.core.engine_registry import BB_ENGINE_REGISTRY              # noqa: E402
from app.execution.execution_router import ExecutionRouter           # noqa: E402
from app.execution.testkit_fake_kite import isolate                  # noqa: E402
from app.marketdata.ltp_store import LTPStore                        # noqa: E402

SENT = isolate()                     # audit, alerts, Telegram → lists; app.db → a temp file
from app.db import sqlite as DB                                      # noqa: E402
from app.db.migrations.runner import run_migrations                  # noqa: E402

run_migrations(DB.get_conn())
SE._db_path = F._db_path = lambda: str(DB.DB_PATH)
F._mark = lambda sym, now: (100.0, now, False)
F._allowed = lambda sid: True
ZE._load_relay_config = lambda: None                                 # direct to the (fake) Kite
BT.DB_FALLBACK = False                                               # other strategies' lots: only the views registered below
BT.session_open = lambda: True
TM.evaluate_strategy_risk = lambda *a, **k: None

FAILS, SYM, FUT, LOT = [], "BANKNIFTY27JAN52000PE", "BANKNIFTY27JANFUT", 30
SIDS = {"BB_V1": "Bobbin", "BB_V2": "Baobab"}


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {str(detail)[:900]}" if detail != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


class Clock:
    """Sleeping moves it on, and what is planned at the broker happens; nothing really waits."""

    def __init__(self):
        self.t, self.plan, self.lock = 1_800_000_000.0, [], threading.RLock()

    def time(self): return self.t
    monotonic = perf_counter = time

    def sleep(self, s):
        with self.lock:
            self.t += max(float(s or 0), 0.001)
            due, self.plan = [p for p in self.plan if p[0] <= self.t], [p for p in self.plan if p[0] > self.t]
        for _, fn in due:
            fn()

    def after(self, s, fn): self.plan.append((self.t + s, fn))
    def __getattr__(self, name): return getattr(_real_time, name)


CLOCK = Clock()
TM.time = SM.time = GM.time = ZE.time = CLOCK
_FLAT = BT.flat_proven
BT.flat_proven = lambda *a, **k: _FLAT(*a, **{**k, "clock": CLOCK.time})
KC._clock = ON._clock = CLOCK.time
KC._sleep = CLOCK.sleep


class Kite:
    """The KiteConnect calls ZerodhaOrderExecutor makes. gtt_sale: what the sale of a stop order that fires does:
    fill | rest | reject | part. unnamed: that many reads of the list do not name the sale yet."""
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML, PRODUCT_MIS = "BUY", "SELL", "NRML", "MIS"
    GTT_TYPE_SINGLE, GTT_TYPE_OCO = "single", "two-leg"
    api_key, access_token = "k", "t"

    def __init__(self, px):
        self.px, self.book, self.net, self.trig = {SYM: px, FUT: 52000.0}, [], {}, {}
        self.gtt_sale, self.app_sale, self.unnamed, self.old_shape = "fill", "fill", 0, False
        self.down, self.no_cancel, self.no_delete, self.on_delete, self.gtt_refused, self.lag = set(), False, set(), {}, set(), {}
        self.placed, self.deleted, self.cancelled = [], [], []

    # ── the exchange ──
    def o(self, oid): return next(x for x in self.book if x["order_id"] == str(oid))

    def new(self, side, qty, price, src, sym=SYM):
        self.book.append(dict(order_id=f"K{len(self.book) + 1}", tradingsymbol=sym, transaction_type=side, quantity=int(qty), price=float(price), status="OPEN",
                              filled_quantity=0, pending_quantity=int(qty), average_price=0.0, status_message="", src=src,
                              order_timestamp=_real_time.strftime("%Y-%m-%d %H:%M:%S", _real_time.gmtime(CLOCK.t + 19800))))
        return self.book[-1]

    def fill(self, oid, qty=None, price=None):
        o = self.o(oid)
        q = o["pending_quantity"] if qty is None else int(qty)
        done, px = o["filled_quantity"], self.px[o["tradingsymbol"]] if price is None else price
        o["average_price"] = round((o["average_price"] * done + px * q) / (done + q), 4)
        o["filled_quantity"], o["pending_quantity"] = done + q, o["pending_quantity"] - q
        o["status"] = "COMPLETE" if not o["pending_quantity"] else "OPEN"
        s = o["tradingsymbol"]
        self.net[s] = self.net.get(s, 0) + (q if o["transaction_type"] == "BUY" else -q)
        return o["order_id"]

    def end(self, oid, status="CANCELLED"): self.o(oid).update(status=status, pending_quantity=0)

    def go(self, px):
        """The price moves, and the stop orders in reach fire."""
        self.px[SYM] = float(px)
        LTPStore.update(SYM, float(px))
        for gid, g in list(self.trig.items()):
            t = g["condition"]["trigger_values"]
            hit = 0 if px <= t[0] else 1 if len(t) == 2 and px >= t[1] else None
            if g["status"] == "active" and hit is not None:
                self.fire(gid, hit)

    def fire(self, gid, i=0):
        g = self.trig[int(gid)]
        g["status"] = "triggered"
        o = self.new("SELL", g["orders"][i]["quantity"], g["orders"][i]["price"], f"GTT{gid}")
        g["sale"], g["i"], self.lag[int(gid)] = o["order_id"], i, self.unnamed
        if self.gtt_sale == "fill":
            self.fill(o["order_id"])
        elif self.gtt_sale == "reject":
            self.end(o["order_id"], "REJECTED")
        elif self.gtt_sale == "part":
            self.fill(o["order_id"], LOT)
        return o["order_id"]

    def by_hand(self, qty, price, side="SELL"):
        """A filled order the app did not send: by hand in Kite, or another strategy's stop."""
        return self.fill(self.new(side, qty, price, "HAND")["order_id"], price=price)

    # ── Kite's calls ──
    def _up(self, what):
        if what in self.down:
            raise RuntimeError(f"{what}: 504")

    def place_order(self, **kw):
        self._up("place_order")
        o = self.new(kw["transaction_type"], kw["quantity"], kw["price"], "APP", kw["tradingsymbol"])
        o["tag"] = kw.get("tag", "")
        self.placed.append(o)
        do = self.app_sale if o["transaction_type"] == "SELL" else "fill"
        if do == "fill":
            self.fill(o["order_id"])
        return o["order_id"]

    def cancel_order(self, variety=None, order_id=None, **kw):
        self.cancelled.append(order_id)
        if self.no_cancel:
            raise RuntimeError("Order cannot be cancelled now (503)")
        if self.o(order_id)["status"] == "OPEN":
            self.end(order_id)

    def orders(self):
        self._up("orders")
        return [dict(x) for x in self.book]

    def positions(self):
        self._up("positions")
        flow = lambda s, side: sum(o["filled_quantity"] for o in self.book if o["tradingsymbol"] == s and o["transaction_type"] == side)
        return {"net": [{"tradingsymbol": s, "exchange": "NFO", "quantity": q, "day_buy_quantity": flow(s, "BUY"), "day_sell_quantity": flow(s, "SELL")}
                        for s, q in self.net.items()], "day": []}

    def ltp(self, *keys): return {k: {"last_price": self.px[k.split(":", 1)[1]]} for k in keys}
    quote = ltp

    def place_gtt(self, **kw):
        self._up("place_gtt")
        if len(self.trig) + 1 in self.gtt_refused:
            self.gtt_refused.add(len(self.trig) + 2)
            raise RuntimeError("GTT refused")
        gid = 901 + len(self.trig)
        self.trig[gid] = {"id": gid, "status": "active", "condition": {"tradingsymbol": kw["tradingsymbol"], "exchange": "NFO", "trigger_values": kw["trigger_values"],
                                                                      "last_price": kw["last_price"]}, "orders": [dict(o) for o in kw["orders"]]}
        return {"trigger_id": gid}

    def get_gtts(self):
        self._up("gtts")
        out = []
        for gid, g in self.trig.items():
            if g["status"] == "gone":
                continue
            orders = [dict(o, result=None) for o in g["orders"]]
            if "sale" in g:
                if self.lag.get(gid, 0) > 0:
                    self.lag[gid] -= 1
                else:
                    orders[g["i"]]["result"] = {"order_id": g["sale"]} if self.old_shape else {"order_result": {"status": "success", "order_id": g["sale"], "rejection_reason": ""}}
            out.append({k: v for k, v in dict(g, orders=orders).items() if k not in ("sale", "i")})
        return out

    def delete_gtt(self, gid):
        self.deleted.append(int(gid))
        self.on_delete.pop(int(gid), lambda: None)()
        if int(gid) in self.no_delete:
            raise RuntimeError("GTT cannot be deleted now (503)")
        if self.trig[int(gid)]["status"] == "active":
            self.trig[int(gid)]["status"] = "deleted"


class Sig:
    """The signal engine's flags."""
    def __init__(self): self.on, self.outs = set(), []
    def confirm_entry(self, side): self.on.add(side)
    def notify_exit(self, side): self.on.discard(side), self.outs.append(side)


class Rig:
    """One strategy, LIVE, with an open put it has bought by itself at 100: stop 80, target 1 at 120, target 2 at 150."""

    def __init__(self, sid="BB_V1", two=True, trail=False, enter=True, **kite):
        for s in SIDS:
            (APP / "strategies" / f"{s}.json").write_text(json.dumps(
                {"trade_execution_mode": "LIVE", "multiple_targets": two, "trailing_sl": trail, "sl_pct": 20.0, "tp_pct": 20.0, "tp1_pct": 20.0, "tp2_pct": 50.0,
                 "lots": 2, "ce_lots": 2, "pe_lots": 2, "lots_leg1": 1, "lots_leg2": 1, "max_loss": 0, "max_profit": 0}))
        CLOCK.t += 100000
        CLOCK.plan.clear()
        ON._reset_for_tests(), KC._reset_for_tests(), BT.reset_app_orders(), BT.LEDGER.clear(), BT._FLAT_SEEN.clear()
        for f in BT._kill_dir().glob("*_gtt_kill.json"):
            f.unlink()
        self.sid, self.two, self.k = sid, two, Kite(100.0)
        for name, v in kite.items():
            setattr(self.k, name, v)
        LTPStore.update(SYM, 100.0), LTPStore.update(FUT, 52000.0)
        bm = types.SimpleNamespace(is_trade_ready=lambda: "session" not in self.k.down, refresh=lambda: None, get_trade_kite=lambda: self.k, get_data_kite=lambda: self.k)
        zx = ZE.ZerodhaOrderExecutor(bm)
        zx._instrument_cache[SYM] = LOT
        self.zx = zx
        self.dir = Path(tempfile.mkdtemp(prefix="bb_", dir=HOME))
        self.ex = SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(zx), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=self.dir / "pin.json")
        KC._ex = lambda s: ExecutionRouter(zx)
        DB.get_conn().execute("DELETE FROM trades"), DB.get_conn().commit()
        for v in SENT.values():
            if isinstance(v, list):
                v.clear()
        self.start()
        if enter:
            self.sig.confirm_entry("PE")
            assert self.m._enter("PE", "LIVE"), SENT["audit"][-5:]

    def start(self):
        """The strategy's part of the start of the app."""
        self.sig = Sig()
        self.ce, self.pe = (SM.BBTradeStateManager(s, self.sid, self.ex, self.dir / f"{s}.json") for s in ("CE", "PE"))
        self.m = TM.BBTradeManager(self.sid, "LIVE", self.ex, FUT, LOT, 1, 20.0, 20.0, 300, 5, {})
        self.m.selector = types.SimpleNamespace(select=lambda **k: (SYM, 100.0))
        self.m.attach_state_managers(self.ce, self.pe, self.sig)
        if self.pe.in_trade:
            self.sig.confirm_entry("PE")
        self.w = GM.GTTMonitor(self.ex, self.sig, self.ce, self.pe, self.sid, trade_manager=self.m, trade_mode="LIVE")
        BB_ENGINE_REGISTRY[:] = [types.SimpleNamespace(ce_state=self.ce, pe_state=self.pe, eod_squareoff=self.m.eod_squareoff)]

    def look(self, n=1):
        for _ in range(n):
            CLOCK.sleep(30)
            self.w._check_all()
        self.settle()

    def settle(self):
        for t in threading.enumerate():
            if t.name.startswith("fill-confirm"):
                t.join(10)

    def exit(self, reason="SUPERTREND_EXIT"):
        self.m._exit("PE", "LIVE", exit_reason=reason)
        self.settle()

    @property
    def gids(self): return [int(t.gtt_id) if t.gtt_id else None for t in (self.pe.active_trade, self.pe.active_trade_leg2) if t]

    def rows(self):
        """{slot: (exit price, reason, order id)} of the book; None = open."""
        return {r[0]: (r[1], r[2], r[3]) if r[4] else None for r in DB.get_conn().execute("SELECT slot, exit_price, exit_reason, exit_order_id, exit_time FROM trades ORDER BY slot")}

    def sold(self): return [(o["quantity"], o["status"]) for o in self.k.placed if o["transaction_type"] == "SELL"]
    @property
    def net(self): return self.k.net.get(SYM, 0)
    def armed(self): return [g for g, r in self.k.trig.items() if r["status"] == "active"]
    def critical(self): return [str(a[0].get("message")) for n, a, k in SENT["telegram"] if n == "notify_critical"]
    def said(self): return [n for n, a, k in SENT["telegram"] if n in ("notify_tp_exit", "notify_sl_exit", "notify_manual_exit")]

    def clean(self):
        """Nothing is left: flat, no stop order, no order at work, no open row, the strategy may trade again."""
        return (self.net == 0 and not self.armed() and not [o for o in self.k.book if o["status"] == "OPEN"] and None not in self.rows().values()
                and not self.pe.in_trade and not self.sig.on)

    def facts(self): return dict(net=self.net, rows=self.rows(), sold=self.sold(), armed=self.armed(), legs=self.gids, flags=self.sig.on, critical=self.critical(), log=SENT["audit"][-14:])


# ── start to end ───────────────────────────────────────────────────────────
def t_start_to_end():
    for sid, name in SIDS.items():
        r = Rig(sid, two=False)
        r.look()
        before = r.rows()
        r.k.go(79)
        r.look()
        check(f"TC-CLOSE-0110 {name}, one target, the stop fires: booked at the price of the stop order's own sale; the app sells nothing",
              before == {"PE": None} and r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.sold() == [] and r.clean() and r.said() == ["notify_sl_exit"], r.facts())
        r = Rig(sid, two=False)
        r.k.go(121)
        r.look()
        check(f"TC-CLOSE-0111 {name}, one target, the target fires: booked as a target", r.rows() == {"PE": (121.0, "GTT_TP", "K2")} and r.sold() == [] and r.clean(), r.facts())

        r = Rig(sid)
        r.k.go(121)
        r.look()
        half = (r.rows(), r.net, r.pe.in_trade, "PE" in r.sig.on, r.armed())
        r.exit()
        check(f"TC-CLOSE-0112 {name}, two targets, target 1 fires: only that half is booked, and the next exit sells the other half only",
              half == ({"PE_L1": (121.0, "GTT_TP", "K2"), "PE_L2": None}, LOT, True, True, [902]) and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (half, r.facts()))
        r = Rig(sid)
        r.k.go(121), r.look(), r.k.go(151), r.look()
        check(f"TC-CLOSE-0113 {name}, target 1 and then target 2: each half is booked with its own sale",
              r.rows() == {"PE_L1": (121.0, "GTT_TP", "K2"), "PE_L2": (151.0, "GTT_TP", "K3")} and r.sold() == [] and r.clean() and r.said() == ["notify_tp_exit"] * 2, r.facts())
        r = Rig(sid)
        r.k.go(121), r.look(), r.k.go(79), r.look()
        check(f"TC-CLOSE-0114 {name}, target 1, then the stop of the second half", r.rows() == {"PE_L1": (121.0, "GTT_TP", "K2"), "PE_L2": (79.0, "GTT_SL", "K3")}
              and r.sold() == [] and r.clean(), r.facts())
        r = Rig(sid)
        r.k.go(79), r.look()
        check(f"TC-CLOSE-0115 {name}, two targets, the stop fires: both stop orders sell, both halves are booked, the app sells nothing",
              r.rows() == {"PE_L1": (79.0, "GTT_SL", "K2"), "PE_L2": (79.0, "GTT_SL", "K3")} and r.sold() == [] and r.clean(), r.facts())
        r = Rig(sid, trail=True)
        r.k.go(121), r.look()
        mid = (r.gids, r.armed(), r.pe.active_trade_leg2.sl_price, r.k.trig.get(903, {}).get("condition", {}).get("trigger_values"))
        r.k.go(99), r.look()
        check(f"TC-CLOSE-0116 {name}, trailing: after target 1 the stop of the second half moves to the buying price, the old one is gone, and the new one is watched",
              mid == ([903], [903], 100.0, [100.0, 150.0]) and r.rows() == {"PE_L1": (121.0, "GTT_TP", "K2"), "PE_L2": (99.0, "GTT_SL", "K3")} and r.sold() == [] and r.clean(), (mid, r.facts()))
    r = Rig()
    r.k.go(100), r.look(5)
    check("TC-CLOSE-0117 nothing fires: nothing is booked, sold or said", r.rows() == {"PE_L1": None, "PE_L2": None} and r.sold() == [] and r.armed() == [901, 902] and r.critical() == [], r.facts())


# ── only a filled sale books ───────────────────────────────────────────────
def t_only_a_fill_books():
    r = Rig(two=False, gtt_sale="rest")
    r.k.go(79), r.look(6)
    mid = (r.rows(), r.critical(), r.sold(), r.pe.in_trade)
    r.k.fill("K2", price=78.5), r.look()
    check("TC-CLOSE-0120 the stop has fired and its sale waits at the exchange: not booked however long that takes, the user is told once; booked when it fills",
          mid[0] == {"PE": None} and len(mid[1]) == 1 and "Bobbin" in mid[1][0] and "waits" in mid[1][0] and mid[2] == [] and mid[3] and r.rows() == {"PE": (78.5, "GTT_SL", "K2")} and r.clean(), (mid, r.facts()))

    r = Rig(two=False, gtt_sale="reject")
    r.k.go(79), r.look(6)
    mid = (r.rows(), r.critical(), r.pe.in_trade, "PE" in r.sig.on)
    r.exit()
    check("TC-CLOSE-0121 the exchange has refused the stop's sale: not booked, the user is told once that no stop protects the position, and the next exit sells it",
          mid[0] == {"PE": None} and len(mid[1]) == 1 and "no stop" in mid[1][0] and mid[2:] == (True, True) and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))

    r = Rig(two=False, gtt_sale="part")
    r.k.go(79), r.look()
    r.k.end("K2")
    r.look(4)
    mid = (r.rows(), r.critical())
    r.exit()
    check("TC-CLOSE-0122 one lot of two is sold, the rest cancelled: the trade stays open, the user is told, and the next exit sells the one lot that is left",
          mid[0] == {"PE": None} and len(mid[1]) == 1 and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))

    r = Rig(two=False, unnamed=2)
    r.k.by_hand(2 * LOT, 60.0, side="BUY"), r.k.by_hand(2 * LOT, 55.0)                # an earlier trade there
    r.k.go(79), r.look(2)
    mid = (r.rows(), r.critical())
    r.look()
    check("TC-CLOSE-0123 Kite does not name the stop's sale yet: the app waits for it, and takes no other sale for it",
          mid == ({"PE": None}, []) and r.rows() == {"PE": (79.0, "GTT_SL", "K4")} and r.clean(), (mid, r.facts()))

    r = Rig(two=False, gtt_sale="rest")
    r.k.go(79)
    r.k.by_hand(2 * LOT, 60.0, side="BUY"), r.k.by_hand(2 * LOT, 61.0)                # another strategy's, filled later
    r.look(4)
    check("TC-CLOSE-0124 another strategy's sale on the same contract is filled, the stop's own still waits: nothing is booked", r.rows() == {"PE": None} and r.net == 2 * LOT, r.facts())

    r = Rig(two=False, old_shape=True)
    r.k.go(79), r.look()
    check("TC-CLOSE-0125 the older form in which Kite names the sale is read as well", r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.clean(), r.facts())

    r = Rig(two=False, unnamed=99, gtt_sale="reject")
    r.k.go(79), r.look(5)
    check("TC-CLOSE-0126 the stop has fired and Kite never names a sale; the position is still there: not booked, the user is told once", r.rows() == {"PE": None} and len(r.critical()) == 1 and r.pe.in_trade, r.facts())

    for what in ("gtts", "session", "orders"):
        r = Rig(two=False)
        r.k.go(79)
        r.k.down.add(what)
        r.look(5)
        mid = (r.rows(), r.sold(), r.pe.in_trade)
        r.k.down.clear()
        r.look()
        check(f"TC-CLOSE-0127 the broker cannot be read ({what}): nothing is booked or sold; booked right when it answers again",
              mid == ({"PE": None}, [], True) and r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.clean(), (mid, r.facts()))


# ── two targets and a stop ─────────────────────────────────────────────────
def t_both_halves():
    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.k.fill("K2")
    r.look(2)
    mid = (r.rows(), r.sold(), r.k.o("K3")["status"], r.pe.in_trade)
    r.k.fill("K3"), r.look()
    check("TC-CLOSE-0130 both stops have fired, the first half's sale is filled, the second's waits: the app sends no third sale and cancels nothing; that sale is the exit",
          mid == ({"PE_L1": (79.0, "GTT_SL", "K2"), "PE_L2": None}, [], "OPEN", True) and r.rows()["PE_L2"] == (79.0, "GTT_SL", "K3") and r.sold() == [] and r.clean(), (mid, r.facts()))

    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.k.fill("K3")
    r.look(2)
    mid = (r.rows(), r.pe.in_trade, r.gids, "PE" in r.sig.on)
    r.k.fill("K2"), r.look()
    check("TC-CLOSE-0131 the second half's sale fills first: the first half stays open and watched",
          mid == ({"PE_L1": None, "PE_L2": (79.0, "GTT_SL", "K3")}, True, [901], True) and r.rows()["PE_L1"] == (79.0, "GTT_SL", "K2") and r.sold() == [] and r.clean(), (mid, r.facts()))

    r = Rig()
    r.k.fire(901)                                                      # only the first half's has fired so far
    r.k.on_delete[902] = lambda: r.k.fire(902)                         # the other one does while the app deletes it
    r.look(2)
    check("TC-CLOSE-0132 the second half's stop fires while the app is deleting it: its sale is the exit, no second one goes out",
          r.sold() == [] and r.clean() and set(v[2] for v in r.rows().values()) == {"K2", "K3"}, r.facts())

    r = Rig(gtt_refused={2})
    r.k.go(79), r.look(2)
    check("TC-CLOSE-0133 the second half has no stop order of its own: it is sold once, when the first half's stop has filled",
          r.sold() == [(LOT, "COMPLETE")] and r.clean() and r.rows()["PE_L1"][2] == "K2", r.facts())

    r = Rig(gtt_refused={2})
    r.k.go(79)
    r.k.down.add("place_order")
    r.look(1)
    mid = (r.rows(), r.pe.in_trade, "PE" in r.sig.on, r.critical())
    r.k.down.clear()
    r.exit()
    check("TC-CLOSE-0134 that sale is refused: the half stays open in the app, the user is told, and the next exit sells it",
          mid[0]["PE_L2"] is None and mid[1:3] == (True, True) and len([m for m in mid[3] if "second half" in m]) == 1 and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))


# ── the stop order is gone from Kite's list ────────────────────────────────
def t_gone():
    r = Rig(two=False)
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(2 * LOT, 90.0)
    r.look(2)
    mid = r.rows()
    r.look()
    check("TC-CLOSE-0140 sold by hand in Kite, stop order deleted there: booked after three looks, at the price of that sale", mid == {"PE": None} and r.rows()["PE"][:2] == (90.0, "BROKER_EXIT") and r.sold() == [] and r.clean(), (mid, r.facts()))

    r = Rig(two=False)
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(2 * LOT, 90.0, side="BUY")
    BT.LEDGER.register("HA_V1", keep := (lambda: {SYM: 2 * LOT}))
    r.look(6)
    check("TC-CLOSE-0141 the stop order is gone and another strategy holds the contract too: the net position proves nothing, so nothing is booked or sold; the user is told once",
          r.rows() == {"PE": None} and r.sold() == [] and r.pe.in_trade and len(r.critical()) == 1, r.facts())
    del keep

    r = Rig(two=False)
    r.k.trig[901]["status"] = "gone"
    r.look(6)
    mid = (r.rows(), r.critical())
    r.exit()
    check("TC-CLOSE-0142 the stop order was deleted, the position is there: the user is told once that no stop protects it; the next exit sells it",
          mid[0] == {"PE": None} and len(mid[1]) == 1 and "no stop" in mid[1][0] and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))

    r = Rig(two=False)
    r.k.trig[901]["status"] = "gone"
    r.k.net[SYM] = 0                                                   # flat, and no sale in the book explains it
    r.look(4)
    mid = r.rows()
    r.look(5)
    check("TC-CLOSE-0143 the position reads flat and no sale in Kite explains it: booked only when it has read flat for two minutes",
          mid == {"PE": None} and r.rows()["PE"][1] == "BROKER_EXIT" and r.sold() == [], (mid, r.facts()))

    r = Rig(two=False)
    r.k.trig[901]["status"] = "gone"
    r.k.down.add("positions")
    r.look(6)
    check("TC-CLOSE-0144 the positions cannot be read: nothing is booked", r.rows() == {"PE": None} and r.pe.in_trade, r.facts())

    r = Rig()
    r.k.trig[902]["status"] = "gone"
    r.k.by_hand(LOT, 90.0)
    r.look(4)
    check("TC-CLOSE-0145 two halves, the second one sold by hand: only that one is booked, the first stays open with its stop",
          r.rows()["PE_L1"] is None and r.rows()["PE_L2"][:2] == (90.0, "BROKER_EXIT") and r.gids == [901] and "PE" in r.sig.on and r.sold() == [], r.facts())

    r = Rig(trail=False)
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(LOT, 90.0)
    r.look(4)
    check("TC-CLOSE-0146 two halves, the first one sold by hand: only that one is booked, the second keeps its stop",
          r.rows()["PE_L2"] is None and r.rows()["PE_L1"][:2] == (90.0, "BROKER_EXIT") and r.gids == [902] and r.armed() == [902] and r.sold() == [], r.facts())

    r = Rig()
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(2 * LOT, 90.0)
    r.look(4)
    check("TC-CLOSE-0147 both halves sold by hand, one stop order forgotten in Kite: both are booked, nothing is sold, and that stop order is deleted",
          None not in r.rows().values() and r.sold() == [] and r.clean(), r.facts())


    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.k.end("K2", "REJECTED")
    r.look(2)
    r.k.fill("K3"), r.w._check_gtt("PE", r.pe, r.pe.active_trade.gtt_id, 1)          # it fills right before the third look at the first half
    mid = r.rows()
    r.look(3)
    check("TC-CLOSE-0148 the first half's sale is refused and the second half's fills late: that sale is not taken for the first half, which stays open; the user is told",
          mid == {"PE_L1": None, "PE_L2": None} and r.rows() == {"PE_L1": None, "PE_L2": (79.0, "GTT_SL", "K3")} and r.net == LOT and r.gids == [901]
          and len([m for m in r.critical() if "no stop" in m]) == 1, (mid, r.facts()))


# ── the watcher and an exit at the same moment ─────────────────────────────
def t_same_moment():
    # an exit is running: it is just deleting the stop order when the watcher looks
    r = Rig(gtt_refused={2})
    both = []

    def watcher_looks():
        both.append(threading.Thread(target=r.w._check_all))
        both[0].start(), both[0].join(0.4)
    r.k.on_delete[901] = lambda: (r.k.fire(901), watcher_looks())
    r.exit()
    for t in both:
        t.join(10)
    r.settle()
    check("TC-CLOSE-0150 the stop fires while an exit runs, and the watcher looks in that moment: each half is sold and booked once",
          r.sold() == [(LOT, "COMPLETE")] and r.clean() and r.rows()["PE_L1"][2] == "K2", r.facts())

    r = Rig(gtt_refused={2})
    r.k.go(79)
    real, seen = r.k.place_order, []

    def slow(**kw):                                                    # the watcher sells the second half; an exit comes now
        if not seen:
            seen.append(threading.Thread(target=lambda: r.m._exit("PE", "LIVE", exit_reason="EOD_SQUARE_OFF")))
            seen[0].start(), seen[0].join(0.4)
        return real(**kw)
    r.k.place_order = slow
    r.look()
    seen[0].join(10) if seen else None
    r.settle()
    check("TC-CLOSE-0151 an exit comes while the watcher closes: it waits, and finds nothing left to sell", r.sold() == [(LOT, "COMPLETE")] and r.clean() and len(seen) == 1, r.facts())

    for how, act in (("signal", lambda r: r.exit()), ("end of day", lambda r: (r.m.eod_squareoff(), r.settle()))):
        r = Rig()
        r.k.go(121)                                                    # target 1, and the watcher has not looked yet
        act(r)
        check(f"TC-CLOSE-0152 target 1 has filled seconds before an exit ({how}): the exit books that half by its own sale and sells the other half only",
              r.rows()["PE_L1"] == (121.0, "GTT_TP", "K2") and r.sold() == [(LOT, "COMPLETE")] and r.clean(), r.facts())
        r = Rig(gtt_sale="rest")
        r.k.go(79)
        r.k.fill("K2")
        act(r)
        check(f"TC-CLOSE-0153 both stops have fired, one sale waits, and an exit comes ({how}): that sale is taken back before the app sells the same half",
              r.k.cancelled == ["K3"] and r.sold() == [(LOT, "COMPLETE")] and r.clean() and r.rows()["PE_L1"] == (79.0, "GTT_SL", "K2"), (r.k.cancelled, r.facts()))
        r = Rig(two=False, gtt_sale="rest", no_cancel=True)
        r.k.go(79)
        act(r)
        mid = (r.sold(), r.rows(), r.critical(), r.pe.in_trade)
        r.k.fill("K2"), r.look()
        check(f"TC-CLOSE-0154 that sale cannot be taken back ({how}): no second one goes out, the trade stays open, the user is told; booked when it fills",
              mid[0] == [] and mid[1] == {"PE": None} and len(mid[2]) == 1 and mid[3] and r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.clean(), (mid, r.facts()))
        r = Rig(two=False, unnamed=2)
        r.k.go(79)
        act(r)
        check(f"TC-CLOSE-0155 the stop has just fired and Kite does not name its sale yet ({how}): the exit waits a moment and finds it", r.sold() == [] and r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.clean(), r.facts())
    r = Rig(two=False, unnamed=2, gtt_sale="rest")
    r.k.go(79)
    r.exit()
    check("TC-CLOSE-0159 Kite names the stop's sale a moment later, and it still waits: it is taken back, and the exit sells", r.k.cancelled == ["K2"] and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (r.k.cancelled, r.facts()))
    r = Rig(two=False, unnamed=99)
    r.k.go(79)
    r.exit()
    check("TC-CLOSE-0156 Kite does not name it at all, but one filled sale that must be it is in the order book, and the position is gone: nothing is sold, booked by that sale", r.sold() == [] and r.rows() == {"PE": (79.0, "GTT_SL", "K2")} and r.clean(), r.facts())
    r = Rig(two=False, unnamed=99)
    r.k.go(79)
    r.k.book.pop(), r.k.net.update({SYM: 2 * LOT})                     # fired, and no order came of it
    r.exit()
    check("TC-CLOSE-0157 the stop has fired and no order came of it: the exit sells", r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), r.facts())
    r = Rig(two=False, gtt_sale="part")
    r.k.go(79)
    r.k.px[SYM] = 70.0
    LTPStore.update(SYM, 70.0)
    r.exit()
    check("TC-CLOSE-0158 half of the stop's sale is filled at 79 when an exit comes: the rest is sold at 70, and the trade is booked at the average",
          r.k.cancelled == ["K2"] and r.sold() == [(LOT, "COMPLETE")] and r.clean() and r.rows()["PE"][0] == 74.5, r.facts())


# ── KILL ───────────────────────────────────────────────────────────────────
def t_kill():
    def kill(r):
        KC.before(r.sid)
        r.m.eod_squareoff()
        for _ in range(4):
            CLOCK.sleep(2), KC.push(r.sid)
        r.settle()
        out = KC.left(r.sid)
        KC.ended(r.sid)
        return out
    for sid, name in SIDS.items():
        r = Rig(sid, app_sale="rest")
        done, real = threading.Event(), TM._poll_for_fill              # nobody books it meanwhile (the clock here is a fake one)
        TM._poll_for_fill = lambda **kw: (done.wait(10), 121.0)[1]
        r.k.go(121), r.look()
        KC.before(sid)
        r.m.eod_squareoff()
        for _ in range(3):
            CLOCK.sleep(2), KC.push(sid)
        own = [o for o in r.k.placed if o["transaction_type"] == "SELL"]
        text = KC.open_text(sid)
        KC.ended(sid)
        check(f"TC-CLOSE-0160 {name}: target 1 is booked, then KILL; its closing order for the second half waits: KILL does not cancel it, and still names that half",
              len(own) == 1 and own[0]["quantity"] == LOT and own[0]["status"] == "OPEN" and own[0]["order_id"] not in r.k.cancelled and text == f"BUY {LOT} {SYM}", (text, r.k.cancelled, r.facts()))
        done.set(), r.settle()
        TM._poll_for_fill = real

        r = Rig(sid)
        r.k.go(121), r.look()
        out = kill(r)
        check(f"TC-CLOSE-0161 {name}: target 1 is booked, then KILL: the second half is sold once, nothing is left", r.sold() == [(LOT, "COMPLETE")] and r.clean() and out == {"left": [], "known": True}, (out, r.facts()))
        r = Rig(sid)
        r.k.go(121)
        out = kill(r)
        check(f"TC-CLOSE-0162 {name}: target 1 has filled and nobody has seen it yet, then KILL: the same", r.sold() == [(LOT, "COMPLETE")] and r.clean() and out == {"left": [], "known": True}, (out, r.facts()))

    r = Rig(gtt_sale="rest")
    r.k.go(79)
    KC._adopt_stops("BB_V1", KC._ex("BB_V1"))                          # KILL has seen both sales, and then the watcher books the first one
    ON.kill_begins("BB_V1", True)
    r.k.fill("K2")
    r.look()
    asked = {}
    CLOCK.sleep(10)
    KC._order_waits("BB_V1", asked)
    check("TC-CLOSE-0163 KILL has counted both stop sales, then the watcher books the first half: the second half's waiting sale is not cancelled as one too many",
          r.k.cancelled == [] and r.rows()["PE_L1"] is not None and KC.open_text("BB_V1") == f"BUY {LOT} {SYM}", (KC.open_text("BB_V1"), r.k.cancelled, r.facts()))
    why = ON.close_refused(n) if (n := next((x for x in ON.today("BB_V1") if not x.opens and x.oid == "K3"), None)) else "no note"
    n2 = ON.Note("BB_V1", False, "SELL", SYM, LOT)
    n2.thread = -1
    check("TC-CLOSE-0164 and a further closing order beside that sale is refused, as before", why is None and "another closing order" in str(ON.close_refused(n2)), (why, ON.close_refused(n2)))
    ON.kill_ends("BB_V1")


# ── the trailing stop ──────────────────────────────────────────────────────
def t_trailing():
    r = Rig(trail=True)
    r.k.on_delete[902] = lambda: (r.k.px.update({SYM: 79.0}), r.k.fire(902))
    r.k.go(121), r.look()
    mid = (r.gids, r.armed(), r.rows())
    r.look()
    check("TC-CLOSE-0165 the old stop fires while it is being replaced: its sale is the exit, and the new stop order is taken back",
          mid[1] == [] and 903 in r.k.deleted and r.sold() == [] and r.clean() and r.rows()["PE_L2"] == (79.0, "GTT_SL", "K3"), (mid, r.facts()))

    r = Rig(trail=True, no_delete={902})
    r.k.go(121), r.look()
    check("TC-CLOSE-0166 the old stop cannot be deleted: the new one is taken back, the old one stays and is watched: one stop order, not two",
          r.gids == [902] and r.armed() == [902] and r.critical() == [], r.facts())
    r.k.go(79), r.look()
    check("TC-CLOSE-0166b and it closes the half", r.rows()["PE_L2"] == (79.0, "GTT_SL", "K3") and r.clean(), r.facts())

    r = Rig(trail=True, no_delete={902, 903})
    r.k.go(121), r.look()
    mid = (r.gids, r.armed(), r.critical())
    r.k.no_delete.clear()
    r.look(2)
    check("TC-CLOSE-0167 neither can be deleted: the user is told that there are two, the new one is watched, and the app deletes the old one as soon as Kite lets it",
          mid[0] == [903] and mid[1] == [902, 903] and len(mid[2]) >= 1 and "two stop orders" in mid[2][0] and r.armed() == [903] and r.gids == [903], (mid, r.facts()))

    r = Rig(trail=True)
    r.k.down.add("place_gtt")
    r.k.go(121), r.look()
    check("TC-CLOSE-0168 the new stop is refused: the old one stays", r.gids == [902] and r.armed() == [902] and r.rows()["PE_L1"] is not None, r.facts())


# ── after a restart; the loss limit ────────────────────────────────────────
def t_restart():
    r = Rig()
    r.k.go(121)
    r.start()                                                          # target 1 has filled while the app was off
    mid = (r.rows(), r.gids)
    r.k.go(151), r.look()
    check("TC-CLOSE-0170 target 1 has filled while the app was off: that half is booked at its own price at the start, the other one is watched from the state file",
          mid == ({"PE_L1": (121.0, "GTT_TP", mid[0]["PE_L1"][2]), "PE_L2": None}, [902]) and r.rows()["PE_L2"] == (151.0, "GTT_TP", "K3") and r.sold() == [] and r.clean(), (mid, r.facts()))
    r = Rig()
    r.k.go(121), r.look(), r.start()
    mid = (r.rows()["PE_L2"], r.gids, "PE" in r.sig.on)
    r.exit()
    check("TC-CLOSE-0171 a restart after target 1 is booked: the second half comes back with its stop, and an exit sells that half only",
          mid == (None, [902], True) and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))
    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.start()
    r.look(), r.k.fill("K2"), r.k.fill("K3"), r.look()
    check("TC-CLOSE-0172 a restart while both stop sales wait: booked when they fill", r.sold() == [] and r.clean() and r.rows() == {"PE_L1": (79.0, "GTT_SL", "K2"), "PE_L2": (79.0, "GTT_SL", "K3")}, r.facts())
    r = Rig()
    r.k.go(121), r.look()
    real, GM.mtm_breach_bb = GM.mtm_breach_bb, lambda **k: "MTM_MAX_LOSS"
    try:
        r.look()
    finally:
        GM.mtm_breach_bb = real
    check("TC-CLOSE-0173 the loss limit is hit after target 1: the watcher closes the second half, once", r.sold() == [(LOT, "COMPLETE")] and r.clean(), r.facts())


def t_restart_which_half():
    for how in ("still waits", "was cancelled", "was refused"):
        r = Rig(gtt_sale="rest")
        r.k.go(79)
        r.k.fill("K3")
        if how != "still waits":
            r.k.end("K2", "CANCELLED" if "cancel" in how else "REJECTED")
        r.start()
        mid = (r.rows(), r.gids, "PE" in r.sig.on)
        r.look(3), r.m.eod_squareoff(), r.settle(), r.look(3)
        check(f"TC-CLOSE-0340 both stops have fired, the second half's sale is filled and the first half's {how}, then a restart: the second half is booked, the first one is sold at the end of the day",
              mid[0]["PE_L1"] is None and mid[0]["PE_L2"][:2] == (79.0, "GTT_SL") and mid[1:] == ([901], True) and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))
    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.k.fill("K3")
    r.k.down.add("gtts")
    r.start()
    mid = (r.rows(), r.gids)
    r.k.down.clear(), r.look()
    check("TC-CLOSE-0341 the same, and Kite's stop orders cannot be read at the start: both halves stay open, and the watcher books the right one",
          mid == ({"PE_L1": None, "PE_L2": None}, [901, 902]) and r.gids == [901] and r.rows()["PE_L2"][:2] == (79.0, "GTT_SL"), (mid, r.facts()))
    r = Rig()
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(LOT, 90.0)
    r.start()
    mid = (r.rows(), r.gids)
    r.look(4)
    check("TC-CLOSE-0342 the first half was sold by hand while the app was off, its stop order deleted: both stay open at the start, then the watcher books that half at the price of that sale",
          mid == ({"PE_L1": None, "PE_L2": None}, [901, 902]) and r.rows()["PE_L1"][:2] == (90.0, "BROKER_EXIT") and r.gids == [902] and r.sold() == [], (mid, r.facts()))
    r = Rig()
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(LOT, 90.0)
    r.start(), r.exit()
    check("TC-CLOSE-0343 the same, and an exit comes before the watcher has settled it: only what is left at the broker is sold", r.sold() == [(LOT, "COMPLETE")] and r.clean(), r.facts())
    r = Rig()
    r.k.go(121), r.start()
    KC.before(r.sid), r.m.eod_squareoff()
    for _ in range(4):
        CLOCK.sleep(2), KC.push(r.sid)
    r.settle()
    out = KC.left(r.sid)
    KC.ended(r.sid)
    check("TC-CLOSE-0344 target 1 filled while the app was off, then KILL: the second half is sold once, nothing is left", r.sold() == [(LOT, "COMPLETE")] and r.clean() and out == {"left": [], "known": True}, (out, r.facts()))


def t_exit_is_owed():
    import app.jobs.bb_live_eod as J
    import app.utils.market_hours as MH
    MH.is_trading_day = lambda *a, **k: True

    def flaky(r, how):
        real, n = r.k.cancel_order, [0]

        def cancel(variety=None, order_id=None, **k):
            n[0] += 1
            if how == "fails once":
                if n[0] == 1:
                    raise RuntimeError("503")
                return real(variety, order_id)
            if how == "fails for a minute":
                if n[0] <= 9:
                    raise RuntimeError("503")
                return real(variety, order_id)
            CLOCK.after(5, lambda: r.k.o(order_id)["status"] == "OPEN" and r.k.end(order_id))      # Kite needs five seconds
        r.k.cancel_order = cancel
    for sid, name in SIDS.items():
        for how in ("fails once", "fails for a minute", "is slow"):
            r = Rig(sid, two=False, gtt_sale="rest")
            r.k.go(79)
            flaky(r, how)
            J.bb_live_eod_job(), r.settle()
            mid = (r.sold(), r.rows(), r.critical())
            r.look(4)
            check(f"TC-CLOSE-0345 {name}, end of day, the stop's sale waits and taking it back {how}: the exit is repeated, the position is sold once and booked",
                  (how == "fails once" or (mid[0] == [] and len(mid[2]) == 1 and "every half minute" in mid[2][0])) and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean()
                  and r.rows()["PE"][1] == "EOD_SQUARE_OFF", (mid, r.facts()))
    r = Rig(two=False, gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    r.exit()
    r.start(), r.k.__dict__.update(no_cancel=False), r.look()
    check("TC-CLOSE-0346 the exit is held back, and the app restarts: it still knows, and sells", r.sold() == [(2 * LOT, "COMPLETE")] and r.clean() and r.rows()["PE"][1] == "SUPERTREND_EXIT", r.facts())

    r = Rig(two=False, gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    r.m.eod_squareoff(), r.look(20)
    mid = r.critical()
    BT.session_open = lambda: False
    try:
        r.look(5)
        n = len(r.k.cancelled)
        r.look(5)
        late = (r.critical(), len(r.k.cancelled) == n, getattr(r.pe.active_trade, "owed", None))
    finally:
        BT.session_open = lambda: True
    r.k.no_cancel = False
    r.look(3)
    check("TC-CLOSE-0347 it cannot be taken back until the market closes: one alert when the exit is held back, one when the market has closed, then the app stops trying; nothing sold twice, nothing booked",
          len(mid) == 1 and len(late[0]) == 2 and "market has closed" in late[0][1] and late[1:] == (True, "") and r.sold() == [] and r.rows() == {"PE": None} and r.pe.in_trade, (mid, late, r.facts()))
    r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0347b and a later exit still sells it", r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), r.facts())

    r = Rig(two=False, gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    r.exit()
    CLOCK.t += 86400
    r.k.no_cancel = False
    r.look()
    check("TC-CLOSE-0348 the app was off when the market closed: the exit of yesterday is not repeated today, the user is told", r.sold() == [] and r.pe.in_trade and "market has closed" in r.critical()[-1], r.facts())

    r = Rig(two=False, gtt_sale="rest")
    r.k.go(79)
    CLOCK.t += 86400
    r.k.book.clear()                                                   # Kite's list of orders lives one day
    r.m.eod_squareoff(), r.settle()
    mid = r.sold()
    r.look(4)
    check("TC-CLOSE-0349 the stop fired yesterday and its sale has lapsed: today's exit waits until three looks have not found that order, then sells",
          mid == [] and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))

    r = Rig(gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    r.exit()
    r.k.fill("K2"), r.k.fill("K3"), r.look()
    n = len(r.k.placed)
    r.k.no_cancel, r.k.gtt_sale = False, "fill"
    r.sig.confirm_entry("PE")
    r.k.go(100)
    r.m._enter("PE", "LIVE")
    r.look(3)
    check("TC-CLOSE-0350 the stop sales fill after all: booked by them, and the exit does not touch the next trade", len(r.k.placed) == n + 1 and r.net == 2 * LOT and r.pe.in_trade and None in r.rows().values(), r.facts())

    r = Rig(gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    r.k.fill("K2")
    r.exit()
    mid = (r.gids, r.sold())
    r.k.down.add("gtts")
    r.look(2)
    told = len(r.critical())
    r.k.down.clear()
    r.k.no_cancel = False
    r.look()
    check("TC-CLOSE-0351 two halves, one sale filled, the other cannot be taken back, then Kite's stop orders cannot be read for a minute: no second sale, no further alert; sold once when it answers",
          mid == ([902], []) and told == 1 and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (mid, told, r.facts()))

    r = Rig(two=False, gtt_sale="rest", no_cancel=True)
    r.k.go(79)
    real, GM.mtm_breach_bb = GM.mtm_breach_bb, lambda **k: "MTM_MAX_LOSS"      # it says so once a day
    try:
        r.look()
    finally:
        GM.mtm_breach_bb = real
    r.k.no_cancel = False
    r.look()
    check("TC-CLOSE-0352 the loss limit is hit while the stop's sale waits and cannot be taken back: repeated, sold once", r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), r.facts())


def t_both_gone_and_unreadable():
    for how in ("REJECTED", "CANCELLED"):
        r = Rig(gtt_sale="rest")
        r.k.go(79), r.look(3)
        r.k.end("K2", how), r.k.end("K3", how)
        r.k.by_hand(2 * LOT, 75.0), r.look(4)
        check(f"TC-CLOSE-0353 both stop sales have ended as {how}, the user sells all of it in Kite: both halves are booked at that price, the strategy may trade again",
              [v and v[0] for v in r.rows().values()] == [75.0, 75.0] and r.sold() == [] and r.clean(), r.facts())
    r = Rig(gtt_sale="rest")
    r.k.go(79)
    r.k.end("K2", "REJECTED")
    r.look(3)
    r.k.by_hand(2 * LOT, 75.0), r.look(3)
    check("TC-CLOSE-0354 the first half's sale is refused, the second half's waits, the user sells all of it in Kite: the waiting sale is taken back, both are booked",
          r.k.o("K3")["status"] == "CANCELLED" and r.sold() == [] and r.clean(), r.facts())
    for flat in (True, False):
        r = Rig(two=False, unnamed=99, gtt_sale="fill" if flat else "rest")
        r.k.go(79)
        r.k.down.add("orders")
        try:
            r.exit()
        except RuntimeError as e:
            check("TC-CLOSE-0355 the exit does not raise", False, repr(e))
        mid = (r.sold(), r.rows(), len(r.critical()))
        r.k.down.clear()
        r.k.lag[901] = 0
        r.look()
        check(f"TC-CLOSE-0355 an exit when Kite does not name the stop's sale and its orders cannot be read (sale {'filled' if flat else 'waiting'}): nothing sold, the user is told; settled when Kite answers",
              mid == ([], {"PE": None}, 1) and r.sold() == ([] if flat else [(2 * LOT, "COMPLETE")]) and r.clean(), (mid, r.facts()))
    r = Rig(trail=True)
    r.k.on_delete[902] = lambda: (r.k.px.update({SYM: 151.0}), r.k.fire(902, 1), r.k.trig[902].update(status="gone"))
    r.k.go(121), r.look(5)
    mid = (r.net, r.armed())
    r.k.go(151), r.look(2)
    check("TC-CLOSE-0356 target 2 fires while the stop is being replaced, and Kite lists that stop order no more: the new one is taken back, the half is booked by that sale, nothing goes short",
          mid == (0, []) and r.net == 0 and r.sold() == [] and r.clean() and r.rows()["PE_L2"][0] == 151.0, (mid, r.facts()))
    r = Rig(trail=True)
    r.k.on_delete[902] = lambda: r.k.trig[902].update(status="gone")
    r.k.go(121), r.look()
    check("TC-CLOSE-0357 the old stop order is simply gone after the delete: the new one stays and is watched", r.gids == [903] and r.armed() == [903] and r.critical() == [], r.facts())
    r = Rig(trail=True)
    r.k.on_delete[902] = lambda: r.k.go(151)
    r.k.go(121), r.look()
    check("TC-CLOSE-0358 the price jumps to target 2 in the moment in which both stop orders exist: both sell, and the user is told at once to look for a short position",
          r.net == -LOT and len(r.critical()) == 1 and "both stop orders" in r.critical()[0] and "buy 30 back" in r.critical()[0], r.facts())


def t_trailing_other_sales():
    """The stop of the second half moves, and Kite's book holds another sale of the same size: not every such sale is the old stop's own."""
    keep = BT.DB_FALLBACK, BT._DB_TTL_S, BT.LEDGER._clock
    BT.DB_FALLBACK, BT._DB_TTL_S, BT.LEDGER._clock = True, -1, CLOCK.time           # as in the app: the trade book is asked, and a reservation runs out
    try:
        for how in ("deleted", "gone"):                 # what Kite's list says of a deleted stop order, or that it drops it
            for first in SIDS:
                a = Rig("BB_V1", trail=True, enter=False)
                both = {}
                for sid in SIDS:
                    x = object.__new__(Rig)
                    x.sid, x.two, x.k, x.dir = sid, True, a.k, Path(tempfile.mkdtemp(prefix="bb_", dir=HOME))
                    x.ex = SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(a.zx), resolve=lambda: "ZERODHA", is_open=lambda: 0, pin_path=x.dir / "pin.json")
                    x.start()
                    assert x.m._enter("PE", "LIVE"), SENT["audit"][-5:]
                    x.sig.confirm_entry("PE")
                    both[sid] = x
                if how == "gone":
                    a.k.on_delete.update({g: lambda g=g: a.k.trig[g].update(status="gone") for g in (902, 904)})
                order = [both.pop(first), *both.values()]
                CLOCK.sleep(400)
                a.k.go(123)
                order[0].look(), order[1].look()
                mid = (a.net, len(a.armed()), [x.gids for x in order], [x.pe.active_trade_leg2.sl_price for x in order])
                a.k.go(79)
                order[0].look(3), order[1].look(3)
                ends = [(o["src"][:3], o["average_price"]) for o in a.k.book if o["transaction_type"] == "SELL"]
                check(f"TC-CLOSE-040{0 if how == 'deleted' else 1} Bobbin and Baobab hold the same contract, two targets, trailing, target 1 of both fills, {SIDS[first]} looks first, Kite's list says of a deleted stop order: {how}. "
                      f"Each second half gets its stop at the buying price, and that stop sells it",
                      mid == (2 * LOT, 2, [[905], [906]], [100.0, 100.0]) and ends == [("GTT", 123.0)] * 2 + [("GTT", 79.0)] * 2 and a.net == 0 and not a.armed()
                      and not [x for x in order if x.pe.in_trade or x.sig.on] and a.critical() == [], (mid, ends, a.net, a.armed(), a.critical(), SENT["audit"][-14:]))
    finally:
        BT.DB_FALLBACK, BT._DB_TTL_S, BT.LEDGER._clock = keep

    r = Rig(trail=True)
    r.k.by_hand(LOT, 101.0, side="BUY"), r.k.by_hand(LOT, 102.0)
    r.k.go(121), r.look()
    mid = (r.gids, r.armed())
    r.k.go(99), r.look()
    check("TC-CLOSE-0402 the user has bought and sold 30 of his own on the contract: the position is whole, so the stop moves to the buying price and sells there",
          mid == ([903], [903]) and r.rows()["PE_L2"][:2] == (99.0, "GTT_SL") and r.clean() and r.critical() == [], (mid, r.facts()))
    r = Rig(trail=True)
    r.k.by_hand(LOT, 102.0)
    r.k.go(121), r.look(5)
    mid = (r.net, r.armed())
    r.k.go(99), r.k.go(151), r.look(2)
    check("TC-CLOSE-0403 the user has sold 30 of the trade by hand, then target 1 fills: nothing is left to protect, so no stop order stays, and nothing goes short",
          mid == (0, []) and r.sold() == [] and r.clean(), (mid, r.facts()))
    for n, how in enumerate(("filled and named, the position late", "filled, not named", "waiting, not named")):
        r = Rig(trail=True)

        def fires(r=r, n=n):
            r.k.px[SYM], r.k.gtt_sale, r.k.unnamed = 151.0, "rest" if n == 2 else "fill", 99 if n else 0
            r.k.fire(902, 1)
            r.k.trig[902]["status"] = "deleted"
            if n == 0:
                r.k.net[SYM] += LOT
                CLOCK.after(3, lambda: r.k.net.update({SYM: r.k.net[SYM] - LOT}))
        r.k.on_delete[902] = fires
        r.k.go(121), r.look()
        mid = r.armed()
        CLOCK.sleep(5)
        [r.k.fill(o["order_id"]) for o in r.k.book if o["status"] == "OPEN"]
        r.k.go(99), r.k.go(151), r.look(5)
        check(f"TC-CLOSE-0404 target 2 fires while the stop is being replaced, and Kite says 'deleted' of it all the same (its sale: {how}): the new stop order is taken back, nothing goes short",
              mid == [] and r.net == 0 and r.sold() == [] and not r.armed(), (mid, r.facts()))
    r = Rig(trail=True)
    r.k.by_hand(LOT, 101.0, side="BUY"), r.k.by_hand(LOT, 102.0)
    r.k.on_delete[902] = lambda: r.k.trig[902].update(status="gone")
    r.k.go(121), r.look(5)
    check("TC-CLOSE-0405 as 0402, but Kite lists the old stop order no more: whether it fired cannot be told, so the new one is taken back as before, the half stays open and the user is told",
          r.armed() == [] and r.net == LOT and r.pe.in_trade and len(r.critical()) == 1 and "no stop order protects" in r.critical()[0], r.facts())

    r = Rig(trail=True)
    r.k.net[SYM] += LOT
    BT.LEDGER.register("HA_V1", lambda: {SYM: LOT})
    r.k.on_delete[902] = lambda: r.k.trig[902].update(status="gone")
    r.k.go(121), r.k.by_hand(LOT, 121.0), r.look()
    check("TC-CLOSE-0406 another strategy is known to hold the contract too, and a sale of 30 is there that nobody names: it is not taken for the old stop's, the new stop stays (as before)",
          r.gids == [903] and r.armed() == [903] and r.critical() == [], r.facts())


def t_never_named():
    """Kite shows the stop order as fired and never says which order is its sale."""
    never = 10 ** 6
    for sid, name in SIDS.items():
        r = Rig(sid, two=False, gtt_sale="rest", unnamed=never)
        r.k.go(79), r.look(4)
        mid = (r.critical(), r.rows(), r.sold())
        r.m.eod_squareoff(), r.settle()
        check(f"TC-CLOSE-0390 {name}, the stop's sale waits and Kite never names it: the user is told that it waits (not that it failed); at the end of the day that one sale is taken back, the position is sold once and booked",
              len(mid[0]) == 1 and "still waits" in mid[0][0] and mid[1:] == ({"PE": None}, []) and r.k.cancelled == ["K2"] and r.sold() == [(2 * LOT, "COMPLETE")]
              and r.rows()["PE"][1] == "EOD_SQUARE_OFF" and r.clean(), (mid, r.k.cancelled, r.facts()))
    r = Rig(gtt_sale="rest", unnamed=never)
    r.k.go(79), r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0391 the same with two halves, both sales wait: both are taken back, 60 are sold once", sorted(r.k.cancelled) == ["K2", "K3"] and r.net == 0 and sum(q for q, _ in r.sold()) == 2 * LOT and r.clean(), (r.k.cancelled, r.facts()))
    r = Rig(gtt_sale="rest", unnamed=1)
    r.k.fire(902), r.k.fire(901), r.k.lag.update({901: never, 902: 0})           # K2 belongs to the second half, and Kite says so
    r.k.px[SYM] = 79.0
    r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0391b only the first half's sale is not named: the second half's is not taken for it", sorted(r.k.cancelled) == ["K2", "K3"] and r.net == 0 and r.clean(), (r.k.cancelled, r.facts()))
    r = Rig(gtt_sale="rest", unnamed=never)
    r.k.go(79)
    r.k.fill("K2"), r.m.eod_squareoff(), r.settle(), r.look(3)
    check("TC-CLOSE-0392 two halves, never named, one sale is filled and the other waits: one is booked by its sale, the other is sold once",
          r.sold() == [(LOT, "COMPLETE")] and r.clean() and sorted(v[1] for v in r.rows().values()) == ["EOD_SQUARE_OFF", "GTT_SL"], r.facts())
    r = Rig(two=False, gtt_sale="part", unnamed=never)
    r.k.go(79), r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0393 never named, half of it filled: the rest is taken back, and only what is left is sold", r.k.cancelled == ["K2"] and r.sold() == [(LOT, "COMPLETE")] and r.clean(), (r.k.cancelled, r.facts()))
    r = Rig(two=False, gtt_sale="rest", unnamed=never, no_cancel=True)
    r.k.go(79), r.m.eod_squareoff(), r.look(2)
    mid = (r.sold(), len(r.critical()))
    r.k.no_cancel = False
    r.look()
    check("TC-CLOSE-0394 never named, and Kite refuses to take it back for a minute: nothing else is sold beside it; sold once when Kite lets it", mid == ([], 1) and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))

    for why in ("another strategy holds the contract too", "a second sale like it waits there"):
        r = Rig(two=False, gtt_sale="rest", unnamed=never)
        r.k.go(79)
        keep = lambda: {SYM: 2 * LOT}
        if "strategy" in why:
            r.k.net[SYM] += 2 * LOT
            BT.LEDGER.register("HA_V1", keep)
        else:
            r.k.new("SELL", 2 * LOT, 90.0, "HAND")
        r.m.eod_squareoff(), r.look(3)
        mid = (r.k.cancelled, r.sold(), r.rows(), r.critical())
        for o in r.k.book:                                                 # the user does what the alert says
            if o["status"] == "OPEN":
                r.k.end(o["order_id"])
        r.look()
        check(f"TC-CLOSE-0395 never named, and {why}: the app cannot tell which order it is, takes none back and sells nothing, and says so; the user cancels the sale in Kite, and the app sells at its next look",
              mid[:3] == ([], [], {"PE": None}) and len([m for m in mid[3] if "Cancel" in m and "tries to take that sale back" not in m]) == 1 and r.sold() == [(2 * LOT, "COMPLETE")]
              and r.rows()["PE"] and r.net == (2 * LOT if "strategy" in why else 0), (mid, r.facts()))

    r = Rig(two=False, gtt_sale="reject", unnamed=never)
    CLOCK.sleep(60)
    r.k.by_hand(2 * LOT, 100.0, side="BUY"), r.k.by_hand(2 * LOT, 101.0)        # the user's own trade in the same contract
    r.k.go(79), r.m.eod_squareoff(), r.settle()
    mid = r.sold()
    r.look()
    check("TC-CLOSE-0396 never named, its sale was refused, and the user has traded the same quantity by hand: the position is still whole at the next look, so that filled sale is not the stop's; the app sells",
          mid == [] and r.sold() == [(2 * LOT, "COMPLETE")] and r.clean(), (mid, r.facts()))


def t_all_by_hand_beside_a_waiting_sale():
    for two in (True, False):
        r = Rig(two=two, gtt_sale="rest")
        r.k.go(79)
        if two:
            r.k.end("K3", "REJECTED")
        r.look(3)
        r.k.by_hand(2 * LOT, 75.0), r.look(3)
        check(f"TC-CLOSE-0397 {'the first half waits, the second half was refused' if two else 'one target, the sale waits'}, the user sells all of it in Kite: the waiting sale is taken back, all is booked at that price, nothing can go short",
              r.k.o("K2")["status"] == "CANCELLED" and r.sold() == [] and r.clean() and {v[0] for v in r.rows().values()} == {75.0}, r.facts())
    r = Rig(two=False, gtt_sale="rest")
    r.k.go(79), r.look(3)
    real, r.k.positions = r.k.positions, lambda: {"net": [], "day": []}         # Kite answers, and the list is empty
    r.look()
    r.k.positions = real
    r.look(2)
    check("TC-CLOSE-0397b one empty positions answer while the sale waits: nothing is taken back or booked", r.k.cancelled == [] and r.rows() == {"PE": None} and r.net == 2 * LOT, r.facts())


def t_one_odd_positions_answer():
    def odd(r, n):
        real, left = r.k.positions, [n]

        def positions():
            out = real()
            if left[0]:
                left[0] -= 1
                out["net"][0]["quantity"] = LOT
            return out
        r.k.positions = positions
    r = Rig()
    odd(r, 1)
    r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0398 one positions answer shows 30 of 60 at an exit: it is asked again, and all 60 are sold", r.sold() == [(2 * LOT, "COMPLETE")] and r.clean() and r.critical() == [], r.facts())
    r = Rig()
    odd(r, 99)
    r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0398b Kite goes on showing 30 of 60: only 30 are sold, and the user is told both numbers", r.sold() == [(LOT, "COMPLETE")] and len(r.critical()) == 1 and "30 of the 60" in r.critical()[0], r.facts())
    r = Rig()
    r.k.trig[901]["status"] = "gone"
    r.k.by_hand(LOT, 90.0)
    real, n = r.k.positions, [0]

    def once():
        n[0] += 1
        if n[0] > 1:
            raise RuntimeError("positions: 504")
        return real()
    r.k.positions = once
    r.m.eod_squareoff(), r.settle()
    check("TC-CLOSE-0398c half of it is sold by hand, Kite says so once and then does not answer: only 30 are sold, never 60", r.sold() == [(LOT, "COMPLETE")] and r.net == 0, r.facts())


def t_exit_leaves_a_stop_order():
    for flat in (False, True):
        r = Rig(two=False, no_delete={901})
        if flat:
            r.k.by_hand(2 * LOT, 90.0)
        r.exit()
        mid = (r.net, r.armed(), len(r.critical()))
        r.k.no_delete.clear()
        r.look(2)
        check(f"TC-CLOSE-0399 an exit ({'all of it was sold by hand' if flat else 'the app sells'}), and Kite does not let the app delete the stop order: the user is told, and the app deletes it as soon as Kite lets it",
              mid == (0, [901], 1) and r.clean(), (mid, r.facts()))
    r = Rig(two=False, no_delete={901})
    r.k.down.add("place_order")
    r.exit()
    r.k.no_delete.clear()
    r.look(3)
    check("TC-CLOSE-0399b the same, and the exit's sale is refused: that stop order still protects the open position and stays", r.armed() == [901] and r.gids == [901] and r.rows() == {"PE": None}, r.facts())


# ── NO_ANSWER_20261228 ── (DEF-369) Kite does not say whether it took the sale ──────────────
def t_no_answer():
    try:
        from app.execution import no_answer as NA
    except ImportError:                                                # the code before the fix
        NA = types.SimpleNamespace(_reset_for_tests=lambda: None)
    NA._clock, NA._sleep, NA._start_bg, NA._start_page, NA._start_after = CLOCK.time, CLOCK.sleep, (lambda fn, name: None), (lambda fn: fn()), (lambda s, fn, name: CLOCK.after(s, fn))

    class NetworkException(Exception):
        code = 503

    def silent(k, arrives):
        """The next sale gets no answer; it is in Kite's list after `arrives` seconds (None: never)."""
        real = k.place_order

        def do(**kw):
            k.place_order = real
            tries.append(CLOCK.t)
            if arrives is not None:
                CLOCK.after(arrives, lambda: real(**kw))
            raise NetworkException("Gateway timed out")
        k.place_order = do
    for i, sid in enumerate(SIDS):
        out = []
        for arrives in (20, None):
            NA._reset_for_tests()
            tries, r = [], Rig(sid)
            silent(r.k, arrives)
            r.exit()
            took = CLOCK.t - tries[0]
            mid = (r.net, r.pe.in_trade, took < 14)                    # (the exit may run in the thread that brings the prices)
            for _ in range(20):
                CLOCK.sleep(5)
            r.settle()
            out.append((mid, r.clean(), len(r.sold())))
        check(f"TC-NOANS-{64 + i:04d} {SIDS[sid]}: Kite gives no answer to the sale of an exit signal, whose stop order is cancelled by then → the app asks again every half minute by itself: it takes the sale that shows up, or "
              "sends a new one after a minute (before, the position stayed open without a stop until the next signal or the evening)", out == [((2 * LOT, True, True), True, 1)] * 2, (out, r.facts()))
    NA._reset_for_tests()
    tries, r = [], Rig()
    silent(r.k, None)
    r.exit()
    r.k.by_hand(2 * LOT, 90.0)
    r.exit()
    CLOCK.sleep(70)
    r.sig.confirm_entry("PE")
    r.m._enter("PE", "LIVE")
    r.m._exit_later("PE", "SUPERTREND_EXIT", {"the trade before"})
    n = len(r.sold())
    for _ in range(20):
        CLOCK.sleep(5)
    r.settle()
    check("TC-NOANS-0066 … the position was closed by hand meanwhile and a new trade is open: that one is left alone", r.net == 2 * LOT and r.pe.in_trade and len(r.sold()) == n == 0, (n, r.facts()))

    NA._reset_for_tests()
    tries, r = [], Rig()
    silent(r.k, None)
    r.m.executor.cancel_gtt_verified = lambda gid: False              # Kite's list of GTTs cannot be read
    tg = sys.modules["app.api.telegram_api"]
    pages, real = [], tg.notify_critical
    tg.notify_critical = lambda d: pages.append(d["message"])
    try:
        r.exit()
        for _ in range(20):
            CLOCK.sleep(5)
        r.settle()
    finally:
        tg.notify_critical = real
    n = len([m for m in pages if "could NOT be cancelled" in m])
    check("TC-NOANS-0074 … and its stop order cannot be cancelled → the alert to delete it by hand comes once, not every half minute", n == 1 and len(tries) == 1 and len(r.sold()) == 1, (n, tries, r.facts()))


def t_no_private_names():
    here = Path(__file__).resolve().parents[1]
    src = {f"{d}/{p.name}": p.read_text(encoding="utf-8") for d in ("bb_options", "bb_v2") for p in (here / d).glob("*.py") if not p.name.startswith("test_")}
    bad = [f for f, s in src.items() if "executor._" in s or "_kite()" in s.replace("get_data_kite()", "").replace("get_trade_kite()", "")]
    check("TC-CLOSE-0174 no file of Bobbin or Baobab calls a private name of the order layer", src and not bad, bad)


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("t_") and callable(v)]
    for t in tests:
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{t.__name__} runs to its end", False, repr(e))
    print(f"\n{'ALL OK' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    sys.exit(1 if FAILS else 0)
