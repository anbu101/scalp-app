#!/usr/bin/env python3
# backend/app/trust/test_trust_widen.py — ── TRUST_WIDEN_20261217 ── (TD-281) TC-TRUST-0102…0105
#
# A strategy outside the bridge that trades LIVE is named (count, evening line); a rescue kit is imported
# from the app as its own source, admin only, with its inputs checked. Throw-away folder; no network.
#
#   python3 backend/app/trust/test_trust_widen.py
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_widen_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import HTTPException  # noqa: E402
from app.trust import trust_job as TJ, trust_live as TL, trust_routes as R  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


def code(fn, *a):
    try:
        fn(*a)
        return 200
    except HTTPException as e:
        return e.status_code


kit = ROOT / "kit"
(kit / "db").mkdir(parents=True)
c = sqlite3.connect(kit / "db" / "app.db")
c.execute("CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, entry_time INT)")
# ── EMBER_F_20270101 ── Outrider is the example now: Ember's orders are measured
c.executemany("INSERT INTO trades VALUES (?,?,?)", [
    ("a", "ORB_V1", ts("2026-12-16", "10:00:00")), ("b", "ORB_V1", ts("2026-12-17", "10:00:00")),
    ("c", "HA_V1", ts("2026-12-17", "11:00:00")), ("d", "ORB_V1", ts("2026-12-10", "10:00:00")),
    ("e", "IC_V2", ts("2026-12-17", "10:00:00")), ("f", None, ts("2026-12-17", "10:00:00")), ("g", "HA_V1", None)])
c.commit()
c.close()

# ── TC-TRUST-0102: the count ──
print("outside the bridge")
u = TL.uncovered(kit / "db" / "app.db", "2026-12-16")
check("TC-TRUST-0102", "LIVE legs since the window's start, per strategy the bridge does not replay",
      u == {"ORB_V1": 2, "HA_V1": 1}, u)
check("TC-TRUST-0102", "no start day counts them all", TL.uncovered(kit / "db" / "app.db")["ORB_V1"] == 3)
check("TC-TRUST-0102", "a database that cannot be read gives nothing, never an exception",
      TL.uncovered(ROOT / "nope.db") == {} and TL.uncovered(kit / "db") == {})

# ── TC-TRUST-0103: the evening line and the stored summary ──
print("evening line")
base = {"window": {"from": "2026-12-16", "to": "2026-12-17"}, "S": {}, "G": {}}
line = TJ.line_for(dict(base, uncovered={"ORB_V1": 2, "HA_V1": 1}))
check("TC-TRUST-0103", "the line names what traded LIVE and is not measured",
      "Real trades not compared yet: Harbor, Outrider" in line, line)
check("TC-TRUST-0103", "nothing outside the bridge: no such line", "not compared yet" not in TJ.line_for(base))
state = {"admin": True}
TJ.is_admin = lambda: state["admin"]
TJ._notify = lambda t: None
rec = ROOT / "rec.db"
c = sqlite3.connect(rec)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
c.commit()
c.close()
TJ._recorder = lambda: rec
c = sqlite3.connect(kit / "db" / "app.db")
c.execute("DELETE FROM trades WHERE strategy_id='IC_V2'")       # this bare table has no leg columns to read
c.commit()
c.close()
r = TJ.import_kit(kit, "2026-12-16", "2026-12-17", source="kit-t", label="T", replay=lambda *a: {"legs": [], "notes": []})
from app.trust import trust_store as TS  # noqa: E402
got = {x["source"]: x for x in TS.sources()}
check("TC-TRUST-0103", "a stored run carries it for the Trust tab",
      r["state"] == "ok" and got["kit-t"]["summary"].get("uncovered") == {"ORB_V1": 2, "HA_V1": 1}, (r, got.get("kit-t")))

# ── TC-TRUST-0104: the import route ──
print("import route")
calls = []
TJ.import_async = lambda folder, a, b, source, label: calls.append((str(folder), a, b, source, label)) or True
ok = {"folder": str(kit), "d_from": "2026-12-16", "d_to": "2026-12-17", "label": "Mac / January!"}
res = R.import_kit(dict(ok))
check("TC-TRUST-0104", "a kit folder starts an import under a source name made from its label",
      res["started"] is True and res["source"] == "kit-mac-january" and calls == [(str(kit), "2026-12-16", "2026-12-17", "kit-mac-january", "Mac January")],
      (res, calls))
bad = [dict(ok, folder=str(ROOT)), dict(ok, folder="kit"), dict(ok, folder=""), dict(ok, d_from="x"), dict(ok, label=" "),
       dict(ok, d_from="2026-12-18")]
check("TC-TRUST-0104", "no db/app.db, a relative path, a bad day, no name or from after to: refused, nothing starts",
      [code(R.import_kit, b) for b in bad] == [400] * 6 and len(calls) == 1, [code(R.import_kit, b) for b in bad])
state["admin"] = False
check("TC-TRUST-0104", "a standard licence is refused", code(R.import_kit, dict(ok)) == 403 and len(calls) == 1)
state["admin"] = True

# ── TC-TRUST-0105: one at a time ──
print("one at a time")
import importlib  # noqa: E402
importlib.reload(TJ)
TJ.is_admin = lambda: True
gate = {"go": False, "n": 0}


def slow(*a, **k):
    gate["n"] += 1
    while not gate["go"]:
        time.sleep(0.01)


TJ.import_kit = slow
a = TJ.import_async(kit, "2026-12-16", "2026-12-17", "kit-x", "X")
b = TJ.import_async(kit, "2026-12-16", "2026-12-17", "kit-x", "X")
c2 = TJ.run_async()
check("TC-TRUST-0105", "while an import runs, a second import and a run start nothing", a is True and b is False and c2 is False)
gate["go"] = True
for _ in range(300):
    if not TJ.is_running():
        break
    time.sleep(0.01)
check("TC-TRUST-0105", "it ran once and the flag clears", gate["n"] == 1 and not TJ.is_running())

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1)
print("ALL PASSED")
