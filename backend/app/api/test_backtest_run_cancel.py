# backend/app/api/test_backtest_run_cancel.py
# ── AUDIT_FIXES_20261224 ── (DEF-248) TC-AFIX-0001…0006
# A backtest started with the Run button and stopped half-way must not be stored as a
# finished run. Every runner stops early on the cancel flag and hands back what it has, so
# the save step has to look at the flag, as the queue does (queue_worker._run_one).
# Hermetic: HOME is a temp folder, the runners are replaced by fakes, the run store is the real one.
#
#   cd backend && HOME=$(mktemp -d) python3 app/api/test_backtest_run_cancel.py
import calendar
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))
os.environ["HOME"] = tempfile.mkdtemp(prefix="btcancel_home_")
os.environ.setdefault("SCALP_TEST_MODE", "1")

import app.api.backtest_routes as B                      # noqa: E402
import app.backtest.queue_worker as QW                   # noqa: E402
import app.backtest.vap.backtest_vap_runner as VAP       # noqa: E402
from app.backtest.repo import backtest_repo as REPO      # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


def fake_runner(run_id, stop_after):
    """Runs 40 'days'; the user presses Stop on day `stop_after`. Returns what it has, like the real ones."""
    def run(cancel_cb=None, **kw):
        done = 0
        for day in range(1, 41):
            if cancel_cb and cancel_cb():
                break
            done = day
            if day == stop_after:
                B.run_cancel()
        return {"run_id": run_id, "summary": {"days": done, "net_pnl": 1000.0 * done, "total_trades": 0},
                "config": {"lots": 1}, "trades": []}
    return run


def start(strategy_id):
    B.run_start(B.RunRequest(strategy_id=strategy_id, underlying="NIFTY",
                             date_from="2024-01-01", date_to="2024-02-29", config_override={"lots": 1}))
    end = time.time() + 20
    while B._JOBS.run["running"] and time.time() < end:
        time.sleep(0.02)
    return B.run_status()


def row(run_id):
    return next((r for r in REPO.list_runs(200) if r["run_id"] == run_id), None)


real_wanted, real_dispatch, real_vap = QW.recorded_wanted, QW._dispatch_run_impl, VAP.run_vap_backtest

# ── 0001: a strategy's own arm of the Run button ────────────────────
QW.recorded_wanted = lambda *a, **k: False
VAP.run_vap_backtest = fake_runner("run-stopped-1", 3)
s1 = start("VAP_V1")
r1 = row("run-stopped-1")
check("TC-AFIX-0001 a run stopped with the Stop button is stored as cancelled, never as done with half the days",
      r1 is not None and r1["status"] == "error" and r1["error_text"] == "cancelled" and r1["summary"] is None,
      r1)
check("TC-AFIX-0002 the page is told 'cancelled', gets no result and no run to open",
      s1["running"] is False and s1["error"] == "cancelled" and s1["result"] is None and s1["run_id"] is None, s1)

# ── 0003: the arm shared with the queue (recorded data) ─────────────
QW.recorded_wanted = lambda *a, **k: True
QW._dispatch_run_impl = fake_runner("run-stopped-2", 5)
s2 = start("VAP_V1")
r2 = row("run-stopped-2")
check("TC-AFIX-0003 the same for a run that goes through the queue's own dispatch",
      s2["error"] == "cancelled" and r2 is not None and r2["status"] == "error" and r2["error_text"] == "cancelled",
      (s2, r2))

# ── 0004: a run nobody stopped, started straight after a stopped one ─
QW.recorded_wanted = lambda *a, **k: False
VAP.run_vap_backtest = fake_runner("run-full", None)
s3 = start("VAP_V1")
r3 = row("run-full")
check("TC-AFIX-0004 a run that is not stopped, started right after a stopped one, is stored as done with all its days",
      s3["error"] is None and s3["run_id"] == "run-full" and s3["result"]["summary"]["days"] == 40
      and r3 is not None and r3["status"] == "done" and r3["summary"]["days"] == 40, (s3, r3))

QW.recorded_wanted, QW._dispatch_run_impl, VAP.run_vap_backtest = real_wanted, real_dispatch, real_vap


# ── 0005-0006: runs stored before the fix ───────────────────────────
def store(run_id, date_to, exits):
    """A run stored as "done" with one trade per exit day, as the old code left it."""
    REPO.persist_run({"run_id": run_id, "summary": {"net_pnl": 1.0}, "config": {"lots": 1}, "trades": [],
                      "meta": {"strategy_id": "VAP_V1", "underlying": "NIFTY", "date_from": "2023-01-02", "date_to": date_to}})
    with REPO._connect() as c:
        for d in exits:
            ts = int(calendar.timegm(time.strptime(d + " 09:30", "%Y-%m-%d %H:%M")))      # 15:00 IST
            c.execute("INSERT INTO backtest_trades (run_id, tradingsymbol, instrument_type, strike, expiry, direction, entry_ts, "
                      "entry_price, sl, tp, exit_ts, exit_price, exit_reason, pnl, qty) "
                      "VALUES (?, 'X', 'CE', 1, '2023-01-05', 'SHORT', ?, 1, 1, 1, ?, 1, 'EOD', 1, 65)", (run_id, ts - 60, ts))
        c.commit()


store("old-stopped", "2024-12-31", ["2023-01-03", "2023-06-12"])
store("old-full", "2024-12-31", ["2023-01-03", "2024-12-30"])
store("old-no-trades", "2024-12-31", [])
marks = {k: (row(k) or {}).get("ends_early") for k in ("old-stopped", "old-full", "old-no-trades", "run-stopped-1", "run-full")}
check("TC-AFIX-0005 a stored run whose last trade is far before its end date carries that date for the pickers; "
      "a run traded to its end, one without trades and a cancelled one carry nothing",
      marks == {"old-stopped": "2023-06-12", "old-full": None, "old-no-trades": None,
                "run-stopped-1": None, "run-full": None}, marks)
check("TC-AFIX-0006 the same mark comes with a single run (a saved portfolio's leg), and the stored run itself is unchanged",
      REPO.get_run("old-stopped")["ends_early"] == "2023-06-12" and REPO.get_run("old-full")["ends_early"] is None
      and REPO.get_run("old-no-trades")["ends_early"] is None and row("old-stopped")["status"] == "done"
      and "last_exit_ts" not in row("old-stopped"), REPO.get_run("old-stopped"))
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
