# backend/app/services/test_still_working_scheduler.py
#
# ── STILL_WORKING_20261224 ── (DEF-249) On 26 Oct 2026 no job of the app ran until 16:14. The cause, in
# APScheduler's own code (schedulers/blocking.py): `self._event.wait(seconds until the next job)`. That
# wait counts RUNNING time, and the time a Mac sleeps is not running time.
#
# So this suite runs the REAL APScheduler (its main loop, its misfire and coalesce rules, its thread
# pool) with two clocks: the wall clock, and the running clock, which stands still while the computer
# sleeps. The jobs are the app's own ids, times and settings, read from api_server.py.
#   PYTHONPATH=backend python3 backend/app/services/test_still_working_scheduler.py
from __future__ import annotations

import os
import re
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SCALP_TEST_MODE", "1")

import logging                                                              # noqa: E402

import apscheduler.executors.base as X                                     # noqa: E402
import apscheduler.schedulers.background as BG                              # noqa: E402
import apscheduler.schedulers.base as B                                     # noqa: E402
import apscheduler.triggers.interval as IV                                  # noqa: E402
from apscheduler.events import (EVENT_JOB_ERROR, EVENT_JOB_EXECUTED,        # noqa: E402
                                EVENT_JOB_MISSED)
from app.jobs import scheduler_observability as OBS                         # noqa: E402
from app.services import still_working as SW                                # noqa: E402

logging.getLogger("apscheduler").addHandler(logging.NullHandler())          # jobs fail on purpose below
logging.getLogger("apscheduler").propagate = False
IST = timezone(timedelta(hours=5, minutes=30))
PASSED, FAILS = [0], []


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


def ts(day, hms):
    d, p = date.fromisoformat(day), [int(x) for x in hms.split(":")] + [0, 0]
    return datetime(d.year, d.month, d.day, p[0], p[1], p[2], tzinfo=IST).timestamp()


def hm(t, fmt="%H:%M"):
    return datetime.fromtimestamp(t, IST).strftime(fmt)


# ── the two clocks ───────────────────────────────────────────────────────
class Clock:
    wall = run = 0.0


class WallTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(Clock.wall, tz)


class RunningEvent:
    """threading.Event whose timed wait ends on the RUNNING clock, as the operating system's does."""

    def __init__(self):
        self.c, self.flag, self.waiting, self.end = threading.Condition(), False, False, None

    def is_set(self):
        return self.flag

    def set(self):
        with self.c:
            self.flag = True
            self.c.notify_all()

    def clear(self):
        with self.c:
            self.flag = False

    def wait(self, timeout=None):
        with self.c:
            end = self.end = None if timeout is None else Clock.run + timeout
            while not self.flag and (end is None or Clock.run < end):
                self.waiting = True
                self.c.wait(1.0)
            self.waiting = False
            return self.flag


B.datetime = X.datetime = IV.datetime = WallTime
BG.Event = RunningEvent
SW._clock, SW._mono = (lambda: Clock.wall), (lambda: Clock.run)
SW.write_audit_log = OBS.write_audit_log = lambda *a, **k: None
OUT = []                                                    # (LIVE?, text, phone?)
SW._alert = lambda msg, live, sid="", phone=True: OUT.append((live, msg, live and phone))
SW._good_news = lambda msg, live, sid="", phone=True: OUT.append((live, msg, live and phone))
SW._logged_in = lambda now: True

# ── the app's own jobs, from api_server.py ───────────────────────────────
SERVER = (ROOT / "app" / "api_server.py").read_text(encoding="utf-8")
JOBS = {}
for block in re.findall(r"scheduler\.add_job\((.*?)\bid=(f?\"[^\"]+\")(.*?)(?=scheduler\.add_job|\Z)", SERVER, re.S):
    m, jid = block[0] + block[2][:200], block[1].strip('"')
    h, mi = re.search(r"\bhour=(\"[^\"]+\"|\d+)", block[0]), re.search(r"\bminute=(\"[^\"]+\"|\d+)", block[0])
    if jid.startswith("f") or not h:
        continue
    dow = re.search(r"day_of_week=\"([^\"]+)\"", m.split("scheduler.add_job")[0])
    JOBS[jid] = dict(trigger="cron", hour=h.group(1).strip('"'), minute=(mi.group(1).strip('"') if mi else "0"),
                     **({"day_of_week": dow.group(1)} if dow else {}))
MINUTE_JOBS = {"data_recorder_driver": dict(trigger="cron", minute="*"),
               "broker_recon_poll": dict(trigger="interval", seconds=45, max_instances=1)}


class App:
    """The scheduler of the app from `start` on, with or without the watcher."""

    def __init__(self, day, at, *, watcher, minute_jobs=True, held=(), modes=None, flat=None, heartbeat=True):
        OUT.clear()
        SW._beats.clear()
        SW._sched.__init__()
        Clock.wall, Clock.run = ts(day, at), 1000.0
        modes, held = modes or {}, set(held)
        SW._mode = lambda s: modes.get(s, "LIVE")
        SW._open_live = lambda s: s in held
        SW._launched = lambda sids: list(sids)
        SW._should_be_flat = flat or (lambda s: s not in ("IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "VET_V1"))
        self.ran, self.missed, self.lock = [], [], threading.Lock()
        self.s = s = BG.BackgroundScheduler(timezone="Asia/Kolkata",
                                            job_defaults={"misfire_grace_time": 3600, "coalesce": True})
        self.fails = set()
        for jid, kw in {**JOBS, **(MINUTE_JOBS if minute_jobs else {})}.items():
            s.add_job(self.job, args=[jid], id=jid, replace_existing=True, **kw)
        self.before = {j.id: str(j.trigger) for j in s.get_jobs()}
        if watcher:
            SW.watch_scheduler(s)
            if not heartbeat:
                s.remove_job(SW.HEART_ID)
        s.add_listener(lambda e: self.missed.append((e.job_id, hm(e.scheduled_run_time.timestamp(), "%d %H:%M"))),
                       EVENT_JOB_MISSED)
        s.start()
        self.w = SW.Watcher() if watcher else None
        if self.w:
            self.w._look_at_strategies = lambda *a: None
        self.next_look = Clock.run

    def job(self, jid):
        with self.lock:
            self.ran.append((jid, hm(Clock.wall, "%d %H:%M:%S")))
        if jid in self.fails:
            raise RuntimeError("broken")

    def settle(self):
        """Until the scheduler waits again and its pool is idle."""
        ev, pool = self.s._event, self.s._executors["default"]
        end = time.time() + 5
        while time.time() < end:
            with ev.c:
                idle = ev.waiting and not ev.flag and (ev.end is None or Clock.run < ev.end)     # not one that is due but has not woken up yet
            if idle and not any(pool._instances.values()):
                return
            time.sleep(0.0002)
        raise RuntimeError("the scheduler did not settle")

    def go(self, seconds, step=15):
        """The computer is awake: both clocks move."""
        while seconds > 0:
            d = min(step, seconds)
            seconds -= d
            Clock.wall += d
            Clock.run += d
            with self.s._event.c:
                self.s._event.c.notify_all()
            time.sleep(0.0004)
            self.settle()
            if self.w and Clock.run >= self.next_look:
                self.w.tick()
                self.next_look = Clock.run + 30
                time.sleep(0.0004)
                self.settle()
        return self

    def until(self, day, at, step=15):
        return self.go(ts(day, at) - Clock.wall, step)

    def sleep(self, day, at):
        """The computer sleeps until then: only the wall clock moves."""
        Clock.wall = ts(day, at)
        return self

    def stop(self):
        self.s.shutdown(wait=False)
        return self

    def times(self, jid):
        return [t for j, t in self.ran if j == jid]


CLOSING = sorted(SW.CLOSING_JOBS)
print("── 1. the app's own jobs")
check("TC-BEAT-0100 every job the watcher knows by name exists in api_server.py (a renamed job must fail here)",
      set(SW.CLOSING_JOBS) <= set(JOBS) and all(f'id="{j}"' in SERVER for j in SW.CHECKING_JOBS),
      sorted(set(SW.CLOSING_JOBS) - set(JOBS)))
check("TC-BEAT-0101 … and every end-of-day close there is known to the watcher (the paper sweep has its own alarm)",
      {j for j in JOBS if "eod_squareoff" in j or "eod_backstop" in j or "morning_squareoff" in j}
      - {"paper_trade_eod_squareoff"} == set(SW.CLOSING_JOBS), sorted(JOBS))

print("── 2. the cause of 26 Oct 2026, and what ends it")
# started Sunday 22:42, shut 22:45 to 07:00; the two jobs that repeat every minute did not exist yet
a = App("2026-10-25", "22:42", watcher=False, minute_jobs=False).go(180).sleep("2026-10-26", "07:00")
a.until("2026-10-26", "17:00", 60).stop()
first = a.ran[0][1]
check("TC-BEAT-0102 without the watcher the Monday's first job runs 8 h 15 min late, after 16:00 (the log said 16:14)",
      "26 16:14" <= first <= "26 16:17" and any(j == "ic_morning_squareoff" for j, _ in a.missed), (first, a.missed[:6]))
a = App("2026-10-25", "22:42", watcher=True, minute_jobs=False).go(180).sleep("2026-10-26", "07:00")
a.until("2026-10-26", "17:00", 30).stop()
check("TC-BEAT-0103 with it the login watch runs at 08:00, the morning close at 09:08 and each close on time, nothing missed",
      a.times("broker_session_watch")[0].startswith("26 08:00") and a.times("ic_morning_squareoff")[0].startswith("26 09:08")
      and a.times("vet_live_eod_squareoff")[0].startswith("26 15:25") and not a.missed and not OUT, (a.ran[:3], a.missed, OUT))
a = App("2026-10-25", "22:42", watcher=True, minute_jobs=False, heartbeat=False).go(180).sleep("2026-10-26", "07:59")
a.go(130).stop()
check("TC-BEAT-0104 the heartbeat job itself is gone: the watcher alone wakes the scheduler within a minute of the lid opening",
      a.times("broker_session_watch") and a.times("broker_session_watch")[0] <= "26 08:01:00", a.ran)

print("── 3. a laptop that wakes late: the same jobs run and the same are dropped as today")


def late(watcher, slept_from, wake_day, wake, run_for=200):
    a = App("2026-12-22", "13:50", watcher=watcher).until("2026-12-22", slept_from)
    n = len(a.ran)
    a.sleep(wake_day, wake).go(run_for).stop()
    minute = set(MINUTE_JOBS) | {"fleet_mtm_sampler", "margin_log_sampler", "scalpv5_eod_watchdog", "broker_session_watch",
                                 "contract_list_daily",                 # ── CONTRACT_LIST_20261229 ──
                                 SW.HEART_ID}
    ran = sorted(j for j, _t in a.ran[n:] if j not in minute)
    # ── BB3_PAPER_20261226 ── a close due after the wake (Beacon's 15:23 after a 15:20 wake) is counted from its own time, not the wake
    lag = [ts("2026-12-" + t[:2], t[3:]) - max(ts(wake_day, wake), ts("2026-12-" + t[:2], f"{int(JOBS[j]['hour']):02d}:{int(JOBS[j]['minute']):02d}"))
           for j, t in a.ran[n:] if j in CLOSING]
    return ran, sorted(j for j, _ in a.missed if j not in minute), max(lag, default=0), list(OUT)


for n, (label, frm, day, wake) in enumerate((("15:50, closed since 14:00", "14:00", "2026-12-22", "15:50"),
                                             ("21:00, closed since 14:00", "14:00", "2026-12-22", "21:00"),
                                             ("09:40 the next morning, closed since 14:00", "14:00", "2026-12-23", "09:40"),
                                             ("15:20, closed for ten minutes", "15:10", "2026-12-22", "15:20"))):
    old, new = late(False, frm, day, wake), late(True, frm, day, wake)
    check(f"TC-BEAT-011{n} awake at {label}: {len(new[0])} due job(s) run once and {len(new[1])} are dropped, the same list as "
          f"without the watcher, within a minute", old[:2] == new[:2] and len(new[0]) == len(set(new[0])) and new[2] <= 60
          and not new[3], (old, new))
ran, missed, *_ = late(True, "14:00", "2026-12-22", "15:50")
check("TC-BEAT-0114 … at 15:50 the closing jobs of 15:15 to 15:29 run (up to an hour late, as before), only 13:05's stays done",
      {"vet_live_eod_squareoff", "tsg_v1_live_eod_squareoff", "ic_live_eod_squareoff"} <= set(ran) and not missed, (ran, missed))
ran, missed, *_ = late(True, "14:00", "2026-12-22", "21:00")
check("TC-BEAT-0115 … at 21:00 not one of them runs: orders into a closed market stay impossible",
      not set(ran) & set(CLOSING) and "vet_live_eod_squareoff" in missed, (ran, missed))
a = App("2026-12-22", "15:14", watcher=True).go(75)
for _ in range(50):
    a.s.wakeup()
    a.settle()
a.until("2026-12-22", "15:40").stop()
check("TC-BEAT-0116 fifty wake-ups in a row: every close still runs exactly once",
      all(len(a.times(j)) == 1 for j in CLOSING if JOBS[j]["hour"] == "15"), {j: a.times(j) for j in CLOSING})
a = App("2026-12-22", "09:00", watcher=True)
now = {j.id: str(j.trigger) for j in a.s.get_jobs()}
a.stop()
check("TC-BEAT-0117 no schedule is changed: one job is added, the heartbeat",
      {k: v for k, v in now.items() if k != SW.HEART_ID} == a.before and SW.HEART_ID in now, now)
a = App("2026-12-22", "14:00", watcher=True).go(120)
a.sleep("2026-12-22", "15:50")
n = len(a.ran)
with a.s._event.c:
    a.s._event.c.notify_all()
a.w.tick()
time.sleep(0.05)
check("TC-BEAT-0118 the first look after a sleep only notes it (Wi-Fi is not back yet): the jobs run no sooner than today",
      not [j for j, _ in a.ran[n:] if j in CLOSING], a.ran[n:])
a.go(45).stop()
check("TC-BEAT-0119 … and half a minute later they run", len([j for j, _ in a.ran[n:] if j in CLOSING]) > 5, a.ran[n:])

print("── 4. a scheduler that has stopped")
a = App("2026-12-22", "10:30", watcher=True, held=["TSG_V1"]).until("2026-12-22", "10:42")
real_wakeup, woken = a.s.wakeup, []
a.s.wakeup = lambda: woken.append(hm(Clock.wall, "%H:%M:%S"))
a.s._process_jobs = lambda: 1e9                                           # its thread no longer looks at the jobs
real_wakeup()
a.go(1200)
check("TC-BEAT-0120 its jobs stop at 10:42: woken every 30 s, and after about five minutes one alert, bell and phone",
      len(woken) > 10 and OUT == [(True, "The app's timed jobs have stopped since 10:42: the end-of-day closes, the Kite login "
                                         "check and the position check will not run. Restart the app.", True)], (woken[:3], OUT))
check("TC-BEAT-0121 … the Dashboard line says it too", SW.headline() == "The app's timed jobs have stopped since 10:42.",
      SW.problems())
del a.s._process_jobs
a.s.wakeup = real_wakeup
real_wakeup()
a.go(180).stop()
check("TC-BEAT-0122 it runs again: one note, the line goes away",
      len(OUT) == 2 and "are running again" in OUT[1][1] and SW.headline() is None, OUT)
for label, day, at, modes in (("a Saturday", "2026-12-19", "10:42", {}), ("20:00", "2026-12-22", "20:00", {})):
    a = App(day, at, watcher=True, modes=modes).go(120)
    a.s._process_jobs = lambda: 1e9
    a.s.wakeup()
    a.go(1200).stop()
    check(f"TC-BEAT-0123 {label}: only the log", not OUT, OUT)
a = App("2026-12-22", "10:42", watcher=True, modes={s: "PAPER" for s in SW.RULES}).go(120)
a.s._process_jobs = lambda: 1e9
a.s.wakeup()
a.go(1200).stop()
check("TC-BEAT-0124 everything on PAPER: bell only", len(OUT) == 1 and OUT[0][2] is False, OUT)

print("── 5. a close that did not run, or failed")


def asleep(held, *, wake=("2026-12-22", "21:00"), flat=None, modes=None, run=400):
    a = App("2026-12-22", "13:50", watcher=True, held=held, flat=flat, modes=modes).until("2026-12-22", "14:00")
    a.sleep(*wake).go(run).stop()
    return a


asleep([])
check("TC-BEAT-0130 asleep from 14:00 to 21:00 with nothing open (every laptop, every evening): silent", not OUT, OUT)
asleep(["TMA_V2", "VET_V1", "IC_V2"])
check("TC-BEAT-0131 … with positions that are carried overnight on purpose: silent", not OUT, OUT)
asleep(["TSG_V1"])
check("TC-BEAT-0132 … with a LIVE Tigris position: told, with the reason",
      OUT == [(True, "The 15:26 end-of-day close of Tigris did not run: the computer was asleep. A live position that should be "
                     "closed may still be open. Check Kite and close it there.", True)], OUT)
asleep(["TSG_V1", "BRK_V1", "TSG_V2"])
check("TC-BEAT-0133 … several of them: one message", len(OUT) == 1 and
      OUT[0][1].startswith("The end-of-day close of Breaker, Tigris and Tigris 2 did not run"), OUT)
asleep(["TSG_V1"], wake=("2026-12-23", "08:50"))
check("TC-BEAT-0134 … the lid is opened the next morning: the message says which day", len(OUT) == 1 and
      "The 15:26 end-of-day close of Tigris on 22 Dec did not run" in OUT[0][1], OUT)
asleep(["TSG_V1"], wake=("2026-12-22", "15:50"))
check("TC-BEAT-0135 … opened at 15:50: the close still runs, late, as today; its own alerts cover a failure", not OUT, OUT)
for held, phone in ((["VET_V1"], True), ([], False)):
    a = App("2026-12-22", "15:20", watcher=True, held=held, flat=lambda s: True).go(60)
    a.fails = {"vet_live_eod_squareoff"}
    a.until("2026-12-22", "15:40").stop()
    check(f"TC-BEAT-0136 Velvet's close fails with {'a' if held else 'no'} LIVE position left: "
          f"{'bell and phone' if phone else 'bell only'}",
          len(OUT) == 1 and OUT[0][2] is phone and OUT[0][1].startswith("The 15:25 end-of-day close of Velvet failed."), OUT)
SW._open_live, keep = (lambda s: None), SW._open_live
w = SW.Watcher()
check("TC-BEAT-0137 the trade tables cannot be read: a LIVE strategy counts as open, a PAPER one does not",
      w._left_open("TSG_V1", "tsg_v1_live_eod_squareoff") is True, "")
SW._mode = lambda s: "PAPER"
check("TC-BEAT-0137 … on PAPER", w._left_open("TSG_V1", "tsg_v1_live_eod_squareoff") is False, "")
SW._open_live = keep
a = App("2026-12-22", "10:00", watcher=True)
a.fails = {"broker_recon_poll", "broker_session_watch"}
a.go(1200)
check("TC-BEAT-0138 the position check and the login watch fail again and again: one message each, not one a minute",
      len(OUT) == 2 and sum("position check against Kite has failed 3 times" in o[1] for o in OUT) == 1
      and sum("Kite login check has failed 3 times" in o[1] for o in OUT) == 1, OUT)
a.fails = set()
a.go(300)
a.fails = {"broker_recon_poll"}
a.go(60).stop()
check("TC-BEAT-0139 … one failure after a good run is not a message", len(OUT) == 2, OUT)
a = App("2026-12-22", "10:00", watcher=True)
ran = []
for bad_runs in (True, False) * 4:                                  # 90 s = two position checks, all day long
    a.fails = {"broker_recon_poll"} if bad_runs else set()
    a.go(90)
    ran.append(len(a.times("broker_recon_poll")))
a.stop()
check("TC-BEAT-0147 two failures, two good runs, two failures …: no message, a good run starts the count again",
      not OUT and ran == [2, 4, 6, 8, 10, 12, 14, 16], (OUT, ran))

print("── 5b. the app's REAL job functions: they catch their own errors, so for the scheduler every run is fine")
from app.api import fleet_today_routes as FT                                # noqa: E402
from app.api import telegram_api as TA                                      # noqa: E402
from app.config import strategy_loader as SL                                # noqa: E402
from app.db import scalpv5_repo as V5R                                      # noqa: E402
from app.db import sqlite as DBS                                            # noqa: E402
from app.engine.brk import brk_runtime as BRR                               # noqa: E402
from app.engine.emc import emc_runtime as EMR                               # noqa: E402
from app.engine.ic import ic_runtime as ICR                                 # noqa: E402
from app.engine.orb import orb_runtime as ORR                               # noqa: E402
from app.engine.scalp_v3 import scalp_v3_manager as V3M                     # noqa: E402
from app.engine.scalpv5 import scalpv5_manager as V5M                       # noqa: E402
from app.engine.scalpv5 import scalpv5_selection_loop as V5L                # noqa: E402
from app.engine.tma import tma_common as T1C                                # noqa: E402
from app.engine.tma import tma_selection_loop as T1L                        # noqa: E402
from app.engine.tma2 import tma2_common as T2C                              # noqa: E402
from app.engine.tma2 import tma2_selection_loop as T2L                      # noqa: E402
from app.engine.tsg import tsg_runtime as TSR                               # noqa: E402
from app.engine.vet import vet_common as VTC                                # noqa: E402
from app.engine.vet import vet_selection_loop as VTL                        # noqa: E402
from app.config.strategy_display import codename                            # noqa: E402
from app.jobs import (brk_live_eod, broker_session_watch, emc_live_eod, ic_live_eod, orb_live_eod,        # noqa: E402
                      scalp_live_eod, scalp_v3_live_eod, scalpv5_live_eod, tma2_live_eod, tma_live_eod, tsg_live_eod,
                      vet_live_eod)
from app.jobs import bb3_live_eod                                             # noqa: E402  ── BB3_PAPER_20261226 ──
from app.engine.bb_v3 import beacon_runtime as B3R                            # noqa: E402  ── BB3_PAPER_20261226 ──
from app.jobs import snx_live_eod                                             # noqa: E402  ── SNX_V1_20261228 ──
from app.engine.snx_v1 import sphinx_runtime as SXR                           # noqa: E402  ── SNX_V1_20261228 ──
from app.recon import recon_core as RC                                      # noqa: E402
from app.utils import market_hours as MH                                    # noqa: E402

MH.is_trading_day, keep_day = (lambda *a, **k: True), MH.is_trading_day


class Held(dict):
    symbol = "SENSEX26D3185000CE"                    # ── SNX_V1_20261228 ── Sphinx's job reads the contract from the position itself


class Manager:
    """Every strategy's manager as its close job sees it: it holds a trade, and `works` or its close raises.
    It is also the trade table some jobs fall back to: with `rows` that one can still be read."""
    disabled = False

    def __init__(self, works, rows=None):
        self.works, self.calls = works, []
        self.group = self.pos = Held(main={"expiry": "2026-12-22"})
        if rows is not None:
            self.execute, self.fetchall, self.open_legs = (lambda *a: self), (lambda: rows), (lambda: rows)

    def __getattr__(self, name):
        def call(*a, **k):
            self.calls.append(name)
            if not self.works:
                raise RuntimeError("database is locked")
            return 0
        return call


def install(m):
    """The jobs find `m` instead of a manager; the trade tables they fall back to fail with it."""
    for mod, names in ((TSR, ("get_tsg_manager", "get_tsg2_manager")), (T1L, ("get_manager",)), (T2L, ("get_manager",)),
                       (VTL, ("get_manager",)), (BRR, ("get_brk_manager",)), (EMR, ("get_emc_manager",)),
                       (ORR, ("get_orb_manager",)), (B3R, ("get_bb3_manager",)), (SXR, ("get_snx_manager",)), (V5L, ("get_manager",)), (scalp_v3_live_eod, ("get_manager",)),
                       (T1C, ("TMARepo",)), (T2C, ("TMA2Repo",)), (VTC, ("VetRepo",)), (DBS, ("get_conn",))):
        for n in names:
            setattr(mod, n, lambda: m)
    ICR.get_ic_manager = lambda sid: m if sid == "IC_V2" else None
    scalp_live_eod._squareoff_paper_trades = m.square_off_paper
    scalp_live_eod._squareoff_live_trades = lambda: 0


def on_clock(fn):
    """The condors' jobs wait inside for their time: here it has come."""
    return lambda: fn(sleep_fn=lambda s: None, now_fn=lambda: datetime.fromtimestamp(ts("2026-12-22", "15:40"), IST))


REAL = {"scalp_v1_live_eod_squareoff": scalp_live_eod.scalp_live_eod_job,
        "scalp_v3_live_eod_squareoff": scalp_v3_live_eod.scalp_v3_live_eod_job,
        "scalpv5_live_eod_squareoff": scalpv5_live_eod.scalpv5_live_eod_job,
        "ic_live_eod_squareoff": on_clock(ic_live_eod.ic_live_eod_job),
        "tsg_v1_live_eod_squareoff": tsg_live_eod.tsg_live_eod_job,
        "tsg_v2_live_eod_squareoff": tsg_live_eod.tsg_v2_live_eod_job, "tma_live_eod_squareoff": tma_live_eod.tma_live_eod_job,
        "tma2_live_eod_squareoff": tma2_live_eod.tma2_live_eod_job, "vet_live_eod_squareoff": vet_live_eod.vet_live_eod_job,
        "brk_live_eod_squareoff": brk_live_eod.brk_live_eod_job, "emc_v1_eod_backstop": emc_live_eod.emc_live_eod_job,
        "orb_v1_eod_backstop": orb_live_eod.orb_live_eod_job, "bb_v3_eod_backstop": bb3_live_eod.bb3_live_eod_job,
        "snx_v1_eod_backstop": snx_live_eod.snx_live_eod_job, "ic_morning_squareoff": on_clock(ic_live_eod.ic_morning_job),
        "broker_recon_poll": RC.recon_job, "broker_session_watch": broker_session_watch.broker_session_watch_job}
IN_ENGINE = {"bb_live_eod_squareoff", "bb_v2_live_eod_squareoff", "ha_live_eod_squareoff"}      # caught there, only logged
LOG = []
for mod in {sys.modules[f.__module__] for f in REAL.values() if f.__module__ != __name__} | {ic_live_eod}:
    if hasattr(mod, "write_audit_log"):
        mod.write_audit_log = LOG.append
    if hasattr(mod, "record_alert"):
        mod.record_alert = lambda *a, **k: None
    if hasattr(mod, "datetime"):
        mod.datetime = WallTime                     # the suite's clock in every job, whatever the time is when it runs
RC._audit = LOG.append
RC.is_admin = lambda: True


class RealApp(App):
    """The scheduler of the app, and `only` these of its jobs really do their work."""

    def __init__(self, at, only, **kw):
        self.only = set(only)
        super().__init__("2026-12-22", at, watcher=True, **kw)

    def job(self, jid):
        super().job(jid)
        if jid in self.only:
            REAL[jid]()


def at_minus(jid, minutes):
    t = ts("2026-12-22", f"{int(JOBS[jid]['hour']):02d}:{int(JOBS[jid]['minute']):02d}") + 60 * minutes
    return hm(t)


check("     (every close the watcher knows is here with its real function, except Bobbin's, Baobab's and Harbor's)",
      set(REAL) | IN_ENGINE == set(SW.CLOSING_JOBS) | set(SW.CHECKING_JOBS), set(REAL))
HERE = [j for j in CLOSING if j in REAL]
SW_carried = SW.Watcher._left_open
SW.Watcher._left_open = lambda self, sid, jid: SW._open_live(sid) if jid == SW.MORNING_JOB else SW_carried(self, sid, jid)
for jid in HERE:
    sid = "IC_V2" if "IC_V2" in SW.CLOSING_JOBS[jid] else SW.CLOSING_JOBS[jid][0]
    m = Manager(works=False)
    install(m)
    a = RealApp(at_minus(jid, -1), {jid}, held=[sid], flat=lambda s: True, minute_jobs=False)
    a.until("2026-12-22", at_minus(jid, 6)).stop()
    what = "morning" if jid == SW.MORNING_JOB else "end-of-day"
    check(f"TC-BEAT-0171 {jid}: the real close job's work raises while a LIVE position is open: told once, bell and phone",
          m.calls and OUT == [(True, f"The {at_minus(jid, 0)} {what} close of {codename(sid)} failed. A live position that "
                                     f"should be closed may still be open. Check Kite and close it there.", True)], (m.calls, OUT))
SW.Watcher._left_open = SW_carried
m = Manager(works=True)
install(m)
a = RealApp("09:00", HERE, minute_jobs=False, flat=lambda s: True, held=[s for v in SW.CLOSING_JOBS.values() for s in v])
a.until("2026-12-22", "15:45", 30).stop()
check("TC-BEAT-0172 the same real jobs on a day on which their work succeeds, with everything LIVE: silent",
      not OUT and len(m.calls) >= len(HERE) and all(len(a.times(j)) == 1 for j in HERE), (OUT, m.calls))
OWN = []
TA.notify_system_alert, keep_ta = (lambda d: OWN.append(d["message"])), TA.notify_system_alert
for jid, row in (("tma2_live_eod_squareoff", dict(id=7, tradingsymbol="X", direction="SELL", qty=65, mode="LIVE", expiry="2026-12-22")),
                 ("tma_live_eod_squareoff", dict(id=7, tradingsymbol="X", direction="SELL", qty=65, mode="LIVE", expiry="2026-12-22")),
                 ("vet_live_eod_squareoff", dict(id=7, tradingsymbol="X", mode="LIVE", expiry="2026-12-22")),
                 ("brk_live_eod_squareoff", dict(paper_trade_id="7", symbol="X", trade_mode="LIVE"))):
    install(Manager(works=False, rows=[row]))
    OWN.clear()
    a = RealApp(at_minus(jid, -1), {jid}, held=SW.CLOSING_JOBS[jid], flat=lambda s: True, minute_jobs=False)
    a.until("2026-12-22", at_minus(jid, 6)).stop()
    check(f"TC-BEAT-0180 {jid}: its close raises, but it finds the open LIVE trade in the trade table and sends its own alert: "
          f"not said twice", len(OWN) == 1 and not OUT, (OWN, OUT))
TA.notify_system_alert = keep_ta
install(Manager(works=False))
a = RealApp("15:20", {"ic_live_eod_squareoff"}, held=["IC_V2"], minute_jobs=False)
a.until("2026-12-22", "15:40").stop()
check("TC-BEAT-0173 Icarus may carry its trade overnight, but on expiry day this job closes it: a failed run is told as such, "
      "never as \"no position left\"",
      OUT == [(True, "The 15:25 end-of-day close of Icarus failed. A live position may still be open. If it expires today, check "
                     "Kite and close it there.", True)], OUT)
a = RealApp("15:20", {"ic_live_eod_squareoff"}, minute_jobs=False)
a.until("2026-12-22", "15:40").stop()
check("TC-BEAT-0173 … and with nothing open it is a line in the bell",
      len(OUT) == 1 and OUT[0][2] is False and OUT[0][1].endswith("It left no live position open that should be closed."), OUT)
a = RealApp("15:19", {"scalpv5_live_eod_squareoff"}, held=["SCALP_V5"], minute_jobs=False).go(60)
scalpv5_live_eod.scalpv5_live_eod_job()                             # Scribe's own 15:20 from Settings: the same function, and it fails
install(Manager(works=True))
a.until("2026-12-22", "15:40").stop()
check("TC-BEAT-0174 Scribe's earlier close failed and the one at 15:25 worked: silent", not OUT, OUT)


class Kite:
    """The broker as the position check reads it."""

    def __init__(self):
        self.down = False

    def positions(self):
        if self.down:
            raise ConnectionError("Read timed out")
        return {"net": [], "day": []}

    def orders(self):
        return []


kite = Kite()
RC.now_ts = lambda: int(Clock.wall)
RC.trade_kite = lambda: kite
RC.trading_day = lambda d: True
FT.FLEET_IDS, FT._allowed, FT._mode, FT._legs_for = ["TSG_V1"], (lambda s: True), (lambda s: "LIVE"), (lambda sid, warns: [])
POLL = {"broker_recon_poll"}
RECON_TOLD = ("The position check against Kite has failed 3 times in a row. The app will not notice a position that differs in "
              "Kite until it works again. Check your positions in Kite.")


def polls(frm, to):
    """The results the check itself wrote down between these two times."""
    return [ok for (ok,) in RC.connect().execute("SELECT ok FROM recon_runs WHERE ts >= ? AND ts < ? ORDER BY ts", (
        ts("2026-12-22", frm), ts("2026-12-22", to)))]


a = RealApp("10:00", POLL)
kite.down = True
a.go(1200)
check("TC-BEAT-0175 the real position check cannot read Kite for 20 minutes: one message, bell and phone",
      OUT == [(True, RECON_TOLD, True)] and polls("10:00", "10:20").count(0) > 20, OUT)
kite.down = False
a.go(120)
kite.down = True
a.go(300).stop()
check("TC-BEAT-0176 … it works for two minutes and fails again: not repeated within half an hour", len(OUT) == 1, OUT)
kite.down = False
looks = []                                                          # when the login check wrote down what it saw
record = broker_session_watch.record_status
broker_session_watch.record_status = lambda *a, **k: (looks.append(Clock.wall), record(*a, **k))
a = RealApp("11:55", POLL | {"broker_session_watch"})
a.until("2026-12-22", "12:40")
kite.down = True
a.go(80)
kite.down = False
a.until("2026-12-22", "13:40").stop()
broker_session_watch.record_status = record
good, blip = polls("11:55", "12:40"), polls("12:40", "12:43")
check("TC-BEAT-0177 the real position check and login check for hours, with Kite away for a minute and a half once: "
      "silent, and the login check really looked all the time", not OUT and len(good) > 50 and all(good) and 0 in blip
      and len(looks) > 50, (OUT, good, blip, len(looks)))
SW._logged_in = lambda now: False
kite.down = True
a = RealApp("10:00", POLL).go(1200)
check("TC-BEAT-0178 nobody has logged in to Kite: the login watch says that, the position check stays silent", not OUT, OUT)
SW._logged_in = lambda now: True
a.go(300).stop()
check("TC-BEAT-0178 … logged in and the check still fails: now it is told", OUT == [(True, RECON_TOLD, True)], OUT)
RC.trade_kite = lambda: None
RealApp("11:00", POLL).go(600).stop()
check("TC-BEAT-0178 … no Kite session, before the login watch has seen that: silent",
      not OUT and polls("11:00", "11:10").count(0) > 10, OUT)
RC.trade_kite = lambda: kite
kite.down = False
broker_session_watch.record_status, keep_status = Manager(works=False).record, broker_session_watch.record_status
a = RealApp("10:00", {"broker_session_watch"}).go(1200)
a.stop()
check("TC-BEAT-0179 the real Kite login check fails again and again: one message", OUT == [
      (True, "The Kite login check has failed 3 times in a row. The app will not notice a lost Kite login until it works again. "
             "Restart the app.", True)], OUT)
broker_session_watch.record_status = keep_status

print("── 5c. a close that fails inside a strategy's own end-of-day code; one condor out of three")
V3M.write_audit_log = V5M.write_audit_log = LOG.append


def locked(*a, **k):
    raise sqlite3.OperationalError("database is locked")


def buyer(jid, bad):
    """Scenic's or Scribe's real manager with two open trades, a and b. Closing one that is in `bad` raises."""
    m = object.__new__(V3M.ScalpV3Manager if jid.startswith("scalp_v3") else V5M.ScalpV5Manager)
    m.tried = []

    def close(exit_reason, v3_trade_id=None, v5_trade_id=None):
        m.tried.append(v3_trade_id or v5_trade_id)
        if m.tried[-1] in bad:
            locked()
    m.close_hedge_trade = m.close_trade = close
    V3M.get_all_open_v3_trades = lambda: [{"v3_trade_id": x} for x in "ab"]
    V5R.get_all_open_v5_trades = lambda: [{"v5_trade_id": x} for x in "ab"]
    scalp_v3_live_eod.get_manager = V5L.get_manager = lambda: m
    return m


def failed(jid, sids, left):
    """The one message about a failed close."""
    names = " and ".join(codename(s) for s in sids)
    return [(True, f"The {at_minus(jid, 0)} {'morning' if jid == SW.MORNING_JOB else 'end-of-day'} close of {names} failed. " + {
        "left": "A live position that should be closed may still be open. Check Kite and close it there.",
        "held": "A live position may still be open. If it expires today, check Kite and close it there.",
        "": "It left no live position open that should be closed."}[left], bool(left))]


def close_of(jid, **kw):
    """The scheduler from one minute before this job until the watcher has judged it."""
    a = RealApp(at_minus(jid, -1), {jid}, minute_jobs=False, **kw)
    return a, lambda: a.until("2026-12-22", at_minus(jid, 6)).stop()


for jid in ("scalp_v3_live_eod_squareoff", "scalpv5_live_eod_squareoff"):
    sid, bad = SW.CLOSING_JOBS[jid][0], {"a"}
    m = buyer(jid, bad)
    a, run = close_of(jid, held=[sid])
    run()
    check(f"TC-BEAT-0181 {codename(sid)}'s own end-of-day code cannot close one of two trades and only logs it: told once, bell "
          f"and phone; the other trade is closed as before", m.tried == ["a", "b"] and OUT == failed(jid, [sid], "left"),
          (m.tried, OUT))
    a, run = close_of(jid, held=[sid])
    n = m.eod_squareoff()                                           # KILL on its card uses the same code and reports by itself
    bad.clear()
    run()
    check(f"TC-BEAT-0182 {codename(sid)}: a KILL a minute earlier could not close one, the end-of-day close works: silent",
          n == 1 and m.tried == ["a", "b"] * 3 and not OUT, (n, m.tried, OUT))

keep_cfg, NEXT_WEEK, TODAY = SL.load_strategy_config, "2026-12-29", "2026-12-22"
TA.notify_system_alert = lambda d: OWN.append(d["message"])
for jid, common, repo_name, loop in (("tma_live_eod_squareoff", T1C, "TMARepo", T1L), ("tma2_live_eod_squareoff", T2C, "TMA2Repo", T2L)):
    sid = SW.CLOSING_JOBS[jid][0]

    def day(trade_mode, *rows, works=False, loop_up=True):
        """One run of the job. What it did to the trade table."""
        rows = [dict(id=7, tradingsymbol="X", direction="SELL", qty=65, mode=mode, expiry=exp) for mode, exp in rows]
        install(Manager(works))
        table = Manager(True, rows)
        setattr(common, repo_name, lambda: table)
        if not loop_up:
            loop.get_manager = lambda: None
        SL.load_strategy_config = lambda s: {"trade_mode": trade_mode}
        OWN.clear()
        close_of(jid, held=[sid] if any(r["mode"] == "LIVE" for r in rows) else [], flat=lambda s: trade_mode == "INTRADAY")[1]()
        return table.calls

    did = day("POSITIONAL", ("LIVE", NEXT_WEEK))
    check(f"TC-BEAT-0183 {codename(sid)} may carry its LIVE spread, and its end-of-day decision raises: told once, bell and phone; "
          f"the spread stays open as before", did == [] and not OWN and OUT == failed(jid, [sid], "held"), (did, OWN, OUT))
    did = day("POSITIONAL", ("LIVE", TODAY))
    check(f"TC-BEAT-0184 {codename(sid)}: the same on the day the spread expires: the job's own alert, not said twice",
          did == [] and len(OWN) == 1 and not OUT, (did, OWN, OUT))
    for rows, want in (((("PAPER", TODAY),), ["mark_stale"]), ((), [])):
        did = day("INTRADAY", *rows)
        check(f"TC-BEAT-0185 {codename(sid)}: its close raises with {'only a paper trade' if rows else 'nothing'} open: a line in the "
              f"bell{', the trade is marked as before' if rows else ''}", did == want and not OWN and OUT == failed(jid, [sid], ""),
              (did, OWN, OUT))
    for kw in (dict(works=True), dict(loop_up=False)):
        did = day("POSITIONAL", ("LIVE", NEXT_WEEK), **kw)
        check(f"TC-BEAT-0186 {codename(sid)} carries its LIVE spread and nothing raised ({'normal day' if 'works' in kw else 'its loop is not running'}): "
              f"silent, as before", did == [] and not OWN and not OUT, (did, OWN, OUT))
TA.notify_system_alert = keep_ta


class Condor:
    """A condor's manager as the two jobs see it: it carries its trade, and closing it works or raises."""

    def __init__(self, fails=False):
        self.fails, self.carried = fails, True

    def has_open_group(self):
        return True

    def has_carried_open(self):
        return self.carried

    def premarket_cancel_gtts(self):
        return True

    def expiry_square_off(self, _day):
        return locked() if self.fails else 0

    def morning_square_off(self):
        self.carried = bool(self.fails and locked())
        return 0


def condors(jid, held, modes=None, cfg=None, **gm):
    ICR.get_ic_manager, ICR.IC_REGISTRY = gm.get, {s: NS(manager=g) for s, g in gm.items()}
    SL.load_strategy_config = lambda s: {"exit_mode": "NEXT_OPEN", **(cfg or {}).get(s, {})}
    close_of(jid, held=held, modes=modes)[1]()


EOD_JOB, PAPER_1 = "ic_live_eod_squareoff", {"IC_V1": "PAPER"}
for jid in (EOD_JOB, SW.MORNING_JOB):
    carry = ["IC_V2", "IC_V4"] if jid == EOD_JOB else []            # in the morning theirs are closed by this very run
    condors(jid, carry, PAPER_1, IC_V1=Condor(fails=True), IC_V2=Condor(), IC_V4=Condor())
    check(f"TC-BEAT-0187 {jid}: Indica's close fails on PAPER, Icarus and Icefield are LIVE and fine: the message names Indica "
          f"only, in the bell", OUT == failed(jid, ["IC_V1"], ""), OUT)
    condors(jid, ["IC_V1", *carry, *({"IC_V4"} - set(carry))], IC_V1=Condor(), IC_V2=Condor(), IC_V4=Condor(fails=True))
    check(f"TC-BEAT-0188 {jid}: all three are LIVE and only Icefield's close fails: bell and phone, for Icefield only",
          OUT == failed(jid, ["IC_V4"], "held" if jid == EOD_JOB else "left"), OUT)
condors(EOD_JOB, ["IC_V1", "IC_V2", "IC_V4"], IC_V1=Condor(), IC_V2=Condor(fails=True), IC_V4=Condor(fails=True))
check("TC-BEAT-0189 two of the three fail: one message with both names", OUT == failed(EOD_JOB, ["IC_V2", "IC_V4"], "held"), OUT)
keep_job, REAL[EOD_JOB] = REAL[EOD_JOB], lambda: ic_live_eod.ic_live_eod_job(
    sleep_fn=locked, now_fn=lambda: datetime.fromtimestamp(ts("2026-12-22", "15:29"), IST))
condors(EOD_JOB, ["IC_V4"], PAPER_1, {"IC_V4": {"expiry_exit_time": "15:30"}}, IC_V1=Condor(fails=True), IC_V4=Condor())
check("TC-BEAT-0190 Indica's close fails, then the whole run stops before Icefield's turn: Icefield's LIVE position is told, "
      "bell and phone", OUT == failed(EOD_JOB, ["IC_V4"], "held"), OUT)
REAL[EOD_JOB] = keep_job
broken = Condor()
broken.has_carried_open = locked
condors(SW.MORNING_JOB, ["IC_V4"], PAPER_1, IC_V1=broken, IC_V4=Condor())
check("TC-BEAT-0190 … in the morning Indica's error stops the run before anything was closed: the same",
      OUT == failed(SW.MORNING_JOB, ["IC_V4"], "left"), OUT)
SL.load_strategy_config = keep_cfg


def quiet(*args):
    try:
        return SW.job_failed(*args) is None
    except Exception as e:
        return repr(e)


got = [quiet(*args) for args in ((None,), ([],), ({}, "IC_V1"), (EOD_JOB, []), (EOD_JOB, None), (EOD_JOB, "IC_V1"), ("no such job", "X"))]
keep_sched, SW._sched = SW._sched, None
got.append(quiet(EOD_JOB, "IC_V1"))
SW._sched, SW._clock = keep_sched, locked
got.append(quiet(EOD_JOB, "IC_V1"))
SW._clock = lambda: Clock.wall
check("TC-BEAT-0191 job_failed cannot raise into a close: odd names, no scheduler, a broken clock", got == [True] * 9, got)
MH.is_trading_day = keep_day

print("── 6. which strategies are flat after the close: the engines' own settings")
import importlib                                                            # noqa: E402

real = importlib.reload(SW)._should_be_flat
for sid, cfg, want in (("IC_V1", {"exit_mode": "EOD"}, True), ("IC_V2", {"exit_mode": "NEXT_OPEN"}, False),
                       ("IC_V4", {}, False), ("TMA_V2", {"trade_mode": "POSITIONAL"}, False),
                       ("TMA_V2", {"trade_mode": "INTRADAY", "weekend_kicker": {"enabled": True}}, False),
                       ("TMA_V1", {"trade_mode": "INTRADAY"}, True), ("VET_V1", {"eod_square": False}, False),
                       ("VET_V1", {"eod_square": True}, True), ("TSG_V1", {}, True), ("ORB_V1", {}, True)):
    SL.load_strategy_config = lambda s, cfg=cfg: cfg
    check(f"TC-BEAT-0140 {sid} {cfg}: {'flat' if want else 'may carry'}", real(sid) is want, real(sid))

from app.jobs import broker_session_watch as BSW                            # noqa: E402
from app.license import license_state as LIC                                # noqa: E402

LIC.license_allows_strategy = lambda s: s in ("IC_V2", "VET_V1", "SCALP_V1")
check("TC-BEAT-0144 only strategies of this licence are watched, and only those with a watched loop",
      SW._launched(SW.RULES) == ["IC_V2", "VET_V1"], SW._launched(SW.RULES))
SL.load_strategy_config = lambda s: {"trade_execution_mode": {"IC_V2": "LIVE", "VET_V1": "OFF"}.get(s, "PAPER")}
check("TC-BEAT-0145 the mode is the one in Settings", [SW._mode(s) for s in ("IC_V2", "VET_V1", "TSG_V1")] ==
      ["LIVE", "OFF", "PAPER"], [SW._mode(s) for s in ("IC_V2", "VET_V1", "TSG_V1")])
got = []
for state in (True, False):
    BSW.LAST.clear()
    BSW.LAST.update(ts=5000.0, logged_in=state, trade_ready=state)
    got.append(SW._logged_in(5100.0))
check("TC-BEAT-0146 logged in to Kite or not: the login watch's own answer", got == [True, False], got)

print("── 7. the server")
i = SERVER.index("watch_scheduler(scheduler)")
check("TC-BEAT-0141 api_server: the scheduler is watched before it starts; the watcher starts at the end of start-up, on its own "
      "thread, and cannot stop start-up", i < SERVER.index("scheduler.start()", i) and re.search(
          r"try:\n\s+start_still_working\(\)\n\s+except Exception", SERVER) is not None, "")
check("TC-BEAT-0142 api_server: a start-up failure that reached the phone is not told twice",
      re.search(r"if telegram_api\.send_telegram_message\(bot_token, chat_id, msg\):.*\n\s+told_label\(label\)", SERVER)
      is not None, "")
lines = []
OBS.write_audit_log = lines.append


class Ev:
    def __init__(self, code, jid):
        self.code, self.job_id, self.scheduled_run_time, self.exception, self.traceback = code, jid, None, None, None


for jid in (SW.HEART_ID, "vet_live_eod_squareoff"):
    for code in (EVENT_JOB_EXECUTED, EVENT_JOB_MISSED, EVENT_JOB_ERROR):
        OBS._listener(Ev(code, jid))
h = OBS._AuditBridgeHandler()
for jid in (SW.HEART_ID, "vet_live_eod_squareoff"):
    h.emit(logging.LogRecord("apscheduler", logging.INFO, "", 0, 'Running job "%s (trigger)"', (jid,), None))
check("TC-BEAT-0143 the heartbeat writes nothing into the log (it would be thousands of lines a day), the other jobs do",
      len(lines) == 4 and not any(SW.HEART_ID in x for x in lines), lines)

print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
