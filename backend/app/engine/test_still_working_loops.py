# backend/app/engine/test_still_working_loops.py
#
# ── STILL_WORKING_20261224 ── (TD-343) THE REAL LOOPS report their passes, and a real day is silent.
#
# Every strategy's own loop code runs here from before the open to after the close (Icarus from a
# Friday to the expiry Tuesday) on a fake clock, the four core managers on the live-account harness.
# When a loop sleeps, the clock moves on and the watcher looks every 30 s, exactly as its thread does.
# Then the same loops are broken: a pass that raises, a pass that hangs, a broker without prices.
#   PYTHONPATH=backend python3 backend/app/engine/test_still_working_loops.py
from __future__ import annotations

import contextlib
import io
import os
import re
import sys
import textwrap
import threading
import time as real_time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Optional

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + "/app/engine")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_fleet_live as F                                          # noqa: E402
from app.engine.brk import brk_engine as BRK                         # noqa: E402
from app.engine.brk import brk_manager as BRM                        # noqa: E402
from app.engine.brk import brk_runtime as BRR                        # noqa: E402
from app.engine.emc import ember_engine as EME                       # noqa: E402  ── EMBER_F_20270101 ──
from app.engine.emc import ember_manager as EMM                      # noqa: E402
from app.engine.emc import emc_runtime as EMR                        # noqa: E402
from app.engine.ic import ic_engine as ICE                           # noqa: E402
from app.engine.ic import ic_runtime as ICR                          # noqa: E402
from app.engine.orb import orb_engine as ORB                         # noqa: E402
from app.engine.tma import tma_selection_loop as T1L                 # noqa: E402
from app.engine.tma import tma_tick_engine as T1T                    # noqa: E402
from app.engine.tma2 import tma2_selection_loop as T2L               # noqa: E402
from app.engine.tma2 import tma2_tick_engine as T2T                  # noqa: E402
from app.engine.tsg import tsg_engine as TE                          # noqa: E402
from app.engine.tsg import tsg_manager as TS                         # noqa: E402
from app.engine.tsg import tsg_v2_manager as V2                      # noqa: E402
from app.engine.vet import vet_selection_loop as VL                  # noqa: E402
from app.execution.execution_router import ExecutionRouter           # noqa: E402
from app.services import still_working as SW                         # noqa: E402

IST, PASSED, FAILS = F.IST, [0], []
FRI, MON, TUE = (2026, 11, 13), (2026, 11, 16), (2026, 11, 17)       # Tuesday = the harness's expiry day


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


def at(day, hms):
    return datetime(*day, *(int(x) for x in hms.split(":")), tzinfo=IST).timestamp()


REAL_STOPS, REAL_OPEN = SW._stops_stand, SW._open_live      # the real readers, for section 5
OUT = []                                       # (LIVE?, text, phone?) of every alert and note
SW._alert = lambda msg, live, sid="", phone=True: OUT.append((live, msg, live and phone))
SW._good_news = lambda msg, live, sid="", phone=True: OUT.append((live, msg, live and phone))
SW.write_audit_log = lambda *a, **k: None
HELD = {}                                      # strategy → does it hold a LIVE position now?


class World:
    """The clock, the broker's price service and the watcher."""

    def __init__(self, sid, day=FRI, start="08:40", mode="LIVE"):
        OUT.clear()
        SW._beats.clear()
        SW._sched.__init__()
        self.sid, self.t, self.end, self.eng = sid, at(day, start), None, None
        self.mono0, self.blind, self.f, self.looks = self.t - 500.0, (0, 0), None, 0
        SW._clock, SW._mono = self.time, self.monotonic
        SW._logged_in, SW._mode = (lambda now: True), (lambda s: mode)
        SW._launched = lambda sids: [s for s in sids if s == sid]
        SW._open_live = lambda s: bool(HELD[s]()) if s in HELD else False
        self.w = SW.Watcher()
        self.next_look = self.t

    # the module `time` of the loop under test
    def time(self):
        return self.t

    def monotonic(self):
        return self.t - self.mono0

    def __getattr__(self, name):
        return getattr(real_time, name)

    def sleep(self, seconds):
        until = self.t + max(0.001, float(seconds))
        while self.next_look <= until:
            self._at(self.next_look)
            self.w.tick()
            self.looks += 1
            self.next_look += 30
        self._at(until)
        if self.t >= self.end:
            self.eng._running, self.eng._stop = False, True

    def _at(self, t):
        self.t = t
        if self.f is not None:
            self.f.now = self.now()

    def now(self):
        return datetime.fromtimestamp(self.t, IST)

    # the broker's price service
    def get_data_kite(self):
        return self

    def is_ready(self):
        return True

    def ltp(self, keys):
        if self.blind[0] <= self.t < self.blind[1]:
            raise ConnectionError("Read timed out")
        return {k: {"last_price": self.f.kite.px.get(k.split(":", 1)[-1], 25000.0)} for k in keys}

    quote = ltp

    def run(self, target, to, day=FRI):
        self.end = at(day, to)
        with contextlib.redirect_stdout(io.StringIO()):
            target()
        return self

    def no_prices(self, frm, to, day=FRI):
        self.blind = (at(day, frm), at(day, to))
        return self


def wrap(eng, name, w, frm, what, day=FRI):
    """From `frm` on, the method raises, or hangs once for `what` seconds."""
    real, state = getattr(eng, name), {"hung": False}

    def broken(*a, **k):
        if w.t >= at(day, frm):
            if what == "raises":
                raise RuntimeError("broken")
            if not state["hung"]:
                state["hung"] = True
                w.sleep(what)
        return real(*a, **k)
    setattr(eng, name, broken)


def texts():
    return [m for _live, m, _phone in OUT]


def silent(name, w, least_good=0):
    b = SW._beats.get(w.sid)
    check(name, not OUT and b is not None and b.good >= least_good and w.looks > 600,
          f"alerts {OUT} passes with prices {b and b.good} looks {w.looks}")


# ── the four core managers, each under its own engine ────────────────────
def icarus(mode="LIVE", entry_takes=273):
    w = World("IC_V2", mode=mode)
    w.f = f = F.Fleet()
    f.now = w.now()
    ICE.time, ICE.now_ist = w, w.now
    ICE.load_strategy_config = lambda sid: {"exit_mode": "NEXT_OPEN"}
    eng = w.eng = ICE.ICEngine(f.ic, w)
    eng._cfg = lambda: {"entry_time": "09:18", "exit_mode": "NEXT_OPEN", "next_open_time": "09:16",
                        "expiry_exit_time": "15:28", "exit_time": "15:28"}

    def entry(cfg):
        w.sleep(entry_takes)                   # the slowest healthy entry: fills time out and are undone
        f.ic_enter()
        return "FINAL"
    eng._attempt_entry = entry
    eng._running = True
    ICR.IC_REGISTRY["IC_V2"] = NS(manager=f.ic, engine=eng)
    HELD["IC_V2"] = f.ic.has_open_group
    return w


def tigris(sid, mode="LIVE", entry_takes=205):
    w = World(sid, mode=mode)
    w.f = f = F.Fleet()
    f.now = w.now()
    TE.time, TE.now_ist = w, w.now
    TS._now_ist = V2._now_ist = w.now
    TS._ts = V2._ts = lambda: int(w.t)
    V2.insert_paper_trade = TS.insert_paper_trade
    f.kite.px.update({F.sym(25300, "PE"): 290.0, F.sym(24950, "CE"): 255.0})
    TS.load_strategy_config(sid).update(noon_buy=False)
    m = f.ts if sid == "TSG_V1" else V2.TsgV2Manager(executor=ExecutionRouter(f.kite), quote_fn=lambda s: {})
    m._sleep, m._clock = f.kite.clock.sleep, f.kite.clock
    eng = w.eng = TE.TsgEngine(m, w)
    eng._cfg = lambda: dict(TS.load_strategy_config(sid), entry_time="09:16", exit_time="15:26",
                            trade_execution_mode=mode)
    TE.resolve_execution_mode = lambda s: (mode, False)
    rows = [{"tradingsymbol": s, "instrument_type": s[-2:], "strike": int(s[10:15]),
             "instrument_token": 1000 + int(s[10:15])} for s in f.kite.px]

    eng._chain = lambda: (F.EXP, rows, dict(f.kite.px))
    enter = m.enter_day

    def enter_day(chain, *, mode):             # ── ENTRY_ON_TIME_20270101 ── the time goes into the orders (a read this slow is too late now)
        w.sleep(entry_takes)
        return enter(chain, mode=mode)
    m.enter_day = enter_day
    eng._running = True
    HELD[sid] = m.has_open_day
    return w


class Candles(dict):
    """The finished NIFTY candles as the tick engine finds them: 09:15 to 15:14, none while blind."""

    def __init__(self, w):
        super().__init__()
        self.w = w

    def get(self, ts, default=None):
        hm = datetime.fromtimestamp(ts, IST).strftime("%H:%M")
        if not "09:15" <= hm < "15:15" or self.w.blind[0] <= ts < self.w.blind[1]:
            return None
        return {"ts": ts, "open": 25100.0, "high": 25101.0, "low": 25099.0, "close": 25100.0}


def minute_timer(w, module, on_minute):
    """The tick engine's real minute timer, without its socket."""
    module.time = w
    cls = module.TMA2TickEngine if hasattr(module, "TMA2TickEngine") else module.TMATickEngine
    eng = w.eng = cls.__new__(cls)
    eng._stop, eng._lock, eng._builders, eng._tag = False, threading.Lock(), {}, "TEST"
    eng.chain, eng._spot_candles, eng.on_minute_cb = F._T2Chain(w.f.kite), Candles(w), on_minute
    return eng._boundary_timer


QUIET_SIGNALS = NS(on_spot_candle=lambda c: [], xover_ts_for=lambda *a, **k: None)


def timberwolf(mode="LIVE"):
    w = World("TMA_V2", mode=mode)
    w.f = f = F.Fleet()
    f.now = w.now()
    T2L.time = w
    w.coord = T2L.TMA2MinuteCoordinator(QUIET_SIGNALS, f.t2, 15 * 60 + 25)
    T2L._RUNTIME["manager"] = f.t2
    HELD["TMA_V2"] = lambda: f.t2.group is not None
    w.loop = minute_timer(w, T2T, lambda *a: w.coord.on_minute(*a))
    return w


def tomahawk():
    w = World("TMA_V1")
    w.f = F.Fleet()
    T1L.time = w
    nothing = lambda *a, **k: None                                               # noqa: E731
    w.coord = T1L.TMAMinuteCoordinator(QUIET_SIGNALS, NS(note_chain=nothing, on_minute=nothing, force_eod=nothing,
                                                         on_signal=nothing), 15 * 60 + 25)
    w.loop = minute_timer(w, T1T, lambda *a: w.coord.on_minute(*a))
    return w


def velvet(inner=lambda ts, candle: None):
    """Velvet's per-minute function is a closure: its own source text runs here."""
    w = World("VET_V1")
    w.f = F.Fleet()
    src = Path(VL.__file__).read_text(encoding="utf-8")
    a = src.index("    # ── the per-minute coordinator ──")
    ns = dict(vars(VL), _on_minute_inner=inner, Optional=Optional)
    exec(compile(textwrap.dedent(src[a:src.index("    # ── VET_FG_LIVE_20261209 ── say a flip-guard", a)]),
                 "velvet<on_minute>", "exec"), ns)
    timer = minute_timer(w, T2T, ns["on_minute"])
    w.loop = lambda: timer()
    return w


print("── 1. the real loops on a day without trouble: every pass is reported, nobody is alerted")
w = icarus()
w.run(w.eng._loop, "16:00", TUE)
silent("TC-BEAT-0070 Icarus from Friday 08:40 to the expiry Tuesday 16:00: slow entry, carried over the weekend, morning "
       "close, new entry, expiry close", w, least_good=10_000)
w = icarus(mode="PAPER")
w.run(w.eng._loop, "16:00")
silent("TC-BEAT-0071 Icarus on PAPER, one day", w, least_good=5_000)
for n, sid in ((72, "TSG_V1"), (73, "TSG_V2")):
    w = tigris(sid)
    w.run(w.eng._loop, "16:00")
    silent(f"TC-BEAT-00{n} {sid}: 205 s of entry at 09:16, one check a minute, closed at 15:26", w, least_good=300)
w = timberwolf()
w.f.t2_enter((9, 20))
check("     (Timberwolf holds a LIVE position)", w.f.t2.group is not None and w.f.t2.group["mode"] == "LIVE", w.f.crit)
w.run(w.loop, "15:50")
silent("TC-BEAT-0074 Timberwolf holding a LIVE position, on the real minute timer", w, least_good=300)
w = tomahawk()
w.run(w.loop, "15:50")
silent("TC-BEAT-0075 Tomahawk on the real minute timer", w, least_good=300)
w = velvet()
w.run(w.loop, "15:29")
silent("TC-BEAT-0076 Velvet's own per-minute function on the real minute timer", w, least_good=300)


def minor(sid):
    w = World(sid)
    w.f = F.Fleet()
    nothing = lambda *a, **k: None                                               # noqa: E731
    if sid == "ORB_V1":
        eng = w.eng = ORB.OrbEngine.__new__(ORB.OrbEngine)
        ORB.time, ORB.now_ist = w, w.now
        eng.gm, eng._roll_day, eng._replay_if_pending = NS(pos=None, mode=lambda: "LIVE"), nothing, lambda now: False
        eng._spot_ltp = lambda: None if w.blind[0] <= w.t < w.blind[1] else 25100.0
        eng._fold_spot = nothing
    elif sid == "BRK_V1":
        eng = w.eng = BRK.BrkEngine.__new__(BRK.BrkEngine)
        BRK.time, BRK.now_ist = w, w.now
        eng.gm, eng.core = NS(pos=None), NS(s1=None, s2=None, guard=NS(frozen=False))
        eng._day, eng._last_eval_min = "", None
        eng._roll_day = eng._try_select = eng._eval_minute = eng._tick_exits = nothing
    else:
        eng = w.eng = EME.EmberEngine.__new__(EME.EmberEngine)
        eng.clock, eng.sleep, eng.tick = w.time, w.sleep, nothing
    eng._running = True
    return w


for n, sid in ((77, "ORB_V1"), (78, "BRK_V1"), (79, "EMC_V1")):
    w = minor(sid)
    w.run(w.eng._loop, "16:00")
    silent(f"TC-BEAT-00{n} {sid}: its real loop, one day", w, least_good=1_000 if sid == "ORB_V1" else 0)

print("── 2. a pass that raises every time, and a pass that hangs")
w = icarus()
wrap(w.eng, "_step", w, "10:42:00", "raises")
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0080 Icarus's step raises from 10:42: one alert, and its stops at the broker are really there",
      texts() == ["Icarus has not checked the market since 10:41. Its stop-loss orders at the broker still stand, but the "
                  "app is not watching its live position. Restart the app."] and OUT[0][2], (OUT, w.now()))
w = icarus()
wrap(w.eng, "_step", w, "10:42:00", 20 * 60)
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0081 Icarus hangs for 20 minutes: one alert and one note",
      len(OUT) == 2 and texts()[1] == "Icarus is checking the market again (11:02). It had stopped at 10:41.", OUT)
for n, sid, name in ((82, "TSG_V1", "Tigris"), (83, "TSG_V2", "Tigris 2")):
    w = tigris(sid)
    wrap(w.eng, "_step", w, "10:42:00", "raises")
    w.run(w.eng._loop, "11:30")
    check(f"TC-BEAT-00{n} {name}'s step raises: nothing stands at the broker, and the alert sends the user to Kite",
          texts() == [f"{name} has not checked the market since 10:41. It has a live position open that the app is not "
                      f"watching. Check Kite, then restart the app."], OUT)
w = timberwolf()
w.f.t2_enter((9, 20))
wrap(w.coord, "on_minute", w, "10:42:00", "raises")
w.run(w.loop, "11:30")
check("TC-BEAT-0084 Timberwolf's minute raises: one alert, its stop at the broker is really there",
      texts() == ["Timberwolf has not checked the market since 10:41. Its stop-loss orders at the broker still stand, but "
                  "the app is not watching its live position. Restart the app."], OUT)
w = velvet()
w.run(w.loop, "10:42:00")
w.end = at(FRI, "11:30")
w.eng._stop = False
w.eng.on_minute_cb = lambda *a: 1 / 0
w.run(w.eng._boundary_timer, "11:30")
check("TC-BEAT-0085 Velvet's minute raises: one alert", len(OUT) == 1 and texts()[0].startswith(
      "Velvet has not checked the market since 10:42. No live position is open."), OUT)


def velvet_inner_fails(ts, candle):
    raise RuntimeError("broken")


w = velvet(velvet_inner_fails)
w.run(w.loop, "11:30")
check("TC-BEAT-0086 … also when the error is caught inside Velvet's own minute (only the log knew)",
      texts() == ["Velvet has not started checking the market today. No live position is open. Restart the app."], OUT)
for n, sid, name in ((87, "ORB_V1", "Outrider"), (88, "BRK_V1", "Breaker"), (89, "EMC_V1", "Ember")):
    w = minor(sid)
    wrap(w.eng, {"ORB_V1": "_spot_ltp", "BRK_V1": "_roll_day", "EMC_V1": "tick"}[sid], w, "10:42:00", "raises")
    w.run(w.eng._loop, "11:30")
    check(f"TC-BEAT-00{n} {name}'s loop raises: one alert",
          len(OUT) == 1 and texts()[0].startswith(f"{name} has not checked the market since 10:41."), OUT)

print("── 3. the broker's price service does not answer")
w = icarus().no_prices("10:42:00", "10:52:00")
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0090 Icarus without prices from 10:42 to 10:52: one alert, one note",
      texts() == ["Icarus cannot see prices since 10:42. Its stop-loss orders at the broker still stand; its other exits wait "
                  "for prices.", "Icarus can see prices again (10:52). They were missing since 10:42."], OUT)
for n, sid, name in ((91, "TSG_V1", "Tigris"), (92, "TSG_V2", "Tigris 2")):
    w = tigris(sid).no_prices("10:42:00", "10:52:00")
    w.run(w.eng._loop, "11:30")
    check(f"TC-BEAT-00{n} {name} without prices: its silent return is reported, one alert, one note",
          texts() == [f"{name} cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite.",
                      f"{name} can see prices again (10:52). They were missing since 10:42."], OUT)
    w = tigris(sid)
    w.f.kite.px, full = dict(w.f.kite.px), w.f.kite.px
    lost = F.S_IC_CE                                    # the short call it holds
    w.ltp = w.quote = lambda keys, w=w, lost=lost: {
        k: {"last_price": 0 if w.t >= at(FRI, "10:42:00") and k.endswith(lost) else w.f.kite.px.get(k[4:], 25000.0)}
        for k in keys}
    w.run(w.eng._loop, "11:30")
    check(f"TC-BEAT-00{n} … also when only one of the contracts it holds has no price",
          len(OUT) == 1 and texts()[0].startswith(f"{name} cannot see prices since 10:42."), OUT)
w = timberwolf().no_prices("10:42:00", "10:52:00")
said = []
w.coord.notify = lambda msg, severity="warning": said.append(msg)
w.run(w.loop, "11:30")
check("TC-BEAT-0093 Timberwolf without NIFTY candles: its own alarm speaks, ours does not repeat it",
      not OUT and len(said) == 2 and "no spot candle for 3+ minutes" in said[0] and "back after" in said[1], (OUT, said))
w = timberwolf().no_prices("09:00:00", "15:30:00")
w.coord.notify = said.append
said.clear()
w.run(w.loop, "15:50")
check("TC-BEAT-0094 Timberwolf's price socket never comes up: its own alarm never arms, so this one speaks, once",
      not said and texts() == ["Timberwolf cannot see prices since 09:16. No live position is open."], (OUT, said))
w = minor("ORB_V1").no_prices("10:42:00", "10:52:00")
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0095 Outrider without NIFTY: one alert, one note", len(OUT) == 2 and texts()[0].startswith(
      "Outrider cannot see prices since 10:42."), OUT)

def ember(mode="LIVE", held=True, gtt=False):
    """── EMBER_F_20270101 ── Ember's real engine, manager and price reader on a day that is set up. Only its once-a-minute decisions are left out: they ask
    for the prices of the options it may buy, as the real ones do, and buy nothing. gtt = the stop of its trade is an order at Zerodha too."""
    from app.engine.snx_v1.sphinx_manager import SphinxPosition
    w = World("EMC_V1", mode=mode)
    w.f = F.Fleet()
    w.f.kite.px["EMBER"], w.sold = 60.0, []
    gm = w.gm = EMM.EmberManager(NS(), cfg_fn=lambda: {"trade_execution_mode": mode}, notifier=NS(), clock=w.time, sleep=w.sleep)
    gm.stop_at_zerodha = lambda: gtt
    gm.close_trade = lambda **k: (w.sold.append(w.now().strftime("%H:%M")), setattr(gm, "pos", None), 60.0)[2]
    eng = w.eng = EME.EmberEngine(gm, w, clock=w.time, sleep=w.sleep, trading_day_fn=lambda d: True, history_fn=lambda *a: {})
    eng._reset_day(w.now().date())
    eng.ds, eng.first_m, eng.ready, eng.fixed, eng._adopted, eng._hist_day = EME.day_start(int(w.t)), 0, True, True, True, eng.day
    eng._fill = eng._decide = eng._keep_lines = lambda now_i: None
    eng._ask = lambda now_i: eng.feed.quotes(["NFO:CANDIDATE"]) if gm.pos is None else None
    if held:
        gm.pos = SphinxPosition(row_id=None, symbol="EMBER", token=1, side="CE", leg="trend", entry_px=60.0, qty=65, lots=1, mode=mode, sl=40.0, tp=None,
                                entry_ts=int(w.t), sig_ts=int(w.t), mark=60.0, carried=False)
    EMR._MANAGER = gm
    HELD["EMC_V1"] = lambda: gm.pos is not None and gm.pos.mode == "LIVE"
    eng._running = True
    return w


def breaker(mode="LIVE", gtt="G1"):
    """Breaker's real exit check and price reader, holding a trade."""
    w = minor("BRK_V1")
    SW._mode = lambda s: mode
    w.f.kite.px["BREAKER"] = 60.0
    eng = w.eng
    del eng._tick_exits
    eng.broker = w
    eng.core = BRK.BrkCore({})
    eng.core.s1 = eng.core.s2 = None
    pos = BRM.BrkPosition(symbol="BREAKER", entry_px=60.0, sl_px=40.0, tp_px=120.0, qty=65, lots=1, mode=mode, gtt_id=gtt)
    eng.gm = w.gm = NS(pos=pos)
    w.gm.close_trade = lambda **k: setattr(w.gm, "pos", None)
    BRR._MANAGER = w.gm
    HELD["BRK_V1"] = lambda: w.gm.pos is not None and mode == "LIVE"
    return w


w = ember().no_prices("10:42:00", "10:52:00")
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0165 Ember holds a LIVE trade and its option has no price from 10:42 to 10:52: one alert, one note",
      texts() == ["Ember cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite.",
                  "Ember can see prices again (10:52). They were missing since 10:42."] and all(o[2] for o in OUT), OUT)
w = ember(gtt=True).no_prices("10:42:00", "10:52:00")
w.run(w.eng._loop, "11:30")
check("TC-EMF-0300 … and with its stop as an order at Zerodha the alert says that this one still stands",
      texts() == ["Ember cannot see prices since 10:42. Its stop-loss orders at the broker still stand; its other exits wait for prices.",
                  "Ember can see prices again (10:52). They were missing since 10:42."], OUT)
w = ember(mode="PAPER").no_prices("10:42:00", "10:52:00")
w.run(w.eng._loop, "11:30")
check("TC-BEAT-0166 … on PAPER: the same two, in the bell only",
      texts() == ["Ember (paper) cannot see prices since 10:42. Its stop loss cannot act until they are back.",
                  "Ember (paper) can see prices again (10:52). They were missing since 10:42."]
      and not any(o[2] for o in OUT), OUT)
w = ember(held=False).no_prices("10:42:00", "13:00:00")
w.run(w.eng._loop, "16:00")
silent("TC-BEAT-0167 Ember holds nothing: an option it might buy has no price for two hours: silent", w)
w = ember().no_prices("10:42:00", "10:44:00")
w.run(w.eng._loop, "16:00")
silent("TC-BEAT-0168 Ember with a LIVE trade all day, prices away for two minutes: silent, the trade is sold at 15:01", w,
       least_good=5_000)
check("     (one sale, at 15:01)", w.sold == ["15:01"] and w.gm.pos is None, w.sold)
EMR._MANAGER = None
for mode, gtt, phone, told, back in (
        ("LIVE", "G1", True, "Breaker cannot see prices since 10:42. Its stop-loss orders at the broker still stand; its other "
                             "exits wait for prices.", "Breaker can see prices again (10:52). They were missing since 10:42."),
        ("LIVE", None, True, "Breaker cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite.",
         "Breaker can see prices again (10:52). They were missing since 10:42."),
        ("PAPER", None, False, "Breaker (paper) cannot see prices since 10:42. Its stop loss cannot act until they are back.",
         "Breaker (paper) can see prices again (10:52). They were missing since 10:42.")):
    w = breaker(mode, gtt).no_prices("10:42:00", "10:52:00")
    w.run(w.eng._loop, "11:30")
    check(f"TC-BEAT-0169 Breaker holds a trade ({mode}, {'its stop at the broker' if gtt else 'its stop only in the app'}) and "
          f"its option has no price: one alert, one note", texts() == [told, back] and all(o[2] is phone for o in OUT), OUT)
w = breaker().no_prices("10:42:00", "10:44:00")
w.run(w.eng._loop, "16:00")
silent("TC-BEAT-0170 Breaker with a LIVE trade all day, prices away for two minutes: silent, closed at 15:15", w,
       least_good=5_000)
check("     (it was closed)", w.gm.pos is None, w.gm.pos)
BRR._MANAGER = None

print("── 4. the wiring")
src = {n: Path(ROOT, "app", "engine", *n.split("/")).read_text(encoding="utf-8") for n in (
    "tma2/tma2_selection_loop.py", "tma/tma_selection_loop.py", "vet/vet_selection_loop.py",
    "tma2/tma2_trade_manager.py", "tma/tma_trade_manager.py")}
for name, marks in (("tma2/tma2_selection_loop.py", ("TMA2 loop DIED", "invalid session window", "disabled by reconciliation while",
                                                     "no NIFTY contracts at boot")),
                    ("tma/tma_selection_loop.py", ("TMA loop DIED", "invalid session window", "no NIFTY contracts at boot")),
                    ("vet/vet_selection_loop.py", ("VET_V1 loop died", "still has NO warmup", "empty option universe at boot")),
                    ("tma2/tma2_trade_manager.py", ("RECON MISMATCH: broker",)),
                    ("tma/tma_trade_manager.py", ("RECON MISMATCH: broker",))):
    for m in marks:
        i = src[name].index(m)
        check(f"TC-BEAT-0096 {name}: after its own alert \"{m}\" the watcher keeps to the bell",
              re.search(r"\btold\(", src[name][i:i + 420]) is not None, src[name][i:i + 420])

print("── 5. \"its stop-loss orders at the broker still stand\": read from the real managers")
import sqlite3                                                       # noqa: E402
import tempfile                                                      # noqa: E402
from app.execution import strategy_executor as SX                    # noqa: E402

f = F.Fleet()
ICR.IC_REGISTRY["IC_V2"] = NS(manager=f.ic)
T2L._RUNTIME["manager"] = f.t2
with contextlib.redirect_stdout(io.StringIO()):
    empty = [REAL_STOPS(s) for s in ("IC_V2", "TMA_V2", "TSG_V1", "VET_V1")]
    f.ic_enter(), f.t2_enter(), f.ts_enter(), f.vet_enter()
check("TC-BEAT-0097 nothing is open: no strategy says that stops stand", empty == [False] * 4, empty)
check("TC-BEAT-0098 Icarus and Timberwolf hold a LIVE position with their stop orders at the broker: they say so",
      REAL_STOPS("IC_V2") and REAL_STOPS("TMA_V2"), (REAL_STOPS("IC_V2"), REAL_STOPS("TMA_V2")))
check("TC-BEAT-0099 Tigris, Tigris 2, Velvet, Outrider: their stops live in the app, never said",
      not any(REAL_STOPS(s) for s in ("TSG_V1", "TSG_V2", "VET_V1", "ORB_V1")), "")
short = next(leg for leg in f.ic.current_group().open_legs() if leg.is_short)
ids, f.ic._rt[short.leg_id]["gtt_ids"] = f.ic._rt[short.leg_id]["gtt_ids"], []
f.t2.group["sell"]["gtt_id"], gid = None, f.t2.group["sell"]["gtt_id"]
check("TC-BEAT-0106 one short leg without its stop order: not said any more", ids and gid and not REAL_STOPS("IC_V2")
      and not REAL_STOPS("TMA_V2"), (ids, gid))
f.ic._rt[short.leg_id]["gtt_ids"], f.t2.group["sell"]["gtt_id"] = ids, gid
lock_free = []
f.ic._mutex.acquire()                                       # a hung loop holds its manager's lock
th = threading.Thread(target=lambda: lock_free.append((REAL_STOPS("IC_V2"), REAL_STOPS("TMA_V2"))), daemon=True)
th.start(), th.join(5)
f.ic._mutex.release()
check("TC-BEAT-0107 … and it is read while a hung loop holds the manager's lock", lock_free == [(True, True)], lock_free)
db = os.path.join(tempfile.mkdtemp(), "app.db")
with sqlite3.connect(db) as c:
    c.execute("CREATE TABLE vet_trades (id INTEGER, mode TEXT, status TEXT)")
    c.executemany("INSERT INTO vet_trades VALUES (?, ?, ?)", [(1, "PAPER", "OPEN"), (2, "LIVE", "CLOSED")])
SX._db_path, keep = (lambda: db), SX._db_path
paper_only = REAL_OPEN("VET_V1")
with sqlite3.connect(db) as c:
    c.execute("INSERT INTO vet_trades VALUES (3, 'LIVE', 'OPEN')")
held = REAL_OPEN("VET_V1")
SX._db_path = lambda: "/nowhere/app.db"
unknown = REAL_OPEN("VET_V1")
SX._db_path = keep
check("TC-BEAT-0108 a LIVE position is read from the trade tables: paper and closed rows do not count, an unreadable "
      "database is \"could not tell\"", (paper_only, held, unknown) == (False, True, None), (paper_only, held, unknown))

print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
