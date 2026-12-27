# backend/app/backtest/dhan/test_banknifty_backfill.py
# ── BNF_BACKFILL_20261225 ── (TD-354) TC-BNF-0001…0018
# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-BNF-0050
# ── BNF_TWO_DAY_20261226 ── (TD-365) TC-BNF-0033…0038: the fakes now behave as Dhan did on the
# first real run (25 Dec 2026): no more than two days of option candles a request, and no spot
# candle that starts at the from-time.
# The BANKNIFTY backfill: expiry dates of five years, the names of the contracts,
# spot and option candles into a corpus db, going on after a stop, and the check
# that finds a wrongly named expiry. Dhan is a fake here: no network, no token.
#
#   cd backend && python3 app/backtest/dhan/test_banknifty_backfill.py
# A range is fetched in two-day pieces on a fixed grid; 10-14 Jun 2024 is three pieces: Mon-Tue, Wed-Thu, Fri.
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
    strike = 50,000 + 100 x offset, like Dhan (toDate is given back too).
    Like Dhan, it refuses a range whose toDate is more than max_span days after
    its fromDate (1 on 25 Dec 2026; Dhan's page says 0)."""

    def __init__(self, shut=(), dead_after=None, empty_before=None, fail=(), max_span=1):
        self.calls, self.shut, self.dead_after = [], set(shut), dead_after
        self.empty_before, self.fail, self.max_span = empty_before, set(fail), max_span

    def fetch_rolling_option(self, **kw):
        self.calls.append(kw)
        if self.dead_after is not None and len(self.calls) > self.dead_after:
            raise DhanDataError("Dhan error 807: Access token expired — regenerate on web.dhan.co")
        if kw["strike"] in self.fail:
            raise DhanDataError("Dhan error DH-905: Input exception")
        a, b = D.fromisoformat(kw["from_date"]), D.fromisoformat(kw["to_date"])
        if (b - a).days > self.max_span:
            raise DhanDataError("Dhan error DH-905: Input exception — bad or missing parameter")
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
      and {k["expiry_flag"] for k in c1.calls} == {"MONTH", "WEEK"} and len(c1.calls) == 2 * 3 * 5 * 2 and r1["requests"] == 60,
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
check("TC-BNF-0011", len(c2.calls) == 0 and r2["pieces_skipped_done"] == 60 and r2["rows_upserted"] == 0,
      "a second run of the same range asks Dhan for nothing", (len(c2.calls), r2))
p2 = db("b")
c3 = FakeDhan()
run_opts(p2, c3, D(2026, 12, 21), D(2026, 12, 25), today=D(2026, 12, 25), atm_window=0, do_weekly=False)
c4 = FakeDhan()
run_opts(p2, c4, D(2026, 12, 21), D(2026, 12, 25), today=D(2026, 12, 25), atm_window=0, do_weekly=False)
check("TC-BNF-0011", len(c3.calls) == 6 and len(c4.calls) == 2, "a piece that reaches today is asked again, because the day is not over; the one before it is not", (len(c3.calls), len(c4.calls)))
p3 = db("c")
c5 = FakeDhan(dead_after=7)
try:
    run_opts(p3, c5, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
kept = q(p3, "SELECT COUNT(*) FROM backtest_candles_1m")[0][0]
check("TC-BNF-0012", "token" in said and "Connections" in said and "goes on where it stopped" in said and kept == 7 * 3,
      "an expired token stops the run with plain words and keeps what was stored", (said, kept))
c6 = FakeDhan()
r6 = run_opts(p3, c6, D(2024, 6, 10), D(2024, 6, 14), atm_window=2)
total = q(p3, "SELECT COUNT(*) FROM backtest_candles_1m")[0][0]
check("TC-BNF-0012", len(c6.calls) == 53 and r6["pieces_skipped_done"] == 7 and total == 300, "the next run fetches only the 53 pieces that are missing", (len(c6.calls), total))

print("Empty days, errors, the disk")
p4 = db("d")
c7 = FakeDhan(empty_before=D(2024, 7, 1))
r7 = run_opts(p4, c7, D(2024, 6, 10), D(2024, 6, 14), atm_window=10, do_weekly=False)
c8 = FakeDhan(empty_before=D(2024, 7, 1))
run_opts(p4, c8, D(2024, 6, 10), D(2024, 6, 14), atm_window=10, do_weekly=False)
check("TC-BNF-0013", len(c7.calls) == 3 and r7["rows_upserted"] == 0 and len(c8.calls) == 0,
      "when the ATM call of a piece has no candles the other 41 requests of that piece are not made, now or on the next run", (len(c7.calls), len(c8.calls)))
c9 = FakeDhan(fail={"ATM+1"})
r9 = run_opts(db("e"), c9, D(2024, 6, 10), D(2024, 6, 14), atm_window=1, do_weekly=False)
check("TC-BNF-0014", len(r9["errors"]) == 6 and r9["rows_upserted"] == 4 * 15 and "ATM+1" in r9["errors"][0],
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
check("TC-BNF-0015", rc.get("cancelled") is True and rc["rows_upserted"] == 6 * 3, "Cancel stops it and keeps what was stored", rc)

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

# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-BNF-0050: BankNifty drops 250 points in the last five minutes of an expiry day
p6b = db("j2")
c = B._open(p6b)
def half_hour(day, flat, end):
    px = [flat] * 25 + list(end)
    CS.upsert(c, B._UPSERT, [(B.SPOT_TOKEN, ts_of(day, 15, m), "BANKNIFTY", B.SPOT_SYMBOL, "SPOT", 0, "", v, v, v, v, 0, 0) for m, v in enumerate(px)], on_conflict="replace")
for d in (D(2025, 8, 26), D(2025, 9, 30), D(2025, 10, 28)):
    half_hour(d, 54430.0, (54380.0, 54320.0, 54260.0, 54210.0, 54180.0))
put("2025-08-26", D(2025, 8, 26), 15, 29, 54200, "CE", 0.5)       # priced on the last price 54,180: fits too
put("2025-08-26", D(2025, 8, 26), 15, 29, 54200, "PE", 20.5)
put("2025-08-26", D(2025, 8, 26), 15, 29, 54400, "CE", 0.05)
put("2025-08-26", D(2025, 8, 26), 15, 29, 54400, "PE", 221.0)
half_hour(D(2025, 10, 29), 54200.0, (54200.0,) * 5)           # a later day, so both contracts count as expired
put("2025-09-30", D(2025, 9, 30), 15, 29, 54200, "CE", 204.0)     # settled near 54,403, the half hour's average: fits
put("2025-09-30", D(2025, 9, 30), 15, 29, 54200, "PE", 0.2)
put("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "CE", 4.0)
put("2025-09-30", D(2025, 9, 30), 15, 29, 54400, "PE", 0.6)
put("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "CE", 420.0)    # a month of time value on its "last" day: wrong name
put("2025-10-28", D(2025, 10, 28), 15, 29, 54400, "PE", 380.0)
c.commit()
c.close()
lc = B.expiry_label_check(p6b)
why = {s["expiry"]: s["why"] for s in lc["suspect"]}
check("TC-BNF-0050", lc["checked"] == 3 and sorted(why) == ["2025-10-28"] and "time value" in why["2025-10-28"],
      "a 250-point drop in the last five minutes of an expiry day does not get a rightly named contract flagged, whether its prices fit the half hour's average or the last price; a wrongly named one still is", lc)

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
check("TC-BNF-0018", 45000 < five["requests"] < 60000 and 1 < five["est_gb"] < 3 and 7 < five["est_hours"] < 12 and late["requests"] == wide["requests"]
      and B.plan(D(2025, 1, 1), D(2026, 12, 25), do_monthly=False, do_spot=False)["requests"] == 0,
      "the size of a run: five years is about 52,000 requests, about 9 hours and 1 to 3 GB in the smaller format; no weekly after Nov 2024; never more than ten strikes a side", (five, late))

print("What the first real run showed (25 Dec 2026)")
span = lambda k: (D.fromisoformat(k["to_date"]) - D.fromisoformat(k["from_date"])).days   # noqa: E731
try:
    FakeDhan().fetch_rolling_option(strike="ATM", from_date="2024-06-10", to_date="2024-06-12")
    said = ""
except DhanDataError as e:
    said = str(e)
check("TC-BNF-0033", "DH-905" in said and max(span(k) for k in c1.calls) == 1 and min(span(k) for k in c1.calls) == 0
      and B._opt_chunks(D(2024, 6, 15), D(2024, 6, 16)) == [],
      "no request asks Dhan for more than two days of option candles (a longer range is refused), and a weekend is not asked for at all", (said, sorted({span(k) for k in c1.calls})))
p8 = db("n")
c10 = FakeDhan(max_span=0)
r10 = run_opts(p8, c10, D(2024, 6, 10), D(2024, 6, 14), atm_window=0, do_weekly=False)
n10 = q(p8, "SELECT COUNT(*), COUNT(DISTINCT date(ts,'unixepoch','+330 minutes')) FROM backtest_candles_1m")[0]
check("TC-BNF-0034", r10["errors"] == [] and n10 == (5 * 3 * 2, 5) and sum(1 for k in c10.calls if span(k) == 1) == 1,
      "if Dhan allows one day a request only, the run goes on day by day: every candle is stored, and two days are asked for just once", (r10, n10, [span(k) for k in c10.calls]))
c11 = FakeDhan()
run_opts(p8, c11, D(2024, 6, 10), D(2024, 6, 14), atm_window=0, do_weekly=False)
check("TC-BNF-0034", len(c11.calls) == 0, "what a day-by-day run stored is remembered: the next run asks for nothing", len(c11.calls))
p9 = db("o")
c = B._open(p9)
for side in ("CE", "PE"):                              # as a run cut by trading days left it: Tue 18 + Wed 19 Jun in one piece
    c.execute("INSERT OR REPLACE INTO bnf_backfill_done VALUES (?,?,?,?,?,?)", ("MONTH", "2024-06-18", "2024-06-19", "ATM", side, 6))
c.commit()
c.close()
c12 = FakeDhan()
r12 = run_opts(p9, c12, D(2024, 6, 17), D(2024, 6, 20), atm_window=0, do_weekly=False)
asked = sorted((k["from_date"], k["to_date"]) for k in c12.calls)
check("TC-BNF-0035", asked == [("2024-06-17", "2024-06-17")] * 2 + [("2024-06-20", "2024-06-20")] * 2 and r12["rows_upserted"] == 2 * 2 * 3,
      "days an earlier run stored in pieces cut another way are not downloaded again: only the missing days are asked for", asked)
c13 = FakeDhan()
run_opts(p9, c13, D(2024, 6, 17), D(2024, 6, 20), atm_window=0, do_weekly=False)
check("TC-BNF-0035", len(c13.calls) == 0, "and after that the whole range is remembered", len(c13.calls))
p10 = db("t")
c = B._open(p10)
for off in ("ATM", "ATM+1", "ATM-1"):                  # Thu 26 Dec 2024 stored by an earlier run, Christmas beside it not asked yet
    for side in ("CE", "PE"):
        c.execute("INSERT OR REPLACE INTO bnf_backfill_done VALUES (?,?,?,?,?,?)", ("MONTH", "2024-12-26", "2024-12-26", off, side, 3))
c.commit()
c.close()
c14 = FakeDhan(shut={D(2024, 12, 25)})
run_opts(p10, c14, D(2024, 12, 25), D(2024, 12, 26), atm_window=1, do_weekly=False)
c15 = FakeDhan(shut={D(2024, 12, 25)})
run_opts(p10, c15, D(2024, 12, 25), D(2024, 12, 26), atm_window=1, do_weekly=False)
check("TC-BNF-0035", [(k["from_date"], k["strike"], k["option_type"]) for k in c14.calls] == [("2024-12-25", "ATM", "CALL")] and len(c15.calls) == 0,
      "a holiday beside a stored day costs one request, not one for every strike, and is remembered", [(k["from_date"], k["strike"]) for k in c14.calls])


class RealPost:
    """Dhan's index candles as they came on 25 Dec 2026: stamped at the START of
    the minute, a value before the open now and then, and the candle that starts
    at the from-time (or, with drop_first, the first candle of every answer) left out."""

    def __init__(self, drop_first=False):
        self.drop_first, self.bodies = drop_first, []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.bodies.append(json)
        outer = self

        class R:
            status_code = 200
            text = ""

            def json(self):
                a = datetime.strptime(json["fromDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
                b = datetime.strptime(json["toDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
                rows = []
                for d in weekdays(a.date(), b.date()):
                    for hh, mm in ((9, 7), (9, 15), (9, 16), (15, 29)):
                        t = ts_of(d, hh, mm)
                        if a.timestamp() < t <= b.timestamp():          # the candle AT the from-time is not sent
                            rows.append((t, d.day * 100.0 + hh * 60 + mm))
                if outer.drop_first and rows:
                    first_day = datetime.fromtimestamp(rows[0][0], IST).date()
                    rows = [r for r in rows if r[0] != ts_of(first_day, 9, 15)]
                ts = [r[0] for r in rows]
                px = [r[1] for r in rows]
                return {"timestamp": ts, "open": px, "high": px, "low": px, "close": px, "volume": [0] * len(ts)}
        return R()


for name, fake in (("p", RealPost()), ("r", RealPost(drop_first=True))):
    pk = db(name)
    B.requests.post = fake
    rs = B.backfill_spot(db_path=pk, client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 12), today=D(2024, 6, 14), pause_s=0)
    got = q(pk, "SELECT ts, close FROM backtest_candles_1m ORDER BY ts")
    want = [(ts_of(d, hh, mm), d.day * 100.0 + hh * 60 + mm) for d in (D(2024, 6, 10), D(2024, 6, 11), D(2024, 6, 12)) for hh, mm in ((9, 15), (9, 16), (15, 29))]
    check("TC-BNF-0036", rs["stamp_offset"] == 0 and got == want and fake.bodies[-1]["fromDate"] == "2024-06-05 09:00:00",
          "spot: a candle is stored at the minute Dhan stamps it, the 09:15 candle of every day is there (also on the first day of a piece), nothing before 09:15"
          + (" - even if Dhan drops the first candle of each answer" if fake.drop_first else ""), (rs, got[:4]))
pq = db("s")
c = B._open(pq)
for d in (D(2024, 6, 10), D(2024, 6, 11)):            # as v12.0.121 stored it: every candle one minute early
    CS.upsert(c, B._UPSERT, [(B.SPOT_TOKEN, ts_of(d, hh, mm) - 60, "BANKNIFTY", B.SPOT_SYMBOL, "SPOT", 0, "", v, v, v, v, 0, 0)
                             for hh, mm, v in ((9, 15, d.day * 100.0 + 555), (9, 16, d.day * 100.0 + 556), (15, 29, d.day * 100.0 + 929))], on_conflict="replace")
c.commit()
c.close()
B.requests.post = RealPost()
rs = B.backfill_spot(db_path=pq, client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 11), today=D(2024, 6, 14), pause_s=0)
got = q(pq, "SELECT ts, close FROM backtest_candles_1m ORDER BY ts")
want = [ts_of(d, hh, mm) for d in (D(2024, 6, 10), D(2024, 6, 11)) for hh, mm in ((9, 15), (9, 16), (15, 28), (15, 29))]
B.requests.post = real_post
check("TC-BNF-0037", rs["early_candles_removed"] == 2 and [g[0] for g in got] == want and got[0][1] == 10 * 100.0 + 555 and got[1][1] == 10 * 100.0 + 556,
      "spot stored a minute early by the first version is put right by running it again: the 09:14 candle goes and 09:15 holds the 09:15 price", (rs, got))
from app.backtest.dhan.dhan_client import _ERROR_HINTS  # noqa: E402
check("TC-BNF-0038", "two days" in _ERROR_HINTS["DH-905"], "a DH-905 refusal names the usual cause, the date range, not only the expiry code", _ERROR_HINTS["DH-905"])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
