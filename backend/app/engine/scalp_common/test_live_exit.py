# backend/app/engine/scalp_common/test_live_exit.py
#
# ── SCALP_EXIT_FILL_20261225 ── (DEF-267, DEF-300) how Scenic (SCALP_V3) and Scribe (SCALP_V5) close a LIVE trade.
# The real managers, the real order facade and router and the real trade tables; the broker (a Kite-shaped fake), the
# time and the calendar are simulated: a wait of 15 seconds takes no time and every order of events is exact. What the
# app does in the background is kept in BACK and runs when a case says so (later()).
#   TC-CLOSE-0180…0189  a sale that is refused, raises, does not fill or fills in part; who tries again, and how long
#   TC-CLOSE-0190…0196  the stop order at Kite had already fired; a sale nobody can confirm or cancel
#   TC-CLOSE-0197…0199  one closing at a time; prices are never kept waiting (0225: with real threads)
#   TC-CLOSE-0200…0202  two sales waiting at once; a stop order that cannot be cancelled; the next day
#   TC-CLOSE-0203…0212  after a restart; another strategy on the same contract (and 0224); what cannot be read
#   TC-CLOSE-0213…0217  the end-of-day job and KILL
#   TC-CLOSE-0226…0232, 0237, 0238  the stop order of another strategy on the same contract sells: not this trade's exit
#   TC-CLOSE-0239…0242  the same contract bought again seconds after a sale; whose sale it is when Kite does not say
#   TC-CLOSE-0233…0236  a stop order that fired unseen; a restart out of trading hours, or just before the sale
#   TC-CLOSE-0243…0248  on Account 2 (Angel One): one sale, never a second one; 0249  the words at the end of trading
#   TC-CLOSE-0218…0223  the book cannot be written; an entry that is not finished; PAPER; Scenic's stop watcher
# Run:  python3 scripts/run_suites.py backend/app/engine/scalp_common/test_live_exit.py
import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.db import scalp_v3_repo as R3, scalpv5_repo as R5                   # noqa: E402
from app.engine.scalp_v3 import scalp_v3_manager as M3                       # noqa: E402
from app.engine.scalp_v3 import scalp_v3_selection_loop as L3                # noqa: E402
from app.engine.scalp_v3 import scalp_v3_tick_engine as E3                   # noqa: E402
from app.engine.scalpv5 import scalpv5_manager as M5                         # noqa: E402
from app.engine.scalpv5 import scalpv5_selection_loop as L5                  # noqa: E402
from app.engine.scalpv5 import scalpv5_tick_engine as E5                     # noqa: E402
from app.execution import broker_truth as BT, order_notes as ON              # noqa: E402
from app.execution import kill_switch as KS, strategy_executor as SE         # noqa: E402
from app.execution.execution_router import ExecutionRouter                   # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, SimClock, isolate      # noqa: E402
from app.jobs import scalp_v3_gtt_reconcile as RECON                         # noqa: E402
from app.risk import account_guard as AG                                     # noqa: E402
from app.utils import market_hours as MH                                     # noqa: E402
try:
    from app.engine.scalp_common import live_exit as LX                      # noqa: E402
except ImportError:                                                          # v12.0.122
    LX = None

IST = timezone(timedelta(minutes=330))
SYM, OTHER = "NIFTY26D2925500CE", "NIFTY26D2925000PE"                        # they expire on 29 December
FAILS, SAID, BACK, TMP = [], isolate(), [], Path(tempfile.mkdtemp(prefix="live_exit_"))
NAME = {"SCALP_V3": "Scenic", "SCALP_V5": "Scribe"}


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:700]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class Clock(SimClock):
    """The time of the managers: a sleep moves it on, and what is planned at the broker happens."""
    def __init__(self):
        super().__init__(time.time())
        self.t0, self.day, self.plan = self.t, datetime(2026, 12, 28, 11, 0, tzinfo=IST), []

    time = monotonic = lambda self: self.t

    def at(self, dt, fn): self.plan.append((self.t + dt, fn))

    def sleep(self, dt):
        end = self.t + float(dt)
        while self.plan and min(p[0] for p in self.plan) <= end:
            p = min(self.plan, key=lambda x: x[0])
            self.plan.remove(p)
            self.t = max(self.t, p[0])
            p[1]()
        self.t = end
        self.kite.tick()

    def now(self): return self.day + timedelta(seconds=self.t - self.t0)


class Kite(FakeKite):
    """hold: sales rest. refuse: how many more sales Kite refuses. fail: how many more raise. dead: nothing can be read."""
    def __init__(self, clock):
        super().__init__({SYM: 100.0, OTHER: 100.0}, clock=clock)
        self.hold = self.dead = self.no_orders = False
        self.refuse = self.fail = 0
        self.state, self.calls = {}, []

    def tick(self):
        if not getattr(self, "hold", False):
            super().tick()

    def _new_order(self, sym, txn, qty, price, *, src="APP", match=True):
        if txn == "SELL" and src == "APP" and self.fail > 0:
            self.fail -= 1
            raise RuntimeError("Gateway timeout")
        if txn == "SELL" and src == "APP" and self.refuse > 0:
            self.refuse -= 1
            self.reject[sym] = "Order price is outside the allowed range"
        try:
            oid = super()._new_order(sym, txn, qty, price, src=src, match=match)
        finally:
            self.reject.pop(sym, None)
        self.orders[-1]["order_timestamp"] = datetime.fromtimestamp(self.clock.t, IST).strftime("%Y-%m-%d %H:%M:%S")
        return oid

    def order(self, oid): return next(o for o in self.orders if o["order_id"] == oid)

    def part(self, oid, n, px=99.0):
        """n of this order are filled, the rest is not."""
        o = self.order(oid)
        o.update(filled_quantity=n, average_price=px, pending_quantity=o["quantity"] - n)
        self.net[o["tradingsymbol"]] -= n

    def outside(self, qty, px, src="HAND"):
        """A sale the app did not send: by hand in Kite, or the stop of another strategy."""
        self.set_px(SYM, px) if self.px[SYM] != px else None
        return self._new_order(SYM, "SELL", qty, px, src=src)

    def fire(self, fill=None, named=True):
        """The stop order of the trade fires. fill: its sale is filled at this price; None: it rests."""
        g = next(g for g in self.gtts.values() if g["status"] == "active")
        g["status"], hold, self.hold = "triggered", self.hold, True
        oid = self._new_order(g["symbol"], "SELL", g["qty"], g["trigger"], src="GTT", match=False)
        if named:
            g["orders"][0]["result"] = {"order_result": {"order_id": oid}}
        self.hold = hold
        if fill:
            o = self.order(oid)
            o.update(status="COMPLETE", filled_quantity=o["quantity"], pending_quantity=0, average_price=fill)
            self.net[SYM] -= o["quantity"]
        return oid

    def place_gtt_oco(self, symbol, qty, sl_price, tp_price=None, last_price=None, direction="LONG"):
        return self._gtt(symbol, qty, sl_price, "SELL", 1.05)

    def cancel_gtt_verified(self, gtt_id, retries=4):
        self.calls.append("stop")
        self.clock.sleep(0.25)
        g = self.gtts.get(str(gtt_id))
        if g and g["status"] == "active":
            self.cancel_gtt(gtt_id)
        s = g["status"] if g else "missing"
        self.state[str(gtt_id)] = "missing" if s == "deleted" else s
        return True

    def gtt_last_state(self, gtt_id): return self.state.get(str(gtt_id))

    def _read(self, what):
        self.calls.append(what)
        if self.dead:
            raise RuntimeError("502")

    def get_orders(self):
        self._read("orders")
        return [] if self.no_orders else super().get_orders()

    def get_open_positions_or_none(self):
        self.calls.append("positions")
        return None if self.dead else super().get_open_positions_or_none()

    def get_gtts_or_none(self): return None if self.dead else self.get_gtts()

    def sales(self, src="APP"):
        return [o for o in self.orders if o["transaction_type"] == "SELL" and o["src"] == src]

    def sold(self): return sum(o["filled_quantity"] for o in self.orders if o["transaction_type"] == "SELL")


class Rig:
    """One strategy with one open LIVE trade, bought at 100, its stop order at 80 (Scribe's target is 130)."""
    n = 0

    def __init__(self, sid, qty=65, paper=False, stop=True, who=None):
        Rig.n += 1
        self.sid, self.id, self.name, self.v3 = sid, f"T{Rig.n}", NAME[sid], sid == "SCALP_V3"
        del BACK[:], SAID["telegram"][:], SAID["alerts"][:]
        for path in (R3, R5):
            path._ensure_schema()
        with sqlite3.connect(SAID["tmp"] / "app.db") as c:
            c.execute("DELETE FROM scalp_v3_trades")
            c.execute("DELETE FROM scalpv5_trades")
        ON._reset_for_tests()
        BT._FLAT_SEEN.clear()
        BT._INTENTS.clear()
        BT.LEDGER.clear()
        BT._DB_BOOK.update(ts=1e18, who=who or {}, bad=[], err="")
        self.clock = CLOCK[0] = Clock()
        self.k = Kite(self.clock)
        M3.time = M5.time = self.clock
        BT.INTENT_CLOCK = self.clock.time
        MH._now_ist = self.clock.now
        self.ex = SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(self.k), resolve=lambda: "ZERODHA",
                                      is_open=lambda: 1, pin_path=TMP / f"pin{Rig.n}.json")
        self.m = self.manager()
        self.bought(qty, paper)
        if stop and not paper:
            self.filled(qty)
        self.clock.sleep(2)                                           # nothing sells in the second in which the entry order went out

    def bought(self, qty=65, paper=False):
        """The strategy buys: the order and the row. (The row's time is the app's; it is written just after the order.)"""
        oid = None if paper else self.ex.place_buy(SYM, 1, qty)[0]
        if self.v3:
            R3.insert_v3_trade(v3_trade_id=self.id, paper=paper, signal_symbol=OTHER, signal_token=2, signal_side="PE",
                               signal_entry_price=100.0, signal_sl=120.0, signal_tp=80.0, signal_candle_ts=1, hedge_symbol=SYM,
                               hedge_token=1, hedge_side="CE", hedge_qty=qty, hedge_entry_price=101.0, hedge_sl=81.0, hedge_order_id=oid)
        else:
            R5.insert_v5_trade(v5_trade_id=self.id, paper=paper, symbol=SYM, token=1, side="CE", qty=qty, entry_price=101.0,
                               sl_price=80.0, tp_price=130.0, entry_candle_ts=1, order_id=oid)
        with sqlite3.connect(SAID["tmp"] / "app.db") as c:
            c.execute("UPDATE scalp_v3_trades SET entry_time=? WHERE v3_trade_id=?", (int(self.clock.t), self.id))
            c.execute("UPDATE scalpv5_trades SET entry_time=? WHERE v5_trade_id=?", (int(self.clock.t), self.id))

    def second(self, gap):
        """The next trade, on the same contract, `gap` seconds after the last sale there; ten minutes pass."""
        self.k.set_px(SYM, 100.0)
        self.clock.sleep(gap)
        self.id += "b"
        self.bought()
        self.filled()
        self.clock.sleep(600)
        del SAID["telegram"][:]

    def filled(self, qty=65):
        """The entry order is filled: the strategy's own code books it and sets the stop order."""
        if self.v3:
            self.m._on_hedge_filled(self.id, SYM, 100.0, qty, 20.0)
        else:
            self.m._on_filled(self.id, SYM, 100.0, qty, 80.0, 130.0)

    def manager(self):
        m = (M3.ScalpV3Manager if self.v3 else M5.ScalpV5Manager)(self.ex)
        L3._ENGINE = L5._ENGINE = type("E", (), {"manager": m})()
        return m

    def close(self, reason=None, m=None, **k):
        """What the strategy does when its exit comes. A raise is a finding, not a crash of this file."""
        m = m or self.m
        if self.v3:
            return m.close_hedge_trade(v3_trade_id=self.id, exit_reason=reason or "SIG_TP", **k)
        return m.close_trade(v5_trade_id=self.id, exit_reason=reason or "TP", **k)

    def tick(self, n=1):
        """n prices that ask for the exit, through the strategy's own price watcher."""
        e = object.__new__(E3.ScalpV3TickEngine if self.v3 else E5.ScalpV5TickEngine)
        e.manager = self.m
        for _ in range(n):
            e._watch_exit(2, 79.0) if self.v3 else e._watch_exit(1, 131.0, 0)

    def restart(self, after=0.0):
        """The app was killed: everything in memory is gone, the day files stay."""
        del BACK[:]
        ON._reset_for_tests()
        BT._FLAT_SEEN.clear()
        self.clock.sleep(after)
        self.m = self.manager()

    def row(self):
        return (R3.get_v3_trade_by_id if self.v3 else R5.get_v5_trade_by_id)(self.id)

    @property
    def open(self): return self.row()["state"] == "OPEN"

    def booked(self):
        r = self.row()
        return (r["state"], r["exit_price"], r["exit_reason"])

    def exits(self):
        """The messages that say the trade is closed."""
        return [a[0] for n, a, k in SAID["telegram"] if n in ("notify_tp_exit", "notify_sl_exit", "notify_manual_exit")]

    def critical(self): return [a[0]["message"] for n, a, k in SAID["telegram"] if n == "notify_critical"]

    def bells(self): return [str(k.get("message") or (a[1] if len(a) > 1 else "")) for a, k in SAID["alerts"]]


CLOCK = [None]


def later(limit=50):
    """What the app has started in the background runs to its end."""
    n = 0
    while BACK and n < limit:
        n += 1
        BACK.pop(0)()


if LX is not None:
    SPAWN = LX._spawn
    LX._spawn = lambda fn, name: BACK.append(fn)

BOTH = ("SCALP_V3", "SCALP_V5")
AG.refuse_order = lambda *a, **k: None
SE._is_live = lambda sid: True
JOB = []
M3.job_failed = M5.job_failed = JOB.append


def case(tc, fn, sids=BOTH):
    for sid in sids:
        try:
            fn(tc, sid, NAME[sid])
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(f"{tc} {NAME[sid]}: the case could not be run", False, repr(e))


# ── a sale that does not go through ─────────────────────────────────────────

def t_refused(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    r.close()
    check(f"{tc} {name}: Kite refuses the sale: the trade stays open in the app and nobody is told it closed",
          r.open and not r.exits(), (r.booked(), r.exits()))
    check(f"{tc} {name}: … and the bell says so at once, with the contract and what protects it now",
          any(SYM in b and "Kite" in b and "stop order" in b and name in b for b in r.bells()), r.bells())


def t_raises(tc, sid, name):
    r = Rig(sid)
    r.k.fail = 1
    r.close()
    check(f"{tc} {name}: sending the sale fails: the trade stays open in the app and nobody is told it closed",
          r.open and not r.exits(), (r.booked(), r.exits()))


def t_rests(tc, sid, name):
    r = Rig(sid)
    r.k.hold = True
    r.close()
    check(f"{tc} {name}: the sale finds no buyer: it is taken back and the trade stays open in the app",
          r.open and not r.exits() and not r.k.open_orders(), (r.booked(), r.k.open_orders()))


def t_part(tc, sid, name):
    r = Rig(sid, qty=130)
    r.k.hold = True
    r.clock.at(3, lambda: r.k.part(r.k.sales()[0]["order_id"], 65, 98.0))
    r.close()
    was_open = r.open
    r.k.hold = False
    r.k.set_px(SYM, 96.0)
    later()
    s = r.k.sales()
    check(f"{tc} {name}: half of the sale fills: the trade stays open, then only the other half is sold, and the booked price is "
          f"the average of both", was_open and [(o["quantity"], o["filled_quantity"]) for o in s] == [(130, 65), (65, 65)]
          and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 97.0), (was_open, s, r.booked()))


def t_retry(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 2
    r.close()
    t = r.clock.t
    later()
    s = r.k.sales()
    check(f"{tc} {name}: the sale is refused twice and no new signal comes: the app tries again every 15 seconds and closes at the "
          f"price it got", [o["status"] for o in s] == ["REJECTED", "REJECTED", "COMPLETE"] and 25 <= r.clock.t - t <= 45
          and r.booked()[:2] == ("CLOSED", 100.0) and len(r.exits()) == 1, (s, r.clock.t - t, r.booked()))


def t_limit(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 99
    r.close()
    later()
    msg = " ".join(r.critical())
    check(f"{tc} {name}: the sale is refused five times: no sixth is sent", len(r.k.sales()) == 5 and r.open, (len(r.k.sales()), r.booked()))
    check(f"{tc} {name}: … a critical alert says what is open, that nothing protects it and what to do in Kite",
          all(w in msg for w in (name, SYM, "65", "stop order", "Kite", "outside the allowed range")) and sid not in msg, r.critical())


def t_by_hand(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 5
    r.close()
    r.clock.at(600, lambda: r.k.outside(65, 93.0))
    later()
    check(f"{tc} {name}: after the fifth refusal it is sold by hand in Kite: the app sees it, books that price and sends nothing",
          len(r.k.sales()) == 5 and r.booked()[:2] == ("CLOSED", 93.0) and r.k.net[SYM] == 0, (len(r.k.sales()), r.booked()))


def t_day_ends(tc, sid, name):
    for day, hhmm, what in ((28, "15:45", "trading ends"), (29, "15:30", "the contract expires and stops trading at 15:30")):
        r = Rig(sid)
        r.clock.day = datetime(2026, 12, day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=IST) - timedelta(seconds=20)
        r.k.refuse = 99
        r.close()
        later()
        sent = [o["order_timestamp"] for o in r.k.sales()]
        check(f"{tc} {name}: {what}: no sale is sent after {hhmm}, the trade stays open and a critical alert says so",
              len(sent) == 2 and r.open and any(SYM in m and "Kite" in m for m in r.critical()), (sent, r.booked(), r.critical()))


def t_new_day(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 5
    r.close()
    later()
    r.clock.day += timedelta(days=1)
    r.close("EOD")
    check(f"{tc} {name}: after five refusals the end-of-day close still sends its own sale", not r.open and len(r.k.sales()) == 6
          and r.k.net[SYM] == 0, (r.booked(), len(r.k.sales())))


def t_normal(tc, sid, name):
    r = Rig(sid)
    r.close()
    s = r.k.sales()
    check(f"{tc} {name}: a normal exit is as before: stop order off, one sale of everything, booked at its price, told once",
          not r.k.active_gtts() and [(o["quantity"], o["status"]) for o in s] == [(65, "COMPLETE")] and not BACK
          and r.booked() == ("CLOSED", 100.0, "SIG_TP" if r.v3 else "TP") and str(r.row()["exit_order_id"]) == s[0]["order_id"]
          and len(r.exits()) == 1 and not r.bells() and not r.critical(), (s, r.booked(), r.exits(), r.bells()))


# ── the stop order had fired ────────────────────────────────────────────────

def t_fired_rests(tc, sid, name):
    r = Rig(sid)
    oid = r.k.fire()
    r.k.hold = True
    r.clock.at(8, lambda: setattr(r.k, "hold", False))
    r.k.px[SYM] = 82.0
    r.close("SIG_SL" if r.v3 else "SL")
    check(f"{tc} {name}: its stop order at Kite has fired and that sale is still waiting: the app follows it and sends none beside it",
          not r.k.sales() and r.k.sold() == 65 and r.k.net[SYM] == 0, r.k.orders)
    check(f"{tc} {name}: … booked at the price of the stop's own sale", r.booked()[:2] == ("CLOSED", 82.0)
          and str(r.row()["exit_order_id"]) == oid, (r.booked(), r.row()["exit_order_id"], oid))


def t_fired_filled(tc, sid, name):
    r = Rig(sid)
    r.k.fire(fill=78.5)
    r.k.px[SYM] = 90.0
    r.close("SIG_SL" if r.v3 else "SL")
    check(f"{tc} {name}: its stop order has already sold: nothing is sent, booked at the stop's real price and not at the last price",
          not r.k.sales() and r.booked() == ("CLOSED", 78.5, "HEDGE_SL" if r.v3 else "SL"), (r.k.sales(), r.booked()))


def t_fired_refused(tc, sid, name):
    r = Rig(sid)
    oid = r.k.fire()
    r.k.order(oid)["status"] = "REJECTED"
    r.close()
    check(f"{tc} {name}: its stop order fired but Kite refused that sale: the app sells", len(r.k.sales()) == 1 and not r.open
          and r.k.net[SYM] == 0, (r.k.orders, r.booked()))


def t_fired_unseen(tc, sid, name):
    r = Rig(sid)
    r.k.fire(named=False)
    r.k.gtts.clear()                                                  # gone from Kite's list; its sale is not
    r.k.hold = True
    r.k.px[SYM] = 82.0
    r.clock.at(5, lambda: setattr(r.k, "hold", False))
    r.close()
    check(f"{tc} {name}: Kite no longer lists the stop order, but its sale is waiting in the order list: that sale is followed, none "
          f"is sent beside it", not r.k.sales() and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 82.0), (r.k.orders, r.booked()))


def t_unresolved(tc, sid, name):
    r = Rig(sid)
    r.k.hold, r.k.cancel_ok = True, False
    r.close()
    was_open, n = r.open, len(r.k.sales())
    r.clock.at(40, lambda: setattr(r.k, "hold", False))
    later()
    check(f"{tc} {name}: the sale neither fills nor can be cancelled: it is remembered, no second one is sent, and when it fills in "
          f"the end the trade is booked at its price", was_open and n == 1 and len(r.k.sales()) == 1 and r.k.net[SYM] == 0
          and r.booked()[:2] == ("CLOSED", 100.0), (was_open, n, r.k.orders, r.booked()))


def t_stop_part(tc, sid, name):
    r = Rig(sid, qty=130)
    oid = r.k.fire()
    r.k.part(oid, 65, 79.0)
    r.k.order(oid)["status"] = "CANCELLED"
    r.k.px[SYM] = 75.0
    r.close()
    check(f"{tc} {name}: its stop order sold half and was cancelled: only the other half is sold, booked at the average",
          [o["quantity"] for o in r.k.sales()] == [65] and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 77.0),
          (r.k.orders, r.booked()))


def t_lost_answer(tc, sid, name):
    r = Rig(sid)
    real = r.k.place_market_sell

    def lost(symbol, qty):
        real(symbol, qty)
        raise RuntimeError("read timed out")
    r.k.place_market_sell = lost
    r.close()
    r.k.place_market_sell = real
    later()
    check(f"{tc} {name}: the sale reached Kite but its answer was lost: it is found by its mark, and not sent again",
          r.k.sold() == 65 and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 100.0), (r.k.orders, r.booked()))


def t_no_answer(tc, sid, name):                             # ── NO_ANSWER_20261228 ── (TD-396, DEF-369)
    from app.execution import no_answer as NA
    r = Rig(sid)
    real, asked = r.k.place_market_sell, []

    def not_yet(symbol, qty):
        asked.append(1)
        if len(asked) <= 9:                                 # more than the five sales it tries
            raise NA.NotKnownYet("not sent: nobody knows yet whether the first closing order arrived")
        return real(symbol, qty)
    r.k.place_market_sell = not_yet
    r.close()
    later(400)
    check(f"{tc} {name}: nobody knows yet whether the first sale arrived, so nothing is sent at nine tries: none of them counts as a failed sale, "
          "it goes on, and sells once when it may", r.k.sold() == 65 and r.k.net[SYM] == 0 and r.booked()[0] == "CLOSED" and len(asked) == 10
          and not any("in a row" in b for b in r.bells()), (len(asked), r.k.orders, r.booked(), r.bells()))


def t_two_waiting(tc, sid, name):
    r = Rig(sid)
    r.k.hold = True
    mine = r.ex.place_market_sell(symbol=SYM, qty=65)                 # an earlier run of the app sent this one …
    stop = r.k.fire()                                                 # … and could not take the stop order off
    r.k.px[SYM] = 82.0
    r.restart(after=5)
    r.clock.at(20, lambda: setattr(r.k, "hold", False))
    r.close()
    later()
    done = {o["order_id"]: o["filled_quantity"] for o in r.k.orders}
    check(f"{tc} {name}: two sales of the same 65 wait at Kite, the app's and the stop's: one is cancelled first, only 65 are sold",
          r.k.net[SYM] == 0 and done[mine] + done[stop] == 65 and not r.open and not r.k.open_orders(), (r.k.orders, r.booked()))


def t_stop_stays(tc, sid, name):
    r = Rig(sid)
    r.k.cancel_gtt_verified, real = (lambda g, retries=4: False), r.k.cancel_gtt_verified
    r.k.refuse = 1
    r.close()
    told = [m for m in r.critical() if "DELETE THIS STOP ORDER" in m]
    r.k.cancel_gtt_verified = real
    later()
    check(f"{tc} {name}: the stop order cannot be cancelled: the user is told once to delete it, the sale goes out all the same, and "
          f"the next try takes the stop order off", len(told) == 1 and len(r.k.sales()) == 2 and not r.k.active_gtts() and not r.open
          and len([m for m in r.critical() if "DELETE" in m]) == 1, (r.critical(), r.k.sales(), r.k.active_gtts()))


def t_next_day(tc, sid, name):
    r = Rig(sid, qty=130)
    r.k.hold = True
    r.clock.day = datetime(2026, 12, 28, 15, 44, 50, tzinfo=IST)
    r.clock.at(3, lambda: r.k.part(r.k.sales()[0]["order_id"], 65, 98.0))
    r.close()
    later()
    held = r.open and r.m.closing(r.id)
    r.clock.day += timedelta(days=1) - timedelta(hours=5)
    r.k.hold, r.k.orders = False, []                                  # a new day: Kite's list of orders is empty
    r.k.place_buy(OTHER, 2, 65)
    r.k.set_px(SYM, 96.0)
    free = not r.m.closing(r.id)
    r.tick() if r.v3 else r.close("EOD")
    later()
    check(f"{tc} {name}: half was sold when trading ended: the next day the next exit sells the other half and books the average",
          held and free and [o["quantity"] for o in r.k.sales()] == [65] and r.booked()[:2] == ("CLOSED", 97.0) and r.k.net[SYM] == 0,
          (held, free, r.k.orders, r.booked()))


def t_real_thread(tc, sid, name):
    r = Rig(sid)
    M3.time = M5.time = time
    keep, LX._spawn, LX.PAUSE_S = (LX._spawn, LX.PAUSE_S), SPAWN, 0.05
    try:
        r.k.refuse = 2
        r.tick()
        end = time.time() + 10
        while r.open and time.time() < end:
            time.sleep(0.02)
    finally:
        LX._spawn, LX.PAUSE_S = keep
    check(f"{tc} {name}: with real threads: one price asks for the exit, the sale is refused twice, the trade closes by itself",
          not r.open and [o["status"] for o in r.k.sales()] == ["REJECTED", "REJECTED", "COMPLETE"] and r.k.net[SYM] == 0,
          (r.k.sales(), r.booked()))


# ── one closing at a time ───────────────────────────────────────────────────

def t_ticks(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    del r.k.calls[:]
    t = r.clock.t
    r.tick()
    check(f"{tc} {name}: a price that asks for the exit: the thread that brings the prices sends nothing itself and does not wait",
          r.clock.t == t and not r.k.sales() and not r.k.calls and len(BACK) == 1, (r.clock.t - t, r.k.sales(), r.k.calls, len(BACK)))
    SAID["audit"].clear()
    r.tick(200)
    check(f"{tc} {name}: 200 more such prices while it is being closed: no second closing and no 200 lines in the log",
          len(BACK) == 1 and len(SAID["audit"]) < 5, (len(BACK), len(SAID["audit"])))
    later()
    check(f"{tc} {name}: … and the trade is closed once", r.k.sold() == 65 and r.k.net[SYM] == 0 and not r.open and len(r.exits()) == 1,
          (r.k.orders, r.booked()))


def t_two_threads(tc, sid, name):
    r = Rig(sid)
    inside, go, real = threading.Event(), threading.Event(), r.k.place_market_sell

    def slow(symbol, qty):
        inside.set()
        go.wait(5)
        return real(symbol, qty)
    r.k.place_market_sell = slow
    a = threading.Thread(target=r.close, daemon=True)
    a.start()
    inside.wait(5)
    b = threading.Thread(target=r.close, args=("EOD",), daemon=True)
    b.start()
    b.join(0.2)
    go.set()
    a.join(5)
    b.join(5)
    check(f"{tc} {name}: the end-of-day close comes while the sale of a signal is on its way: one sale, booked and told once",
          len(r.k.sales()) == 1 and r.k.net[SYM] == 0 and not r.open and len(r.exits()) == 1, (r.k.orders, len(r.exits())))


def t_mtm(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    r.m._limits = lambda: (1000.0, 0.0)
    M5.reset_v5_risk_latch()
    M5.LTPStore.update(SYM, 50.0)
    t = r.clock.t
    said = r.m.mtm_check(r.row())
    waited = r.clock.t - t
    later()
    M5.reset_v5_risk_latch()
    check(f"{tc} {name}: its own daily loss limit closes the trade, the sale is refused once: the prices do not wait and it is tried "
          f"again", said and waited == 0 and r.booked()[0] == "CLOSED" and r.booked()[2] == "MAX_LOSS" and r.k.net[SYM] == 0,
          (said, waited, r.booked(), r.k.orders))


# ── after a restart; a shared contract; what cannot be read ─────────────────

def t_restart_sold(tc, sid, name):
    r = Rig(sid)
    r.k.hold, r.k.cancel_ok = True, False
    r.close()                                                         # on its way; then the app is killed
    r.k.hold, r.k.cancel_ok = False, True
    r.k.tick()
    r.restart(after=5)
    r.close()
    later()
    check(f"{tc} {name}: the app was killed after its sale went out; the sale is filled: after the restart nothing is sold again",
          len(r.k.sales()) == 1 and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 100.0), (r.k.orders, r.booked()))


def t_restart_working(tc, sid, name):
    r = Rig(sid)
    r.k.hold, r.k.cancel_ok = True, False
    r.close()
    r.restart(after=5)
    r.k.cancel_ok = True
    r.clock.at(4, lambda: setattr(r.k, "hold", False))
    r.close()
    later()
    check(f"{tc} {name}: … the sale is still waiting at Kite: it is followed, none is sent beside it", len(r.k.sales()) == 1
          and r.k.net[SYM] == 0 and not r.open, (r.k.orders, r.booked()))


def t_restart_resumes(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    r.close()                                                         # the stop order is gone, nothing sold
    r.restart(after=70)
    later()
    check(f"{tc} {name}: the app was killed between taking the stop order off and selling: after the restart it goes on closing by "
          f"itself", not r.open and r.k.net[SYM] == 0 and r.k.sold() == 65, (r.k.orders, r.booked()))


def t_restart_quiet(tc, sid, name):
    r = Rig(sid)
    r.restart(after=70)
    later()
    check(f"{tc} {name}: a restart with an open trade that was not being closed touches nothing", r.open and not r.k.sales()
          and len(r.k.active_gtts()) == 1, (r.k.orders, r.booked()))


def t_shared_gone(tc, sid, name):
    r = Rig(sid, who={SYM: {"HA_V1": 65}})
    r.k.net[SYM] += 65                                                # Harbor holds 65 of the same contract
    r.k.fire(fill=79.0)
    r.close()
    check(f"{tc} {name}: its stop order has sold, and Harbor holds the same contract: Harbor's lots are not sold",
          not r.k.sales() and r.k.net[SYM] == 65 and r.booked()[:2] == ("CLOSED", 79.0), (r.k.orders, r.k.net, r.booked()))


def harbor(sid):
    """The trade, and 65 of the same contract that Harbor holds."""
    r = Rig(sid, who={SYM: {"HA_V1": 65}})
    r.k.net[SYM] += 65
    return r


def harbor_stop(r, px, limit=None):
    """Harbor's stop order fires: Kite lists it with its sale, which is filled at px or (limit) waits at that price."""
    r.k.px[SYM] = px
    oid = r.k._new_order(SYM, "SELL", 65, limit or px, src="GTT", match=not limit)
    g = r.k.place_gtt_oco(SYM, 65, 60.0)
    r.k.gtts[str(g)].update(status="triggered", orders=[{"result": {"order_result": {"order_id": oid}}}])
    return oid


def sold_own(r, px):
    """Its own 65 are sold in one sale of the app and booked at that price; nothing is left at Kite."""
    return (not r.open and r.booked()[1] == px and [(o["quantity"], o["filled_quantity"]) for o in r.k.sales()] == [(65, 65)]
            and str(r.row()["exit_order_id"]) == r.k.sales()[0]["order_id"] and r.k.net[SYM] == 0 and len(r.exits()) == 1)


def t_shared_unproven(tc, sid, name):
    r = harbor(sid)
    BT.claim_orders([r.k.fire(fill=79.0, named=False)])               # its own stop has sold; Harbor has counted that as its own
    r.close()
    now_open = r.open
    later()
    check(f"{tc} {name}: its stop order has fired, Kite shows no more lots than Harbor holds, and the only sale is one that Harbor "
          f"counted as its own: nothing is sold, the trade stays open and the user is told", now_open and r.open and not r.k.sales()
          and any(SYM in m and "Kite" in m for m in r.critical()), (r.k.orders, r.booked(), r.critical()))


def t_theirs_filled(tc, sid, name):
    r = harbor(sid)
    harbor_stop(r, 82.0)                                  # Harbor's stop has sold Harbor's 65; not booked there yet
    r.close()
    check(f"{tc} {name}: the stop order of Harbor on the same contract has just sold: that is not this trade's exit; its own 65 are "
          f"sold and booked at their own price", sold_own(r, 82.0), (r.k.orders, r.k.net[SYM], r.booked()))


def t_theirs_waits(tc, sid, name):
    r = harbor(sid)
    theirs, seen = harbor_stop(r, 81.0, limit=86.0), []
    touched = r.k.cancel_order
    r.k.cancel_order = lambda oid, *x, **k: (seen.append(str(oid)), touched(oid, *x, **k))[1]
    r.close()
    check(f"{tc} {name}: the sale of Harbor's stop order still waits at Kite: it is left alone, and its own 65 are sold",
          not r.open and [(o["quantity"], o["filled_quantity"]) for o in r.k.sales()] == [(65, 65)] and theirs not in seen
          and r.k.order(theirs)["status"] == "OPEN", (r.k.orders, seen, r.booked()))


def t_theirs_restart(tc, sid, name):
    for waits in (False, True):
        r = harbor(sid)
        r.k.refuse = 1
        r.close()                                                     # its stop order is off, its sale was refused, the app is killed
        harbor_stop(r, 81.0, limit=86.0 if waits else None)
        r.restart(after=70)
        later()
        good = [o for o in r.k.sales() if o["status"] == "COMPLETE"]
        check(f"{tc} {name}: the app was restarted while closing, and meanwhile Harbor's stop order {'sells' if waits else 'has sold'}: "
              f"its own 65 are sold all the same", not r.open and len(good) == 1 and r.k.net[SYM] == (65 if waits else 0)
              and str(r.row()["exit_order_id"]) == good[0]["order_id"], (r.k.orders, r.k.net[SYM], r.booked()))


def t_theirs_counted(tc, sid, name):
    r = harbor(sid)
    BT.claim_orders([harbor_stop(r, 82.0)])
    r.close()
    check(f"{tc} {name}: … also when Harbor has counted that sale and its trade still shows as open for a moment", sold_own(r, 82.0),
          (r.k.orders, r.k.net[SYM], r.booked()))


def t_theirs_blind(tc, sid, name):
    r = harbor(sid)
    harbor_stop(r, 82.0)
    r.k.positions_readable = False
    r.close()
    check(f"{tc} {name}: … also when the positions cannot be read", sold_own(r, 82.0), (r.k.orders, r.k.net[SYM], r.booked()))


def t_own_unnamed(tc, sid, name):
    for fill in (79.0, None):
        r = harbor(sid)
        oid = r.k.fire(fill=fill, named=False)
        r.k.px[SYM] = 82.0
        r.close()
        later()
        check(f"{tc} {name}: its own stop order has fired and Kite does not name its sale ({'filled' if fill else 'waiting'}): the sale "
              f"that fits it is the exit, Harbor's 65 stay", not r.k.sales() and r.k.net[SYM] == 65 and not r.open
              and str(r.row()["exit_order_id"]) == oid, (r.k.orders, r.k.net[SYM], r.booked()))


def t_own_refused(tc, sid, name):
    r = harbor(sid)
    r.k.order(r.k.fire())["status"] = "REJECTED"
    harbor_stop(r, 82.0)
    r.close()
    check(f"{tc} {name}: Kite refused the sale of its own stop order, and Harbor's stop order has sold: its own 65 are sold",
          sold_own(r, 82.0), (r.k.orders, r.k.net[SYM], r.booked()))


def t_fired_dark(tc, sid, name):
    r = Rig(sid)
    r.k.fire(fill=79.0, named=False)
    real = r.k.cancel_gtt_verified

    def then_dark(g, retries=4):
        out = real(g)
        r.k.dead = True
        return out
    r.k.cancel_gtt_verified = then_dark
    r.clock.at(8, lambda: setattr(r.k, "dead", False))
    r.close()
    first = r.open and not r.k.sales()
    later()
    check(f"{tc} {name}: the app sees that its stop order has fired, then Kite does not answer for 8 seconds: none is sent beside it, "
          f"and it is booked at the stop's price", first and not r.k.sales() and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 79.0),
          (first, r.k.orders, r.k.net[SYM], r.booked()))


def t_restart_late(tc, sid, name):
    for day, hh, mm, what in ((28, 20, 0, "in the evening"), (29, 15, 35, "after 15:30 on expiry day")):
        r = Rig(sid)
        r.k.refuse = 1
        r.close()
        r.clock.day = datetime(2026, 12, day, hh, mm, tzinfo=IST)
        n = len(r.k.sales())
        r.restart(after=70)
        later()
        check(f"{tc} {name}: the closing had not got through and the app is restarted {what}: no sale is sent, the user is told",
              len(r.k.sales()) == n and r.open and any("STILL OPEN" in m for m in r.critical()), (r.k.sales(), r.critical()))


def t_restart_quick(tc, sid, name):
    class Killed(BaseException):
        pass

    def die(symbol, qty):
        raise Killed()
    r = Rig(sid)
    real, r.k.place_market_sell = r.k.place_market_sell, die
    try:
        r.close()
    except Killed:
        pass
    r.k.place_market_sell = real
    r.restart(after=3)
    later()
    check(f"{tc} {name}: the app was killed just before its sale went out and is back in 3 seconds: it is sold once within about a "
          f"minute, and no alert speaks of an order that is not there", not r.open and r.k.sold() == 65 and r.k.net[SYM] == 0
          and not r.critical(), (r.k.orders, r.booked(), r.critical()))


def t_fired_yesterday(tc, sid, name):
    for shared in (False, True):
        r = harbor(sid) if shared else Rig(sid)
        r.k.fire(fill=79.0)
        r.clock.day += timedelta(hours=23)                            # the app was off since; a new day: Kite's list is empty
        r.k.orders = []
        BT.reset_app_orders()
        r.m = r.manager()
        t = r.clock.t
        r.close("EOD")
        later()
        if shared:
            check(f"{tc} {name}: … and Harbor holds the same contract: Harbor's 65 are not sold, the user is told", r.open
                  and not r.k.sales() and r.k.net[SYM] == 65 and r.critical(), (r.k.orders, r.booked(), r.critical()))
        else:
            check(f"{tc} {name}: its stop order sold on an earlier day, while the app was off: booked as closed within a few minutes, "
                  f"nothing is sent", not r.open and not r.k.sales() and r.clock.t - t <= 200 and not r.critical(),
                  (r.k.orders, r.booked(), r.clock.t - t, r.critical()))


def t_hand_shared(tc, sid, name):
    r = harbor(sid)
    r.k.refuse = 1
    r.close()                                                         # refused; the bell says so, and the user sells it in Kite
    r.k.outside(65, 97.0)
    r.clock.at(300, lambda: (r.k.place_market_sell(SYM, 65), BT._DB_BOOK.update(who={})))                    # Harbor's own exit
    held = []
    r.clock.at(290, lambda: held.append((r.open, r.k.net[SYM], len(r.k.sales()))))
    later()
    check(f"{tc} {name}: its sale was refused and the user sold it in Kite, while Harbor holds the same contract: Harbor's 65 are not "
          f"sold, the user is told, and the trade is closed once Harbor is out", held == [(True, 65, 1)] and not r.open
          and r.k.net[SYM] == 0 and any("by hand" in b for b in r.bells()), (held, r.k.orders, r.booked(), r.bells(), r.critical()))


def t_both(tc, sid, name):
    """Scenic and Scribe, two real managers, on one contract; the open rows themselves say who holds what."""
    r = Rig("SCALP_V3")
    ex5 = SE.StrategyExecutor("SCALP_V5", build=lambda b: ExecutionRouter(r.k), resolve=lambda: "ZERODHA", is_open=lambda: 1,
                              pin_path=TMP / f"both{Rig.n}.json")
    m5 = M5.ScalpV5Manager(ex5)
    R5.insert_v5_trade(v5_trade_id="B", paper=False, symbol=SYM, token=1, side="CE", qty=65, entry_price=101.0, sl_price=88.0,
                       tp_price=130.0, entry_candle_ts=1, order_id=ex5.place_buy(SYM, 1, 65)[0])
    m5._on_filled("B", SYM, 100.0, 65, 88.0, 130.0)
    sids, ttl, BT._db_sids, BT._DB_TTL_S = BT._db_sids, BT._DB_TTL_S, (lambda: list(BOTH)), 0
    BT._DB_BOOK["ts"] = 0.0
    try:
        r.clock.sleep(60)
        r.k.set_px(SYM, 87.9)                                         # Kite fires Scribe's stop order; it sells Scribe's 65
        r.close("SIG_SL")
        m5.close_trade(v5_trade_id="B", exit_reason="SL")
        later()
    finally:
        BT._db_sids, BT._DB_TTL_S = sids, ttl
    five = R5.get_v5_trade_by_id("B")
    check(f"{tc} Scenic and Scribe hold the same contract, Scribe's stop order sells, and Scenic closes before Scribe has booked: both "
          f"trades are closed, each with its own sale, and nothing is left at Kite", not r.open and five["state"] == "CLOSED"
          and r.k.net[SYM] == 0 and r.row()["exit_order_id"] != five["exit_order_id"], (r.k.orders, r.k.net[SYM], r.booked(), five))


def t_bought_again(tc, sid, name):
    for how in ("its stop order", "the app"):
        for restart in (False, True):
            for gap in (0, 3):
                r = Rig(sid)
                r.clock.sleep(300)
                if how == "the app":
                    r.close()
                else:
                    r.k.fire(fill=79.0)
                    r.close("SL")
                later()
                first, n = r.booked()[0], len(r.k.sales())
                r.second(gap)
                if restart:
                    r.restart(after=5)
                r.close()
                later()
                new = r.k.sales()[n:]
                check(f"{tc} {name}: {how} sold the first trade, the same contract is bought again {gap} seconds after it is booked"
                      f"{', the app is restarted' if restart else ''}: the second trade is sold itself and booked on its own sale",
                      first == "CLOSED" and not r.open and r.k.net[SYM] == 0 and [o["quantity"] for o in new] == [65]
                      and str(r.row()["exit_order_id"]) == new[0]["order_id"], (first, r.k.orders, r.k.net[SYM], r.booked()))


def t_bought_after_theirs(tc, sid, name):
    """Harbor's stop order sells, this trade buys the same contract 3 seconds later; then the positions cannot be read."""
    for before in (True, False):
        r = Rig(sid)
        if before:
            r.close()
            later()
            r.k.net[SYM] += 65
            harbor_stop(r, 82.0)
            r.second(3)
        else:
            r.k.net[SYM] += 65
            harbor_stop(r, 82.0)
        n = len(r.k.sales())
        r.k.positions_readable = False                                # Harbor has booked its trade: nobody else holds the contract
        r.close()
        later()
        check(f"{tc} {name}: Harbor's stop order sold {'3 seconds before' if before else 'after'} this trade was bought, Harbor has booked "
              f"it, and the positions cannot be read: this trade's 65 are sold", not r.open and r.k.net[SYM] == 0
              and [o["quantity"] for o in r.k.sales()[n:]] == [65], (r.k.orders, r.k.net[SYM], r.booked()))


def t_hand_after_theirs(tc, sid, name):
    r = harbor(sid)
    harbor_stop(r, 82.0)
    r.k.refuse = 1
    r.close()                                                         # refused; the bell says so, and the user sells it in Kite
    hand = r.k.outside(65, 97.0)
    BT._DB_BOOK["who"] = {}                                           # Harbor has booked its trade
    later()
    check(f"{tc} {name}: Harbor's stop order sold first, then the user sold this trade by hand, and Harbor has booked: it is booked on "
          f"the sale by hand, not on Harbor's", not r.open and r.k.net[SYM] == 0 and r.booked()[1] == 97.0
          and str(r.row()["exit_order_id"]) == hand and len(r.k.sales()) == 1, (r.k.orders, r.k.net[SYM], r.booked()))


def t_own_unnamed_theirs_waits(tc, sid, name):
    r = harbor(sid)
    own = r.k.fire(fill=79.0, named=False)
    r.k.px[SYM] = 82.0
    theirs = r.k._new_order(SYM, "SELL", 65, 95.0, src="GTT", match=False)
    before = dict(r.k.order(theirs))
    seen = []
    for f in ("cancel_order", "modify_order"):
        if hasattr(r.k, f):
            setattr(r.k, f, lambda oid, *x, _f=getattr(r.k, f), **k: (seen.append(str(oid)), _f(oid, *x, **k))[1])
    r.close()
    later()
    check(f"{tc} {name}: its own stop order has sold and Kite does not name that sale yet, and a sale of Harbor's 65 waits at another "
          f"price: Harbor's order is not touched, the trade is booked on its own sale", theirs not in seen
          and r.k.order(theirs) == before and not r.k.sales() and r.k.net[SYM] == 65 and r.booked()[:2] == ("CLOSED", 79.0)
          and str(r.row()["exit_order_id"]) == own, (seen, r.k.orders, r.booked()))


def t_shared_there(tc, sid, name):
    r = Rig(sid, who={SYM: {"HA_V1": 65}})
    r.k.net[SYM] += 65
    r.close()
    check(f"{tc} {name}: both hold the contract: it sells its own 65 and leaves Harbor's 65", r.k.net[SYM] == 65 and not r.open
          and [o["quantity"] for o in r.k.sales()] == [65], (r.k.orders, r.k.net))


def t_shared_on_way(tc, sid, name):
    r = Rig(sid, who={SYM: {"HA_V1": 65}})                            # Harbor's buy of the same contract is on its way
    r.close()
    check(f"{tc} {name}: Harbor's buy of the same contract is not filled yet: that does not hold up the sale of its own 65",
          r.k.net[SYM] == 0 and not r.open and [o["quantity"] for o in r.k.sales()] == [65], (r.k.orders, r.booked()))


def t_blind_first(tc, sid, name):
    r = Rig(sid)
    r.k.positions_readable = False
    r.close()
    check(f"{tc} {name}: the positions cannot be read: it still sells, as before", r.k.net[SYM] == 0 and not r.open
          and len(r.k.sales()) == 1, (r.k.orders, r.booked()))


def t_blind_later(tc, sid, name):
    r = Rig(sid)
    r.k.fail = 1
    r.close()
    r.k.dead = True
    r.clock.at(400, lambda: setattr(r.k, "dead", False))
    later()
    check(f"{tc} {name}: Kite cannot be reached for six minutes: that is not five failed sales; when it is back the trade is sold",
          r.k.net[SYM] == 0 and not r.open and len(r.k.sales()) == 1 and r.critical(), (r.k.orders, r.booked(), r.critical()))


def t_flat_unproven(tc, sid, name):
    r = Rig(sid)
    r.k.gtts.clear()
    r.k.net[SYM] = 0                                                  # one answer from Kite says: nothing there
    r.close()
    first = r.open
    t = r.clock.t
    later()
    check(f"{tc} {name}: Kite shows the contract gone but no sale explains it: not booked on one look, and nothing sent; booked "
          f"when it is still so after two minutes", first and not r.k.sales() and not r.open and 100 <= r.clock.t - t <= 200
          and not r.critical(), (first, r.k.orders, r.booked(), r.clock.t - t, r.critical()))


# ── the end-of-day job and KILL ─────────────────────────────────────────────

def t_eod_fails(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    del JOB[:]
    n = r.m.eod_squareoff()
    check(f"{tc} {name}: the end-of-day sale is refused: the job counts 0 closed and reports that it failed, once",
          n == 0 and JOB == [{"SCALP_V3": "scalp_v3_live_eod_squareoff", "SCALP_V5": "scalpv5_live_eod_squareoff"}[sid]], (n, JOB))
    later()
    check(f"{tc} {name}: … and the app goes on trying until it is sold", not r.open and r.k.net[SYM] == 0
          and r.booked()[2] == "EOD", (r.booked(), r.k.orders))


def t_eod_works(tc, sid, name):
    r = Rig(sid)
    del JOB[:]
    n = r.m.eod_squareoff()
    check(f"{tc} {name}: the end-of-day sale goes through: 1 closed, no failure reported", n == 1 and not JOB and not r.open, (n, JOB))


def t_kill(tc, sid, name):
    r = Rig(sid)
    r.k.refuse = 1
    del JOB[:]
    a = KS._ADAPTERS[sid]()
    check(f"{tc} {name}: KILL's sale is refused: it hears that 0 are closed and 1 is still open", (a["closed"], a["remaining"]) == (0, 1), a)
    later()
    check(f"{tc} {name}: … and once the app has sold it, KILL's watch sees the strategy flat",
          KS._ADAPTERS[sid]()["remaining"] == 0 and r.k.net[SYM] == 0, r.k.orders)


def t_kill_time(tc, sid, name):
    r = Rig(sid)
    r.k.hold = True
    t = r.clock.t
    KS._ADAPTERS[sid]()
    took = r.clock.t - t
    check(f"{tc} {name}: KILL with a sale that does not fill comes back within 45 seconds, with nothing left waiting at Kite",
          took <= 45 and not r.k.open_orders() and r.open, (took, r.k.open_orders(), r.booked()))


def t_kill_refuses(tc, sid, name):
    r = Rig(sid)
    real = ON.close_refused
    ON.close_refused = lambda n: "another closing order for this trade was sent before it"
    try:
        r.close()
        first = r.open
        r.clock.at(100, lambda: setattr(ON, "close_refused", real))
        later()
    finally:
        ON.close_refused = real
    check(f"{tc} {name}: KILL has the closing in hand and lets no second order out: the trade is not booked, and it is not counted "
          f"as a failed sale", first and not r.open and len(r.k.sales()) == 1 and r.k.net[SYM] == 0, (first, r.booked(), r.k.orders))


# ── the book; an unfinished entry; PAPER; Scenic's stop watcher ─────────────

def t_book_locked(tc, sid, name):
    r = Rig(sid)
    mod, fn = (M3, "close_v3_trade") if r.v3 else (M5, "close_v5_trade")
    real, n = getattr(mod, fn), []

    def locked(**k):
        n.append(1)
        if len(n) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(**k)
    setattr(mod, fn, locked)
    try:
        try:
            r.close()
        except sqlite3.OperationalError:
            pass
        later()
    finally:
        setattr(mod, fn, real)
    check(f"{tc} {name}: sold, but the trade book is locked: it is booked on the next look, and not sold again",
          r.k.sold() == 65 and r.k.net[SYM] == 0 and r.booked()[:2] == ("CLOSED", 100.0), (r.k.orders, r.booked()))


def t_no_new_stop(tc, sid, name):
    r = Rig(sid, stop=False)
    r.k.refuse = 1
    r.close()                                                         # the exit is running; now the entry worker reports the fill
    r.filled()
    n = len(r.k.active_gtts())
    later()
    check(f"{tc} {name}: the entry's fill is seen while the trade is already being closed: no stop order is left behind at Kite",
          n == 0 and not r.k.active_gtts() and r.k.net[SYM] == 0 and not r.open, (n, r.k.active_gtts(), r.booked()))


def t_entry_waits(tc, sid, name):
    r = Rig(sid, stop=False)
    buy = r.k.orders[0]
    r.k.net[SYM] = 0
    buy.update(status="OPEN", filled_quantity=0, average_price=0.0, price=1.0)
    r.close()
    first = r.open

    def fills():
        buy.update(status="COMPLETE", filled_quantity=65, average_price=100.0)
        r.k.net[SYM] = 65
    r.clock.at(10, fills)
    later()
    check(f"{tc} {name}: the exit comes before the entry order is filled: the trade is not booked as closed, and is sold once it is "
          f"filled", first and r.k.net[SYM] == 0 and not r.open and r.k.sold() == 65, (first, r.k.orders, r.booked()))


def t_entry_part(tc, sid, name):
    r = Rig(sid, qty=130, stop=False)
    r.k.orders[0].update(status="CANCELLED", filled_quantity=65)
    r.k.net[SYM] = 65
    r.close()
    check(f"{tc} {name}: only half of its entry was filled: it sells that half and the trade is closed", r.k.net[SYM] == 0
          and [o["quantity"] for o in r.k.sales()] == [65] and not r.open, (r.k.orders, r.booked()))


def t_paper(tc, sid, name):
    r = Rig(sid, paper=True)
    r.k.px[SYM] = 111.0
    r.tick() if not r.v3 else r.close("SIG_TP")
    check(f"{tc} {name} PAPER: closed at once at the last price, nothing sent, told once", r.booked() == ("CLOSED", 111.0, "SIG_TP" if r.v3
          else "TP") and not r.k.orders and not BACK and len(r.exits()) == 1, (r.booked(), r.k.orders, len(BACK)))


def t_recon(tc, sid, name):
    r = Rig(sid)
    r.k.fire(fill=78.5)
    t = r.clock.t
    RECON._reconcile_once()
    waited = r.clock.t - t
    RECON._reconcile_once()
    later()
    check(f"{tc} {name}: its stop order has sold and the 10-second watcher finds it: booked at the stop's real price, and the app's "
          f"other work does not wait for it", waited == 0 and not r.k.sales() and r.booked() == ("CLOSED", 78.5, "HEDGE_SL")
          and len(r.exits()) == 1, (waited, r.k.orders, r.booked()))


# ── ANGEL_ONE_TRY_20261226 ── (DEF-267) Account 2: positions, stop orders and the app's own mark on an order cannot be read there
class Angel:
    """The Kite of this file behind exactly the methods of execution/angel_executor.py, with its field names (t_angel_shape checks
    the names). lost: the next sale arrives but its answer does not. margin: a sale without lots is refused, as for an uncovered one."""
    def __init__(self, kite): self.k, self.lost, self.margin = kite, 0, False
    def _resolve_ltp(self, symbol): return self.k._resolve_ltp(symbol)
    def resolve_symbol(self, symbol): return symbol
    def place_buy(self, symbol, token, qty): return self.k.place_buy(symbol, token, qty)
    def place_gtt_oco(self, symbol, qty, sl_price, tp_price, last_price=None, direction="LONG"):
        return self.k.place_gtt_oco(symbol, qty, sl_price)
    def place_gtt_sl_only_long(self, symbol, qty, sl_price): return self.k.place_gtt_oco(symbol, qty, sl_price)
    def cancel_gtt(self, gtt_id): self.k.cancel_gtt(gtt_id)
    def cancel_gtt_verified(self, gtt_id, retries=4):
        self.k.clock.sleep(0.5)
        self.k.cancel_gtt_verified(gtt_id)
        return self.k.gtts[str(gtt_id)]["status"] == "deleted"        # a rule that has fired is never confirmed as cancelled
    def get_gtts(self): return []
    def cancel_order(self, order_id): self.k.cancel_order(order_id)
    def get_last_avg_price(self, order_id): return self.get_order_fill(order_id)["avg_price"]
    def get_open_positions(self): return [{"tradingsymbol": s, "netqty": str(q)} for s, q in self.k.net.items() if q]
    # ── ANGEL_STRICT_20261229 ── the real one reads them strictly now, in the app's form
    def get_open_positions_or_none(self): return [{"tradingsymbol": s, "quantity": q} for s, q in self.k.net.items() if q]

    def place_market_sell(self, symbol, qty):
        if self.margin and self.k.net.get(symbol, 0) < qty:
            self.k.reject[symbol] = "Insufficient funds"
        oid = self.k.place_market_sell(symbol, qty)
        if self.lost:
            self.lost -= 1
            raise RuntimeError("Read timed out")
        return oid

    def get_orders(self):
        return [{"orderid": o["order_id"], "tradingsymbol": o["tradingsymbol"], "transactiontype": o["transaction_type"],
                 "status": o["status"].lower(), "quantity": str(o["quantity"]), "filledshares": str(o["filled_quantity"]),
                 "averageprice": o["average_price"], "text": o["status_message"]} for o in self.k.orders]

    def get_order_fill(self, order_id):
        for o in self.get_orders():
            if o["orderid"] == str(order_id):
                n = int(o["filledshares"])
                return {"status": o["status"].upper(), "avg_price": float(o["averageprice"]), "filled_qty": n,
                        "pending_qty": int(o["quantity"]) - n, "found": True, "status_message": o["text"]}
        return {"status": None, "avg_price": 0.0, "filled_qty": 0, "pending_qty": 0, "found": False, "status_message": ""}


def angel(sid, qty=65):
    """An open LIVE trade on Account 2."""
    r = Rig(sid, qty=qty)
    a = r.a = Angel(r.k)
    r.ex = SE.StrategyExecutor(sid, build=lambda b: ExecutionRouter(a), resolve=lambda: "ANGELONE", is_open=lambda: 1,
                               pin_path=TMP / f"angel{Rig.n}.json")
    r.m = r.manager()
    return r


def told_angel(r, locked=False):
    """One critical alert: not confirmed at Angel One, no second sale, where to look; and nothing that promises more."""
    m = [c for c in r.critical() if "could not be confirmed at Angel One" in c]
    return (len(m) == 1 and all(w in m[0] for w in (r.name, SYM, "65", "no second", "booked the trade as closed", "Orders and Positions",
                                                    "stop order (GTT)")) and "Kite" not in m[0] and r.sid not in m[0]
            and not any("STILL OPEN" in c or ("tries again" in c and not locked) for c in r.critical() + r.bells()))


def t_angel_normal(tc, sid, name):
    from app.execution.angel_executor import AngelOneExecutor
    more = [n for n in vars(Angel) if not n.startswith("__") and not hasattr(AngelOneExecutor, n)]
    lacks = [n for n in ("get_gtts_or_none", "gtt_last_state", "modify_order") if hasattr(AngelOneExecutor, n)]
    check(f"{tc} {name}: the Angel One of this test has only what the real one has", not more and not lacks, (more, lacks))
    for how in ("signal", "the price watcher", "end of day"):
        r = angel(sid)
        r.close() if how == "signal" else r.tick(3) if how == "the price watcher" else r.m.eod_squareoff()
        later()
        s = r.k.sales()
        check(f"{tc} {name} at Angel One, {how}: a sale that fills is booked at its price, told once, without an alert",
              [(o["quantity"], o["status"]) for o in s] == [(65, "COMPLETE")] and r.booked()[:2] == ("CLOSED", 100.0) and r.k.net[SYM] == 0
              and str(r.row()["exit_order_id"]) == s[0]["order_id"] and len(r.exits()) == 1 and not r.bells() and not r.critical(),
              (s, r.booked(), r.exits(), r.bells(), r.critical()))


def t_angel_lost(tc, sid, name):
    r = angel(sid)
    r.a.lost = 1
    r.tick(3)
    later()
    check(f"{tc} {name} at Angel One: the sale arrives but its answer does not: no second one is sent", len(r.k.sales()) == 1
          and r.k.net[SYM] == 0, (r.k.net[SYM], r.k.sales()))
    check(f"{tc} {name}: … it is booked as closed for the reason of the exit, and a critical alert says where to look", not r.open
          and r.booked()[2] == ("SIG_TP" if r.v3 else "TP") and len(r.exits()) == 1 and told_angel(r), (r.booked(), r.critical(), r.bells()))


def t_angel_fired(tc, sid, name):
    r = angel(sid)
    r.k.fire(fill=79.0)
    r.a.margin = True
    r.close("SIG_SL" if r.v3 else "SL")
    later()
    # ── ANGEL_STRICT_20261229 ── the positions are read now: nothing is there, so no sale goes out. WAS: one sale, which only the
    # margin check of Angel One kept from opening a short.
    check(f"{tc} {name} at Angel One: its stop order has sold: the app sends no sale of its own, books the trade, told",
          len(r.k.sales()) == 0 and r.k.net[SYM] == 0 and not r.open and r.booked()[2] == ("HEDGE_SL" if r.v3 else "SL")
          and any("does not show" in b for b in r.bells()), (r.k.net[SYM], len(r.k.sales()), r.booked(), r.critical(), r.bells()))


def t_angel_refused(tc, sid, name):
    for what in ("refused", "finds no buyer", "is filled in part"):
        r = angel(sid, qty=130 if what == "is filled in part" else 65)
        if what == "refused":
            r.k.refuse = 9
        else:
            r.k.hold = True
        if what == "is filled in part":
            r.clock.at(3, lambda: r.k.part(r.k.sales()[0]["order_id"], 65, 98.0))
        r.close()
        first = r.open
        r.clock.at(20, lambda: r.k.outside(65, 97.0))                 # the user does what the alert says
        r.k.hold, r.k.refuse = False, 0
        later()
        r.clock.sleep(60)
        check(f"{tc} {name} at Angel One: a sale that {what} is not sent again; the user sells the rest by hand and nothing is sold twice",
              not first and len(r.k.sales()) == 1 and r.k.net[SYM] == 0 and told_angel(r), (first, r.k.net[SYM], r.k.sales(), r.critical()))


def t_angel_restart(tc, sid, name):
    class Killed(BaseException):
        pass
    for wait in (3, 90):
        r = angel(sid)
        real = r.a.place_market_sell

        def dies(symbol, qty):
            real(symbol, qty)
            raise Killed()
        r.a.place_market_sell = dies
        try:
            r.close()
        except Killed:
            pass
        r.a.place_market_sell = real
        r.restart(after=wait)
        later()
        r.close("EOD") if r.open else None
        later()
        check(f"{tc} {name} at Angel One: the app is killed after its sale went out and starts again {wait} s later: no second sale, "
              f"booked, told", len(r.k.sales()) == 1 and r.k.net[SYM] == 0 and not r.open and told_angel(r),
              (r.k.net[SYM], len(r.k.sales()), r.booked(), r.critical()))


def t_angel_book(tc, sid, name):
    for lost in (0, 1):
        r = angel(sid)
        r.a.lost = lost
        mod, fn = (M3, "close_v3_trade") if r.v3 else (M5, "close_v5_trade")
        real, n = getattr(mod, fn), []

        def locked(**k):
            n.append(1)
            if len(n) < 3:
                raise sqlite3.OperationalError("database is locked")
            return real(**k)
        setattr(mod, fn, locked)
        try:
            r.close()
            later()
        finally:
            setattr(mod, fn, real)
        check(f"{tc} {name} at Angel One: the sale {'has no answer' if lost else 'is filled'} and the trade book is locked twice: booked "
              f"later, never sold again, {'one alert' if lost else 'no alert'}", len(r.k.sales()) == 1 and r.k.net[SYM] == 0 and not r.open
              and (told_angel(r, locked=True) if lost else not r.critical()), (r.k.net[SYM], r.booked(), r.critical()))


def t_over_words(tc, sid, name):
    r = harbor(sid)
    r.clock.day = datetime(2026, 12, 28, 15, 41, tzinfo=IST)
    r.k.refuse = 1
    r.close()
    r.k.outside(65, 97.0)                                             # sold by hand; Harbor still holds the contract
    later()
    end = [m for m in r.critical() if "sends no more orders for it today" in m]
    check(f"{tc} {name}: trading ends and the app cannot tell whether the trade is still there: it says so",
          len(end) == 1 and "may still be open: the app cannot tell" in end[0] and "STILL OPEN" not in end[0], r.critical())
    r = Rig(sid)
    r.clock.day = datetime(2026, 12, 28, 15, 44, 40, tzinfo=IST)
    r.k.refuse = 99
    r.close()
    later()
    end = [m for m in r.critical() if "sends no more orders for it today" in m]
    check(f"{tc} {name}: … and where Kite shows it, it says STILL OPEN as before", len(end) == 1 and "is STILL OPEN and" in end[0], r.critical())


for tc, fn, sids in (
        ("TC-CLOSE-0180", t_refused, BOTH), ("TC-CLOSE-0181", t_raises, BOTH), ("TC-CLOSE-0182", t_rests, BOTH),
        ("TC-CLOSE-0183", t_part, BOTH), ("TC-CLOSE-0184", t_retry, BOTH), ("TC-CLOSE-0185", t_limit, BOTH),
        ("TC-CLOSE-0186", t_by_hand, BOTH), ("TC-CLOSE-0187", t_day_ends, BOTH), ("TC-CLOSE-0188", t_new_day, BOTH),
        ("TC-CLOSE-0189", t_normal, BOTH), ("TC-CLOSE-0190", t_fired_rests, BOTH), ("TC-CLOSE-0191", t_fired_filled, BOTH),
        ("TC-CLOSE-0192", t_fired_refused, BOTH), ("TC-CLOSE-0193", t_fired_unseen, BOTH), ("TC-CLOSE-0194", t_unresolved, BOTH),
        ("TC-CLOSE-0195", t_stop_part, BOTH), ("TC-CLOSE-0196", t_lost_answer, BOTH), ("TC-CLOSE-0197", t_ticks, BOTH),
        ("TC-CLOSE-0198", t_two_threads, BOTH), ("TC-CLOSE-0199", t_mtm, ("SCALP_V5",)), ("TC-CLOSE-0203", t_restart_sold, BOTH),
        ("TC-CLOSE-0204", t_restart_working, BOTH), ("TC-CLOSE-0205", t_restart_resumes, BOTH), ("TC-CLOSE-0206", t_restart_quiet, BOTH),
        ("TC-CLOSE-0207", t_shared_gone, BOTH), ("TC-CLOSE-0208", t_shared_unproven, BOTH), ("TC-CLOSE-0209", t_shared_there, BOTH),
        ("TC-CLOSE-0210", t_blind_first, BOTH), ("TC-CLOSE-0211", t_blind_later, BOTH), ("TC-CLOSE-0212", t_flat_unproven, BOTH),
        ("TC-CLOSE-0213", t_eod_fails, BOTH), ("TC-CLOSE-0214", t_eod_works, BOTH), ("TC-CLOSE-0215", t_kill, BOTH),
        ("TC-CLOSE-0216", t_kill_time, BOTH), ("TC-CLOSE-0217", t_kill_refuses, BOTH), ("TC-CLOSE-0218", t_book_locked, BOTH),
        ("TC-CLOSE-0219", t_no_new_stop, BOTH), ("TC-CLOSE-0220", t_entry_waits, BOTH), ("TC-CLOSE-0221", t_entry_part, BOTH),
        ("TC-CLOSE-0224", t_shared_on_way, BOTH), ("TC-CLOSE-0200", t_two_waiting, BOTH),
        ("TC-CLOSE-0201", t_stop_stays, BOTH), ("TC-CLOSE-0202", t_next_day, BOTH), ("TC-CLOSE-0225", t_real_thread, BOTH),
        ("TC-CLOSE-0226", t_theirs_filled, BOTH), ("TC-CLOSE-0227", t_theirs_waits, BOTH), ("TC-CLOSE-0228", t_theirs_restart, BOTH),
        ("TC-CLOSE-0229", t_theirs_counted, BOTH), ("TC-CLOSE-0230", t_theirs_blind, BOTH), ("TC-CLOSE-0231", t_own_unnamed, BOTH),
        ("TC-CLOSE-0232", t_own_refused, BOTH), ("TC-CLOSE-0233", t_fired_dark, BOTH), ("TC-CLOSE-0234", t_restart_late, BOTH),
        ("TC-CLOSE-0235", t_restart_quick, BOTH), ("TC-CLOSE-0236", t_fired_yesterday, BOTH), ("TC-CLOSE-0237", t_both, ("SCALP_V3",)),
        ("TC-CLOSE-0238", t_hand_shared, BOTH), ("TC-CLOSE-0239", t_bought_again, BOTH),
        ("TC-CLOSE-0240", t_bought_after_theirs, BOTH), ("TC-CLOSE-0241", t_own_unnamed_theirs_waits, BOTH),
        ("TC-CLOSE-0242", t_hand_after_theirs, BOTH),
        ("TC-CLOSE-0243", t_angel_normal, BOTH), ("TC-CLOSE-0244", t_angel_lost, BOTH), ("TC-CLOSE-0245", t_angel_fired, BOTH),
        ("TC-CLOSE-0246", t_angel_refused, BOTH), ("TC-CLOSE-0247", t_angel_restart, BOTH), ("TC-CLOSE-0248", t_angel_book, BOTH),
        ("TC-CLOSE-0249", t_over_words, BOTH), ("TC-CLOSE-0407", t_no_answer, BOTH),
        ("TC-CLOSE-0222", t_paper, BOTH), ("TC-CLOSE-0223", t_recon, ("SCALP_V3",))):
    case(tc, fn, sids)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
