# backend/app/backtest/dhan/test_nifty_download.py
# ── DAY_SOURCE_20261226 ── TC-DSRC-0001…0019
# The NIFTY download from Dhan as Dhan answers today (two days a request), and the rule
# that says whether a day's downloaded chain is whole. Dhan is a fake here: no network,
# no token. Hermetic: HOME is a temp folder.
#
#   cd backend && python3 app/backtest/dhan/test_nifty_download.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent.parent))     # backend/
HOME = tempfile.mkdtemp(prefix="nifty_download_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.backtest.dhan import dhan_backfill as B                       # noqa: E402
from app.backtest.dhan import dhan_spot_backfill as S                  # noqa: E402
from app.backtest.dhan.dhan_client import DhanDataError, RollingSeries  # noqa: E402
from app.backtest.repo import backtest_repo as REPO                    # noqa: E402
from app.backtest.util import compact_store as CS                      # noqa: E402
from app.backtest.util import day_source as DS                         # noqa: E402
from app.backtest.engine.expiry_calendar import expected_expiry_for_day  # noqa: E402
from app.event_bus.audit_logger import audit_muted                     # noqa: E402
from app.recorder import rec_db as RD                                  # noqa: E402
from app.utils.app_paths import APP_HOME                               # noqa: E402

assert str(APP_HOME).startswith(HOME), APP_HOME
IST = timezone(timedelta(hours=5, minutes=30))
TMP = tempfile.mkdtemp(prefix="nifty_download_test_")
OK, FAILS = [0], []
D = date
COLS = ", ".join(CS.COLS)
WAITS = []
B._sleep = WAITS.append                                # no real waiting between tries
S.time.sleep = lambda s: None


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:500]}]")


def ts_of(d, hh=9, mm=15):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def weekdays(a, b, shut=()):
    d = a
    while d <= b:
        if d.weekday() < 5 and d not in shut:
            yield d
        d += timedelta(days=1)


class FakeDhan:
    """Stands in for DhanDataClient.fetch_rolling_option as Dhan answered in Dec 2026:
    from and to both included, at most `max_apart` days apart (else DH-905), 3 candles a
    weekday, strike = 24,000 + 50 x offset."""

    def __init__(self, shut=(), max_apart=1, fail=None, auth_after=None):
        self.calls, self.shut, self.max_apart = [], set(shut), max_apart
        self.fail, self.auth_after = dict(fail or {}), auth_after

    def fetch_rolling_option(self, **kw):
        self.calls.append(kw)
        if self.auth_after is not None and len(self.calls) > self.auth_after:
            raise DhanDataError("Dhan error 807: Access token expired — regenerate on web.dhan.co")
        a, b = D.fromisoformat(kw["from_date"]), D.fromisoformat(kw["to_date"])
        if (b - a).days > self.max_apart:
            raise DhanDataError("Dhan error DH-905: Input exception — bad/missing parameter (note: expiryCode is 1-based)")
        key = (kw["strike"], kw["option_type"], kw["from_date"])
        if self.fail.get(key, 0) > 0:
            self.fail[key] -= 1
            raise DhanDataError("network error: ReadTimeout()")
        off = 0 if kw["strike"] == "ATM" else int(kw["strike"][3:])
        rows = [(ts_of(d, 9, 15 + m), 24000.0 + 50 * off, 100.0 + m) for d in weekdays(a, b, self.shut) for m in range(3)]
        if not rows:
            return None
        n = len(rows)
        return RollingSeries(timestamp=[r[0] for r in rows], open=[r[2] for r in rows], high=[r[2] + 1 for r in rows],
                             low=[r[2] - 1 for r in rows], close=[r[2] for r in rows], volume=[10] * n,
                             strike=[r[1] for r in rows], spot=[24010.0] * n, oi=[5] * n, iv=[12.0] * n)


def new_db(name, compact=False):
    path = str(Path(TMP) / f"{name}.db")
    c = sqlite3.connect(path)
    if compact:
        CS.create_compact(c)
    CS.ensure_schema(c, REPO._schema_sql())
    c.commit()
    c.close()
    return path


def q(path, sql, args=()):
    c = sqlite3.connect(path)
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def dump(path):
    return q(path, f"SELECT {COLS} FROM backtest_candles_1m ORDER BY tradingsymbol, ts")


def chain(path, d):
    c = sqlite3.connect(path)
    try:
        return DS.dhan_chain(c, d.isoformat()), DS.dhan_chain_whole(c, d.isoformat())
    finally:
        c.close()


def run(path, client, a, b, **kw):
    with audit_muted():
        return B.backfill_nifty_dhan(db_path=path, client=client, date_from=a, date_to=b, **kw)


def spans(client):
    return {(D.fromisoformat(k["to_date"]) - D.fromisoformat(k["from_date"])).days for k in client.calls}


A, Z = D(2026, 9, 7), D(2026, 9, 18)                   # Mon … Fri of the next week: 10 weekdays
DAYS = list(weekdays(A, Z))

print("Option download: two days a request")
P1 = new_db("usual")
f = FakeDhan()
r = run(P1, f, A, Z)
check("TC-DSRC-0001", B._pieces(DAYS) == [(D(2026, 9, 7), D(2026, 9, 8)), (D(2026, 9, 9), D(2026, 9, 10)), (D(2026, 9, 11), D(2026, 9, 11)),
                                          (D(2026, 9, 14), D(2026, 9, 15)), (D(2026, 9, 16), D(2026, 9, 17)), (D(2026, 9, 18), D(2026, 9, 18))],
      "two neighbouring days are one piece, a lone day (a Friday, a day after a gap) is its own", B._pieces(DAYS))
check("TC-DSRC-0001", len(f.calls) == 6 * 42 == r["requests"] and spans(f) == {0, 1} and r["days_asked"] == 10 and r["days_covered"] == 10
      and r["rows_upserted"] == 10 * 42 * 3 and not r["errors"] and r["stopped"] is None and r["days_failed"] == [] and r["days_closed"] == [],
      "ten weekdays cost six pieces of 42 requests, none of them more than a day apart, and every candle is stored", (len(f.calls), spans(f), r))
check("TC-DSRC-0001", all(chain(P1, d) == ({"CE": 21, "PE": 21}, True) for d in DAYS) and chain(P1, D(2026, 9, 4))[1] is False,
      "each downloaded day holds 21 calls and 21 puts and counts as whole; a day that was not asked for does not", [chain(P1, d) for d in DAYS[:2]])
exp = {d.isoformat(): expected_expiry_for_day(d).isoformat() for d in DAYS}
got = {r_[0]: r_[1] for r_ in q(P1, "SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes'), expiry FROM backtest_candles_1m")}
check("TC-DSRC-0002", got == exp and len(set(exp.values())) >= 2 and all(t >= DS.DHAN_TOKEN_FLOOR for (t,) in q(P1, "SELECT DISTINCT instrument_token FROM backtest_candles_1m")),
      "every candle carries the weekly expiry of its own day, and a downloaded token", (got, exp))
f2 = FakeDhan()
r2 = run(P1, f2, A, Z)
before = dump(P1)
check("TC-DSRC-0003", len(f2.calls) == 0 and r2["days_already"] == 10 and r2["days_asked"] == 0 and r2["rows_upserted"] == 0,
      "a second run over days that are already whole asks Dhan for nothing", (len(f2.calls), r2))
f3 = FakeDhan()
r3 = run(P1, f3, A, Z, refetch=True)
check("TC-DSRC-0003", len(f3.calls) == 6 * 42 and r3["days_already"] == 0 and dump(P1) == before,
      "asked to fetch again, it downloads every day again and the history ends up the same", (len(f3.calls), r3["days_already"]))
f4 = FakeDhan()
run(new_db("weekend"), f4, D(2026, 9, 11), D(2026, 9, 14))
check("TC-DSRC-0004", {(k["from_date"], k["to_date"]) for k in f4.calls} == {("2026-09-11", "2026-09-11"), ("2026-09-14", "2026-09-14")},
      "a weekend is never asked for: Friday and Monday are two requests of one day each", {(k["from_date"], k["to_date"]) for k in f4.calls})

print("Days that are left alone, and days the market was shut")
P2 = new_db("skip")
f = FakeDhan(shut={D(2026, 9, 9), D(2026, 9, 11)})
r = run(P2, f, A, Z, skip_days=["2026-09-14", "2026-09-15"])
asked = {k["from_date"] for k in f.calls} | {k["to_date"] for k in f.calls}
check("TC-DSRC-0005", r["days_recorded"] == 2 and not ({"2026-09-14", "2026-09-15"} & asked) and chain(P2, D(2026, 9, 14))[0] == {"CE": 0, "PE": 0}
      and chain(P2, D(2026, 9, 16))[1] is True,
      "a day recorded on this machine is never asked for and gets no downloaded candle; the days around it are downloaded", (r["days_recorded"], sorted(asked)))
lone = [k for k in f.calls if k["from_date"] == "2026-09-11"]
check("TC-DSRC-0006", len(lone) == 1 and lone[0]["strike"] == "ATM" and lone[0]["option_type"] == "CALL" and r["days_closed"] == ["2026-09-09", "2026-09-11"]
      and chain(P2, D(2026, 9, 10))[1] is True and chain(P2, D(2026, 9, 9))[0] == {"CE": 0, "PE": 0} and not r["errors"],
      "a day the market was shut costs one request, is listed as shut, and the open day beside it is stored whole", (len(lone), r["days_closed"]))

print("When Dhan refuses, fails or the run is stopped")
P3 = new_db("oneday")
f = FakeDhan(max_apart=0)
r = run(P3, f, A, D(2026, 9, 10))
check("TC-DSRC-0007", all(chain(P3, d)[1] for d in weekdays(A, D(2026, 9, 10))) and len(f.calls) == 3 + 41 * 2 + 42 * 2 == r["requests"]
      and sum(1 for k in f.calls if k["from_date"] != k["to_date"]) == 1 and not r["errors"],
      "when Dhan refuses two days in one request the run goes on day by day, after one refused request, and stores every day", (len(f.calls), r["errors"]))
P4 = new_db("fail")
WAITS.clear()
f = FakeDhan(fail={("ATM+3", "PUT", "2026-09-09"): 99, ("ATM-2", "CALL", "2026-09-07"): 2})
r = run(P4, f, A, Z)
check("TC-DSRC-0008", r["days_failed"] == ["2026-09-09", "2026-09-10"] and len(r["errors"]) == 1 and "ATM+3" in r["errors"][0]
      and chain(P4, D(2026, 9, 9))[0] == chain(P4, D(2026, 9, 10))[0] == {"CE": 0, "PE": 0} and r["stopped"] is None,
      "a piece with one strike that never arrives is not stored at all (no thin day), and is listed as not stored", (r["days_failed"], r["errors"], chain(P4, D(2026, 9, 9))))
check("TC-DSRC-0008", all(chain(P4, d)[1] for d in DAYS if d.day not in (9, 10)) and r["days_covered"] == 8,
      "the pieces before and after a failed one are stored whole", [(d.isoformat(), chain(P4, d)) for d in DAYS])
check("TC-DSRC-0009", WAITS[:2] == [2.0, 6.0] and chain(P4, D(2026, 9, 7))[1] is True and sum(1 for k in f.calls if (k["strike"], k["option_type"], k["from_date"]) == ("ATM-2", "CALL", "2026-09-07")) == 3,
      "a request that fails is tried again (after 2 s, then 6 s) and the piece is stored when it then arrives", WAITS[:4])
f5 = FakeDhan()
r5 = run(P4, f5, A, Z)
check("TC-DSRC-0009", {k["from_date"] for k in f5.calls} == {"2026-09-09"} and len(f5.calls) == 42 and all(chain(P4, d)[1] for d in DAYS) and r5["days_already"] == 8,
      "running it again asks only for the days that were not stored", (sorted({k["from_date"] for k in f5.calls}), r5["days_already"]))
P5 = new_db("stop")
f = FakeDhan(fail={("ATM", "PUT", x): 99 for x in ("2026-09-07", "2026-09-09", "2026-09-11", "2026-09-14")})
r = run(P5, f, A, Z)
check("TC-DSRC-0010", r["stopped"] and "3 pieces in a row" in r["stopped"] and "2026-09-14" not in {k["from_date"] for k in f.calls} and len(r["errors"]) == 3
      and dump(P5) == [],
      "after three pieces in a row fail the run stops, says so, asks for nothing more and has stored nothing thin", (r["stopped"], len(r["errors"])))
P6 = new_db("auth")
f = FakeDhan(auth_after=50)
try:
    run(P6, f, A, Z)
    raised = ""
except DhanDataError as e:
    raised = str(e)
check("TC-DSRC-0011", "807" in raised and len(f.calls) == 51 and chain(P6, D(2026, 9, 7))[1] is True and chain(P6, D(2026, 9, 9))[0] == {"CE": 0, "PE": 0},
      "when Dhan refuses the login the run stops at once with Dhan's reason; the piece that was complete is stored, the one in hand is not", (raised, len(f.calls)))
P7 = new_db("cancel")
f = FakeDhan()
r = run(P7, f, A, Z, cancel_cb=lambda: len(f.calls) >= 60)
check("TC-DSRC-0012", r.get("cancelled") is True and chain(P7, D(2026, 9, 8))[1] is True and chain(P7, D(2026, 9, 9))[0] == {"CE": 0, "PE": 0} and len(f.calls) == 60,
      "a cancelled run keeps the pieces that were complete and writes nothing of the piece in hand", (r, len(f.calls)))
seen = []
run(new_db("prog"), FakeDhan(), A, D(2026, 9, 8), progress_cb=seen.append)
check("TC-DSRC-0012", seen and seen[-1]["done"] == seen[-1]["planned"] == 42 and seen[-1]["chunk"] == "2026-09-07..2026-09-08" and seen[-1]["pieces"] == 1,
      "progress counts requests of the pieces that will really be asked for", seen[-1:])

print("The smaller history format")
P8 = new_db("compact", compact=True)
f = FakeDhan(shut={D(2026, 9, 9)})
r8 = run(P8, f, A, Z)
P9 = new_db("usual2")
run(P9, FakeDhan(shut={D(2026, 9, 9)}), A, Z)
c8 = sqlite3.connect(P8)
check("TC-DSRC-0013", CS.is_compact(c8) and dump(P8) == dump(P9) and len(dump(P8)) == 9 * 42 * 3 and all(chain(P8, d) == chain(P9, d) for d in DAYS)
      and len(run(P8, FakeDhan(shut={D(2026, 9, 9)}), A, Z)["days_closed"]) == 1,
      "a history in the smaller format takes the same candles, and a second run asks only about the shut day again", (len(dump(P8)), len(dump(P9))))
c8.close()

print("Is a day's downloaded chain whole?")
P10 = new_db("whole")
c = sqlite3.connect(P10)
INS = f"INSERT INTO backtest_candles_1m ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"


def put(day, n_ce, n_pe, base):
    rows = []
    for i in range(n_ce):
        rows.append((base + i, ts_of(day), "NIFTY", f"NIFTY26S{day.day:02d}{24000 + 50 * i}CE", "CE", 24000.0 + 50 * i, "2026-09-29", 1.0, 1.0, 1.0, 1.0, 1, 1))
    for i in range(n_pe):
        rows.append((base + 500 + i, ts_of(day), "NIFTY", f"NIFTY26S{day.day:02d}{24000 + 50 * i}PE", "PE", 24000.0 + 50 * i, "2026-09-29", 1.0, 1.0, 1.0, 1.0, 1, 1))
    c.executemany(INS, rows)


F = DS.DHAN_TOKEN_FLOOR
put(D(2026, 9, 21), 15, 15, F + 1000)           # just whole
put(D(2026, 9, 22), 14, 15, F + 3000)           # one call short
put(D(2026, 9, 23), 2, 1, F + 5000)             # a stray contract or two
put(D(2026, 9, 24), 30, 30, 700000)             # a full chain, but recorded (Kite) tokens
c.commit()
check("TC-DSRC-0014", DS.dhan_whole_days(c, ["2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25"]) == ["2026-09-21"]
      and DS.dhan_chain(c, "2026-09-22") == {"CE": 14, "PE": 15} and DS.dhan_chain(c, "2026-09-24") == {"CE": 0, "PE": 0} and DS.WHOLE_SIDE == 15,
      "whole means 15 or more calls and 15 or more puts with a downloaded token: one short, a stray contract and a chain of recorded tokens are not whole",
      [DS.dhan_chain(c, f"2026-09-{n}") for n in (21, 22, 23, 24)])
c.close()
check("TC-DSRC-0014", DS.DHAN_TOKEN_FLOOR == RD.DHAN_TOKEN_FLOOR == B._SURROGATE_BASE,
      "the download, the recorder and the day rule agree on where downloaded tokens begin")
check("TC-DSRC-0015", DS.recorded_clean_days() == set(), "without a recorder on the machine no day counts as recorded")
rc = RD.connect()
rc.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES ('2026-09-14', 'clean')")
rc.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES ('2026-09-15', 'partial')")
rc.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES ('2026-09-16', 'lost')")
rc.commit()
rc.close()
check("TC-DSRC-0015", DS.recorded_clean_days() == {"2026-09-14"}, "only the days the recorder graded clean count as recorded", DS.recorded_clean_days())

print("Spot download")


class FakeSpot:
    """Dhan's index answer of Dec 2026: 1m candles stamped at their start, from before the
    open when asked, WITHOUT the candle that starts at the from-time."""

    def __init__(self, shift=0, first_min=9 * 60 + 15):
        self.calls, self.shift, self.first_min = [], shift, first_min

    def __call__(self, client_id, token, interval, dfrom, dto):
        self.calls.append((dfrom, dto))
        f0 = datetime.strptime(dfrom, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        t0 = datetime.strptime(dto, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        ts, px = [], []
        for d in weekdays(f0.date(), t0.date()):
            for m in [9 * 60 + 7] + list(range(self.first_min, 15 * 60 + 30)):     # one pre-open tick, then the session
                at = datetime(d.year, d.month, d.day, m // 60, m % 60, tzinfo=IST)
                if at <= f0 or at > t0:                                             # the candle AT the from-time is left out
                    continue
                ts.append(int(at.timestamp()) + self.shift)
                px.append(24000.0 + m)
        return {"timestamp": ts, "open": px, "high": px, "low": px, "close": px, "volume": [0] * len(ts)}


TODAY = D(2026, 12, 26)
fs = FakeSpot()
S._fetch = fs
o1 = S.detect_stamp_offset("c", "t", today=TODAY)
fs_first = FakeSpot()


def from_open(client_id, token, interval, dfrom, dto):     # what the old request (from 09:15:00) got: day one begins at 09:16
    return fs_first(client_id, token, interval, dfrom.replace("09:00:00", "09:15:00"), dto)


S._fetch = from_open
o2 = S.detect_stamp_offset("c", "t", today=TODAY)
S._fetch = FakeSpot(shift=60)
o3 = S.detect_stamp_offset("c", "t", today=TODAY)
S._fetch = FakeSpot(first_min=9 * 60 + 20)
try:
    S.detect_stamp_offset("c", "t", today=TODAY)
    o4 = ""
except S.DhanSpotError as e:
    o4 = str(e)
check("TC-DSRC-0016", o1 == 0 and o2 == 0 and fs.calls[0][0].endswith("09:00:00"),
      "candles stamped at their start are stored as they are, also when the first day of the answer begins at 09:16 (the fault that stored BankNifty a minute early)", (o1, o2, fs.calls[:1]))
check("TC-DSRC-0016", o3 == -60 and "09:20" in o4,
      "candles stamped at their close are moved back a minute; any other first minute is refused, not guessed", (o3, o4))
P11 = new_db("spot")
c = sqlite3.connect(P11)
c.execute(INS, (S.SPOT_TOKEN, ts_of(D(2026, 9, 15), 9, 15), "NIFTY", S.SPOT_SYMBOL, "SPOT", 0, "", 7.0, 7.0, 7.0, 7.0, 0, 0))
c.commit()
c.close()
fs = FakeSpot()
S._fetch = fs
with audit_muted():
    rs = S.backfill_nifty_spot(db_path=P11, client_id="c", access_token="t", date_from=D(2026, 9, 14), date_to=D(2026, 9, 18),
                               skip_days=["2026-09-15"])
firsts = dict(q(P11, "SELECT date(ts,'unixepoch','+5 hours','+30 minutes'), MIN(ts) FROM backtest_candles_1m WHERE instrument_type='SPOT' GROUP BY 1"))
counts = dict(q(P11, "SELECT date(ts,'unixepoch','+5 hours','+30 minutes'), COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT' GROUP BY 1"))
kept = q(P11, "SELECT open FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts=?", (ts_of(D(2026, 9, 15), 9, 15),))
check("TC-DSRC-0017", sorted(counts) == ["2026-09-14", "2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18"]
      and all(firsts[d] == ts_of(D.fromisoformat(d), 9, 15) for d in counts) and counts["2026-09-14"] == counts["2026-09-18"] == 375,
      "every downloaded day begins at 09:15 and holds its 375 minutes, the first day of the range too; nothing before the open and no earlier day is stored", (counts, {d: datetime.fromtimestamp(t, IST).strftime('%H:%M') for d, t in firsts.items()}))
check("TC-DSRC-0018", counts["2026-09-15"] == 1 and kept == [(7.0,)] and fs.calls[-1][0] == "2026-09-09 09:00:00",
      "a day that is to be kept is left exactly as it was, and each request starts a few days early and before the open", (counts.get("2026-09-15"), kept, fs.calls[-1]))
spots = new_db("spots")
c = sqlite3.connect(spots)
c.executemany(INS, [(S.SPOT_TOKEN, ts_of(D(2026, 9, 21), 9, 15) + 60 * i, "NIFTY", S.SPOT_SYMBOL, "SPOT", 0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(375)])
c.executemany(INS, [(S.SPOT_TOKEN, ts_of(D(2026, 9, 22), 9, 15) + 60 * i, "NIFTY", S.SPOT_SYMBOL, "SPOT", 0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(100)])
c.commit()
c.close()
check("TC-DSRC-0019", DS.spot_days_held([spots, P11, str(Path(TMP) / "missing.db")], "2026-09-14", "2026-09-22") == {"2026-09-14", "2026-09-16", "2026-09-17", "2026-09-18", "2026-09-21"}
      and DS.spot_days_held([spots], "2026-09-22", "2026-09-22") == set(),
      "a day counts as holding its spot candles when one of the files has 360 or more of its minutes; a thin day and a missing file do not count",
      DS.spot_days_held([spots, P11], "2026-09-14", "2026-09-22"))

shutil.rmtree(TMP, ignore_errors=True)
shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
