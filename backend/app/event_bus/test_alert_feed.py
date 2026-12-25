# backend/app/event_bus/test_alert_feed.py
#
# ── UI_SAY_IT_20261225 ── (TD-356) the feed behind the bell: after a reload the page gets today's alerts again, marked as
# "earlier" so that nothing pops up a second time, and it is told when the app was started. The trading code that raises an
# alert must not notice any of it: no waiting, no file, no exception.
#   python3 scripts/run_suites.py backend/app/event_bus/test_alert_feed.py        TC-UIAL-0001 … 0011
import asyncio
import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.api import app_settings_api as API                  # noqa: E402
from app.event_bus import alert_words as AW                  # noqa: E402
from app.event_bus import inapp_events as IE                 # noqa: E402
from app.license import license_state as LIC                 # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        FAILS.append(name)


IST = timezone(timedelta(hours=5, minutes=30))
_time = time.time
CLOCK = [0.0]
IE.time = type("T", (), {"time": staticmethod(lambda: CLOCK[0])})      # the feed reads the time only through this


def at(text):
    CLOCK[0] = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp()


def fresh(started):
    IE._events.clear()
    IE._next_id = 1
    IE._last_alert_ts.clear()
    at(started)
    IE.STARTED_AT = CLOCK[0]


def admin(on=True):
    LIC.LICENSE_STATUS = LIC.LicenseStatus.VALID
    LIC.ENTITLEMENTS = {"ui_level": "admin" if on else "standard", "strategies": ["*"]}


ask = lambda after=-1: json.loads(json.dumps(asyncio.run(API.get_events(after))))      # the route itself, and its answer must be JSON
ids = lambda rows: [r["id"] for r in rows]
admin()

print("── the first question of a page")
fresh("2026-11-17 08:50")
at("2026-11-17 09:41")
IE.record_alert("DEAD_ENTRY", "VET_V1: entry order REJECTED, no position opened", severity="error", strategy_id="VET_V1")
IE.record_event("ENTER", strategy_id="VET_V1", symbol="NIFTY26N1724500PE", mode="paper", entry_price=100.0)
at("2026-11-17 09:50")
IE.record_alert("RELAY_UP", "Order relay back online.", severity="info")
at("2026-11-17 10:00")
a = ask()
check("TC-UIAL-0001 a page that opens at 10:00 gets the alert of 09:41 again, as an earlier one: nothing is new, so nothing pops up",
      a["events"] == [] and ids(a["earlier"]) == [1, 3] and a["latest_id"] == 3, a)
check("TC-UIAL-0002 entries and exits are not in that list, they have their own places",
      all(e["event_type"] == "ALERT" for e in a["earlier"]), a["earlier"])
at("2026-11-17 10:01")
IE.record_alert("RELAY_DOWN", "All order relays are DOWN", severity="error")
b = ask(a["latest_id"])
check("TC-UIAL-0003 the next question brings only what is new, once", ids(b["events"]) == [4] and b["earlier"] == []
      and ask(b["latest_id"])["events"] == [], b)

fresh("2026-11-16 08:00")
at("2026-11-16 23:59")
IE.record_alert("RELAY_DOWN", "yesterday", severity="error")
at("2026-11-17 00:01")
IE.record_alert("RELAY_UP", "today", severity="info")
at("2026-11-17 05:00")                                       # still 16 November in London
check("TC-UIAL-0004 today is India's day: an alert of 23:59 is gone after midnight, one of 00:01 stays", ids(ask()["earlier"]) == [2], ask())

print("── a long day, a page that was asleep")
fresh("2026-11-17 08:50")
at("2026-11-17 09:20")
IE.record_alert("DEAD_ENTRY", "the alert of the morning", severity="error")
for _ in range(300):
    IE.record_event("EXIT", strategy_id="BB_V1", symbol="X", mode="paper", pnl=1.0)
at("2026-11-17 14:00")
check("TC-UIAL-0005 the alert of the morning is still there after 300 entries and exits (the feed kept 50)",
      ids(ask()["earlier"]) == [1], ask()["earlier"])
c = ask(0)
check("TC-UIAL-0006 a page that slept through it gets the last 50 as new, and the older alerts for the bell only",
      len(c["events"]) == 50 and ids(c["earlier"]) == [1] and c["latest_id"] == 301, (len(c["events"]), c["earlier"], c["latest_id"]))
for _ in range(600):
    IE.record_event("EXIT", strategy_id="BB_V1", symbol="X", mode="paper", pnl=1.0)
check("TC-UIAL-0007 the feed stays small however long the day is", len(IE._events) == IE._MAX_EVENTS <= 500, len(IE._events))
check("TC-UIAL-0008 and it says so when alerts of today were dropped", ask()["note"].startswith("Earlier alerts are in Telegram"), ask()["note"])

print("── when the app was started")
fresh("2026-11-17 12:04")
at("2026-11-17 12:30")
check("TC-UIAL-0009 the app was started today: the list says when, and where the earlier alerts are",
      ask()["note"] == "The app was started at 12:04. Earlier alerts are in Telegram and the log.", ask()["note"])
admin(False)
check("TC-UIAL-0009 a standard licence is told that they are not kept",
      ask()["note"] == "The app was started at 12:04. Earlier alerts are not kept.", ask()["note"])
admin()
at("2026-11-18 09:00")
check("TC-UIAL-0009 it runs since yesterday: today's list is complete, no note", ask()["note"] == "", ask()["note"])
import importlib                                             # noqa: E402
old = ask()["start_id"]
_kept = IE.time
IE.time = time
time.sleep(0.01)
again = importlib.reload(IE)
check("TC-UIAL-0010 every start of the app has its own mark, so a page notices that the numbers began again",
      bool(old) and again.START_ID != old, (old, again.START_ID))
IE.time = _kept

print("── the trading code notices nothing")
fresh("2026-11-17 08:50")
at("2026-11-17 09:41")
IE.record_alert("DEAD_ENTRY", "first", severity="error", strategy_id="VET_V1")
inside, go = threading.Event(), threading.Event()
_answer = AW.answer


def slow(feed, admin):
    inside.set()
    go.wait(5)
    return _answer(feed, admin)


AW.answer = slow
got = []
t = threading.Thread(target=lambda: got.append(ask()))
t.start()
inside.wait(5)
t0 = _time()
IE.record_alert("DEAD_ENTRY", "raised while a page is reading", severity="error", strategy_id="VET_V1")
took = _time() - t0
go.set()
t.join(5)
AW.answer = _answer
check("TC-UIAL-0011 an alert raised while a page is being answered does not wait for it", took < 2 and len(IE._events) == 2, took)          # the page is held for 5 s


print(f"\n{len(FAILS)} failed" if FAILS else "\nALL PASSED")
sys.exit(1 if FAILS else 0)
