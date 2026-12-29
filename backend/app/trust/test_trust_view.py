#!/usr/bin/env python3
# backend/app/trust/test_trust_view.py — ── TRUST_VIEW_20261217 ── (TD-279) TC-TRUST-0087…0094
#
# Analytics → Trust: the routes are admin only (fail-closed), the summary lists each source's latest good run,
# the admin's marks and day notes are validated and stored, a rescue kit is read in its own layout and stored
# as its own source, "run now" never runs twice at once, the Friday line goes out once a week, and the tab is
# wired for an admin licence only. Throw-away folder; no network.
#
#   python3 backend/app/trust/test_trust_view.py
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_view_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import HTTPException  # noqa: E402
from app.trust import trust_job as TJ, trust_live as TL, trust_routes as R, trust_store as TS  # noqa: E402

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


def code(fn, *a, **k):
    try:
        fn(*a, **k)
        return 200
    except HTTPException as e:
        return e.status_code


DAY = "2026-12-16"
MAIN = "NIFTY26D2226000PE"
state = {"admin": False}
TJ.is_admin = lambda: state["admin"]
sent = []
TJ._notify = lambda text: sent.append(text)

# ── TC-TRUST-0087: fail-closed ──
print("admin only")
calls = [(R.summary, ()), (R.days, ("x",)), (R.run_now, ()), (R.marks, ()), (R.add_mark, ({},)),
         (R.delete_mark, ({},)), (R.set_day, ({},))]
check("TC-TRUST-0087", "every route answers 403 on a standard licence", all(code(f, *a) == 403 for f, a in calls),
      [code(f, *a) for f, a in calls])
_ia = TJ.is_admin


def _boom():
    raise RuntimeError("licence state unreadable")


TJ.is_admin = _boom
check("TC-TRUST-0087", "a licence that cannot be read is treated as not admin", code(R.summary) == 403)
TJ.is_admin = _ia
check("TC-TRUST-0087", "nothing was written for a refused call", not TJ._trust_dir().exists() or not any(TJ._trust_dir().iterdir()))
state["admin"] = True

# ── TC-TRUST-0088: summary ──
print("summary")
TS.save_run("vps1", "VPS", "2026-12-16", "2026-12-16", 111, "ok", 1.0, {"n": 1}, [], {"days": [], "fills": [], "pairs": []}, 1000)
TS.save_run("vps1", "VPS", "2026-12-16", "2026-12-17", 222, "ok", 1.0, {"n": 2}, ["a note"],
            {"days": [{"strategy": "VET_V1", "day": "2026-12-17", "G": -50.0, "live_net": 100.0}], "fills": [], "pairs": []}, 2000)
TS.save_run("mac-month", "Mac month", "2026-11-11", "2026-12-16", None, "ok", 1.0, {"n": 9}, [], {"days": [], "fills": [], "pairs": []}, 1500)
TS.save_run("vps1", "VPS", None, None, None, "failed", 0.1, None, ["Boom"], None, 3000)
s = R.summary()
check("TC-TRUST-0088", "each source shows its latest good run, newest first",
      [(x["source"], x["summary"]["n"]) for x in s["sources"]] == [("vps1", 2), ("mac-month", 9)], s["sources"])
check("TC-TRUST-0088", "notes come with it, and the last failed run is named",
      s["sources"][0]["notes"] == ["a note"] and s["last_failed"]["status"] == "failed" and s["running"] is False)
check("TC-TRUST-0088", "day rows of one source", [r["day"] for r in R.days("vps1")["days"]] == ["2026-12-17"])

# ── TC-TRUST-0089 / 0090: the admin's notes ──
print("marks and day notes")
good = {"day": DAY, "strategy": "VET_V1", "symbol": MAIN.lower(), "which": "exit", "cls": "human", "cause": "=cmd()\nkill button"}
check("TC-TRUST-0089", "a mark is stored", code(R.add_mark, good) == 200 and len(R.marks()["marks"]) == 1)
m = R.marks()["marks"][0]
check("TC-TRUST-0089", "its text can never be a spreadsheet formula or span lines",
      m["cause"].startswith("'=") and "\n" not in m["cause"] and m["symbol"] == MAIN and m["cls"] == "HUMAN", m)
R.add_mark(dict(good, cls="OPS", cause="restart"))
check("TC-TRUST-0089", "marking the same leg side again replaces the mark",
      [x["cls"] for x in R.marks()["marks"]] == ["OPS"])
bad = [dict(good, day="16-12-2026"), dict(good, strategy="NOPE"), dict(good, which="middle"), dict(good, cls="KILL"),
       dict(good, symbol="../etc"), dict(good, symbol="")]
check("TC-TRUST-0089", "a bad day, strategy, side, class or symbol is refused and stores nothing",
      all(code(R.add_mark, b) == 400 for b in bad) and len(R.marks()["marks"]) == 1, [code(R.add_mark, b) for b in bad])
from app.trust import trust_core as TC  # noqa: E402
mk = TC.read_marks(str(TJ._trust_dir() / "marks.csv"))
check("TC-TRUST-0089", "the engine reads the stored mark", mk.get((DAY, "VET_V1", MAIN, "exit")) == ("OPS", "restart"), mk)
check("TC-TRUST-0089", "a mark can be removed", R.delete_mark(good)["removed"] == 1 and R.marks()["marks"] == [])
check("TC-TRUST-0090", "a day note is stored and replaces the earlier one",
      code(R.set_day, {"day": DAY, "strategy": "VET_V1", "clean": "N", "note": "DEF-999"}) == 200
      and code(R.set_day, {"day": DAY, "strategy": "VET_V1", "clean": "n", "note": "feed stall"}) == 200
      and [(r["clean"], r["note"]) for r in R.marks()["calendar"]] == [("N", "feed stall")])
cal = TL.build_calendar({(DAY, "VET_V1"): {"mode": "LIVE", "degraded": False}}, [],
                        TL.read_calendar_csv(TJ._trust_dir() / "calendar.csv"))
check("TC-TRUST-0090", "the note takes the session out of the clean view and leaves it LIVE",
      cal[(DAY, "VET_V1")]["clean"] == "N" and cal[(DAY, "VET_V1")]["live_status"] == "LIVE", cal)
check("TC-TRUST-0090", "a bad value is refused; an empty one removes the note",
      code(R.set_day, {"day": DAY, "strategy": "VET_V1", "clean": "maybe"}) == 400
      and R.set_day({"day": DAY, "strategy": "VET_V1", "clean": ""})["rows"] == 0 and R.marks()["calendar"] == [])

# ── TC-TRUST-0091: a rescue kit ──
print("rescue kit")
kit = ROOT / "kit"
(kit / "db").mkdir(parents=True)
c = sqlite3.connect(kit / "db" / "app.db")
c.execute("CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, group_id TEXT, mode TEXT, direction TEXT, tradingsymbol TEXT, "
          "qty INT, entry_ts INT, entry_price REAL, entry_order_id TEXT, exit_ts INT, exit_price REAL, exit_reason TEXT, status TEXT)")
c.execute("INSERT INTO tma2_trades VALUES (1,'G','LIVE','SELL',?,65,?,100.5,'O1',?,90.0,'XOVER','CLOSED')",
          (MAIN, ts(DAY, "10:00:05"), ts(DAY, "10:30:10")))
c.commit()
c.close()
c = sqlite3.connect(kit / "db" / "slippage.db")
c.execute("CREATE TABLE order_stamps (id INTEGER PRIMARY KEY, order_id TEXT, side TEXT, symbol TEXT, ref_ltp REAL, "
          "filled_qty INT, fill_price REAL, order_ts INT, fill_ts INT)")
c.execute("INSERT INTO order_stamps (order_id, side, symbol, ref_ltp, filled_qty, fill_price, fill_ts) VALUES "
          "('O1','SELL',?,100.8,65,100.5,?)", (MAIN, ts(DAY, "10:00:06")))
c.commit()
c.close()
c = sqlite3.connect(kit / "db" / "recorder_meta.db")
c.execute("CREATE TABLE session_config (day TEXT, strategy_id TEXT, mode TEXT, degraded INT, config_json TEXT, "
          "config_hash TEXT, app_version TEXT, captured_at INT)")
c.executemany("INSERT INTO session_config VALUES (?,?,?,?,?,?,?,?)", [
    (DAY, "TMA_V2", "LIVE", 0, json.dumps({"tp": 5}), "h1", "12.0.80", 1),
    (DAY, "VET_V1", "PAPER", 0, json.dumps({"x": 1}), "h2", "12.0.80", 1),
    ("2026-11-01", "TMA_V2", "LIVE", 0, json.dumps({"tp": 9}), "h0", "11.0", 1)])
c.commit()
c.close()
rec = ROOT / "rec.db"
c = sqlite3.connect(rec)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)", [
    (MAIN, ts(DAY, "09:59:00"), 101.5, 102, 100.9, 101.0, "2026-12-22"), (MAIN, ts(DAY, "10:00:00"), 101, 101.2, 100, 100.4, "2026-12-22"),
    (MAIN, ts(DAY, "10:30:00"), 90.5, 90.6, 89.9, 90.0, "2026-12-22")])
c.commit()
c.close()
TJ._recorder = lambda: rec
cfgs, sessions, _n = TL.read_session_configs(kit / "db" / "recorder_meta.db", DAY, DAY)
check("TC-TRUST-0091", "a kit's session table gives the LIVE sessions' settings, inside the window only",
      cfgs == {"TMA_V2": {DAY: {"tp": 5}}} and set(sessions) == {(DAY, "TMA_V2"), (DAY, "VET_V1")}, (cfgs, sessions))
asked = []


def stub_replay(sid, d1, d2, by_day):
    asked.append((sid, dict(by_day)))
    return {"strategy_id": sid, "variants": 1, "took_s": 0.0, "notes": [], "legs": [
        {"symbol": MAIN, "side": "SELL", "qty": 65, "entry_ts": ts(DAY, "10:00:00"), "exit_ts": ts(DAY, "10:30:00"),
         "entry": 101.0, "exit": 90.0, "reason": "XOVER"}]}


r = TJ.import_kit(kit, DAY, DAY, replay=stub_replay, now=5000)
src = {x["source"]: x for x in TS.sources()}
check("TC-TRUST-0091", "the kit is stored as its own source beside the VPS, replayed at its own settings",
      r["state"] == "ok" and "mac-month" in src and src["mac-month"]["label"] == "Mac month" and "vps1" in src
      and asked[0] == ("TMA_V2", {DAY: {"tp": 5}}), (r, asked))   # the first call; the Edition replay follows
S = src["mac-month"]["summary"]["S"]["TMA_V2"]["ALL"]["S"]
check("TC-TRUST-0091", "its fills are priced from the kit's order stamps", S["n"] == 2 and S["value"] is not None, S)
check("TC-TRUST-0091", "the session counts as clean and LIVE from the kit's own table",
      src["mac-month"]["summary"]["S"]["TMA_V2"]["CLEAN"]["S"]["n"] == 2)
state["admin"] = False
check("TC-TRUST-0091", "a standard licence imports nothing", TJ.import_kit(kit, DAY, DAY, replay=stub_replay)["state"] == "off")
state["admin"] = True
check("TC-TRUST-0091", "a folder that is not a kit is refused", TJ.import_kit(ROOT, DAY, DAY)["state"] == "failed")

# ── TC-TRUST-0092: run now ──
print("run now")
gate = {"go": False, "runs": 0}


def slow_run(**k):
    gate["runs"] += 1
    while not gate["go"]:
        time.sleep(0.01)


_run = TJ.run
TJ.run = slow_run
a, b = TJ.run_async(force=True), TJ.run_async(force=True)
check("TC-TRUST-0092", "a second request while one is running starts nothing", a is True and b is False and TJ.is_running())
gate["go"] = True
for _ in range(300):
    if not TJ.is_running():
        break
    time.sleep(0.01)
check("TC-TRUST-0092", "it ran once and the flag clears when it ends", gate["runs"] == 1 and not TJ.is_running())


def bad_run(**k):
    raise RuntimeError("x")


TJ.run = bad_run
TJ.run_async()
for _ in range(300):
    if not TJ.is_running():
        break
    time.sleep(0.01)
check("TC-TRUST-0092", "the flag clears even when the run breaks", not TJ.is_running())
TJ.run = _run

# ── TC-TRUST-0093: the Friday line ──
print("Friday line")
FRI = ts("2026-12-18", "17:40:00")
run = {"label": "VPS", "summary": {"S": {"VET_V1": {"CLEAN": {"S": {"value": 0.34, "n": 54, "read": "x"}}}},
                                   "S_split": {"VET_V1": {"S_delay": 0.42, "S_spread": -0.08, "n": 50}},
                                   "checks": {"VET_V1": {"booking_diff": 2}}}}
rows = [{"strategy": "VET_V1", "day": "2026-12-14", "live_net": 500.0, "g": -100.0},
        {"strategy": "VET_V1", "day": "2026-12-17", "live_net": -200.0, "g": -50.0},
        {"strategy": "VET_V1", "day": "2026-12-11", "live_net": 9999.0, "g": 9999.0}]
w = TJ.week_text(run, rows, date(2026, 12, 18))
check("TC-TRUST-0093", "the week counts Monday to today only, for one lot, and never tells the account's own profit",
      "14 Dec to 18 Dec 2026" in w and "Result of a day this week: ₹75 less than the backtest (2 days)" in w
      and "Slippage per order so far: ₹22. Our limit is ₹32, so ₹10 under it" in w and "300" not in w, w)
sent.clear()
from app.trust import trust_mirror as TMI  # noqa: E402
TMI.settings_path().parent.mkdir(parents=True, exist_ok=True)
check("TC-TRUST-0131", "the week's report: a Mac that is not the sender sends nothing", TJ.friday_job(now=FRI) is None and sent == [])
TMI.settings_path().write_text('{"sender": true}')         # ── SLIP_SENDER_20261229 ──
t1 = TJ.friday_job(now=FRI)
t2 = TJ.friday_job(now=FRI + 600)
check("TC-TRUST-0093", "it goes out once a week, for the mirrored machine (not an imported kit)",
      t1 and "\nReal-money trades on: " in t1 and "Velvet" in t1 and t2 is None and len(sent) == 1, (t1, t2))
os.environ["SCALP_SUPERVISED"] = "systemd"
check("TC-TRUST-0093", "never on a VPS", TJ.friday_job(now=FRI + 8 * 86400) is None and len(sent) == 1)
os.environ.pop("SCALP_SUPERVISED")
state["admin"] = False
check("TC-TRUST-0093", "never on a standard licence", TJ.friday_job(now=FRI + 8 * 86400) is None and len(sent) == 1)
state["admin"] = True

# ── TC-TRUST-0094: wiring ──
print("wiring")
repo = Path(__file__).resolve().parents[3]
api = (Path(__file__).resolve().parents[1] / "api_server.py").read_text(encoding="utf-8")
check("TC-TRUST-0094", "the routes are mounted behind the admin gate",
      "app.include_router(trust_router, dependencies=[Depends(_require_admin_ui)])" in api)
check("TC-TRUST-0094", "the Friday line is scheduled once, on Fridays", api.count('id="trust_friday"') == 1 and 'day_of_week="fri"' in api)
an = repo / "frontend" / "src" / "pages" / "Analytics.jsx"
if an.exists():
    a = an.read_text(encoding="utf-8")
    p = (repo / "frontend" / "src" / "components" / "analytics" / "TrustPanel.jsx").read_text(encoding="utf-8")
    check("TC-TRUST-0094", "the Trust tab is listed and drawn only once an admin licence is confirmed",
          '...(entLoaded && isAdminUi ? [["trust", "Trust", true]] : [])' in a   # ── UI_TRADES_20261225 ── the label lost its emoji
          and 'activeTab === "trust" && entLoaded && isAdminUi && <TrustPanel />' in a)
    check("TC-TRUST-0094", "the panel hides itself when the server refuses",
          "e.status === 403 || e.status === 404" in p and "if (data === false) return null;" in p)
else:
    check("TC-TRUST-0094", "bundled copy: no frontend sources here", True)

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAILED:", f)
    sys.exit(1)
print("ALL PASSED")
