# test_margin_check.py
# ── MARGIN_CHECK_20261224 ── (TD-341) Velvet, Tigris and Tigris 2 ask the broker whether the
# whole basket is affordable BEFORE the first order of a new LIVE position. Until now a
# shortfall showed in the middle of the basket: some legs bought, one rejected, all sold again.
# The managers run for real against the live-account harness; the oracle is the order log.
#   PYTHONPATH=backend python3 backend/app/engine/test_margin_check.py
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/app/engine")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_fleet_live as F                                    # noqa: E402
import test_tigris_entry_crash as C                            # noqa: E402
from app.config import strategy_loader as SL                   # noqa: E402
from app.engine.ic import ic_group_manager as ICM              # noqa: E402
from app.engine.vet.vet_live_core import ENTER, EXIT, FLIP     # noqa: E402
from app.execution import broker_truth as BT                   # noqa: E402
from app.execution import strategy_executor as SE              # noqa: E402
from app.execution.execution_router import ExecutionRouter     # noqa: E402
try:
    from app.execution import margin_check as MC               # noqa: E402
except ImportError:                                            # the code before this change
    MC = None

LOAD = SL._load_strategy_config_ex_uncached                    # the harness replaces the public readers
# A refusal looks twice, half a second apart. Only the cases about that pause (0009, 0010) wait for it.
SECOND_LOOK = MC.SECOND_LOOK_S if MC else None
if MC:
    MC.SECOND_LOOK_S = 0.01
PASSED, FAILS = [0], []
quiet, World, NAME, SIDS = C.quiet, C.World, C.NAME, C.SIDS
# Shipped OFF (Anbu, 24 Dec 2026). The parts below test the check itself, so they run with the switch ON; what a user gets
# without touching it is 0038, 0054 and 0060 to 0062, on SHIPPED.
SHIPPED = json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS))


SWITCH = [True]                                                # what every new test account is given; None = as shipped
_fleet_init = F.Fleet.__init__


def _init(self, *a, **kw):
    _fleet_init(self, *a, **kw)
    self.vet.cfg["margin_guard"] = SHIPPED["VET_V1"]["margin_guard"] if SWITCH[0] is None else SWITCH[0]
    F.TS.load_strategy_config("TSG_V1")["margin_guard"] = SHIPPED["TSG_V1"]["margin_guard"] if SWITCH[0] is None else SWITCH[0]


F.Fleet.__init__ = _init


def switch(on=None):
    SWITCH[0] = on
HANG = threading.Event()                                       # set at the end: lets the hung calls go
LAKH = 100_000


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


class Broker:
    """The broker's margin answer as a case wants it. Notes every question: the basket
    asked about and how many orders had gone out by then."""

    def __init__(self, k, fn=None):
        self.k, self.asked = k, []
        self.fn = fn or (lambda basket: {"required": 1 * LAKH, "available": 10 * LAKH})
        k.get_basket_margin = self

    def __call__(self, basket):
        self.asked.append(([(b["transaction_type"], b["symbol"][-7:], b["qty"]) for b in basket],
                           len(self.k.orders)))
        return self.fn(basket)


def says(required, available, **more):
    return lambda basket: {"required": required, "available": available, **more}


def boom(basket):
    raise RuntimeError("the margin service is down")


def hang(basket):
    HANG.wait(30)
    return {"required": 9 * LAKH, "available": 1}


BAD_ANSWERS = [("the call fails", boom), ("the answer is None", lambda b: None), ("the answer is empty", lambda b: {}),
               ("the answer is text", lambda b: "busy"), ("the numbers are missing", says(None, None)),
               ("the numbers are not numbers", says("n/a", "n/a")), ("the call never comes back", hang)]


class limit:
    """The check's own time limit, shortened for the cases that wait for it."""

    def __init__(self, s):
        self.s = s

    def __enter__(self):
        if MC:
            self.old, MC.LIMIT_S = MC.LIMIT_S, self.s

    def __exit__(self, *a):
        if MC:
            MC.LIMIT_S = self.old


# ═══ the rule itself ═══════════════════════════════════════════════════════════════════════
class Ex:
    def __init__(self, fn):
        self.n, self.fn = 0, fn

    def get_basket_margin(self, basket):
        self.n += 1
        return self.fn(basket)


def ask(fn, cfg=None, ex=None):
    log = []
    ex = ex or Ex(fn)
    t0 = time.monotonic()
    r = MC.shortfall(ex, [{"symbol": "S", "qty": 65, "transaction_type": "SELL"}], {"margin_guard": True, **(cfg or {})}, tag="[T]", log=log.append)
    return r, log, getattr(ex, "n", None), time.monotonic() - t0


def rule():
    if MC is None:
        check("0001 the shared margin check exists (app/execution/margin_check.py)", False, "no such module")
        return
    # TC-MARGC-0001
    r, log, n, _ = ask(says(100_000, 105_000))
    check("0001 enough margin: go on, asked once, one log line with required, headroom and available",
          r is None and n == 1 and len(log) == 1 and all(x in log[0] for x in ("100000", "105000", "headroom", "available")),
          f"{r} {n} {log}")
    # TC-MARGC-0002
    r, log, n, _ = ask(says(100_000, 104_999))
    check("0002 a shortfall the broker confirms (5 percent headroom not covered): refused, with the three numbers",
          r and all(x in r for x in ("100,000", "105,000", "104,999")) and len(log) == 1, f"{r} {log}")
    # TC-MARGC-0003 the same decision as Icarus's own check, number for number
    ic = ICM.ICGroupManager.__new__(ICM.ICGroupManager)
    ic.strategy_id = "IC_V2"

    class _L:
        symbol, qty, is_short = "S", 65, True

    class _Core:
        legs = {"L1": _L}
    diff = []
    for req in (0, 1, 100_000, 103_690, 126_373, 141_738, None, -5):
        for avl in (0, 1, 99_999, 100_000, 104_999.99, 105_000, 136_993.10, 137_544, 143_000, None, -5):
            for cfg in ({}, {"margin_buffer_pct": 0}, {"margin_buffer_pct": 5}, {"margin_buffer_pct": 12.5},
                        {"margin_buffer_pct": "x"}, {"margin_buffer_pct": None}, {"margin_buffer_pct": -3},
                        {"margin_guard": False}, {"margin_guard": True}):
                ic.executor = Ex(says(req, avl))
                a, b = quiet(ic._margin_ok, _Core, cfg), ask(says(req, avl), cfg)[0] is None
                if a != b:
                    diff.append((req, avl, cfg, a, b))
    check("0003 the same decision as Icarus's own check on every combination of required, available and headroom",
          not diff, diff[:4])
    # TC-MARGC-0004
    bad = []
    with limit(0.15):
        for what, fn in BAD_ANSWERS:
            r, log, _, took = ask(fn)
            if r is not None or len(log) != 1 or "goes on" not in log[0] or took > 3:
                bad.append((what, r, log, round(took, 2)))
    check("0004 an error, a missing or unusable answer, or no answer in time: go on, and the log says why", not bad, bad)
    # TC-MARGC-0005
    r, log, _, took = ask(hang)
    check("0005 the broker is waited for 2 seconds, never longer", r is None and MC.LIMIT_S == 2.0 and 1.9 <= took <= 4,
          f"{r} {MC.LIMIT_S} {took:.2f}")
    # TC-MARGC-0006
    got = [ask(None, ex=x)[:2] for x in (object(), ExecutionRouter(object()))]
    check("0006 an account whose app has no margin read (Angel One): go on, and the log says so",
          all(r is None and len(log) == 1 for r, log in got), got)
    # TC-MARGC-0007
    ex = Ex(says(9 * LAKH, 1 * LAKH))
    r, log, n, _ = ask(None, {"margin_guard": False}, ex)
    MC.shortfall(ex, [{"symbol": "S", "qty": 65, "transaction_type": "SELL"}], {}, tag="[T]", log=log.append)
    check("0007 switched off, or never set: the broker is not asked", r is None and n == 0 and ex.n == 0 and not log,
          f"{r} {n} {ex.n} {log}")
    # TC-MARGC-0008
    a = ask(says(2 * LAKH, 0.5 * LAKH, net=12 * LAKH))
    b = ask(says(2 * LAKH, 0.5 * LAKH, net=1 * LAKH))
    check("0008 margin from pledged holdings counts: refused only when the broker's own free margin is short too",
          a[0] is None and b[0] and "available ₹100,000" in b[0], f"{a[0]} | {b[0]}")
    # TC-MARGC-0009
    MC.SECOND_LOOK_S = SECOND_LOOK
    seq = iter([says(1 * LAKH, 20_000), says(1 * LAKH, 1.2 * LAKH)])
    r, log, n, took = ask(lambda basket: next(seq)(basket))
    check("0009 short at the first look, enough half a second later (our own closing order was just booked): go on",
          r is None and n == 2 and 0.5 <= took < 2 and len(log) == 1, f"{r} n={n} {took:.2f} {log}")
    # TC-MARGC-0010
    seq2 = iter([says(1 * LAKH, 20_000), hang])
    with limit(0.8):
        r, log, n, took = ask(lambda basket: next(seq2)(basket))
    MC.SECOND_LOOK_S = 0.01
    check("0010 short at the first look and no second answer in time: refused on the first, inside the time limit",
          bool(r) and n == 2 and took < 3 and len(log) == 1, f"{r} n={n} {took:.2f} {log}")
    # TC-MARGC-0011  the app's real account facade and router, only the account's own executor is a stand-in
    kite, bound = Ex(says(2 * LAKH, 1 * LAKH)), ["ANGELONE"]
    old, SE._alert = SE._alert, lambda *a, **kw: None
    try:
        real = SE.StrategyExecutor("VET_V1", build=lambda b: ExecutionRouter(kite if b == "ZERODHA" else object()),
                                   resolve=lambda: bound[0], is_open=lambda: 0,
                                   pin_path=Path(tempfile.mkdtemp(prefix="margpin_")) / "pin.json")
        angel = ask(None, ex=real)[0]
        bound[0] = "ZERODHA"                                   # switched in Settings, nothing open
        switched = ask(None, ex=real)[0]
    finally:
        SE._alert = old
    check("0011 the account asked is the one the next order will use, also right after a switch in Settings",
          angel is None and bool(switched) and kite.n == 2 and real.broker == "ZERODHA", f"{angel} {switched} {kite.n}")


# ═══ Velvet ════════════════════════════════════════════════════════════════════════════════
class Vet:
    """Velvet alone on the live-account harness. b = the broker's margin answers."""

    def __init__(self, old=None, mode="LIVE", fn=None, **cfg):
        C._DB[0] = old.db if old else Path(tempfile.mkdtemp(prefix="marg_")) / "app.db"
        self.db = C._DB[0]
        if old is None:
            BT.reset_app_orders()
        self.f = F.Fleet(**({"kite": old.k, "tmp": old.f.tmp, "restore": True} if old else {}))
        BT._DB_BOOK["ts"] = 0.0
        self.k, self.m = self.f.kite, self.f.vet
        self.b = Broker(self.k, fn or (old.b.fn if old else None))
        self.m.mode = mode
        self.m.cfg.update(cfg)
        self.ts = old.ts if old else self.f.ts_of(10, 0)
        if old is not None:
            quiet(self.m.resume_from_db)

    def bar(self, action, side="CE", minutes=5):
        """One completed 5-minute bar and what the signal engine asks for."""
        self.ts += minutes * 60
        return quiet(self.m.on_decision, {"action": action, "side": side, "bar_ts": self.ts, "condition": -1}, ts=self.ts)

    def orders(self):
        return [[o["transaction_type"], o["tradingsymbol"], o["quantity"], o["price"], o["average_price"], o["status"]]
                for o in self.k.orders]

    def told(self):
        """(bell, phone) alerts about margin."""
        bell = [(a, kw) for a, kw in self.f.sent["alerts"] if a and "MARGIN" in str(a[0])]
        phone = [a[0] for n, a, kw in self.f.sent["telegram"] if n == "notify_critical" and "margin" in str(a[0]).lower()]
        return bell, phone

    def lines(self, word="[MARGIN]"):
        return [m for m in self.f.sent["audit"] if word in str(m)]


# Recorded from the code at 4f4e386b (before this change) with vet_day() below.
GOLDEN_VET = [
    ["BUY", "NIFTY26N1726100CE", 130, 4.65, 4.6, "COMPLETE"],
    ["SELL", "NIFTY26N1725050CE", 130, 196.0, 200.0, "COMPLETE"],
    ["BUY", "NIFTY26N1725050CE", 130, 202.0, 200.0, "COMPLETE"],
    ["SELL", "NIFTY26N1726100CE", 130, 4.55, 4.6, "COMPLETE"],
    ["BUY", "NIFTY26N1724100PE", 130, 4.75, 4.7, "COMPLETE"],
    ["SELL", "NIFTY26N1725150PE", 130, 200.9, 205.0, "COMPLETE"],
    ["BUY", "NIFTY26N1725150PE", 130, 207.05, 205.0, "COMPLETE"],
    ["SELL", "NIFTY26N1724100PE", 130, 4.65, 4.7, "COMPLETE"],
]


def vet_day(fn=None, **kw):
    """Enter the call side, flip to the put side, exit."""
    v = Vet(fn=fn, **kw)
    v.bar(ENTER, "CE")
    v.bar(FLIP, "PE")
    v.bar(EXIT, "PE")
    return v


def velvet():
    pair_ce = [("BUY", "26100CE", 130), ("SELL", "25050CE", 130)]
    pair_pe = [("BUY", "24100PE", 130), ("SELL", "25150PE", 130)]
    short = says(1 * LAKH, 90_000)
    # TC-MARGC-0020
    v = vet_day()
    check("0020 Velvet, enough margin: an entry, a flip and an exit send exactly the orders they did before",
          v.orders() == GOLDEN_VET, f"{v.orders()}")
    # TC-MARGC-0021
    check("0021 …the broker is asked once per new position, about the sold option and its wing, before the first order",
          v.b.asked == [(pair_ce, 0), (pair_pe, 4)] and len(v.lines()) == 2, f"{v.b.asked} {v.lines()}")
    # TC-MARGC-0022
    v = Vet(fn=short)
    got = [v.bar(ENTER) for _ in range(4)]
    bell, phone = v.told()
    check("0022 Velvet, margin short: no order at all, nothing held, nothing booked, on any of four bars",
          got == [None] * 4 and not v.k.orders and v.m.pos is None and not v.m.repo.open_group("LIVE")
          and not v.k.gtts and v.m._day_entries == 0 and not v.m.frozen, f"{got} {v.orders()} {v.m.pos}")
    # TC-MARGC-0023
    check("0023 …one alert for the day (the bell, as an error, and the phone), with the numbers; the log has every bar",
          len(bell) == 1 and len(phone) == 1 and bell[0][1].get("severity") == "error"
          and all(x in bell[0][0][1] for x in ("100,000", "105,000", "90,000")) and len(v.lines()) == 4
          and phone[0].get("strategy_id") == "VET_V1", f"{bell} {phone} {v.lines()}")
    # TC-MARGC-0024
    check("0024 …and the contracts are free for the other strategies at once",
          not BT.LEDGER._claims.get("VET_V1") and not BT.LEDGER._reserved.get("VET_V1"),
          f"{BT.LEDGER._claims} {BT.LEDGER._reserved}")
    # TC-MARGC-0025
    v.b.fn = says(1 * LAKH, 2 * LAKH)
    v.bar(ENTER)
    check("0025 …the money arrives: the next 5-minute bar enters, and only this entry counts for the day",
          v.m.pos is not None and len(v.k.orders) == 2 and v.m._day_entries == 1
          and v.orders() == GOLDEN_VET[:2], f"{v.orders()} n={v.m._day_entries}")
    # TC-MARGC-0026
    v = Vet(fn=short)
    v.bar(ENTER)
    v.bar(ENTER)
    v.bar(ENTER, minutes=24 * 60)
    check("0026 …short again the next day: one new alert", len(v.told()[0]) == 2, v.told()[0])
    # TC-MARGC-0027
    bad = []
    with limit(0.15):
        for what, fn in BAD_ANSWERS:
            v = vet_day(fn=fn)
            if v.orders() != GOLDEN_VET or v.told() != ([], []):
                bad.append((what, v.orders(), v.told()))
    check("0027 Velvet, no usable margin answer (error, None, empty, text, no answer in time): trades exactly as before",
          not bad, bad[:1])

    # the flip: the account has money for ONE Velvet position, the open one blocks it
    def one_position(k, late=0):
        state = {"late": late}

        def fn(basket):
            blocked = 1 * LAKH if any(q < 0 for q in k.net.values()) else 0
            if not blocked and state["late"] and k.orders:
                state["late"] -= 1
                blocked = 1 * LAKH                             # the closing order is not in the balance yet
            return {"required": 1 * LAKH, "available": 1.2 * LAKH - blocked}
        return fn
    for case, late in (("0028 a flip on an account with money for one position: the old side is closed first, its margin is "
                        "free again, the new side is opened", 0),
                       ("0029 …also when the balance shows the closed position a moment late", 1)):
        # TC-MARGC-0028 / 0029
        v = Vet()
        v.b.fn = one_position(v.k, late)
        v.bar(ENTER, "CE")
        r = v.bar(FLIP, "PE")
        check(case, r["opened"] is True and v.orders() == GOLDEN_VET[:6] and v.told() == ([], [])
              and v.b.asked[1][1] == 4, f"{r} {v.orders()} {v.b.asked}")
    # TC-MARGC-0030
    v = Vet()
    v.bar(ENTER, "CE")
    v.b.fn = short
    r = v.bar(FLIP, "PE")
    n_closed = len(v.k.orders)
    v.bar(ENTER, "PE")
    check("0030 a flip with no money for the new side: the old side is closed as always, nothing new is opened, one alert",
          r["closed"] and r["opened"] is False and v.orders() == GOLDEN_VET[:4] and n_closed == 4
          and v.m.pos is None and v.k.flat() and len(v.told()[0]) == 1, f"{r} {v.orders()}")
    # TC-MARGC-0031
    v = Vet()
    v.bar(ENTER, "CE")
    n = len(v.b.asked)
    v.k.logged_in = False                                      # the close cannot be done
    v.bar(FLIP, "PE")
    stuck = v.m.exit_pending
    v.k.logged_in = True
    quiet(v.m.retry_exit, v.ts + 60)
    v.b.fn = boom
    check("0031 a flip whose close is stuck opens nothing and asks nothing; finishing the close asks nothing either",
          stuck and len(v.b.asked) == n and v.m.pos is None and v.k.flat(), f"{stuck} {v.b.asked} {v.k.net}")
    # TC-MARGC-0032
    v = Vet()
    v.bar(ENTER, "CE")
    n, v.b.fn = len(v.b.asked), hang
    t0 = time.monotonic()
    v.bar(EXIT, "CE")
    check("0032 an exit never asks for margin and never waits for it",
          len(v.b.asked) == n and v.k.flat() and time.monotonic() - t0 < 1 and v.orders()[2:] == GOLDEN_VET[2:4],
          f"{v.b.asked} {v.orders()}")
    # TC-MARGC-0033
    v = Vet(mode="PAPER", fn=short)
    v.bar(ENTER)
    check("0033 PAPER: the broker is not asked, the paper position opens",
          not v.b.asked and v.m.pos is not None and not v.k.orders and not v.told()[0], f"{v.b.asked} {v.m.pos}")
    # TC-MARGC-0034
    v = Vet(fn=short)
    v.m.cfg_reader = lambda: {"margin_guard": True}
    v.bar(ENTER)
    refused = v.m.pos is None and not v.k.orders
    v.m.cfg_reader = lambda: {"margin_guard": False}
    n = len(v.b.asked)
    v.bar(ENTER)
    check("0034 the switch in Settings is followed at the next entry, without a restart",
          refused and len(v.b.asked) == n and v.m.pos is not None, f"{refused} {v.b.asked}")
    # TC-MARGC-0035
    v = Vet(fn=short)
    v.bar(ENTER)
    v = Vet(old=v)
    held = v.m.pos
    v.bar(ENTER)
    still = len(v.k.orders)
    v.b.fn = says(1 * LAKH, 2 * LAKH)
    v.bar(ENTER)
    check("0035 the app restarts after a refusal: nothing is held, it asks again, and enters when the money is there",
          held is None and still == 0 and v.orders() == GOLDEN_VET[:2], f"{held} {still} {v.orders()}")
    # TC-MARGC-0036
    v = Vet(fn=short, hedge_max_premium=0.5)                   # no wing cheap enough
    v.bar(ENTER)
    check("0036 an entry that is skipped for another reason does not ask the broker",
          not v.b.asked and not v.k.orders and not v.told()[0], v.b.asked)
    # TC-MARGC-0037
    v = Vet(fn=short, hedge_enabled=False)
    v.bar(ENTER)
    check("0037 without a wing the sold option alone is checked",
          v.b.asked and all(a == (pair_ce[1:], 0) for a in v.b.asked) and not v.k.orders, f"{v.b.asked} {v.orders()}")
    # TC-MARGC-0038
    switch()
    try:
        v = vet_day(fn=short)
        check("0038 Velvet as shipped, the switch never touched: the broker is not asked, and the orders are exactly the ones "
              "before the update", not v.b.asked and v.orders() == GOLDEN_VET, f"{v.b.asked} {v.orders()}")
    finally:
        switch(True)


# ═══ Tigris and Tigris 2 ═══════════════════════════════════════════════════════════════════
def tick(w, ss):
    """The engine's step again, ss seconds into the same minute (it looks every 2 s in the window)."""
    w.now = w.f.now = C.AT(w.now.hour, w.now.minute, ss)
    quiet(w.eng._step, w.now)


def margin_told(w):
    return [a for a in w.alerts if "MARGIN" in str(a[1])]


def tigris():
    short = says(2 * LAKH, 1 * LAKH)
    basket = [("BUY", "24100PE", 130), ("BUY", "26100CE", 130), ("SELL", "24950PE", 130), ("SELL", "25300CE", 130)]
    for sid in SIDS:
        name = NAME[sid]
        made = []

        class Seen(World):                                     # golden() builds its own World
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self.b = Broker(self.k)
                made.append(self)
        real, C.World = C.World, Seen
        try:
            g = C.golden(sid)
        finally:
            C.World = real
        want = C.GOLDEN[sid]
        # TC-MARGC-0040
        check(f"0040 {name}, enough margin: the day sends the same orders and writes the same rows and state file as before",
              g["orders"] == want["orders"] and g["rows"] == want["rows"] and g["entered_keys"] == g["keys"] == C.KEYS
              and g["core_keys"] == want["core_keys"], f"{g['orders']}")
        # TC-MARGC-0041
        b = made[0].b
        check(f"0041 …{name} asks the broker once, about the full basket of four, before the first of its orders",
              len(b.asked) == 1 and sorted(b.asked[0][0]) == basket and b.asked[0][1] == 4, b.asked)
        # TC-MARGC-0042
        w = World(sid)
        w.b = Broker(w.k, short)
        w.step(9, 16)
        for ss in (7, 9, 11, 40):
            tick(w, ss)
        w.step(9, 17)
        check(f"0042 {name}, margin short: no order, nothing held, at any look inside the entry window",
              not w.sent() and not w.mine() and not w.open_rows() and len(w.b.asked) >= 6, f"{w.sent()} asked={len(w.b.asked)}")
        # TC-MARGC-0043
        told = margin_told(w)
        check(f"0043 …{name}: one alert, an error, with the numbers and what happens next",
              len(told) == 1 and len(w.alerts) == 1 and told[0][0] == "error"
              and all(x in told[0][2] for x in ("200,000", "210,000", "100,000", "No order", "skipped")), w.alerts)
        # TC-MARGC-0044
        check(f"0044 …{name}: nothing half-started is left: the day is not marked as entered, no state file, no "
              "contract kept from the other strategies",
              not w.m.latched_today() and w.m._core is None and w.m._entry_wip is None
              and not (w.f.tmp / f"{sid}_session.json").exists() and not BT.LEDGER._claims.get(sid)
              and not BT.LEDGER._reserved.get(sid) and not w.m.unfinished(),
              f"latched={w.m.latched_today()} core={w.m._core} claims={BT.LEDGER._claims}")
        # TC-MARGC-0045
        n = len(w.b.asked)
        w.b.fn = says(2 * LAKH, 9 * LAKH)
        w.step(9, 19)
        w.step(9, 20)
        check(f"0045 …{name}: the money comes after the entry window: the day is skipped, as for any missed entry",
              not w.sent() and len(w.b.asked) == n and len(w.alerts) == 1 and w.eng._late_alert_date == "2026-11-13",
              f"{w.sent()} {w.alerts}")
        # TC-MARGC-0046
        w = World(sid)
        w.b = Broker(w.k, short)
        w.step(9, 16)
        tick(w, 7)
        w.b.fn = says(2 * LAKH, 9 * LAKH)
        tick(w, 30)
        after = len(w.sent())
        tick(w, 32)
        w.step(9, 17)
        check(f"0046 {name}, the money comes inside the entry window: the four legs go in, once",
              after == 4 and len(w.sent()) == 4 and len(w.mine()) == 4 and w.m.has_open_day()
              and [r[0] for r in w.open_rows()] == ["L1", "L2", "L3", "L4"] and sorted(w.file()) == C.KEYS
              and len(margin_told(w)) == 1, f"{after} {len(w.sent())} {w.mine()} {w.alerts}")
        # TC-MARGC-0047
        bad = []
        with limit(0.15):
            for what, fn in BAD_ANSWERS:
                w = World(sid)
                w.b = Broker(w.k, fn)
                w.step(9, 16)
                sent = [[o["order_id"], o["transaction_type"], o["tradingsymbol"], o["quantity"], o["price"],
                         o["average_price"], o["status"], len(o["tag"])] for o in w.sent()]
                if sent != want["orders"][:4] or w.crit() or len(w.b.asked) != 1:
                    bad.append((what, sent, w.alerts))
        check(f"0047 {name}, no usable margin answer (error, None, empty, text, no answer in time): enters exactly as before",
              not bad, bad[:1])
        # TC-MARGC-0048
        w = World(sid)
        w.b = Broker(w.k, short)
        w.step(9, 16)
        w = w.restart()
        w.b = Broker(w.k, short)
        tick(w, 20)
        quiet_boot = not [m for m in w.crit() if "middle of today's entry" in m]
        none_yet = not w.sent()
        w.b.fn = says(2 * LAKH, 9 * LAKH)
        tick(w, 30)
        check(f"0048 {name}, the app restarts after a refusal: no half entry is found, it asks again and enters once the "
              "money is there", quiet_boot and none_yet and len(w.sent()) == 4 and len(w.mine()) == 4,
              f"{w.alerts} {none_yet} {len(w.sent())}")
        # TC-MARGC-0049
        w = World(sid, mode="PAPER")
        w.b = Broker(w.k, short)
        w.step(9, 16)
        check(f"0049 {name} in PAPER: the broker is not asked, the paper day opens",
              not w.b.asked and w.m.has_open_day() and not w.sent() and not margin_told(w), f"{w.b.asked} {w.alerts}")
        # TC-MARGC-0050
        w = World(sid)
        w.b = Broker(w.k, short)
        F.TS.load_strategy_config(sid)["margin_guard"] = False
        w.step(9, 16)
        check(f"0050 {name} with the switch off: the broker is not asked, the day is entered as before",
              not w.b.asked and len(w.sent()) == 4, f"{w.b.asked} {len(w.sent())}")
        # TC-MARGC-0054
        switch()
        try:
            w = World(sid)
            w.b = Broker(w.k, short)
            w.step(9, 16)
            check(f"0054 {name} as shipped, the switch never touched: the broker is not asked, the day is entered as before",
                  not w.b.asked and len(w.sent()) == 4, f"{w.b.asked} {len(w.sent())}")
        finally:
            switch(True)
        # TC-MARGC-0051
        w = World(sid)
        w.b = Broker(w.k, short)
        for s in list(w.k.px):
            if s.endswith("CE") and w.k.px[s] <= 8:
                w.k.px[s] = 9.0 + w.k.px[s]                    # no call wing at or under the cap any more
        w.step(9, 16)
        tick(w, 7)
        first = [a[1] for a in w.alerts]
        w.b.fn = says(2 * LAKH, 9 * LAKH)
        tick(w, 9)
        check(f"0051 {name}: a refused entry does not say 'entering' first, and the usual note about a dearer wing comes "
              "with the real entry", first == ["TSG_MARGIN_SHORT"] and len(w.sent()) == 4
              and "TSG_WING_FALLBACK" in [a[1] for a in w.alerts], w.alerts)
        # TC-MARGC-0052
        w = World(sid)
        w.b = Broker(w.k, short)
        for s in [s for s in w.k.px if s.endswith("CE") and w.k.px[s] < 90]:
            del w.k.px[s]                                      # no call further out at all: the wing cannot be bought
        w.step(9, 16)
        check(f"0052 {name}: a wing that does not exist still skips the day and is still reported, margin or not",
              [a[1] for a in w.alerts] == ["TSG_WING_MISSING"] and w.m.latched_today() and not w.sent(), w.alerts)


def later_orders():
    """Tigris 2's own later orders of the day are not the entry: they are not checked."""
    w = World("TSG_V2")
    w.b, spot = Broker(w.k), [F.SPOT]
    w.m.attach_spot_fn(lambda: spot[0])
    F.TS.load_strategy_config("TSG_V2").update(mtm_bank_per_lot=500, noon_time="12:00", noon_move_pct=0.25, noon_cap=120,
                                               noon_stop_pct=40, noon_min_mtm_per_lot=0)
    w.step(9, 16)
    n = len(w.b.asked)
    w.b.fn = says(9 * LAKH, 1 * LAKH)                          # from now on the answer would be "short"
    w.k.px[F.S_IC_CE] = w.k.px[F.S_IC_PE] = 58.0               # both sold options melt: the bank target is reached
    for mm in range(17, 21):
        w.step(9, mm)
    after_bank = len(w.sent())
    spot[0] = F.SPOT + 100                                     # the index moves: the noon buy
    w.step(12, 0)
    legs = w.m._core.legs
    # TC-MARGC-0053
    check("0053 Tigris 2 banks its profit and sells new options, and buys one at noon: those later orders are not checked",
          n == 1 and len(w.b.asked) == 1 and w.m._core.banks == 1 and after_bank == 8
          and "NOON" in legs and len(w.sent()) == 9,
          f"asked={w.b.asked} banks={w.m._core.banks} orders={after_bank}->{len(w.sent())} "
          f"legs={ {i: (l.kind, l.state) for i, l in legs.items()} } noon={w.m._core.noon_done}")


# ═══ the settings ══════════════════════════════════════════════════════════════════════════
def settings():
    d = Path(tempfile.mkdtemp(prefix="margcfg_"))
    old, SL.STRATEGY_DIR = SL.STRATEGY_DIR, d
    D = SL.DEFAULT_STRATEGY_CONFIGS
    try:
        THREE = ("VET_V1", "TSG_V1", "TSG_V2")
        # TC-MARGC-0060
        check("0060 the check is OFF by default for Velvet, Tigris and Tigris 2, and Timberwolf's own stays OFF",
              all(SHIPPED[s].get("margin_guard") is False for s in THREE + ("TMA_V2",)),
              {s: SHIPPED[s].get("margin_guard") for s in THREE + ("TMA_V2",)})
        got, kept = {}, {}
        for s in THREE:                                        # a file saved before this change
            f = d / f"{s}.json"
            f.write_text(json.dumps({"trade_execution_mode": "LIVE", "enabled": True}))
            got[s] = LOAD(s)[0].get("margin_guard")
            f.write_text(json.dumps({"trade_execution_mode": "LIVE", "margin_guard": True}))
            kept[s] = LOAD(s)[0].get("margin_guard")
        # TC-MARGC-0061
        check("0061 a settings file saved before this change counts as OFF; a switch saved as ON stays ON",
              set(got.values()) == {False} and set(kept.values()) == {True}, f"{got} {kept}")
        t = d / "TMA_V2.json"
        new = LOAD("TMA_V2")[0].get("margin_guard")
        own = {k: v for k, v in D["TMA_V2"].items() if k != "margin_guard"}
        t.write_text(json.dumps({**own, "margin_guard": True}))
        on = LOAD("TMA_V2")[0].get("margin_guard")
        t.write_text(json.dumps(own))
        nokey = LOAD("TMA_V2")[0].get("margin_guard")
        # TC-MARGC-0062
        check("0062 Timberwolf's own switch is as before: OFF for a new install and an old file, ON when it was saved as ON",
              new is False and on is True and nokey is False, f"{new} {on} {nokey}")
    finally:
        SL.STRATEGY_DIR = old
    from app.trust import trust_job as TJ
    from app.trust import trust_replay as TR
    same = {}
    for s in ("VET_V1", "TSG_V2", "TMA_V2"):
        base = json.loads(json.dumps(D[s]))
        variants = [{k: v for k, v in base.items() if k != "margin_guard"}, {**base, "margin_guard": False},
                    {**base, "margin_guard": True}, {**base, "margin_guard": True, "margin_buffer_pct": 10}]
        same[s] = len({json.dumps(TR.with_lots(s, v, 1), sort_keys=True, default=str) for v in variants})
    # TC-MARGC-0063
    check("0063 the switch is no strategy rule: a day traded before the update still counts as traded at the Edition's "
          "settings, and nothing is replayed a second time", set(same.values()) == {1}, same)
    assert TJ


if __name__ == "__main__":
    for part in (rule, velvet, tigris, later_orders, settings):
        try:
            part()
        except Exception as e:                                 # one broken part must not hide the others
            import traceback
            traceback.print_exc()
            check(f"{part.__name__} ran to its end", False, repr(e))
    HANG.set()
    print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
