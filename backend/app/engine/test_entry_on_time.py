# backend/app/engine/test_entry_on_time.py
#
# ── ENTRY_ON_TIME_20270101 ── (TD-298, DEF-444, DEF-459, DEF-460) TC-ONTIME-0001…0104, 0117, 0118 (0110…0116: ic/test_ic_later_orders.py)
# Tigris, Tigris 2, Icarus and Icefield look at the option prices when their entry minute starts, not up to five seconds
# later: the backtest chooses its strikes from the close of the minute before.
#   00xx the real engine loops on a clock that moves only when somebody sleeps: the look comes at 09:16:00 / 09:18:00 from
#        whatever second the loop started, once, never before, and every other pause of the day is as it was;
#   002x prices that cannot be read are asked for again while the entry window lasts (one refusal ended the day);
#   003x LIVE, on one fake Kite account with the real Icarus manager: Icarus closes last night's legs in the same minute.
#        Tigris has chosen its strikes, and sends its orders when the condor is out of the way;
#   005x the pick record;  006x random mornings;  007x the contract list, read ahead;
#   008x settings, mode and clock right before the orders: an unreadable file, a switch, a computer that slept;
#   009x a missed day is said;  010x two baskets on one account, one after the other.
#   PYTHONPATH=backend python3 backend/app/engine/test_entry_on_time.py
from __future__ import annotations

import contextlib
import io
import json
import os
import random
import sys
import threading
import time as real_time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/app/engine")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_fleet_live as F                                          # noqa: E402
from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS      # noqa: E402
from app.engine import pick_record as PR                             # noqa: E402
from app.engine.ic import ic_engine as ICE                           # noqa: E402
from app.engine.ic import ic_runtime as ICR                          # noqa: E402
from app.engine.ic import ic_selection as SEL                        # noqa: E402
from app.engine.ic.ic_live_core import L_OPEN, StrikePick            # noqa: E402
from app.engine.ic.ic_selection import ICSelection                   # noqa: E402
from app.engine.tsg import tsg_engine as TE                          # noqa: E402
from app.engine.tsg import tsg_manager as TS                         # noqa: E402
from app.engine.tsg import tsg_v2_manager as V2                      # noqa: E402
from app.execution import broker_truth as BT                         # noqa: E402
from app.execution.execution_router import ExecutionRouter           # noqa: E402
from app.utils import market_hours as MH                             # noqa: E402

IST, PASSED, FAILS = F.IST, [0], []
DAY = (2026, 11, 13)                                                 # a Friday; the harness's contracts end on Tue 17 Nov
SIDS = (("TSG_V1", "Tigris"), ("TSG_V2", "Tigris 2"))
quiet = lambda fn, *a, **k: _quiet(fn, *a, **k)                       # noqa: E731


def _quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def check(tc, name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"[MISS] {tc} {name}\n         -> {str(detail)[:700]}")


def at(hms):
    h, m, s = hms.split(":")
    return datetime(*DAY, int(h), int(m), 0, tzinfo=IST).timestamp() + float(s)


def sym(k, t):
    return F.sym(k, t)


# the contracts of the harness: what the caps (₹120 / ₹120 / ₹8 / ₹8) give from its chain
CE_RULE, PE_RULE, CE_WING, PE_WING = sym(25300, "CE"), sym(24950, "PE"), sym(26100, "CE"), sym(24100, "PE")
RULE = {"L1": CE_RULE, "L2": PE_RULE, "L3": CE_WING, "L4": PE_WING}
# last night's condor: two shorts Tigris does not want, and it is LONG the very call Tigris is about to sell
# (28 Dec 2026 on the VPS: Icefield's adjustment buy, 25300 PE)
NIGHT = {"L1": ("SELL", sym(25450, "CE")), "L2": ("SELL", sym(24800, "PE")), "L3": ("BUY", CE_RULE), "L4": ("BUY", sym(24050, "PE"))}
CLOSES = {"L1": 0.6, "L2": 1.0, "L3": 1.5, "L4": 4.0}                 # seconds into the minute, as on the VPS
_REAL = {(m, n): getattr(m, n) for m, n in ((TE, "time"), (TS, "time"), (TE, "now_ist"), (TE, "resolve_execution_mode"), (TE, "load_strategy_config"), (TE, "load_strategy_config_ex"),
                                            (ICE, "time"), (ICE, "now_ist"), (ICE, "load_strategy_config"), (BT, "_db_holders"), (BT, "_same_account"))}


class World:
    """One LIVE account with Tigris on it, a condor of last night when asked for, and the clock of the minute."""

    def __init__(self, sid="TSG_V2", start="09:15:41", mode="LIVE", night=None, condor_mode="LIVE", step_takes=0.0, chain_takes=0.5):
        for (m, n), v in _REAL.items():
            setattr(m, n, v)
        ICR.IC_REGISTRY.clear()
        self.sid, self.mode, self.t, self.end, self.eng, self.lost = sid, mode, at(start), None, None, 0.0
        MH.is_market_open = lambda *a, **k: "09:15" <= self.now().strftime("%H:%M") < "15:45"
        self.todo, self.sleeps, self.looks, self.orders, self.alerts, self.logs = [], [], [], [], [], []
        self.step_takes, self.chain_takes, self.bad, self.blocked, self.short_margin, self.idle = step_takes, chain_takes, [], False, False, 0
        self.f = f = F.Fleet()
        self.k = k = f.kite
        f.now = self.now()
        BT._DB_BOOK["ts"] = 0.0
        k.px.update({sym(25300, "PE"): 290.0, sym(24950, "CE"): 255.0})
        real = k._new_order

        def order(s, txn, qty, price, **kw):
            if self.short_margin and txn == "SELL" and s in (CE_RULE, PE_RULE) and any(k.net.get(c, 0) < 0 for a, c in NIGHT.values() if a == "SELL"):
                k.reject[s] = "Insufficient funds: the margin of last night's shorts is not free yet"
            self.orders.append((round(self.t - at("09:16:0"), 2), txn, s, qty))
            try:
                return real(s, txn, qty, price, **kw)
            finally:
                k.reject.pop(s, None)
        k._new_order = order
        if night:
            quiet(self._condor, night, condor_mode)
        self.others = lambda: {l.symbol: (-l.qty if l.is_short else l.qty) for l in f.ic_legs().values() if l.state == L_OPEN}
        TE.time, TE.now_ist = self, self.now
        TS.time = self                                               # an order that fills in parts is waited for on this clock too
        TS._now_ist = V2._now_ist = self.now
        TS._ts = V2._ts = lambda: int(self.t)
        V2.insert_paper_trade = TS.insert_paper_trade
        TS.is_day_blocked = lambda s: self.blocked
        TS.load_strategy_config(sid).update(noon_buy=False)
        TE.write_audit_log = lambda m, *a, **kw: self.logs.append((round(self.t - at("09:16:0"), 2), m))
        TE.record_alert = lambda code, msg="", **kw: self.alerts.append((code, msg))
        TS.TsgManager._alert = lambda s, code, msg, **kw: self.alerts.append((code, msg))
        TS.TsgManager._start_post_abort_reconcile = lambda s, *x: None     # a thread that only reads: not on this clock
        cls = TS.TsgManager if sid == "TSG_V1" else V2.TsgV2Manager
        self.m = m = cls(executor=ExecutionRouter(k), quote_fn=lambda syms: {s: k.px[s] for s in syms if s in k.px})
        m._sleep, m._clock = k.clock.sleep, k.clock
        self.eng = eng = TE.TsgEngine(m, self)
        eng._cfg = lambda: dict(TS.load_strategy_config(sid), entry_time="09:16", exit_time="15:26", trade_execution_mode=self.mode)
        TE.resolve_execution_mode = lambda s: ("LIVE" if self.mode in ("LIVE", "PAPER_LIVE") else "PAPER", False)
        eng._chain = self.chain
        step = eng._step

        def slow(now):
            if self.step_takes:
                self._move(self.step_takes)
            return step(now)
        eng._step = slow

    def _condor(self, night, mode):
        k, ic = self.k, self.f.ic
        ic.enter_day(ICSelection(ok=True, expiry=F.date(2026, 11, 17), tokens={"L1": 11, "L2": 12, "L3": 13, "L4": 14},
                                 picks={i: StrikePick(int(s[10:15]), s, k.px[s]) for i, (_a, s) in night.items()}), mode=mode)
        for l in ic.current_group().open_legs():
            l.carried = True
        ic.premarket_cancel_gtts()                                   # ── STUCK_STOP_20270101 ── its old stop orders are off since 09:14, as on every ordinary morning
        ICR.IC_REGISTRY["IC_V2"] = NS(manager=ic, engine=None, monitor=None)
        self.orders.clear()

    def closes(self, when):
        """Icarus's own close of each leg, at so many seconds into the minute (None: it never fills)."""
        for lid, s in when.items():
            if s is not None:
                self.on(s, lambda lid=lid: quiet(self.f.ic._close_leg, lid, reason="NEXT_OPEN", force=True, strict=True))
        return self

    def on(self, seconds, fn):
        self.todo.append((at("09:16:0") + seconds, len(self.todo), fn))
        self.todo.sort()
        return self

    # the module `time` of the engine under test
    def time(self):
        return self.t

    def monotonic(self):
        return self.t - 1_000_000.0 - self.lost

    def lid(self, until, day=None):
        """The computer sleeps from now until then: the wall clock has gone on, the other one stood still."""
        to = at(until) if day is None else datetime(*day, *map(int, until.split(":")), tzinfo=IST).timestamp()
        self.lost, self.t = self.lost + to - self.t, to

    def __getattr__(self, name):
        return getattr(real_time, name)

    def sleep(self, seconds):
        self.sleeps.append((self.t, float(seconds)))
        self.idle = self.idle + 1 if seconds <= 0 else 0
        assert self.idle < 1000, "the loop goes round without a pause"
        self._move(max(0.0, float(seconds)))

    def _move(self, seconds):
        left = seconds
        while self.todo and self.todo[0][0] <= self.t + left:
            t, _n, fn = self.todo.pop(0)
            left -= max(0.0, t - self.t)
            self.t = max(self.t, t)
            fn()
        self.t += left
        self.f.now = self.now()
        if self.end is not None and self.t >= self.end and self.eng is not None:
            self.eng._running = False

    def now(self):
        return datetime.fromtimestamp(self.t, IST)

    # the broker of the Icarus engine
    def get_data_kite(self):
        return self

    def is_ready(self):
        return True

    def ltp(self, keys):
        return {x: {"last_price": self.k.px.get(x.split(":", 1)[-1], 25000.0)} for x in ([keys] if isinstance(keys, str) else keys)}

    quote = ltp

    def chain(self):
        """What snapshot_weekly_chain gives. self.bad: the answers of the first reads, None = a good one."""
        self.looks.append(round(self.t - at("09:16:0"), 3))
        px = dict(self.k.px)
        self._move(self.chain_takes)
        rows = [{"tradingsymbol": s, "instrument_type": s[-2:], "strike": int(s[10:15]), "instrument_token": 1000 + int(s[10:15])} for s in px]
        b = self.bad.pop(0) if self.bad else None
        if b is None:
            self.read = px                                           # the prices the strikes have to come from
        return {"none": (None, [], {}), "no rows": (F.EXP, [], {}), "no prices": (F.EXP, rows, {s: 0.0 for s in px})}.get(b, (F.EXP, rows, px))

    def run(self, to="09:16:40"):
        self.end, self.eng._running = at(to), True
        quiet(self.eng._loop)
        return self

    def legs(self):
        return {} if self.m._core is None else {i: l.symbol for i, l in self.m._core.legs.items() if l.state == L_OPEN}

    def mine(self):
        """What the account holds beyond the condor."""
        o = self.others()
        return {s: q for s, q in ((s, self.k.net.get(s, 0) - o.get(s, 0)) for s in set(self.k.net) | set(o)) if q}

    def first_order(self):
        return next((t for t, _x, s, q in self.orders if q == 130), None)


WANT = {CE_RULE: -130, PE_RULE: -130, CE_WING: 130, PE_WING: 130}


def rule(px):
    """The caps on these prices, worked out here on their own: the dearest contract at or under each."""
    return {i: max((p, s) for s, p in px.items() if s.endswith(t) and 0 < p <= cap)[1] for i, t, cap in (("L1", "CE", 120), ("L2", "PE", 120), ("L3", "CE", 8), ("L4", "PE", 8))}


def entered_right(w):
    return w.legs() == RULE and w.mine() == WANT and not w.k.open_orders() and w.first_order() is not None


# ── 1. the look at the prices ────────────────────────────────────────────────────────────────────────────────────────────
print("── 1. when the prices are looked at")
for sid, name in SIDS:
    got = {}
    for i in range(50):                                              # the loop's own five-second beat, from every tenth of a second
        w = World(sid, start=f"09:15:{41 + i / 10:.1f}", mode="PAPER").run("09:16:20")
        got[i] = (w.looks, w.legs() == RULE)
    check("TC-ONTIME-0001", f"{name}: whenever its loop started, it reads the chain at 09:16:00, once, and the day is open",
          all(len(l) == 1 and 0 <= l[0] < 0.01 and ok for l, ok in got.values()), {i: g for i, g in got.items() if not (len(g[0]) == 1 and 0 <= g[0][0] < 0.01 and g[1])})
w = World(start="09:15:42.3", mode="PAPER", step_takes=0.4).run("09:16:20")
check("TC-ONTIME-0002", "a loop whose every pass takes 0.4 s is not later for it: the pause is worked out after the pass", len(w.looks) == 1 and w.looks[0] <= 0.41, w.looks)
w = World(start="09:15:59.9", mode="PAPER", step_takes=0.3).run("09:16:20")
check("TC-ONTIME-0003", "the minute starts while a pass is under way: the next pass follows at once, not five seconds later", len(w.looks) == 1 and w.looks[0] <= 0.61, w.looks)


class Icarus(World):
    """The real ICEngine loop over a flat book; what it does at 09:18 is noted."""

    def __init__(self, start, night=False, **kw):
        super().__init__(start=start, night=NIGHT if night else None, **kw)
        ICE.time, ICE.now_ist = self, self.now
        ICE.load_strategy_config = lambda s: {"exit_mode": "NEXT_OPEN"}
        ICE.write_audit_log = lambda m, *a, **k: self.logs.append((self.t, m))
        ICE.record_alert = lambda *a, **k: self.alerts.append(a)
        self.tries = []
        self.eng = e = ICE.ICEngine(self.f.ic, self)
        self.cfg = {"entry_time": "09:18", "exit_mode": "NEXT_OPEN", "next_open_time": "09:16", "expiry_exit_time": "15:28", "exit_time": "15:28"}
        e._cfg = lambda: self.cfg
        self.answers = []

        def attempt(cfg):
            self.tries.append(round(self.t - at("09:18:0"), 3))
            return self.answers.pop(0) if self.answers else "FINAL"
        e._attempt_entry = attempt


bad = {}
for i in range(50):
    w = Icarus(f"09:17:{40 + i / 10:.1f}").run("09:18:20")
    if not (len(w.tries) == 1 and 0 <= w.tries[0] < 0.01):
        bad[i] = w.tries
check("TC-ONTIME-0004", "Icarus and Icefield (one engine): whenever the loop started, the entry is tried at 09:18:00, once", not bad, bad)
w = Icarus("09:17:41.7")
w.answers = ["RETRY", "RETRY", "FINAL"]
w.run("09:18:30")
check("TC-ONTIME-0005", "a try that has to be repeated is repeated every 2 seconds, as before", [round(x) for x in w.tries] == [0, 2, 4], w.tries)
w = Icarus("09:17:57.5", night=True)                                 # last night's book is still open just before the entry
w.f.ic.morning_square_off = lambda: 2
w.run("09:18:07")
check("TC-ONTIME-0006", "the morning close is not done yet: its own two-second beat is not touched, and nothing is entered",
      w.tries == [] and {round(s, 3) for _t, s in w.sleeps} == {2.0}, (w.tries, w.sleeps))



class Kite:
    """Answers the price request with the chain of the world; `answers`: what the first ones are instead."""

    def __init__(self, px, answers):
        self.px, self.answers, self.asked = px, answers, 0

    def instruments(self, _exchange):
        return [{"tradingsymbol": s, "instrument_token": 1000 + int(s[10:15]), "strike": float(s[10:15]), "instrument_type": s[-2:], "expiry": date.today() + timedelta(days=3),
                 "name": "NIFTY", "exchange": "NFO", "segment": "NFO-OPT"} for s in self.px]

    def ltp(self, _keys):
        return {"NSE:NIFTY 50": {"last_price": 25110.0}}

    def quote(self, keys):
        if keys == ["NSE:NIFTY 50"]:
            return {}
        self.asked += 1
        a = self.answers.pop(0) if self.answers else "good"
        if a == "refused":
            raise RuntimeError("Too many requests")
        return {} if a == "empty" else {k_: {"last_price": 0.0 if a == "no prices" else self.px[k_.split(":")[1]]} for k_ in keys}


REAL_ICE = {n_: getattr(ICE, n_) for n_ in ("load_strategy_config_ex", "resolve_execution_mode", "entry_turn")}
alert_ = F.ICM.record_alert


def icarus_live(*answers):
    """The real entry of the real condor engine, LIVE, on the fake account; the first answers of Zerodha as given."""
    w = Icarus("09:17:42.0")
    F.ICM.record_alert = lambda *a, **k_: w.alerts.append(a)
    del w.eng._attempt_entry
    w.cfg.update(trade_execution_mode="LIVE", legs=F.ICM.load_strategy_config("IC_V2")["legs"])
    ICE.load_strategy_config_ex = lambda s, c_=w.cfg: (c_, False)
    ICE.resolve_execution_mode = lambda s, c_=w.cfg: ("LIVE" if c_["trade_execution_mode"] == "LIVE" else "PAPER", False)
    w.kite, SEL.time = Kite(dict(w.k.px), list(answers)), w
    w.eng.broker = NS(get_data_kite=lambda: w.kite, is_ready=lambda: True)
    return w


def condor_of(w):
    g = w.f.ic.current_group()
    return [] if g is None else g.open_legs()


def icarus_done():
    F.ICM.record_alert, SEL.time = alert_, real_time
    for n_, v_ in REAL_ICE.items():
        setattr(ICE, n_, v_)


for what in ("empty", "no prices"):
    w = icarus_live(what).run("09:20:30")
    check("TC-ONTIME-0013", f"Icarus and Icefield, LIVE: Zerodha's first answer is {what!r}: asked again two seconds later, and the condor is open",
          w.kite.asked == 2 and len(condor_of(w)) == 4 and [a[0] for a in w.alerts] == ["IC_ENTRY_RETRY"], (w.kite.asked, w.alerts))
w = icarus_live("refused").run("09:20:30")
t_ = min(o[0] for o in w.orders) - 120
check("TC-ONTIME-0014", "…two strategies asked in the same second and this one is refused (Too many requests): asked once more when the second is over, nobody is alarmed",
      w.kite.asked == 2 and len(condor_of(w)) == 4 and w.alerts == [] and 1.0 <= t_ <= 1.5, (w.kite.asked, t_, w.alerts))
w = icarus_live("refused", "refused").run("09:20:30")
check("TC-ONTIME-0014", "…refused twice: the next try comes two seconds later, as for any other failure", w.kite.asked == 3 and len(condor_of(w)) == 4 and [a[0] for a in w.alerts] == ["IC_ENTRY_RETRY"], (w.kite.asked, w.alerts))
icarus_done()

print("── every other pause of the day")
for sid, name in SIDS:
    w = World(sid, start="08:40:02.2", mode="PAPER").run("15:50:00")
    cut = [(t, s) for t, s in w.sleeps if s not in (1.0, 2, 5)]
    check("TC-ONTIME-0007", f"{name}, 08:40 to 15:50: one pause is shorter, the one before 09:16:00; the day is opened once and closed at its end",
          len(w.looks) == 1 and len(cut) == 1 and abs(sum(cut[0]) - at("09:16:00")) < 1e-6 and len(w.sleeps) > 20_000 and not w.m.has_open_day(), cut[:5])
w = Icarus("08:40:02.2").run("15:50:00")
cut = [(t, s) for t, s in w.sleeps if s not in (2, 4, 5)]
check("TC-ONTIME-0008", "Icarus, 08:40 to 15:50: one pause is shorter, the one before 09:18:00", len(w.tries) == 1 and len(cut) == 1 and cut[0][1] < 5 and abs(sum(cut[0]) - at("09:18:00")) < 1e-6, cut[:5])
w = World(start="09:15:41.3", mode="OFF").run("09:18:20")
check("TC-ONTIME-0009", "Tigris 2 on OFF: no look at the chain and no trade", w.looks == [] and not w.legs() and not w.orders, (w.looks, w.orders))
w = World(start="09:16:50.0", mode="PAPER").run("09:17:20")
check("TC-ONTIME-0010", "the app is started inside the entry window: it looks at once, as before", len(w.looks) == 1 and w.looks[0] == 50.0 and w.legs() == RULE, w.looks)
w = World(start="09:18:01.0", mode="PAPER").run("09:19:20")
check("TC-ONTIME-0011", "started after the window: the day is skipped, as before", w.looks == [] and not w.legs(), w.looks)
check("TC-ONTIME-0012", "the pause itself: the poll when the entry is far off, what is left when it is near, nothing when it has passed",
      [TE.nap(5, None, w.now()), TE.nap(5, datetime.fromtimestamp(w.t + 60, IST), w.now()), TE.nap(5, datetime.fromtimestamp(w.t + 3.25, IST), w.now()),
       TE.nap(5, datetime.fromtimestamp(w.t - 2, IST), w.now())] == [5, 5, 3.25, 0.0]
      and [ICE.nap(4, None, w.now()), ICE.nap(4, datetime.fromtimestamp(w.t + 60, IST), w.now()), ICE.nap(4, datetime.fromtimestamp(w.t + 1.5, IST), w.now()),
           ICE.nap(4, datetime.fromtimestamp(w.t - 1, IST), w.now())] == [4, 4, 1.5, 0.0])

# ── 2. a chain that cannot be read ───────────────────────────────────────────────────────────────────────────────────────
print("── 2. a chain that cannot be read")
for sid, name in SIDS:
    for what in ("none", "no rows", "no prices"):
        w = World(sid, start="09:15:43", mode="PAPER")
        w.bad = [what, what]
        w.run("09:16:20")
        check("TC-ONTIME-0020", f"{name}: two reads fail ({what}), the third is good: the day is open and nobody is alarmed",
              w.legs() == RULE and len(w.looks) == 3 and w.looks[2] <= 3.1 and not w.alerts, (w.looks, w.alerts, w.legs()))
w = World(start="09:15:43")
w.bad = ["none"]
w.run("09:16:20")
check("TC-ONTIME-0021", "LIVE, the first read fails: four orders, once, from the second read", entered_right(w) and len([o for o in w.orders if o[3] == 130]) == 4, (w.orders, w.alerts))
w = World(start="09:15:43")
w.bad = ["none"] * 500
w.run("09:19:00")
codes = [c for c, _m in w.alerts]
check("TC-ONTIME-0022", "never readable: asked about once a second until shortly before the window ends, then skipped with the known alert, once, and no order; "
      "the user is told after ten seconds that it is still asking", codes == ["TSG_ENTRY_RETRY", "TSG_NO_CHAIN"] and "until about 09:18" in w.alerts[0][1] and 60 <= len(w.looks) <= 80 and 100 <= w.looks[-1] <= 112 and w.m.latched_today() and not w.orders, (codes, len(w.looks), w.looks[-1:]))
w = World(start="09:15:43", chain_takes=14.5)
w.bad = ["none"] * 500
w.run("09:21:00")
check("TC-ONTIME-0023", "every read hangs for 14.5 seconds and fails: still one alert, and not one read starts after the window",
      [c for c, _m in w.alerts] == ["TSG_ENTRY_RETRY", "TSG_NO_CHAIN"] and max(w.looks) <= 120 and w.m.latched_today() and not w.orders, (w.alerts, w.looks))

for hang in (14.0, 21.0):                                            # the evening's price correction hangs on the same dead line
    silent = []
    for i in range(0, 30):
        w = World("TSG_V2", start=f"09:15:{40 + i / 6:.2f}", mode="PAPER", chain_takes=0.3)
        w.bad = ["none"] * 500
        real, state = w.eng._repair_paper, {"n": 0}

        def repair(w=w, state=state, hang=hang, i=i):
            if not state["n"] and w.t >= at("09:17:40") + i / 3:
                state["n"] = 1
                w._move(hang)
        w.eng._repair_paper = repair
        w.run("09:19:30")
        if [c for c, _m in w.alerts] != ["TSG_ENTRY_RETRY", "TSG_NO_CHAIN"] or not w.m.latched_today():
            silent.append((i, w.alerts, w.looks[-1:]))
    check("TC-ONTIME-0024", f"never readable, and a pass hangs for {hang:g} s past the end of the window: the skipped day is still said, once", not silent, silent[:3])
w = World(start="09:15:43")
w.bad = ["none"]
w.m._margin_refused = lambda *a: True                                # the prices came at the second try; it is the margin that is short
w.run("09:19:00")
check("TC-ONTIME-0025", "read at the second try, and then refused for another reason until the window ends: not called a day without prices",
      "TSG_NO_CHAIN" not in [c for c, _m in w.alerts] and not w.orders and len(w.looks) > 10, (w.alerts, len(w.looks)))

w = World(start="09:15:43")
w.bad = ["no prices"] * 500
w.run("09:19:00")
check("TC-ONTIME-0026", "Zerodha answers every time, without one price: said as prices that could not be read, not as a day without a fitting strike",
      [c for c, _m in w.alerts] == ["TSG_ENTRY_RETRY", "TSG_NO_CHAIN"] and not w.orders, w.alerts)

w = World(night=NIGHT)
w.k.px[sym(27050, "CE")] = 0.0                                       # 30 and 31 Dec 2026: one and three of 170 contracts without a price
w.closes(CLOSES).run()
check("TC-ONTIME-0027", "one far contract has no price: the chain counts as read, at once", w.looks == [0.0] and entered_right(w) and w.first_order() < 2.0, (w.looks, w.orders, w.legs()))
w = World()
for s_ in w.k.px:
    if s_ not in WANT:
        w.k.px[s_] = 0.0
w.run()
check("TC-ONTIME-0027", "only the day's own four have one: still read, at once", w.looks == [0.0] and entered_right(w) and w.first_order() < 1.0, (w.looks, w.orders, w.legs()))

w = World(start="09:15:43")
w.bad = ["none"] * 10
TS.TsgManager._alert = lambda s, code, msg, **kw: (w.alerts.append((code, msg)), w._move(10.0) if threading.current_thread() is threading.main_thread() else None)
w.run("09:17:00")
check("TC-ONTIME-0028", "no network: the message that it still asks hangs for ten seconds too, and the prices are asked for meanwhile, every second",
      [c for c, _m in w.alerts] == ["TSG_ENTRY_RETRY"] and entered_right(w) and w.first_order() < 17 and max(b - a for a, b in zip(w.looks, w.looks[1:])) < 2, (w.looks, w.first_order(), w.alerts))

print("── the settings and the clock, right before the orders")
for mode, legs in (("PAPER", RULE), ("OFF", {})):
    w = World(start="09:15:43", chain_takes=8.0)                     # the fourth read is under way when the user switches it
    w.bad = ["none"] * 3
    w.on(30.0, lambda: setattr(w, "mode", mode))
    w.run("09:17:30")
    check("TC-ONTIME-0080", f"set to {mode} during a slow read that then succeeds: no real order" + (", the paper trade is opened" if legs else ""),
          w.looks[-1] < 30.0 + 9 and not [o for o in w.orders if o[3] == 130] and w.legs() == legs, (w.looks, w.orders, w.legs()))
for sid, name in SIDS:
    w, real = World(sid, start="09:15:43"), TS.load_strategy_config
    full, state = dict(real(sid), trade_execution_mode="LIVE"), {"n": 0}
    default = dict(full, trade_execution_mode="PAPER", lots=10)      # what the loader gives when the file cannot be read

    def once(_sid, w=w, full=full, state=state, default=default):
        if w.t >= at("09:16:0") + 0.4 and not state["n"]:
            state["n"] = 1
            return dict(default)
        return dict(full)
    w.m._cfg = lambda: once(sid)
    w.run("09:16:30")
    got = sorted({o[3] for o in w.orders})
    check("TC-ONTIME-0081", f"{name}: the settings file cannot be read for an instant, just before the orders: never the built-in 10 lots; two seconds later the right size",
          state["n"] == 1 and got == [130] and entered_right(w) and 2.0 <= w.first_order() <= 4.0, (got, w.orders))
w = World(start="09:15:43", chain_takes=7.0)
w.bad = ["none"] * 5
w.on(42.0, lambda: w.lid("10:30:0"))                                 # in the middle of the sixth read, which ends well after the wake-up
w.run("10:31:00")
v = World(start="09:15:43", night=NIGHT).closes({"L1": 2.0, "L2": 2.2, "L3": 2.4, "L4": 2.6})
v.on(0.9, lambda: v.lid("10:30:0"))
v.run("10:31:00")
for what, x, want_ in (("in the middle of a read that then succeeds", w, ["TSG_ENTRY_RETRY", "TSG_LATE_SKIP"]), ("while it waits for the condor", v, ["TSG_LATE_SKIP"])):
    check("TC-ONTIME-0082", f"the computer sleeps {what} and wakes at 10:30: no order with the strikes of 09:16, and the skipped day is said",
          not [o for o in x.orders if o[3] == 130] and not x.legs() and [c for c, _m in x.alerts] == want_, (x.orders, x.alerts, x.now()))
for wakes, look in (("09:10:00", 0.0), ("09:16:30", 31.2)):
    w = World(start="09:15:43", chain_takes=0.5)
    w.on(0.3, lambda: w.lid(wakes, (2026, 11, 16)))                  # a Friday, in the middle of the read; awake again on Monday
    DAY = (2026, 11, 16)
    w.run("09:17:30")
    check("TC-ONTIME-0082", f"…and wakes on Monday at {wakes}: nothing on Friday's strikes, and Monday's own entry is made, from Monday's prices",
          [round(x, 1) for x in w.looks[1:]] == [look] and entered_right(w) and look <= w.first_order() <= look + 2 and len([o for o in w.orders if o[3] == 130]) == 4, (w.looks, w.orders, w.alerts))
    DAY = (2026, 11, 13)
w = icarus_live()
ask_ = w.kite.quote
w.kite.quote = lambda keys: (w.lid("10:30:0") if len(keys) > 1 and w.now().hour == 9 else None, ask_(keys))[1]
w.run("10:31:00")
check("TC-ONTIME-0082", "Icarus and Icefield, asleep in the middle of the read, awake at 10:30: no condor, and the skipped day is said",
      w.kite.asked == 1 and not w.orders and not condor_of(w) and "IC_LATE_SKIP" in [a[0] for a in w.alerts], (w.orders, w.alerts))
icarus_done()
for what, wrong in (("cannot be read for an instant", dict(DEFAULT_STRATEGY_CONFIGS["IC_V2"])), ("are set to Paper in that instant", None)):
    w = icarus_live()
    real, impl_, first_ = w.f.ic._cfg, w.f.ic._enter_day_impl, {"in": False, "n": 0}

    def once_(w=w, real=real, wrong=wrong, first_=first_):
        if first_["in"] and not first_["n"]:                         # the read from which the orders take their size
            first_["n"] = 1
            if wrong is not None:
                return dict(wrong)
            w.cfg["trade_execution_mode"] = "PAPER"
        return dict(real(), trade_execution_mode=w.cfg["trade_execution_mode"])
    w.f.ic._cfg = once_
    w.f.ic._enter_day_impl = lambda *a, impl_=impl_, first_=first_, **k: (first_.update({"in": True}), impl_(*a, **k))[1]
    w.run("09:18:40")
    legs_ = condor_of(w)
    if wrong is not None:
        built_in = wrong.get("legs") or F.ICM.DEFAULT_LEGS
        lots_ = {int(x.get("lots") or 0) for x in (built_in.values() if isinstance(built_in, dict) else built_in)}
        check("TC-ONTIME-0085", f"Icarus and Icefield, LIVE: their settings {what}, right before the orders: never the built-in size ({max(lots_)} lots); two seconds later the right one",
              len(legs_) == 4 and {o[3] for o in w.orders} == {195} and 2 <= min(o[0] for o in w.orders) - 120 <= 4, (w.orders, w.alerts, lots_))
    else:
        check("TC-ONTIME-0085", f"…they {what}: no real order, the paper condor is opened", len(legs_) == 4 and not w.orders and w.f.ic.is_paper(), (w.orders, w.alerts))
icarus_done()
w = icarus_live()
w.cfg["trade_execution_mode"] = "PAPER_LIVE"
ICE.resolve_execution_mode = lambda s: ("LIVE", False)
w.f.ic._paper_fallback_allowed = lambda: True
real, impl_, runs, short_ = w.f.ic._cfg, w.f.ic._enter_day_impl, [], "NIFTY26N1725300CE"
w.f.ic._cfg = lambda: dict(DEFAULT_STRATEGY_CONFIGS["IC_V2"]) if runs and runs[-1] else dict(real(), trade_execution_mode="PAPER_LIVE")
w.f.ic._enter_day_impl = lambda *a, **k: (runs.append(k.get("_paper_retry", False)), impl_(*a, **k))[1]
w.k.reject[short_] = "Insufficient funds"
order_ = w.k._new_order


def refuse_short(s_, txn, qty, price, **k):
    w.k.reject[short_] = "Insufficient funds"
    return order_(s_, txn, qty, price, **k)


w.k._new_order = refuse_short
w.run("09:20:30")
icarus_done()
check("TC-ONTIME-0087", "Icarus on Paper and Live: the real condor is refused for funds and undone, and the settings cannot be read when its paper twin follows: no second real condor",
      runs == [False, True] and not any(w.k.net.values()) and len([o for o in w.orders if o[1] == "SELL" and o[2] == short_]) <= 1 and len([o for o in w.orders if o[1] == "BUY" and o[2].endswith("26250CE")]) == 1, (runs, w.orders, w.alerts))
w = icarus_live()
real, n_ = ICE.resolve_execution_mode, []
ICE.resolve_execution_mode = lambda s: (n_.append(1), ("PAPER", False) if len(n_) == 1 else real(s))[1]
w.run("09:18:40")
check("TC-ONTIME-0086", "Icarus and Icefield: the mode cannot be read for an instant: a LIVE day does not quietly become a paper one, two seconds later it is LIVE",
      len(n_) == 2 and len(condor_of(w)) == 4 and not w.f.ic.is_paper() and {o[3] for o in w.orders} == {195} and 2 <= min(o[0] for o in w.orders) - 120 <= 4, (n_, w.orders))
icarus_done()
w, real = World("TSG_V2", start="09:15:43"), TE.resolve_execution_mode
state = {"n": 0}
TE.resolve_execution_mode = lambda s: (state.update(n=state["n"] + 1), ("PAPER", False) if state["n"] <= 2 else real(s))[1]     # the resolver answers PAPER to a file it cannot read
w.m._cfg = lambda: dict(TS.load_strategy_config("TSG_V2"), trade_execution_mode="LIVE")
w.run("09:16:30")
check("TC-ONTIME-0086", "the mode cannot be read for an instant: a LIVE day does not quietly become a paper one, two seconds later it is LIVE", entered_right(w) and not w.m._paper and 2.0 <= w.first_order() <= 4.0, (w.orders, w.legs()))
w = World(start="09:15:43", chain_takes=9.0)
w.bad = ["none"] * 11
w.on(105.0, lambda: setattr(w, "chain_takes", 14.0))                 # the last read starts at 110 s and ends at 124 s, four seconds after the window
w.run("09:19:00")
check("TC-ONTIME-0083", "a read that began inside the window and ended just after it still counts", 109 < w.looks[-1] < 112 and entered_right(w) and w.first_order() > 120, (w.looks, w.orders, w.alerts))
for mode, secs, what in (("LIVE", (0.3, 0.9), "for half a second while the prices are read"), ("LIVE", (-1, 5), "from 09:15:59 to 09:16:05"), ("PAPER", (-1, 5), "from 09:15:59 to 09:16:05, on Paper")):
    w = World(start="09:15:43", mode=mode)
    TE.load_strategy_config_ex = lambda s: ({}, secs[0] <= w.t - at("09:16:0") < secs[1])
    real_ = TE.resolve_execution_mode
    TE.resolve_execution_mode = lambda s: ("PAPER", False) if TE.load_strategy_config_ex(s)[1] else real_(s)      # as the app does with the built-in settings
    w.run("09:16:30")
    check("TC-ONTIME-0088", f"the settings file cannot be read {what}: asked again, then the day is opened as it is set",
          (entered_right(w) and secs[1] <= w.first_order() <= secs[1] + 3 if mode == "LIVE" else w.legs() == RULE and not w.orders) and w.m._paper == (mode == "PAPER") and w.alerts == [], (w.first_order(), w.orders, w.alerts))
w = World(start="09:15:43")
TE.load_strategy_config_ex = lambda s: ({}, True)
w.run("09:30:00")
check("TC-ONTIME-0088", "…and if it cannot be read at all: no real order, no paper trade with the built-in 10 lots, and the day is said as skipped",
      not w.orders and not w.legs() and w.looks == [] and [c for c, _m in w.alerts] == ["TSG_SKIP"], (w.orders, w.legs(), w.alerts))
# ── SETTINGS_KEPT_20270102 BEGIN ── (TD-455, DEF-470) the file cannot be read when the daily limits are looked up, the last look before the orders
for secs, what in ((5.0, "for five seconds"), (999.0, "at all")):
    for name, limit, hit in (("Tigris 2", TS, None), ("Icarus and Icefield", F.ICM, None), ("Tigris 2", TS, "MAX_LOSS_HIT"), ("Icarus and Icefield", F.ICM, "MAX_LOSS_HIT")):
        tig = limit is TS
        w = World(start="09:15:43") if tig else icarus_live()
        t0 = at("09:16:0") if tig else at("09:18:0")
        limit.check_strategy_max_loss = lambda sid: "SETTINGS_UNREADABLE" if w.t < t0 + secs else hit or False
        w.run("09:30:00")
        codes, lots_ = [a[0] for a in w.alerts], {o[3] for o in w.orders}
        opened_ = entered_right(w) if tig else len(condor_of(w)) == 4 and lots_ == {195}
        first_ = min((o[0] for o in w.orders), default=0.0) - (0 if tig else 120)
        if secs < 99 and not hit:
            check("TC-KEPT-0067", f"{name}: the daily limits cannot be read {what} at the entry: asked again every two seconds, then the day is opened in the right size, and nothing is said", opened_ and secs <= first_ <= secs + 3 and "SKIP" not in str(codes), (first_, w.orders, w.alerts))
        elif secs < 99:
            check("TC-KEPT-0068", f"{name}: …and the limit is reached: no order", not w.orders and not (w.legs() if tig else condor_of(w)), (w.orders, w.alerts))
        elif not hit:
            check("TC-KEPT-0069", f"{name}: they cannot be read {what} while the entry window lasts: no order, and the day is said as skipped, once", not w.orders and len([c for c in codes if "SKIP" in c]) == 1, (w.orders, w.alerts))
        if not tig:
            icarus_done()
# ── SETTINGS_KEPT_20270102 END ──
w = World(start="09:15:43", mode="PAPER_LIVE")
w.m._cfg = lambda: dict(TS.load_strategy_config("TSG_V2"), trade_execution_mode="PAPER_LIVE")
w.run("09:16:30")
check("TC-ONTIME-0084", "set to Paper and Live: real orders, at once, as on LIVE", entered_right(w) and w.first_order() < 1.0, (w.orders, w.alerts))

print("── a day that was missed is said")
w = World(start="09:15:43")
w.m._margin_refused = lambda *a: True
w.run("09:30:00")
check("TC-ONTIME-0093", "the app was there, and something else kept the entry back until the window ended: said as that, not as an app that was not running",
      [c for c, _m in w.alerts] == ["TSG_SKIP"] and "could be opened" in w.alerts[0][1] and "could not trade" not in w.alerts[0][1], w.alerts)
for mode, want_ in (("LIVE", ["TSG_LATE_SKIP"]), ("PAPER", ["TSG_LATE_SKIP"]), ("OFF", [])):
    w = World(start="09:18:25", mode=mode).run("09:30:00")
    check("TC-ONTIME-0090", f"the app is started at 09:18:25, {mode}: {'said once' if want_ else 'nothing to say'}", [c for c, _m in w.alerts] == want_ and not w.orders and all("could not trade at the entry time (09:16)" in m for _c, m in w.alerts), w.alerts)


def again(w, start, to):
    """The app is started again on the same computer: a new world on the files of the first."""
    real = F.Fleet.__init__
    F.Fleet.__init__ = lambda self, *a, **k: real(self, *a, **{**k, "tmp": w.f.tmp})
    try:
        return World(start=start).run(to)
    finally:
        F.Fleet.__init__ = real


w = World(start="09:15:43")
w.bad = ["none"] * 500
w.run("09:16:40")
v = again(w, "09:18:05", "09:30:00")
check("TC-ONTIME-0091", "restarted while it was still asking for the prices, and back after the window: the skipped day is said",
      [c for c, _m in v.alerts] == ["TSG_LATE_SKIP"], (w.alerts, v.alerts))
v = again(w, "11:00:00", "11:10:00")
check("TC-ONTIME-0091", "and not again at the next start of the app that day", v.alerts == [], v.alerts)
w = World(start="09:15:43", mode="LIVE")
w.blocked = True                                                     # KILL before the entry
w.run("09:20:00")
v = again(w, "11:00:00", "11:10:00")
check("TC-ONTIME-0092", "a day skipped on purpose (KILL) is not called missed after a restart", v.alerts == [] and not v.orders, v.alerts)
w = World(start="09:15:43", mode="OFF").run("09:19:00")
v = again(w, "11:30:00", "11:31:00")
check("TC-ONTIME-0094", "Off at 09:16, switched to LIVE at 11:00, the app restarted at 11:30 for an update: nothing was missed, nothing is said",
      w.alerts == [] and v.alerts == [] and not v.orders, (w.alerts, v.alerts))
w = World(start="18:00:00").run("18:10:00")
check("TC-ONTIME-0092", "the app is started in the evening: nothing to say", w.alerts == [], w.alerts)

# ── 3. LIVE beside a condor that is closing ──────────────────────────────────────────────────────────────────────────────
print("── 3. LIVE, on one account with a condor that closes last night's legs in the same minute")
for sid, name in SIDS:
    w = World(sid, night=NIGHT).closes(CLOSES).run()
    check("TC-ONTIME-0030", f"{name}: the condor is long the call {name} sells (28 Dec 2026). It sells that very call, after the condor has sold its own",
          entered_right(w) and 1.5 <= w.first_order() <= 1.8 and w.others() == {}, (w.orders, w.legs(), w.mine(), w.alerts))
    check("TC-ONTIME-0031", f"{name}: the strikes come from the prices at 09:16:00, and the orders do not wait for the condor's last wing",
          w.looks == [0.0] and max(t for t, _x, _s, q in w.orders if q == 130) < 4.0, (w.looks, w.orders))

w = World(night=NIGHT).closes(CLOSES)
w.on(0.9, lambda: w.k.px.update({CE_RULE: 126.0, sym(25450, "CE"): 84.0}))   # over the ₹120 cap while it waits
w.run()
check("TC-ONTIME-0032", "the price leaves the cap while Tigris 2 waits: the strike chosen at 09:16:00 stands, sold at the price of the moment",
      entered_right(w) and next(o for o in w.k.get_orders() if o["tradingsymbol"] == CE_RULE and o["quantity"] == 130)["average_price"] == 126.0, (w.orders, w.legs()))

keep = TE.CONDOR_WAIT_S
TE.CONDOR_WAIT_S = 0
w = World(night=NIGHT).closes(CLOSES).run()
check("TC-ONTIME-0033", "the counter-proof: without the wait the account guard gives it the next strike", w.legs().get("L1") == sym(25450, "CE"), w.legs())
w = World(night=NIGHT).closes(CLOSES)
w.short_margin = True
w.run()
check("TC-ONTIME-0034", "the counter-proof: without the wait, and with no margin to spare, the entry is refused and undone", w.legs() == {} and w.mine() == {}, (w.orders, w.alerts))
TE.CONDOR_WAIT_S = keep
w = World(night=NIGHT).closes(CLOSES)
w.short_margin = True
w.run()
check("TC-ONTIME-0034", "no margin to spare until the condor has bought back its shorts: with the wait all four legs are in", entered_right(w), (w.orders, w.alerts))

w = World(night=NIGHT).closes(dict(CLOSES, L2=None)).run()
t1 = w.first_order()
check("TC-ONTIME-0035", "a condor short that does not close: Tigris 2 goes ahead after ten seconds, as before, and it is in the log",
      entered_right(w) and 10.0 <= t1 <= 11.0 and any("still not done" in m and "10" in m for _t, m in w.logs), (t1, w.legs(), [m for _t, m in w.logs][-4:]))

same = dict(NIGHT, L3=("BUY", CE_WING))                              # 31 Dec 2026: both have the same wing
w = World(night=same).closes(CLOSES).run()
check("TC-ONTIME-0036", "the same wing on the same side (31 Dec 2026): bought after the condor has sold its own, the two never mix", entered_right(w) and 1.5 <= w.first_order() <= 1.8, (w.orders, w.mine()))

print("── nothing to wait for")
for tc, what, prepare in (
        ("0037", "a condor on Paper", lambda: World(night=NIGHT, condor_mode="PAPER").closes(CLOSES)),
        ("0037", "no condor at all", lambda: World()),
        ("0037", "a condor on another account", lambda: (World(night={**NIGHT, "L3": ("BUY", sym(26250, "CE"))}).closes(CLOSES), setattr(BT, "_same_account", lambda a, b: a == b))[0]),
        ("0037", "Tigris 2 on Paper beside a LIVE condor", lambda: World(mode="PAPER", night=NIGHT).closes(CLOSES))):
    w = prepare().run()
    check(f"TC-ONTIME-{tc}", f"{what}: entered at once", w.legs() == RULE and not any(s == TE.CONDOR_LOOK_S for _t, s in w.sleeps), (w.legs(), w.orders, [s for _t, s in w.sleeps][:12]))
w = World(night={**NIGHT, "L3": ("BUY", sym(26250, "CE"))}).closes({k: v + 300 for k, v in CLOSES.items()})
TE.load_strategy_config = lambda s: {"next_open_time": "09:21"}
w.run()
check("TC-ONTIME-0038", "a condor that is set to close later than this minute is not waited for", entered_right(w) and w.first_order() < 1.0, (w.orders, w.legs()))

print("── Tigris 2 with the settings it ships with, and Icefield")
keep_cfg = TS.load_strategy_config
SHIPPED = dict(json.loads(json.dumps(DEFAULT_STRATEGY_CONFIGS["TSG_V2"])), trade_execution_mode="LIVE", lots=2, noon_buy=False, min_entry_iv=0, iv_sl_delta_pts=0)
for day, wing, what in (((2026, 11, 13), sym(26350, "CE"), "its wing costs up to 3.50"), ((2026, 11, 17), sym(26100, "CE"), "on the expiry day up to 5.00")):
    DAY = day
    w = World(night=dict(NIGHT, L3=("BUY", wing)))
    TS.load_strategy_config = lambda s: SHIPPED
    w.closes(CLOSES).run()
    TS.load_strategy_config = keep_cfg
    check("TC-ONTIME-0046", f"{what}, and the condor holds that very one: bought after the condor has sold it",
          w.legs().get("L3") == wing and len(w.legs()) == 4 and 1.5 <= w.first_order() <= 1.9, (w.legs(), w.orders, w.alerts))
DAY = (2026, 11, 13)
w = World(night=dict(NIGHT, L3=("BUY", sym(26100, "CE"))))           # the dearest up to 5.00: the legs say so, but today it buys the one up to 3.50
TS.load_strategy_config = lambda s: SHIPPED
w.closes(dict(CLOSES, L3=4.0, L4=4.2)).run()
TS.load_strategy_config = keep_cfg
check("TC-ONTIME-0046", "the condor holds the wing up to 5.00, which is not bought today: not waited for", w.legs().get("L3") == sym(26350, "CE") and len(w.legs()) == 4 and 1.0 <= w.first_order() <= 1.6, (w.legs(), w.orders))


def as_icefield(w, beside=None):
    """The condor of this world is IC_V4; beside: what stands in the list before it."""
    ICR.IC_REGISTRY["IC_V4"] = ICR.IC_REGISTRY.pop("IC_V2")
    if beside:
        last = ICR.IC_REGISTRY.pop("IC_V4")
        ICR.IC_REGISTRY.update({"IC_V2": beside, "IC_V4": last})
    w.f.ic.strategy_id = "IC_V4"
    BT.LEDGER._providers["IC_V4"] = BT.LEDGER._providers.pop("IC_V2")
    return w


w = as_icefield(World(night=NIGHT)).closes(CLOSES).run()
check("TC-ONTIME-0047", "the condor is Icefield, as on the VPS: waited for", entered_right(w) and 1.5 <= w.first_order() <= 1.9, (w.legs(), w.orders))
w = as_icefield(World(night=NIGHT), beside=NS(manager=NS(is_paper=lambda: False, current_group=lambda: None), engine=None, monitor=None)).closes(CLOSES).run()
check("TC-ONTIME-0047", "Icarus is LIVE too and has nothing open, Icefield is in the way: waited for", entered_right(w) and 1.5 <= w.first_order() <= 1.9, (w.legs(), w.orders))
for night, want_, what in ((dict(NIGHT, L3=("BUY", sym(26250, "CE"))), CE_RULE, "none of its contracts is ours"), (NIGHT, sym(25450, "CE"), "it holds our call: the guard gives the next strike")):
    w = World(night=night)
    for l_ in w.f.ic.current_group().open_legs():
        l_.carried = False
    w.run()
    check("TC-ONTIME-0048", f"a condor opened today, which stays open ({what}): not waited for",
          w.first_order() is not None and w.first_order() < 1.0 and w.legs().get("L1") == want_ and len(w.legs()) == 4, (w.first_order(), w.legs()))
w = World(night=dict(NIGHT, L3=("BUY", CE_RULE)))
for l_ in w.f.ic.current_group().open_legs():
    l_.carried = False
w.f.ic._rt["L3"]["gtt_ids"] = ["G78"]                                # the stop of a leg opened today stays where it is
w.run()
check("TC-ONTIME-0048", "…nor for the stop orders of its legs", w.first_order() is not None and w.first_order() < 1.0 and w.legs().get("L1") == sym(25450, "CE"), (w.first_order(), w.legs()))
w = World(night=NIGHT)
w.k.px[CE_RULE] = 120.0
w.closes(CLOSES).run()
check("TC-ONTIME-0049", "the call stands exactly at the cap of 120: it is still the strike, and still waited for", entered_right(w) and 1.5 <= w.first_order() <= 1.9, (w.legs(), w.orders))

print("── what may change while it waits")
for mode, legs in (("PAPER", RULE), ("OFF", {})):
    w = World(night=NIGHT).closes(CLOSES)
    w.on(0.9, lambda: setattr(w, "mode", mode))
    w.run()
    check("TC-ONTIME-0039", f"set to {mode} while it waits: no real order" + (", the paper trade is opened" if legs else ""), not [o for o in w.orders if o[3] == 130] and w.legs() == legs, (w.orders, w.legs()))
w = World(night=NIGHT).closes(CLOSES)
w.on(0.9, lambda: setattr(w, "blocked", True))
w.run()
check("TC-ONTIME-0040", "KILL while it waits: no order, and none later that day", not [o for o in w.orders if o[3] == 130] and w.m.latched_today(), w.orders)

w = World(night=NIGHT).closes(CLOSES)
BT._db_holders = lambda: {CE_RULE: {"IC_V2": 195}} if w.t < at("09:16:04.3") else {}     # the trade book is read every three seconds
w.run()
check("TC-ONTIME-0041", "the condor has sold, the trade book still shows its row for three seconds: waited for, the strike stays", entered_right(w) and 4.3 <= w.first_order() <= 4.6, (w.orders, w.legs()))
w = World(night=NIGHT).closes(CLOSES)
w.f.ic.current_group = lambda: 1 / 0
w.run("09:16:12")
check("TC-ONTIME-0042", "the condor's state cannot be read: no waiting, no lost day, and the guard has the last word", len(w.legs()) == 4 and w.first_order() < 1.0, (w.orders, w.legs()))

print("── the IV stop of the day")
from app.backtest.ic import ic_synth_wing as SW                      # noqa: E402  (the app's own option prices)
END = int(datetime(2026, 11, 17, 15, 30, tzinfo=IST).timestamp())


def market(spot, t):
    """Every option at a volatility of 12%, whatever the index does."""
    return {sym(k, x): max(0.05, round(SW.bs_price(x == "CE", spot, k, SW.tau_years(int(t), END), 0.12), 2)) for k in range(23800, 26500, 50) for x in ("CE", "PE")}


def stops(move, wait, sid="TSG_V2", put_late=0.0, mode="LIVE"):
    """Last night's shorts are bought back eight seconds into the minute, and NIFTY moves by `move` meanwhile (and goes on moving
    until the put has filled, `put_late` seconds after the call)."""
    keep, first, TE.CONDOR_WAIT_S = F.prices, market(25130.0, at("09:16:0")), wait
    F.prices = lambda: dict(first)
    try:
        w = World(sid, mode=mode, night={"L1": ("SELL", sym(25650, "CE")), "L2": ("SELL", sym(24650, "PE")), "L3": ("BUY", sym(26000, "CE")), "L4": ("BUY", sym(24300, "PE"))})
        TS.load_strategy_config(sid).update(iv_sl_delta_pts=4.5, iv_sl_pct=0, min_entry_iv=0)
        w.k.px.clear()
        w.k.px.update(first)
        w.closes({"L1": 8.0, "L2": 8.0, "L3": 9.0, "L4": 9.5})
        for i in range(1, 41):
            w.on(i / 2, lambda i=i: w.k.px.update(market(25130.0 + move * i / 16, at("09:16:0") + i / 2)))
        sell = w.k.place_sell_entry

        def slow(symbol, *a, **k):
            if put_late and symbol.endswith("PE"):
                w._move(put_late)
            return sell(symbol, *a, **k)
        w.k.place_sell_entry = slow
        w.run("09:16:30")
        return [round(100 * w.m._core.legs[i].iv_threshold, 2) for i in ("L1", "L2")], w
    finally:
        F.prices, TE.CONDOR_WAIT_S = keep, 10


right, off = stops(0, 0, mode="PAPER")[0], {}
for move, wait, late in ((-30, 10, 0), (-10, 10, 0), (10, 10, 0), (30, 10, 0), (30, 0, 0), (20, 10, 6.0), (-20, 0, 6.0)):
    got, w = stops(move, wait, put_late=late)
    fills = [w.m._core.legs[i].entry_price for i in ("L1", "L2")]
    if max(abs(x - y) for x, y in zip(got, right)) > 0.02 or (wait and w.first_order() < 8.0) or fills == [first_[w.m._core.legs[i].symbol] for first_ in [market(25130.0, at("09:16:0"))] for i in ("L1", "L2")]:
        off[(move, wait, late)] = (got, w.first_order(), fills)
check("TC-ONTIME-0043", "LIVE: the orders wait eight seconds, or the put fills six seconds after the call, while NIFTY moves by up to 50 points and its volatility stays: the IV stops "
      "stand where they stand on Paper, at the prices the strikes were chosen from; the fills are the real ones", not off, (right, off))

# ── 4. the pick record ───────────────────────────────────────────────────────────────────────────────────────────────────
for f_ in PR.root().glob("*.jsonl") if PR.root().is_dir() else []:
    f_.unlink()
real_now = real_time.time
w = World(night=NIGHT).closes(CLOSES)
PR.time = w
w.run()
PR.time = real_time
recs = [r for f_ in sorted(PR.root().glob("*.jsonl")) for r in PR.load(f_.stem) if r["kind"] == "ENTRY" and r["sid"] == "TSG_V2"]
check("TC-ONTIME-0050", "the pick record names the second of the prices (09:16:00), not that of the order", len(recs) == 4 and {r["at"] for r in recs} == {"09:16:00"}, [r["at"] for r in recs])

PR.chain_read("TSG_V2", now=real_time.time() - 86400)                 # yesterday's morning ended before its pick (KILL, max loss)
for f_ in PR.root().glob("*.jsonl"):
    f_.unlink()
PR.note_tsg("TSG_V2", "PAPER", "ENTRY", [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 120}], {"CE": [(CE_RULE, 97.0)]}, None)
check("TC-ONTIME-0051", "a stamp left over from a morning that ended early is not used: today's line goes into today's file",
      [f_.stem for f_ in PR.root().glob("*.jsonl")] == [datetime.now(IST).date().isoformat()], [f_.name for f_ in PR.root().glob("*.jsonl")])

# ── a stop order of the condor that cannot be taken off ──
w = World(night=NIGHT).closes(CLOSES)
w.f.ic._rt["L3"]["gtt_ids"] = ["G77"]                                # Zerodha did not take it off this morning
status_, cancel_ = w.k.get_gtt_status, w.k.cancel_gtt_verified
w.k.get_gtt_status = lambda gid: "active" if gid == "G77" else status_(gid)
w.k.cancel_gtt_verified = lambda gid, *a, **k: gid != "G77" and cancel_(gid, *a, **k)
w.on(4.5, lambda: w.f.ic._gtt_leftovers_to_kill())                   # the condor hands it on when its close is done
w.run()
check("TC-ONTIME-0045", "the condor has sold the call, but its old stop order in it is still armed: Tigris 2 does not sell beside it, it takes the next strike and keeps its day",
      w.legs().get("L1") == sym(25450, "CE") and len(w.legs()) == 4 and 4.5 <= w.first_order() <= 5.0, (w.legs(), w.orders, [m for _t, m in w.logs if "ENTRY" in m][-3:]))
for f_ in BT._kill_dir().glob("*_gtt_kill.json"):                    # not for the next morning
    f_.unlink()
BT._KILL_NOW.clear()

# ── STUCK_STOP_20270101 ── (DEF-462) Zerodha takes off NONE of the condor's old stop orders. Each failed try takes its 4.5 seconds, so the condor
# closes its legs one after the other, and Tigris 2 goes ahead after ten seconds, in the middle of it.
CALL_UP, CALL_UP2, PUT_DOWN = sym(25450, "CE"), sym(25600, "CE"), sym(24800, "PE")
OWN = {"L1": ("SELL", CALL_UP), "L2": ("SELL", PE_RULE), "L3": ("BUY", CE_RULE), "L4": ("BUY", sym(24050, "PE"))}     # L2: the very put Tigris 2 sells
SLOWLY = {"L1": 4.9, "L2": 10.9, "L3": 15.4, "L4": 16.0}             # when each leg is closed, in an outage


def outage(closes, back=99.0, mode="LIVE"):
    """back: so many seconds after 09:16:00 the service works again."""
    w = World(mode=mode, night=OWN).closes(closes)
    k, ic = w.k, w.f.ic
    ic._carry_entry_date = "2026-11-12"
    w.armed = {}
    for lid, s_, txn in (("L1", CALL_UP, "BUY"), ("L2", PE_RULE, "BUY"), ("L3", CE_RULE, "SELL")):
        w.armed[lid] = str(k._gtt(s_, 195, k.px[s_] * (1.42 if txn == "BUY" else 0.7), txn, 1.05))
        ic._rt[lid]["gtt_ids"] = [w.armed[lid]]
    off = k.cancel_gtt_verified
    k.cancel_gtt_verified = lambda gid, *a, **kw: w.t >= at("09:16:0") + back and off(gid, *a, **kw)
    w.on(max(closes.values()) + 0.1, lambda: quiet(ic._after_close_housekeeping))      # the condor is done: what is left goes on its list
    w.run("09:16:45")
    sold = {o["tradingsymbol"] for o in k.orders if o["quantity"] == 130 and o["status"] == "COMPLETE"}
    w.beside = sorted(lid for lid, g in w.armed.items() if k.gtts[g]["status"] == "active" and k.gtts[g]["symbol"] in sold)
    for f_ in BT._kill_dir().glob("*_gtt_kill.json"):                # not for the next morning
        f_.unlink()
    BT._KILL_NOW.clear()
    return w


w = outage(SLOWLY)
check("TC-ONTIME-0117", "LIVE, and Zerodha takes off none of the condor's old stop orders: when Tigris 2 goes ahead, one short is closed beside its armed stop order and the other, in the very put Tigris 2 sells, is still to be "
      "closed. It takes the next strike for both, keeps its day, and none of its legs stands beside such a stop order", w.legs() == {"L1": CALL_UP2, "L2": PUT_DOWN, "L3": CE_WING, "L4": PE_WING}
      and w.beside == [] and w.others() == {} and 10.0 <= w.first_order() <= 11.0, (w.legs(), w.beside, w.orders, [m for _t, m in w.logs if "ENTRY" in m][-3:]))
w = outage(SLOWLY, back=3.0)
check("TC-ONTIME-0117", "…the service works again before the first short is closed, its stop order comes off: its strike is free, and only the one whose stop order has not been tried yet is left out",
      w.legs() == {"L1": CALL_UP, "L2": PUT_DOWN, "L3": CE_WING, "L4": PE_WING} and w.beside == [] and w.others() == {}, (w.legs(), w.beside, w.orders))
w = outage({"L1": 1.0, "L2": 1.6, "L3": 2.2, "L4": 3.0}, back=0.5)
check("TC-ONTIME-0117", "…it works again at once, and the condor is done in three seconds: the strikes of the rule, as on every ordinary morning", entered_right(w) and w.beside == [] and w.first_order() < 3.0,
      (w.legs(), w.beside, w.orders))
w = outage(SLOWLY, mode="PAPER")
check("TC-ONTIME-0118", "the outage with Tigris 2 on Paper: the strikes of the rule at once, and no real order", w.legs() == RULE and w.first_order() is None, (w.legs(), w.orders))

# ── two baskets of one account ──
print("── two baskets on one account")
from app.engine import entry_turn as ET                              # noqa: E402


def together(modes=("LIVE", "LIVE"), accounts=lambda sid: {"ZERODHA"}, takes=0.25, wait=5.0, fail=False):
    """Two entries begin in the same instant, on real threads → do they overlap? how long do both take?"""
    keep, BT._accounts, ET.WAIT_S, spans = (BT._accounts, ET.WAIT_S), accounts, wait, []
    ET._TURNS.clear()

    def enter(sid, mode):
        try:
            with ET.entry_turn(sid, mode):
                t = real_time.monotonic()
                real_time.sleep(takes)
                spans.append((t, real_time.monotonic()))
                if fail:
                    raise RuntimeError("refused")
        except RuntimeError:
            pass
    th = [threading.Thread(target=enter, args=x) for x in zip(("TSG_V1", "TSG_V2"), modes)]
    [t.start() for t in th]
    [t.join() for t in th]
    BT._accounts, ET.WAIT_S = keep
    (a, b), (c, d) = sorted(spans)
    return c < b, max(b, d) - a


check("TC-ONTIME-0100", "LIVE on one account: one basket after the other, also when the first one is refused",
      not together()[0] and not together(fail=True)[0])
check("TC-ONTIME-0100", "on Paper, and on two accounts, both at once", together(("PAPER", "PAPER"))[0] and together(("LIVE", "PAPER"))[0] and together(accounts=lambda sid: {sid})[0])
check("TC-ONTIME-0101", "the first one hangs: the second waits its limit and goes ahead", together(takes=1.2, wait=0.3)[0])
check("TC-ONTIME-0103", "a change of account waits for the last position to close, so its orders can go to either account: one after the other all the same",
      not together(accounts=lambda sid: {"ZERODHA"} if sid == "TSG_V1" else {"ANGELONE", "ZERODHA"})[0])


def unknown(sid):
    if sid == "TSG_V2":
        raise RuntimeError("the bindings cannot be read")
    return {"ZERODHA"}


check("TC-ONTIME-0103", "…and when the account of one of them cannot be told", not together(accounts=unknown)[0] and not together(accounts=lambda sid: set() if sid == "TSG_V2" else {"ANGELONE"})[0])
ET._TURNS.clear()
keep, BT._accounts, seen = BT._accounts, lambda sid: {"ZERODHA"}, []


def first():
    with ET.entry_turn("TSG_V1", "LIVE"):
        real_time.sleep(0.1)
        ET.orders_through()
        real_time.sleep(0.6)                                         # its message to Telegram
        seen.append("first told")


def second():
    real_time.sleep(0.03)
    with ET.entry_turn("TSG_V2", "LIVE"):
        seen.append("second trades")


th = [threading.Thread(target=x) for x in (first, second)]
[t.start() for t in th]
[t.join() for t in th]
free_ = ET._TURNS["ZERODHA"].acquire(blocking=False)
BT._accounts = keep
ET._TURNS.clear()
check("TC-ONTIME-0104", "the orders of the first are through: the second does not wait for its message, and the turn is free afterwards", seen == ["second trades", "first told"] and free_, (seen, free_))
turns = []


@contextlib.contextmanager
def noted(sid, mode):
    turns.append((sid, mode, "in"))
    yield
    turns.append((sid, mode, "out"))


TE.entry_turn, keep_turn = noted, TE.entry_turn
w = World()
told = w.m._notify_group_entry
w.m._notify_group_entry = lambda *a, **k: (turns.append("message"), told(*a, **k))[1]
keep_through, TS.orders_through = TS.orders_through, lambda: turns.append(len([o for o in w.orders if o[3] == 130]))
w.run("09:16:20")
check("TC-ONTIME-0102", "Tigris 2 sends its orders inside its turn, and gives it on after the fourth, before its message",
      turns == [("TSG_V2", "LIVE", "in"), 4, "message", ("TSG_V2", "LIVE", "out")] and entered_right(w), turns)
turns.clear()
w = World()
w.k.reject[PE_RULE] = "Insufficient funds"
new_ = w.k._new_order
w.k._new_order = lambda s_, *a, **k: (w.k.reject.update({PE_RULE: "Insufficient funds"}), new_(s_, *a, **k))[1]
TS.TsgManager._alert = lambda s, code, msg, **kw: turns.append(code)
w.run("09:16:20")
TE.entry_turn, TS.orders_through = keep_turn, keep_through
check("TC-ONTIME-0102", "…and when an order is refused and the basket is undone, before it says so", turns[:3] == [("TSG_V2", "LIVE", "in"), turns[1], "TSG_ENTRY_UNWIND"] and isinstance(turns[1], int) and w.mine() == {}, turns)
turns.clear()
w = icarus_live()
ICE.entry_turn, told = noted, w.f.ic._notify_entry
w.f.ic._notify_entry = lambda *a, **k: (turns.append("message"), told(*a, **k))[1]
keep_through, F.ICM._orders_through = F.ICM._orders_through, lambda: turns.append(len([o for o in w.orders if o[3] == 195]))
w.run("09:18:20")
F.ICM._orders_through = keep_through
icarus_done()
check("TC-ONTIME-0102", "Icarus and Icefield too", turns == [("IC_V2", "LIVE", "in"), 4, "message", ("IC_V2", "LIVE", "out")] and len(condor_of(w)) == 4, turns)

# ── the contract list is read before the minute ──────────────────────────────────────────────────────────────────────────
print("── the contract list")
import pandas as pd                                                  # noqa: E402
from app.fetcher import zerodha_instruments as ZI                    # noqa: E402

READS, _load, TODAY = [], ZI.load_instruments_df, date.today()
SEL.write_audit_log = ZI.write_audit_log = lambda *a, **k: None


def counted(*a, **k):
    READS.append(threading.current_thread().name)
    real_time.sleep(0.05)
    return _load(*a, **k)


ZI.load_instruments_df = counted


def write_list(extra=0):
    """A list as Zerodha gives it: NIFTY with two expiries, BANKNIFTY, a future, the index."""
    near, far = TODAY + timedelta(days=3), TODAY + timedelta(days=10)
    rows = [(100 + n, f"NIFTY{'N' if e == near else 'F'}{k}{t}", "NIFTY", e, k, t, "NFO-OPT", "NFO")
            for n, (e, k, t) in enumerate((e, k, t) for e in (near, far) for k in range(23000, 27300 + extra, 50) for t in ("CE", "PE"))]
    rows += [(9001, "BANKNIFTYN55000CE", "BANKNIFTY", near, 55000, "CE", "NFO-OPT", "NFO"), (9002, "NIFTYNFUT", "NIFTY", near, 0, "FUT", "NFO-FUT", "NFO"),
             (256265, "NIFTY 50", "NIFTY 50", None, 0, "EQ", "INDICES", "NSE")]
    ZI.STATE_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["instrument_token", "tradingsymbol", "name", "expiry", "strike", "instrument_type", "segment", "exchange"]).to_csv(ZI.INSTRUMENTS_PATH, index=False)
    return near


class Broker:
    def ltp(self, keys):
        return {"NSE:NIFTY 50": {"last_price": 25123.4}}

    def quote(self, keys):
        return {x: {"last_price": 10.0 + int(x[-7:-2]) % 90} for x in keys}


assert str(ZI.INSTRUMENTS_PATH).startswith(os.environ["HOME"]) and ".scalp-app" in str(ZI.INSTRUMENTS_PATH)
SEL.warm_list()
check("TC-ONTIME-0070", "no list on this computer: nothing is read ahead and nothing is downloaded", not READS and not SEL._LIST, (READS, SEL._LIST.get("key")))
near = write_list()
SEL.warm_list()
SEL.warm_list()
a = SEL.snapshot_weekly_chain(Broker(), None, None, strike_range=3000)
check("TC-ONTIME-0071", "read ahead once; the look at the prices does not read it again", len(READS) == 1, READS)
SEL._LIST.clear()
b = SEL.snapshot_weekly_chain(Broker(), None, None, strike_range=3000)
want = sorted(f"NIFTYN{k}{t}" for k in range(23000, 27300, 50) for t in ("CE", "PE") if abs(k - 25123.4) <= 3000)
check("TC-ONTIME-0072", "the chain is the same as from the whole list: the nearest expiry, NIFTY's options only, inside the band",
      a == b and a[0] == near and sorted(r["tradingsymbol"] for r in a[1]) == want and sorted(a[2]) == want, (a[0], len(a[1]), len(want)))
a[1][0]["strike"] = -1
check("TC-ONTIME-0072", "what a strategy does to its rows does not reach the next one", SEL.snapshot_weekly_chain(Broker(), None, None, strike_range=3000)[1][0]["strike"] == b[1][0]["strike"])
READS.clear()
SEL._LIST.clear()
ts_ = [threading.Thread(target=SEL.snapshot_weekly_chain, args=(Broker(), None, None)) for _ in range(5)]
[t.start() for t in ts_]
[t.join() for t in ts_]
check("TC-ONTIME-0073", "five strategies in the same moment: the list is read once", len(READS) == 1, READS)
write_list(extra=500)
c_ = SEL.snapshot_weekly_chain(Broker(), None, None, strike_range=3000)
check("TC-ONTIME-0074", "a new list on the disk is used at the next look", len(READS) == 2 and len(c_[1]) > len(a[1]), (len(READS), len(c_[1]), len(a[1])))
SEL.date = type("D", (date,), {"today": classmethod(lambda cls: TODAY + timedelta(days=1))})
SEL.warm_list()
SEL.date = date
check("TC-ONTIME-0074", "a new day reads it anew (what expired yesterday goes)", len(READS) == 3, READS)
READS.clear()
ZI.load_instruments_df = lambda *a, **k: (READS.append("x"), 1 / 0)
SEL._LIST.clear()
for _ in range(4):
    SEL.warm_list()
check("TC-ONTIME-0075", "a list that cannot be read is tried once ahead of the entry, not every five seconds; the entry still tries it itself",
      READS == ["x"] and SEL.snapshot_weekly_chain(Broker(), None, None) == (None, [], {}) and len(READS) == 2, READS)
ZI.load_instruments_df = _load
ahead = []
for m_ in (SEL,):
    m_.warm_list = ICE.warm_list = lambda: ahead.append(1)
for sid, mode, want_ in (("TSG_V2", "PAPER", True), ("TSG_V2", "OFF", False)):
    ahead.clear()
    World(sid, start="09:14:00", mode=mode).run("09:15:30")
    check("TC-ONTIME-0076", f"Tigris 2 on {mode}: the list is {'kept ready' if want_ else 'left alone'} before the entry", bool(ahead) == want_, len(ahead))
for mode, want_ in (("PAPER", True), ("OFF", False)):
    ahead.clear()
    w = Icarus("09:14:00")
    w.cfg["trade_execution_mode"] = mode
    w.run("09:15:30")
    check("TC-ONTIME-0076", f"Icarus on {mode}: the list is {'kept ready' if want_ else 'left alone'} before the entry", bool(ahead) == want_, len(ahead))

# ── 5. many mornings ─────────────────────────────────────────────────────────────────────────────────────────────────────
print("── 5. 300 mornings by chance: late closes, failed reads, slow answers, prices that jump, orders filled in parts")
worst, late, moved, opened, other, days = [], 0, [], 0, 0, int(os.environ.get("ONTIME_SEEDS", "300"))
for seed in range(days):
    r = random.Random(seed)
    w = World(r.choice(("TSG_V1", "TSG_V2")), start=f"09:15:{r.uniform(40, 46):.2f}", chain_takes=r.choice((0.2, 0.5, 1.0, 3.0)), step_takes=r.choice((0, 0.05, 0.3)),
              night=r.choice((None, NIGHT, same)))
    w.bad = [r.choice(("none", "no rows", "no prices"))] * r.choice((0, 0, 0, 1, 2, 4))
    if w.others():
        w.closes({i: None if r.random() < 0.04 else s * r.choice((1, 1, 1.5, 3)) for i, s in CLOSES.items()})
    for _ in range(r.randrange(4)):
        s, mul = r.choice((CE_RULE, PE_RULE, CE_WING, PE_WING)), r.uniform(0.8, 1.25)
        w.on(r.uniform(0.01, 9), lambda s=s, mul=mul: w.k.px.update({s: round(w.k.px[s] * mul, 2)}))
    if r.random() < 0.2:
        w.k.partial_once[r.choice((CE_RULE, PE_RULE, CE_WING, PE_WING))] = 65
    w.run("09:16:59")
    got, mine = w.legs(), w.mine()
    book = {l.symbol: (-l.qty if l.is_short else l.qty) for l in w.m._core.legs.values() if l.state == L_OPEN} if w.m._core else {}
    if mine != book or w.k.open_orders() or len([o for o in w.orders if o[1] == "SELL" and o[3] == 130 and o[2] in (CE_RULE, PE_RULE)]) > 4:
        worst.append((seed, mine, book, w.orders))
    if got and min(w.looks) > 0.61:                                  # (a pass of 0.3 s may be under way when the minute starts, and the next takes as long)
        late += 1
    stuck = {l.symbol for l in w.f.ic_legs().values() if l.state == L_OPEN}
    if len(got) == 4 and any(w.read[got[i]] != w.read[x] for i, x in rule(w.read).items()) and not stuck:      # every leg of the condor closed in time, and still another strike
        moved.append((seed, got, rule(w.read), w.looks, w.orders, [m for _t, m in w.logs if "ENTRY" in m]))
    other += len(got) == 4 and rule(w.read) != RULE
    opened += len(got) == 4
check("TC-ONTIME-0060", f"{days} mornings: the account holds what Tigris's book says, nothing is left working, no leg is opened twice", not worst, worst[:2])
check("TC-ONTIME-0061", "and the first look at the prices was in time on every one of them", late == 0, late)
check("TC-ONTIME-0062", f"{opened} of them opened four legs, each at the strikes of the prices it had read, unless a leg of the condor never closed ({other} had read "
      "prices that had moved by then)", opened > days * 0.7 and not moved and (other or days < 200), moved[:2])

print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED: " + "; ".join(FAILS))
sys.exit(1 if FAILS else 0)
