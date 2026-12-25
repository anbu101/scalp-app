#!/usr/bin/env python3
# backend/app/slippage/test_slip_source.py — ── SLIP_SOURCE_20261217 ── (TD-280) TC-TRUST-0095…0101
#
# Which strategy sent each order: by the order id booked on a leg (every LIVE table, split ids), else by the
# one LIVE leg it can belong to; the leg's role and side of the trade; an older database gains the columns;
# the report's median, reference age and roles; the wiring. Throw-away HOME; no network.
#
#   python3 backend/app/slippage/test_slip_source.py
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="slip_source_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.slippage import slip_report as SR, slip_resolve as RV, slip_store as SS  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


NOW = int(time.time())
D0 = int(datetime.fromtimestamp(NOW, IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
T = D0 - 86400 + 36000                       # yesterday 10:00
PE, CE, WG, TM, OTH = "NIFTY26D2226000PE", "NIFTY26D2226500CE", "NIFTY26D2225500PE", "NIFTY26D2226100CE", "NIFTY26D2227000CE"

# ── TC-TRUST-0095: an older stamp database gains the columns ──
print("older database")
p = SS.db_path()
p.parent.mkdir(parents=True, exist_ok=True)
old = sqlite3.connect(p)
old.execute("CREATE TABLE order_stamps (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, op TEXT NOT NULL, side TEXT NOT NULL, "
            "symbol TEXT NOT NULL, ref_ltp REAL, ref_age_s REAL, sent_at REAL NOT NULL, ack_at REAL, error TEXT, strategy_id TEXT, "
            "status TEXT, qty INTEGER, filled_qty INTEGER, fill_price REAL, order_ts INTEGER, fill_ts INTEGER, fetched_at INTEGER)")
old.execute("INSERT INTO order_stamps (order_id, op, side, symbol, ref_ltp, sent_at, strategy_id) VALUES ('OLD1','SELL','SELL',?,100,?, 'IC_V2')", (PE, T))
old.commit()
old.close()
c = SS.connect()
cols = {r[1] for r in c.execute("PRAGMA table_info(order_stamps)")}
check("TC-TRUST-0095", "the three columns are added and the old row is kept",
      {"strategy_src", "leg_role", "leg_which"} <= cols and c.execute("SELECT count(*) FROM order_stamps").fetchone()[0] == 1, cols)
c.close()
SS._done.clear()
c = SS.connect()
check("TC-TRUST-0095", "opening it again changes nothing", len(list(c.execute("PRAGMA table_info(order_stamps)"))) == len(cols))
SS.record_send("SELL", PE, (101.0, time.time() - 2), time.time(), time.time(), "NEW1", None)
SS.wait()
check("TC-TRUST-0095", "an order is still stamped the same way", c.execute("SELECT count(*) FROM order_stamps WHERE order_id='NEW1'").fetchone()[0] == 1)
c.execute("DELETE FROM order_stamps WHERE order_id='NEW1'")
c.commit()

# the app's book
app = ROOT / "app.db"
a = sqlite3.connect(app)
a.execute("CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, symbol TEXT, trade_direction TEXT, trade_class TEXT, entry_time INT, "
          "exit_time INT, buy_order_id TEXT, sl_order_id TEXT, exit_order_id TEXT)")
a.execute("CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, mode TEXT, leg_role TEXT, direction TEXT, tradingsymbol TEXT, entry_ts INT, "
          "exit_ts INT, entry_order_id TEXT, exit_order_id TEXT)")
a.execute("CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, direction TEXT, tradingsymbol TEXT, entry_ts INT, exit_ts INT, entry_order_id TEXT)")
a.executemany("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)", [
    ("t1", "IC_V2", PE, "SHORT", "L1", T, T + 3600, "I1", None, "I2, I3"),
    ("t2", "IC_V2", WG, "LONG", "L3", T, T + 3600, "I4", "I5", None)])
a.executemany("INSERT INTO vet_trades (mode, leg_role, direction, tradingsymbol, entry_ts, exit_ts, entry_order_id, exit_order_id) VALUES (?,?,?,?,?,?,?,?)", [
    ("LIVE", "MAIN", "SHORT", CE, T, T + 1800, "V1", "V2"), ("LIVE", "WING", "LONG", OTH, T, T + 1800, "V3", "V4"),
    ("PAPER", "MAIN", "SHORT", CE, T, T + 1800, "PAPER-1", "PAPER-2")])
a.executemany("INSERT INTO tma2_trades (mode, direction, tradingsymbol, entry_ts, exit_ts, entry_order_id) VALUES (?,?,?,?,?,?)", [
    ("LIVE", "SELL", TM, T, T + 900, "M1"), ("LIVE", "SELL", PE, T + 7200, T + 7500, None), ("LIVE", "SELL", WG, T + 7200, T + 7500, None)])
a.execute("INSERT INTO trades VALUES ('t3','IC_V4',?, 'SHORT','L1',?,?,NULL,NULL,NULL)", (WG, T + 7200, T + 7500))
a.commit()
a.close()


def stamp(oid, side, sym, sent, sid=None, ref=100.0, age=1.0, fill=100.5, qty=65):
    c.execute("INSERT INTO order_stamps (order_id, op, side, symbol, ref_ltp, ref_age_s, sent_at, strategy_id, status, qty, filled_qty, fill_price, fill_ts) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (oid, side, side, sym, ref, age, sent, sid, "COMPLETE", qty, qty, fill, int(sent) + 2))


for row in [("I1", "SELL", PE, T + 5), ("I3", "BUY", PE, T + 3605), ("I5", "SELL", WG, T + 3600), ("V1", "SELL", CE, T + 4),
            ("V4", "SELL", OTH, T + 1803), ("M1", "SELL", TM, T + 20), ("PAPER-1", "SELL", CE, T + 500),
            ("X1", "BUY", TM, T + 960), ("X2", "BUY", TM, T + 5000), ("X3", "SELL", TM, T + 905),
            ("X4", "SELL", WG, T + 7210), ("X5", "SELL", PE, T + 7150), ("X6", "SELL", PE, T + 7350)]:
    stamp(*row)
stamp("OLD2", "SELL", CE, T + 6, sid="VET_V1")
stamp("OLD3", "SELL", TM, T + 21, sid="IC_V2")
stamp("FAR", "SELL", PE, NOW - 40 * 86400 + 5)
c.commit()
res = RV.resolve(app_db=app, now=NOW)
got = {r[0]: r[1:] for r in c.execute("SELECT order_id, strategy_id, strategy_src, leg_role, leg_which FROM order_stamps")}

# ── TC-TRUST-0096: by the booked order id ──
print("by order id")
check("TC-TRUST-0096", "entry, stop and exit ids of the shared table",
      got["I1"] == ("IC_V2", "ORDER_ID", "MAIN", "entry") and got["I5"] == ("IC_V2", "ORDER_ID", "WING", "exit"), (got["I1"], got["I5"]))
check("TC-TRUST-0096", "an exit booked as several ids counts for each", got["I3"] == ("IC_V2", "ORDER_ID", "MAIN", "exit"), got["I3"])
check("TC-TRUST-0096", "Velvet's and Timberwolf's own tables are read",
      got["V1"] == ("VET_V1", "ORDER_ID", "MAIN", "entry") and got["V4"] == ("VET_V1", "ORDER_ID", "WING", "exit")
      and got["M1"] == ("TMA_V2", "ORDER_ID", "SELL", "entry"), (got["V1"], got["V4"], got["M1"]))
check("TC-TRUST-0096", "a PAPER leg's id labels nothing", got["PAPER-1"] == (None, None, None, None), got["PAPER-1"])

# ── TC-TRUST-0097: by the leg ──
print("by leg")
check("TC-TRUST-0097", "an exit with no booked id is matched to the one leg that closed then",
      got["X1"] == ("TMA_V2", "LEG", "SELL", "exit"), got["X1"])
check("TC-TRUST-0097", "the window: 60 s before to 120 s after the booked time",
      got["X5"][0] == "TMA_V2" and got["X6"][0] is None and got["X2"][0] is None, (got["X5"], got["X6"], got["X2"]))
check("TC-TRUST-0097", "the side must fit: a sell at a short leg's exit is not its close", got["X3"][0] is None, got["X3"])
check("TC-TRUST-0097", "two strategies in the same contract at the same time: left open", got["X4"][0] is None, got["X4"])

# ── TC-TRUST-0098: what it never does ──
print("limits")
check("TC-TRUST-0098", "an earlier label gains its role and keeps its source",
      got["OLD2"] == ("VET_V1", None, "MAIN", "entry"), got["OLD2"])
check("TC-TRUST-0098", "an earlier label that disagrees is never overwritten", got["OLD3"] == ("IC_V2", None, None, None), got["OLD3"])
check("TC-TRUST-0098", "stamps older than 30 days are left alone", got["FAR"][0] is None)
check("TC-TRUST-0098", "the counts say what happened",
      res["by_order_id"] == 6 and res["by_leg"] == 2 and res["role_added"] == 2 and "error" not in res, res)
again = RV.resolve(app_db=app, now=NOW)
check("TC-TRUST-0098", "a second pass labels nothing new", again["by_order_id"] == 0 and again["by_leg"] == 0 and again["role_added"] == 0, again)
check("TC-TRUST-0098", "no app database: an error value, never an exception",
      RV.resolve(app_db=ROOT / "nope.db").get("error") == "no app database")
bad = ROOT / "bad.db"
bad.write_text("not a database")
check("TC-TRUST-0098", "an unreadable database: an error value", "error" in RV.resolve(app_db=bad))
before = os.path.getmtime(app)
RV.resolve(app_db=app, now=NOW)
check("TC-TRUST-0098", "the app's database is only read", os.path.getmtime(app) == before and not Path(str(app) + "-wal").exists())

# ── TC-TRUST-0099: the fill job ──
print("fill job")
called = []
_r = RV.resolve
RV.resolve = lambda *a, **k: called.append(1) or {"checked": 0}
SS.slip_fill_job()
check("TC-TRUST-0099", "the fill job resolves even on a day with no order of its own", called == [1], called)


def boom(*a, **k):
    raise RuntimeError("x")


RV.resolve = boom
try:
    SS.slip_fill_job()
    ok = True
except Exception:
    ok = False
check("TC-TRUST-0099", "a resolver that breaks never breaks the fill job", ok)
RV.resolve = _r

# ── TC-TRUST-0100: the report ──
print("report")
for i, (per, age) in enumerate([(0.2, 0.5), (0.4, 1.5), (3.0, 9.0)]):
    stamp(f"R{i}", "BUY", OTH, D0 + 36000 + i, sid="HA_V1", ref=100.0, age=age, fill=100.0 + per, qty=65)
c.commit()
s = SR.summary(days=5, now=NOW)
h = s["strategies"]["HA_V1"]
check("TC-TRUST-0100", "the median sits beside the average, so one bad fill does not hide the usual one",
      h["median_per_unit"] == 0.4 and h["per_unit"] == 1.2 and h["median_ref_age_s"] == 1.5, h)
v = s["by_role"].get("VET_V1") or {}
check("TC-TRUST-0100", "each strategy is split by leg role", set(v) == {"MAIN", "WING"} and v["WING"]["measured"] == 1, s["by_role"])
f = {r["order_id"]: r for r in SR.fills(days=5, now=NOW)}
check("TC-TRUST-0100", "each order carries its role, side of the trade and how it was labelled",
      (f["X1"]["leg_role"], f["X1"]["leg_which"], f["X1"]["strategy_src"]) == ("SELL", "exit", "LEG"), f["X1"])
check("TC-TRUST-0100", "nothing to measure gives no median", SR._agg([])["median_per_unit"] is None)
c.close()

# ── TC-TRUST-0101: wiring ──
print("wiring")
repo = Path(__file__).resolve().parents[3]
routes = (Path(__file__).resolve().parent / "slip_routes.py").read_text(encoding="utf-8")
check("TC-TRUST-0101", "the Slippage routes can resolve on request", '@router.post("/resolve")' in routes)
an = repo / "frontend" / "src" / "pages" / "Analytics.jsx"
if an.exists():
    t = an.read_text(encoding="utf-8")
    check("TC-TRUST-0101", "the Slippage tab is listed and drawn only once an admin licence is confirmed",
          '...(entLoaded && isAdminUi ? [["slippage", "Slippage", true]] : [])' in t   # ── UI_TRADES_20261225 ── the label lost its emoji
          and 'activeTab === "slippage" && entLoaded && isAdminUi && <SlippagePanel />' in t)
    pn = (repo / "frontend" / "src" / "components" / "analytics" / "SlippagePanel.jsx").read_text(encoding="utf-8")
    check("TC-TRUST-0101", "the panel shows the median, the reference age and the leg",
          "median_per_unit" in pn and "median_ref_age_s" in pn and "leg_role" in pn)
else:
    check("TC-TRUST-0101", "bundled copy: no frontend sources here", True)

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1)
print("ALL PASSED")
