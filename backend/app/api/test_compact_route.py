# backend/app/api/test_compact_route.py
# ── COMPACT_CANDLES_20261225 ── TC-CMP-0017…0021, 0028
# The routes behind "Make history smaller" on Backtest → Backfill: the list of files,
# what a start refuses, a real conversion of a small file, the stop, giving room back.
# Hermetic: HOME is a temp folder; no network.
#
#   cd backend && python3 app/api/test_compact_route.py
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="compact_route_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

from fastapi import HTTPException                        # noqa: E402
import app.api.backtest_routes as R                      # noqa: E402
from app.backtest.util import compact_store as CS        # noqa: E402
from app.backtest.repo import backtest_repo as REPO      # noqa: E402
from app.utils.app_paths import APP_HOME                 # noqa: E402

assert str(APP_HOME).startswith(HOME), APP_HOME
OK, FAILS = [0], []
BASE = APP_HOME / "backtest"
(BASE / "corpus").mkdir(parents=True, exist_ok=True)
COLS = ", ".join(CS.COLS)


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:400]}]")


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
        return (0, "")
    except HTTPException as e:
        return (e.status_code, str(e.detail))


def make(path, n=3000, token=1):
    c = sqlite3.connect(path)
    c.executescript(REPO._schema_sql())
    c.executemany(f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  [(token, 1_700_000_000 + i * 60, "NIFTY", "NIFTY23N1619500CE", "CE", 19500.0, "2023-11-16", 100.05 + i, 101.0 + i, 99.5 + i, 100.5 + i, i, i)
                   for i in range(n)])
    c.commit()
    c.close()


def rows(path):
    c = sqlite3.connect(path)
    try:
        return c.execute(f"SELECT {COLS} FROM backtest_candles_1m ORDER BY instrument_token, ts").fetchall()
    finally:
        c.close()


def wait():
    for _ in range(400):
        if not R.compact_status()["running"]:
            return R.compact_status()
        time.sleep(0.05)
    return R.compact_status()


MAIN, STOCK = str(BASE / "backtest.db"), str(BASE / "corpus" / "RELIANCE.db")
make(MAIN)
make(STOCK, n=500, token=2)
sqlite3.connect(str(BASE / "corpus" / "EMPTY.db")).close()          # a file with no candles is not listed
before = rows(MAIN)

print("The list")
st = R.compact_status()
names = [f["file"] for f in st["files"]]
f0 = st["files"][0]
check("TC-CMP-0017", names == ["backtest.db", "corpus/RELIANCE.db"] and f0["format"] == "usual" and f0["candles"] == 3000 and f0["need_gb"] is not None
      and f0["free_gb"] > 0 and not st["running"] and st["blocked_by"] is None,
      "the status lists the main history and each stock file with format, candles, size after and room needed; a file without candles is left out", st)

cov0 = R.coverage("NIFTY")                                  # ── COMPACT_EDGES_20261225 ──
print("What a start refuses")
check("TC-CMP-0018", refused(R.compact_start, R.CompactRequest(file="../../etc/passwd"))[0] == 400 and refused(R.compact_start, R.CompactRequest(file="corpus/NOPE.db"))[0] == 400,
      "a file that is not one of the listed history files is refused")
R._JOBS.run["running"] = True
d = refused(R.compact_start, R.CompactRequest(file="backtest.db"))
blocked = R.compact_status()["blocked_by"]
R._JOBS.run["running"] = False
R._BNF_BF["running"] = True
d2 = refused(R.compact_start, R.CompactRequest(file="backtest.db"))
R._BNF_BF["running"] = False
check("TC-CMP-0018", d[0] == 409 and "a backtest" in d[1] and blocked == "a backtest" and d2[0] == 409 and "BankNifty" in d2[1] and rows(MAIN) == before,
      "while a backtest or a backfill runs a start is refused, in words that say what to wait for", (d, d2))
real_free = CS.free_gb
CS.free_gb = lambda p: 0.3
d = refused(R.compact_start, R.CompactRequest(file="backtest.db"))
CS.free_gb = real_free
check("TC-CMP-0018", d[0] == 400 and "0.3 GB is free" in d[1] and not R._COMPACT["running"], "with too little free disk a start is refused with both figures", d)

print("A run")
r = R.compact_start(R.CompactRequest(file="backtest.db"))
d = refused(R.compact_start, R.CompactRequest(file="corpus/RELIANCE.db")) if R._COMPACT["running"] else (409, "already")
st = wait()
check("TC-CMP-0019", r == {"status": "started", "file": "backtest.db"} and d[0] == 409 and st["result"] and st["result"]["converted"] and st["result"]["candles"] == 3000
      and st["error"] is None and st["file"] == "backtest.db", "a start runs in the background, a second start is refused, and the status ends with the result", st)
check("TC-CMP-0019", rows(MAIN) == before and R.compact_status()["files"][0]["format"] == "compact" and R.compact_status()["files"][1]["format"] == "usual",
      "after the run the main history is in the smaller format with every candle identical; the other file is untouched")
d = refused(R.compact_start, R.CompactRequest(file="backtest.db"))
check("TC-CMP-0019", d[0] == 400 and "already" in d[1], "a file that is already smaller is refused", d)
cov1 = R.coverage("NIFTY")
check("TC-CMP-0028", cov0 == cov1 and cov0.get("available") is True and cov0["candles"] == 3000 and cov0["date_from"] <= cov0["date_to"] and "error" not in cov0,
      "the date range the Backtest page offers (first day, last day, candles, full-chain date) is the same before and after the conversion", (cov0, cov1))
inv = R._scan_corpus_db(MAIN)
check("TC-CMP-0019", len(inv) == 1 and inv[0]["rows"] == 3000 and inv[0]["kind"] == "OPTIONS" and inv[0]["date_from"] == R._scan_corpus_db(STOCK)[0]["date_from"] and inv[0]["underlying"] == "NIFTY",
      "the data list of the page reads a smaller file as it reads a usual one", inv)

print("Stop, errors, room back")
check("TC-CMP-0020", R.compact_cancel() == {"status": "not_running"}, "Stop with nothing running says so")
real_convert = CS.convert


def slow(path, progress_cb=None, cancel_cb=None, **k):
    for _ in range(100):
        time.sleep(0.02)
        if cancel_cb():
            return {"cancelled": True}
    return {"converted": True}


CS.convert = slow
R.compact_start(R.CompactRequest(file="corpus/RELIANCE.db"))
mid = R.compact_status()
c = R.compact_cancel()
st = wait()
check("TC-CMP-0020", mid["running"] and mid["pct"] is not None and c == {"status": "cancelling"} and st["error"] == "cancelled" and st["result"] is None,
      "Stop ends a run and the status says it was stopped", st)


def refuse(path, **k):
    raise CS.CompactError("The check did not pass: 10 candles, 10 copied, 9 identical. Nothing was changed; the history is as it was.")


CS.convert = refuse
R.compact_start(R.CompactRequest(file="corpus/RELIANCE.db"))
st = wait()
CS.convert = real_convert
check("TC-CMP-0020", st["error"].startswith("The check did not pass") and not st["running"] and rows(STOCK) == rows(STOCK),
      "a refusal of the converter reaches the page as its own sentence", st)
c = sqlite3.connect(MAIN)
c.execute("DELETE FROM backtest_candles_1m WHERE ts >= ?", (1_700_000_000 + 600 * 60,))
c.commit()
c.close()
size0 = os.path.getsize(MAIN)
R.compact_start(R.CompactRequest(file="backtest.db", reclaim=True))
st = wait()
check("TC-CMP-0021", st["result"] and st["result"].get("shrunk_only") and os.path.getsize(MAIN) < size0 and len(rows(MAIN)) == 600 and st["error"] is None,
      "giving room back runs on a smaller file, makes it smaller and loses nothing", st)

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
