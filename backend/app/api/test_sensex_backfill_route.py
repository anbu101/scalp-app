# backend/app/api/test_sensex_backfill_route.py
# ── SENSEX_BACKFILL_20261227 ── (TD-375) TC-SNX-0016…0021
# The routes behind the Sensex card of Backtest → Backfill: what they refuse, how a
# run is started, watched, cancelled, and how an error reaches the page.
# Hermetic: HOME is a temp folder, Dhan and the download itself are fakes.
#
#   cd backend && python3 app/api/test_sensex_backfill_route.py
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="sensex_route_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

from fastapi import HTTPException                        # noqa: E402
import app.api.backtest_routes as R                      # noqa: E402
import app.backtest.dhan.banknifty_backfill as B         # noqa: E402
import app.backtest.dhan.sensex_backfill as S            # noqa: E402

OK, FAILS = [0], []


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


def wait_done(limit=5.0):
    t = time.time()
    while R._SENSEX_BF["running"] and time.time() - t < limit:
        time.sleep(0.02)
    return R.sensex_backfill_status()


Req = R.SensexBackfillRequest
good = dict(date_from="2024-06-10", date_to="2024-06-14")
creds = {"on": True}
R._load_dhan_creds = lambda: {"client_id": "c", "access_token": "t"} if creds["on"] else None
free = {"gb": 50.0}
S.free_gb = lambda path: free["gb"]
gate = threading.Event()
seen = {}


def fake_run(**kw):
    seen.update(kw)
    kw["progress_cb"]({"phase": "spot", "done": 1, "planned": 4, "rows": 10, "chunk": "a..b"})
    gate.wait(5)
    if kw["cancel_cb"]():
        return {"cancelled": True}
    kw["progress_cb"]({"phase": "options", "done": 30, "planned": 40, "rows": 900, "chunk": "a..b", "series": "weekly"})
    if seen.get("boom"):
        raise S.SensexBackfillError(B._dead_text("807"))
    return {"underlying": "SENSEX", "spot": {"rows_upserted": 10}, "options": {"rows_upserted": 900, "errors": []},
            "label_check": {"checked": 3, "suspect": []}}


S.run_sensex_backfill = fake_run

print("What is refused")
creds["on"] = False
check("TC-SNX-0016", refused(R.sensex_backfill_start, Req(**good)) == (400, "Dhan credentials not set — add them in Connections"),
      "without Dhan credentials a start is refused and says where to add them")
creds["on"] = True
a = refused(R.sensex_backfill_start, Req(date_from="10/06/2024", date_to="2024-06-14"))
b = refused(R.sensex_backfill_start, Req(date_from="2024-06-14", date_to="2024-06-10"))
c = refused(R.sensex_backfill_start, Req(**good, do_spot=False, do_weekly=False))
check("TC-SNX-0017", a[0] == b[0] == c[0] == 400 and "YYYY-MM-DD" in a[1] and "before" in b[1] and "Nothing to do" in c[1] and not R._SENSEX_BF["running"],
      "a wrong date, dates the wrong way round and nothing ticked are refused, and nothing starts", (a, b, c))
free["gb"] = 1.2
d = refused(R.sensex_backfill_start, Req(**good))
check("TC-SNX-0018", d[0] == 400 and "1.2 GB" in d[1] and "1.5 GB" in d[1] and not R._SENSEX_BF["running"], "with less than 1.5 GB free a start is refused with both figures", d)
free["gb"] = 2.0
p = R.sensex_backfill_plan(date_from="2023-05-15", date_to="2026-12-25")
free["gb"] = 50.0
p2 = R.sensex_backfill_plan(date_from="2023-05-15", date_to="2026-12-25")
check("TC-SNX-0018", p["free_gb"] == 2.0 and p["enough"] is False and p2["enough"] is True and p["requests"] > 20000 and p["est_gb"] >= 0.5 and p["est_hours"] > 3
      and p["min_free_gb"] == 1.5 and p["weekly_from"] == "2023-05-15",
      "the plan gives requests, hours, the estimated size and the free disk, says when the disk is too small, and from which day weekly options exist", (p, p2))

print("A run")
r = R.sensex_backfill_start(Req(**good, atm_window=7, do_spot=False))
time.sleep(0.15)
st = R.sensex_backfill_status()
again = refused(R.sensex_backfill_start, Req(**good))
check("TC-SNX-0019", r == {"status": "started"} and st["running"] and st["progress"]["phase"] == "spot" and st["pct"] == 25.0 and again[0] == 409
      and R._compact_blocker() == "the Sensex backfill" and not R._BNF_BF["running"],
      "a start runs in the background, the status shows the phase and the percent, a second start is refused, and Make history smaller waits for it", (st, again, R._compact_blocker()))
check("TC-SNX-0019", str(seen["date_from"]) == "2024-06-10" and seen["atm_window"] == 7 and seen["do_spot"] is False and seen["do_weekly"] is True and "do_monthly" not in seen
      and seen["client_id"] == "c" and seen["db_path"].endswith(os.path.join("backtest", "corpus", "SENSEX.db")) and seen["db_path"].startswith(HOME),
      "the run gets the dates, the ticks, the credentials and corpus/SENSEX.db", {k: str(v)[:60] for k, v in seen.items()})
gate.set()
st = wait_done()
check("TC-SNX-0019", not st["running"] and st["error"] is None and st["result"]["options"]["rows_upserted"] == 900 and st["eta_s"] is None and R._compact_blocker() is None,
      "when it ends the status carries the result and no error", st)

print("Cancel and errors")
gate.clear()
check("TC-SNX-0020", R.sensex_backfill_cancel() == {"status": "not_running"}, "Cancel with nothing running says so")
R.sensex_backfill_start(Req(**good))
time.sleep(0.1)
c1 = R.sensex_backfill_cancel()
gate.set()
st = wait_done()
check("TC-SNX-0020", c1 == {"status": "cancelling"} and st["error"] == "cancelled" and st["result"] is None and not st["running"],
      "Cancel stops a run; the status then says cancelled, not done", st)
gate.clear()
seen["boom"] = True
R.sensex_backfill_start(Req(**good))
gate.set()
st = wait_done()
check("TC-SNX-0021", "token" in (st["error"] or "") and "Connections" in st["error"] and st["result"] is None,
      "an expired token reaches the page as plain words, not as a result", st)
seen.pop("boom")
gate.clear()
R.sensex_backfill_start(Req(**good))
gate.set()
st = wait_done()
check("TC-SNX-0021", st["error"] is None and st["result"], "the next start clears the old error", st)

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
