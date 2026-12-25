# backend/app/services/test_still_working.py
#
# ── STILL_WORKING_20261224 ── (TD-343) the watcher that says when a strategy has stopped checking
# the market or cannot see prices. A fake clock drives whole trading days: every loop passes in the
# rhythm of the real one (their longest healthy pass included), the watcher looks every 30 s, and
# what reaches the bell and the phone is counted. A normal day must be silent.
#
# The real loops are in backend/app/engine/test_still_working_loops.py, the scheduler in
# test_still_working_scheduler.py.
#   PYTHONPATH=backend python3 backend/app/services/test_still_working.py
from __future__ import annotations

import os
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.api import telegram_api as TA                     # noqa: E402
from app.event_bus import inapp_events as IE               # noqa: E402
from app.services import still_working as SW               # noqa: E402
from app.utils.market_hours import is_trading_day          # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
PASSED, FAILS = [0], []


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


BELL, PHONE = [], []          # (severity, mode, strategy, text) and the phone's text


_record_event = IE.record_event


def _bell(event_type, **k):
    BELL.append((k.get("severity"), k.get("mode"), k.get("strategy_id"), k.get("message")))
    return _record_event(event_type, **k)                # the real bell: notify_critical looks there


IE.record_event = _bell
IE._alert_entitled = lambda sid, sev: True
_fanout, TA._fanout = TA._fanout, lambda key, message, **k: PHONE.append(message)
SW.write_audit_log = lambda *a, **k: None

TUE, WED, FRI, SAT, HOLIDAY = "2026-12-22", "2026-12-23", "2026-12-18", "2026-12-19", "2026-12-25"
ALL = list(SW.RULES)
CORE = ["IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V2", "VET_V1"]


def ts(day, hms):
    h, m, *s = (int(x) for x in hms.split(":"))
    d = date.fromisoformat(day)
    return datetime(d.year, d.month, d.day, h, m, s[0] if s else 0, tzinfo=IST).timestamp()


def hm(t):
    return datetime.fromtimestamp(t, IST).strftime("%H:%M:%S")


class Loop:
    """One strategy's loop as its passes: every `every` seconds from `start` to `end`. `long` maps a
    time to the seconds that pass takes (an entry or an exit is driven inside a pass)."""

    def __init__(self, w, sid, every, start="08:40", end="23:59", prices=None, long=None):
        self.w, self.sid, self.every, self.prices = w, sid, every, prices
        self.start, self.end, self.long = start, end, dict(long or {})
        self.next = max(ts(w.day, start), w.t + every)
        self.dead = False

    def fire(self):
        w = self.w
        hhmm = hm(w.t)[:5]
        if hhmm >= self.end or self.dead:
            self.next = None
            return
        if hhmm in self.long:                          # the pass that starts now ends later
            self.next = w.t + self.long.pop(hhmm)
            return
        SW.beat(self.sid, w.price(self))
        self.next = w.t + self.every if self.every < 60 else w.t - w.t % 60 + 61.5     # the minute timer's own rhythm


class World:
    def __init__(self, day=TUE, at="08:30", mode="LIVE", launched=CORE, modes=None, held=(), stops=(), logged_in=True):
        BELL.clear()
        PHONE.clear()
        SW._beats.clear()
        SW._sched.__init__()
        SW._problems = []
        self.day, self.t, self.mono = day, ts(day, at), 777.0
        self.modes = {s: mode for s in ALL}
        self.modes.update(modes or {})
        self.held, self.stops, self.logged_in = set(held), set(stops), logged_in
        self.unknown, self.blind = set(), {}            # blind: strategy → (from, to) without prices
        self.loops, self.dba = [], 0
        SW._clock, SW._mono = (lambda: self.t), (lambda: self.mono)
        SW._trading_day = lambda d: is_trading_day(d)
        SW._logged_in = lambda now: self.logged_in
        SW._launched = lambda sids: [s for s in launched if s in sids]
        SW._mode = lambda sid: self.modes[sid]
        SW._open_live = self._open
        SW._stops_stand = lambda sid: sid in self.stops
        self.w = SW.Watcher()
        self.next_look = self.t
        self.shown = []                                 # (time, line) whenever the Dashboard line changes

    def _open(self, sid):
        self.dba += 1
        return None if sid in self.unknown else sid in self.held

    def price(self, loop):
        if loop.prices is None:
            return None
        lo, hi = loop.prices
        if not lo <= hm(self.t)[:5] < hi:
            return None if loop.sid not in ("TMA_V1", "TMA_V2", "VET_V1") else False    # no candle before the open
        a, b = self.blind.get(loop.sid, self.blind.get("*", (0, 0)))
        return not a <= self.t < b

    def fleet(self, start="08:40", first=None, **kw):
        """Every launched strategy with its own rhythm; the long passes are the worst healthy ones."""
        first = first or {}
        for sid in self.w.watched or SW._launched(SW.RULES):
            s = first.get(sid, start)
            if sid in SW.CONDORS:                       # entry 09:18, prices while legs are open
                self.loops.append(Loop(self, sid, 4, s, prices=("09:18", "15:45"), long={"09:18": 273, "13:10": 93}, **kw))
            elif sid in ("TSG_V1", "TSG_V2"):
                self.loops.append(Loop(self, sid, 1, s, prices=("09:20", "15:27"), long={"09:16": 205, "15:26": 186}, **kw))
            elif sid in ("TMA_V1", "TMA_V2"):           # one pass a minute, 1.5 s after it
                l = Loop(self, sid, 60, s, end="15:50", prices=("09:16", "15:16"), long={"11:40": 197, "14:02": 152}, **kw)
                l.next = l.next - l.next % 60 + 61.5
                self.loops.append(l)
            elif sid == "VET_V1":
                l = Loop(self, sid, 60, s, end="15:29", prices=("09:16", "15:16"), long={"10:20": 152, "12:40": 152}, **kw)
                l.next = l.next - l.next % 60 + 61.5
                self.loops.append(l)
            elif sid == "ORB_V1":
                self.loops.append(Loop(self, sid, 2, max(s, "09:15"), end="13:30", prices=("09:15", "13:30"), **kw))
            else:
                self.loops.append(Loop(self, sid, 5, s, long={"09:26": 95}, **kw))
        return self

    def loop(self, sid):
        return next(l for l in self.loops if l.sid == sid)

    def go(self, to, day=None):
        end = ts(day or self.day, to)
        while True:
            nxt = min([self.next_look] + [l.next for l in self.loops if l.next is not None])
            if nxt >= end:
                self.mono += end - self.t
                self.t = end
                return self
            self.mono += nxt - self.t
            self.t = nxt
            for l in self.loops:
                if l.next is not None and l.next <= nxt:
                    l.fire()
            if self.next_look <= nxt:
                self.w.tick()
                line = SW.headline()
                if line != (self.shown[-1][1] if self.shown else None):
                    self.shown.append((hm(self.t), line))
                self.next_look = self.t + 30

    def sleep(self, to, day=None, network_after=50):
        """The computer sleeps now and wakes at `to`: the wall clock moves, nothing else does."""
        gap = ts(day or self.day, to) - self.t
        self.t += gap
        self.next_look += gap
        for l in self.loops:
            if l.next is not None:
                l.next += gap
        self.blind["*"] = (self.t, self.t + network_after)
        self.day = day or self.day
        return self

    def new_day(self, day, start="08:40"):
        self.day = day
        self.loops = []
        self.fleet(start)
        return self


def quiet(name, w):
    check(name, not BELL and not PHONE and not [x for x in w.shown if x[1]], f"bell {BELL} phone {PHONE} shown {w.shown}")


# ── 1. beat() ────────────────────────────────────────────────────────────
print("── 1. the signal itself")
SW._beats.clear()
N = 200_000
t0 = time.perf_counter()
for i in range(N):
    SW.beat("IC_V2", True)
per = (time.perf_counter() - t0) / N * 1e6
print(f"     beat() costs {per:.2f} microseconds")
check("TC-BEAT-0001 one pass costs microseconds (under 20)", per < 20, per)


def boom():
    raise RuntimeError("clock")


keep, SW._clock = SW._clock, boom
try:
    r = [SW.beat("IC_V2"), SW.beat(None), SW.beat(["not", "hashable"]), SW.told(["x"]), SW.told_label(object())]
    ok = r == [None] * 5
except Exception as e:                                                     # pragma: no cover
    ok, r = False, repr(e)
SW._clock = keep
check("TC-BEAT-0002 the signal cannot raise into a trading loop, whatever it is given", ok, r)

SW._beats.clear()
errs = []


def many(sid):
    try:
        for i in range(20_000):
            SW.beat(sid, i % 2 == 0)
    except Exception as e:                                                 # pragma: no cover
        errs.append(repr(e))


thr = [threading.Thread(target=many, args=(s,)) for s in ALL]
[t.start() for t in thr]
[t.join() for t in thr]
check("TC-BEAT-0003 eleven loops at once: no error, no lock, every pass kept",
      not errs and len(SW._beats) == len(ALL) and all(b.good == 10_000 for b in SW._beats.values()), errs)
src = Path(SW.__file__).read_text(encoding="utf-8")
body = src[src.index("def beat("):src.index("def all_priced(")]
check("TC-BEAT-0004 … and it takes no lock, opens no file and calls nothing outside",
      not re.search(r"\block\b|Lock|open\(|import |requests|write_audit", body), body)
rows = {"A": {"last_price": 5.0}, "B": {"last_price": 0}, "C": None}
check("TC-BEAT-0005 \"has prices\" means a price above zero for every contract asked for",
      SW.all_priced(rows, ["A"]) and not SW.all_priced(rows, ["A", "B"]) and not SW.all_priced(rows, ["C"])
      and not SW.all_priced(rows, ["missing"]) and not SW.all_priced(None, ["A"]))

# ── 2. days on which nothing is wrong ────────────────────────────────────
print("── 2. quiet days: zero alerts")
w = World(launched=ALL, held=CORE).fleet().go("16:30")
quiet("TC-BEAT-0010 a normal day 08:30 to 16:30, every strategy LIVE: slow entries at 09:16 and 09:18, quiet hours, "
      "exits, 15:30 to 15:45", w)
check("TC-BEAT-0011 … and no trade table is read while all is well", w.dba == 0, w.dba)
w = World(launched=ALL, mode="PAPER").fleet().go("16:30")
quiet("TC-BEAT-0012 the same day on PAPER", w)
w = World(launched=ALL, held=CORE, at="08:30").fleet()
for s in ("TSG_V1", "TSG_V2", "IC_V2"):                  # expiry day: closed by 15:28, the loops idle on
    w.loop(s).prices = ("09:18", "15:28")
w.go("16:30")
quiet("TC-BEAT-0013 expiry day: everything closed by 15:28, Velvet's loop ends at 15:29", w)
for tag, day in (("a holiday", HOLIDAY), ("a Saturday", SAT)):
    w = World(day=day, launched=ALL)
    w.loops = [Loop(w, s, 60) for s in SW.CONDORS + ("TSG_V1", "TSG_V2")]       # the day loops never start
    w.go("16:30")
    quiet(f"TC-BEAT-0014 {tag}: the day loops do not start, nobody is told", w)
w = World(at="11:00", launched=ALL, held=CORE).fleet(first={s: "11:02:21" for s in SW.CONDORS} | {"TMA_V2": "11:01:40"},
                                                     start="11:00:20").go("16:30")
quiet("TC-BEAT-0015 a restart at 11:00 with the slowest start-up seen (141 s to the first pass)", w)
w = World(launched=["VET_V1", "TSG_V1"], modes={"VET_V1": "OFF"})
w.loops = [Loop(w, "TSG_V1", 1)]
w.go("16:30")
quiet("TC-BEAT-0016 a strategy switched OFF whose loop does not run", w)
w = World(modes={"VET_V1": "OFF", "TSG_V1": "PAPER"}).fleet().go("12:00")
w.modes.update(VET_V1="LIVE", TSG_V1="LIVE")
w.go("13:00")
w.modes.update(VET_V1="PAPER", TSG_V1="OFF")
w.go("16:30")
quiet("TC-BEAT-0017 OFF to LIVE, PAPER to LIVE and back at noon", w)
w = World(day=FRI, launched=ALL, held=CORE).fleet().go("23:59")
for d in (SAT, "2026-12-20"):
    w.day, w.loops = d, [Loop(w, s, 60, "00:00") for s in SW.CONDORS + ("TSG_V1", "TSG_V2")]
    w.go("23:59", d)
w.new_day("2026-12-21").go("16:30")
quiet("TC-BEAT-0018 a VPS that never sleeps, Friday to Monday with a carried position", w)
w = World(launched=ALL, held=CORE).fleet().go("12:00").sleep("13:00").go("16:30")
quiet("TC-BEAT-0019 a laptop that sleeps from 12:00 to 13:00, network back 50 s after the lid opens", w)
w = World(held=CORE).fleet().go("23:00").sleep("09:20", WED)
w.loops = []
w.fleet("09:21:40").go("16:30")
quiet("TC-BEAT-0020 a laptop opened at 09:20 after the night: the day loops need 100 s to start", w)
w = World(held=CORE).fleet().go("12:00")
for i in range(16):                                      # macOS wakes for a minute every quarter of an hour
    w.sleep(f"{12 + (i + 1) // 4}:{(i + 1) % 4 * 15:02d}", network_after=3600)
    w.go(hm(w.t + 45))
w.go("16:30")
quiet("TC-BEAT-0021 sixteen short wake-ups without a network: nothing is judged in 45 seconds", w)
w = World(logged_in=False).fleet(start="09:42").go("09:40")
w.logged_in = True
w.go("16:30")
quiet("TC-BEAT-0022 no Kite login until 09:40 (the login watch speaks, not this one); loops up at 09:42", w)
w = World(held=CORE).fleet().go("11:00")
w.logged_in, w.blind["*"] = False, (w.t, w.t + 7200)
for l in w.loops:
    l.dead = True
w.go("16:30")
quiet("TC-BEAT-0023 the Kite login is lost at 11:00: its own alert covers it", w)
w = World().fleet()
w.go("12:00")
w.t -= 3600
w.next_look -= 3600
for l in w.loops:
    l.next -= 3600
w.go("16:30")
quiet("TC-BEAT-0024 the computer's clock is set back by an hour", w)
for sid, secs in (("IC_V2", 150), ("TSG_V1", 150), ("TMA_V2", 150), ("VET_V1", 120)):
    w = World(held=CORE).fleet()
    w.blind[sid] = (ts(TUE, "11:00"), ts(TUE, "11:00") + secs)
    w.go("16:30")
    quiet(f"TC-BEAT-0025 a feed hiccup of {secs} s for {sid}: not an outage", w)

for at, held in (("14:56", []), ("15:05", []), ("15:31", ["TMA_V2"])):       # not started after 15:00 (day_cycle.py)
    w = World(at=at, held=held).fleet(start=at)
    w.loops = [l for l in w.loops if l.sid not in ("TMA_V1", "TMA_V2", "VET_V1")]
    w.go("16:30")
    quiet(f"TC-BEAT-0026 a restart at {at}: Timberwolf and Velvet start again tomorrow, by design", w)
w = World(launched=["ORB_V1", "TSG_V1"], modes={"ORB_V1": "OFF"})
w.loops = [Loop(w, "TSG_V1", 1)]
w.go("12:00:25")                                         # the watcher looks at 12:00:30, the loop passes at 12:00:33
w.modes["ORB_V1"] = "LIVE"
w.loops.append(Loop(w, "ORB_V1", 2, "12:00:33", end="13:30", prices=("09:15", "13:30")))
w.go("16:30")
quiet("TC-BEAT-0027 Outrider's loop rests while it is OFF; switched to LIVE at noon it gets its start-up time", w)

# ── 3. a loop that stops ─────────────────────────────────────────────────
print("── 3. a loop that stops")


def dead(sid, at="10:42", **kw):
    w = World(**kw).fleet().go(at)
    w.loop(sid).dead = True
    return w.go("15:50")


def texts():
    return [b[3] for b in BELL]


w = dead("VET_V1")
check("TC-BEAT-0030 Velvet stops at 10:42, nothing open: one alert, bell and phone",
      texts() == ["Velvet has not checked the market since 10:41. No live position is open. Restart the app."]
      and len(PHONE) == 1 and texts()[0] in PHONE[0] and BELL[0][:3] == ("error", "live", "VET_V1"), (BELL, PHONE))
at = next(t for t, l in w.shown if l)
check("TC-BEAT-0031 … about four minutes later, not before its longest healthy pass", "10:45:00" <= at <= "10:46:30", w.shown)
check("TC-BEAT-0032 … and the Dashboard line says so until the close",
      w.shown[-2][1] == "Velvet has not checked the market since 10:41." and w.shown[-1][1] is None, w.shown)
dead("TSG_V1", held=["TSG_V1"])
check("TC-BEAT-0033 Tigris stops with a LIVE position: the user is sent to Kite",
      texts() == ["Tigris has not checked the market since 10:41. It has a live position open that the app is not "
                  "watching. Check Kite, then restart the app."] and len(PHONE) == 1, BELL)
dead("IC_V2", held=["IC_V2"], stops=["IC_V2"])
check("TC-BEAT-0034 Icarus with its stops at the broker: the alert says that they still stand",
      texts() == ["Icarus has not checked the market since 10:41. Its stop-loss orders at the broker still stand, but the "
                  "app is not watching its live position. Restart the app."], BELL)
w = World().fleet().go("10:42")
w.unknown.add("TMA_V2")
w.loop("TMA_V2").dead = True
w.go("15:50")
check("TC-BEAT-0035 the trade tables cannot be read: it says that it could not tell",
      len(BELL) == 1 and "The app could not tell whether it holds a live position. Check Kite" in texts()[0], BELL)
w = World(launched=["TMA_V2", "TSG_V1"])
w.loops = [Loop(w, "TSG_V1", 1)]
w.go("15:50")
check("TC-BEAT-0036 Timberwolf never started today: said once, at about 09:22",
      texts() == ["Timberwolf has not started checking the market today. No live position is open. Restart the app."]
      and "09:21:30" <= w.shown[0][0] <= "09:23:00", (BELL, w.shown))
w = World(launched=["TMA_V2", "TSG_V1"]).go("08:41")
w.loops = [Loop(w, "TSG_V1", 1)]
SW.told_label("tma2_selection_loop (crashed after launch)")
w.go("15:50")
check("TC-BEAT-0037 its own start-up alert already reached the phone: the bell gets the line, the phone nothing",
      len(BELL) == 1 and not PHONE and SW._beats["TMA_V2"].told and "TMA_V1" not in SW._beats, (BELL, PHONE))
for reached, phone in ((True, 0), (False, 1)):           # its own alert, through the real fan-out
    w = World(launched=["TMA_V2", "TSG_V1"]).go("08:41")
    w.loops = [Loop(w, "TSG_V1", 1)]
    mine, TA._fanout = TA._fanout, _fanout
    TA._iter_active_channels = lambda *a, **k: iter([("token", "chat", {})])
    TA.send_telegram_message = lambda *a, **k: reached
    TA.notify_system_alert({"message": "TMA2 loop DIED", "severity": "error"})
    SW.told("TMA_V2")
    TA._fanout = mine
    w.go("15:50")
    check(f"TC-BEAT-0049 the loop's own alert {'reached' if reached else 'did not reach'} the phone: ours goes to the bell"
          f"{'' if reached else ' and to the phone'}", len(BELL) == 1 and len(PHONE) == phone, (BELL, PHONE))
w = World(mode="PAPER", launched=["TMA_V2", "TSG_V1"]).go("08:41")
w.loops = [Loop(w, "TSG_V1", 1)]
mine, TA._fanout = TA._fanout, _fanout
TA.send_telegram_message = lambda *a, **k: True
TA.notify_system_alert({"message": "something else, sent earlier", "severity": "error"})
TA.notify_critical({"message": "TMA2 loop DIED", "severity": "error", "mode": "PAPER", "strategy_id": "TMA_V2"})
SW.told("TMA_V2")
TA._fanout = mine
BELL.clear()
w.go("12:00")
w.modes["TMA_V2"] = "LIVE"
w.go("15:50")
check("TC-BEAT-0066 its own alert was a PAPER one (bell only) and it is LIVE since noon: the phone is told, an older message does "
      "not count", len(PHONE) == 1 and "Timberwolf" in str(PHONE[0]), (BELL, PHONE))
SW._beats.clear()
for label, want in (("launch TSG_V1", {"TSG_V1"}), ("tsg_v2_runtime (task exited)", {"TSG_V2"}),
                    ("ic_runtime (task exited)", set(SW.CONDORS)), ("tma_selection_loop (task exited)", {"TMA_V1"}),
                    ("vet_selection_loop", {"VET_V1"}), ("launch EMC_V1", {"EMC_V1"}), ("scheduler", set())):
    SW._beats.clear()
    SW.told_label(label)
    check(f"TC-BEAT-0038 the start-up label \"{label}\" is understood", set(SW._beats) == want, set(SW._beats))
dead("VET_V1", mode="PAPER")
check("TC-BEAT-0039 PAPER only: a line in the bell, nothing on the phone",
      texts() == ["Velvet (paper) has not checked the market since 10:41. Restart the app."] and not PHONE
      and BELL[0][:2] == ("warning", "paper"), (BELL, PHONE))
dead("TSG_V1", modes={"TSG_V1": "OFF"}, held=["TSG_V1"])
check("TC-BEAT-0040 switched OFF with a LIVE position still open: told like LIVE", len(BELL) == 1 and len(PHONE) == 1, BELL)
dead("TSG_V1", modes={"TSG_V1": "PAPER"}, held=["TSG_V1"])
check("TC-BEAT-0041 switched to PAPER with a LIVE position still open: told like LIVE",
      len(PHONE) == 1 and "live position open" in texts()[0], BELL)
w = World(mode="PAPER").fleet().go("10:42")
w.loop("VET_V1").dead = True
w.go("11:00")
w.modes["VET_V1"] = "LIVE"
w.go("15:50")
check("TC-BEAT-0042 told as PAPER, then switched to LIVE while it is still stopped: the phone is told once",
      len(BELL) == 2 and len(PHONE) == 1, (BELL, PHONE))
w = World().fleet().go("10:42")
w.loop("VET_V1").dead = True
w.go("11:00")
w.modes["VET_V1"] = "OFF"
w.go("15:50")
check("TC-BEAT-0047 switched OFF while it is stopped and nothing is open: the line goes away, no second message",
      len(BELL) == 1 and w.shown[-1][1] is None and w.shown[-1][0] < "11:01:00", (BELL, w.shown))
w = World(at="15:05", held=["VET_V1"], launched=["VET_V1", "TMA_V2"]).go("15:50")
check("TC-BEAT-0048 a restart at 15:05 with a LIVE Velvet position: nobody watches it until the next morning, so it is told",
      texts() == ["Velvet does not start after 15:00. It has a live position open that the app is not watching. Check Kite."]
      and len(PHONE) == 1, BELL)
w = World(held=["TSG_V1"], stops=["IC_V2"]).fleet().go("10:42")
for s in ("TSG_V1", "TSG_V2", "VET_V1", "IC_V2", "IC_V4", "TMA_V2"):
    w.loop(s).dead = True
w.go("15:50")
check("TC-BEAT-0043 everything stops at once: at most two messages, each strategy in one of them",
      len(PHONE) <= 2 and all(sum(n in t for t in re.findall(r"[^\n]*checked[^\n]*", "\n".join(PHONE))) == 1
                              for n in ("Tigris 2", "Velvet", "Icarus", "Icefield", "Timberwolf")), PHONE)
w = World().fleet().go("10:42")
v = w.loop("VET_V1")
v.next += 9 * 60
w.go("15:50")
check("TC-BEAT-0044 the loop comes back: one alert and one note, both on the bell and the phone",
      len(BELL) == 2 and len(PHONE) == 2 and texts()[1] ==
      "Velvet is checking the market again (10:51). It had stopped at 10:41." and BELL[1][0] == "info", (BELL, PHONE))
check("TC-BEAT-0045 … and the Dashboard line is gone", w.shown[-1][1] is None and len(w.shown) == 2, w.shown)
w = World(mode="PAPER").fleet().go("10:42")
w.loop("VET_V1").next += 9 * 60
w.go("15:50")
check("TC-BEAT-0046 the same on PAPER stays in the app", len(BELL) == 2 and not PHONE, (BELL, PHONE))

# ── 4. a loop that runs without prices ───────────────────────────────────
print("── 4. a loop that runs without prices")


def blind(sid, frm="10:42", to="15:45", **kw):
    w = World(**kw).fleet()
    w.blind[sid] = (ts(TUE, frm), ts(TUE, to))
    return w.go("15:50")


w = blind("TSG_V1", held=["TSG_V1"])
check("TC-BEAT-0050 Tigris without prices for three minutes, LIVE position open",
      texts() == ["Tigris cannot see prices since 10:42. Its stop loss cannot act until they are back. Check Kite."]
      and len(PHONE) == 1 and "10:45:00" <= w.shown[0][0] <= "10:45:59", (BELL, w.shown))
blind("IC_V2", held=["IC_V2"], stops=["IC_V2"])
check("TC-BEAT-0051 Icarus without prices, its stops at the broker",
      texts() == ["Icarus cannot see prices since 10:42. Its stop-loss orders at the broker still stand; its other exits "
                  "wait for prices."], BELL)
blind("TSG_V1", mode="PAPER")
check("TC-BEAT-0052 the same on PAPER: bell only",
      texts() == ["Tigris (paper) cannot see prices since 10:42. Its stop loss cannot act until they are back."]
      and not PHONE, BELL)
w = blind("*", held=["TSG_V1", "IC_V4"], stops=["IC_V4"], launched=["IC_V2", "IC_V4", "TSG_V1", "TSG_V2"])
check("TC-BEAT-0053 the broker's price service is down for four strategies: one message that names them",
      len(BELL) == 1 and len(PHONE) == 1 and texts()[0].startswith(
          "Icarus, Icefield, Tigris and Tigris 2 cannot see prices since 10:42. The stop loss of Tigris cannot act until "
          "they are back. The stop-loss orders of Icefield at the broker still stand"), BELL)
w = blind("TMA_V2", held=["TMA_V2"])
check("TC-BEAT-0054 Timberwolf has its own alarm for this once it saw prices today: no second alert, only the line",
      not BELL and not PHONE and w.shown[0][1] == "Timberwolf cannot see prices since 10:42.", (BELL, w.shown))
w = blind("TMA_V2", frm="09:15")
check("TC-BEAT-0055 … but when its price socket never came up its own alarm is not armed: told at about 09:21",
      texts() == ["Timberwolf cannot see prices since 09:16. No live position is open."]
      and "09:21:00" <= w.shown[0][0] <= "09:22:00", (BELL, w.shown))
w = blind("VET_V1")
check("TC-BEAT-0056 Velvet always has its own alarm: only the line", not BELL and not PHONE and w.shown[0][1], (BELL, w.shown))
w = blind("TSG_V1", to="10:52", held=["TSG_V1"])
check("TC-BEAT-0057 prices come back: one note",
      len(BELL) == 2 and len(PHONE) == 2 and texts()[1] ==
      "Tigris can see prices again (10:52). They were missing since 10:42.", BELL)
w = World(held=["TSG_V1"]).fleet()
w.blind["TSG_V1"] = (ts(TUE, "10:42"), ts(TUE, "15:45"))
w.go("10:50")
w.loop("TSG_V1").prices = None                            # the position is closed: it asks for no more prices
w.go("15:50")
check("TC-BEAT-0058 the position is closed during the outage: no note about prices nobody needs",
      len(BELL) == 1 and w.shown[-1][1] is None, (BELL, w.shown))


class Flap(World):
    """4 minutes without prices, 2 with, all day."""

    def price(self, loop):
        p = super().price(loop)
        return p if p is None else (p and (self.t - ts(TUE, "10:00")) % 360 >= 240)


w = Flap(held=["TSG_V1"], launched=["TSG_V1"]).fleet().go("15:50")
check("TC-BEAT-0059 a feed that flaps all day: two alerts and one note, not a storm",
      len(PHONE) <= 3 and len(BELL) <= 3 and BELL[-1][0] == "error", BELL)
w = Flap(held=["TSG_V1"], launched=["TSG_V1"]).fleet().go("13:00")
w.__class__ = World
w.go("15:50")
check("TC-BEAT-0060 … and one last note once it has been steady for ten minutes",
      len(BELL) == 4 and BELL[-1][0] == "info", BELL)

# ── 5. what it says, to whom ─────────────────────────────────────────────
print("── 5. wording")
seen = []
for sid in ALL:
    for kind in ("loop", "never", "prices"):
        for live in (True, False):
            for held, stops in ((True, True), (True, False), (False, False), (None, False)):
                SW._open_live, SW._stops_stand = (lambda s: held), (lambda s: stops)
                seen.append(SW._headline(kind, [sid], w.t, live) + " " + SW._details(kind, [sid], live))
                seen.append(SW._back(kind, [sid, "TSG_V1"], w.t, live, w.t))
                seen.append(SW._headline(kind, [sid, "TSG_V1"], w.t, live) + " " + SW._details(kind, [sid, "TSG_V1"], live))
bad = [t for t in seen if re.search(r"[A-Z]+\d*_V\d|GTT|LTP|EMA|\bIV\b|₹|thread|loop|scheduler|exception|None", t)]
check("TC-BEAT-0061 every sentence is plain English with codenames only, the same for every user", not bad, bad[:3])
SW._open_live, SW._stops_stand = (lambda s: True), (lambda s: False)
wrong = [t for t in (SW._details(k, s, True) for k in ("loop", "never", "prices", "late") for sid in ALL
                     for s in ([sid], [sid, "TSG_V1"])) if "still stand" in t or "Check Kite" not in t]
check("TC-BEAT-0062 \"stop-loss orders at the broker still stand\" is never said without the check",
      not wrong, wrong[:3])
IE._alert_entitled = lambda sid, sev: False              # a licence without this strategy
World(mode="PAPER").fleet()
SW._alert("Velvet (paper) has not checked the market since 10:42.", False, "VET_V1")
check("TC-BEAT-0063 a strategy that is not on the licence: no line in the bell", not BELL and not PHONE, BELL)
IE._alert_entitled = lambda sid, sev: True

# ── 6. the watcher itself ────────────────────────────────────────────────
print("── 6. the watcher itself")
real, TA._fanout = TA._fanout, lambda *a, **k: 1 / 0
w = dead("VET_V1")
TA._fanout = real
check("TC-BEAT-0064 Telegram fails: the bell still has the alert, once, and the watcher goes on",
      len(BELL) == 1 and w.shown[-1][1] is None and len(w.shown) == 2, (BELL, w.shown))
starts = []
real_thread, SW.threading.Thread = SW.threading.Thread, lambda **k: starts.append(k) or type("T", (), {"start": lambda s: None})()
SW._started = False
SW.start_still_working()
SW.start_still_working()
SW.threading.Thread = real_thread
check("TC-BEAT-0065 one daemon thread, started once", len(starts) == 1 and starts[0]["daemon"] is True, starts)

print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
