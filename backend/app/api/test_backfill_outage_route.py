# backend/app/api/test_backfill_outage_route.py
# ── BACKFILL_OUTAGE_20261227 ── (TD-381, DEF-333) TC-BNF-0047, TC-BNF-0048, TC-SNX-0032
# The time left that the BankNifty and Sensex cards show. After a restart a run
# passes over thousands of stored pieces in seconds; the time left is worked out
# from the pieces it really put to Dhan, and the time spent waiting for the
# internet is left out. Then one real run through the Sensex route, with a fake
# Dhan, to see the engine's count reach the status.
# Hermetic: HOME is a temp folder; no network, no token.
#
#   cd backend && python3 app/api/test_backfill_outage_route.py
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="backfill_outage_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.api.backtest_routes as R                      # noqa: E402
import app.backtest.dhan.banknifty_backfill as B         # noqa: E402
import app.backtest.dhan.sensex_backfill as S            # noqa: E402
from app.backtest.dhan.dhan_client import RollingSeries  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:400]}]")


def status_of(job, fn, ago, **prog):
    job.update(running=True, error=None, result=None, started_at=time.time() - ago,
               progress=dict({"phase": "options", "rows": 5, "chunk": "a..b", "series": "weekly"}, **prog))
    try:
        return fn()
    finally:
        job.update(running=False, progress=None, started_at=None)


CARDS = (("BankNifty", R._BNF_BF, R.banknifty_backfill_status), ("Sensex", R._SENSEX_BF, R.sensex_backfill_status))

print("The time left")
for name, job, fn in CARDS:
    tc = "TC-BNF-0047" if name == "BankNifty" else "TC-SNX-0032"
    # 27 Dec 2026: a restarted run passed 7,930 stored pieces in seconds; a minute in, 30 new pieces were fetched
    st = status_of(job, fn, 60, done=7960, planned=23814, asked=30, waited_s=0)
    hours = (st["eta_s"] or 0) / 3600.0
    check(tc, 8.0 < hours < 9.5 and st["pct"] == 33.4,
          f"{name}: a minute after a restart, with 30 new pieces fetched and 15,854 to go, the time left is hours (2 s a piece), not 'about a minute'; the bar still shows how far the whole range is",
          (st["eta_s"], st["pct"]))
    st = status_of(job, fn, 10, done=5000, planned=23814, asked=0, waited_s=0)
    check(tc, st["eta_s"] is None and st["pct"] == 21.0, f"{name}: while it is still passing over stored pieces no time left is shown at all", st["eta_s"])
    st = status_of(job, fn, 660, done=160, planned=260, asked=60, waited_s=600)
    check(tc, 80 <= st["eta_s"] <= 125, f"{name}: ten minutes spent waiting for the internet do not make the time left longer (60 pieces in 60 working seconds, 100 to go)", st["eta_s"])
    st = status_of(job, fn, 60, phase="spot", done=2, planned=4)
    check(tc, 50 <= st["eta_s"] <= 75, f"{name}: the index part, where every piece is asked for, is worked out as before", st["eta_s"])

print("A real run through the Sensex route")


def ts_of(d, hh=9, mm=15):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


GATE, CALLS = threading.Event(), []
HOLD = {"at": None}


class FakeDhan:
    def __init__(self, *a, **k):
        pass

    def fetch_rolling_option(self, **kw):
        CALLS.append(kw)
        if HOLD["at"] == len(CALLS):
            GATE.wait(10)
        a, b = date.fromisoformat(kw["from_date"]), date.fromisoformat(kw["to_date"])
        off = 0 if kw["strike"] == "ATM" else int(kw["strike"][3:])
        days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        rows = [(ts_of(d, 9, 15 + m), 77000.0 + 100 * off, 300.0 + m) for d in days if d.weekday() < 5 for m in range(3)]
        n = len(rows)
        return RollingSeries(timestamp=[r[0] for r in rows], open=[r[2] for r in rows], high=[r[2] + 1 for r in rows],
                             low=[r[2] - 1 for r in rows], close=[r[2] for r in rows], volume=[10] * n,
                             strike=[r[1] for r in rows], spot=[77010.0] * n, oi=[5] * n, iv=[12.0] * n)


def wait_for(cond, limit=10.0):
    t = time.time()
    while not cond() and time.time() - t < limit:
        time.sleep(0.02)
    return cond()


B.DhanDataClient = FakeDhan
R._load_dhan_creds = lambda: {"client_id": "c", "access_token": "t"}
Req = R.SensexBackfillRequest
R.sensex_backfill_start(Req(date_from="2024-06-10", date_to="2024-06-14", atm_window=1, do_spot=False))
ended = wait_for(lambda: not R._SENSEX_BF["running"])
first = R.sensex_backfill_status()
n1 = len(CALLS)
HOLD["at"] = n1 + 12                              # the second run stops inside its 12th request, so the status can be read
R.sensex_backfill_start(Req(date_from="2024-06-10", date_to="2024-06-21", atm_window=1, do_spot=False))
held = wait_for(lambda: len(CALLS) == n1 + 12)
mid = R.sensex_backfill_status()
GATE.set()
wait_for(lambda: not R._SENSEX_BF["running"])
last = R.sensex_backfill_status()
check("TC-BNF-0048", ended and first["error"] is None and n1 == 18 and first["result"]["options"]["waited_s"] == 0,
      "a first run of one week asks Dhan for its 18 pieces", (first["error"], n1))
check("TC-BNF-0048", held and mid["running"] and mid["progress"]["planned"] == 36 and mid["progress"]["done"] == 10 and mid["progress"]["asked"] == 9
      and mid["eta_s"] is not None and mid["progress"]["waited_s"] == 0,
      "a second run over that week and a new one: in the middle the status carries the count of pieces really asked for, and a time left worked out from it",
      mid)
check("TC-BNF-0048", last["error"] is None and len(CALLS) == n1 + 18 and last["result"]["options"]["pieces_skipped_done"] == 18 and last["eta_s"] is None,
      "it ends having asked only for the new week", (last["error"], len(CALLS) - n1))

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
