# backend/app/parity/test_parity_recheck.py
#
# ── PARITY_RECHECK_20261202 ── IC_V2 parity on Dhivakar's Mac, 16 Nov–1 Dec 2026:
#   DEF-126 a replay spanning days uses each day's own opening config
#   DEF-127 stored results are re-run when the app legs they compared change
#   DEF-128 earlier sessions with a final pull but no result are compared
#   + app_legs reads a past day as of its END (a later-closed leg is open on d)
# Throw-away HOME; replay / day pack stubbed (the runners are covered by test_parity.py).
#   cd backend && PYTHONPATH=$PWD python3 app/parity/test_parity_recheck.py
import json
import os
import sys
import tempfile
from datetime import date

TMP = tempfile.mkdtemp(prefix="parity_recheck_")
os.environ["HOME"] = TMP
from app.recorder import rec_db as RD                     # noqa: E402
from app.parity import parity_core as PC                  # noqa: E402
import app.api.fleet_today_routes as F                    # noqa: E402

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


def T(y, m, d, hh=0, mm=0, ss=0):
    return PC.day_start(date(y, m, d)) + hh * 3600 + mm * 60 + ss


D13, D16, D17 = date(2026, 11, 13), date(2026, 11, 16), date(2026, 11, 17)
check("throw-away HOME in force", str(RD.db_path()).startswith(TMP), RD.db_path())


def raw(sym, short, et, xt, ex, reason, qty=195, book="LIVE", entry=96.9, open_=False):
    return {"symbol": sym, "short": short, "qty": qty, "entry_ts": et, "exit_ts": xt, "entry": entry,
            "exit": ex, "reason": reason, "book": book, "open": open_}


# 13 Nov: short 24950PE carried over the weekend, closed 16 Nov 09:16 at 19.3 (corrected row)
PE13 = raw("NIFTY26N1724950PE", True, T(2026, 11, 13, 9, 18, 14), T(2026, 11, 16, 9, 16, 4), 19.3, "NEXT_OPEN")
# same leg as stored on 16 Nov 15:50: a phantom BROKER_EXIT on Sat 14 Nov 05:00 at its entry price
PE13_PHANTOM = dict(PE13, exit_ts=T(2026, 11, 14, 5, 0, 10), exit=96.9, reason="BROKER_EXIT")
CE16 = raw("NIFTY26N1725300CE", True, T(2026, 11, 16, 9, 18, 5), T(2026, 11, 16, 9, 53, 9), 124.4, "SL",
           qty=65, entry=87.4)
RAW = []
F._legs_for = lambda sid, warns: [dict(x) for x in RAW]

print("── app_legs reads a past day as of its end")
RAW[:] = [PE13, CE16]
legs13, _ = PC.app_legs("IC_V2", D13)
pe = [l for l in legs13 if l["symbol"].endswith("24950PE")]
check("TC-PAR-0147 a leg closed on a LATER day is open at the end of the day it was entered",
      pe and pe[0]["open"] and pe[0]["exit_ts"] is None and pe[0]["exit"] is None and pe[0]["reason"] is None, pe)
check("TC-PAR-0148 …and on the day it closed it is a closed leg with its real exit",
      [(l["open"], l["exit"], l["reason"]) for l in PC.app_legs("IC_V2", D16)[0] if l["symbol"].endswith("24950PE")]
      == [(False, 19.3, "NEXT_OPEN")])
check("TC-PAR-0149 a leg entered after the day is not part of it",
      not [l for l in legs13 if l["symbol"].endswith("25300CE")], legs13)
check("TC-PAR-0150 the store's legs passed in (raw=, one read for many days) give the same legs as a fresh read",
      PC.app_legs("IC_V2", D16, raw=[dict(x) for x in RAW])[0] == PC.app_legs("IC_V2", D16)[0])

print("── leg fingerprint")
a, _ = PC.app_legs("IC_V2", D16)
check("TC-PAR-0151 the fingerprint does not depend on the order of the legs",
      PC.leg_fp(a) == PC.leg_fp(list(reversed(a))))
RAW[:] = [PE13_PHANTOM, CE16]
b, _ = PC.app_legs("IC_V2", D16)
check("TC-PAR-0152 a corrected trade row (phantom BROKER_EXIT → real NEXT_OPEN exit) changes it",
      PC.leg_fp(a) != PC.leg_fp(b), (a, b))
rows = [{"status": "MATCHED", "bt": {}, "app": dict(x, entry_hhmm="09:18")} for x in b]
check("TC-PAR-0153 a result stored before PARITY_RECHECK gets its fingerprint from the app side of its rows",
      PC.stored_fp({"ok": True, "rows": rows}) == PC.leg_fp(b))
check("TC-PAR-0154 an error result stored before PARITY_RECHECK cannot be told → None (never re-run)",
      PC.stored_fp({"ok": False, "error": "no option data"}) is None)

print("── each replayed day uses its own opening config (DEF-126)")
c = RD.connect()
for day, lots in (("2026-11-13", 3), ("2026-11-16", 1)):
    c.execute("INSERT INTO session_config (day, strategy_id, mode, degraded, config_json, config_hash, captured_at) "
              "VALUES (?,?,?,?,?,?,?)", (day, "IC_V2", "LIVE", 0, json.dumps({"legs": [{"lots": lots}]}), "h",
                                         PC.day_start(date.fromisoformat(day)) + 9 * 3600 + 14 * 60))
c.execute("INSERT INTO config_changes (ts, strategy_id, mode, config_json, config_hash, source) VALUES (?,?,?,?,?,?)",
          (T(2026, 11, 16, 7, 15, 52), "IC_V2", "LIVE", json.dumps({"legs": [{"lots": 1}]}), "x", "save"))
c.commit()
c.close()
cfg13, _ = PC.config_for(D13, "IC_V2", until=D16)
notes = []
variants, day_var = PC._day_variants("IC_V2", D13, D16, cfg13, PC.to_runner_config("IC_V2", cfg13, D13)[0], notes)
check("TC-PAR-0155 13 Nov (3 lots) → 16 Nov (1 lot): two configs, 16 Nov uses the second",
      [v["legs"][0]["lots"] for v in variants] == [3, 1] and day_var == {"2026-11-16": 1}, (variants, day_var))
variants, day_var = PC._day_variants("IC_V2", D16, D17, {"legs": [{"lots": 1}]}, {"legs": [{"lots": 1}]}, [])
check("TC-PAR-0156 a day with no snapshot keeps the config of the day before (one replay)",
      len(variants) == 1 and day_var == {"2026-11-17": 0}, (variants, day_var))

seen_cfgs = []


def fake_replay(sid, d, pack, cfg, d_from=None, summary_out=None):
    """The runner trades at the config's lots: one leg per replayed day."""
    q = 65 * cfg["legs"][0]["lots"]
    seen_cfgs.append(cfg["legs"][0]["lots"])
    return [{"symbol": "NIFTY26N1724950PE", "side": "SELL", "type": "PE", "strike": 24950.0, "qty": q,
             "entry_ts": T(2026, 11, 13, 9, 18), "exit_ts": T(2026, 11, 16, 9, 16), "entry": 94.5, "exit": 20.05,
             "reason": "NEXT_OPEN", "synthetic": False, "wing_modelled": False},
            {"symbol": "NIFTY26N1725300CE", "side": "SELL", "type": "CE", "strike": 25300.0, "qty": q,
             "entry_ts": T(2026, 11, 16, 9, 18), "exit_ts": T(2026, 11, 16, 9, 46), "entry": 83.6, "exit": 118.71,
             "reason": "SL", "synthetic": False, "wing_modelled": False}]


def fake_pack(d, main_path=None, d_from=None, **k):
    p = os.path.join(TMP, "pack.db")
    open(p, "w").close()
    return p, {"day_spot_bars": 375, "option_rows": 10, "special_days": []}


PC.replay, PC.build_pack = fake_replay, fake_pack
RAW[:] = [PE13, CE16]
r = PC.run_day("IC_V2", D16, "LIVE")
q = {row["bt"]["symbol"][-7:]: row["bt"]["qty"] for row in r.get("rows", []) if row.get("bt")}
check("TC-PAR-0157 16 Nov replayed from 13 Nov: the carried leg keeps 13 Nov's 3 lots, 16 Nov's leg is on 1 lot",
      r.get("ok") and q == {"24950PE": 195, "25300CE": 65} and sorted(seen_cfgs) == [1, 3], (r.get("error"), q, seen_cfgs))
check("TC-PAR-0158 …no size difference is reported and the carried leg is matched (was '1 missed')",
      r["summary"]["size_differs"] == 0 and r["summary"]["missed"] == 0, r["summary"])
nn = " ".join(r["notes"])
check("TC-PAR-0159 …the notes say each day used its own config (not '13 Nov's config throughout')",
      "legs entered on 2026-11-16 are replayed with that day's own opening config (2 replays)" in nn
      and "opening config throughout" not in nn, r["notes"])
check("TC-PAR-0160 the result carries the fingerprint of the app legs it compared",
      r.get("app_fp") == PC.leg_fp([l for l in PC.app_legs("IC_V2", D16)[0] if l["book"] == "LIVE"]))

print("── stored results are re-run when the trades change (DEF-127)")
from app.license import license_state as LS                # noqa: E402
LS.ui_level = lambda: "admin"
SENT = []
PC._notify = lambda text: SENT.append(text)
RUNS = []
_real_run = PC.run_day


def spy_run(sid, d, book="PAPER", main_path=None):
    RUNS.append((sid, d.isoformat(), book))
    return _real_run(sid, d, book, main_path)


PC.run_day = spy_run
RAW[:] = [PE13_PHANTOM, CE16]                              # what the 16 Nov 15:50 run saw
old = PC.run_day("IC_V2", D16, "LIVE")
old.pop("app_fp")                                          # stored before PARITY_RECHECK: no fingerprint
PC.store(old, "daily")
check("setup: the stored 16 Nov result reads the phantom exit as '1 missed'",
      PC.load("2026-11-16", "IC_V2", "LIVE")["summary"]["missed"] == 1, old["summary"])
RUNS.clear()
check("TC-PAR-0161 nothing changed since → no re-run", PC.recheck(D17) == [] and RUNS == [], RUNS)
RAW[:] = [PE13, CE16]                                      # the recon corrected the row
out = PC.recheck(D17)
st = PC.load("2026-11-16", "IC_V2", "LIVE")
check("TC-PAR-0162 the corrected row → 16 Nov is re-run, stored as 'recheck', and now reads matched",
      RUNS == [("IC_V2", "2026-11-16", "LIVE")] and st["stored_source"] == "recheck"
      and st["summary"]["missed"] == 0 and st.get("app_fp"), (RUNS, st.get("stored_source"), st.get("summary")))
check("TC-PAR-0163 …with a line naming the day", out and out[0].startswith("16 Nov · Icarus (live)")
      and "re-run" in out[0], out)
RUNS.clear()
check("TC-PAR-0164 a second check right after does nothing (the stored fingerprint now matches)",
      PC.recheck(D17) == [] and RUNS == [], RUNS)
PC.store({"ok": False, "strategy_id": "IC_V2", "day": "2026-11-13", "book": "LIVE", "error": "no option data"}, "daily")
RAW[:] = [PE13, CE16, raw("NIFTY26N1725600CE", True, T(2026, 11, 12, 9, 18), T(2026, 11, 13, 9, 16), 35.5, "NEXT_OPEN")]
RUNS.clear()
PC.recheck(D17)
check("TC-PAR-0165 an old error result with no fingerprint is left alone", ("IC_V2", "2026-11-13", "LIVE") not in RUNS, RUNS)
check("TC-PAR-0166 today and days older than LOOKBACK_DAYS are never re-checked",
      all(PC.date.fromisoformat(x[1]) < D17 for x in RUNS)
      and PC._earlier_days(date(2026, 12, 2))[0] >= date(2026, 11, 22)
      and date(2026, 12, 2) not in PC._earlier_days(date(2026, 12, 2)))

print("── earlier sessions with no result are compared (DEF-128)")
c = RD.connect()
c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,?)",
          ("2026-11-23", "partial", T(2026, 11, 25, 7, 32)))
c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,?)", ("2026-11-20", "clean", None))
c.commit()
c.close()
DR = []
_real_daily = PC.daily_run
PC.daily_run = lambda d, source="daily": DR.append((d.isoformat(), source)) or [f"Icarus (live) ✓ 5/5"]
out = PC.catch_up(date(2026, 11, 25))
check("TC-PAR-0167 23 Nov (final pull on 25 Nov 07:32, no result) is compared on 25 Nov as 'catchup'",
      DR == [("2026-11-23", "catchup")] and out == ["23 Nov · Icarus (live) ✓ 5/5"], (DR, out))
check("TC-PAR-0168 a day without a final pull, or with a stored result (16 Nov), is not",
      not any(x[0] in ("2026-11-20", "2026-11-16") for x in DR), DR)
DR.clear()
PC.catch_up(date(2026, 12, 9))
check("TC-PAR-0169 a session older than LOOKBACK_DAYS is not caught up", DR == [], DR)

print("── the daily job")
c = RD.connect()
c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,?)",
          ("2026-11-25", "clean", T(2026, 11, 25, 15, 40)))
c.commit()
c.close()
PC.daily_run = _real_daily
PC.store({"ok": True, "strategy_id": "IC_V2", "day": "2026-11-23", "book": "LIVE", "rows": [],
          "summary": {"verdict": "no trades on either side"}}, "catchup")
PC.store({"ok": True, "strategy_id": "IC_V2", "day": "2026-11-25", "book": "LIVE", "rows": [],
          "summary": {"verdict": "no trades on either side"}}, "daily")
SENT.clear()
RUNS.clear()
check("TC-PAR-0170 today done and nothing earlier to do → None, no message (the 16:10 retry stays quiet)",
      PC.parity_daily_job(T(2026, 11, 25, 16, 10)) is None and not SENT and not RUNS, (SENT, RUNS))
RAW[:] = [PE13_PHANTOM, CE16]                              # a later correction the other way
lines = PC.parity_daily_job(T(2026, 11, 25, 16, 10))
check("TC-PAR-0171 …a corrected earlier day → re-run, one 'earlier days' message, the lines returned",
      lines and any(x.startswith("16 Nov") for x in lines) and len(SENT) == 1
      and SENT[0].startswith("🧪 Parity · earlier days"), (lines, SENT))
LS.ui_level = lambda: "standard"
check("TC-PAR-0172 not admin → nothing at all", PC.parity_daily_job(T(2026, 11, 25, 16, 10)) is None)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL PARITY RECHECK CHECKS PASSED")
