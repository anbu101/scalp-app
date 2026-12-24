# backend/app/jobs/test_calendar_watch.py
#
# ── MARKET_CLOCK_20261224 ── (DEF-244) TC-CLOCK-0011…0017, 0029: the app's own reminder that the NSE holiday list has run out.
# Run through the job that carries it (broker_session_watch_job, every 2 min on a trading day), on a fake clock.
# Telegram and the bell are recorders; the state folder is a temp folder.
#
#   cd backend && PYTHONPATH=$PWD python3 app/jobs/test_calendar_watch.py

import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import app.api.telegram_api as TG
import app.event_bus.inapp_events as IE
import app.jobs.broker_session_watch as BW
import app.jobs.calendar_watch as CW
import app.utils.market_hours as MH

IST = timezone(timedelta(hours=5, minutes=30))
TMP = Path(tempfile.mkdtemp(prefix="calendar_watch_"))
FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


BELL, TELE = [], []
IE.record_alert = lambda code, msg, severity="warning", **k: BELL.append((code, severity, msg))
TG.notify_system_alert = lambda d: TELE.append(d)
MH._TDG_FILE = TMP / "nse_holidays.json"
CW._state_file = lambda: TMP / "calendar_watch.json"
ADMIN = [True]
LICENCE = CW.is_admin                                # the real one, for TC-CLOCK-0029
CW.is_admin = lambda: ADMIN[0]
BUILT_IN = MH.NSE_HOLIDAYS_DEFAULT


def listed(*years):
    MH.NSE_HOLIDAYS_DEFAULT = frozenset(f"{y}-01-26" for y in years)


class Clock(datetime):
    at = None

    @classmethod
    def now(cls, tz=None):
        return cls.at


MH._now_ist = lambda: Clock.at        # the job's own "is this a trading day" too: else the suite fails on a weekend


def run(d, hm=(9, 0), restart=False):
    """One tick of the job that carries the reminder. -> how many reminders came out."""
    if restart:
        CW._CHECKED[0] = None
    n = len(BELL)
    Clock.at = datetime(d.year, d.month, d.day, *hm, tzinfo=IST)
    BW.datetime = Clock
    BW.broker_session_watch_job(FakeKite())
    BW.datetime = datetime
    return len([b for b in BELL[n:] if b[0] == "MARKET_CALENDAR"])


class FakeKite:                                      # logged in: the login alarm itself stays quiet
    def get_kite(self):
        return self

    def is_trade_ready(self):
        return True


def fresh():
    BELL.clear()
    TELE.clear()
    BW._STATE.clear()
    CW._CHECKED[0] = None
    CW._state_file().unlink(missing_ok=True)


# ── next year ────────────────────────────────────────────────────────────────
listed(2027)
fresh()
quiet = [run(date(2027, 11, 30)), run(date(2027, 12, 9))]
first = run(date(2027, 12, 10))
text = BELL[-1][2] if BELL else ""
check("TC-CLOCK-0011 next year's holidays missing: silent until 9 December; on 10 December one warning, in the bell and on "
      "Telegram (personal alerts), that says what is missing, what goes wrong and what to do",
      quiet == [0, 0] and first == 1 and len(TELE) == 1 and TELE[0]["message"] == text and TELE[0].get("personal") is True
      and BELL[-1][1] == "warning" and all(w in text for w in ("2028", "weekly expiry", "nse_holidays.json", "2028-01-26",
                                                              "Update the app")), (quiet, first, BELL, TELE))

same_day = run(date(2027, 12, 10), (9, 2)) + run(date(2027, 12, 10), (14, 0), restart=True)
week = [run(d, restart=True) for d in (date(2027, 12, 13), date(2027, 12, 14), date(2027, 12, 15), date(2027, 12, 16))]
next_week = run(date(2027, 12, 17), restart=True)
check("TC-CLOCK-0012 it comes at most once a week, also when the app restarts: nothing more on the 10th or until the 16th, "
      "again on the 17th", same_day == 0 and week == [0, 0, 0, 0] and next_week == 1, (same_day, week, next_week))

# ── this year ────────────────────────────────────────────────────────────────
jan = [run(d, restart=True) for d in (date(2028, 1, 3), date(2028, 1, 3), date(2028, 1, 4))]
july = run(date(2028, 7, 5), restart=True)
check("TC-CLOCK-0013 no holiday at all for the current year: once a day, in any month, and the words say the app is wrong now",
      jan == [1, 0, 1] and july == 1 and "2028" in BELL[-1][2] and "once a day" in BELL[-1][2], (jan, july, BELL[-1:]))

# ── nothing to say ───────────────────────────────────────────────────────────
fresh()
listed(2027, 2028)
there = run(date(2027, 12, 20))
listed(2027)
MH._TDG_FILE.write_text(json.dumps({"holidays": ["2028-01-26", "2028-3-1"]}), encoding="utf-8")
from_file = run(date(2027, 12, 20), restart=True)
MH._TDG_FILE.unlink()
wrote = CW._state_file().exists()
MH.NSE_HOLIDAYS_DEFAULT = BUILT_IN
now_ = run(date(2026, 12, 24), restart=True)
check("TC-CLOCK-0014 silent when next year's dates are there, built in or added in nse_holidays.json; and silent today, "
      "24 December 2026, with the list the app ships", there == 0 and from_file == 0 and not wrote and now_ == 0,
      (there, from_file, wrote, now_))

# ── admin machines only ──────────────────────────────────────────────────────
fresh()
listed(2027)
ADMIN[0] = False
other = run(date(2027, 12, 20)) + run(date(2028, 1, 3))
wrote = CW._state_file().exists()
BELL.clear()
late = run(date(2028, 1, 4))
ADMIN[0] = True
late_admin = run(date(2028, 1, 4), (9, 2))
check("TC-CLOCK-0015 a machine without the admin licence gets nothing and writes nothing; a licence that loads a few minutes "
      "after the start still gets that day's alert",
      other == 0 and not wrote and late == 0 and late_admin == 1, (other, wrote, late, late_admin))

# ── who is an admin: the licence itself ──────────────────────────────────────
from app.license import license_state as LS          # noqa: E402

keep, CW.is_admin = (LS.LICENSE_STATUS, LS.ENTITLEMENTS, LS.ui_level), LICENCE
told = {}
for status, level in (("VALID", "admin"), ("GRACE", "admin"), ("VALID", "standard"), ("VALID", None), ("EXPIRED", "admin"),
                      ("REVOKED", "admin"), ("UNACTIVATED", None)):
    LS.LICENSE_STATUS, LS.ENTITLEMENTS = LS.LicenseStatus[status], ({"ui_level": level} if level else {})
    fresh()
    told[f"{status} {level}"] = run(date(2027, 12, 20))


def unreadable():
    raise RuntimeError("licence state broke")


LS.LICENSE_STATUS, LS.ENTITLEMENTS, LS.ui_level = LS.LicenseStatus.VALID, {"ui_level": "admin"}, unreadable
fresh()
told["unreadable"] = run(date(2027, 12, 20))
(LS.LICENSE_STATUS, LS.ENTITLEMENTS, LS.ui_level), CW.is_admin = keep, (lambda: ADMIN[0])
check("TC-CLOCK-0029 the licence decides who is told: a valid admin licence, also in its grace days; not a standard one, an "
      "expired or revoked admin one, a machine without a licence, or a licence that cannot be read",
      told == {"VALID admin": 1, "GRACE admin": 1, "VALID standard": 0, "VALID None": 0, "EXPIRED admin": 0,
               "REVOKED admin": 0, "UNACTIVATED None": 0, "unreadable": 0}, told)

# ── a broken memory ──────────────────────────────────────────────────────────
fresh()
CW._state_file().write_text("{half", encoding="utf-8")
broken = [run(date(2027, 12, 20)), run(date(2027, 12, 20), (9, 2)), run(date(2027, 12, 21), restart=True)]
CW._state_file().write_text(json.dumps({"kind": "next_year", "year": 2028, "day": "2099-01-01"}), encoding="utf-8")
future = run(date(2027, 12, 22), restart=True)
real, CW._state_file = CW._state_file, lambda: TMP / "nse_dir" / "x" / "calendar_watch.json"
(TMP / "nse_dir").write_text("a file where the folder should be")
no_disk = [run(date(2027, 12, 23), restart=True), run(date(2027, 12, 23), (9, 2)), run(date(2027, 12, 23), (9, 4))]
CW._state_file = real
check("TC-CLOCK-0016 a damaged memory file, or one with a date in the future, is replaced and the reminder still comes; if "
      "the file cannot be written it comes once, not every 2 minutes",
      broken == [1, 0, 0] and future == 1 and no_disk == [1, 0, 0], (broken, future, no_disk))

# ── it never disturbs the login alarm ────────────────────────────────────────
fresh()


def boom(*a, **k):
    raise RuntimeError("calendar broke")


keep, MH.holiday_dates = MH.holiday_dates, boom
ok_ = run(date(2027, 12, 20)) == 0 and BW._STATE.get("was_ready") is True
MH.holiday_dates = keep
MH.NSE_HOLIDAYS_DEFAULT = frozenset({"2027-12-20"})
fresh()
closed = [run(date(2027, 12, 18)), run(date(2027, 12, 20)), run(date(2027, 12, 21))]
MH.NSE_HOLIDAYS_DEFAULT = BUILT_IN
check("TC-CLOCK-0017 a calendar that breaks never stops the Kite login alarm that carries the reminder; nothing runs on a "
      "Saturday or a holiday, and the reminder then comes on the next trading day", ok_ and closed == [0, 0, 1],
      (ok_, closed, BW._STATE))

print(f"\n{'ALL PASS' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
