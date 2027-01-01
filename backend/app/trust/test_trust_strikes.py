#!/usr/bin/env python3
# backend/app/trust/test_trust_strikes.py — ── ENTRY_ON_TIME_20270101 ── (TD-298) TC-TRUST-0134…0137
#
# Analytics → Trust: how many of the legs on another strike were only a tie at the premium cap, or had the backtest's strike
# not free on the account, and their ₹. Worked out from the machine's own pick records and the recorder's candles, with the parity
# report's own rule. Throw-away folder; no network.
#
#   python3 backend/app/trust/test_trust_strikes.py
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="trust_strikes_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.engine import pick_record as PR  # noqa: E402
from app.recorder import rec_db as RD  # noqa: E402
from app.trust import trust_job as TJ  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]
DAY, NEXT = "2026-12-23", "2026-12-24"


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:600]}")


def ts(day, hms):
    return int(datetime.fromisoformat(f"{day} {hms}").replace(tzinfo=IST).timestamp())


S = lambda k, t: f"NIFTY26DEC{k}{t}"                                  # noqa: E731
# the recorder's candles: (contract, minute, open, close)
CANDLES = [(S(25300, "PE"), "09:15", 119.0, 119.6), (S(25250, "PE"), "09:15", 96.0, 97.0),        # Tigris 2, cap 120: 119.60, then 121.20
           (S(24350, "PE"), "09:15", 3.4, 3.55), (S(24300, "PE"), "09:15", 3.0, 3.10),            # its wing, cap 3.50: 3.55, then 3.45
           (S(25550, "CE"), "12:43", 115.85, 116.4), (S(25600, "CE"), "12:43", 92.0, 92.7),       # Icefield's adjustment buy
           (S(25700, "CE"), "09:17", 60.0, 61.0), (S(25750, "CE"), "09:17", 50.0, 51.0)]
REC = ROOT / "NIFTY.db"
c = sqlite3.connect(REC)
c.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
for n, (sym, hm, o, cl) in enumerate(CANDLES, 1):
    c.execute(f"INSERT INTO backtest_candles_1m ({RD.COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (n, ts(DAY, hm + ":00"), "NIFTY", sym, sym[-2:], float(sym[-7:-2]), "2026-12-29", o, max(o, cl), min(o, cl), cl, 10, 10))
c.commit()
c.close()
PICKS = ROOT / "picks"
PR.root = lambda: PICKS
PR.note("TSG_V2", "LIVE", "ENTRY", "L2", "SELL", "PE", 120, S(25250, "PE"), [(S(25300, "PE"), 121.2), (S(25250, "PE"), 98.0)], now=ts(DAY, "09:16:01"))
PR.note("TSG_V2", "LIVE", "ENTRY", "L4", "BUY", "PE", 3.5, S(24350, "PE"), [(S(24350, "PE"), 3.45), (S(24300, "PE"), 3.0)], now=ts(DAY, "09:16:01"))
PR.note("IC_V4", "LIVE", "ADJ", "L1A", "BUY", "CE", 120, S(25600, "CE"), [(S(25550, "CE"), 115.9), (S(25600, "CE"), 92.1)], now=ts(DAY, "12:43:45"))


def pair(sid, bt, live, at, bt_px, live_px, rupees, line="contract", days=DAY, **kw):
    return {"strategy": sid, "line": line, "bt_symbol": bt, "live_symbol": live, "bt_entry": f"{DAY} {at}:00", "live_entry": f"{DAY} {at}:00",
            "bt_entry_px": bt_px, "live_entry_px": live_px, "contract": rupees, "days": days, **kw}


def pairs():
    return [pair("TSG_V2", S(25300, "PE"), S(25250, "PE"), "09:16", 119.6, 97.1, 396.5),
            pair("TSG_V2", S(24300, "PE"), S(24350, "PE"), "09:16", 3.10, 3.60, -9.75, days=f"{DAY};{NEXT}"),
            pair("IC_V4", S(25550, "CE"), S(25600, "CE"), "12:43", 115.85, 92.1, 695.5),
            pair("IC_V4", S(25700, "CE"), S(25750, "CE"), "09:18", 61.0, 50.5, -40.0),           # no record: cannot be told
            pair("IC_V4", S(25550, "CE"), S(25550, "CE"), "12:43", 115.85, 116.0, 5.0, line="path"),
            pair("VET_V1", S(25300, "PE"), S(25250, "PE"), "09:16", 119.6, 97.1, 1456.0)]


print("legs on another strike")
p = pairs()
o = TJ.other_strikes(p, PICKS, REC)
check("TC-TRUST-0134", "Tigris 2: both were ties at the cap, one each way; their ₹ are added up",
      o["TSG_V2"]["ALL"] == {"n": 2, "rs": 386.75, "ties": 2, "ties_rs": 386.75, "blocked": 0, "blocked_rs": 0.0}, o)
check("TC-TRUST-0134", "Icefield: one strike that was not free, one that cannot be told; a leg on the same strike is not counted, and the total is the table's",
      o["IC_V4"]["ALL"] == {"n": 2, "rs": 655.5, "ties": 0, "ties_rs": 0.0, "blocked": 1, "blocked_rs": 695.5}, o)
check("TC-TRUST-0135", "Velvet chooses its short by the distance from the index: counted, never called a tie", o["VET_V1"]["ALL"]["n"] == 1 and o["VET_V1"]["ALL"]["ties"] == 0, o.get("VET_V1"))
check("TC-TRUST-0135", "every pair keeps what it was", [x.get("cap_tie") for x in p] == ["yes", "yes", "blocked", "", None, ""], [x.get("cap_tie") for x in p])
cal = {(DAY, "TSG_V2"): {"clean": "Y"}, (NEXT, "TSG_V2"): {"clean": "N"}, (DAY, "IC_V4"): {"clean": "Y"}}
o = TJ.other_strikes(pairs(), PICKS, REC, None, {(DAY, "IC_V4")}, cal)
check("TC-TRUST-0136", "the three views are those of the table above it: a trade that touched a day that is not clean, or a kill-button day, is left out",
      o["TSG_V2"]["CLEAN"]["n"] == 1 and o["TSG_V2"]["EXCL_KILL"]["n"] == 2 and set(o["IC_V4"]) == {"ALL"}, o)
o = TJ.other_strikes([pair("IC_V4", S(25750, "CE"), S(25700, "CE"), "09:18", 51.0, 59.0, 12.0)], PICKS, REC)
check("TC-TRUST-0135", "no record of what the app saw, but the backtest passed over the strike at 61 that the app took at 59: counted as a tie", o["IC_V4"]["ALL"] == {"n": 1, "rs": 12.0, "ties": 1, "ties_rs": 12.0, "blocked": 0, "blocked_rs": 0.0}, o)
check("TC-TRUST-0137", "no leg on another strike: nothing is read, nothing is said", TJ.other_strikes([pair("IC_V4", "A", "A", "09:18", 1, 1, 0, line="path")], "/no/such", "/no/such.db") == {})
broken = pairs()
broken[0]["live_entry"] = "?"
o = TJ.other_strikes(broken, ROOT / "no-picks", REC)
check("TC-TRUST-0137", "no pick records (an older machine) and a row that cannot be read: counted, not told, no error",
      o["TSG_V2"]["ALL"]["n"] == 2 and o["TSG_V2"]["ALL"]["blocked"] == 0 and o["IC_V4"]["ALL"]["blocked"] == 0, o)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", *FAILS, sep="\n  ")
    sys.exit(1)
