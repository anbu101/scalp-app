#!/usr/bin/env python3
# backend/app/backtest/snx/test_snx_recorded.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-SPH-0430…0438, 0441…0445
#
# SNX_V1 "Sphinx" over days the Sensex and BankNifty downloads do not have: read from what this computer recorded, or judged
# with what the app itself saw, or said in words. The made-up market of fixture_snx.py; the days are moved out of the
# download into recorder files written by the recorder's own writer. Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/snx/test_snx_recorded.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_rec_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.snx import backtest_snx_runner as RUN                  # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402
from app.backtest.util import day_source as DS                           # noqa: E402
from app.backtest.util import index_days as ID                           # noqa: E402
from app.engine.snx_v1 import sphinx_lines as SL                         # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


DS.WHOLE_SIDE = 10                        # the made-up market has 12 strikes on a quiet day, a real download 21 and more
BT = TMP / "bt"
M = FX.market(BT)
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
FILES = {"S": "SENSEX", "B": "BANKNIFTY"}


def run(folder, a=0, b=-1, **o):
    r = RUN.run_snx_backtest(db_path=str(folder / "backtest.db"), strategy_id="SNX_V1", underlying="SENSEX", date_from=DAYS[a], date_to=DAYS[b], config_override=o)
    assert not r.get("aborted"), r.get("reason")
    return r


KEY = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.tradingsymbol, t.exit_reason, t.net_pnl, t.condition)     # noqa: E731
keys = lambda r: [KEY(t) for t in r["trades"]]                           # noqa: E731
notes = lambda r: r["summary"]["diag_snx"].get("data_notes", [])         # noqa: E731


def copy(name):
    to = TMP / name
    for f in ("backtest.db", "corpus/SENSEX.db", "corpus/BANKNIFTY.db", "recorder/NIFTY.db"):
        (to / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(BT / f, to / f)
    return to


def take_out(folder, ix, days, only=None):
    """Those days leave the download. -> the candles, as the recorder writes them."""
    c, out = sqlite3.connect(folder / "corpus" / f"{FILES[ix]}.db"), []
    for d in days:
        lo = FX.t915(d) - 9 * 3600
        out += c.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE ts>=? AND ts<?" + (" AND instrument_type<>'SPOT'" if only == "options" else ""), (lo, lo + 86400)).fetchall()
        c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<?" + (" AND grp_id<>(SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT')" if only == "options" else ""), (lo, lo + 86400))
    # an expiry the download has not one candle of is not in it at all
    c.execute("DELETE FROM bt_contracts WHERE grp_id NOT IN (SELECT DISTINCT grp_id FROM bt_c1m)")
    c.execute("DELETE FROM bt_groups WHERE grp_id NOT IN (SELECT DISTINCT grp_id FROM bt_c1m)")
    c.commit(), c.close()
    return [tuple(r) for r in out]


def record(folder, ix, rows, days, quality="clean"):
    c = RD.connect(folder / "recorder" / f"{FILES[ix]}.db")
    RD.write_candles(c, rows)
    for d in days:
        c.execute("INSERT OR REPLACE INTO day_status (day, quality, final_at) VALUES (?,?,1)", (d.isoformat(), quality))
    c.commit(), c.close()


base = run(BT)
T, S0 = keys(base), base["summary"]
print(f"  {len(T)} trades")
B_OUT, S_OUT = DAYS[-6:], DAYS[-3:]

print("── recorded by this computer ──")
F1 = copy("whole")
rows = {ix: take_out(F1, ix, o) for ix, o in (("B", B_OUT), ("S", S_OUT))}
gone = run(F1)
for ix, o in (("B", B_OUT), ("S", S_OUT)):
    record(F1, ix, rows[ix], o)
whole = run(F1)
dg = whole["summary"]["diag_snx"]
same = {k: v for k, v in S0.items() if k != "diag_snx"} == {k: v for k, v in whole["summary"].items() if k != "diag_snx"}
check("TC-SPH-0430", "days the download does not have are read from what this computer recorded whole: every trade and every figure as from the download, and the run counts the days",
      keys(whole) == T and same and dg["days_recorded_banknifty"] == 6 and dg["days_recorded_sensex"] == 3 and keys(gone) != T and "days_recorded_sensex" not in S0["diag_snx"]
      and [n for n in notes(whole) if "missing" in n] == [], (len(T), len(whole["trades"]), dg.get("days_recorded_banknifty"), dg.get("days_recorded_sensex"), notes(whole)))

F2 = copy("both")
bad = [(*r[:7], r[7] * 3, r[8] * 3, r[9] * 3, r[10] * 3, *r[11:]) for r in rows["B"]]
record(F2, "B", bad, B_OUT)
both = run(F2)
back = copy("later")
rb = take_out(back, "B", B_OUT)
record(back, "B", rb, B_OUT)
run(back)
shutil.copy(BT / "corpus" / "BANKNIFTY.db", back / "corpus" / "BANKNIFTY.db")
later = run(back)
check("TC-SPH-0431", "the download goes first, one source a day: a recorded day is not looked at once the day is downloaded, and its option chain is then read again",
      keys(both) == T and "days_recorded_banknifty" not in both["summary"]["diag_snx"] and keys(later) == T and later["summary"]["diag_snx"]["chains_read_now"] == 6,
      (keys(both) == T, later["summary"]["diag_snx"]["chains_read_now"]))

F3 = copy("part")
r3 = take_out(F3, "B", B_OUT)
record(F3, "B", r3, B_OUT, quality="partial")
part = run(F3)
F4 = copy("chain_only")
take_out(F4, "B", B_OUT, only="options")
chain_only = run(F4)
check("TC-SPH-0432", "of a day recorded only in part the options are not used, its index is: the run is the one a download without that day's options gives",
      keys(part) == keys(chain_only) and "days_recorded_banknifty" not in part["summary"]["diag_snx"] and part["summary"]["diag_snx"]["days_no_banknifty_chain"] == chain_only["summary"]["diag_snx"]["days_no_banknifty_chain"]
      and part["summary"]["diag_snx"]["days_no_banknifty_chain"] == S0["diag_snx"].get("days_no_banknifty_chain", 0) + 6, (len(part["trades"]), len(chain_only["trades"]), part["summary"]["diag_snx"]))

print("── candles that are nowhere ──")
words = ID.days_words(B_OUT)
n = [x for x in notes(chain_only) if x.startswith("BankNifty")]
check("TC-SPH-0433", "BankNifty options missing: the run names the days and says that the range break was judged on two indexes",
      n == [f"BankNifty candles are missing for {words}. The range break was judged on two indexes instead of three, so these days can differ from live. Download them on Backtest, Backfill."], notes(chain_only))

F5 = copy("live")
take_out(F5, "B", B_OUT, only="options")
kept, seen = SL.LinesStore(BT / SL.FILE_NAME), SL.LinesStore(F5 / SL.FILE_NAME)
for d in B_OUT:
    x = kept.get("B", d)
    seen.put("B", d, x, expiry=x["expiry"], src="live")
lv = run(F5)
n = [x for x in notes(lv) if x.startswith("BankNifty")]
check("TC-SPH-0434", "BankNifty options missing, but the app ran on those days: the range break takes the readings the app kept, the trades are those of the full history, and the run counts and says it",
      keys(lv) == T and lv["summary"]["diag_snx"]["days_gauge_seen_by_app_banknifty"] == 6 and seen.get("B", B_OUT[0])["src"] == "live"
      and n == [f"BankNifty candles are missing for {words}. The range break used what the app itself had read while it ran. Download them on Backtest, Backfill."], (keys(lv) == T, notes(lv)))
seen.drop("B", B_OUT[-1])
half = notes(run(F5))
kept.close(), seen.close()
check("TC-SPH-0435", "the app ran on some of the days only: both groups are named",
      any(f"judged on two indexes instead of three on {ID.days_words(B_OUT[-1:])}, so this day can differ from live. The range break used what the app itself had read while it ran on {ID.days_words(B_OUT[:-1])}." in x for x in half), half)

F6 = copy("index")
take_out(F6, "B", B_OUT[:1])
ix1 = notes(run(F6))
off = notes(run(F6, break_on=False, evening_on=False, weekend_on=False))
check("TC-SPH-0436", "one BankNifty day missing with its index: the days after it miss the usual day range, and the evening trade is named as well; with only the morning trade on nothing depends on it and nothing is said",
      any(x.startswith(f"BankNifty candles are missing for {ID.days_words(B_OUT[:1])}. The range break was judged on two indexes instead of three, so this day and the days after can differ from live. "
                       "The weekend and evening trade was judged without BankNifty as well.") for x in ix1) and off == [], (ix1, off))

F7 = copy("sensex")
take_out(F7, "S", [DAYS[-2]])
sx = run(F7)
check("TC-SPH-0437", "a Sensex day missing that the other two indexes have: named as not tested",
      any(x == f"Sensex candles are missing for {ID.days_words([DAYS[-2]])}: this day was not tested, and the days after can differ from live. Download them on Backtest, Backfill." for x in notes(sx)), notes(sx))

print("── the words ──")
mid = run(BT, b=-2)
D = date
check("TC-SPH-0438", "a run whose days are all there says nothing, also when it ends on the last stored day and no trade was asked for on that evening; days are written as people write them",
      "data_notes" not in mid["summary"]["diag_snx"] and "data_notes" not in S0["diag_snx"]
      and ID.days_words([D(2026, 12, 29), D(2026, 12, 28)]) == "28 and 29 Dec 2026" and ID.days_words([D(2026, 12, 31), D(2027, 1, 1)]) == "31 Dec 2026 and 1 Jan 2027"
      and ID.days_words([D(2026, 11, 30), D(2026, 12, 1), D(2026, 12, 2)]) == "30 Nov, 1 and 2 Dec 2026"
      and ID.days_words([D(2026, 12, i) for i in range(1, 20)]) == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10 Dec 2026 and 9 more days up to 19 Dec 2026"
      and ID.finished_sessions(D(2026, 12, 24), D(2026, 12, 31), datetime(2026, 12, 29, 15, 29, tzinfo=ID.IST)) == [D(2026, 12, 24), D(2026, 12, 28)]
      and ID.finished_sessions(D(2025, 12, 24), D(2026, 1, 2), datetime(2026, 12, 29, 15, 30, tzinfo=ID.IST)) == [D(2026, 1, 1), D(2026, 1, 2)],
      (notes(mid), notes(base), ID.days_words([D(2026, 12, i) for i in range(1, 20)])))

print("── the evening before a missing day ──")
day_of = lambda ts: datetime.fromtimestamp(ts, ID.IST).date()             # noqa: E731
NIGHT = [(day_of(t[1]), day_of(t[2])) for t in T if t[0] in ("weekend", "evening")]
asked = lambda d: f"Sphinx asked for a trade on the evening of {ID.days_words([d])}. It is left out: the session it would be sold in is not stored."     # noqa: E731
d0, d1 = NIGHT[-1]
F8 = copy("ends")
take_out(F8, "S", [d for d in DAYS if d > d0])
ends = run(F8, b=DAYS.index(d0))
check("TC-SPH-0441", "the last stored day, and the rules asked for a trade on its evening: the run names the evening; the other trades are the same",
      notes(ends) == [asked(d0)] and keys(ends) == [k for k in T if day_of(k[1]) <= d0 and day_of(k[2]) <= d0], (d0, notes(ends), len(ends["trades"])))
wrong, said = [], []
for n, hide in enumerate([d1, *DAYS[9:15]]):
    f = copy(f"hide{n}")
    take_out(f, "S", [hide])
    r = run(f)
    wrong += [(hide, k) for k in keys(r) if k[0] in ("weekend", "evening") and DAYS.index(day_of(k[2])) != DAYS.index(day_of(k[1])) + 1]
    said.append((hide in [b for _, b in NIGHT], any(x == asked(DAYS[DAYS.index(hide) - 1]) for x in notes(r))))
    shutil.rmtree(f)
check("TC-SPH-0442", "a Sensex day missing in the middle: no option is sold a session late and no weekend trade is made up over the hole; an evening trade that was to be sold that day is named",
      wrong == [] and said[0] == (True, True) and all(s for real, s in said if real), (wrong, said))

print("── a download that was cut off ──")
F9 = copy("cut")
r9 = take_out(F9, "B", B_OUT)
near = {d: sorted({r[5] for r in r9 if r[4] != "SPOT" and 0 <= r[1] - FX.t915(d) < 30000})[5:9] for d in B_OUT}
cw = sqlite3.connect(F9 / "corpus" / "BANKNIFTY.db")
RD.write_candles(cw, [r for r in r9 if r[4] == "SPOT" or r[5] in near[day_of(r[1])]])
cw.commit(), cw.close()
thin = run(F9)
record(F9, "B", r9, B_OUT)
fixed = run(F9)
check("TC-SPH-0443", "a download with only four strikes of a day does not win over the day this computer recorded whole: the trades of the full history",
      keys(fixed) == T and fixed["summary"]["diag_snx"].get("days_recorded_banknifty") == 6 and keys(thin) != T, (keys(fixed) == T, keys(thin) == T, fixed["summary"]["diag_snx"].get("days_recorded_banknifty")))

print("── days before the run ──")
k = len(DAYS) - 6
F10, early = copy("before"), DAYS[k - 4:k - 2]
take_out(F10, "B", early, only="options")
bf, w = notes(run(F10, a=k)), ID.days_words(early)
kept, seen = SL.LinesStore(BT / SL.FILE_NAME), SL.LinesStore(F10 / SL.FILE_NAME)
for d in early:
    x = kept.get("B", d)
    seen.put("B", d, x, expiry=x["expiry"], src="live")
kept.close(), seen.close()
r10 = run(F10, a=k)
check("TC-SPH-0444", "BankNifty options missing on days just before the run: named, with what it means for the first trades; with the app's own readings the run says that it used them, and counts them",
      bf == [f"BankNifty candles are missing for {w}, before the first day of this run. Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live. Download them on Backtest, Backfill."]
      and notes(r10) == [f"BankNifty candles are missing for {w}, before the first day of this run. The range break used what the app itself had read while it ran. Download them on Backtest, Backfill."]
      and r10["summary"]["diag_snx"]["days_gauge_seen_by_app_banknifty"] == 2 and notes(run(F10, a=k, break_on=False)) == [], (bf, notes(r10)))
F11 = copy("before_s")
take_out(F11, "S", DAYS[k - 3:k - 2])
bs = notes(run(F11, a=k))
check("TC-SPH-0445", "a Sensex day missing just before the run is named as well, and a run without such days before it says nothing",
      bs == [f"Sensex candles are missing for {ID.days_words(DAYS[k - 3:k - 2])}, before the first day of this run. Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live. Download them on Backtest, Backfill."]
      and notes(run(BT, a=k)) == [], bs)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
