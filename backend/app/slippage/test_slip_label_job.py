# backend/app/slippage/test_slip_label_job.py — ── SLIP_LABEL_JOB_20261222 ── (DEF-236, TD-321) TC-TRUST-0116…0119
# The VPS, 16–22 Dec 2026: 68 of 109 live orders without a strategy, because the admin machine's 15:36 job
# never called the step that names them.
#   cd backend && PYTHONPATH=$PWD python3 app/slippage/test_slip_label_job.py
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import app  # noqa: E402,F401  (the package moves HOME to a throw-away folder for a test run)
from app.slippage import slip_resolve as RV, slip_routes as RT, slip_store as SS  # noqa: E402
from app.trust import trust_keep as TK  # noqa: E402

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL  {tc} {name}  [{str(detail)[:300]}]")


ROOT = Path(tempfile.mkdtemp(prefix="slip_label_"))
APP = ROOT / "app.db"
CE, PE = "NIFTY26D2225650CE", "NIFTY26D2224700PE"
NOW = time.time()
OLD = NOW - 3 * 86400

a = sqlite3.connect(APP)
a.execute("CREATE TABLE vet_trades (mode TEXT, tradingsymbol TEXT, direction TEXT, entry_ts REAL, exit_ts REAL, leg_role TEXT, "
          "entry_order_id TEXT, exit_order_id TEXT)")
a.execute("CREATE TABLE tma2_trades (mode TEXT, tradingsymbol TEXT, direction TEXT, entry_ts REAL, exit_ts REAL, entry_order_id TEXT)")
a.execute("INSERT INTO vet_trades VALUES ('LIVE',?,'SHORT',?,NULL,'MAIN','V1',NULL)", (CE, OLD))
a.execute("INSERT INTO tma2_trades VALUES ('LIVE',?,'SHORT',?,?,'M1')", (PE, OLD, OLD + 600))
a.commit()


def stamp(oid, side, sym, sent):
    c = SS.connect()
    c.execute("INSERT INTO order_stamps (order_id, op, side, symbol, sent_at) VALUES (?,?,?,?,?)", (oid, side, side, sym, sent))
    c.commit()
    c.close()


def names():
    c = SS.connect()
    try:
        return {r[0]: r[1:] for r in c.execute("SELECT order_id, strategy_id, strategy_src FROM order_stamps")}
    finally:
        c.close()


def wipe():
    c = SS.connect()
    c.execute("DELETE FROM order_stamps")
    c.commit()
    c.close()
    RV._FRESH["at"] = None


RV._app_db = lambda: APP


class Kite:
    def orders(self):
        return []
    trades = get_gtts = orders


# ── TC-TRUST-0116 ── the admin machine's fill job names the orders
print("fill job, admin licence")
TK.is_admin = lambda: True
wipe()
stamp("V1", "SELL", CE, OLD - 1)
stamp("X9", "BUY", PE, OLD + 598)              # a Timberwolf exit: no id is booked for it
TK._DONE.clear()
TK.fill_job(kite=Kite())
check("TC-TRUST-0116", "a Velvet order by its order id, a Timberwolf exit by its leg, from days ago too",
      names() == {"V1": ("VET_V1", "ORDER_ID"), "X9": ("TMA_V2", "LEG")}, names())
wipe()
stamp("V1", "SELL", CE, OLD - 1)
check("TC-TRUST-0116", "a run after the day is whole names what was booked since",
      TK.fill_job(kite=Kite()) == {"done": True} and names()["V1"][0] == "VET_V1", names())
import app.recon.recon_core as RC                        # noqa: E402
_tk = RC.trade_kite
RC.trade_kite = lambda: None
wipe()
stamp("V1", "SELL", CE, OLD - 1)
TK._DONE.clear()
check("TC-TRUST-0116", "no broker session: the orders are named all the same",
      TK.fill_job() == {"error": "no Kite session"} and names()["V1"][0] == "VET_V1", names())
RC.trade_kite = _tk

# ── TC-TRUST-0117 ── what the job returns and survives is unchanged
print("fill job, result")
_rj = RV.resolve_job
RV.resolve_job = lambda: 1 / 0
TK._DONE.clear()
r = TK.fill_job(kite=Kite())
check("TC-TRUST-0117", "a naming step that breaks changes neither the result nor the job", bool(r) and r.get("done") is True, r)
said = []
RV.resolve_job = lambda: said.append(1)
TK.is_admin = lambda: False
_sf = SS.slip_fill_job
SS.slip_fill_job = lambda: None
TK.fill_job()
check("TC-TRUST-0117", "a standard licence is not named twice (its own fill job does it)", said == [], said)
SS.slip_fill_job, RV.resolve_job = _sf, _rj

# ── TC-TRUST-0118 ── opening the Slippage page names today's orders, at most once a minute
print("the page")
wipe()
stamp("V1", "SELL", CE, NOW - 1)
f = {x["order_id"]: x for x in RT.fills(10)["fills"]}
check("TC-TRUST-0118", "an order sent a second ago, booked by its id, has its strategy on the page", f["V1"]["strategy_id"] == "VET_V1", f)
wipe()
stamp("V1", "SELL", CE, NOW - 1)
s = RT.summary(10)
check("TC-TRUST-0118", "the table per strategy too: no unnamed group", list(s["strategies"]) == ["VET_V1"], s["strategies"])
runs = []
_rs = RV.resolve
RV.resolve = lambda *x, **k: (time.sleep(0.05), runs.append(1))
RV._FRESH["at"] = None
ths = [threading.Thread(target=RV.fresh) for _ in range(6)]
[x.start() for x in ths]
[x.join() for x in ths]
check("TC-TRUST-0118", "six requests at once: one pass", runs == [1], runs)
RV._FRESH["at"] = time.monotonic() - RV.FRESH_S - 1
RV.fresh()
check("TC-TRUST-0118", "a minute later: another pass", runs == [1, 1], runs)
RV.resolve = lambda *x, **k: 1 / 0
RV._FRESH["at"] = None
check("TC-TRUST-0118", "a pass that breaks never breaks the page", RT.summary(10)["ok"] is True)
RV.resolve = _rs

# ── TC-TRUST-0119 ── a fresh order is never guessed
print("fresh orders")
wipe()
a.execute("INSERT INTO tma2_trades VALUES ('LIVE',?,'LONG',?,NULL,'M2')", (CE, NOW - 60))
a.commit()
stamp("N1", "BUY", CE, NOW - 30)               # another strategy's buy of that contract, its leg not booked yet
RV.resolve(app_db=APP, now=NOW)
check("TC-TRUST-0119", "30 s old, no booked id: no name yet, though one strategy holds that contract", names()["N1"][0] is None, names())
a.execute("INSERT INTO vet_trades VALUES ('LIVE',?,'LONG',?,NULL,'WING','N1',NULL)", (CE, NOW - 25))
a.commit()
RV.resolve(app_db=APP, now=NOW + 5)
check("TC-TRUST-0119", "its leg is booked: named by its id, the right strategy", names()["N1"] == ("VET_V1", "ORDER_ID"), names())
stamp("N2", "SELL", PE, OLD)
RV.resolve(app_db=APP, now=OLD + RV.LEG_WAIT_S - 1)
early = names()["N2"][0]
RV.resolve(app_db=APP, now=OLD + RV.LEG_WAIT_S)
check("TC-TRUST-0119", "after 5 minutes the contract and time are used", early is None and names()["N2"] == ("TMA_V2", "LEG"), (early, names()))
a.close()

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1)
print("ALL PASSED")
