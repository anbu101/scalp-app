# backend/app/services/still_working.py
#
# ── STILL_WORKING_20261224 ── (TD-343, DEF-249) is every strategy still checking the market?
#
# Before this, nothing noticed a strategy whose loop had stopped, hung or lost its prices: the
# Dashboard looked normal while a stop loss that lives in the app could not act. On 26 Oct 2026
# the app's own timer slept as well: no scheduled job ran until 16:14.
#
#   beat(strategy, prices_ok)  one line in every loop that drives a strategy, once per pass.
#                              Memory only: no lock, no disk, no network, never raises.
#   Watcher                    its own daemon thread, every 30 s (not a scheduler job: the
#                              scheduler is one of the things it watches). One alert per outage and
#                              one "working again" note. LIVE = bell + Telegram, PAPER = bell only.
#   watch_scheduler            a job of its own every minute is the scheduler's heartbeat. When the
#                              computer has slept, or that job is late, the watcher calls wakeup():
#                              jobs that are due run at once under their own grace rules. It cannot
#                              run a job twice and changes no schedule (see test_still_working_scheduler).
#   job_failed(job id, who)    a job that catches its own error notes it here, or nobody would know that it failed.
#
# It only reads. It never places, changes or cancels an order and never takes a strategy's lock
# (a hung loop may be holding it): what it needs to word an alert comes from the trade tables and
# from plain attributes of the managers.
#
# Silent here, because another alert already covers it: Kite not logged in (broker_session_watch),
# prices missing in a strategy that has its own alarm for that (_Rule.own), and a strategy whose own
# alert has just said that it is not running (told(): then only the bell gets a line).
from __future__ import annotations

import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Dict, List, NamedTuple, Optional, Tuple

from app.event_bus.audit_logger import write_audit_log

IST = timezone(timedelta(hours=5, minutes=30))
PERIOD_S = 30               # how often the watcher looks
FIRST_PASS_S = 420          # start-up, a wake-up or a late login → first pass (slowest seen: 141 s)
FRESH_S = 150               # two price reports further apart than this are not one outage
NEAR_S = 60                 # strategies this close to their limit go into the same message
OK_S, OK_FLAPPING_S = 60, 600        # good for this long = over; the longer one after a repeat …
FLAPPING_S = 1800                    # … within half an hour, so that a flapping feed is one alert
SLEPT_S = 60                # the clock moved this much more than the computer's running time
HEART_LATE_S = 105          # the scheduler's one-minute heartbeat + this thread's own 30 s + slack
SCHEDULER_OUT_S = 180       # still late this long after the first wake-up → alert
RECHECK_S = 180             # a missed or failed job is judged after the engines had time to act
HEART_ID = "still_working_heartbeat"
CONDORS = ("IC_V1", "IC_V2", "IC_V4")
DAY_LOOPS = ("TMA_V1", "TMA_V2", "VET_V1")      # started once a day, never after 15:00 (day_cycle.BOOT_CUTOFF_MIN)

_clock = time.time          # patched by the suites
_mono = time.monotonic


# ─────────────────────────────── the signal ───────────────────────────────
class _Beat:
    __slots__ = ("last", "good", "good_at", "bad_since", "bad_at", "told")

    def __init__(self):
        self.last = 0.0          # last completed pass
        self.good = 0            # passes that saw prices
        self.good_at = 0.0
        self.bad_since = 0.0     # first pass of the current run without prices (0 = none)
        self.bad_at = 0.0        # latest pass without prices
        self.told = 0.0          # its own alert said that it is not running


_beats: Dict[str, _Beat] = {}


def beat(strategy: str, prices_ok: Optional[bool] = True) -> None:
    """One pass of the strategy's loop is done. prices_ok: True = it saw prices, False = it needed
    them and got none, None = this pass says nothing about prices. Never raises, never waits."""
    try:
        b = _beats.get(strategy)
        if b is None:
            b = _beats.setdefault(strategy, _Beat())
        now = _clock()
        b.last = now
        if prices_ok:
            b.good += 1
            b.good_at = now
            b.bad_since = 0.0
        elif prices_ok is not None:
            if not b.bad_since or now - b.bad_at > FRESH_S:
                b.bad_since = now
            b.bad_at = now
    except Exception:
        pass


def all_priced(rows, keys) -> bool:
    """Every key has a last price in this Kite ltp / quote answer. Never raises."""
    try:
        return all(float((rows.get(k) or {}).get("last_price") or 0) > 0 for k in keys)
    except Exception:
        return False


def told(strategy: str) -> None:
    """Call it right after the strategy's own alert that it is not running. If that alert reached the phone,
    the watcher writes to the bell only until the strategy's next pass: one outage, one message."""
    try:
        from app.api.telegram_api import last_alert_sent
        if last_alert_sent():
            _told(strategy)
    except Exception:
        pass


def _told(strategy: str) -> None:
    _beats.setdefault(strategy, _Beat()).told = _clock()


_TASKS = {"ic_runtime": CONDORS, "tma_selection_loop": ("TMA_V1",), "tma2_selection_loop": ("TMA_V2",),
          "vet_selection_loop": ("VET_V1",)}


def told_label(label: str) -> None:
    """The start-up failure alert for this phase ("launch TSG_V1", "vet_selection_loop (task exited)") reached
    the phone: the same as told() for the strategy it names."""
    try:
        text = str(label).lower()
        for sid in RULES:
            if sid.lower() in text or any(t in text and sid in s for t, s in _TASKS.items()):
                _told(sid)
    except Exception:
        pass


# ─────────────────────────────── the rules ────────────────────────────────
class _Rule(NamedTuple):
    start: int                       # minutes of the day (IST) in which the loop must be passing
    end: int
    silent: int                      # seconds without a pass = it has stopped
    prices: Optional[Tuple[int, int, int]] = None     # from, to (minutes), seconds without prices
    own: str = ""                    # its own alarm for missing prices: "", "after 5" or "always"


_OPEN, _CLOSE = 9 * 60 + 15, 15 * 60 + 45             # NFO session (market_hours.FNO_CLOSE)
_SPOT = (9 * 60 + 16, 15 * 60 + 15)                   # first finished NIFTY candle … the index stands still
# `silent` is the longest pass a HEALTHY loop can make, rounded up. An entry or an exit is driven
# inside the pass, and its waits are the engines' own time-outs:
#   condors      4 legs × 45 s to fill + 3 × 31 s to undo them            = 273 s
#   Tigris       entry 4 × 28 s + 93 s = 205 s, exits 6 × 31 s            = 186 s
#   Timberwolf,  one pass a minute (60) + exit 62 + entry 90 + weekend buy 45 = 257 s
#   Tomahawk     the same without the weekend buy
#   Velvet       60 + exit 62 + entry 90                                  = 212 s; its loop ends at 15:29
#   the others   one leg, a pass every 1–5 s
RULES: Dict[str, _Rule] = {
    **{sid: _Rule(_OPEN, _CLOSE, 300, (_OPEN, _CLOSE, 180)) for sid in CONDORS},
    **{sid: _Rule(_OPEN, _CLOSE, 240, (_OPEN, _CLOSE, 180)) for sid in ("TSG_V1", "TSG_V2")},
    **{sid: _Rule(_OPEN, _CLOSE, 300, (*_SPOT, 300), "after 5") for sid in ("TMA_V1", "TMA_V2")},
    "VET_V1": _Rule(_OPEN, 15 * 60 + 28, 240, (*_SPOT, 180), "always"),
    "ORB_V1": _Rule(_OPEN, 13 * 60 + 30, 180, (_OPEN, 13 * 60 + 30, 180)),
    # these two report prices only while they hold a trade
    **{sid: _Rule(_OPEN, 15 * 60 + 30, 180, (_OPEN, 15 * 60 + 30, 180)) for sid in ("BRK_V1", "EMC_V1", "BB_V3", "SNX_V1")},   # ── SNX_V1_20261228 ──
}


# ─────────────────── facts about the app (patched by the suites) ───────────
def _trading_day(day) -> bool:
    from app.utils.market_hours import is_trading_day
    return bool(is_trading_day(day))


def _logged_in(now: float) -> bool:
    from app.monitor.snapshot import broker_status      # the login watch's answer, else the header chip's
    st = broker_status(now)
    return True if st is None else bool(st.get("logged_in"))


def _launched(sids) -> List[str]:
    """Those that start-up launched: enabled and on this licence, the same test."""
    from app.license import license_state
    from app.strategy.strategy_registry import STRATEGIES
    return [s for s in sids if (STRATEGIES.get(s) or {}).get("enabled") and license_state.license_allows_strategy(s)]


def _mode(sid: str) -> str:
    from app.risk.execution_modes import strategy_mode
    return strategy_mode(sid)


def _wants_live(mode: str) -> bool:
    return mode in ("LIVE", "PAPER_LIVE")


def _open_live(sid: str) -> Optional[bool]:
    """Does it hold a LIVE position? None = could not tell."""
    try:
        from app.execution.strategy_executor import open_live_rows
        n = open_live_rows(sid)
        return None if n is None else n > 0
    except Exception:
        return None


def _stops_stand(sid: str) -> bool:
    """The stop loss of its open LIVE position is an order at the broker, so it acts without the app.
    Read from the manager's own memory without its lock; any doubt = False (Tigris and Velvet: never)."""
    try:
        if sid in CONDORS:
            from app.engine.ic.ic_runtime import IC_REGISTRY
            gm = IC_REGISTRY[sid].manager
            shorts = [leg for leg in gm.current_group().open_legs() if leg.is_short]
            return bool(shorts) and not gm.is_paper() and all(gm.leg_runtime(s.leg_id).get("gtt_ids") for s in shorts)
        if sid in ("TMA_V1", "TMA_V2"):
            if sid == "TMA_V1":
                from app.engine.tma.tma_selection_loop import get_manager
            else:
                from app.engine.tma2.tma2_selection_loop import get_manager
            g = get_manager().group
            return g["mode"] == "LIVE" and bool(g["sell"]["gtt_id"])
        if sid == "BRK_V1":
            from app.engine.brk.brk_runtime import get_brk_manager
            pos = get_brk_manager().pos
            return pos.mode == "LIVE" and bool(pos.gtt_id)
        if sid in ("SNX_V1", "BB_V3", "EMC_V1"):           # ── SNX_BROKER_STOP_20261229 ── ── EMBER_F_20270101 ── Ember
            if sid == "SNX_V1":
                from app.engine.snx_v1.sphinx_runtime import get_snx_manager as get
            elif sid == "EMC_V1":
                from app.engine.emc.emc_runtime import get_emc_manager as get
            else:
                from app.engine.bb_v3.beacon_runtime import get_bb3_manager as get
            return get().stop_at_zerodha()
    except Exception:
        pass
    return False


def _snx_night(sid: str = "SNX_V1") -> bool:
    """── SNX_WEEKEND_20261229 ── Does Sphinx (or ── BB3_LIVE_20261229 ── Beacon) hold a real weekend or evening option? It keeps it to the next
    morning also when the switches were turned off meanwhile."""
    try:
        from app.db.sqlite import get_conn
        from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
        return get_conn().execute(on_book(get_conn(), "SELECT 1 FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL AND UPPER(trade_mode)='LIVE'"
                                  " AND trade_class IN ('weekend','evening') LIMIT 1"), (sid,)).fetchone() is not None
    except Exception:
        return False


def _should_be_flat(sid: str) -> bool:
    """It holds nothing after its end-of-day job (the engines' own defaults). False = it may carry overnight."""
    from app.config.strategy_loader import load_strategy_config
    cfg = load_strategy_config(sid) or {}
    if sid in CONDORS:
        return str(cfg.get("exit_mode") or "NEXT_OPEN").upper() == "EOD"
    if sid in ("TMA_V1", "TMA_V2"):
        return (str(cfg.get("trade_mode", "INTRADAY")).upper() == "INTRADAY"
                and not (cfg.get("weekend_kicker") or {}).get("enabled"))
    if sid == "VET_V1":
        return bool(cfg.get("eod_square", True))
    if sid == "BB_V3":   # ── BB3_PAPER_20261226 ── Beacon's weekend call is held over a break on purpose
        return not (cfg.get("weekend_on", True) or _snx_night(sid))
    if sid == "SNX_V1":   # ── SNX_V1_20261228 ── Sphinx's evening trade is held to the next session's 09:16 on purpose, ── SNX_WEEKEND_20261229 ── its weekend trade to 09:20
        return not (cfg.get("evening_on", True) or cfg.get("weekend_on", True) or _snx_night())
    return True


# ───────────────────────────── plain English ──────────────────────────────
def _hm(ts: float) -> str:
    return datetime.fromtimestamp(ts, IST).strftime("%H:%M")


def _names(sids, paper: bool = False) -> str:
    from app.config.strategy_display import codename
    n = [codename(s) + (" (paper)" if paper else "") for s in sids]
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " and " + n[-1]


def _headline(kind: str, sids, since: float, live: bool) -> str:
    who, one = _names(sids, paper=not live), len(sids) == 1
    if kind == "prices":
        return f"{who} cannot see prices since {_hm(since)}."
    if kind == "never":
        return f"{who} {'has' if one else 'have'} not started checking the market today."
    if kind == "late":
        return f"{who} {'does' if one else 'do'} not start after 15:00."
    return f"{who} {'has' if one else 'have'} not checked the market since {_hm(since)}."


def _details(kind: str, sids, live: bool) -> str:
    """What it means for the money: only what the app can vouch for."""
    if not live:
        return "Its stop loss cannot act until they are back." if kind == "prices" and len(sids) == 1 else (
            "Their stop losses cannot act until they are back." if kind == "prices" else "Restart the app.")
    held = {s: _open_live(s) for s in sids}
    safe = [s for s in sids if held[s] and _stops_stand(s)]
    bare = [s for s in sids if held[s] and s not in safe]
    doubt = [s for s in sids if held[s] is None]
    one, out = len(sids) == 1, []
    if kind == "prices":
        if bare:
            out.append("Its stop loss cannot act until they are back." if one else
                       f"The stop loss of {_names(bare)} cannot act until they are back.")
        if safe:
            out.append("Its stop-loss orders at the broker still stand; its other exits wait for prices." if one else
                       f"The stop-loss orders of {_names(safe)} at the broker still stand; other exits wait for prices.")
    else:
        if bare:
            out.append("It has a live position open that the app is not watching." if one else
                       f"The app is not watching the live position of {_names(bare)}.")
        if safe:
            out.append("Its stop-loss orders at the broker still stand, but the app is not watching its live position."
                       if one else f"The stop-loss orders of {_names(safe)} at the broker still stand, but the app is "
                                   f"not watching the position.")
    if doubt:
        out.append(f"The app could not tell whether {'it' if one else _names(doubt)} holds a live position.")
    if not (bare or safe or doubt):
        out.append("No live position is open.")
    look = bool(bare or doubt)
    if kind in ("prices", "late"):                    # a restart would not help
        out += ["Check Kite."] if look else []
    else:
        out.append("Check Kite, then restart the app." if look else "Restart the app.")
    return " ".join(out)


def _back(kind: str, sids, since: float, live: bool, now: float) -> str:
    who, one = _names(sids, paper=not live), len(sids) == 1
    if kind == "prices":
        return f"{who} can see prices again ({_hm(now)}). They were missing since {_hm(since)}."
    if kind == "never":
        return f"{who} {'is' if one else 'are'} now checking the market ({_hm(now)})."
    return (f"{who} {'is' if one else 'are'} checking the market again ({_hm(now)}). "
            f"{'It' if one else 'They'} had stopped at {_hm(since)}.")


# ───────────────────────────────── sending ────────────────────────────────
def _bell(code: str, msg: str, severity: str, live: bool, sid: str) -> None:
    write_audit_log(f"[STILL_WORKING][{'LIVE' if live else 'PAPER'}] {msg}")
    from app.event_bus.inapp_events import record_alert
    record_alert(code, msg, severity=severity, strategy_id=sid, mode="live" if live else "paper")


def _phone(send: str, data: dict) -> None:
    try:
        from app.api import telegram_api
        getattr(telegram_api, send)(data)
    except Exception as e:
        write_audit_log(f"[STILL_WORKING][ERR] not sent to Telegram: {e!r}")


def _alert(msg: str, live: bool, sid: str = "", phone: bool = True) -> None:
    _bell("STILL_WORKING", msg, "error" if live else "warning", live, sid)
    if live and phone:                                # notify_critical sees that bell entry and adds no second one
        _phone("notify_critical", {"message": msg, "severity": "error", "mode": "LIVE",
                                   **({"strategy_id": sid} if sid else {})})


def _good_news(msg: str, live: bool, sid: str = "", phone: bool = True) -> None:
    _bell("STILL_WORKING_OK", msg, "info", live, sid)
    if live and phone:
        _phone("notify_system_alert", {"message": msg, "severity": "info", "title": "WORKING AGAIN"})


# ─────────────────────────────── the scheduler ────────────────────────────
# The jobs that close LIVE positions, with the strategies each one closes. (The paper sweep at 15:25 has its own
# alarm: the 15:35 watchdog in jobs/eod_safety.py.)
CLOSING_JOBS: Dict[str, Tuple[str, ...]] = {
    "scalp_v1_live_eod_squareoff": ("SCALP_V1",), "scalp_v3_live_eod_squareoff": ("SCALP_V3",),
    "scalpv5_live_eod_squareoff": ("SCALP_V5",), "bb_live_eod_squareoff": ("BB_V1",),
    "bb_v2_live_eod_squareoff": ("BB_V2",), "ha_live_eod_squareoff": ("HA_V1",),
    "ic_live_eod_squareoff": CONDORS, "tsg_v1_live_eod_squareoff": ("TSG_V1",),
    "tsg_v2_live_eod_squareoff": ("TSG_V2",), "tma_live_eod_squareoff": ("TMA_V1",),
    "tma2_live_eod_squareoff": ("TMA_V2",), "vet_live_eod_squareoff": ("VET_V1",),
    "brk_live_eod_squareoff": ("BRK_V1",), "emc_v1_eod_backstop": ("EMC_V1",), "bb_v3_eod_backstop": ("BB_V3",), "snx_v1_eod_backstop": ("SNX_V1",), "orb_v1_eod_backstop": ("ORB_V1",),
    "ic_morning_squareoff": CONDORS,
}
MORNING_JOB = "ic_morning_squareoff"
RECON_JOB = "broker_recon_poll"
CHECKING_JOBS = {"broker_session_watch": ("Kite login check", "a lost Kite login", "Restart the app."),
                 RECON_JOB: ("position check against Kite", "a position that differs in Kite", "Check your positions in Kite.")}
CHECK_FAILS = 3             # a check that repeats every minute or two: say so after this many in a row


class _Scheduler:
    def __init__(self):
        self.scheduler = None
        self.since = 0.0         # watched since
        self.beat = 0.0          # its last heartbeat
        self.events: deque = deque(maxlen=300)      # (job id, missed?, scheduled at, seen at, strategies)
        self.fails: Dict[str, float] = {}           # check → failed runs in a row, -inf = told
        self.caught: Dict[Tuple[str, str], float] = {}     # (job, strategy or "") → when it noted that its run failed


_sched = _Scheduler()


def _heart() -> None:
    _sched.beat = _clock()


def job_failed(job_id: str, strategy: str = "") -> None:
    """A job calls this where it catches its own error and nobody else is told: for the scheduler that run was fine.
    `strategy` = the one whose close failed, for a job that serves several; without it the whole run failed.
    Memory only, never raises. (Bobbin, Baobab and Harbor catch theirs inside the engine, and so does Scala when its
    trade book cannot be written: still only in the log.)"""
    try:
        _sched.caught[(job_id, strategy)] = _clock()
    except Exception:
        pass


def _on_job(event) -> None:
    """Only notes what happened; the watcher's thread judges and speaks. Never raises."""
    try:
        from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
        jid = event.job_id
        due, ran = event.scheduled_run_time.timestamp(), event.code == EVENT_JOB_EXECUTED
        # a note from before this run is not about it: Scribe's job is also called outside the scheduler, and KILL uses
        # the same close as Scenic's and Scribe's job
        caught = {k[1] for k in list(_sched.caught) if k[0] == jid and _sched.caught.pop(k, 0.0) >= due}
        if ran and not caught:
            _sched.fails.pop(jid, None)
        elif jid in CLOSING_JOBS:
            who = tuple(s for s in CLOSING_JOBS[jid] if s in caught) if ran and "" not in caught else ()
            _sched.events.append((jid, event.code == EVENT_JOB_MISSED, due, _clock(), who or CLOSING_JOBS[jid]))
        elif jid in CHECKING_JOBS and event.code != EVENT_JOB_MISSED:     # missed = asleep: the next one is due already
            _sched.fails[jid] = _sched.fails.get(jid, 0) + 1
    except Exception:
        pass


def watch_scheduler(scheduler) -> None:
    """Give the scheduler its heartbeat and listen to its jobs. Call before scheduler.start(). Never raises."""
    try:
        from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
        scheduler.add_job(_heart, trigger="interval", seconds=60, id=HEART_ID, name=HEART_ID,
                          replace_existing=True, max_instances=1, coalesce=True)
        scheduler.add_listener(_on_job, EVENT_JOB_ERROR | EVENT_JOB_EXECUTED | EVENT_JOB_MISSED)
        _sched.scheduler, _sched.since, _sched.beat = scheduler, _clock(), 0.0
    except Exception as e:
        write_audit_log(f"[STILL_WORKING] the scheduler is not watched: {e!r}")


# ─────────────────────────────── the watcher ──────────────────────────────
class _Found(NamedTuple):
    sid: str
    since: float             # last pass / first pass without prices; 0 = never passed today
    over: float              # seconds beyond the limit; just under 0 = close to it


class _Outage:
    __slots__ = ("since", "live", "group", "how", "seen", "ok", "need")

    def __init__(self, since, live, group, how, seen, need):
        self.since, self.live = since, live
        self.group = group       # strategies told in one message share a number
        self.how = how           # "phone", "bell", or "own" = its own alarm tells it, only shown here
        self.seen = seen         # the loop's last pass while it was silent
        self.ok = 0.0            # good again since
        self.need = need         # … and over once it was good for this long


class Watcher:
    def __init__(self):
        self.prev = None                              # last look: wall clock, running clock, wall clock at its end
        self.awake = _clock()                         # the computer has been awake since
        self.sleeps: deque = deque(maxlen=60)         # when it slept: (from, to)
        self.day = None
        self.watched: Optional[List[str]] = None
        self.due: Dict[str, float] = {}               # strategy → it should have been passing since
        self.modes: Dict[str, str] = {}
        self.good0: Dict[str, int] = {}
        self.outages: Dict[Tuple[str, str], _Outage] = {}      # (strategy, "never" | "late" | "loop" | "prices")
        self.ended: Dict[Tuple[str, str], float] = {}
        self.not_held: Dict[str, float] = {}
        self.groups = 0
        self.wake_next = False                        # the computer has just woken up: wake the scheduler next time
        self.sched_late = 0.0                         # first look at which the heartbeat was late
        self.sched_out: Optional[Tuple[float, bool]] = None       # (stopped at, LIVE) once alerted
        self.check_told: Dict[str, float] = {}        # check → its last "has failed" alert

    def tick(self) -> None:
        now, mono = _clock(), _mono()
        try:
            self._look(now, self._clock_moved(now, mono))
        finally:
            self._publish()
            self.prev = (now, mono, _clock())

    def _look(self, now: float, moved: float) -> None:
        if self.watched is None:
            self.watched = _launched(RULES)
        if moved:
            write_audit_log(f"[STILL_WORKING] the computer slept or its clock was changed ({moved / 60:.0f} min)")
            self.sleeps.append((self.prev[0], now))
            self.awake = now
            self.due.clear()
        at = datetime.fromtimestamp(now, IST)
        minute = at.hour * 60 + at.minute
        if at.date() != self.day:
            self.day = at.date()
            self.good0 = {s: b.good for s, b in list(_beats.items())}
            for d in (self.outages, self.ended, self.not_held, self.due):
                d.clear()
        trading = _trading_day(self.day)
        try:
            self._look_at_scheduler(now, bool(moved), trading and 8 * 60 + 30 <= minute < 16 * 60)
        except Exception as e:
            write_audit_log(f"[STILL_WORKING][ERR] scheduler: {e!r}")
        if trading and _OPEN <= minute < _CLOSE:
            self._look_at_strategies(now, minute, now - (at.hour * 3600 + at.minute * 60 + at.second))
        else:
            self.outages.clear()

    def _clock_moved(self, now: float, mono: float) -> float:
        """Seconds the clock moved beyond the time the computer was running, else 0."""
        if self.prev is None:
            return 0.0
        wall0, mono0, end0 = self.prev
        moved = (now - wall0) - (mono - mono0)        # macOS, Linux: the running clock stops in sleep
        if sys.platform == "win32":                   # Windows: it goes on, but the 30 s wait does not
            moved = max(moved, now - end0 - PERIOD_S)
        return moved if abs(moved) > SLEPT_S else 0.0

    # ── strategies ──
    def _look_at_strategies(self, now: float, minute: int, day0: float) -> None:
        found: Dict[Tuple[str, bool, str], List[_Found]] = {}
        logged_in = _logged_in(now)
        for sid in self.watched:
            rule, b, mode = RULES[sid], _beats.get(sid) or _Beat(), _mode(sid)
            mine = [k for k in self.outages if k[0] == sid]
            if (not logged_in or not rule.start <= minute < rule.end
                    or (mode == "OFF" and mine and not self._holds_live(sid, now))):
                self.due.pop(sid, None)
                for k in mine:
                    self.outages.pop(k)
                continue
            if self.modes.get(sid) == "OFF" and mode != "OFF":
                self.due.pop(sid, None)               # a loop may rest while it is OFF: start-up time again
            self.modes[sid] = mode
            last = b.last if b.last >= day0 else 0.0
            for kind, since, over in self._states(sid, rule, b, last, now, minute, day0):
                o = self.outages.get((sid, kind))
                if o is not None and over >= 0:
                    o.ok, o.seen = 0.0, last          # still, or once more before it was over
                if over < -NEAR_S or (o is not None and (o.live or over < 0)):
                    continue
                live = (kind != "late" and _wants_live(mode)) or self._holds_live(sid, now)
                if not live and (mode == "OFF" or kind == "late" or o is not None):
                    continue                          # (told as PAPER and LIVE since: told once more)
                how = ("own" if kind == "prices" and self._own_alarm(sid, rule, b) else
                       "bell" if kind != "prices" and b.told > last and b.told >= day0 else "phone")
                found.setdefault((kind, live, how), []).append(_Found(sid, since, over))
            self._good_again(sid, b, now)
        for (kind, live, how), items in found.items():
            if max(f.over for f in items) >= 0:
                self._tell(kind, live, how, items, now)
        self._tell_ended(now)

    def _states(self, sid, rule, b, last, now, minute, day0):
        """(kind, since, seconds over the limit) of its loop, and of its prices while it reports none."""
        due = self.due.setdefault(sid, now)
        limit = rule.silent if last >= due else max(rule.silent, FIRST_PASS_S)
        if last or sid not in DAY_LOOPS or due + FIRST_PASS_S <= day0 + 15 * 3600:
            yield ("loop" if last else "never"), last, now - max(last, due) - limit
        elif minute < 15 * 60 + 25:                   # by design until the next morning: told only if a LIVE
            yield "late", last, now - due - limit     # position is open, and while it could still be stopped out
        if rule.prices and b.bad_since and now - b.bad_at <= FRESH_S and rule.prices[0] <= minute < rule.prices[1]:
            since = max(b.bad_since, day0 + rule.prices[0] * 60)
            yield "prices", since, now - max(since, due) - rule.prices[2]

    def _own_alarm(self, sid, rule, b) -> bool:
        return rule.own == "always" or (rule.own == "after 5" and b.good - self.good0.get(sid, 0) >= 5)

    def _holds_live(self, sid, now) -> bool:
        """OFF or PAPER in Settings with a LIVE position still open. A "no" is good for 5 minutes."""
        if now - self.not_held.get(sid, float("-inf")) < 300:
            return False
        held = _open_live(sid) is True
        if not held:
            self.not_held[sid] = now
        return held

    def _good_again(self, sid, b, now) -> None:
        for key in [k for k in self.outages if k[0] == sid]:
            o = self.outages[key]
            if key[1] != "prices":
                good = b.last > o.seen
            else:
                good = not b.bad_since and b.good_at > o.since
                if not good and now - b.bad_at > 2 * FRESH_S:
                    self.outages.pop(key)             # it no longer asks for prices: the position is gone
                    continue
            if good and not o.ok:
                o.ok = now

    def _tell(self, kind, live, how, items, now) -> None:
        self.groups += 1
        for f in items:
            again = now - self.ended.get((f.sid, kind), float("-inf")) < FLAPPING_S
            self.outages[(f.sid, kind)] = _Outage(f.since, live, self.groups, how, f.since if kind != "prices" else 0,
                                                  OK_FLAPPING_S if again else OK_S)
        if how != "own":
            sids = [f.sid for f in items]
            _alert(f"{_headline(kind, sids, min(f.since for f in items), live)} {_details(kind, sids, live)}", live,
                   sids[0] if len(sids) == 1 else "", phone=how == "phone")

    def _tell_ended(self, now) -> None:
        """One note per message, once every strategy it named is fine again."""
        for g in sorted({o.group for o in self.outages.values()}):
            mine = {k: o for k, o in self.outages.items() if o.group == g}
            if not all(o.ok and now - o.ok >= o.need for o in mine.values()):
                continue
            for k in mine:
                self.outages.pop(k)
                self.ended[k] = now
            (_sid, kind), o = next(iter(mine.items()))
            if o.how != "own":
                sids = [k[0] for k in mine]
                _good_news(_back(kind, sids, min(x.since for x in mine.values()), o.live,
                                 min(x.ok for x in mine.values())), o.live, sids[0] if len(sids) == 1 else "",
                           phone=o.how == "phone")

    # ── scheduler ──
    def _live_somewhere(self) -> bool:
        return any(_wants_live(_mode(s)) or _open_live(s) for s in self.watched)

    def _look_at_scheduler(self, now: float, moved: bool, in_hours: bool) -> None:
        s = _sched
        if s.scheduler is None:
            return
        late = now - max(s.beat, s.since, self.awake) > HEART_LATE_S
        if late and not self.sched_late:
            self.sched_late = now
            write_audit_log("[STILL_WORKING] the scheduler is late: waking it")
        elif not late:
            self.sched_late = 0.0
        # Due jobs then run under their own grace rules. After a sleep not at the first look but 30 s later:
        # Wi-Fi needs a few seconds, and the scheduler's own short wait (under a minute) is normally over by then,
        # so that a closing job never runs sooner after a wake-up than it did before this watcher.
        if moved:
            self.wake_next = True
        elif late or self.wake_next:
            self.wake_next = False
            try:
                s.scheduler.wakeup()
            except Exception:
                pass                                  # it never started: the alert below says so
        if self.sched_out is None and late and in_hours and now - self.sched_late >= SCHEDULER_OUT_S:
            self.sched_out = (max(s.beat, s.since), self._live_somewhere())
            _alert(f"The app's timed jobs have stopped since {_hm(self.sched_out[0])}: the end-of-day closes, the Kite "
                   f"login check and the position check will not run. Restart the app.", self.sched_out[1])
        elif self.sched_out is not None and s.beat > self.sched_out[0]:
            _good_news(f"The app's timed jobs are running again ({_hm(s.beat)}). They had stopped at "
                       f"{_hm(self.sched_out[0])}.", self.sched_out[1])
            self.sched_out = None
        self._look_at_jobs(now)

    def _look_at_jobs(self, now: float) -> None:
        for jid, n in list(_sched.fails.items()):
            if n >= CHECK_FAILS:
                if jid == RECON_JOB and not _logged_in(now):
                    _sched.fails.pop(jid, None)       # the login watch says that; counted again from here
                    continue
                _sched.fails[jid] = float("-inf")     # said once; a good run starts the count again …
                if now - self.check_told.get(jid, float("-inf")) < FLAPPING_S:
                    continue                          # … but not one message after the other while Kite comes and goes
                self.check_told[jid] = now
                name, blind, do = CHECKING_JOBS[jid]
                _alert(f"The {name} has failed {n} times in a row. The app will not notice {blind} until it works again. {do}",
                       self._live_somewhere())
        if not _sched.events or now - _sched.events[-1][3] < RECHECK_S:
            return
        said: Dict[Tuple[bool, bool, str], Dict[str, float]] = {}
        for jid, missed, due, _seen, sids in [_sched.events.popleft() for _ in range(len(_sched.events))]:
            if not _trading_day(datetime.fromtimestamp(due, IST).date()):
                continue
            left = [sid for sid in sids if self._left_open(sid, jid)]
            if missed and not left:                   # every evening of a laptop that is shut before 15:15
                write_audit_log(f"[STILL_WORKING] {jid} was missed; no live position was left that it should have closed")
                continue
            # a trade that may be carried overnight is still closed on its expiry day, and that can be the run that failed
            held = [] if left or jid == MORNING_JOB else [sid for sid in sids if self._may_hold(sid)]
            for sid in left or held or _launched(sids):
                said.setdefault((missed, jid == MORNING_JOB, "left" if left else "held" if held else ""), {}).setdefault(sid, due)
        for (missed, morning, left), who in said.items():
            sids, due = sorted(who, key=lambda x: (who[x], x)), min(who.values())
            day = datetime.fromtimestamp(due, IST)
            at = "" if len(set(who.values())) > 1 else _hm(due) + " "
            what = (f"The {at}{'morning' if morning else 'end-of-day'} close of {_names(sids)}"
                    f"{'' if day.date() == self.day else day.strftime(' on %d %b')}")
            why = "failed" if not missed else "did not run" + (
                ": the computer was asleep" if any(a <= due <= b for a, b in self.sleeps) else "")
            _alert(f"{what} {why}. " + {
                "left": "A live position that should be closed may still be open. Check Kite and close it there.",
                "held": "A live position may still be open. If it expires today, check Kite and close it there.",
                "": "It left no live position open that should be closed."}[left],
                True, sids[0] if len(sids) == 1 else "", phone=bool(left))

    def _may_hold(self, sid: str) -> bool:
        """A LIVE position is open. Could not tell = yes for one that trades LIVE."""
        held = _open_live(sid)
        return _wants_live(_mode(sid)) if held is None else held

    def _left_open(self, sid: str, jid: str) -> bool:
        """A LIVE position is open that this job should have closed."""
        if not self._may_hold(sid):
            return False
        if jid != MORNING_JOB:
            return _should_be_flat(sid)
        try:
            from app.engine.ic.ic_runtime import IC_REGISTRY
            return bool(IC_REGISTRY[sid].manager.has_carried_open())
        except Exception:
            return False

    # ── what the app shows ──
    def _publish(self) -> None:
        global _problems
        groups: Dict[Tuple[str, bool], List[Tuple[str, float]]] = {}
        for (sid, kind), o in self.outages.items():
            if not o.ok:
                groups.setdefault((kind, o.live), []).append((sid, o.since))
        out = []
        for (kind, live), who in groups.items():
            since = min(t for _s, t in who)
            out.append({"text": _headline(kind, [s for s, _t in who], since, live), "kind": kind, "live": live,
                        "since": int(since)})
        if self.sched_out is not None:
            out.append({"text": f"The app's timed jobs have stopped since {_hm(self.sched_out[0])}.", "kind": "jobs",
                        "live": self.sched_out[1], "since": int(self.sched_out[0])})
        _problems = sorted(out, key=lambda p: not p["live"])


_problems: List[dict] = []


def problems() -> List[dict]:
    """What is wrong right now, LIVE first: [{text, kind, live, since}]. Empty = all is well."""
    return list(_problems)


def headline() -> Optional[str]:
    """One short line for the Dashboard, None when all is well."""
    p = problems()
    return " ".join(x["text"] for x in p[:2]) if p else None


# ─────────────────────────────── the thread ───────────────────────────────
_started = False
_start_lock = threading.Lock()


def _loop() -> None:
    watcher = Watcher()
    while True:
        try:
            watcher.tick()
        except Exception as e:
            write_audit_log(f"[STILL_WORKING][ERR] {e!r}")
        time.sleep(PERIOD_S)


def start_still_working() -> None:
    """Start the watcher's daemon thread. Call once, after the strategies were launched. Never raises."""
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
    try:
        threading.Thread(target=_loop, daemon=True, name="StillWorking").start()
        write_audit_log(f"[STILL_WORKING] started (every {PERIOD_S} s)")
    except Exception as e:
        write_audit_log(f"[STILL_WORKING][START_ERR] {e!r}")
