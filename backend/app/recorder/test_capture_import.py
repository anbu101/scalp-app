# backend/app/recorder/test_capture_import.py
#
# ── CAPTURE_IMPORT_20261212 ── (TD-197) behavioural suite for the strategy-
# capture import into the recorder. Throw-away HOME with a synthetic corpus
# (spot only after the cutover, options before it), a recorder, dated
# instrument snapshots and tma2 / tma capture files. Every clock value is a
# real epoch built from an IST wall-clock time.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_capture_import.py

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

FAILS = []
PASSES = [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:300]}]")


TMP = tempfile.mkdtemp(prefix="capture_import_")
os.environ["HOME"] = TMP
IST = timezone(timedelta(hours=5, minutes=30))


def ts_of(d, hh, mm, ss=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=IST).timestamp())


from app.recorder import rec_db as RD                      # noqa: E402
from app.recorder import rec_pull as RP                    # noqa: E402
from app.recorder import rec_capture_import as CI          # noqa: E402
from app.backtest.util.nifty_symbol import build_nifty_symbol   # noqa: E402

check("throw-away HOME in force", str(RD.app_home()).startswith(TMP), RD.app_home())
HOME = RD.app_home()
MAIN = RD.main_db_path()
MAIN.parent.mkdir(parents=True, exist_ok=True)
SNAP = HOME / "state" / "instruments_history"
SNAP.mkdir(parents=True, exist_ok=True)

# Days (2026, Tuesday-expiry era, no NSE holidays): front expiry Tue 8 Sep
D_FULL = date(2026, 9, 2)        # full capture → clean
D_GAP = date(2026, 9, 3)         # 31-minute hole → partial
D_THIN = date(2026, 9, 4)        # only 2 strikes each side near ATM → partial (chain)
D_REC = date(2026, 9, 7)         # recorder holds two contracts already ('partial')
D_CLEAN = date(2026, 9, 8)       # recorder graded 'clean' → skipped whole
D_DHAN = date(2026, 9, 9)        # backtest.db holds option rows → skipped whole
D_OLD = date(2026, 8, 28)        # before the cutover → skipped
D_SUN = date(2026, 9, 6)         # Sunday → skipped
D_UNG = date(2026, 9, 10)        # recorder rows, no capture, no day_status (ungraded) — DEF-155
EXP = date(2026, 9, 8)
EXP2 = date(2026, 9, 15)
ATM = 23400
STRIKES = [ATM + 50 * k for k in range(-8, 9)]

# ── corpus: spot 09:15–15:29 every test day; options on D_DHAN (Dhan era rows)
c = sqlite3.connect(str(MAIN))
c.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
ins = f"INSERT INTO backtest_candles_1m ({RD.COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
for d in (D_FULL, D_GAP, D_THIN, D_REC, D_CLEAN, D_DHAN, D_OLD, D_UNG):
    for m in range(375):
        t = ts_of(d, 9, 15) + 60 * m
        px = ATM + 3 + (m % 7)
        c.execute(ins, (RD.SPOT_TOKEN, t, "NIFTY", RD.SPOT_SYMBOL, "SPOT", 0.0, "", px, px + 2, px - 2, px + 1, 0, 0))
c.execute(ins, (9_000_000_123, ts_of(D_DHAN, 9, 15), "NIFTY", build_nifty_symbol(EXP, ATM, "CE"), "CE", ATM,
                EXP.isoformat(), 100, 101, 99, 100, 0, 0))
c.commit()
c.close()


def sha_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


# ── snapshots: one dated file before the test days (look-back) and one on D_REC
def tok(sym):
    return 10_000_000 + int(hashlib.sha1(sym.encode()).hexdigest()[:6], 16)


def write_snapshot(d, expiries, skip=()):
    with open(SNAP / f"NFO_{d.isoformat()}.csv", "w") as fh:
        fh.write("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,"
                 "instrument_type,segment,exchange\n")
        fh.write(f"17512194,1,NIFTY26SEPFUT,NIFTY,0.0,2026-09-29,0.0,0.1,65,FUT,NFO-FUT,NFO\n")
        for e in expiries:
            for k in STRIKES:
                for t in ("CE", "PE"):
                    s = build_nifty_symbol(e, k, t)
                    if s in skip:
                        continue
                    fh.write(f"{tok(s)},1,{s},NIFTY,0.0,{e.isoformat()},{k}.0,0.05,65,{t},NFO-OPT,NFO\n")


UNKNOWN = build_nifty_symbol(EXP, ATM + 400, "PE")
write_snapshot(date(2026, 9, 1), [EXP, EXP2], skip={UNKNOWN})


# ── captures
def bar(sym, t, base):
    return {"sym": sym, "ts": t, "open": base, "high": base + 1, "low": base - 1, "close": base + 0.5}


def write_capture(sub, d, strikes, minutes, *, extra=(), price=50.0):
    p = HOME / sub
    p.mkdir(exist_ok=True)
    with open(p / f"{d.isoformat()}.jsonl", "a") as fh:
        for m in minutes:
            t = ts_of(d, 9, 15) + 60 * m
            fh.write(json.dumps({"sym": "SPOT", "ts": t, "open": ATM, "high": ATM, "low": ATM, "close": ATM}) + "\n")
            for k in strikes:
                for ty in ("CE", "PE"):
                    fh.write(json.dumps(bar(build_nifty_symbol(EXP, k, ty), t, price)) + "\n")
        for e in extra:
            fh.write((e if isinstance(e, str) else json.dumps(e)) + "\n")


ALL = range(375)
CE0 = build_nifty_symbol(EXP, ATM, "CE")
PE0 = build_nifty_symbol(EXP, ATM, "PE")
junk = [
    "not json",
    bar(CE0, ts_of(D_FULL, 9, 0), 50.0),                       # pre-open
    bar(CE0, ts_of(D_FULL, 15, 30), 50.0),                     # after the last bar
    bar(CE0, ts_of(D_FULL, 10, 0, 30), 50.0),                  # not a minute start
    {"sym": PE0, "ts": ts_of(D_FULL, 9, 20), "open": 5, "high": 4, "low": 3, "close": 5},   # high < open
    bar(UNKNOWN, ts_of(D_FULL, 9, 20), 9.0),                   # in no snapshot
]
write_capture("tma2_capture", D_FULL, STRIKES, [m for m in ALL if m != 100], extra=junk, price=50.0)
write_capture("tma_capture", D_FULL, [ATM], ALL, price=77.0)  # fills minute 100; loses every shared minute
write_capture("tma2_capture", D_GAP, STRIKES, [m for m in ALL if not (214 <= m < 245)])
write_capture("tma2_capture", D_THIN, [ATM - 200, ATM + 200, ATM + 250], ALL)
write_capture("tma2_capture", D_REC, STRIKES, ALL)
write_capture("tma2_capture", D_CLEAN, STRIKES, ALL)
write_capture("tma2_capture", D_DHAN, STRIKES, ALL)
write_capture("tma2_capture", D_OLD, STRIKES, ALL)
write_capture("tma2_capture", D_SUN, STRIKES, ALL)

# ── recorder: D_REC partial with two contracts from Kite; D_CLEAN clean
rc = RD.connect()
REC_SYM = build_nifty_symbol(EXP, ATM + 50, "CE")
REC_PE = build_nifty_symbol(EXP, ATM + 50, "PE")
for m in ALL:
    t = ts_of(D_REC, 9, 15) + 60 * m
    rc.execute(ins, (555, t, "NIFTY", REC_SYM, "CE", float(ATM + 50), EXP.isoformat(), 11.0, 12.0, 10.0, 11.5, 900, 100))
    rc.execute(ins, (556, t, "NIFTY", REC_PE, "PE", float(ATM + 50), EXP.isoformat(), 21.0, 22.0, 20.0, 21.5, 900, 100))
for m in ALL:
    rc.execute(ins, (557, ts_of(D_UNG, 9, 15) + 60 * m, "NIFTY", build_nifty_symbol(EXP2, ATM, "CE"),
                     "CE", float(ATM), EXP2.isoformat(), 31.0, 32.0, 30.0, 31.5, 900, 100))
REC_NOTE = "week expiry 2026-09-08: only 1 CE / 1 PE of the 11 strikes 23150–23650 (09:15 ATM ±5) recorded — chain incomplete"
rc.execute("INSERT INTO day_status (day, band_n, pulled_n, lost_n, error_n, bars, spot_bars, completeness, quality, "
           "last_pull_at, final_at, attempts, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (D_REC.isoformat(), 40, 2, 38, 0, 750, 375, 0.05, "partial", 111, 111, 1,
            json.dumps(["lost contracts", REC_NOTE])))
rc.execute("INSERT INTO day_status (day, band_n, pulled_n, lost_n, error_n, bars, spot_bars, completeness, quality, "
           "last_pull_at, final_at, attempts, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
           (D_CLEAN.isoformat(), 300, 300, 0, 0, 100000, 375, 0.95, "clean", 222, 222, 1, None))
rc.commit()
REC_PREV = dict(zip(CI._STATUS_KEYS, rc.execute(f"SELECT {', '.join(CI._STATUS_KEYS)} FROM day_status WHERE day=?",
                                                (D_REC.isoformat(),)).fetchone()))
rc.close()


def rec():
    return sqlite3.connect(str(RD.db_path()))


def rows_for(conn, sym, d):
    ds = RP.day_start(d)
    return conn.execute("SELECT ts, open, high, low, close, instrument_token, expiry, strike, instrument_type, volume "
                        "FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<? ORDER BY ts",
                        (sym, ds, ds + 86400)).fetchall()


def status(conn, d):
    r = conn.execute(f"SELECT {', '.join(CI._STATUS_KEYS)} FROM day_status WHERE day=?", (d.isoformat(),)).fetchone()
    return dict(zip(CI._STATUS_KEYS, r)) if r else None


MAIN_SHA = sha_file(MAIN)
NOW = ts_of(date(2026, 12, 12), 10, 0)
RP.now_ts = lambda: NOW

print("── CAPTURE_IMPORT_20261212: dry run")
c0 = rec()
n0 = c0.execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0]
c0.close()
res = CI.run(dry_run=True)
c0 = rec()
check("TC-REC-0137 a dry run reports what it would import and writes nothing",
      c0.execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0] == n0
      and res["summary"]["rows"] > 0 and status(c0, D_FULL) is None, res["summary"])
c0.close()

print("── import")
res = CI.run()
by = {r["day"]: r for r in res["days"]}
c1 = rec()
full_rows = rows_for(c1, CE0, D_FULL)
check("TC-REC-0138 a full capture day is imported with token, expiry and strike from the dated snapshot (look-back)",
      len(full_rows) == 375 and full_rows[0][5] == tok(CE0) and full_rows[0][6] == EXP.isoformat()
      and full_rows[0][7] == float(ATM) and full_rows[0][8] == "CE" and full_rows[0][9] == 0, full_rows[:1])
st = status(c1, D_FULL)
check("TC-REC-0139 the full day is graded 'clean' (spot 375, chain present, 374 of 375 minutes: the one minute only "
      "tma_capture filled has 2 of 22 core contracts) and says where it came from",
      st and st["quality"] == "clean" and st["final_at"] == NOW and CI.SOURCE_NOTE in (st["notes"] or "")
      and by[D_FULL.isoformat()].get("covered_minutes") == 374, (st, by.get(D_FULL.isoformat())))
first_ts = {r[0] for r in full_rows}
check("TC-REC-0140 only 09:15–15:29 minute-start bars with sane OHLC are kept (pre-open, 15:30, :30 s, high<open dropped)",
      min(first_ts) == ts_of(D_FULL, 9, 15) and max(first_ts) == ts_of(D_FULL, 15, 29)
      and all(t % 60 == 0 for t in first_ts)
      and rows_for(c1, PE0, D_FULL)[5][1:5] == (50.0, 51.0, 49.0, 50.5)
      and by[D_FULL.isoformat()]["dropped"] == {"bad_line": 1, "outside_session": 2, "not_minute": 1, "bad_ohlc": 1},
      by[D_FULL.isoformat()].get("dropped"))
m100 = [r for r in full_rows if r[0] == ts_of(D_FULL, 9, 15) + 6000]
check("TC-REC-0141 tma2_capture wins a shared minute; tma_capture fills the minute tma2 lacks",
      full_rows[0][1] == 50.0 and m100 and m100[0][1] == 77.0, (full_rows[0], m100))
check("TC-REC-0142 a contract in no snapshot is skipped and counted, never invented",
      rows_for(c1, UNKNOWN, D_FULL) == [] and by[D_FULL.isoformat()]["unknown"] == 1, by[D_FULL.isoformat()])
st = status(c1, D_GAP)
check("TC-REC-0143 a 31-minute hole makes the day 'partial' with a note naming 12:49 (31 min)",
      st and st["quality"] == "partial" and "12:49 (31 min)" in (st["notes"] or ""), st)
st = status(c1, D_THIN)
check("TC-REC-0144 a thin chain around the 09:15 ATM makes the day 'partial' with the chain note",
      st and st["quality"] == "partial" and "chain incomplete" in (st["notes"] or ""), st)
rec_rows = rows_for(c1, REC_PE, D_REC)
st = status(c1, D_REC)
check("TC-REC-0145 a contract-day the recorder holds is left exactly as Kite wrote it; the rest of the day is imported",
      len(rec_rows) == 375 and rec_rows[0][1:5] == (21.0, 22.0, 20.0, 21.5) and rec_rows[0][5] == 556
      and rec_rows[0][9] == 900 and by[D_REC.isoformat()]["recorder_already"] == 2
      and len(rows_for(c1, CE0, D_REC)) == 375, (rec_rows[:1], by.get(D_REC.isoformat())))
check("TC-REC-0146 the recorder's partial day is re-graded with the import: 'clean', counters kept, its chain note replaced",
      st["quality"] == "clean" and st["band_n"] == 40 and st["lost_n"] == 38 and st["final_at"] == 111
      and "lost contracts" in st["notes"] and "chain incomplete" not in st["notes"]
      and CI.SOURCE_NOTE in st["notes"], st)
check("TC-REC-0147 a day the recorder graded 'clean' is skipped whole",
      rows_for(c1, CE0, D_CLEAN) == [] and "clean" in by[D_CLEAN.isoformat()].get("skipped", "")
      and status(c1, D_CLEAN)["quality"] == "clean", by.get(D_CLEAN.isoformat()))
check("TC-REC-0148 a day backtest.db holds option rows for is skipped whole; backtest.db is never written",
      rows_for(c1, CE0, D_DHAN) == [] and "backtest.db" in by[D_DHAN.isoformat()].get("skipped", "")
      and sha_file(MAIN) == MAIN_SHA, by.get(D_DHAN.isoformat()))
check("TC-REC-0149 days before the cutover and non-trading days are not imported",
      rows_for(c1, CE0, D_OLD) == [] and rows_for(c1, CE0, D_SUN) == []
      and D_OLD.isoformat() not in by and by[D_SUN.isoformat()].get("skipped") == "not a trading day"
      and status(c1, D_SUN) is None and CI.run(date(2026, 8, 1), date(2026, 8, 31))["summary"]["days"] == 0,
      sorted(by))
snap1 = {d: status(c1, d) for d in (D_FULL, D_GAP, D_THIN, D_REC)}
n1 = c1.execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0]
c1.close()

print("── re-run")
res2 = CI.run()
c2 = rec()
check("TC-REC-0150 a second run adds nothing and leaves every day_status as it was",
      res2["summary"]["rows"] == 0 and c2.execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0] == n1
      and all(status(c2, d) == snap1[d] for d in snap1), res2["summary"])
c2.close()

print("── what a recorded-data backtest keeps")
try:
    from app.backtest.queue_worker import _drop_partial_days
    fd, pack = tempfile.mkstemp(suffix=".db", dir=TMP)
    os.close(fd)
    p = sqlite3.connect(pack)
    p.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
    src = rec()
    p.executemany(ins, src.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m").fetchall())
    src.close()
    p.commit()
    p.close()
    dropped = _drop_partial_days(pack)
    p = sqlite3.connect(pack)
    kept = {r[0] for r in p.execute("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') FROM "
                                    "backtest_candles_1m WHERE instrument_type IN ('CE','PE')")}
    p.close()
    check("TC-REC-0151 recorded-data backtests keep the clean imported days and drop the partial ones",
          {D_FULL.isoformat(), D_REC.isoformat()} <= kept and D_GAP.isoformat() not in kept
          and D_THIN.isoformat() not in kept and {D_GAP.isoformat(), D_THIN.isoformat()} <= set(dropped),
          (sorted(kept), dropped))
    check("TC-REC-0153 a post-cutover day with option rows but no day_status (never graded) is dropped too (DEF-155)",
          D_UNG.isoformat() not in kept and D_UNG.isoformat() in dropped and status(rec(), D_UNG) is None,
          (sorted(kept), dropped))
except ImportError as e:
    check("TC-REC-0151 recorded-data backtests keep the clean imported days and drop the partial ones", False, e)

print("── remove")
out = CI.remove()
c3 = rec()
st = status(c3, D_REC)
check("TC-REC-0152 remove() deletes exactly the imported rows, restores the recorder's day_status, drops created rows",
      out["ok"] and c3.execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0] == n0
      and len(rows_for(c3, REC_PE, D_REC)) == 375 and rows_for(c3, CE0, D_FULL) == []
      and st == REC_PREV and status(c3, D_FULL) is None and status(c3, D_CLEAN)["quality"] == "clean"
      and c3.execute("SELECT COUNT(*) FROM capture_import").fetchone()[0] == 0, (out, st))
c3.close()

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL CAPTURE_IMPORT CHECKS PASSED")
shutil.rmtree(TMP, ignore_errors=True)
