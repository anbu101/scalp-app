# backend/app/backtest/util/test_compact_store.py
# ── COMPACT_CANDLES_20261225 ── TC-CMP-0001…0016, 0027, 0029
# The smaller way to keep 1-minute candles. A history is built in the usual format, a twin
# of it is converted, and then everything the app does to candles (reads, every kind of
# write, the repair tools) is done to both and compared candle for candle.
# Hermetic: HOME is a temp folder; no network.
#
#   cd backend && python3 app/backtest/util/test_compact_store.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))               # backend/
HOME = tempfile.mkdtemp(prefix="compact_store_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.backtest.util import compact_store as CS                      # noqa: E402
from app.backtest.repo import backtest_repo as REPO                    # noqa: E402
from app.backtest.repo import trading_calendar as CAL                  # noqa: E402
from app.backtest import maintenance as MAINT                          # noqa: E402
from app.backtest import spot_stamp_repair as STAMP                    # noqa: E402
from app.backtest.tools import corpus_sanitizer as SAN                 # noqa: E402
from app.backtest.util import corpus_health as CH                      # noqa: E402
from app.backtest.util.nifty_symbol import build_nifty_symbol          # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TMP = tempfile.mkdtemp(prefix="compact_store_test_")
OK, FAILS = [0], []
COLS = ", ".join(CS.COLS)
INS = f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
UPD = INS + (" ON CONFLICT(instrument_token, ts) DO UPDATE SET open=excluded.open, high=excluded.high, "
             "low=excluded.low, close=excluded.close, volume=excluded.volume, oi=excluded.oi")
IGN = INS.replace("INSERT INTO", "INSERT OR IGNORE INTO")
REP = INS.replace("INSERT INTO", "INSERT OR REPLACE INTO")
quiet = lambda *a, **k: None                                           # noqa: E731


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:500]}]")


def ts_of(d, hh=9, mm=15):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def dump(db, extra=""):
    c = sqlite3.connect(db)
    try:
        return c.execute(f"SELECT {COLS} FROM backtest_candles_1m {extra} ORDER BY instrument_token, ts, tradingsymbol").fetchall()
    finally:
        c.close()


def fmt(db):
    c = sqlite3.connect(db)
    try:
        return CS.kind(c)
    finally:
        c.close()


def raised(fn, *a, **k):
    try:
        fn(*a, **k)
        return ""
    except CS.CompactError as e:
        return str(e)


DAYS = [date(2021, 3, d) for d in (1, 2, 3, 4, 5)]
GOOD_EXP, BAD_EXP = "2021-03-04", "2021-03-03"          # NIFTY expired on Thursdays then
STRIKES = (14500, 14600, 14700, 14800, 14900, 15000)


def build(db):
    """A NIFTY history in the usual format with every oddity the real one has."""
    c = sqlite3.connect(db)
    c.executescript(REPO._schema_sql())
    c.execute("CREATE TABLE IF NOT EXISTS bt_meta (key TEXT PRIMARY KEY, value TEXT)")
    rows = []
    for d in DAYS:
        first = 14 if d == DAYS[1] else 15               # one day is stamped a minute early (spot stamp repair)
        for m in range(375):
            px = 14800 + m * 0.3567 if d == DAYS[0] else 14800 + m * 0.25    # day one: four decimals, as in 2020
            rows.append((256265, ts_of(d, 9, first) + m * 60, "NIFTY", "NIFTY 50", "SPOT", 0.0, "", px, px + 3.05, px - 2.95, px + 1.1, 0, 0))
    tok = 1000
    for k in STRIKES:
        for side in ("CE", "PE"):
            tok += 1
            for d in DAYS[:4]:
                exp = BAD_EXP if (k == 14500 and d == DAYS[0]) else GOOD_EXP     # one contract-day carries a wrong expiry
                sym = build_nifty_symbol(date.fromisoformat(exp), float(k), side)
                for m in range(375):
                    px = round(120 + (k % 700) / 10 + m * 0.05, 2)
                    if k == 14700 and side == "CE" and d == DAYS[2] and m == 100:
                        o = h = lo = cl = 5000.0          # a flat spike (the sanitizer takes it out)
                    else:
                        o, h, lo, cl = px, px + 1.15, px - 0.95, px + 0.3
                    rows.append((tok, ts_of(d) + m * 60, "NIFTY", sym, side, float(k), exp, o, h, lo, cl, 10 + m, 5000 + m))
    # one token that names two contracts in turn (the week-rolling tokens of the Dhan backfill)
    for d, exp in ((DAYS[0], "2021-03-04"), (DAYS[4], "2021-03-10")):
        sym = build_nifty_symbol(date.fromisoformat(exp), 15100.0, "CE")
        for m in range(60):
            rows.append((7777, ts_of(d) + m * 60, "NIFTY", sym, "CE", 15100.0, exp, 40.0, 41.5, 39.25, 40.75, 1, 2))
    c.executemany(INS, rows)
    c.commit()
    c.close()
    return len(rows)


def twins(name):
    a, b = str(Path(TMP) / f"{name}_usual.db"), str(Path(TMP) / f"{name}_compact.db")
    n = build(a)
    shutil.copy2(a, b)
    return a, b, n


print("Converting")
A, B, N = twins("main")
before = dump(A)
rid_before = sqlite3.connect(B).execute("SELECT rowid, instrument_token, ts FROM backtest_candles_1m ORDER BY rowid").fetchall()
rep0 = CS.size_report(B)
seen = []
res = CS.convert(B, progress_cb=lambda p: seen.append(p["phase"]))
check("TC-CMP-0001", res.get("converted") and res["candles"] == N and fmt(B) == "view" and fmt(A) == "table",
      "a history file is converted in place and reports every candle", res)
check("TC-CMP-0001", dump(B) == before and len(before) == N, "after the conversion every candle reads back identical, value for value")
check("TC-CMP-0001", sqlite3.connect(B).execute("SELECT rowid, instrument_token, ts FROM backtest_candles_1m ORDER BY rowid").fetchall() == rid_before,
      "every candle keeps its row number (the sanitizer's watermark stays valid)")
check("TC-CMP-0001", [p for i, p in enumerate(seen) if i == 0 or seen[i - 1] != p] == ["copy", "check", "swap", "shrink"],
      "the steps are copy, check, swap, shrink, in that order", seen)
check("TC-CMP-0002", rep0["format"] == "usual" and CS.size_report(B)["format"] == "compact" and CS.size_report(str(Path(TMP) / "none.db"))["exists"] is False
      and rep0["need_copy_gb"] <= rep0["need_free_gb"], "the size report names the format and the room needed, and says when there is no file", rep0)
size_a, size_b = os.path.getsize(A), os.path.getsize(B)
check("TC-CMP-0002", size_b < 0.45 * size_a, "the converted file is less than 45% of the usual one", (size_a, size_b))
c = sqlite3.connect(B)
kinds = dict(c.execute("SELECT typeof(o), COUNT(*) FROM bt_c1m GROUP BY 1").fetchall())
check("TC-CMP-0003", kinds.get("integer", 0) > 0 and kinds.get("real", 0) > 300,
      "a two-decimal price is kept as whole paise; a four-decimal price is kept as it is, not rounded", kinds)
check("TC-CMP-0003", CS.encode_price(101.35) == 10135 and CS.encode_price(14800.3567) == 14800.3567 and CS.encode_price(0.05) == 5
      and CS.encode_price(None) is None and all(CS.encode_price(x / 100) / 100.0 == x / 100 for x in range(0, 300000, 7)),
      "whole paise is used only when it gives back exactly the same number")
check("TC-CMP-0001", CS.convert(B).get("already") is True and dump(B) == before, "converting a file that is already smaller changes nothing")
c.close()

print("Stops, failures and other writers")
S = str(Path(TMP) / "stop.db")


def fresh():
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(S + ext):
            os.remove(S + ext)
    shutil.copy2(A, S)


def left_alone():
    k = sqlite3.connect(S)
    try:
        names = {r[0] for r in k.execute("SELECT name FROM sqlite_master")}
        return CS.kind(k) == "table" and not names & {CS.CANDLES, CS.CONTRACTS, CS.GROUPS, CS.DIRTY} \
            and not [n for n in names if n.startswith("bt_compact_w")] and {"idx_bt1m_sym_ts", "idx_bt1m_under_exp_ts"} <= names
    finally:
        k.close()


old_chunk = CS.CHUNK
CS.CHUNK = 5000
for phase in ("copy", "check"):
    fresh()
    st = {"n": 0}

    def prog(p, phase=phase):
        if p["phase"] == phase and p["done"] > 0:
            st["n"] += 1
    r = CS.convert(S, progress_cb=prog, cancel_cb=lambda: st["n"] >= 2)
    check("TC-CMP-0004", r.get("cancelled") and left_alone() and dump(S) == before,
          f"a stop during the {phase} leaves the file exactly as it was, in the usual format", r)

fresh()
real_free = CS.free_gb
CS.free_gb = lambda p: 0.4
msg = raised(CS.convert, S)
CS.free_gb = real_free
check("TC-CMP-0005", "Not enough room" in msg and "0.4 GB" in msg and left_alone() and dump(S) == before,
      "with too little free disk nothing starts, and the message gives both figures", msg)
check("TC-CMP-0005", "no history file" in raised(CS.convert, str(Path(TMP) / "none.db")), "a missing file is refused in plain words")

fresh()
st = {"done": False}


def spoil(p):                                             # the copy of one candle goes wrong before the check
    if p["phase"] == "check" and not st["done"]:
        st["done"] = True
        k = sqlite3.connect(S)
        k.execute("UPDATE bt_c1m SET c = 1 WHERE rowid = (SELECT MAX(rowid) FROM bt_c1m)")
        k.commit()
        k.close()


msg = raised(CS.convert, S, progress_cb=spoil)
check("TC-CMP-0006", "did not pass" in msg and "Nothing was changed" in msg and left_alone() and dump(S) == before,
      "if one copied candle differs from the original, the old candles stay and the copy is thrown away", msg)

fresh()
st = {"done": False}
late = (424242, ts_of(DAYS[4], 15, 0), "NIFTY", "NIFTY21MAR16000CE", "CE", 16000.0, "2021-03-25", 1.0, 1.0, 1.0, 1.0, 0, 0)


def other_writer(p):                                      # a backfill writes while the check runs
    if p["phase"] == "check" and not st["done"]:
        st["done"] = True
        k = sqlite3.connect(S)
        k.execute(INS, late)
        k.commit()
        k.close()


msg = raised(CS.convert, S, progress_cb=other_writer)
check("TC-CMP-0007", "Something else wrote" in msg and left_alone() and late in dump(S) and len(dump(S)) == N + 1,
      "a candle written by something else during the run stops the swap; the file stays usual and keeps that candle", msg)
fresh()
st = {"done": False}


def other_update(p):                                      # same number of candles, one value changed
    if p["phase"] == "swap" and not st["done"]:
        st["done"] = True
        k = sqlite3.connect(S)
        k.execute("UPDATE backtest_candles_1m SET close = close + 1 WHERE instrument_token = 7777 AND ts = ?", (ts_of(DAYS[0]),))
        k.commit()
        k.close()


msg = raised(CS.convert, S, progress_cb=other_update)
check("TC-CMP-0007", "Something else wrote" in msg and left_alone() and len(dump(S)) == N,
      "a candle changed by something else after the check stops the swap too", msg)
st = {"done": False}


def boom(p):
    if p["phase"] == "check":
        raise RuntimeError("power cut")


fresh()
try:
    CS.convert(S, progress_cb=boom)
    crashed = False
except RuntimeError:
    crashed = True
check("TC-CMP-0006", crashed and left_alone() and dump(S) == before, "any other failure before the swap also leaves the file as it was")
r = CS.convert(S)
check("TC-CMP-0006", r.get("converted") and dump(S) == before, "a run after a failed one starts clean and converts")
CS.CHUNK = old_chunk

print("Reading")
QUERIES = {
    "all options of a day": ("SELECT ts, open, high, low, close, volume, oi, tradingsymbol, strike, instrument_type, expiry FROM backtest_candles_1m "
                             "WHERE underlying=? AND instrument_type IN ('CE','PE') AND ts>=? AND ts<? ORDER BY ts, tradingsymbol", ("NIFTY", ts_of(DAYS[1]), ts_of(DAYS[1]) + 86400)),
    "one expiry in a window": ("SELECT ts, close, tradingsymbol FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND instrument_type IN ('CE','PE') "
                               "AND ts>=? AND ts<? ORDER BY ts, tradingsymbol", ("NIFTY", GOOD_EXP, ts_of(DAYS[2]), ts_of(DAYS[3]))),
    "one contract by name": ("SELECT ts, open, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<? ORDER BY ts",
                             (build_nifty_symbol(date(2021, 3, 4), 14800.0, "PE"), ts_of(DAYS[0]), ts_of(DAYS[4]))),
    "one contract by token": ("SELECT ts, close, tradingsymbol, expiry FROM backtest_candles_1m WHERE instrument_token=? ORDER BY ts", (7777,)),
    "spot": ("SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts",
             ("NIFTY", ts_of(DAYS[0]), ts_of(DAYS[1]))),
    "days": ("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') AS d FROM backtest_candles_1m WHERE underlying=? AND instrument_type IN ('CE','PE') "
             "AND ts>=? AND ts<? ORDER BY d", ("NIFTY", 0, 2_000_000_000)),
    "expiries": ("SELECT DISTINCT expiry FROM backtest_candles_1m WHERE underlying=? ORDER BY 1", ("NIFTY",)),
    "last spot minute": ("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? AND expiry='' AND instrument_type='SPOT'", ("NIFTY",)),
    "totals": ("SELECT instrument_type, COUNT(*), SUM(volume), SUM(oi), MIN(low), MAX(high) FROM backtest_candles_1m GROUP BY 1 ORDER BY 1", ()),
}
ca, cb = sqlite3.connect(A), sqlite3.connect(B)
diff = [n for n, (q, a) in QUERIES.items() if ca.execute(q, a).fetchall() != cb.execute(q, a).fetchall() or not ca.execute(q, a).fetchall()]
check("TC-CMP-0008", not diff, "nine kinds of read the backtests make return the same rows from both formats", diff)


def plan(q, a):
    return " | ".join(r[3] for r in cb.execute("EXPLAIN QUERY PLAN " + q, a))


p1, p2, p3, p4 = (plan(*QUERIES[k]) for k in ("all options of a day", "one expiry in a window", "one contract by name", "one contract by token"))
check("TC-CMP-0009", "idx_btc1m_grp_ts (grp_id=? AND ts>? AND ts<?)" in p1 and "idx_btc1m_grp_ts (grp_id=? AND ts>? AND ts<?)" in p2,
      "a day of options and an expiry in a window are found by group and minute, not by scanning", (p1, p2))
check("TC-CMP-0009", "idx_btc_sym" in p3 and "sqlite_autoindex_bt_c1m_1 (contract_id=? AND ts>? AND ts<?)" in p3 and "sqlite_autoindex_bt_contracts_1" in p4,
      "one contract by name or by token is found by contract and minute", (p3, p4))
check("TC-CMP-0010", CAL._probe_days(ca, "NIFTY") == CAL._probe_days(cb, "NIFTY") == CAL._scan_days(cb, "NIFTY") == CS.option_days(cb, "NIFTY")
      and len(CS.option_days(cb, "NIFTY")) == 5, "the list of trading days is the same from both formats", CS.option_days(cb, "NIFTY"))
lo_, hi_ = ts_of(DAYS[1]), ts_of(DAYS[3])
cu = sqlite3.connect(B)
cu.execute("ATTACH DATABASE ? AS rec", (A,))
cu.execute(f"CREATE TEMP VIEW backtest_candles_1m AS SELECT {COLS} FROM main.backtest_candles_1m WHERE ts < {hi_ - 86400} "
           f"UNION ALL SELECT {COLS} FROM rec.backtest_candles_1m WHERE ts >= {hi_ - 86400}")
check("TC-CMP-0010", CS.option_day_rows(ca.cursor(), "NIFTY", lo_, hi_) == CS.option_day_rows(cb.cursor(), "NIFTY", lo_, hi_) == [("2021-03-02",), ("2021-03-03",)]
      and CS.option_day_rows(cu.cursor(), "NIFTY", lo_, hi_ + 86400) == [("2021-03-02",), ("2021-03-03",), ("2021-03-04",)] and CS.option_day_rows(cb, "X", 0, hi_) == [],
      "the days of a run's date range are the same from both formats, and a connection that combines the history with the recorder still reads through its combined view")
cu.close()
check("TC-CMP-0010", CS.inventory_rows(ca) == CS.inventory_rows(cb) and [r[1] for r in CS.inventory_rows(cb)] == ["OPTIONS", "SPOT"],
      "the data list (candles, days, first and last minute) is the same from both formats", CS.inventory_rows(cb))
check("TC-CMP-0010", CS.max_rowid(ca) == CS.max_rowid(cb) == N and CS.count(ca) == CS.count(cb) == N and CS.has_candles(cb) and CS.is_compact(cb)
      and not CS.is_compact(ca) and not CS.has_candles(sqlite3.connect(":memory:")), "the highest row number, the count and the format are told for either format")
# ── COMPACT_EDGES_20261225 ── first / last / how many, without reading every candle
def brute(c, fn, w="1", a=()):
    return c.execute(f"SELECT {fn}(ts) FROM backtest_candles_1m WHERE {w}", a).fetchone()[0]
toks = sorted(r[0] for r in ca.execute("SELECT DISTINCT instrument_token FROM backtest_candles_1m WHERE instrument_type='CE'"))
mid = toks[len(toks) // 2]
exps_ = [r[0] for r in ca.execute("SELECT DISTINCT expiry FROM backtest_candles_1m WHERE underlying='NIFTY' AND expiry<>'' ORDER BY 1")]
asks = [(fn, kw, w, a) for fn in ("MIN", "MAX") for kw, w, a in (
    ({}, "1", ()), ({"underlying": "NIFTY"}, "underlying=?", ("NIFTY",)),
    ({"underlying": "NIFTY", "instrument_type": "CE"}, "underlying=? AND instrument_type=?", ("NIFTY", "CE")),
    ({"underlying": "NIFTY", "instrument_type": "SPOT"}, "underlying=? AND instrument_type=?", ("NIFTY", "SPOT")),
    ({"underlying": "NIFTY", "expiry": exps_[0]}, "underlying=? AND expiry=?", ("NIFTY", exps_[0])),
    ({"underlying": "NIFTY", "instrument_type": "CE", "min_token": mid}, "underlying=? AND instrument_type=? AND instrument_token>=?", ("NIFTY", "CE", mid)),
    ({"underlying": "NIFTY", "expiry": exps_[-1], "min_token": mid}, "underlying=? AND expiry=? AND instrument_token>=?", ("NIFTY", exps_[-1], mid)),
    ({"underlying": "NOPE"}, "underlying=?", ("NOPE",)),
    ({"underlying": "NIFTY", "instrument_type": "CE", "min_token": 10 ** 15}, "instrument_token>=?", (10 ** 15,)))]
wrong = [(fn, kw) for fn, kw, w, a in asks if not (CS.edge_ts(ca, fn, **kw) == CS.edge_ts(cb, fn, **kw) == brute(ca, fn, w, a))]
check("TC-CMP-0027", not wrong and len(asks) == 18 and CS.edge_ts(cb, "MAX", "NOPE") is None,
      "the first and last minute of an underlying, a type, an expiry or a token range are the same from both formats, and nothing when there is none", wrong)
check("TC-CMP-0027", CS.expiries(ca, "NIFTY") == CS.expiries(cb, "NIFTY") == exps_ and len(exps_) >= 1 and CS.expiries(cb, "NOPE") == []
      and CS.max_expiry(ca, "NIFTY") == CS.max_expiry(cb, "NIFTY") == exps_[-1]
      and CS.max_expiry(ca, "NIFTY", exps_[0]) == CS.max_expiry(cb, "NIFTY", exps_[0]) is None
      and CS.max_expiry(ca, "NIFTY", "9999") == CS.max_expiry(cb, "NIFTY", "9999") == exps_[-1],
      "the expiry dates, and the latest one before a date, are the same from both formats", (CS.expiries(cb, "NIFTY"), exps_))
check("TC-CMP-0027", CS.span(ca, "NIFTY") == CS.span(cb, "NIFTY") == (brute(ca, "MIN"), brute(ca, "MAX"), N) and CS.span(cb, "NOPE") == CS.span(ca, "NOPE") == (None, None, 0),
      "first minute, last minute and candle count of an underlying are the same from both formats", (CS.span(ca, "NIFTY"), CS.span(cb, "NIFTY")))
# ── DAY_SOURCE_20261226 ── how many contracts a day holds
def brute_day(c, lo, hi, tok=None):
    out = {"CE": 0, "PE": 0}
    out.update(dict(c.execute("SELECT instrument_type, COUNT(DISTINCT tradingsymbol) FROM backtest_candles_1m WHERE underlying='NIFTY' "
                              "AND instrument_type IN ('CE','PE') AND ts>=? AND ts<?" + (" AND instrument_token>=?" if tok is not None else "")
                              + " GROUP BY 1", (lo, hi) + ((tok,) if tok is not None else ()))))
    return out
day_asks = [(ts_of(d, 0, 0), ts_of(d, 0, 0) + 86400, tok) for d in DAYS + [DAYS[0] - timedelta(days=3)] for tok in (None, mid, 10 ** 15)]
wrong = [x for x in day_asks if not (CS.day_contracts(ca, "NIFTY", x[0], x[1], x[2]) == CS.day_contracts(cb, "NIFTY", x[0], x[1], x[2]) == brute_day(ca, *x))]
some = CS.day_contracts(cb, "NIFTY", day_asks[0][0], day_asks[0][1])
part = CS.day_contracts(cb, "NIFTY", day_asks[1][0], day_asks[1][1], mid)
day_sql = []
cb.set_trace_callback(day_sql.append)
CS.day_contracts(cb, "NIFTY", day_asks[0][0], day_asks[0][1], mid)
cb.set_trace_callback(None)
day_plan = " | ".join(r[3] for q_ in day_sql if "bt_c1m" in q_ for r in cb.execute("EXPLAIN QUERY PLAN " + q_))
check("TC-CMP-0029", not wrong and len(day_asks) == 18 and some["CE"] > 0 and some["PE"] > 0 and 0 < part["CE"] < some["CE"]
      and CS.day_contracts(cb, "NOPE", day_asks[0][0], day_asks[0][1]) == {"CE": 0, "PE": 0},
      "how many calls and puts a day holds, for all contracts or only those from a token upward, is the same from both formats", (wrong, some, part))
check("TC-CMP-0029", "SEARCH c USING" in day_plan and "SCAN c" not in day_plan, "on the smaller format the day's contracts are found through the candles' own index, not by reading every candle", day_plan)
seen_sql = []
cb.set_trace_callback(seen_sql.append)
CS.edge_ts(cb, "MAX", "NIFTY", "CE"); CS.edge_ts(cb, "MAX", "NIFTY", "CE", min_token=mid); CS.expiries(cb, "NIFTY")
cb.set_trace_callback(None)
plans = [" | ".join(r[3] for r in cb.execute("EXPLAIN QUERY PLAN " + q)) for q in seen_sql if q.lstrip().upper().startswith("SELECT") and "bt_c1m" in q]
check("TC-CMP-0027", len(plans) == 3 and not any("SCAN c" in x for x in plans) and all("SEARCH c USING" in x for x in plans),
      "on the smaller format each of these is answered by index steps, never by reading every candle", plans)
ca.close()
cb.close()

print("Writing")


def both(fn):
    out = []
    for db in (A, B):
        k = sqlite3.connect(db)
        out.append(fn(k))
        k.commit()
        k.close()
    return out[0] == out[1] and dump(A) == dump(B), out


T0 = ts_of(DAYS[4], 10, 0)
SYM = build_nifty_symbol(date(2021, 3, 4), 14800.0, "CE")
TOK = 1007
new = [(TOK, T0 + i * 60, "NIFTY", SYM, "CE", 14800.0, GOOD_EXP, 9.05 + i, 9.9 + i, 8.15 + i, 9.5 + i, 3, 4) for i in range(5)]
again = [(r[0], r[1], *r[2:7], 77.0, 78.0, 76.0, 77.5, 30, 40) for r in new[:3]]
n0 = len(dump(A))
ok, _ = both(lambda k: CS.upsert(k, UPD, new, on_conflict="update"))
check("TC-CMP-0011", ok and len(dump(A)) == n0 + 5, "new candles written by a backfill land the same in both formats")
ok, _ = both(lambda k: CS.upsert(k, IGN, again, on_conflict="ignore"))
check("TC-CMP-0011", ok and new[0] in dump(B), "a writer that keeps the old candle (ignore) keeps it in both formats")
ok, _ = both(lambda k: CS.upsert(k, UPD, again, on_conflict="update"))
check("TC-CMP-0011", ok and again[0] in dump(B) and new[0] not in dump(B) and len(dump(B)) == n0 + 5, "a writer that refreshes the prices (update) refreshes them in both formats")
ok, _ = both(lambda k: CS.upsert(k, REP, [new[1]], on_conflict="replace"))
check("TC-CMP-0011", ok and new[1] in dump(B), "a writer that replaces the candle (replace) replaces it in both formats")
# the shared token: a second contract writes minutes the first already holds
t7 = ts_of(DAYS[0])
other = build_nifty_symbol(date(2021, 3, 10), 15100.0, "CE")
clash = [(7777, t7 + i * 60, "NIFTY", other, "CE", 15100.0, "2021-03-10", 55.0, 56.0, 54.0, 55.5, 9, 9) for i in range(3)]
for mode, sql in (("ignore", IGN), ("update", UPD), ("replace", REP)):
    ok, _ = both(lambda k: CS.upsert(k, sql, clash, on_conflict=mode))
    one = sqlite3.connect(B).execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_token=7777 AND ts=?", (t7,)).fetchone()[0]
    check("TC-CMP-0012", ok and one == 1, f"a token that names two contracts still holds one candle a minute ({mode}), the same one in both formats", one)
# plain SQL on the view, as the repair tools and the recorder write it
ok, _ = both(lambda k: k.execute(REP, (TOK, T0 + 600, "NIFTY", SYM, "CE", 14800.0, GOOD_EXP, 1.05, 1.1, 1.0, 1.05, 1, 1)) and None)
ok2, _ = both(lambda k: k.execute(f"INSERT INTO backtest_candles_1m ({', '.join(CS.COLS[:11])}) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                  (TOK, T0 + 660, "NIFTY", SYM, "CE", 14800.0, GOOD_EXP, 2.0, 2.0, 2.0, 2.0)) and None)
ok3, _ = both(lambda k: k.execute("UPDATE backtest_candles_1m SET open=open*2, high=high*2, low=low*2, close=close*2 WHERE underlying='NIFTY' "
                                  "AND instrument_type='SPOT' AND ts<?", (ts_of(DAYS[0], 9, 20),)) and None)
ok4, _ = both(lambda k: k.execute("DELETE FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=?", (SYM, T0 + 600)) and None)
check("TC-CMP-0013", ok and ok2 and ok3 and ok4, "plain INSERT, INSERT OR REPLACE, UPDATE and DELETE statements change the same candles in both formats; a writer that leaves out volume gets 0",
      (ok, ok2, ok3, ok4))
k = sqlite3.connect(B)
CS.ensure_schema(k, REPO._schema_sql())
CS.ensure_schema(k, "CREATE TABLE IF NOT EXISTS backtest_candles_1m (x); CREATE INDEX IF NOT EXISTS idx_bt1m_under_type_ts ON backtest_candles_1m (underlying, instrument_type, ts);"
                    "CREATE TABLE IF NOT EXISTS other_t (a); CREATE INDEX IF NOT EXISTS other_i ON other_t (a);")
names = {r[0] for r in k.execute("SELECT name FROM sqlite_master")}
k.close()
check("TC-CMP-0014", fmt(B) == "view" and "other_i" in names and "idx_bt1m_under_type_ts" not in names and dump(A) == dump(B),
      "the app's start-up schema script runs on a smaller file without error and leaves it smaller; other tables and indexes are still made")
real_path = REPO.DB_OVERRIDE if hasattr(REPO, "DB_OVERRIDE") else None

print("Repair tools")
ra, rb = STAMP.ensure_spot_stamps(A, log=quiet), STAMP.ensure_spot_stamps(B, log=quiet)
check("TC-CMP-0015", ra == rb and ra["days_repaired"] == 1 and ra["rows_moved"] == 375 and dump(A) == dump(B),
      "the spot-stamp repair moves the same early day by a minute in both formats", (ra, rb))
ra, rb = MAINT.ensure_expiry_era_labels(A, log=quiet), MAINT.ensure_expiry_era_labels(B, log=quiet)
check("TC-CMP-0015", ra == rb and ra["status"] == "repaired" and ra["rows"] >= 750 and dump(A) == dump(B)
      and not dump(B, f"WHERE expiry='{BAD_EXP}'"), "the expiry-label repair renames the same candles and counts the same rows in both formats", (ra, rb))
ra, rb = SAN.ensure_corpus_sane(A), SAN.ensure_corpus_sane(B)
ra.pop("elapsed_ms"), rb.pop("elapsed_ms")
quar = [sqlite3.connect(d).execute(f"SELECT tradingsymbol, ts, close, reason FROM {SAN.QUAR_TABLE} ORDER BY 1, 2").fetchall() for d in (A, B)]
check("TC-CMP-0015", ra == rb and ra["ok"] and ra["quarantined_rows"] >= 1 and quar[0] == quar[1] and any(q[2] == 5000.0 for q in quar[1]) and dump(A) == dump(B),
      "the sanitizer takes the same spike out of both formats and keeps it in quarantine", (ra, rb))
ra, rb = SAN.ensure_corpus_sane(A), SAN.ensure_corpus_sane(B)
check("TC-CMP-0015", ra.get("reason") == rb.get("reason") == "already sane (stamped)", "a second sanitizer run is the one-step fast path in both formats", (ra, rb))

# a stock history with two price frames and junk strikes (the corpus-health repair), in the loose schema those files have
EX = date(2025, 8, 26)


def build_stock(db):
    k = sqlite3.connect(db)
    k.execute("""CREATE TABLE backtest_candles_1m (instrument_token INTEGER NOT NULL, ts INTEGER NOT NULL, underlying TEXT NOT NULL,
        tradingsymbol TEXT NOT NULL, instrument_type TEXT NOT NULL, strike REAL NOT NULL, expiry TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL, volume INTEGER DEFAULT 0, oi INTEGER DEFAULT 0, PRIMARY KEY (instrument_token, ts))""")
    tok = [0]

    def ins(d, sym, typ, strike, px, vol=0):
        tok[0] += 1
        k.execute("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)",
                  (tok[0], ts_of(d) + (tok[0] % 300) * 60, "X", sym, typ, strike, "2025-09-30", px, px, px, px, vol))
    d = date(2025, 8, 18)
    while d <= date(2025, 9, 5):
        if d.weekday() < 5:
            ins(d, "X-SPOT", "SPOT", 0, 800.0)
            if d < EX:
                for s in range(1500, 1701, 20):
                    ins(d, f"X{s}CE", "CE", float(s), 20.0)
                for s in (700, 780, 800, 900):
                    ins(d, f"X{s}CE", "CE", float(s), 20.0)
                ins(d, "X122CE", "CE", 122.0, 90.0)
                ins(d, "X3620CE", "CE", 3620.0, None, None)          # an empty price and volume, kept as they are
            else:
                for s in range(750, 851, 10):
                    ins(d, f"X{s}CE", "CE", float(s), 20.0)
                ins(d, "X175CE", "CE", 175.0, 50.0)
        d += timedelta(days=1)
    k.commit()
    k.close()


XA, XB = str(Path(TMP) / "X_usual.db"), str(Path(TMP) / "X_compact.db")
build_stock(XA)
shutil.copy2(XA, XB)
r = CS.convert(XB)
empties = [row for row in dump(XB) if row[7] is None and row[11] is None]
check("TC-CMP-0003", r.get("converted") and dump(XA) == dump(XB) and len(empties) >= 5, "an empty price or volume in an old stock file stays empty, not zero", len(empties))
sa, sb = CH.frame_scan(XA, "X", factor=2.0), CH.frame_scan(XB, "X", factor=2.0)
check("TC-CMP-0016", sa == sb and not CH.summarize_scan(sb)["clean"], "the price-frame scan of a stock file gives the same census from both formats")
pa = CH.repair_frame_split(XA, "X", ex_date=EX.isoformat(), factor=2.0, dry_run=False, backup=False)
pb = CH.repair_frame_split(XB, "X", ex_date=EX.isoformat(), factor=2.0, dry_run=False, backup=False)
for p in (pa, pb):
    for key in ("backup", "db", "elapsed_s"):
        p.pop(key, None)
check("TC-CMP-0016", pa == pb and pa["pre_options_delete"] == 36 and pa["spot_rows_rescaled"] == 6 and dump(XA) == dump(XB),
      "the price-frame repair deletes the same strikes and rescales the same spot in both formats", (pa, pb))
JUNK = (990001, ts_of(date(2025, 9, 3), 11, 0), "X", "X95CE", "CE", 95.0, "2025-09-30", 700.0, 700.0, 700.0, 700.0, 0, 0)
for db in (XA, XB):
    k = sqlite3.connect(db)
    k.execute(INS, JUNK)
    k.commit()
    k.close()
n_before = len(dump(XB))
qa = CH.prune_out_of_frame(XA, "X", factor=1.0, dry_run=False, backup=False)
qb = CH.prune_out_of_frame(XB, "X", factor=1.0, dry_run=False, backup=False)
for p in (qa, qb):
    for key in ("backup", "db", "elapsed_s"):
        p.pop(key, None)
check("TC-CMP-0016", qa == qb and dump(XA) == dump(XB) and JUNK not in dump(XB) and len(dump(XB)) < n_before,
      "pruning out-of-frame strikes removes the same candles in both formats", (qa, qb))
ya, yb = CH.resync_sanitizer(XA), CH.resync_sanitizer(XB)
check("TC-CMP-0016", {k: v for k, v in ya.items() if k not in ("db", "elapsed_s")} == {k: v for k, v in yb.items() if k not in ("db", "elapsed_s")},
      "the sanitizer resync reports the same from both formats", (ya, yb))

print("New files and giving room back")
E = str(Path(TMP) / "empty.db")
k = sqlite3.connect(E)
CS.create_compact(k)
CS.create_compact(k)                                     # twice is harmless
CS.upsert(k, REP, new, on_conflict="replace")
k.commit()
got = k.execute(f"SELECT {COLS} FROM backtest_candles_1m ORDER BY ts").fetchall()
k.close()
check("TC-CMP-0014", got == new and fmt(E) == "view", "a new, empty history can start in the smaller format and takes candles")
k = sqlite3.connect(B)
k.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='PE'")
k.commit()
k.close()
kept = dump(B)
CS.free_gb = lambda p: 0.0
msg = raised(CS.shrink, B)
CS.free_gb = real_free
r = CS.shrink(B)
check("TC-CMP-0002", "Not enough room" in msg and r["shrunk_only"] and os.path.getsize(B) < size_b and dump(B) == kept and CS.size_report(B)["reclaim_gb"] == 0,
      "giving freed room back to the disk makes the file smaller, loses nothing, and is refused in plain words when the disk is too full", (msg, r))

shutil.rmtree(TMP, ignore_errors=True)
shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
