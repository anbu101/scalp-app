# backend/app/backtest/tools/test_index_history.py
# ── INDEX_HISTORY_20261228 ── TC-IDXH-0001…0024 (TD-389; DEF-339, DEF-153)
# The NIFTY index history held candles from outside trading hours, second copies of some minutes, and 326
# days stored one minute early. Every backtest now puts that right before it reads, in one step, so its
# figures change once and not again at the next app start.
# Made-up histories in a temp folder, in the usual and in the smaller format; no network.
#
#   cd backend && python3 app/backtest/tools/test_index_history.py
import math
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))               # backend/
TMP = tempfile.mkdtemp(prefix="index_history_")
os.environ["HOME"] = os.path.join(TMP, "home")
os.makedirs(os.environ["HOME"])
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.backtest import spot_stamp_repair as SSR                         # noqa: E402
from app.backtest.data.candle_source import CandleSource                  # noqa: E402
from app.backtest.dhan.dhan_spot_backfill import _UPSERT                   # noqa: E402
from app.backtest.emc.backtest_emc_runner import run_emc_backtest         # noqa: E402
from app.backtest.replay.replay_synth import build                        # noqa: E402
from app.backtest.repo import backtest_repo as REPO                       # noqa: E402
from app.backtest.tools import corpus_sanitizer as SAN                    # noqa: E402
from app.backtest.tools.index_history_days import EARLY_DAYS, EXTRA_SESSIONS   # noqa: E402
from app.backtest.util import compact_store as CS                         # noqa: E402
from app.backtest.vet.backtest_vet_runner import run_vet_backtest         # noqa: E402
from app.config.fixture_emc_e import EDITION_E                           # noqa: E402
from app.config.strategy_loader import load_strategy_config               # noqa: E402
from app.parity.parity_core import to_runner_config                       # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, OK = [], [0]


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:500]}]")


def at(d, hm, s=0):
    h, m = hm.split(":")
    return int(datetime(d.year, d.month, d.day, int(h), int(m), s, tzinfo=IST).timestamp())


def candle(ts, o, h, lo, c):
    return (256265, ts, "NIFTY", "NIFTYSPOT", "SPOT", 0.0, "", o, h, lo, c, 0, 0)


def dearer(rows, d, *hms):
    """The same candles, the closes of these minutes 5 paise higher: Dhan corrects a price now and then."""
    ts = {at(d, hm) for hm in hms}
    return [r[:10] + (round(r[10] + 0.05, 2),) + r[11:] if r[1] in ts else r for r in rows]


def flat(d, hm, n, p):
    return [candle(at(d, hm) + 60 * i, p, p, p, p) for i in range(n)]


def moving(d, hm, n, base):
    out, prev = [], base
    for i in range(n):
        c = round(base + 40 * math.sin((i + d.toordinal()) / 23.0) + 3 * math.cos(i * 1.7), 2)
        out.append(candle(at(d, hm) + 60 * i, prev, round(max(prev, c) + 1.25, 2), round(min(prev, c) - 1.5, 2), c))
        prev = c
    return out


def later(rows, sec):
    return [(r[0], r[1] + sec) + r[2:] for r in rows]


def option(d, hm="10:00", n=3, p=60.0):
    return [(5001, at(d, hm) + 60 * i, "NIFTY", "NIFTYTEST16250CE", "CE", 16250.0, "2027-01-28", p, p + 1, p - 1, p + 0.5, 100, 0)
            for i in range(n)]


# ── one history with every fault of the real one ─────────────────────────────────────────────────────────
HIDDEN = date(2021, 10, 5)      # stored early; candles before the open hide its 09:14 candle from the start-up repair
PIECE = date(2021, 10, 8)       # stored early, the first day of a download piece: its 09:14 candle was never stored
EVENING = date(2021, 9, 16)     # right, with an evening of flat candles behind it
TWICE = date(2021, 9, 13)       # right, with second candles one second past the minute
LONE = date(2023, 6, 7)         # right, with one lone 15:30 candle
SHORT = date(2022, 9, 22)       # right, but its 15:29 candle is missing: it must not be taken for an early day
NIGHTLY = date(2021, 12, 1)     # not on the list, early, hidden the same way (another machine's download)
FLAT914 = date(2021, 12, 2)     # not on the list, right, with flat candles up to 09:14
DIWALI = date(2025, 2, 9)       # an evening session and nothing else, on a day no list knows
HALT = date(2021, 2, 24)        # the exchange stopped in the morning and traded until 17:00: on the list
CLOSING = date(2026, 8, 4)      # after 3 Aug 2026 candles from 15:30 to 15:44 are real
RECORDED = date(2026, 9, 7)     # from 1 Sep 2026 on: the app's own recording

DAY = {d: moving(d, "09:15", 375, 16000.0 + 10 * i) for i, d in
       enumerate((HIDDEN, PIECE, EVENING, TWICE, LONE, SHORT, NIGHTLY, FLAT914, CLOSING, RECORDED))}
# as on 12 Jul 2024 and 17 Oct 2025: the minute after the one by which the list knows the day closes at the same price
DAY[HIDDEN][317] = DAY[HIDDEN][317][:10] + (DAY[HIDDEN][316][10],) + DAY[HIDDEN][317][11:]      # 14:32 = 14:31
SESSION = moving(DIWALI, "18:15", 60, 17700.0) + moving(HALT, "09:15", 55, 14800.0) + moving(HALT, "15:45", 75, 14850.0)
REAL_LATE = flat(CLOSING, "15:30", 9, 24000.0) + flat(RECORDED, "15:30", 15, 24500.0) + flat(RECORDED, "18:55", 1, 24500.0)
OPTIONS = [r for d in DAY for r in option(d)] + option(RECORDED, "15:31")


def before_open(d, last):
    """09:00 to 09:06 moving, then flat up to `last`, as Dhan delivers the pre-open minutes."""
    n = (at(d, last) - at(d, "09:07")) // 60 + 1
    return moving(d, "09:00", 7, 15950.0) + flat(d, "09:07", n, 15951.0)


def evening(d, p=15990.0):
    return flat(d, "15:31", 200, p) + flat(d, "23:30", 5, p)


ODD = [(r[0], r[1] + 1) + r[2:7] + (r[7] + 4, r[8] + 5, r[9] + 3, r[10] + 4.4) + r[11:] for r in DAY[TWICE][100:130]]
LONELY = candle(at(TWICE, "12:30", 1), 16031.0, 16032.0, 16030.0, 16031.5)         # its whole minute was never stored
OUTSIDE = {
    HIDDEN: before_open(HIDDEN, "09:13") + flat(HIDDEN, "15:29", 1, 16044.0) + evening(HIDDEN),
    PIECE: flat(PIECE, "15:29", 2, 16055.0),
    EVENING: evening(EVENING),
    LONE: flat(LONE, "15:30", 1, 16066.0),
    SHORT: flat(SHORT, "15:30", 1, 16077.0),
    NIGHTLY: before_open(NIGHTLY, "09:13") + evening(NIGHTLY),
    FLAT914: before_open(FLAT914, "09:14"),
}
STORED = {d: list(r) for d, r in DAY.items()}
for early in (HIDDEN, NIGHTLY):
    STORED[early] = later(DAY[early], -60)
STORED[PIECE] = later(DAY[PIECE], -60)[1:]                                        # 09:15 … 15:28, the first one lost
STORED[SHORT] = DAY[SHORT][:-1]
STORED[TWICE] = [r for r in DAY[TWICE] if r[1] != at(TWICE, "12:30")]
STAY = SESSION + REAL_LATE + [LONELY] + OPTIONS
SPOILED = [r for rows in STORED.values() for r in rows] + ODD + [r for rows in OUTSIDE.values() for r in rows] + STAY
RIGHT = [r for d, rows in DAY.items() for r in rows
         if not (d == PIECE and r[1] == at(PIECE, "09:15")) and not (d == SHORT and r[1] == at(SHORT, "15:29"))
         and not (d == TWICE and r[1] == at(TWICE, "12:30"))] + STAY
# the list as it would be for these days: the close that stands at 14:30 while the day is early
SAN.EARLY_DAYS = {d.isoformat(): round(next(r[10] for r in STORED[d] if r[1] == at(d, "14:30")) * 100) for d in (HIDDEN, PIECE)}
SAN.EARLY_DAYS["2021-09-24"] = 1784020                                            # a listed day this history does not have


def write(db, rows):
    c = sqlite3.connect(db)
    CS.upsert(c, _UPSERT, rows, on_conflict="replace")                            # the way the index download writes
    c.commit()
    c.close()


def history(name, rows, compact):
    db = os.path.join(TMP, name + (".small.db" if compact else ".db"))
    c = sqlite3.connect(db)
    if compact:
        CS.create_compact(c)
    CS.ensure_schema(c, REPO._schema_sql())
    c.close()
    write(db, rows)
    return db


def ask(db, sql, a=()):
    c = sqlite3.connect(db)
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def candles(db):
    return sorted(ask(db, f"SELECT {', '.join(CS.COLS)} FROM backtest_candles_1m"))


def aside(db):
    return sorted(ask(db, f"SELECT reason, {', '.join(CS.COLS[1:])} FROM {SAN.QUAR_TABLE} WHERE reason IN ('OUTSIDE_HOURS','SECOND_COPY')"))


def stamp(db):
    return ask(db, f"SELECT rowid_watermark, rows_quarantined_total FROM {SAN.META_TABLE}")[0]


def stamped(name, rows, compact):
    """A history that an earlier version of the app had already checked, every candle of it."""
    db = history(name, rows, compact)
    c = sqlite3.connect(db)
    SAN._ensure_tables(c)
    c.execute(f"INSERT INTO {SAN.META_TABLE} VALUES (1, ?, ?, 0, 7)", (SAN.SANITIZER_VERSION, CS.max_rowid(c)))
    c.commit()
    c.close()
    return db


GONE = sorted([("OUTSIDE_HOURS",) + r[1:] for rows in OUTSIDE.values() for r in rows] + [("SECOND_COPY",) + r[1:] for r in ODD])
START_UP = lambda db: SSR.ensure_spot_stamps(db, log=lambda *a: None)["days_repaired"]      # noqa: E731

for compact in (False, True):
    kind = "smaller format" if compact else "usual format"
    print(f"── the history itself, {kind}")
    db = stamped("a", SPOILED, compact)
    was = stamp(db)
    check("TC-IDXH-0001", START_UP(db) == 0 and candles(db) == sorted(SPOILED),
          f"the start-up repair cannot see any of these days while candles from before the open hide them ({kind})")
    CandleSource(db).close()                                 # what every backtest does first
    got = candles(db)
    check("TC-IDXH-0002", got == sorted(RIGHT),
          f"opening the history leaves each index candle once, at its own minute, with its own prices; options untouched ({kind})",
          (len(got), len(RIGHT), [r for r in got if r not in RIGHT][:2], [r for r in RIGHT if r not in got][:2]))
    check("TC-IDXH-0003", aside(db) == GONE, f"every candle taken out is kept in the set-aside table as it stood, with the reason ({kind})",
          (len(aside(db)), len(GONE)))
    check("TC-IDXH-0004", START_UP(db) == 0 and candles(db) == got and SAN.ensure_corpus_sane(db)["index_days_moved"] == 0 and candles(db) == got,
          f"the next app start and the next backtest change nothing more: the figures move once ({kind})")
    now = stamp(db)
    check("TC-IDXH-0005", now == (was[0], was[1] + len(GONE)),
          f"a history that was already checked is put right without reading its options again ({kind})", (was, now, len(GONE)))

    # taking the false candles out and leaving the days early would be half a fix
    c = sqlite3.connect(stamped("half", SPOILED, compact))
    c.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?", (at(HIDDEN, "00:00"), at(HIDDEN, "09:14")))
    c.commit()
    half = c.execute("PRAGMA database_list").fetchone()[2]
    c.close()
    check("TC-IDXH-0006", START_UP(half) == 1, f"…and that is why both go in one step: without them the start-up repair would move the day later on ({kind})")

    # a new download: the index comes right, the first candle of PIECE is there at last, and lone 15:30 candles are back
    fresh = DAY[PIECE] + DAY[HIDDEN] + flat(PIECE, "15:30", 1, 16055.0) + flat(LONE, "15:30", 1, 16066.0)
    write(db, fresh)
    rep = SAN.ensure_corpus_sane(db)
    want = sorted(RIGHT + [DAY[PIECE][0]])
    check("TC-IDXH-0007", rep["index_days_moved"] == 0 and rep["quarantined_rows"] == 2 and candles(db) == want,
          f"after a new download no day moves again, its lone 15:30 candles go again, and the lost 09:15 candle is there ({kind})",
          (rep, len(candles(db)), len(want)))

    # the same download on a machine that never ran the rule: right candles over the early ones, the old 09:00-09:14 left
    # behind, and Dhan has corrected a few prices since, so the leftover 09:14 candle is no copy of the new 09:15 one
    db = stamped("redone", SPOILED, compact)
    first = DAY[HIDDEN][0]
    first = first[:9] + (round(first[9] - 0.35, 2),) + first[10:]
    write(db, fresh + [first])
    want = sorted([first] + [r for r in want if r[1] != first[1]])
    rep = SAN.ensure_corpus_sane(db)
    check("TC-IDXH-0008", rep["index_days_moved"] == 1 and candles(db) == want and START_UP(db) == 0,
          f"a listed day that a download already put right does not move; its leftover 09:14 candle goes ({kind})", (rep, len(candles(db)), len(want)))

    # another machine's download of the listed day, with other prices around the minute by which the list knows it
    other = dearer(STORED[HIDDEN], HIDDEN, "14:30", "14:31")
    db = stamped("other", [r for r in SPOILED if r not in STORED[HIDDEN]] + other, compact)
    rep = SAN.ensure_corpus_sane(db)
    want = sorted([r for r in RIGHT if r not in DAY[HIDDEN]] + later(other, 60))
    check("TC-IDXH-0019", rep["index_days_moved"] == 3 and candles(db) == want and START_UP(db) == 0,
          f"a listed day whose price here is not the one on the list is judged by its 09:14 candle: it moves and loses nothing ({kind})",
          (rep, sorted(set(want) - set(candles(db)))[:2]))
    # …and the same day, and one that is not on the list, after a newer download put them right with corrected prices
    anew = dearer(DAY[HIDDEN], HIDDEN, "09:15", "14:31") + dearer(DAY[NIGHTLY], NIGHTLY, "09:15")
    db = stamped("anew", SPOILED, compact)
    write(db, anew)
    rep = SAN.ensure_corpus_sane(db)
    want = sorted([r for r in RIGHT if r not in DAY[HIDDEN] + DAY[NIGHTLY]] + anew)
    check("TC-IDXH-0020", rep["index_days_moved"] == 1 and candles(db) == want and START_UP(db) == 0,
          f"a day that a newer download put right stays, though its prices changed a little: the old 09:14 candle is known as the same minute and goes ({kind})",
          (rep, sorted(set(want) - set(candles(db)))[:2]))

    # …and a listed day whose newer download stopped at 15:28 and has quite another first candle: its price stands at 14:31
    cut = [DAY[HIDDEN][0][:7] + tuple(x + 5 for x in DAY[HIDDEN][0][7:11]) + DAY[HIDDEN][0][11:]] + DAY[HIDDEN][1:-1]
    db = stamped("cut", SPOILED, compact)
    write(db, cut)
    rep = SAN.ensure_corpus_sane(db)
    want = sorted([r for r in RIGHT if r not in DAY[HIDDEN]] + cut + flat(HIDDEN, "15:29", 1, 16044.0))
    check("TC-IDXH-0024", rep["index_days_moved"] == 2 and candles(db) == want,
          f"a listed day whose price stands at 14:31 is right, whatever its first and last candles look like ({kind})",
          (rep, sorted(set(want) - set(candles(db)))[:2]))

    db = stamped("top", RIGHT + flat(LONE, "15:31", 9, 16066.0), compact)      # the false candles are the newest rows of the file
    SAN.ensure_corpus_sane(db)
    spike = [list(r) for r in option(date(2021, 10, 6), n=5)]
    spike[2][7:11] = [500.0] * 4                             # one flat 500 between prices of 60, downloaded later
    write(db, spike)
    SAN.ensure_corpus_sane(db)
    check("TC-IDXH-0009", ask(db, f"SELECT close FROM {SAN.QUAR_TABLE} WHERE reason='FLAT_SPIKE'") == [(500.0,)],
          f"a bad price that is downloaded afterwards is still found ({kind})", stamp(db))

    db = stamped("dry", SPOILED, compact)
    rep = SAN.ensure_corpus_sane(db, dry_run=True)
    check("TC-IDXH-0010", rep["quarantined_rows"] == len(GONE) and rep["index_days_moved"] == 3 and candles(db) == sorted(SPOILED) and not aside(db),
          f"a dry run counts and changes nothing ({kind})", rep)
    w = sqlite3.connect(db, isolation_level=None)
    w.execute("BEGIN IMMEDIATE")
    t0 = time.time()
    rep = SAN.ensure_corpus_sane(db, dry_run=True)
    took = time.time() - t0
    w.execute("ROLLBACK")
    w.close()
    check("TC-IDXH-0010", rep["ok"] and rep["index_days_moved"] == 3 and took < 5, f"…and does not wait for a download that is writing ({kind})", (rep, round(took, 1)))

    db = stamped("fails", SPOILED, compact)
    real_note = SAN._note_taken_out
    SAN._note_taken_out = lambda *a: 1 / 0                   # the disk is full at the very end, say
    try:
        rep = SAN.ensure_corpus_sane(db)
    finally:
        SAN._note_taken_out = real_note
    check("TC-IDXH-0011", not rep["ok"] and candles(db) == sorted(SPOILED) and not aside(db),
          f"when it fails half way, the history is left exactly as it was ({kind})", rep)
    check("TC-IDXH-0011", SAN.ensure_corpus_sane(db)["index_days_moved"] == 3 and candles(db) == sorted(RIGHT), f"…and the next backtest does it ({kind})")

    db = stamped("two", SPOILED, compact)
    reps = []
    pair = [threading.Thread(target=lambda: reps.append(SAN.ensure_corpus_sane(db))) for _ in range(3)]
    [t.start() for t in pair]
    [t.join() for t in pair]
    check("TC-IDXH-0012", [r["ok"] for r in reps] == [True] * 3 and sorted(r["index_days_moved"] for r in reps) == [0, 0, 3]
          and candles(db) == sorted(RIGHT), f"three backtests that start together: one does it, the others wait and find it done ({kind})", reps)

    db = stamped("busy", RIGHT, compact)                     # nothing to put right, never looked through, and a download is writing
    w = sqlite3.connect(db, isolation_level=None)
    w.execute("BEGIN IMMEDIATE")
    t0 = time.time()
    rep = SAN.ensure_corpus_sane(db)
    took = time.time() - t0
    w.execute("ROLLBACK")
    w.close()
    check("TC-IDXH-0013", rep["ok"] and took < 5 and not ask(db, "SELECT 1 FROM bt_meta WHERE key=?", (SAN.INDEX_KEY,)),
          f"with nothing to put right, a backtest does not wait for a download that is writing ({kind})", (rep, round(took, 1)))
    SAN.ensure_corpus_sane(db)
    looks = []
    real_look = SAN._index_faults
    SAN._index_faults = lambda c: looks.append(1) or real_look(c)
    try:
        SAN.ensure_corpus_sane(db)
        quiet = len(looks)
        write(db, option(date(2021, 10, 6)))
        SAN.ensure_corpus_sane(db)
    finally:
        SAN._index_faults = real_look
    check("TC-IDXH-0014", quiet == 0 and len(looks) == 1, f"it looks once, then only when new candles have come ({kind})", (quiet, len(looks)))

print("── the days that are not on the list")
day = lambda rows: {r[1] - at(HIDDEN, "00:00"): dict(zip(CS.COLS, r)) for r in rows}      # noqa: E731
EARLY, OPEN = later(DAY[HIDDEN], -60), before_open(HIDDEN, "09:13")
check("TC-IDXH-0015", [SAN._opens_early(day(x)) for x in (OPEN + EARLY, EARLY, OPEN + EARLY[:1] + DAY[HIDDEN], before_open(HIDDEN, "09:14") + DAY[HIDDEN], DAY[HIDDEN])]
      == [True, True, False, False, False],
      "a 09:14 candle means an early day only when it is the session's first: not when it repeats 09:15, not when it is a flat one before the open")

NO_END = DAY[HIDDEN][:-1]                                     # a right day whose 15:29 candle is missing
check("TC-IDXH-0021", not SAN._opens_early(day(flat(HIDDEN, "09:14", 1, 15951.0) + NO_END)),
      "a flat candle at 09:14 with nothing before it is not the first of the session: the index moves in that minute on every real day")
check("TC-IDXH-0022", not SAN._opens_early(day(before_open(HIDDEN, "09:13") + moving(HIDDEN, "09:14", 1, 15951.0) + DAY[HIDDEN])),
      "a day whose 15:29 candle moves ends where it should: it is not early, though a candle from before the open moves at 09:14")
check("TC-IDXH-0023", not SAN._opens_early(day(dearer(EARLY[:1], HIDDEN, "09:14") + NO_END)) and SAN._opens_early(day(moving(HIDDEN, "09:14", 1, 15951.0) + NO_END)),
      "an old 09:14 candle is known as the 09:15 one though Dhan changed its price by 5 paise since; quite another candle is not")

print("── the list")
bad = [d for d, p in EARLY_DAYS.items() if date.fromisoformat(d).weekday() > 4 or not "2020-01-01" <= d < SAN.RECORDED_FROM or not 700000 < p < 2700000]
check("TC-IDXH-0016", len(EARLY_DAYS) == 326 and not bad and not set(EARLY_DAYS) & (set(EXTRA_SESSIONS) | {d for _u, d in SAN.MOCK_DAYS}),
      "326 days, all weekdays before the app's own recording, each with a NIFTY price; none is an evening session or a test Saturday", (len(EARLY_DAYS), bad[:5]))

print("── the strategies")
CLEAN = os.path.join(TMP, "clean.db")
D0, D1 = date(2021, 9, 27), date(2021, 10, 22)
DAYS = build(CLEAN, D0, D1, strikes_each_side=8)
c = sqlite3.connect(CLEAN)
IDX = c.execute(f"SELECT {', '.join(CS.COLS)} FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type='SPOT' ORDER BY ts").fetchall()
by = {d: [r for r in IDX if at(d, "00:00") <= r[1] < at(d, "23:59")] for d in DAYS}
LOST = [DAYS[2], DAYS[11]]                                   # two first days of a download piece: their 09:15 candle is gone for good
c.executemany("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts=?", [(at(d, "09:15"),) for d in LOST])
c.commit()
c.close()
BAD = os.path.join(TMP, "bad.db")
shutil.copyfile(CLEAN, BAD)
c = sqlite3.connect(BAD)
c.execute("DELETE FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type='SPOT'")
rows = []
for d in DAYS:
    e = later(by[d], -60)
    rows += e[1:] if d in LOST else e + [(1,) + r[1:] for r in before_open(d, "09:13") + evening(d, by[d][-1][10])]
c.executemany(f"INSERT INTO backtest_candles_1m ({', '.join(CS.COLS)}) VALUES ({', '.join('?' * 13)})", rows)
c.commit()
c.close()
real_list, synth_list = SAN.EARLY_DAYS, {d.isoformat(): round(next(r[10] for r in by[d] if r[1] == at(d, "14:31")) * 100) for d in LOST}


def trades(run, sid, db):
    cfg = to_runner_config(sid, dict(EDITION_E if sid == "EMC_V1" else load_strategy_config(sid)), D0)[0]      # ── EMBER_F_20270101 ── Ember's older rules
    r = run(db_path=db, strategy_id=sid, underlying="NIFTY", date_from=D0, date_to=D1, config_override=cfg)
    out = []
    for t in r.get("trades") or []:
        v = t if isinstance(t, dict) else {k: getattr(t, k) for k in (t.__slots__ if hasattr(t, "__slots__") else vars(t))}
        out.append((v["entry_ts"], v["exit_ts"], v["tradingsymbol"], v["entry_price"], v["exit_price"], v["qty"]))
    return sorted(out)


for tc, name, sid, run in (("TC-IDXH-0017", "Velvet", "VET_V1", run_vet_backtest), ("TC-IDXH-0018", "Ember", "EMC_V1", run_emc_backtest)):
    want, got = trades(run, sid, CLEAN), {}
    for rule in ("on", "off"):
        db = os.path.join(TMP, f"{sid}_{rule}.db")
        shutil.copyfile(BAD, db)
        real_rule = SAN._put_index_right
        SAN.EARLY_DAYS = synth_list
        if rule == "off":
            SAN._put_index_right = lambda *a: (0, 0)
        try:
            got[rule] = trades(run, sid, db)
        finally:
            SAN._put_index_right, SAN.EARLY_DAYS = real_rule, real_list
    check(tc, want and got["on"] == want, f"{name} makes the same trades on the faulty history as on the right one",
          (len(want), len(got["on"]), [x for x in got["on"] if x not in want][:2]))
    check(tc, got["off"] != want, f"…and this history does show the fault: with the rule switched off {name}'s trades differ", (len(want), len(got["off"])))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (": " + ", ".join(sorted(set(FAILS))) if FAILS else ""))
sys.exit(1 if FAILS else 0)
