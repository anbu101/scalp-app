#!/usr/bin/env python3
# backend/app/backtest/bb3/test_bb3_recorded.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-BB3-0185…0190
#
# BB_V3 "Beacon" over days the BankNifty download does not have: read from what this computer recorded, or said in words.
# The made-up market of fixture_bnf.py. Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/bb3/test_bb3_recorded.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="bb3_rec_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.bb3 import backtest_bb3_runner as RUN                  # noqa: E402
from app.backtest.bb3.fixture_bnf import market, t0                      # noqa: E402
from app.backtest.util import index_days as ID                           # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:700]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


def folder(name):
    f = TMP / name
    (f / "corpus").mkdir(parents=True)
    sqlite3.connect(f / "backtest.db").close()
    return f


FULL = folder("full")
_, DAYS = market(str(FULL / "corpus" / "BANKNIFTY.db"))
OUT = DAYS[-6:]
cx = sqlite3.connect(FULL / "corpus" / "BANKNIFTY.db")                   # the numbers a download gives its contracts
cx.execute("UPDATE bt_contracts SET instrument_token = instrument_token + 9000000000")
cx.commit(), cx.close()


def run(f, a=2, b=-1):
    r = RUN.run_bb3_backtest(db_path=str(f / "backtest.db"), strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[a], date_to=DAYS[b])
    assert not r.get("aborted"), r.get("reason")
    return r


def without(name, days, options_only=False):
    f = folder(name)
    shutil.copy(FULL / "corpus" / "BANKNIFTY.db", f / "corpus" / "BANKNIFTY.db")
    c, out = sqlite3.connect(f / "corpus" / "BANKNIFTY.db"), []
    for d in days:
        out += c.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE ts>=? AND ts<?", (t0(d), t0(d) + 86400)).fetchall()
        c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<?" + (" AND grp_id<>1" if options_only else ""), (t0(d), t0(d) + 86400))
    c.commit(), c.close()
    # what Kite gives stands at its own minute: the download's index of most days stands a minute early
    early = {d for d in days if any(r[1] < t0(d) + 555 * 60 for r in out if r[4] == "SPOT" and t0(d) <= r[1] < t0(d) + 86400)}
    fix = [(*r[:1], r[1] + 60 * (r[4] == "SPOT" and any(t0(d) <= r[1] < t0(d) + 86400 for d in early)), *r[2:]) for r in out]
    return f, fix


def record(f, rows, days, quality="clean"):
    c = RD.connect(f / "recorder" / "BANKNIFTY.db")
    RD.write_candles(c, rows)
    for d in days:
        c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,1)", (d.isoformat(), quality))
    c.commit(), c.close()


KEY = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.entry_price, t.exit_price, t.tradingsymbol, t.exit_reason, t.net_pnl, t.condition)     # noqa: E731
keys = lambda r: [KEY(t) for t in r["trades"]]                           # noqa: E731
notes = lambda r: r["summary"]["diag_bb3"].get("data_notes")             # noqa: E731

base = run(FULL)
T = keys(base)
print(f"  {len(T)} trades")
f1, rows = without("whole", OUT)
gone = run(f1)
record(f1, rows, OUT)
got = run(f1)
f2 = folder("both")
shutil.copy(FULL / "corpus" / "BANKNIFTY.db", f2 / "corpus" / "BANKNIFTY.db")
record(f2, [(*r[:7], r[7] * 2, r[8] * 2, r[9] * 2, r[10] * 2, *r[11:]) for r in rows], OUT)
both = run(f2)
check("TC-BB3-0185", "days the download does not have are read from what this computer recorded whole, with the same trades to the paisa; the download goes first when both have a day",
      keys(got) == T and got["summary"]["diag_bb3"]["days_recorded"] == 6 and keys(gone) != T and keys(both) == T and "days_recorded" not in both["summary"]["diag_bb3"] and notes(got) is None,
      (len(T), len(got["trades"]), got["summary"]["diag_bb3"], notes(got)))
f3, rows3 = without("part", OUT)
record(f3, rows3, OUT, "partial")
part, (f4, _) = run(f3), without("bare", OUT, options_only=True)
bare = run(f4)
want = [f"BankNifty option candles are missing for {ID.days_words([d for d in OUT if d.isoformat() not in RUN.WRONG_CONTRACT_DAYS])}: no trade could be made on these days. Download them on Backtest, Backfill."]
check("TC-BB3-0186", "of a day recorded only in part the index is used, its options are not; the run names the days without options",
      keys(part) == keys(bare) != T and notes(part) == notes(bare) == want, (notes(part), notes(bare)))
check("TC-BB3-0187", "a run whose days are all there says nothing", notes(base) is None and "days_recorded" not in base["summary"]["diag_bb3"], notes(base))

S = lambda d, e="x": {"date": d, "expiry": e}                            # noqa: E731
real = ID.finished_sessions
ID.finished_sessions = lambda a, b: real(a, b, datetime(2026, 12, 29, 18, 0, tzinfo=ID.IST))
ses = [S(date(2026, 12, 22)), S(date(2026, 12, 23)), S(date(2026, 12, 24))]
a = RUN._notes(ses, ses, date(2026, 12, 22), date(2026, 12, 31), [date(2026, 12, 24)])
b = RUN._notes(ses, ses[:2], date(2026, 12, 22), date(2026, 12, 23), [])
holes = [S(date(2026, 12, d)) for d in (21, 23, 24)]
RUN._sold_in(holes)
c = [s.get("sold_in") for s in holes]
ID.finished_sessions = real
check("TC-BB3-0188", "days that are not stored at all are named by the exchange's calendar (25 Dec 2026 is a holiday, 30 Dec has not been), a weekend call that was asked for and cannot be sold is said to be left out, and each session knows the next one when that is not stored",
      a == ["BankNifty candles are missing for 28 and 29 Dec 2026: these days were not tested, and the signals of the days after can differ from live. Download them on Backtest, Backfill.",
            "Beacon asked for a weekend call on 24 Dec 2026. It is left out: the session it would be sold in is not stored."] and b == [] and c == [date(2026, 12, 22), None, date(2026, 12, 28)], (a, b, c))

day_of = lambda ts: datetime.fromtimestamp(ts, ID.IST).date()             # noqa: E731
wk = [(day_of(t[1]), day_of(t[2])) for t in T if t[0] == "weekend"]
d0, d1 = wk[0]
f5, _ = without("weekend_end", [d for d in DAYS if d > d0])
ends = run(f5, b=DAYS.index(d0))
f6, _ = without("weekend_hole", [d1])
real, ID.finished_sessions = ID.finished_sessions, lambda a, b: [d for d in DAYS if a <= d <= b]      # the calendar of the made-up market
hole = run(f6)
ID.finished_sessions = real
said = f"Beacon asked for a weekend call on {ID.days_words([d0])}. It is left out: the session it would be sold in is not stored."
check("TC-BB3-0189", "the session a weekend call is sold in is not stored: the call is left out and named, at the end of the history and in the middle of it; it is never sold a session late",
      notes(ends) == [said] and said in notes(hole) and [t for t in keys(hole) if t[0] == "weekend" and day_of(t[1]) == d0] == []
      and all(DAYS.index(day_of(t[2])) == DAYS.index(day_of(t[1])) + 1 for t in keys(hole) if t[0] == "weekend"), (wk, notes(ends), notes(hole)))
f7, r7 = without("cut", OUT)
near = {d: sorted({r[5] for r in r7 if r[4] != "SPOT" and 0 <= r[1] - t0(d) < 86400})[10:14] for d in OUT}
c7 = sqlite3.connect(f7 / "corpus" / "BANKNIFTY.db")
RD.write_candles(c7, [r for r in r7 if r[4] == "SPOT" or r[5] in near[day_of(r[1])]])
c7.commit(), c7.close()
thin = run(f7)
record(f7, r7, OUT)
fixed = run(f7)
check("TC-BB3-0190", "a download with only four strikes of a day does not win over the day this computer recorded whole", keys(fixed) == T != keys(thin) and fixed["summary"]["diag_bb3"].get("days_recorded") == 6, (keys(fixed) == T, keys(thin) == T))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
