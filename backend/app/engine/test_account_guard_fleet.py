# backend/app/engine/test_account_guard_fleet.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-338) "No new trades today" in every core strategy: the REAL managers behind
# the REAL StrategyExecutor (the order layer's backstop included) on the Fleet's one Kite-shaped fake account.
# The state itself, the loss limit and "close everything" are in app/risk/test_account_guard.py; Icefield's
# second condor and Icarus' paper book in app/engine/ic/test_ic_account_guard.py.
#   TC-ACCG-0100  a new trade is refused before its first order; said once; the next day trades as usual
#   TC-ACCG-0101  set in the middle of an entry: the entry is finished, order for order
#   TC-ACCG-0102  a running trade: stop, adjustment buy, targets, exits, KILL are order for order the same
#   TC-ACCG-0103  the order layer alone (no gate in the strategy) refuses, and leaves nothing half open
#   TC-ACCG-0104  Velvet's flip: the exit goes through, the opposite trade does not open
#   TC-ACCG-0105…0108  Tigris 2: profit bank, noon buy, adjustment buy
#   TC-ACCG-0109  Timberwolf's weekend kicker, and its paper book in PAPER + LIVE mode
#   TC-ACCG-0110  PAPER trades as usual
#   TC-ACCG-0111  Scalp's signal slot is not left locked
#   TC-ACCG-0189  Tigris 2: both shorts of a profit bank are sold again, or neither
#   TC-ACCG-0190  Tomahawk: set between its hedge and its short sale, the entry is finished
#   TC-ACCG-0255…0258  the KILL button with its looks at the broker (kill_check.py) on strategies with several legs
#   TC-ACCG-0276, 0277  KILL in the same second as the strategy's own closing: Velvet, Timberwolf's weekend kicker
# Run:  python3 scripts/run_suites.py backend/app/engine/test_account_guard_fleet.py
import contextlib
import io
import itertools
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
HERE = Path(__file__).resolve().parent
for sub in ("", "tsg", "tma2"):
    sys.path.insert(0, str(HERE / sub))

import test_entry_reservation as ER                                   # noqa: E402  (HookKite)
import test_fleet_live as F                                           # noqa: E402
from app.engine.ic import ic_gtt_monitor as ICMON                     # noqa: E402
from app.engine.tma2 import tma2_gtt_monitor as T2MON                 # noqa: E402
from app.event_bus import inapp_events as EV                          # noqa: E402
from app.execution import broker_truth as BT                          # noqa: E402
from app.execution import kill_check as KC                            # noqa: E402
from app.execution import kill_switch as KS                           # noqa: E402
from app.execution import order_notes as ON                           # noqa: E402
from app.execution.execution_router import ExecutionRouter            # noqa: E402
from app.execution.strategy_executor import StrategyExecutor          # noqa: E402
from app.risk import account_guard as AG                              # noqa: E402
from app.utils import market_hours as MH                              # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, BELLS = [], []
CLOCK = [datetime(2026, 11, 13, 9, 20, tzinfo=IST)]                    # the Fleet's day, a Friday
SIDS = {"ic": "IC_V2", "ts": "TSG_V1", "t2": "TMA_V2", "vet": "VET_V1"}


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {str(detail)[:600]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def guard():
    """A new guard, nothing set, alerts collected."""
    MH._now_ist = lambda: CLOCK[0]
    CLOCK[0] = datetime(2026, 11, 13, 9, 20, tzinfo=IST)
    AG._reset_for_tests(Path(tempfile.mkdtemp(prefix="accg_f_")) / "account_guard.json")
    AG._spawn = lambda fn: fn()
    listen()


def listen():
    """Collect the bell (a harness that is built after this replaces it: call again)."""
    EV.record_alert = lambda code, msg="", severity="warning", strategy_id="", symbol="", mode="live": \
        BELLS.append((code, strategy_id, msg))
    BELLS.clear()


def facade(kite, sid):
    return StrategyExecutor(sid, build=lambda b: ExecutionRouter(kite), resolve=lambda: "ZERODHA", is_open=lambda: 0,
                            pin_path=Path(tempfile.mkdtemp(prefix="accg_pin_")) / "p.json")


def fleet(kite=None):
    guard()
    BT.reset_app_orders()
    f = quiet(F.Fleet, kite=kite or ER.HookKite(F.prices()))
    BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")                # a readable trade DB, no rows
    BT._REFUSED_SEEN.clear()
    f.ic.executor, f.ts.executor = facade(f.kite, "IC_V2"), facade(f.kite, "TSG_V1")
    f.t2.executor, f.vet.executor = facade(f.kite, "TMA_V2"), facade(f.kite, "VET_V1")
    f.icmon = ICMON.ICGTTMonitor(f.ic.executor, f.ic)
    f.t2mon = T2MON.TMA2GTTMonitor(f.t2.executor, f.t2)
    listen()
    return f


ENTER = {"ic": lambda f: f.ic_enter(), "ts": lambda f: f.ts_enter(), "t2": lambda f: f.t2_enter(), "vet": lambda f: f.vet_enter()}


def is_in(f, who):
    if who == "ic":
        g = f.ic.current_group()
        return g is not None and any(l.state == F.L_OPEN for l in g.legs.values())
    if who == "ts":
        return f.ts._core is not None and f.ts._core.state == F.D_OPEN
    return f.t2.group is not None if who == "t2" else f.vet.pos is not None


def refused_bells():
    return [b for b in BELLS if b[0] == "NO_NEW_TRADES" and "not opened" in b[2]]


# ── new trades ─────────────────────────────────────────────────────────────
def t_new_trade_refused():
    for who, sid in SIDS.items():
        f = fleet()
        AG.stop_new_trades("button")
        for i in range(3):                                             # the strategy tries again and again
            quiet(ENTER[who], f)
            if who == "t2":
                quiet(f.t2_enter, (13, 10 + 5 * i))
        check(f"TC-ACCG-0100 {sid}: a new trade is refused before its first order, no GTT, book flat",
              not f.kite.events and not f.kite.active_gtts() and not is_in(f, who), f.kite.events)
        rb = refused_bells()
        check(f"TC-ACCG-0100b {sid}: the user is told once, by the app's name, with the reason; no error message",
              len(rb) == 1 and rb[0][1] == sid and "set at 09:20 by the Stop button" in rb[0][2] and sid not in rb[0][2]
              and not f.crit, (BELLS, f.crit))
        check(f"TC-ACCG-0100c {sid}: nothing stays reserved", BT.LEDGER.reserved_since(sid) is None)
        # Monday: no leftover state blocks it
        CLOCK[0] = f.now = datetime(2026, 11, 16, 9, 20, tzinfo=IST)
        quiet(ENTER[who], f)
        check(f"TC-ACCG-0100d {sid}: the next trading day it trades as usual", is_in(f, who) and bool(f.kite.events), BELLS)


def t_lifted_same_day():
    f = fleet()
    AG.stop_new_trades("button")
    quiet(f.t2_enter)
    quiet(f.vet_enter)
    AG.allow_new_trades()
    quiet(f.t2_enter, (13, 5))
    quiet(f.vet_enter, 2000)
    check("TC-ACCG-0100e lifted the same day: Timberwolf and Velvet take their next signal", is_in(f, "t2") and is_in(f, "vet"))


def t_set_during_entry():
    for who, sid in SIDS.items():
        f = fleet()
        quiet(ENTER[who], f)
        want = list(f.kite.kinds())
        n = sum(1 for e in want if e[0] in ("BUY", "SELL"))
        got = []
        for at in range(1, n + 1):                                     # pressed right after the 1st, 2nd, … order
            f = fleet()
            seen = [0]

            def hook(sym, txn):
                seen[0] += 1
                if seen[0] == at:
                    AG.stop_new_trades("button")
            f.kite.on_order = hook
            quiet(ENTER[who], f)
            got.append(list(f.kite.kinds()) == want and is_in(f, who) and bool(AG.no_new_trades()) and not refused_bells())
        check(f"TC-ACCG-0101 {sid}: Stop pressed after order 1…{n} of its entry: the entry is finished, order for order",
              n >= 2 and all(got), (n, got))


# ── a running trade ────────────────────────────────────────────────────────
def day_of_exits(stop):
    """All four are in; then Icarus' stop with its adjustment buy, Tigris' KILL, Timberwolf's target, Velvet's exit."""
    f = fleet()
    ok = quiet(F.all_in, f)
    if stop:
        CLOCK[0] = CLOCK[0] + timedelta(hours=1)
        AG.stop_new_trades("loss")
    n0 = len(f.kite.events)
    quiet(_running, f)
    return ok, f, f.kite.kinds()[n0:]


def _running(f):
    k = f.kite
    k.set_px(F.S_IC_PE, 60.0)
    k.set_px(F.S_IC_CE, 140.0)                                         # above Icarus' stop: its GTT fires at Zerodha
    f.ic_sweep()
    f.ic.process_due(int(time.time()) + 61)                            # partner to cost, adjustment bought
    f.vet_exit()
    f.t2.kill_close(f.ts_of(13, 30))
    f.ts.kill_all()


def t_running_trade():
    ok1, f1, a = day_of_exits(False)
    ok2, f2, b = day_of_exits(True)
    check("TC-ACCG-0102 setup: all four strategies are in", ok1 and ok2)
    adj = [l for i, l in f2.ic_legs().items() if i.endswith("A")]
    check("TC-ACCG-0102b Icarus' stop still buys its adjustment leg", len(adj) == 1 and adj[0].state == F.L_OPEN,
          (list(f2.ic_legs()), BELLS))
    check("TC-ACCG-0102c stops, adjustment buy, exits and KILL: the broker sees the same orders with and without the state",
          a == b and len(b) >= 8, (a, b))
    check("TC-ACCG-0102d the exited strategies are out", not is_in(f2, "vet") and not is_in(f2, "t2") and not is_in(f2, "ts"))
    good, why = f2.audit_quiet()
    check("TC-ACCG-0102e broker and books agree, nothing refused", good and not refused_bells(), (why, BELLS))
    quiet(f2.flatten_all)
    check("TC-ACCG-0102f end of day: flat", not {s: q for s, q in f2.kite.net.items() if q}, f2.kite.net)


def t_backstop_alone():
    """The gate inside the strategy is switched off: guard_open() is what stands in the way."""
    real = AG.refuse
    AG.refuse = lambda *a, **k: None
    try:
        for who, sid in SIDS.items():
            f = fleet()
            CLOCK[0] = CLOCK[0] - timedelta(minutes=5)
            AG.stop_new_trades("button")
            quiet(ENTER[who], f)
            check(f"TC-ACCG-0103 {sid}: the order layer alone refuses it; nothing is left open or resting",
                  not is_in(f, who) and not {s: q for s, q in f.kite.net.items() if q} and not f.kite.open_orders()
                  and not [e for e in f.kite.events if e[0] in ("BUY", "SELL")], f.kite.events)
            check(f"TC-ACCG-0103b {sid}: and says so once", len(refused_bells()) == 1, BELLS)
    finally:
        AG.refuse = real


def t_velvet_flip():
    f = fleet()
    quiet(f.vet_enter)
    AG.stop_new_trades("button")
    quiet(f.vet_exit)
    quiet(f.vet.on_decision, {"action": F.ENTER, "side": "PE", "bar_ts": 2000, "condition": 1}, ts=2000)
    check("TC-ACCG-0104 Velvet: the exit goes through, the opposite trade does not open",
          f.vet.pos is None and not {s: q for s, q in f.kite.net.items() if q} and len(refused_bells()) == 1, (f.kite.net, BELLS))


def t_checks_never_block():
    """A fault in the check itself never stops trading."""
    f = fleet()
    AG.stop_new_trades("button")
    AG._S["state"]["day"] = "not a date"
    quiet(f.vet_enter)
    check("TC-ACCG-0104b a fault inside the check: trading goes on", f.vet.pos is not None)
    f = fleet()
    real, AG.refuse_order = AG.refuse_order, lambda *a: 1 / 0
    try:
        quiet(f.vet_enter)
    finally:
        AG.refuse_order = real
    check("TC-ACCG-0104c the same at the order layer", f.vet.pos is not None)


# ── Tigris 2 ───────────────────────────────────────────────────────────────
def t_tigris2():
    import test_tsg_v2_live as H
    import test_tsg_v2_landing_alerts as LA

    def t2_day(mode="LIVE", **cfg):
        guard()
        BT.LEDGER.clear()
        CLOCK[0] = datetime(2026, 12, 16, 9, 20, tzinfo=IST)
        m, kite, _ = quiet(H.setup, cfg_over=cfg)
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        m.executor = facade(kite, "TSG_V2")
        listen()
        m._ok = quiet(m.enter_day, H.chain(), mode=mode)
        return m, kite, H

    guard()
    # a new day
    BT.LEDGER.clear()
    CLOCK[0] = datetime(2026, 12, 16, 9, 10, tzinfo=IST)
    m, kite, _ = quiet(H.setup)
    m.executor = facade(kite, "TSG_V2")
    listen()
    AG.stop_new_trades("button")
    r = [quiet(m.enter_day, H.chain(), mode="LIVE") for _ in range(3)]
    check("TC-ACCG-0105 TSG_V2: today's trade is refused before its first order, told once",
          not any(r) and not kite.events and m._core is None and len(refused_bells()) == 1, (r, kite.events, BELLS))
    # the profit bank
    m, kite, _ = t2_day(mtm_bank_per_lot=1000)
    AG.stop_new_trades("loss")
    n0 = len(kite.events)
    kite.set_px(H.CE2, 74.0), kite.set_px(H.PE2, 72.0)
    for hh, mm in ((10, 0), (10, 1), (10, 2), (10, 30)):
        quiet(H.minute, m, hh, mm)
    L = m._core.legs
    check("TC-ACCG-0106 TSG_V2 profit bank: the shorts are bought back, nothing is sold again, the wings stay",
          m._ok and [e[0] for e in kite.kinds()[n0:]] == ["BUY", "BUY"] and "L1#1" not in L and not m._core.pending
          and L["L3"].state == H.L_OPEN and L["L4"].state == H.L_OPEN, (kite.kinds()[n0:], sorted(L), m._core.pending))
    check("TC-ACCG-0106b told once, no error state", len(refused_bells()) == 1 and m._core.state == H.D_OPEN, BELLS)
    quiet(m.square_off_all, "EOD")
    check("TC-ACCG-0106c the end of day closes the rest", kite.flat() and m._core.state == H.D_CLOSED)
    # the adjustment buy, after an IV stop and after the basket's stop
    for name, cfg in (("IV stop", {}), ("basket stop", {"mtm_sl_per_lot": 1000})):
        logs = []
        for stop in (False, True):
            m, kite, _ = t2_day(**cfg)
            if stop:
                AG.stop_new_trades("loss")
            if name == "IV stop":
                quiet(H._iv_stop, m, kite)
                quiet(H.minute, m, 10, 1)
            else:
                kite.set_px(H.CE2, 104.0)
                quiet(H.minute, m, 11, 0), quiet(H.minute, m, 11, 1)
            logs.append(kite.kinds())
        adj = [i for i, l in m._core.legs.items() if "ADJ" in i and l.state == H.L_OPEN]
        check(f"TC-ACCG-0107 TSG_V2: the adjustment buy after the {name} still lands, same orders as without the state",
              logs[0] == logs[1] and len(adj) == 1 and not refused_bells(), (logs, adj, BELLS))
        quiet(m.square_off_all, "EOD")
        check(f"TC-ACCG-0107b and is closed at the end of the day ({name})", kite.flat())
    # the noon buy
    for stop in (False, True):
        guard()
        LA.fresh("accg_noon")
        CLOCK[0] = datetime(2026, 12, 16, 9, 20, tzinfo=IST)
        spot = [24000.0]
        m, kite, _ = quiet(H.setup, cfg_over={
            "noon_buy": True, "noon_time": "12:00", "noon_move_pct": 0.25, "noon_cap": 120, "noon_stop_pct": 40, "noon_be_pct": 50,
            "noon_check": "13:30", "noon_min_mtm_per_lot": 2000, "wing_max_away": 3.5, "adj_sl_expiry_only": True})
        m.executor = facade(kite, "TSG_V2")
        listen()
        m.attach_spot_fn(lambda: spot[0])
        ch = H.chain()
        quiet(m.enter_day, ("2026-12-16", ch[1], ch[2]), mode="LIVE")
        if stop:
            AG.stop_new_trades("button")
        spot[0] = 23900.0
        n0 = len(kite.events)
        for mm in (0, 1, 2):
            quiet(H.minute, m, 12, mm)
        noon = m._core.legs.get("NOON")
        if not stop:
            check("TC-ACCG-0108 setup: without the state the noon buy happens", noon is not None and noon.state == H.L_OPEN)
        else:
            check("TC-ACCG-0108b TSG_V2: the noon buy is a new trade: not bought, told once, the strangle goes on",
                  noon is None and len(kite.events) == n0 and len(refused_bells()) == 1 and not m._core.pending
                  and m._core.legs["L1"].state == H.L_OPEN, (noon, kite.kinds()[n0:], BELLS))


# ── Timberwolf ─────────────────────────────────────────────────────────────
def t_timberwolf():
    import test_tma2_weekend_kicker_live as K
    from app.execution import broker_truth as BT_
    from app.risk import execution_modes as EM

    def one(stop):
        guard()
        CLOCK[0] = datetime(2026, 10, 30, 14, 0, tzinfo=IST)
        m, kite, ch = quiet(K.setup, mode="LIVE")
        BT_._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        kite._covers_short = lambda s: False
        m.executor = facade(kite, "TMA_V2")
        listen()
        quiet(K.enter, m, ch)
        if stop:
            AG.stop_new_trades("button")
        quiet(K.to_buy, m, ch)
        for mm in (17, 18, 19):
            quiet(m.on_minute, K.ist(K.FRI, 15, mm), None, ch)
        return m, kite
    m, _ = one(False)
    check("TC-ACCG-0109 setup: without the state the weekend kicker is bought", m.kick is not None and m.group is not None)
    m, kite = one(True)
    check("TC-ACCG-0109b Timberwolf's weekend kicker is a new trade: not bought, told once; the open spread stays",
          m.kick is None and not kite.net.get(K.KICK) and m.group is not None and len(refused_bells()) == 1, (m.kick, BELLS))
    # PAPER + LIVE: the paper book goes on by itself, as on a margin block
    real = EM.shadow_active
    EM.shadow_active = lambda sid: True
    try:
        for mode, want in (("PAPER_LIVE", True), ("LIVE", False)):
            guard()
            CLOCK[0] = datetime(2026, 10, 30, 14, 0, tzinfo=IST)
            m, kite, ch = quiet(K.setup, mode=mode)
            m.executor = facade(kite, "TMA_V2")
            AG.stop_new_trades("button")
            quiet(K.enter, m, ch)
            rows = K.rows(m)
            check(f"TC-ACCG-0109c {mode}: no broker order; the paper book {'trades the signal alone' if want else 'does not trade'}",
                  not kite.events and (bool(rows) and all(r['mode'] == 'PAPER' for r in rows)) == want and (m.group is not None) == want,
                  (kite.events, rows, K.ALERTS))
    finally:
        EM.shadow_active = real


def t_bank_together():
    """The two shorts of one profit bank are one sequence: both are sold again, or neither."""
    import test_tsg_v2_live as H

    class Hooked(H.FakeKite):
        hook = fail = None

        def _new_order(self, s, txn, qty, price, **k):
            if self.fail and txn == "SELL" and s[-2:] == self.fail and k.get("src", "APP") == "APP":
                raise RuntimeError("InputException: insufficient funds (test)")
            oid = super()._new_order(s, txn, qty, price, **k)
            if self.hook and k.get("src", "APP") == "APP":
                self.hook(s, txn)
            return oid

    def one(when=None, fail=None):
        guard()
        BT.LEDGER.clear()
        CLOCK[0] = datetime(2026, 12, 16, 9, 20, tzinfo=IST)
        m, kite, _ = quiet(H.setup, kite=Hooked(dict(H.PX)), cfg_over={"mtm_bank_per_lot": 1000})
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        m.executor = facade(kite, "TSG_V2")
        listen()
        quiet(m.enter_day, H.chain(), mode="LIVE")
        kite.set_px(H.CE2, 74.0), kite.set_px(H.PE2, 72.0)
        quiet(H.minute, m, 10, 0)
        n0 = len(kite.events)
        sold = []

        def hook(sym, txn):
            sold.append(sym)
            if len(sold) == when:
                AG.stop_new_trades("button")
        kite.hook, kite.fail = hook, fail
        if when == 0:
            AG.stop_new_trades("button")
        for mm in (1, 2, 3):
            quiet(H.minute, m, 10, mm)
        kite.hook = None
        out = [e[:2] for e in kite.kinds()[n0:]]
        return out, m, kite
    want, m, _ = one()
    check("TC-ACCG-0189 setup: without the state both shorts are sold again", [e[0] for e in want] == ["SELL", "SELL"], want)
    got, m, kite = one(when=1)
    check("TC-ACCG-0189b Stop pressed after the first of the two: the second is sold too, order for order as without the state",
          got == want and bool(AG.no_new_trades()) and not refused_bells(), (got, BELLS))
    check("TC-ACCG-0189c nothing stays reserved, and the next new trade is refused",
          BT.LEDGER.reserved_since("TSG_V2") is None and AG.refuse_order("TSG_V2", "SELL", "X") is not None)
    got, m, _ = one(when=0)
    check("TC-ACCG-0189d Stop pressed before: neither is sold, told once, nothing stays reserved",
          got == [] and len(refused_bells()) == 1 and not m._core.pending and BT.LEDGER.reserved_since("TSG_V2") is None, (got, BELLS))
    got, m, _ = one(when=1, fail="PE")
    check("TC-ACCG-0189e the broker refuses the second: as without the state, nothing stays reserved",
          got == one(fail="PE")[0] and BT.LEDGER.reserved_since("TSG_V2") is None, got)


def t_tomahawk():
    """Tomahawk buys its hedge, waits for the fill and then sells: Stop in between does not cut the entry in two."""
    from app.engine.tma import tma_trade_manager as TM1
    from app.engine.tma.tma_common import TMARepo
    TM1.record_alert = lambda *a, **k: None
    TM1.notify_critical = lambda *a, **k: None
    CE = sorted((s for s in F.prices() if s.endswith("CE")), key=lambda s: -F.prices()[s])
    SELL, HEDGE = CE[2], CE[-1]

    def one(when=None, dead=None, margin=None):
        guard()
        BT.reset_app_orders(), BT.LEDGER.clear()
        kite = ER.HookKite(F.prices())
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        BT._REFUSED_SEEN.clear()
        m = TM1.TMATradeManager({}, TMARepo(db_path=tempfile.mktemp(suffix=".db")), executor=facade(kite, "TMA_V1"))
        m._sleep, m._clock = kite.clock.sleep, kite.clock
        kite.fail_symbol = dead
        listen()
        n, seen = [0], []

        def hook(sym, txn):
            n[0] += 1
            seen.append(BT.LEDGER.snapshot())
            if n[0] == when:
                AG.stop_new_trades("button")
        kite.on_order = hook
        if when == 0:
            AG.stop_new_trades("button")
        ts = int(CLOCK[0].timestamp())
        snap = {**m._cfg_snapshot(), "mode": "LIVE", "lot_size": 65, "sell_lots": 1, "buy_lots": 1, "margin_guard": bool(margin)}
        m._margin_ok = lambda *a: (margin and margin(), True)[1]
        m.pending = {"sig": {"ts": ts, "side": "PE", "cond": "E1", "spot": 25000.0}, "fill_ts": ts, "snap": snap,
                     "sell_symbol": SELL, "hedge_symbol": HEDGE, "hedge_fallback": False}
        ch = types.SimpleNamespace(candle=lambda s, t: {"close": kite.px[s]}, meta=lambda s: {"token": 1, "strike": 1, "expiry": "2026-11-17"})
        quiet(m._complete_pending, ch)
        return m.group is not None, list(kite.kinds()), kite, seen
    ok, want, _, seen = one()
    check("TC-ACCG-0190 setup: without the state Tomahawk buys the hedge, then sells",
          ok and [e[:2] for e in want][:2] == [("BUY", HEDGE), ("SELL", SELL)], want)
    ok, got, _, _ = one(when=1)
    check("TC-ACCG-0190b Stop pressed after the hedge: the short is sold too, order for order as without the state",
          ok and got == want and not refused_bells(), (got, BELLS))
    check("TC-ACCG-0190c nothing stays reserved afterwards", BT.LEDGER.reserved_since("TMA_V1") is None)
    ok, got, kite, _ = one(when=0)
    check("TC-ACCG-0190d Stop pressed before: no order at all, told once", not ok and got == [] and len(refused_bells()) == 1, (got, BELLS))
    ok, got, _, _ = one(margin=lambda: AG.stop_new_trades("button"))
    check("TC-ACCG-0190g Stop pressed during the margin question, before the first order: no order", not ok and got == [], got)
    ok, got, kite, _ = one(dead=SELL)
    check("TC-ACCG-0190e the short is refused by the broker: the hedge is sold back, nothing stays reserved",
          not ok and not any(kite.net.values()) and BT.LEDGER.reserved_since("TMA_V1") is None, (got, kite.net))
    check("TC-ACCG-0190f the other strategies see each contract of it from its own order on, as before",
          seen[:2] == [{"TMA_V1": {HEDGE: 65}}, {"TMA_V1": {HEDGE: 65, SELL: -65}}], seen)


# ── KILL and its looks at the broker ───────────────────────────────────────
class RawKite(ER.HookKite):
    """Also has the broker's list as it is: what is flat stays in it, with today's bought and sold."""

    def get_positions_raw_or_none(self):
        with self._lk:
            day = {}
            for o in self.orders:
                b, s = day.get(o["tradingsymbol"], (0, 0))
                n = o["filled_quantity"]
                day[o["tradingsymbol"]] = (b + n, s) if o["transaction_type"] == "BUY" else (b, s + n)
            return {"net": [{"tradingsymbol": x, "exchange": "NFO", "quantity": b - s, "day_buy_quantity": b, "day_sell_quantity": s}
                            for x, (b, s) in day.items()], "day": []}


@contextlib.contextmanager
def kill_button(f, looks=True):
    """kill_switch.kill() and its own adapters on this fleet. The strategies' books are what they say they hold."""
    from app.engine.ic import ic_runtime
    from app.engine.tma2 import tma2_selection_loop as T2S
    from app.engine.vet import vet_selection_loop as VS
    now, flips = [time.monotonic() + 1], []
    keep = [(m, n, getattr(m, n)) for m, n in (
        (ic_runtime, "get_ic_manager"), (T2S, "get_manager"), (VS, "get_manager"), (KS, "_mode"), (KS, "_flip_to_paper"), (KS, "_checked"),
        (KS, "_ADAPTERS"), (KS, "_VERIFIERS"), (KS, "_sleep"), (KS, "_spawn"), (KC, "_ex"), (KC, "_legs"), (KC, "_own_lots"), (KC, "_clock"),
        (KC, "_sleep"), (ON, "_clock"), (KS, "_clock"), (BT, "_db_sids"))]

    def pause(s):
        now[0] += s
        time.sleep(0.002)
    ic_runtime.get_ic_manager = lambda sid: f.ic if sid == "IC_V2" else None
    T2S.get_manager, VS.get_manager = (lambda: f.t2), (lambda: f.vet)
    KS._mode, KS._flip_to_paper = (lambda s: "PAPER" if s in flips else "LIVE"), (lambda s: (flips.append(s), True)[1])
    KS._ADAPTERS = {**KS._ADAPTERS, "TSG_V1": lambda: f.ts.kill_all()}
    KS._VERIFIERS = {**KS._VERIFIERS, "TSG_V1": lambda: KS._v_tsg_mgr(f.ts, "TSG_V1")}
    KS._sleep, KS._spawn = pause, lambda fn: None
    if not looks:
        KS._checked = lambda name, sid, default: default
    KC._ex = lambda sid: ExecutionRouter(f.kite)
    KC._legs = lambda *sids: [(s, sid, q) for sid, v in BT.LEDGER.snapshot().items() if sid in sids for s, q in v.items()]
    KC._own_lots, KC._sleep = dict, pause
    KC._clock = ON._clock = KS._clock = lambda: now[0]
    BT._db_sids = lambda: list(SIDS.values())
    KC._reset_for_tests()
    try:
        yield types.SimpleNamespace(kill=lambda sid: quiet(KS.kill, sid), now=now, flips=flips)
    finally:
        for m, n, v in keep:
            setattr(m, n, v)


def t_kill_in_every_order():
    """All four share contracts: two are short the same strike, three are long the same wing."""
    bad, waits, orders = [], [], 0
    for perm in itertools.permutations(SIDS.items()):
        logs = []
        for looks in (False, True):
            ON._reset_for_tests()
            f = fleet(RawKite(F.prices()))
            if not quiet(F.all_in, f):
                bad.append(f"{perm}: not all in")
            n0, stay = len(f.kite.events), dict(SIDS)
            with kill_button(f, looks) as b:
                for who, sid in perm:
                    stay.pop(who)
                    before = {s: v for s, v in BT.LEDGER.snapshot().items() if s in stay.values()}
                    b.now[0] += 60
                    t0 = b.now[0]
                    r = b.kill(sid)
                    waits.append(b.now[0] - t0)
                    now = {s: v for s, v in BT.LEDGER.snapshot().items() if s in stay.values()}
                    if not r["ok"] or r["left"] or (looks and not r["checked"]) or sid not in b.flips:
                        bad.append(f"{[p[1] for p in perm]} {sid}: {r}")
                    if before != now or sid in BT.LEDGER.snapshot():
                        bad.append(f"{[p[1] for p in perm]} {sid}: the others hold {now}, before {before}")
            if any(f.kite.net.values()) or f.kite.active_gtts() or f.kite.open_orders():
                bad.append(f"{[p[1] for p in perm]}: left at the broker {f.kite.net}")
            logs.append(f.kite.kinds()[n0:])
        orders += len(logs[1])
        if logs[0] != logs[1]:
            bad.append(f"{[p[1] for p in perm]}: other orders with the looks: {logs}")
    check("TC-ACCG-0255 KILL on Icarus, Tigris, Timberwolf and Velvet in all 24 orders: each closes its own legs, the others keep theirs, "
          "nothing is reported as left, and the broker gets the same orders as without the looks", not bad and orders > 200, bad[:4] or orders)
    check("TC-ACCG-0255b and the looks make nobody wait", max(waits) == 0, max(waits))


def t_kill_in_an_entry():
    """KILL is pressed while the strategy is sending the legs of its entry."""
    for who, sid in SIDS.items():
        n, got = 0, []
        while True:
            n += 1
            ON._reset_for_tests()
            f, box, at = fleet(RawKite(F.prices())), [], [0]
            with kill_button(f) as b:
                started = threading.Event()
                real = KC.before

                def before(s):
                    started.set()
                    return real(s)

                def hook(sym, txn):
                    at[0] += 1
                    if at[0] == n:
                        t = threading.Thread(target=lambda: box.append(KS.kill(sid)))      # (its prints: the main thread's redirect)
                        t.start()
                        box.append(t)
                        started.wait(5)
                        time.sleep(0.01)
                KC.before, f.kite.on_order = before, hook
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        ENTER[who](f)
                        if box:
                            box[0].join(20)
                    if not box:
                        break                                          # the entry has fewer orders than that
                finally:
                    KC.before, f.kite.on_order = real, None
            r = box[1] if len(box) > 1 else {}
            got.append(r.get("ok") is True and not r.get("left") and not any(f.kite.net.values()) and not f.kite.active_gtts()
                       and not f.kite.open_orders() and BT.LEDGER.reserved_since(sid) is None and sid in b.flips or (r, f.kite.net, f.kite.kinds()))
        check(f"TC-ACCG-0256 {sid}: KILL after order 1…{n - 1} of its entry: the entry is finished, then all of it is closed, nothing is left",
              n > 2 and all(g is True for g in got), got)


def t_kill_names_what_is_left():
    f = fleet(RawKite(F.prices()))
    ON._reset_for_tests()
    quiet(F.all_in, f)
    with kill_button(f) as b:
        f.kite.manual(F.S_VT, "SELL", 65)                              # someone sells one more in Kite
        r = b.kill("TMA_V2")
    check("TC-ACCG-0257 a position that no strategy explains, on a contract that Velvet holds as well: the difference is named, once",
          r["ok"] is False and r["remaining"] == 0 and len(r["left"]) == 1 and f"SELL 65 {F.S_VT}" in r["left"][0] and "TMA_V2" in b.flips, r)
    f = fleet(RawKite(F.prices()))
    ON._reset_for_tests()
    quiet(F.all_in, f)
    with kill_button(f) as b:
        f.kite.positions_readable = f.kite.logged_in = False
        r = b.kill("VET_V1")
    check("TC-ACCG-0258 the broker cannot be reached: not closed, it stays LIVE, and its open legs are named",
          r["ok"] is False and "VET_V1" not in b.flips and any(F.S_VT in d for d in r["detail"]), r)


def t_velvet_closed_once():
    """KILL falls into the same second as Velvet's own closing (each minute it takes up one that is under way), and the other way round."""
    for first in ("KILL", "the strategy"):
        f = fleet(RawKite(F.prices()))
        ON._reset_for_tests()
        quiet(F.all_in, f)
        ts, net = int(CLOCK[0].timestamp()), dict(f.kite.net)
        held = dict(BT.LEDGER.snapshot()["VET_V1"])
        got, second = [], []
        with kill_button(f) as b:
            press = lambda: got.append(KS.kill("VET_V1"))
            jobs = (press, lambda: f.vet.retry_exit(ts)) if first == "KILL" else (lambda: f.vet.close_position("TREND FLIP", ts=ts), press)

            def hook(sym, txn):                                        # the first one's first order is out: now the second one begins
                if not second:
                    second.append(threading.Thread(target=jobs[1]))
                    second[0].start()
                    end = time.monotonic() + 5
                    while time.monotonic() < end and second[0].is_alive() and not (first != "KILL" and f.vet.frozen):
                        time.sleep(0.001)
                    time.sleep(0.02)
            n0, f.kite.on_order = len(f.kite.events), hook
            over = threading.Event()
            if first != "KILL":                                        # KILL's patience lasts as long as the strategy's own closing, however busy the computer
                KS._sleep = lambda s: over.wait(5)
            with contextlib.redirect_stdout(io.StringIO()):
                jobs[0]()
                over.set()
                second[0].join(20)
            f.kite.on_order = None
        orders = f.kite.kinds()[n0:]
        moved = {s: f.kite.net.get(s, 0) - net.get(s, 0) for s in {*net, *f.kite.net} if f.kite.net.get(s, 0) != net.get(s, 0)}
        check(f"TC-ACCG-0276 Velvet, {first} first: each of its two legs is closed once, and KILL says closed",
              moved == {s: -q for s, q in held.items()} and len(orders) == len(held) == 2 and f.vet.pos is None and got[0]["ok"] is True
              and not got[0]["left"], (orders, moved, got))


def t_kicker_sold_once():
    import test_tma2_weekend_kicker_live as K
    for first in ("its own sale", "KILL"):
        guard()
        CLOCK[0] = datetime(2026, 10, 30, 14, 0, tzinfo=IST)
        m, kite, ch = quiet(K.setup, mode="LIVE")
        BT._DB_BOOK.update(ts=1e18, who={}, bad=[], err="")
        kite._covers_short = lambda s: False
        m.executor = facade(kite, "TMA_V2")
        quiet(K.enter, m, ch)
        quiet(K.to_buy, m, ch)
        had, t = kite.net.get(K.KICK), K.ist(K.MON, 9, 20)
        jobs, second = [lambda: m._wk_step("exit", t, ch), lambda: m._wk_step("kill", t, ch)], []
        if first == "KILL":
            jobs.reverse()
        real = kite.place_market_sell

        def sell(*a, **k):
            if not second:
                second.append(threading.Thread(target=jobs[1]))
                second[0].start(), second[0].join(0.5)
            return real(*a, **k)
        kite.place_market_sell = sell
        with contextlib.redirect_stdout(io.StringIO()):
            jobs[0]()
            second[0].join(20)
        check(f"TC-ACCG-0277 Timberwolf's weekend kicker, {first} first, the other one in the same second: sold once",
              had == 65 and m.kick is None and kite.net.get(K.KICK) == 0 and [x for x, _ in kite.kinds(K.KICK)] == ["BUY", "SELL"], (had, m.kick, kite.kinds(K.KICK)))


# ── PAPER ──────────────────────────────────────────────────────────────────
def t_paper():
    f = fleet()
    AG.stop_new_trades("button")
    f.vet.mode = "PAPER"
    quiet(f.vet_enter)
    rows = [{"tradingsymbol": s, "instrument_type": s[-2:], "strike": int(s[10:15]), "instrument_token": 1000 + int(s[10:15])}
            for s in f.kite.px]
    ts = quiet(f.ts.enter_day, (F.EXP, rows, dict(f.kite.px)), mode="PAPER")
    picks = f.ic_enter.__func__
    real, f.ic.enter_day = f.ic.enter_day, lambda sel, mode="LIVE": real(sel, mode="PAPER")
    ic = quiet(picks, f)
    check("TC-ACCG-0110 PAPER is not affected: Icarus, Tigris and Velvet trade as usual, nothing at the broker",
          bool(ic) and bool(ts) and f.vet.pos is not None and not f.kite.events and not refused_bells(),
          (ic, ts, f.vet.pos, f.kite.events, BELLS))
    import test_tma2_weekend_kicker_live as K
    guard()
    AG.stop_new_trades("button")
    m, kite, ch = quiet(K.setup, mode="PAPER")
    listen()
    quiet(K.enter, m, ch)
    check("TC-ACCG-0110b nor Timberwolf", m.group is not None and not kite.events and not refused_bells(), BELLS)
    import test_tsg_v2_live as H
    guard()
    AG.stop_new_trades("button")
    m, kite, _ = quiet(H.setup, cfg_over={"mtm_bank_per_lot": 1000})
    listen()
    ok = quiet(m.enter_day, H.chain(), mode="PAPER")
    kite.set_px(H.CE2, 74.0), kite.set_px(H.PE2, 72.0)
    quiet(H.minute, m, 10, 0), quiet(H.minute, m, 10, 1)
    check("TC-ACCG-0110c nor Tigris 2, its profit bank included", ok and "L1#1" in m._core.legs and not kite.events
          and not refused_bells(), (sorted(m._core.legs), BELLS))


# ── Scalp ──────────────────────────────────────────────────────────────────
def t_scalp_slot():
    from app.trading import trade_state_manager as TSM
    import inspect
    src = inspect.getsource(TSM)
    parts = src.split('return self._skip("GLOBAL_TRADE_OFF", symbol, entry_price)')
    check("TC-ACCG-0111 both of Scalp's signal paths ask before the slot is locked",
          len(parts) == 3 and all('"NO_NEW_TRADES_TODAY"' in p.split("selection_locked = True")[0] for p in parts[1:]))


if __name__ == "__main__":
    for fn in (t_new_trade_refused, t_lifted_same_day, t_set_during_entry, t_running_trade, t_backstop_alone, t_velvet_flip,
               t_checks_never_block, t_tigris2, t_bank_together, t_timberwolf, t_tomahawk, t_kill_in_every_order,
               t_kill_in_an_entry, t_kill_names_what_is_left, t_velvet_closed_once, t_kicker_sold_once, t_paper, t_scalp_slot):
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
    print("\nALL ACCOUNT GUARD FLEET CHECKS PASSED")
