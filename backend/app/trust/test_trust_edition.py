#!/usr/bin/env python3
# backend/app/trust/test_trust_edition.py — ── TRUST_EDITION_20261218 ── (TD-282) TC-TRUST-0112…0115
#
# The Edition replay: the window's LIVE sessions through the backtest twice, as they ran and at the app's
# current default settings, compared per session and per view. Throw-away folder; no network; no runner
# (the replay is a stub).
#
#   python3 backend/app/trust/test_trust_edition.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_edition_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.trust import trust_core as TC, trust_job as TJ  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:500]}")


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


def raw(day, e_px, x_px, x_day=None, x_hm="15:15", sym="NIFTY26D2225700CE", side="SELL", **kw):
    """A replay leg as the runner stub returns it (trust_replay's shape)."""
    return dict({"symbol": sym, "side": side, "qty": 65, "entry_ts": ts(day, "09:20:00"),
                 "exit_ts": ts(x_day or day, x_hm + ":00") if x_px is not None else None,
                 "entry": e_px, "exit": x_px, "reason": "EOD"}, **kw)


def core(legs, sid="IC_V4"):
    from app.trust import trust_replay as TR
    return TR.to_core_legs({"strategy_id": sid, "legs": legs})


CM = TC._charges_mod()


def net(e_px, x_px):
    return TC.leg_pnl("SHORT", e_px, x_px, 65, CM)[2]


D1, D2, D3 = "2026-12-15", "2026-12-16", "2026-12-17"
A, B = date(2026, 12, 15), date(2026, 12, 17)
CAL = {(d, "IC_V4"): {"live_status": "LIVE", "lots": "1", "clean": "Y" if d != D2 else "N"} for d in (D1, D2, D3)}
OLD, NEW = {"sl_pct": 100, "legs": [{"id": "L1", "lots": 2}]}, {"sl_pct": 80, "legs": [{"id": "L1", "lots": 1}]}
calls = []


def run_stub(sid, a, b, by_day):
    calls.append((sid, a, b, dict(by_day)))
    return {"strategy_id": sid, "legs": [raw(D1, 100, 60), raw(D2, 100, 95), raw(D3, 100, 70)]}


# ── TC-TRUST-0112: as it ran against the Edition ──
print("as it ran against the Edition")
as_run = core([raw(D1, 100, 80), raw(D2, 100, 110), raw(D3, 100, 90)])
r = TJ.edition_effect("IC_V4", as_run, {D1: OLD}, CAL, set(), A, B, run_stub, NEW)
want_a = net(100, 80) + net(100, 110) + net(100, 90)
want_e = net(100, 60) + net(100, 95) + net(100, 70)
v = r["views"]["ALL"]
check("TC-TRUST-0112", "the window is replayed once more, every day at the Edition's settings",
      len(calls) == 1 and calls[0][1:3] == (A, B) and set(calls[0][3]) == {D1, D2, D3}
      and all(c is NEW for c in calls[0][3].values()), calls)
check("TC-TRUST-0112", "all sessions: both backtests, the difference and the difference per session",
      r["same"] is False and v["sessions"] == 3 and abs(v["as_run"] - want_a) < 0.02 and abs(v["edition"] - want_e) < 0.02
      and abs(v["diff"] - (want_e - want_a)) < 0.03 and abs(v["diff_per_session"] - (want_e - want_a) / 3) < 0.06, v)
c = r["views"]["CLEAN"]
check("TC-TRUST-0112", "the clean view leaves out the session the calendar does not mark clean",
      c["sessions"] == 2 and abs(c["as_run"] - (net(100, 80) + net(100, 90))) < 0.02
      and abs(c["edition"] - (net(100, 60) + net(100, 70))) < 0.02, c)
k = TJ.edition_effect("IC_V4", as_run, {D1: OLD}, CAL, {(D3, "IC_V4")}, A, B, run_stub, NEW)["views"]
check("TC-TRUST-0112", "a kill-button session is out of the two other views",
      k["ALL"]["sessions"] == 3 and k["EXCL_KILL"]["sessions"] == 2 and k["CLEAN"]["sessions"] == 1, k)

# ── TC-TRUST-0113: sessions that already ran at the Edition ──
print("already at the Edition")


def boom(*a):
    raise AssertionError("replayed")


same = dict(NEW, trade_execution_mode="LIVE", enabled=True, paper_lots=3, legs=[{"id": "L1", "lots": 5}])
r = TJ.edition_effect("IC_V4", as_run, {D1: same}, CAL, set(), A, B, boom, NEW)
check("TC-TRUST-0113", "the same rules at another size or mode are the same settings: nothing is replayed again",
      r["same"] is True and r["views"]["ALL"]["diff"] == 0 and r["views"]["ALL"]["edition"] == r["views"]["ALL"]["as_run"]
      and "Edition" in r["note"], r)
calls.clear()
r = TJ.edition_effect("IC_V4", as_run, {D1: same, D3: OLD}, CAL, set(), A, B, run_stub, NEW)
check("TC-TRUST-0113", "one session on other rules is enough to replay", r["same"] is False and len(calls) == 1)
calls.clear()
r = TJ.edition_effect("IC_V4", as_run, {D2: same}, CAL, set(), A, B, run_stub, NEW)
check("TC-TRUST-0113", "a session with no settings recorded is not taken as the Edition's", r["same"] is False and len(calls) == 1)
r = TJ.edition_effect("IC_V4", as_run, {D1: OLD}, CAL, set(), A, B, boom, None)
check("TC-TRUST-0113", "a strategy without default settings: said, nothing replayed", r["views"] == {} and r["note"], r)

# ── TC-TRUST-0114: which legs count ──
print("which legs count")


def run_open(sid, a, b, by_day):
    return {"strategy_id": sid, "legs": [
        raw(D1, 100, 60, x_day=D2),                         # carried: counts on the session it was entered
        raw(D2, 100, None),                                 # still open
        raw(D3, 100, 70, x_day="2026-12-18"),               # closed after the window
        raw(D3, 50, 40, gross=1000.0, charges=120.0),       # the runner's own money (a folded wing)
        raw(D1, 5, 4, sym="SYNWING", synthetic=True)]}      # a synthetic contract never counts


r = TJ.edition_effect("IC_V4", as_run, {D1: OLD}, CAL, set(), A, B, run_open, NEW)
check("TC-TRUST-0114", "a carried leg counts on its entry session; open and later-closed legs are left out and counted",
      abs(r["views"]["ALL"]["edition"] - (net(100, 60) + 880.0)) < 0.02 and r["open"] == {"as_run": 0, "edition": 2}, r)
no_cal = TJ.edition_effect("IC_V4", as_run, {D1: OLD}, {}, set(), A, B, run_stub, NEW)["views"]["ALL"]
check("TC-TRUST-0114", "with no calendar the sessions are the days the as-run backtest entered", no_cal["sessions"] == 3, no_cal)

# ── TC-TRUST-0115: in a run ──
print("in a run")
ed = TJ._edition_cfg("VET_V1")
from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS as DSC  # noqa: E402
check("TC-TRUST-0115", "the Edition is the app's current default settings, as a copy",
      ed == DSC["VET_V1"] and ed is not DSC["VET_V1"] and all(TJ._edition_cfg(s) for s in ("IC_V2", "IC_V4", "TMA_V2", "TSG_V2"))
      and TJ._edition_cfg("NOPE_V9") is None)
kit = ROOT / "kit"
(kit / "db").mkdir(parents=True)
c = sqlite3.connect(kit / "db" / "app.db")
c.execute("""CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT,
  entry_price REAL, qty INT, buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT,
  state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT, exit_reason TEXT, created_at INT,
  trade_direction TEXT, group_id TEXT, trade_class TEXT)""")
for i, (d, x) in enumerate(((D1, 82.0), (D3, 91.0))):
    c.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (f"t{i}", "IC_V4", "L1", "NIFTY26D2225700CE", 1, ts(d, "09:20:04"), 100.5, 65, f"E{i}", 0, None, 0, "MANUAL",
               "CLOSED", ts(d, "15:15:03"), x, f"X{i}", "EOD", 0, "SHORT", f"g{i}", "L1"))
c.commit()
c.close()
rec = ROOT / "rec.db"
c = sqlite3.connect(rec)
c.execute("CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)")
c.commit()
c.close()
calls.clear()
out = TJ.analyse(kit, D1, D3, recorder=rec, cfg_by_sid={"IC_V4": {D1: OLD}}, edition=lambda sid: NEW,
                 replay=lambda sid, a, b, by_day: (run_stub(sid, a, b, by_day) if all(v is NEW for v in by_day.values())
                                                   else {"strategy_id": sid, "legs": [raw(D1, 100, 80), raw(D3, 100, 90)]}))
e = (out["summary"].get("edition") or {}).get("IC_V4") or {}
check("TC-TRUST-0115", "a run stores the Edition replay beside S and the gap",
      len(calls) == 1 and e.get("same") is False and e["views"]["ALL"]["sessions"] == 2
      and abs(e["views"]["ALL"]["as_run"] - (net(100, 80) + net(100, 90))) < 0.02
      and abs(e["views"]["ALL"]["edition"] - (net(100, 60) + net(100, 70))) < 0.02 and "IC_V4" in out["summary"]["G"], e)


def bad(sid, a, b, by_day):
    if all(v is NEW for v in by_day.values()):
        raise RuntimeError("x")
    return {"strategy_id": sid, "legs": [raw(D1, 100, 80), raw(D3, 100, 90)]}


out = TJ.analyse(kit, D1, D3, recorder=rec, cfg_by_sid={"IC_V4": {D1: OLD}}, edition=lambda sid: NEW, replay=bad)
check("TC-TRUST-0115", "an Edition replay that fails is noted and the other numbers stand",
      "IC_V4" not in out["summary"]["edition"] and "IC_V4" in out["summary"]["G"]
      and any("Edition replay failed" in n for n in out["notes"]), out["notes"])

shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for x in FAILS:
        print("  FAILED:", x)
    sys.exit(1)
print("ALL PASSED")
