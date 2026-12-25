# backend/app/backtest/dhan/test_banknifty_backfill.py
# ── BNF_BACKFILL_20261225 ── (TD-354) TC-BNF-0001…0018
# The BANKNIFTY backfill: expiry dates of five years, the names of the contracts,
# spot and option candles into a corpus db, going on after a stop, and the check
# that finds a wrongly named expiry. Dhan is a fake here: no network, no token.
#
#   cd backend && python3 app/backtest/dhan/test_banknifty_backfill.py
# A range is fetched in 25-day pieces on a fixed grid; 10-14 Jun 2024 is cut at 13 Jun, so it is two pieces.
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent.parent))     # backend/
from app.backtest.dhan import banknifty_backfill as B  # noqa: E402
from app.backtest.dhan.dhan_client import DhanDataError, RollingSeries  # noqa: E402
from app.backtest.util import banknifty_expiry as X    # noqa: E402
from app.backtest.util import compact_store as CS     # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TMP = tempfile.mkdtemp(prefix="bnf_backfill_test_")
OK, FAILS = [0], []
D = date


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
    """Stands in for DhanDataClient.fetch_rolling_option: 3 candles a weekday,
    strike = 50,000 + 100 x offset, like Dhan (toDate is given back too)."""

    def __init__(self, shut=(), dead_after=None, empty_before=None, fail=()):
        self.calls, self.shut, self.dead_after = [], set(shut), dead_after
        self.empty_before, self.fail = empty_before, set(fail)

    def fetch_rolling_option(self, **kw):
        self.calls.append(kw)
        if self.dead_after is not None and len(self.calls) > self.dead_after:
            raise DhanDataError("Dhan error 807: Access token expired — regenerate on web.dhan.co")
        if kw["strike"] in self.fail:
            raise DhanDataError("Dhan error DH-905: Input exception")
        a, b = D.fromisoformat(kw["from_date"]), D.fromisoformat(kw["to_date"])
        off = 0 if kw["strike"] == "ATM" else int(kw["strike"][3:])
        rows = []
        for d in weekdays(a, b, self.shut):
            if self.empty_before and d < self.empty_before:
                continue
            for m in range(3):
                rows.append((ts_of(d, 9, 15 + m), 50000.0 + 100 * off, 200.0 + m))
        if not rows:
            return None
        n = len(rows)
        return RollingSeries(timestamp=[r[0] for r in rows], open=[r[2] for r in rows],
                             high=[r[2] + 1 for r in rows], low=[r[2] - 1 for r in rows],
                             close=[r[2] for r in rows], volume=[10] * n,
                             strike=[r[1] for r in rows], spot=[50010.0] * n,
                             oi=[5] * n, iv=[12.0] * n)


def db(name):
    return str(Path(TMP) / f"{name}.db")


def q(path, sql, args=()):
    c = sqlite3.connect(path)
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def spot_days(path, days):
    c = B._open(path)
    CS.upsert(c, B._UPSERT, [(B.SPOT_TOKEN, ts_of(d, 15, 29), "BANKNIFTY", B.SPOT_SYMBOL, "SPOT", 0, "",
                             50010.0, 50010.0, 50010.0, 50010.0, 0, 0) for d in days], on_conflict="replace")
    c.commit()
    c.close()


def run_opts(path, client, a, b, today=D(2026, 12, 25), **kw):
    return B.backfill_options(db_path=path, client=client, date_from=a, date_to=b, today=today, **kw)


print("Expiry dates")
M = lambda y, m: X.monthly_expiry_of(y, m).isoformat()   # noqa: E731
check("TC-BNF-0001", [M(2022, 6), M(2024, 2), M(2024, 3), M(2024, 11), M(2025, 1), M(2025, 8), M(2025, 9), M(2026, 12)]
      == ["2022-06-30", "2024-02-29", "2024-03-27", "2024-11-27", "2025-01-30", "2025-08-28", "2025-09-30", "2026-12-29"],
      "monthly expiry: last Thursday, last Wednesday Mar-Dec 2024, last Thursday Jan-Aug 2025, last Tuesday from Sep 2025")
check("TC-BNF-0002", [X.monthly_expiry_for_day(d).isoformat() for d in (D(2025, 9, 10), D(2025, 9, 30), D(2025, 10, 1), D(2024, 12, 26))]
      == ["2025-09-30", "2025-09-30", "2025-10-28", "2025-01-30"],
      "the front monthly on a day is this month's until it has passed, then next month's (over the new year too)")
W = lambda d: (X.weekly_expiry_for_day(d) or "none").__str__()   # noqa: E731
check("TC-BNF-0003", [W(D(2022, 6, 15)), W(D(2023, 8, 31)), W(D(2023, 9, 1)), W(D(2024, 6, 12)), W(D(2024, 6, 13))]
      == ["2022-06-16", "2023-08-31", "2023-09-06", "2024-06-12", "2024-06-19"],
      "weekly expiry: Thursday until 1 Sep 2023, Wednesday from 4 Sep 2023")
check("TC-BNF-0004", [W(D(2023, 9, 25)), W(D(2023, 9, 27)), W(D(2024, 2, 28)), W(D(2024, 3, 25))]
      == ["2023-09-28", "2023-09-28", "2024-02-29", "2024-03-27"],
      "in the week of a Thursday monthly the weekly contract is that monthly: the Wednesday before is no expiry")
check("TC-BNF-0005", [W(D(2024, 11, 13)), W(D(2024, 11, 14)), W(D(2026, 12, 1))] == ["2024-11-13", "none", "none"],
      "the last weekly is 13 Nov 2024; after it there is no weekly contract")
days = {"2024-12-23", "2024-12-24", "2024-12-26"}
S = lambda e, d, known=days, last=D(2024, 12, 26): X.shift_to_trading_day(e, d, known, last).isoformat()   # noqa: E731
check("TC-BNF-0006", [S(D(2024, 12, 25), D(2024, 12, 23)), S(D(2024, 12, 24), D(2024, 12, 23)), S(D(2025, 1, 30), D(2024, 12, 26)),
                      S(D(2024, 12, 25), D(2024, 12, 23), set(), None)]
      == ["2024-12-24", "2024-12-24", "2025-01-30", "2024-12-25"],
      "an expiry on a holiday moves to the trading day before; one that is still ahead, or with no known days, stays")
sym = X.build_banknifty_option_symbol
check("TC-BNF-0007", [sym(D(2026, 12, 29), 64200.0, "CE", True), sym(D(2024, 6, 12), 49800, "pe", False), sym(D(2023, 10, 4), 44000, "CE", False),
                      sym(D(2024, 12, 24), 51000, "CE", True)]
      == ["BANKNIFTY26DEC64200CE", "BANKNIFTY2461249800PE", "BANKNIFTY23O0444000CE", "BANKNIFTY24DEC51000CE"],
      "contract names: monthly with the month's letters, weekly with year, month code and day")

print("Option candles")
p = db("a")
spot_days(p, list(weekdays(D(2024, 6, 3), D(2024, 6, 28))))
c1 = FakeDhan()
r1 = run_opts(p, c1, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
body = c1.calls[0]
check("TC-BNF-0008", body["security_id"] == 25 and body["instrument"] == "OPTIDX" and body["expiry_code"] == 1
      and {k["expiry_flag"] for k in c1.calls} == {"MONTH", "WEEK"} and len(c1.calls) == 2 * 2 * 5 * 2 and r1["requests"] == 40,
      "it asks Dhan with index id 25, for the front monthly and the front weekly, every strike and both sides", (body, len(c1.calls)))
got = dict(q(p, "SELECT tradingsymbol, expiry FROM backtest_candles_1m WHERE ts=? AND strike=50000 AND instrument_type='CE'", (ts_of(D(2024, 6, 12)),)))
check("TC-BNF-0009", got == {"BANKNIFTY24JUN50000CE": "2024-06-26", "BANKNIFTY2461250000CE": "2024-06-12"},
      "12 Jun 2024: the monthly candle is stored as the 26 Jun contract, the weekly one as the 12 Jun contract", got)
got = q(p, "SELECT DISTINCT expiry FROM backtest_candles_1m WHERE ts=? AND instrument_type='PE' ORDER BY 1", (ts_of(D(2024, 6, 13)),))
check("TC-BNF-0009", [g[0] for g in got] == ["2024-06-19", "2024-06-26"], "the day after a weekly expiry the weekly candles belong to the next week", got)
n = q(p, "SELECT COUNT(*), COUNT(DISTINCT tradingsymbol), MIN(strike), MAX(strike) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')")[0]
check("TC-BNF-0010", n[0] == 5 * 3 * 5 * 2 * 2 and (n[2], n[3]) == (49800.0, 50200.0) and r1["rows_upserted"] == n[0] and r1["days_covered"] == 5,
      "every candle of every strike is stored once, with Dhan's strike", (n, r1["rows_upserted"]))
row = q(p, "SELECT underlying, open, high, low, close, volume, oi, instrument_token FROM backtest_candles_1m WHERE tradingsymbol='BANKNIFTY24JUN50100CE' AND ts=?", (ts_of(D(2024, 6, 10), 9, 16),))
check("TC-BNF-0010", CS.is_compact(sqlite3.connect(p)), "a new BankNifty file is created in the smaller format")
check("TC-BNF-0010", row and row[0][:7] == ("BANKNIFTY", 201.0, 202.0, 200.0, 201.0, 10, 5) and row[0][7] >= 9_000_000_000,
      "a stored candle keeps open, high, low, close, volume and open interest", row)

print("Going on after a stop")
c2 = FakeDhan()
r2 = run_opts(p, c2, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
check("TC-BNF-0011", len(c2.calls) == 0 and r2["pieces_skipped_done"] == 40 and r2["rows_upserted"] == 0,
      "a second run of the same range asks Dhan for nothing", (len(c2.calls), r2))
p2 = db("b")
c3 = FakeDhan()
run_opts(p2, c3, D(2026, 12, 21), D(2026, 12, 25), today=D(2026, 12, 25), atm_window=0, do_weekly=False)
c4 = FakeDhan()
run_opts(p2, c4, D(2026, 12, 21), D(2026, 12, 25), today=D(2026, 12, 25), atm_window=0, do_weekly=False)
check("TC-BNF-0011", len(c3.calls) == 4 and len(c4.calls) == 2, "a piece that reaches today is asked again, because the day is not over; the one before it is not", (len(c3.calls), len(c4.calls)))
p3 = db("c")
c5 = FakeDhan(dead_after=7)
try:
    run_opts(p3, c5, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
kept = q(p3, "SELECT COUNT(*) FROM backtest_candles_1m")[0][0]
check("TC-BNF-0012", "token" in said and "Connections" in said and "goes on where it stopped" in said and kept == 7 * 6,
      "an expired token stops the run with plain words and keeps what was stored", (said, kept))
c6 = FakeDhan()
r6 = run_opts(p3, c6, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
total = q(p3, "SELECT COUNT(*) FROM backtest_candles_1m")[0][0]
check("TC-BNF-0012", len(c6.calls) == 33 and r6["pieces_skipped_done"] == 7 and total == 300, "the next run fetches only the 33 pieces that are missing", (len(c6.calls), total))

print("Empty days, errors, the disk")
p4 = db("d")
c7 = FakeDhan(empty_before=D(2024, 7, 1))
r7 = run_opts(p4, c7, D(2024, 6, 10), D(2024, 6, 14), atm_window=10, do_weekly=False)
c8 = FakeDhan(empty_before=D(2024, 7, 1))
run_opts(p4, c8, D(2024, 6, 10), D(2024, 6, 14), atm_window=10, do_weekly=False)
check("TC-BNF-0013", len(c7.calls) == 2 and r7["rows_upserted"] == 0 and len(c8.calls) == 0,
      "when the ATM call of a piece has no candles the other 41 requests of that piece are not made, now or on the next run", (len(c7.calls), len(c8.calls)))
c9 = FakeDhan(fail={"ATM+1"})
r9 = run_opts(db("e"), c9, D(2024, 6, 10), D(2024, 6, 14), atm_window=1, do_weekly=False)
check("TC-BNF-0014", len(r9["errors"]) == 4 and r9["rows_upserted"] == 4 * 15 and "ATM+1" in r9["errors"][0],
      "a request Dhan refuses is listed and the rest is still stored", r9["errors"])
try:
    run_opts(db("f"), FakeDhan(fail={"ATM"} | {f"ATM+{i}" for i in range(1, 11)} | {f"ATM-{i}" for i in range(1, 11)}), D(2024, 6, 10), D(2024, 6, 14))
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
check("TC-BNF-0014", "10 failed requests in a row" in said, "ten refused requests in a row stop the run", said)
real_free = B.free_gb
B.free_gb = lambda path: 0.9
try:
    B.run_banknifty_backfill(db_path=db("g"), client_id="x", access_token="y", date_from=D(2024, 6, 10), date_to=D(2024, 6, 14))
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
try:
    run_opts(db("g2"), FakeDhan(), D(2024, 6, 10), D(2024, 6, 14))
    said2 = ""
except B.BankNiftyBackfillError as e:
    said2 = str(e)
B.free_gb = real_free
check("TC-BNF-0015", "0.9 GB" in said and "1.5 GB" in said and "disk is down to 0.9 GB" in said2 and "kept" in said2,
      "with less than 1.5 GB free it does not start, and a running one stops and says so", (said, said2))
flag = {"n": 0}
def _cancel():
    flag["n"] += 1
    return flag["n"] > 6
rc = run_opts(db("h"), FakeDhan(), D(2024, 6, 10), D(2024, 6, 14), atm_window=2, cancel_cb=_cancel)
check("TC-BNF-0015", rc.get("cancelled") is True and rc["rows_upserted"] == 6 * 6, "Cancel stops it and keeps what was stored", rc)

print("Holidays and the check of the expiry dates")
p5 = db("i")
open_days = list(weekdays(D(2024, 12, 2), D(2024, 12, 31), shut={D(2024, 12, 25)}))
spot_days(p5, open_days)
run_opts(p5, FakeDhan(shut={D(2024, 12, 25)}), D(2024, 12, 23), D(2024, 12, 27), atm_window=0, do_weekly=False)
got = q(p5, "SELECT DISTINCT date(ts,'unixepoch','+330 minutes'), expiry, tradingsymbol FROM backtest_candles_1m WHERE instrument_type='CE' ORDER BY 1")
check("TC-BNF-0016", got == [("2024-12-23", "2024-12-24", "BANKNIFTY24DEC50000CE"), ("2024-12-24", "2024-12-24", "BANKNIFTY24DEC50000CE"),
                             ("2024-12-26", "2025-01-30", "BANKNIFTY25JAN50000CE"), ("2024-12-27", "2025-01-30", "BANKNIFTY25JAN50000CE")],
      "Christmas 2024: the monthly expiry of Wed 25 Dec is stored as Tue 24 Dec, and 26 Dec belongs to January", got)

p6 = db("j")
c = B._open(p6)
def put(exp, day, hh, mm, strike, typ, close):
    s = sym(D.fromisoformat(exp), strike, typ, True)
    CS.upsert(c, B._UPSERT, [(B._surrogate_token(s), ts_of(day, hh, mm), "BANKNIFTY", s, typ, float(strike), exp, close, close, close, close, 0, 0)], on_conflict="replace")
for d in weekdays(D(2025, 9, 1), D(2025, 11, 28)):
    CS.upsert(c, B._UPSERT, [(B.SPOT_TOKEN, ts_of(d, 15, 29), "BANKNIFTY", B.SPOT_SYMBOL, "SPOT", 0, "", 54430.0, 54430.0, 54430.0, 54430.0, 0, 0)], on_conflict="replace")
put("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "CE", 31.0)      # worth its 30 points of intrinsic value: fits
put("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "PE", 0.5)
put("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "CE", 420.0)    # a month of time value on its "last" day: wrong name
put("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "PE", 380.0)
put("2025-11-25", D(2025, 11, 20), 15, 29, 54400, "CE", 300.0)    # candles end five days before the named day
put("2025-11-25", D(2025, 11, 20), 15, 29, 54400, "PE", 280.0)
put("2025-12-30", D(2025, 11, 28), 15, 29, 54400, "CE", 700.0)    # not expired yet in this data: not judged
c.commit()
c.close()
lc = B.expiry_label_check(p6)
why = {s["expiry"]: s["why"] for s in lc["suspect"]}
check("TC-BNF-0017", lc["checked"] == 3 and sorted(why) == ["2025-10-28", "2025-11-25"] and "time value" in why["2025-10-28"] and "candles end on 2025-11-20" in why["2025-11-25"],
      "the check passes a contract that ends at its intrinsic value and lists one that still has time value, or ends early", lc)

print("Spot and the size of a run")


class FakePost:
    def __init__(self, first="09:15", dead=False):
        self.first, self.dead, self.bodies = first, dead, []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.bodies.append(json)
        outer = self

        class R:
            status_code = 400 if outer.dead else 200
            text = '{"errorCode":"DH-901","errorMessage":"invalid or expired"}' if outer.dead else ""

            def json(self):
                a = D.fromisoformat(json["fromDate"][:10])
                b = D.fromisoformat(json["toDate"][:10])
                hh, mm = map(int, outer.first.split(":"))
                ts, px = [], []
                for d in weekdays(a, b):
                    for m in range(2):
                        ts.append(ts_of(d, hh, mm + m))
                        px.append(50000.0 + m)
                ts += ts[-1:]                      # Dhan sometimes sends a stamp twice
                px += [50009.0]
                return {"timestamp": ts, "open": px, "high": px, "low": px, "close": px, "volume": [0] * len(ts)}
        return R()


real_post = B.requests.post
p7 = db("k")
B.requests.post = fp = FakePost("09:16")
rs = B.backfill_spot(db_path=p7, client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 11), today=D(2024, 6, 12), pause_s=0)
got = q(p7, "SELECT ts, tradingsymbol, instrument_type, instrument_token, close FROM backtest_candles_1m ORDER BY ts")
check("TC-BNF-0018", fp.bodies[0]["securityId"] == "25" and fp.bodies[0]["exchangeSegment"] == "IDX_I" and rs["stamp_offset"] == -60
      and got[0] == (ts_of(D(2024, 6, 10)), "BANKNIFTYSPOT", "SPOT", 260105, 50000.0) and len(got) == 4 and rs["dupes_collapsed"] == 1 and got[-1][4] == 50009.0,
      "spot: index id 25; candles Dhan stamps at their close are stored at their start; a doubled stamp is stored once", (rs, got[:2]))
B.requests.post = FakePost("09:20")
try:
    B.backfill_spot(db_path=db("l"), client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 11), today=D(2024, 6, 12), pause_s=0)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
B.requests.post = FakePost(dead=True)
try:
    B.backfill_spot(db_path=db("m"), client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 11), today=D(2024, 6, 12), pause_s=0)
    said2 = ""
except B.BankNiftyBackfillError as e:
    said2 = str(e)
B.requests.post = real_post
check("TC-BNF-0018", "not guessing" in said and "token" in said2 and "Connections" in said2, "spot: an unknown stamp is refused, a dead token is said in plain words", (said, said2))
five = B.plan(D(2021, 12, 26), D(2026, 12, 25))
late = B.plan(D(2025, 1, 1), D(2026, 12, 25))
wide = B.plan(D(2025, 1, 1), D(2026, 12, 25), atm_window=50)
check("TC-BNF-0018", 4500 < five["requests"] < 5500 and 1 < five["est_gb"] < 3 and late["requests"] == wide["requests"]
      and B.plan(D(2025, 1, 1), D(2026, 12, 25), do_monthly=False, do_spot=False)["requests"] == 0,
      "the size of a run: five years is about 5,000 requests and 1 to 3 GB in the smaller format; no weekly after Nov 2024; never more than ten strikes a side", (five, late))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
