# backend/app/api/test_day_source_route.py
# ── DAY_SOURCE_20261226 ── TC-DSRC-0027…0030
# The routes behind the NIFTY download on Backtest → Backfill and the coverage answer the
# Run tab reads: which days a download leaves alone, and what "Dhan up to" means once
# later months are downloaded. Hermetic: HOME is a temp folder; no network, Dhan is a stub.
#
#   cd backend && python3 app/api/test_day_source_route.py
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="day_source_route_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.api.backtest_routes as R                      # noqa: E402
from app.backtest.dhan import dhan_backfill as DB_       # noqa: E402
from app.backtest.dhan import dhan_spot_backfill as SB   # noqa: E402
from app.backtest.dhan import dhan_client as DC          # noqa: E402
from app.backtest.repo import backtest_repo as REPO      # noqa: E402
from app.backtest.util import compact_store as CS        # noqa: E402
from app.backtest.util import day_source as DS           # noqa: E402
from app.recorder import rec_db as RD                    # noqa: E402
from app.utils.app_paths import APP_HOME                 # noqa: E402

assert str(APP_HOME).startswith(HOME), APP_HOME
IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []
MAIN = APP_HOME / "backtest" / "backtest.db"
MAIN.parent.mkdir(parents=True, exist_ok=True)
COLS = ", ".join(CS.COLS)
INS = f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
F = DS.DHAN_TOKEN_FLOOR


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:400]}]")


def ts_of(d, hh=9, mm=15):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def spot_day(conn, d, n=375):
    conn.executemany(INS, [(256265, ts_of(d) + 60 * i, "NIFTY", "NIFTYSPOT", "SPOT", 0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(n)])


def chain_day(conn, d, expiry, n=16):
    rows = []
    for i in range(n):
        for t in ("CE", "PE"):
            rows.append((F + d.toordinal() * 1000 + i * 2 + (t == "PE"), ts_of(d), "NIFTY", f"NIFTYX{d:%m%d}{24000 + 50 * i}{t}", t,
                         24000.0 + 50 * i, expiry, 1.0, 1.0, 1.0, 1.0, 1, 1))
    conn.executemany(INS, rows)


c = sqlite3.connect(str(MAIN))
c.executescript(REPO._schema_sql())
for d in (date(2026, 8, 28), date(2026, 8, 31), date(2026, 9, 2)):
    spot_day(c, d)
spot_day(c, date(2026, 9, 3), 100)                       # a thin day
chain_day(c, date(2026, 8, 31), "2026-09-01")
c.commit()
c.close()

print("Without a recorder on the machine")
cov = R.coverage("NIFTY")
check("TC-DSRC-0027", cov["full_chain_to"] == cov["downloaded_to"] == "2026-08-31" and cov.get("downloaded_days") in (None, []) and cov.get("recorder_from") is None,
      "\"Dhan up to\" is the last downloaded day, as before", cov)
check("TC-DSRC-0028", R._spot_days_to_keep(MAIN, date(2026, 8, 1), date(2026, 8, 31)) == set()
      and R._spot_days_to_keep(MAIN, date(2026, 8, 28), date(2026, 9, 5)) == {"2026-09-02"},
      "a spot download before 1 Sep 2026 keeps no day (a bad day is repaired by downloading it again); from then on a day that holds its spot candles is kept, a thin one is not",
      R._spot_days_to_keep(MAIN, date(2026, 8, 28), date(2026, 9, 5)))

print("With a recorder")
rc = RD.connect()
for d, q in (("2026-09-02", "clean"), ("2026-09-03", "partial"), ("2026-09-04", "partial"), ("2026-09-07", "clean")):
    rc.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES (?, ?)", (d, q))
rc.executemany(f"INSERT INTO backtest_candles_1m ({RD.COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               [(256265, ts_of(date(2026, 9, 7)) + 60 * i, "NIFTY", "NIFTYSPOT", "SPOT", 0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(370)])
rc.commit()
rc.close()
c = sqlite3.connect(str(MAIN))
chain_day(c, date(2026, 9, 3), "2026-09-08")              # the partial day, downloaded whole
chain_day(c, date(2026, 9, 4), "2026-09-08", n=3)         # the other partial day: a few contracts only
c.commit()
c.close()
R._FULL_CHAIN_CACHE.clear()
cov = R.coverage("NIFTY")
check("TC-DSRC-0027", cov["full_chain_to"] == "2026-08-31" and cov["downloaded_to"] == "2026-09-04" and cov["recorder_from"] == "2026-09-01",
      "with a recorder, a later download does not move \"Dhan up to\": the day-by-day choice starts on the recorder's first day", cov)
check("TC-DSRC-0029", cov["downloaded_days"] == ["2026-09-03"] and cov["partial_days"] == ["2026-09-04"] and cov["recorded_from"] == "2026-09-02",
      "a partial day that was downloaded whole is listed as read from the download; one with a few contracts stays listed as left out", cov)
check("TC-DSRC-0028", R._spot_days_to_keep(MAIN, date(2026, 8, 28), date(2026, 9, 8)) == {"2026-09-02", "2026-09-07"}
      and R._spot_days_to_keep(MAIN, date(2026, 8, 28), date(2026, 9, 8), True) == set(),
      "a day whose spot candles are in the recorder is kept too; asked to fetch again, no day is kept",
      R._spot_days_to_keep(MAIN, date(2026, 8, 28), date(2026, 9, 8)))

print("The download buttons")
R._load_dhan_creds = lambda: {"client_id": "test-client", "access_token": "test-token-not-real"}
SEEN = {}
DC.DhanDataClient = lambda *a, **k: object()
DB_.backfill_nifty_dhan = lambda **k: (SEEN.__setitem__("opt", k), {"requests": 0, "rows_upserted": 0, "days_covered": 0, "expiries": [], "errors": []})[1]
SB.backfill_nifty_spot = lambda **k: (SEEN.__setitem__("spot", k), {"requests": 0, "rows_upserted": 0})[1]


def wait(job):
    for _ in range(200):
        if not job["running"]:
            return
        time.sleep(0.05)


R.dhan_backfill_start(R.DhanBackfillRequest(date_from="2026-09-01", date_to="2026-09-08"))
wait(R._JOBS.dhan)
a = dict(SEEN["opt"])
R.dhan_backfill_start(R.DhanBackfillRequest(date_from="2026-09-01", date_to="2026-09-08", refetch=True))
wait(R._JOBS.dhan)
b = dict(SEEN["opt"])
check("TC-DSRC-0030", a["skip_days"] == {"2026-09-02", "2026-09-07"} and a["refetch"] is False and b["skip_days"] is None and b["refetch"] is True
      and R._JOBS.dhan["error"] is None,
      "the option download is told to leave the days recorded clean on this machine alone; asked to fetch again, it is told to download every day",
      (a.get("skip_days"), a.get("refetch"), b.get("skip_days"), b.get("refetch"), R._JOBS.dhan["error"]))
R.dhan_spot_start(R.DhanSpotBackfillRequest(date_from="2026-08-28", date_to="2026-09-08"))
wait(R._JOBS.spot)
check("TC-DSRC-0030", SEEN["spot"]["skip_days"] == {"2026-09-02", "2026-09-07"} and R._JOBS.spot["error"] is None,
      "the spot download is told which days already hold their candles", (SEEN["spot"].get("skip_days"), R._JOBS.spot["error"]))

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
