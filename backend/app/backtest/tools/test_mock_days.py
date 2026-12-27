# backend/app/backtest/tools/test_mock_days.py
# ── MOCK_DAYS_20261227 ── TC-MOCK-0001…0010 (DEF-329, TD-377)
# The NIFTY index history held two Saturdays (7 Aug and 13 Nov 2021) on which the exchange ran a
# test session with made-up prices. Strategies that take their days from the index candles
# (Velvet, Timberwolf) read them as trading days. They now leave the history as soon as any
# backtest opens it, in the usual and in the smaller format, and again after every download.
# Synthetic histories in a temp folder; no network.
#
#   cd backend && python3 app/backtest/tools/test_mock_days.py
import math
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))               # backend/
TMP = tempfile.mkdtemp(prefix="mock_days_")
os.environ["HOME"] = os.path.join(TMP, "home")
os.makedirs(os.environ["HOME"])
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.backtest.data.candle_source import CandleSource                 # noqa: E402
from app.backtest.dhan.dhan_spot_backfill import _UPSERT                  # noqa: E402
from app.backtest.replay.replay_synth import build                       # noqa: E402
from app.backtest.repo import backtest_repo as REPO                      # noqa: E402
from app.backtest.tma.backtest_tma_v2_runner import run_tma_v2_backtest  # noqa: E402
from app.backtest.tools import corpus_sanitizer as SAN                   # noqa: E402
from app.backtest.util import compact_store as CS                        # noqa: E402
from app.backtest.util.nifty_symbol import build_nifty_symbol            # noqa: E402
from app.backtest.vet.backtest_vet_runner import run_vet_backtest        # noqa: E402
from app.config.strategy_loader import load_strategy_config              # noqa: E402
from app.parity.parity_core import to_runner_config                      # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
COLS = ", ".join(CS.COLS)
FAILS, OK = [], [0]

# the two test sessions as they are in the real history: first minute, number of candles
MOCK = {date(2021, 8, 7): (9, 59, 389), date(2021, 11, 13): (7, 58, 457)}
# weekend days on which the exchange really traded (Budget days, Muhurat, disaster-recovery sessions)
REAL_WEEKENDS = [date(2020, 2, 1), date(2023, 11, 12), date(2024, 1, 20), date(2024, 3, 2),
                 date(2024, 5, 18), date(2025, 2, 1), date(2026, 2, 1), date(2026, 11, 8)]
NEIGHBOURS = [date(2021, 8, 6), date(2021, 8, 9), date(2021, 11, 12), date(2021, 11, 15)]


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:400]}]")


def ts_of(d, hh=0, mm=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def index_day(d, hh, mm, n, base, swing):
    """n index candles from hh:mm; `swing` = how far the price travels, as a part of `base`."""
    t0, out, prev = ts_of(d, hh, mm), [], base
    for i in range(n):
        c = round(base * (1 + swing * math.sin(i / 40.0)), 2)
        out.append((256265, t0 + 60 * i, "NIFTY", "NIFTYSPOT", "SPOT", 0.0, "",
                    prev, max(prev, c) + 1.0, min(prev, c) - 1.0, c, 0, 0))
        prev = c
    return out


MOCK_SPOT = [r for d, (hh, mm, n) in MOCK.items() for r in index_day(d, hh, mm, n, 16238.0, 0.10)]
SYM = build_nifty_symbol(date(2021, 8, 12), 16250.0, "CE")


def option(d, n=5):
    return [(5001, ts_of(d, 10, i), "NIFTY", SYM, "CE", 16250.0, "2021-08-12", 60.0, 61.0, 59.0, 60.5, 100, 0) for i in range(n)]


MOCK_ALL = MOCK_SPOT + option(date(2021, 8, 7))              # were an option candle ever delivered for such a day, it goes too
GOOD = [r for d in REAL_WEEKENDS + NEIGHBOURS for r in index_day(d, 9, 15, 60, 16200.0, 0.002)] \
    + option(date(2021, 8, 6)) + option(date(2021, 8, 9))


def write(db, rows):
    c = sqlite3.connect(db)
    CS.upsert(c, _UPSERT, rows, on_conflict="replace")       # the way the index download writes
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


def rows_of(db, table="backtest_candles_1m", more=""):
    c = sqlite3.connect(db)
    try:
        return c.execute(f"SELECT {COLS.replace('instrument_token, ', '')} FROM {table} {more} ORDER BY ts, tradingsymbol").fetchall()
    finally:
        c.close()


def plain(rows):
    return sorted((tuple(r[1:]) for r in rows), key=lambda r: (r[0], r[2]))      # without the token, which the set-aside table does not keep


def stamp(db):
    c = sqlite3.connect(db)
    try:
        return c.execute(f"SELECT sanitizer_version, rowid_watermark, rows_quarantined_total FROM {SAN.META_TABLE}").fetchall()
    finally:
        c.close()


def put_stamp(db):
    """The mark an earlier check left: every row up to here was looked at."""
    c = sqlite3.connect(db)
    SAN._ensure_tables(c)
    c.execute(f"INSERT INTO {SAN.META_TABLE} VALUES (1, ?, ?, 0, 333)", (SAN.SANITIZER_VERSION, CS.max_rowid(c)))
    c.commit()
    c.close()


for compact in (False, True):
    kind = "smaller format" if compact else "usual format"
    print(f"── the history itself, {kind}")
    db = history("a", GOOD + MOCK_ALL, compact)
    CandleSource(db).close()                                 # what every backtest does first
    left = rows_of(db)
    check("TC-MOCK-0001", left == plain(GOOD),
          f"opening the history takes the two fake Saturdays out and leaves every other candle as it was ({kind})",
          (len(left), len(GOOD), len(MOCK_ALL)))
    kept = rows_of(db, SAN.QUAR_TABLE, "WHERE reason = 'MOCK_SESSION'")
    check("TC-MOCK-0002", kept == plain(MOCK_ALL),
          f"the candles taken out are all kept, with their prices, in the set-aside table ({kind})", (len(kept), len(MOCK_ALL)))
    days = {datetime.fromtimestamp(r[0], IST).date() for r in left}
    check("TC-MOCK-0003", set(REAL_WEEKENDS) <= days,
          f"the eight weekend days on which the exchange really traded stay ({kind})", sorted(set(REAL_WEEKENDS) - days))

    # every machine's history was checked and stamped long ago, with the two days somewhere in the middle of it
    db = history("b", GOOD[:300] + MOCK_ALL + GOOD[300:], compact)
    put_stamp(db)
    before = stamp(db)[0]
    rep = SAN.ensure_corpus_sane(db)
    after = stamp(db)[0]
    check("TC-MOCK-0004", rows_of(db) == plain(GOOD) and rep["ok"] and rep["scanned_days"] == 0 and after[:2] == before[:2]
          and after[2] == 333 + len(MOCK_ALL),
          f"a history that was already checked is put right too, without reading all of it again ({kind})", (rep, before, after))

    write(db, MOCK_SPOT)                                     # somebody downloads 2021 again
    came_back = len(rows_of(db)) - len(GOOD)
    CandleSource(db).close()
    check("TC-MOCK-0005", came_back == len(MOCK_SPOT) and rows_of(db) == plain(GOOD),
          f"a later download that brings the two days back changes nothing: the next backtest takes them out again ({kind})",
          (came_back, len(rows_of(db)), len(GOOD)))

    # the same, with the two days as the newest rows of the file: taking them out must not leave the mark too high,
    # or the next download would land under it and its bad prices would never be looked at
    db = history("d", GOOD + MOCK_ALL, compact)
    put_stamp(db)
    SAN.ensure_corpus_sane(db)
    spike = [list(r) for r in option(date(2021, 8, 10))]
    spike[2][7:11] = [500.0] * 4                             # one flat 500 between prices of 60
    write(db, spike)
    SAN.ensure_corpus_sane(db)
    check("TC-MOCK-0010", len(rows_of(db)) == len(GOOD) + 4 and [r[9] for r in rows_of(db, SAN.QUAR_TABLE, "WHERE reason = 'FLAT_SPIKE'")] == [500.0],
          f"a bad price that is downloaded afterwards is still found ({kind})", (len(rows_of(db)) - len(GOOD), stamp(db)))

    db = history("a2", GOOD, compact)
    SAN.ensure_corpus_sane(db)
    w = sqlite3.connect(db, isolation_level=None)
    w.execute("BEGIN IMMEDIATE")                             # a download is writing right now
    t0 = time.time()
    rep = SAN.ensure_corpus_sane(db)
    took = time.time() - t0
    w.execute("ROLLBACK")
    w.close()
    check("TC-MOCK-0006", rep["ok"] and took < 5, f"with nothing to take out, a backtest does not wait for a download that is writing ({kind})",
          (rep, round(took, 1)))

    db = history("c", GOOD + MOCK_ALL, compact)
    rep = SAN.ensure_corpus_sane(db, dry_run=True)
    check("TC-MOCK-0007", rep["quarantined_rows"] == len(MOCK_ALL) and rows_of(db) == plain(GOOD + MOCK_ALL)
          and not rows_of(db, SAN.QUAR_TABLE), f"a dry run counts the candles and changes nothing ({kind})", rep)

print("── the strategies that take their days from the index")
CLEAN = os.path.join(TMP, "clean.db")
build(CLEAN, date(2021, 7, 26), date(2021, 8, 20), strikes_each_side=8)
c = sqlite3.connect(CLEAN)
fri_close = c.execute("SELECT close FROM backtest_candles_1m WHERE instrument_type='SPOT' AND underlying='NIFTY' AND ts<? ORDER BY ts DESC LIMIT 1",
                      (ts_of(date(2021, 8, 7)),)).fetchone()[0]
c.close()
FAKE_SAT = [(1,) + r[1:3] + ("NIFTY 50",) + r[4:] for r in index_day(date(2021, 8, 7), 9, 59, 389, fri_close, 0.10)]
D0, D1 = date(2021, 8, 2), date(2021, 8, 20)


def trades(run, sid, db):
    cfg = to_runner_config(sid, dict(load_strategy_config(sid)), D0)[0]
    r = run(db_path=db, strategy_id=sid, underlying="NIFTY", date_from=D0, date_to=D1, config_override=cfg)
    out = []
    for t in r.get("trades") or []:
        v = t if isinstance(t, dict) else {k: getattr(t, k) for k in (t.__slots__ if hasattr(t, "__slots__") else vars(t))}
        out.append((v["entry_ts"], v["exit_ts"], v["tradingsymbol"], v["entry_price"], v["exit_price"], v["qty"]))
    return sorted(out)


for tc, name, sid, run in (("TC-MOCK-0008", "Velvet", "VET_V1", run_vet_backtest), ("TC-MOCK-0009", "Timberwolf", "TMA_V2", run_tma_v2_backtest)):
    want = trades(run, sid, CLEAN)
    got = {}
    for rule in ("on", "off"):
        db = os.path.join(TMP, f"{sid}_{rule}.db")
        shutil.copyfile(CLEAN, db)
        write(db, FAKE_SAT)
        listed = getattr(SAN, "MOCK_DAYS", ())
        SAN.MOCK_DAYS = listed if rule == "on" else ()
        try:
            got[rule] = trades(run, sid, db)
        finally:
            SAN.MOCK_DAYS = listed
    check(tc, want and got["on"] == want, f"{name} makes the same trades with the fake Saturday in the history as without it",
          (len(want), len(got["on"]), [x for x in got["on"] if x not in want][:2]))
    check(tc, got["off"] != want, f"…and this history does show the fault: with the rule switched off {name}'s trades differ",
          (len(want), len(got["off"])))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (": " + ", ".join(sorted(set(FAILS))) if FAILS else ""))
sys.exit(1 if FAILS else 0)
