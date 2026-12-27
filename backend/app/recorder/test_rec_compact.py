# backend/app/recorder/test_rec_compact.py
# ── REC_COMPACT_20261227 ── (TD-378) TC-REC-0206…0229
# The recorder's file in the smaller format: a new file starts in it, the recorder stores the same
# candles and grades in it, an older file is changed once (copy kept, every day checked against the
# copy), and nothing that reads the file gives a different answer afterwards.
# Hermetic: HOME is a temp folder, a made-up Kite serves a synthetic NIFTY history, no keep-awake
# helper, no Telegram. Every clock value is a real epoch built from an India wall-clock time.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_rec_compact.py
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="rec_compact_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")
for _k in ("SCALP_RECORDER", "SCALP_SUPERVISED", "SCALP_REC_NEW_FORMAT"):
    os.environ.pop(_k, None)

import app.backtest.backfill.kite_backfill as KB         # noqa: E402
KB.THROTTLE_S = 0.0
from app.backtest.util import compact_store as CS        # noqa: E402
from app.backtest.util import day_source as DS           # noqa: E402
from app.backtest.replay.replay_synth import build       # noqa: E402
from app.event_bus.audit_logger import audit_muted       # noqa: E402
from app.recorder import rec_compact as RC               # noqa: E402
from app.recorder import rec_db as RD                    # noqa: E402
from app.recorder import rec_jobs as RJ                  # noqa: E402
from app.recorder import rec_pull as RP                  # noqa: E402

assert str(RD.db_path()).startswith(HOME), RD.db_path()
IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []
SAID = []
RJ._audit = lambda m: SAID.append(m)
RC._audit = lambda m: SAID.append(m)
RJ.is_admin = lambda: True
RJ.ensure_awake = lambda *a, **k: False
REC = RD.db_path()
MAIN = RD.main_db_path()
BACKUPS = REC.parent / "backups"
CS.CHUNK = 4000                                          # several pieces even on a small file


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:600]}]")


def ts(d, hh, mm, ss=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=IST).timestamp())


# ── a synthetic history: January is "the download" (backtest.db), February is what Kite serves ──
SRC = os.path.join(HOME, "src.db")
SYN_DAYS = build(SRC, date(2025, 1, 1), date(2025, 2, 28))
src = sqlite3.connect(SRC)
src.row_factory = sqlite3.Row
D1, D2, D3, D4 = date(2025, 2, 17), date(2025, 2, 18), date(2025, 2, 19), date(2025, 2, 20)
SAT = date(2025, 2, 22)
SYN = set(SYN_DAYS)
RJ.is_trading_day = lambda d: d in SYN
INSTR = [{"token": int(r[0]), "tradingsymbol": r[1], "instrument_type": r[2], "strike": float(r[3]), "expiry": r[4]}
         for r in src.execute("SELECT DISTINCT instrument_token, tradingsymbol, instrument_type, strike, expiry "
                              "FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')")]
NOW = [ts(D1, 15, 41)]
RP.now_ts = lambda: NOW[0]
RP.load_current_instruments = lambda: [r for r in INSTR if r["expiry"] >= RP.ist_date(NOW[0]).isoformat()]
RP.load_snapshot_instruments = lambda d: [r for r in INSTR if r["expiry"] >= d.isoformat()]
RP.app_contracts = lambda d: set()


class FakeKite:
    bump = 0.0                                           # added to every price: a later answer that differs

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        tok = 1 if int(instrument_token) == RD.SPOT_TOKEN else int(instrument_token)
        lo = int(datetime.fromisoformat(from_date).replace(tzinfo=IST).timestamp())
        hi = int(datetime.fromisoformat(to_date).replace(tzinfo=IST).timestamp())
        rows = src.execute("SELECT ts, open, high, low, close, volume, oi FROM backtest_candles_1m "
                           "WHERE instrument_token=? AND ts>=? AND ts<=? ORDER BY ts", (tok, lo, hi)).fetchall()
        b = self.bump
        return [{"date": datetime.fromtimestamp(r["ts"], IST), "open": r["open"] + b, "high": r["high"] + b,
                 "low": r["low"] + b, "close": r["close"] + b, "volume": r["volume"], "oi": r["oi"]} for r in rows]


KITE = FakeKite()


def wipe():
    for p in (REC, REC.with_name(REC.name + "-wal"), REC.with_name(REC.name + "-shm")):
        if p.exists():
            p.unlink()
    shutil.rmtree(BACKUPS, ignore_errors=True)
    RD._SCHEMA_DONE.clear()
    RC._SEEN_COMPACT.clear()
    RC.STATE.update(running=False, next_try=0, error=None, error_at=None)


def fresh(fmt):
    wipe()
    RD.NEW_FILE_FORMAT = fmt
    RD.connect().close()


def record(days, **kw):
    c = RD.connect()
    try:
        with audit_muted():
            for d in days:
                NOW[0] = ts(d, 15, 41)
                RP.pull_day(c, KITE, d, final=True, reason="open", now=NOW[0], **kw)
    finally:
        c.close()


def fmt_of(path=None):
    return RC.file_format(path or REC)


def dump(path=None):
    c = sqlite3.connect(str(path or REC))
    try:
        return c.execute(f"SELECT {RD.COLS} FROM main.backtest_candles_1m ORDER BY instrument_token, ts").fetchall()
    finally:
        c.close()


def table(path, name, order="1"):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(f"SELECT * FROM {name} ORDER BY {order}").fetchall()
    finally:
        c.close()


def settle(path=None):
    c = sqlite3.connect(str(path or REC))
    try:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        c.close()


def put(path):
    """Put a saved recorder file in the recorder's place."""
    wipe()
    REC.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, REC)


def kept_copies():
    return sorted(BACKUPS.glob("NIFTY_before_smaller_format_*.db")) if BACKUPS.exists() else []


print("── 1. a new file, and recording straight into the smaller format")
fresh("usual")
check("TC-REC-0206", fmt_of() == "usual", "SCALP_REC_NEW_FORMAT=usual (the suites' way to an older file) still makes the usual table")
record([D1, D2, D3])
settle()
USUAL = os.path.join(HOME, "usual3.db")
shutil.copy(REC, USUAL)
ROWS = dump(USUAL)
STATUS = table(USUAL, "day_status", "day")
BAND = table(USUAL, "band", "day, instrument_token")

fresh("compact")
c = RD.connect()
names = {r[0]: r[1] for r in c.execute("SELECT name, type FROM sqlite_master")}
c.close()
check("TC-REC-0206", fmt_of() == "compact" and names.get("backtest_candles_1m") == "view"
      and {"bt_c1m", "bt_contracts", "bt_groups", "band", "day_status", "pull_log", "session_config", "meta"} <= set(names)
      and not [n for n in names if n.startswith("idx_bt1m_")],
      "a new recorder file starts in the smaller format, with every other recorder table beside it", names)
record([D1, D2, D3])
settle()
check("TC-REC-0207", len(ROWS) > 30000 and dump() == ROWS,
      "three days recorded straight into the smaller format hold the same candles, value for value, as the usual format",
      (len(ROWS), len(dump())))
check("TC-REC-0208", table(REC, "day_status", "day") == STATUS and table(REC, "band", "day, instrument_token") == BAND
      and all(r[8] == "clean" for r in STATUS),
      "…and the same day grades (clean, bars, completeness) and the same band", (STATUS, table(REC, "day_status", "day")))
COMPACT3 = os.path.join(HOME, "compact3.db")
shutil.copy(REC, COMPACT3)

print("── 2. the writer, in either format")
P4 = (900001, ts(D1, 9, 15), "NIFTY", "NIFTYX1", "CE", 24000.0, "2025-02-20", 101.05, 102.1234, 99.95, 100.5, 7, 70)
for f in ("usual", "compact"):
    fresh(f)
    c = RD.connect()
    RD.write_candles(c, [P4])
    RD.write_candles(c, [P4[:7] + (1.0, 2.0, 0.5, 1.5, 9, 90)], "ignore")
    kept = c.execute(f"SELECT {RD.COLS} FROM main.backtest_candles_1m").fetchall()
    RD.write_candles(c, [P4[:7] + (1.0, 2.0, 0.5, 1.5, 9, 90)], "update")
    c.commit()
    new = c.execute(f"SELECT {RD.COLS} FROM main.backtest_candles_1m").fetchall()
    gone = RD.delete_candles(c, "instrument_token=? AND tradingsymbol=? AND ts BETWEEN ? AND ?", (900001, "NIFTYX1", 0, 2 ** 40))
    c.commit()
    left = c.execute("SELECT COUNT(*) FROM main.backtest_candles_1m").fetchone()[0]
    c.close()
    check("TC-REC-0209", kept == [P4] and new == [P4[:7] + (1.0, 2.0, 0.5, 1.5, 9, 90)] and gone == 1 and left == 0,
          f"{f} format: a price with four decimals comes back unrounded, 'ignore' keeps the stored candle, 'update' "
          "replaces its figures, and a delete says how many went", (kept, new, gone, left))

print("── 3. an older file is changed: copy kept, every candle and every day checked")
put(USUAL)
before_bytes = REC.stat().st_size
PROG = []
res = RC.make_smaller(progress_cb=lambda p: PROG.append(p["phase"]), day=SAT)
settle()
phases = [p for i, p in enumerate(PROG) if i == 0 or PROG[i - 1] != p]
check("TC-REC-0210", res.get("converted") and res["candles"] == len(ROWS) and fmt_of() == "compact" and dump() == ROWS,
      "the changed file is in the smaller format and holds the same candles, value for value", res)
check("TC-REC-0211", phases == ["backup", "copy", "check", "swap", "shrink", "days"] and res.get("checked_days")
      and res["days"] == 3, "the steps run in order: copy kept, candles copied, checked, old table dropped, file "
      "rewritten, days compared", phases)
copies = kept_copies()
check("TC-REC-0212", len(copies) == 1 and copies[0].name == "NIFTY_before_smaller_format_2025-02-22.db"
      and res["kept"] == str(copies[0]) and fmt_of(copies[0]) == "usual" and dump(copies[0]) == ROWS
      and table(copies[0], "day_status", "day") == STATUS,
      "a whole copy of the file as it was is kept beside the daily backups, in the usual format, with every candle "
      "and every grade", [p.name for p in copies])
note = RC.record()
check("TC-REC-0213", note and note["ok"] is True and note["days"] == 3 and note["candles"] == len(ROWS)
      and note["before_bytes"] == before_bytes and note["after_bytes"] == REC.stat().st_size
      and note["after_bytes"] < 0.6 * before_bytes and note["kept"] == str(copies[0]),
      "the file notes what was done: when, sizes before and after (under 60 % here), days checked, where the copy is",
      (note, before_bytes))
check("TC-REC-0214", table(REC, "day_status", "day") == STATUS and table(REC, "band", "day, instrument_token") == BAND
      and len(table(REC, "pull_log", "id")) == len(table(USUAL, "pull_log", "id")),
      "the day grades, the band and the pull log are untouched by the change")
again = RC.make_smaller(day=SAT)
check("TC-REC-0215", again.get("already") and len(kept_copies()) == 1 and dump() == ROWS,
      "a second run finds the file already in the smaller format and changes nothing", again)

print("── 4. recording goes on in the changed file")
KITE.bump = 0.05                                         # Kite now answers D3 a little differently
record([D4])                                             # a new day
c = RD.connect()
with audit_muted():
    c.execute("DELETE FROM day_status WHERE day=?", (D3.isoformat(),))
    c.commit()
    NOW[0] = ts(D4, 16, 0)
    n_before = CS.count(c)
    on_d3 = sorted({r[0] for r in ROWS if ts(D3, 9, 15) <= r[1] <= ts(D3, 15, 29) and r[4] != "SPOT"})[:6]
    for inst in [dict(r, kind="week") for r in INSTR if r["token"] in on_d3]:
        rows = KITE.historical_data(inst["token"], f"{D3} 09:15:00", f"{D3} 15:29:59", "minute")
        RP.write_rows(c, inst, rows, D3, ts(D3, 15, 29))
    n_after = CS.count(c)
    one = [r for r in INSTR if r["token"] == on_d3[0]][0]
    got = c.execute("SELECT open FROM main.backtest_candles_1m WHERE instrument_token=? AND ts=?",
                    (one["token"], ts(D3, 9, 15))).fetchone()[0]
    was = [r for r in ROWS if r[0] == one["token"] and r[1] == ts(D3, 9, 15)][0][7]
c.close()
KITE.bump = 0.0
check("TC-REC-0216", n_after == n_before and abs(got - (was + 0.05)) < 1e-9,
      "pulling a day again that is already in the smaller format replaces its figures in place: no candle twice",
      (n_before, n_after, got, was))
st4 = [r for r in table(REC, "day_status", "day") if r[0] == D4.isoformat()]
check("TC-REC-0217", st4 and st4[0][8] == "clean" and st4[0][6] == 375,
      "a new day recorded after the change is graded clean with all 375 index candles", st4)

print("── 5. it refuses, stops and fails without touching the file")
put(USUAL)
real_free = CS.free_gb
CS.free_gb = lambda p: 0.3
try:
    RC.make_smaller(day=SAT)
    refused = ""
except CS.CompactError as e:
    refused = str(e)
CS.free_gb = real_free
settle()
check("TC-REC-0218", "Not enough room" in refused and "Nothing was changed" in refused and fmt_of() == "usual"
      and dump() == ROWS and not kept_copies(), "too little free room: it does not start, says how much it needs, "
      "writes no copy and leaves the file as it was", refused)

put(USUAL)
stopped = RC.make_smaller(day=SAT, cancel_cb=lambda: True)
settle()
check("TC-REC-0219", stopped.get("cancelled") and fmt_of() == "usual" and dump() == ROWS and not kept_copies()
      and not [n for n, in sqlite3.connect(str(REC)).execute("SELECT name FROM sqlite_master WHERE name LIKE 'bt_%'")],
      "a stop leaves the file exactly as it was: usual format, every candle, no half-made tables, no copy left behind",
      stopped)


def boom(p):
    if p["phase"] == "check" and p["done"] > 0:
        raise RuntimeError("power cut")


put(USUAL)
try:
    RC.make_smaller(day=SAT, progress_cb=boom)
    failed = ""
except RuntimeError as e:
    failed = str(e)
settle()
check("TC-REC-0220", failed == "power cut" and fmt_of() == "usual" and dump() == ROWS and not kept_copies(),
      "an error while the candles are being checked leaves the file as it was", failed)

# the process dies in the middle of the copy (kill -9): nothing can clean up
put(USUAL)
KILL = f"""
import os, sys
sys.path.insert(0, {str(HERE.parents[2])!r})
os.environ["HOME"] = {HOME!r}; os.environ["SCALP_TEST_MODE"] = "1"
from datetime import date
from app.backtest.util import compact_store as CS
from app.recorder import rec_compact as RC
CS.CHUNK = 4000
def die(p):
    if p["phase"] == "copy" and p["done"] >= 12000:
        os._exit(9)
RC._audit = lambda m: None
RC.make_smaller(progress_cb=die, day=date(2025, 2, 22))
"""
rc = subprocess.run([sys.executable, "-c", KILL], capture_output=True, text=True, timeout=300)
RD._SCHEMA_DONE.clear()
half = [n for n, in sqlite3.connect(str(REC)).execute("SELECT name FROM sqlite_master WHERE name LIKE 'bt_%' AND type='table'")]
check("TC-REC-0221", rc.returncode == 9 and fmt_of() == "usual" and dump() == ROWS and "bt_c1m" in half,
      "the app killed while candles are being copied: the file is still in the usual format with every candle "
      "(the half-made copy lies beside them)", (rc.returncode, rc.stderr[-300:], half))
record([D4])                                             # the recorder goes on recording into that file
ROWS4 = dump()
res2 = RC.make_smaller(day=SAT)
settle()
check("TC-REC-0222", len(ROWS4) > len(ROWS) and res2.get("converted") and fmt_of() == "compact" and dump() == ROWS4
      and res2["days"] == 4 and len(kept_copies()) == 1 and dump(kept_copies()[0]) == ROWS4,
      "…a day is recorded into it as before, and the next run starts clean and changes all four days", res2)

# something else writes a candle while the copy runs
put(USUAL)
EXTRA = (900002, ts(D2, 9, 20), "NIFTY", "NIFTYX2", "PE", 23000.0, "2025-02-20", 5.0, 6.0, 4.0, 5.5, 1, 2)
wrote = []


def meddle(p):
    if p["phase"] == "copy" and p["done"] > 0 and not wrote:
        w = RD.connect()
        RD.write_candles(w, [EXTRA])
        w.commit()
        w.close()
        wrote.append(1)


try:
    RC.make_smaller(day=SAT, progress_cb=meddle)
    other = ""
except CS.CompactError as e:
    other = str(e)
settle()
check("TC-REC-0223", wrote and "Something else wrote" in other and fmt_of() == "usual" and not kept_copies()
      and dump() == sorted(ROWS + [EXTRA], key=lambda r: (r[0], r[1])),
      "a candle written by something else during the copy: it refuses, and the file keeps every candle, that one included",
      other)

# the last check: a day that does not add up to the copy
put(USUAL)
real_sums = RC.day_sums
calls = []


def bent(path, cb=None):
    out = real_sums(path, cb)
    calls.append(str(path))
    if len(calls) == 2:                                  # the read of the changed file
        k = sorted(out)[1]
        out[k] = (out[k][0], out[k][1] + 1)
    return out


RC.day_sums = bent
try:
    RC.make_smaller(day=SAT)
    odd = ""
except CS.CompactError as e:
    odd = str(e)
RC.day_sums = real_sums
note = RC.record()
check("TC-REC-0224", "1 of its 3 days do not add up" in odd and D2.isoformat() in odd and "Nothing is lost" in odd
      and len(kept_copies()) == 1 and dump(kept_copies()[0]) == ROWS and note and note["ok"] is False
      and note["differ"] == [D2.isoformat()] and "did not add up" in (RC.note("compact") or ""),
      "a day whose sum differs from the copy is named, the copy is kept and the file's note and the card say so", odd)
sums = real_sums(USUAL)
flip = sqlite3.connect(os.path.join(HOME, "flip.db"))
flip.close()
shutil.copy(USUAL, os.path.join(HOME, "flip.db"))
f = sqlite3.connect(os.path.join(HOME, "flip.db"))
f.execute("UPDATE backtest_candles_1m SET oi = oi + 1 WHERE rowid = (SELECT rowid FROM backtest_candles_1m WHERE ts >= ? LIMIT 1)",
          (ts(D3, 9, 15),))
f.commit()
f.close()
sums2 = real_sums(os.path.join(HOME, "flip.db"))
check("TC-REC-0225", len(sums) == 3 and sum(v[0] for v in sums.values()) == len(ROWS) and real_sums(COMPACT3) == sums
      and [k for k in sums if sums[k] != sums2[k]] == [(ts(D3, 9, 15) + 19800) // 86400],
      "the day sums are the same for the same candles in either format, and one open-interest figure changed by 1 "
      "changes that day's sum only")

print("── 6. by itself: only when no recording is due, once, and not every minute after a refusal")
put(USUAL)
tried = []
real_make = RC.make_smaller


def counted(*a, **k):
    tried.append(NOW[0])
    return real_make(*a, **k)


RC.make_smaller = counted
out = {}
for label, when in (("morning", ts(D4, 8, 0)), ("session", ts(D4, 11, 0)), ("just closed, day not final", ts(D4, 15, 50))):
    NOW[0] = when
    out[label] = RC.auto()
check("TC-REC-0226", out == {"morning": None, "session": None, "just closed, day not final": None} and not tried
      and fmt_of() == "usual", "a trading day: not before the open, not in the session, not after 15:45 while the "
      "day's final pull is missing", out)
CS.free_gb = lambda p: 0.3
NOW[0] = ts(SAT, 10, 0)
r1 = RC.auto()
NOW[0] += 60
r2 = RC.auto()
CS.free_gb = real_free
NOW[0] += 60
r3 = RC.auto()
NOW[0] = ts(SAT, 10, 0) + RC.RETRY_S + 60
r4 = RC.auto()
settle()
check("TC-REC-0227", "Not enough room" in (r1 or {}).get("error", "") and r2 is None and r3 is None and len(tried) == 2
      and (r4 or {}).get("converted") and fmt_of() == "compact" and dump() == ROWS and RC.STATE["error"] is None
      and any("is in the smaller format" in m for m in SAID),
      "a Saturday: it tries, is refused for room, waits six hours instead of trying every minute, then changes the "
      "file and says so in the audit log", (r1, r2, r3, len(tried), r4))
NOW[0] += 60
check("TC-REC-0227", RC.auto() is None and len(tried) == 2, "…and never tries again on a file in the smaller format")
put(USUAL)
c = RD.connect()
c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?, 'clean', ?)", (D4.isoformat(), ts(D4, 15, 41)))
c.commit()
c.close()
NOW[0] = ts(D4, 15, 50)
r5 = RC.auto()
put(USUAL)
NOW[0] = ts(D4, 16, 50)
r6 = RC.auto()
check("TC-REC-0228", (r5 or {}).get("converted") and (r6 or {}).get("converted"),
      "a trading day after 15:45: once the final pull is stored, or from 16:45 whatever the day's state", (r5, r6))
RC.make_smaller = real_make
ran = []
real = (RJ.run_pass, RJ.watch_missed, RC.auto)
RJ.run_pass, RJ.watch_missed, RC.auto = (lambda *a, **k: ran.append("pass")), (lambda *a, **k: ran.append("missed")), \
    (lambda *a, **k: ran.append("smaller"))
RJ._driver_pass()
RJ.run_pass, RJ.watch_missed, RC.auto = real
check("TC-REC-0228", ran == ["pass", "missed", "smaller"],
      "the recorder's worker does it after the pass and the missed-day look, on the same thread (never beside a pass)", ran)

print("── 7. everything that reads the file gives the same answer before and after")
shutil.rmtree(MAIN.parent, ignore_errors=True)
MAIN.parent.mkdir(parents=True, exist_ok=True)
jan = sqlite3.connect(str(MAIN))                           # "the download": January only
jan.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
jan.execute("ATTACH DATABASE ? AS s", (SRC,))
jan.execute(f"INSERT INTO backtest_candles_1m ({RD.COLS}) SELECT CASE WHEN instrument_token=1 THEN ? ELSE instrument_token + ? END, "
            "ts, underlying, CASE WHEN instrument_type='SPOT' THEN 'NIFTYSPOT' ELSE tradingsymbol END, instrument_type, strike, "
            "expiry, open, high, low, close, volume, oi FROM s.backtest_candles_1m WHERE underlying='NIFTY' "
            "AND instrument_type IN ('SPOT','CE','PE') AND ts < ?", (RD.SPOT_TOKEN, RD.DHAN_TOKEN_FLOOR, ts(date(2025, 2, 1), 0, 0)))
jan.commit()
jan.close()


def readings():
    from app.api import backtest_routes as R
    from app.parity import parity_core as PC
    from app.recorder import rec_seam
    out = {}
    c = RD.connect()
    try:
        out["grades"] = c.execute("SELECT * FROM day_status ORDER BY day").fetchall()
        out["chain"] = [RP.week_chain_note(c, d) for d in (D1, D2, D3)]
        out["spot"] = [RP._spot_range(c, d) for d in (D1, D2, D3)]
        out["last"] = [RP._last_ts(c, r["token"], D2) for r in INSTR[:40]]
        out["missed"] = RJ.missed_days(c, D4, ts(D4, 17, 0))
        NOW[0] = ts(D3, 15, 41)
        out["regrade"] = RP._save_status(c, D3, final=True, notes=[], errors=0, now=NOW[0])
        out["inventory"] = CS.inventory_rows(c)
        out["edges"] = [CS.edge_ts(c, f, "NIFTY", k) for f in ("MIN", "MAX") for k in ("CE", "PE", "SPOT")]
        out["contracts"] = [CS.day_contracts(c, "NIFTY", ts(d, 0, 0), ts(d, 0, 0) + 86400) for d in (D1, D2, D3)]
    finally:
        c.close()
    out["health"] = RJ.health(ts(D4, 17, 0))
    out["clean"] = sorted(DS.recorded_clean_days())
    out["spot_days"] = sorted(DS.spot_days_held([REC], D1.isoformat(), D3.isoformat()))
    out["scan"] = R._scan_corpus_db(REC)
    out["shape"] = rec_seam.chain_shape(MAIN).get("recorded")
    u = RD.open_union_ro(MAIN)
    try:
        sym = INSTR[5]["tradingsymbol"]
        out["union"] = (u.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE tradingsymbol=? ORDER BY ts", (sym,)).fetchall(),
                        u.execute("SELECT COUNT(*), MIN(ts), MAX(ts), SUM(close) FROM backtest_candles_1m WHERE underlying='NIFTY' "
                                  "AND instrument_type='SPOT'").fetchone(),
                        u.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type IN "
                                  "('CE','PE') AND ts>=? AND ts<?", (ts(D1, 0, 0), ts(D4, 0, 0))).fetchone())
    finally:
        u.close()
    pack, info = PC.build_pack(D3, main_path=MAIN, d_from=D1)
    try:
        out["pack"] = (info, dump(pack))
    finally:
        os.unlink(pack)
    return out


put(USUAL)
A = readings()
put(USUAL)
RC.make_smaller(day=SAT)
B = readings()
diff = [k for k in A if A[k] != B[k]]
check("TC-REC-0229", not diff and len(A["pack"][1]) > 20000 and A["health"]["state"] and A["shape"]
      and A["inventory"] and A["clean"] == [D1.isoformat(), D2.isoformat(), D3.isoformat()],
      "day grades, chain check, re-grade, missed days, health line, data list, clean days, index days, seam shape, "
      "the combined view and the pack a backtest runs on are identical before and after", diff)
CS.convert(str(MAIN))                                    # the download in the smaller format too (as on Anbu's Mac)
put(USUAL)                                               # a fresh changed file: the re-grade above counted a try
RC.make_smaller(day=SAT)
C = readings()
diff = [k for k in A if A[k] != C[k]]
check("TC-REC-0229", not diff, "…and the same again with the downloaded history in the smaller format as well", diff)

c = RD.connect()
NOW[0] = ts(SAT, 12, 0)
bk = RJ.backup(c, SAT, at=NOW[0])
c.close()
check("TC-REC-0229", bk and fmt_of(bk["path"]) == "compact" and dump(bk["path"]) == dump(),
      "the daily backup of a file in the smaller format is a smaller-format file with the same candles", bk)

print("── 8. the row on Backtest → Backfill → Make history smaller")
from fastapi import HTTPException                        # noqa: E402
import app.api.backtest_routes as R                      # noqa: E402

RJ.enabled = lambda: True
put(USUAL)
NOW[0] = ts(D4, 11, 0)                                   # the market is open
row = [f for f in R.compact_status()["files"] if f["file"] == "recorder/NIFTY.db"]
plain_need = CS.size_report(str(REC))["need_free_gb"]
try:
    R.compact_start(R.CompactRequest(file="recorder/NIFTY.db"))
    said = (0, "")
except HTTPException as e:
    said = (e.status_code, str(e.detail))
check("TC-REC-0230", len(row) == 1 and row[0]["format"] == "usual" and row[0]["need_gb"] >= plain_need
      and "after the market closes" in (row[0]["wait"] or "") and "copy of the file as it is now is kept first" in row[0]["note"]
      and said[0] == 409 and "after the market closes" in said[1] and fmt_of() == "usual",
      "in market hours the recorder's row says it must wait for the close, and the button is refused", (row, said))
NOW[0] = ts(SAT, 11, 0)
row = [f for f in R.compact_status()["files"] if f["file"] == "recorder/NIFTY.db"][0]
R.compact_start(R.CompactRequest(file="recorder/NIFTY.db"))
t0 = time.time()
while R.compact_status()["running"] and time.time() - t0 < 120:
    time.sleep(0.2)
st = R.compact_status()
row2 = [f for f in st["files"] if f["file"] == "recorder/NIFTY.db"][0]
settle()
check("TC-REC-0231", row["wait"] is None and "does this by itself after the market closes" in row["note"]
      and st["error"] is None and (st["result"] or {}).get("checked_days") and st["result"]["days"] == 3
      and row2["format"] == "compact" and "Changed on" in (row2["note"] or "") and "all 3 recorded days" in row2["note"]
      and dump() == ROWS and len(kept_copies()) == 1,
      "on a day off the button changes the file through the same steps: copy kept, 3 days checked, and the row then "
      "says when it was changed and where the copy is", (row, st["error"], st["result"], row2))

print("── 9. by itself, it waits for a backtest, a backfill or another file being made smaller")
from app.backtest import queue_worker as QW              # noqa: E402

put(USUAL)
RC.STATE.update(next_try=0, error=None, error_at=None)
NOW[0] = ts(SAT, 13, 0)
seen = {}
R._JOBS.run["running"] = True
seen["a backtest"] = (RC.auto(), RC.other_work())
R._JOBS.run["running"] = False
R._COMPACT["running"] = True
seen["a history file being made smaller"] = (RC.auto(), RC.other_work())
R._COMPACT["running"] = False
QW.STATE.active = True
seen["a queued backtest"] = (RC.auto(), RC.other_work())
QW.STATE.active = False
check("TC-REC-0233", all(v == (None, k) for k, v in seen.items()) and fmt_of() == "usual" and RC.STATE["error"] is None
      and not kept_copies(), "while a backtest, a queued backtest or another file's change is running, the recorder "
      "leaves its file alone and counts no failure", seen)
RC.STATE["running"] = True
told = R._compact_blocker()
RC.STATE["running"] = False
NOW[0] += 60
went = RC.auto()
settle()
check("TC-REC-0233", told == "the change of the recorder's file" and RC.other_work() is None and (went or {}).get("converted")
      and fmt_of() == "compact" and dump() == ROWS,
      "a minute later, with nothing else running, it changes the file; and while it does, the card's other buttons "
      "are told to wait for it", (told, went))

print("── 10. while the button changes the file, the recorder starts no pass beside it")
ran = []
RC.STATE["running"] = True
held = RJ._spawn(lambda: ran.append("pass"))
RJ.recorder_driver_job()
time.sleep(0.3)
RC.STATE["running"] = False
went = RJ._spawn(lambda: ran.append("pass"))
t0 = time.time()
while RJ.busy() and time.time() - t0 < 10:
    time.sleep(0.05)
check("TC-REC-0234", held is False and went is True and ran == ["pass"],
      "a pass (the minute's own, Pull now, a catch-up) is not started while the file is being changed, and starts "
      "again as soon as the change has ended", (held, went, ran))

src.close()
shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", sorted(set(FAILS)))
    sys.exit(1)
