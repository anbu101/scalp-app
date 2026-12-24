# backend/app/utils/test_market_clock.py
#
# ── MARKET_CLOCK_20261224 ── (DEF-244, DEF-251) the holiday list and the hours that follow the 15:45 close.
# TC-CLOCK-0001…0010, 0027, 0028: the 2027 holidays, the weekly expiry they move, past days untouched, the
# ~/.scalp-app/state/nse_holidays.json file, the liveness ping, and the yearly check on the REAL date.
# TC-CLOCK-0018…0021: the "options market is open" windows of the backend, and the copies of the closing time that the
# Fleet Monitor, the licence server, the pages and the docs keep for themselves.
# The reminder in the app is tested in app/jobs/test_calendar_watch.py.
#
#   cd backend && PYTHONPATH=$PWD python3 app/utils/test_market_clock.py

import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import app.event_bus.audit_logger as AL
import app.utils.market_hours as MH
from app.backtest.engine.expiry_calendar import (
    expected_expiry_for_day as expiry, expected_stock_monthly_expiry_for_day as stock_expiry, is_expiry_day)
from app.engine.dte_live import live_dte
from app.jobs import liveness_ping as LP

REPO = Path(__file__).resolve().parents[3]
IST = timezone(timedelta(hours=5, minutes=30))
TMP = Path(tempfile.mkdtemp(prefix="market_clock_"))
FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def days(a, b):
    while a <= b:
        yield a
        a += timedelta(days=1)


LOG = []
WRITE = AL.write_audit_log                        # the real one, for TC-CLOCK-0027
AL.write_audit_log = lambda m: LOG.append(str(m))
MH._TDG_FILE = TMP / "nse_holidays.json"          # never the real one

# ── the list ─────────────────────────────────────────────────────────────────
H2026 = {"2026-01-15", "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03", "2026-04-14", "2026-05-01",
         "2026-05-28", "2026-06-26", "2026-09-14", "2026-10-02", "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25"}
H2027 = {"2027-01-26", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14", "2027-04-15", "2027-04-19", "2027-05-17",
         "2027-06-16", "2027-10-29"}                # NSE/FAOP/78112, 22 Dec 2026
got = {y: {s for s in MH.NSE_HOLIDAYS_DEFAULT if s.startswith(str(y))} for y in (2026, 2027)}
check("TC-CLOCK-0001 the built-in list has the ten NSE holidays of 2027 and still all sixteen of 2026",
      got[2027] == H2027 and got[2026] == H2026,
      f"2027 {sorted(got[2027] ^ H2027)} 2026 {sorted(got[2026] ^ H2026)}")

# ── the weekly expiry follows ────────────────────────────────────────────────
jan = [date(2027, 1, d) for d in (20, 21, 22, 25)]
check("TC-CLOCK-0002 Republic Day 2027 is a Tuesday: the expiry for 20, 21, 22 and 25 Jan is Monday 25 Jan (3, 2, 1 and 0 "
      "sessions away), 25 Jan is the expiry day, and 26 Jan already belongs to 2 Feb",
      [expiry(d) for d in jan] == [date(2027, 1, 25)] * 4 and [live_dte(d) for d in jan] == [3, 2, 1, 0]
      and is_expiry_day(date(2027, 1, 25)) and not is_expiry_day(date(2027, 1, 26))
      and expiry(date(2027, 1, 26)) == date(2027, 2, 2),
      [(str(d), str(expiry(d)), live_dte(d)) for d in jan])


def by_hand(d):
    """The expiry worked out from the 2027 dates alone: each week's Tuesday, or the last session before it."""
    for tue in days(d, d + timedelta(days=14)):
        if tue.weekday() == 1:
            e = tue
            while e.weekday() > 4 or e.isoformat() in H2027:
                e -= timedelta(days=1)
            if e >= d:
                return e


wrong = [(str(d), str(expiry(d)), str(by_hand(d))) for d in days(date(2027, 1, 1), date(2027, 12, 31))
         if expiry(d) != by_hand(d) or not MH.is_trading_day(expiry(d)) or is_expiry_day(d) != (by_hand(d) == d)]
check("TC-CLOCK-0003 all 365 days of 2027: the expiry is that week's Tuesday, or the last session before it when the "
      "Tuesday is a holiday, and it is always a trading day", not wrong, wrong[:5])

# Every day of 2022–2026 as it was before the 2027 dates came in: day, expiry, expiry day or not, stock expiry, session or
# not, sessions to expiry. A past day that reads differently would change a saved backtest.
HISTORY = "ded2f77695cdb28cefdecb8c6739ce81e7cd834fcdf6ae30d59fe7862afee003"
rows = [f"{d} {expiry(d)} {int(is_expiry_day(d))} {stock_expiry(d)} {int(MH.is_trading_day(d))} {live_dte(d)}"
        for d in days(date(2022, 1, 1), date(2026, 12, 31))]
check("TC-CLOCK-0004 nothing moved in the past: for all 1,826 days of 2022 to 2026 the expiry, the sessions left and the "
      "trading day are what they were before",
      len(rows) == 1826 and hashlib.sha256("\n".join(rows).encode()).hexdigest() == HISTORY)


# ── the file that adds dates ─────────────────────────────────────────────────
def put(text):
    MH._TDG_FILE.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
    put.t = getattr(put, "t", 1_800_000_000) + 10
    os.utime(MH._TDG_FILE, (put.t, put.t))
    LOG.clear()


put({"holidays": ["2028-01-26", "2028-3-10", " 2028-05-01 ", None, "26/01/2028"]})
seen = [MH.is_nse_holiday(date(2028, 1, 26)), MH.is_nse_holiday(date(2028, 5, 1)), MH.is_nse_holiday(date(2027, 1, 26))]
said = [m for m in LOG if "nse_holidays.json" in m]
check("TC-CLOCK-0005 one badly written date in nse_holidays.json no longer drops the file: the good dates count, and the "
      "log names the skipped ones, once",
      seen == [True] * 3 and len(said) == 1 and all(x in said[0] for x in ("2028-3-10", "26/01/2028", "None"))
      and "2028-05-01" not in said[0], (seen, LOG))

bad = {}
for name, body in (("half a file", '{"holidays": ["2028-01-26"'), ("a bare list", ["2028-01-26"]), ("a number", {"holidays": 5})):
    put(body)
    bad[name] = (MH.is_nse_holiday(date(2027, 1, 26)), MH.is_nse_holiday(date(2028, 1, 26)), MH.is_nse_holiday(date(2027, 1, 27)),
                 len([m for m in LOG if "nse_holidays.json" in m]))
check("TC-CLOCK-0006 a file that cannot be read at all leaves the built-in list, never an error, and is logged once",
      all(v == (True, False, False, 1) for v in bad.values()), bad)

put({"holidays": ["2028-13-01"]})
first = MH.is_nse_holiday(date(2028, 1, 3))
put({"holidays": ["2028-01-03"]})
second = MH.is_nse_holiday(date(2028, 1, 3))
quiet = list(LOG)
MH._TDG_FILE.unlink()
check("TC-CLOCK-0007 a corrected file counts at the next look, with nothing to complain about; without a file only the "
      "built-in dates count",
      first is False and second is True and quiet == [] and not MH.is_nse_holiday(date(2028, 1, 3))
      and MH.is_nse_holiday(date(2027, 1, 26)), (first, second, quiet))

put({"holidays": ["2028-01-26", "2028-1-27"]})
note, AL._log_file, AL.write_audit_log = AL.write_audit_log, (lambda: TMP / "audit.log"), WRITE
with AL.audit_muted():                            # what a backtest or the evening replay does to its own thread
    seen = MH.is_nse_holiday(date(2028, 1, 26))
    AL.write_audit_log("a line of the backtest")
MH.is_nse_holiday(date(2028, 1, 26))
AL.write_audit_log = note
said = (TMP / "audit.log").read_text(encoding="utf-8").splitlines() if (TMP / "audit.log").exists() else []
check("TC-CLOCK-0027 the skipped date is logged also when a backtest, whose own lines are kept out of the log, is the first "
      "to read the changed file", seen is True and len(said) == 1 and "2028-1-27" in said[0], (seen, said))

put({"holidays": []})
MH._TDG_FILE.write_text('{"holidays": ["2028-01-26"]}', encoding="utf-8-sig")
os.utime(MH._TDG_FILE, (put.t + 5, put.t + 5))
seen = MH.is_nse_holiday(date(2028, 1, 26))
MH._TDG_FILE.unlink()
check("TC-CLOCK-0028 a file saved on Windows as \"UTF-8 with BOM\" counts like any other", seen is True and LOG == [], (seen, LOG))


# ── the ping to the licence server ───────────────────────────────────────────
class Jan20(date):
    @classmethod
    def today(cls):
        return cls(2027, 1, 20)


put({"holidays": ["2027-02-03", "2027-2-4", "2027-12-31"]})
LP.date = Jan20
sent = LP._upcoming_holidays()
LP.date = date
MH._TDG_FILE.unlink()
check("TC-CLOCK-0008 the liveness ping sends the holidays the app really uses for the next 90 days: the built-in ones and "
      "the ones added in nse_holidays.json",
      sent == ["2027-01-26", "2027-02-03", "2027-03-10", "2027-03-22", "2027-03-26", "2027-04-14", "2027-04-15", "2027-04-19"],
      sent)


# ── the yearly reminder to the developer: the REAL date ──────────────────────
def missing_years(today, listed):
    """The years whose NSE holidays must be in the built-in list by `today`, and are not."""
    want = [today.year] + ([today.year + 1] if (today.month, today.day) >= (12, 10) else [])
    return [y for y in want if not any(s.startswith(f"{y}-") for s in listed)]


today = datetime.now(IST).date()
gap = missing_years(today, MH.NSE_HOLIDAYS_DEFAULT)
check("TC-CLOCK-0009 the built-in list covers this year and, from 10 December, next year (REAL date: when this fails, add "
      "the new dates from the NSE circular to NSE_HOLIDAYS_DEFAULT in app/utils/market_hours.py)",
      gap == [], f"no holidays for {gap} on {today}")
check("TC-CLOCK-0010 that check stays quiet until 9 December, fails from 10 December when next year is missing, and passes "
      "again when it is there",
      missing_years(date(2027, 12, 9), H2027) == [] and missing_years(date(2027, 12, 10), H2027) == [2028]
      and missing_years(date(2028, 1, 3), H2027) == [2028]
      and missing_years(date(2027, 12, 10), H2027 | {"2028-01-26"}) == [])

# ── DEF-251: windows that mean "the options market is open" ──────────────────
from app.execution import instance_guard as IG        # noqa: E402
from app.jobs import broker_session_watch as BW       # noqa: E402
from app.monitor import support as SP                 # noqa: E402


def ts(h, m, d=22):                                   # Tue 22 Dec 2026; 26 is a Saturday
    return datetime(2026, 12, d, h, m, tzinfo=IST).timestamp()


def lost_at(minute):
    st = dict(BW._fresh_state("2026-12-22"), was_ready=True)
    return [s for s, _ in BW.evaluate(minute, logged_in=False, trade_ready=False, live_ids=["IC_V2"], open_summary="4 legs",
                                      state=st)]


close = MH.FNO_CLOSE.hour * 60 + MH.FNO_CLOSE.minute
check("TC-CLOCK-0018 a Kite session lost at 15:31 or 15:44 is a critical alert: options trade until 15:45; at 15:46 nothing",
      lost_at(15 * 60 + 31) == ["critical"] and lost_at(15 * 60 + 44) == ["critical"] and lost_at(15 * 60 + 46) == []
      and BW.WINDOW_END_MIN == close, (lost_at(15 * 60 + 31), BW.WINDOW_END_MIN))
check("TC-CLOCK-0019 the second-machine check keeps reading the order book until 5 min after the close (15:50), not at "
      "15:51, 08:59 or on a Saturday",
      [IG._in_session(ts(*x)) for x in ((9, 0), (15, 36), (15, 50), (15, 51), (8, 59), (15, 40, 26))]
      == [True, True, True, False, False, False])
SP_WORDS = ""
_sup, _legs = os.environ.get("SCALP_SUPERVISED"), SP._open_live_legs
os.environ["SCALP_SUPERVISED"] = "systemd"
_mh, SP._open_live_legs, SP._market_hours = SP._market_hours, (lambda: 0), (lambda now=None: True)
try:
    SP._update_guard({}, "update")
except ValueError as e:
    SP_WORDS = str(e)
SP._open_live_legs, SP._market_hours = _legs, _mh
os.environ.pop("SCALP_SUPERVISED") if _sup is None else os.environ.update(SCALP_SUPERVISED=_sup)
check("TC-CLOCK-0020 a remote update is refused until 15:50 (the 15:45 close and 5 min), and the refusal says so",
      [SP._market_hours(ts(*x)) for x in ((15, 36), (15, 49), (15, 50), (15, 40, 26))] == [True, True, False, False]
      and "09:00–15:50 IST" in SP_WORDS, SP_WORDS)


# ── the copies outside the backend ───────────────────────────────────────────
def src(rel):
    return (REPO / rel).read_text(encoding="utf-8")


def found(rel, pattern):
    m = re.search(pattern, src(rel))
    return tuple(int(x) for x in m.groups()) if m else None


hm, hm5 = divmod(close, 60), divmod(close + 5, 60)
copies = {"monitor_server/store.py": found("monitor_server/store.py", r"(?m)^NFO_CLOSE_MIN\s*=\s*(\d+) \* 60 \+ (\d+)") == hm,
          "license_server/liveness_watch.py": found("license_server/liveness_watch.py",
                                                    r"(?m)^WINDOW_END\s*=\s*\((\d+), (\d+)\)") == hm5}
for rel in ("monitor_server/pages.py", "frontend/src/pages/FleetSupport.jsx", "docs/TELEGRAM_COMMANDS.md", "docs/VPS_MODE.md"):
    said = re.findall(r"Mon–Fri 09:00–(\d\d):(\d\d) IST", src(rel))
    copies[rel] = bool(said) and all((int(a), int(b)) == hm5 for a, b in said)
check("TC-CLOCK-0021 the Fleet Monitor and the licence server cannot import the backend, so they keep their own closing time: "
      "it, and the hours the pages and docs name, follow market_hours.FNO_CLOSE", all(copies.values()), copies)

print(f"\n{'ALL PASS' if not FAILS else str(len(FAILS)) + ' FAILED'}")
sys.exit(1 if FAILS else 0)
