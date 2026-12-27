# backend/app/backtest/dhan/test_sensex_backfill.py
# ── SENSEX_BACKFILL_20261227 ── (TD-375) TC-SNX-0001…0015
# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-SNX-0034
# The SENSEX download: the expiry days BSE used since May 2023, the names of the
# contracts, index and weekly option candles into corpus/SENSEX.db, and that the
# BankNifty download still asks Dhan exactly as before. Dhan is a fake here: no
# network, no token.
#
#   cd backend && python3 app/backtest/dhan/test_sensex_backfill.py
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent.parent))     # backend/
from app.backtest.dhan import banknifty_backfill as B  # noqa: E402
from app.backtest.dhan import sensex_backfill as S     # noqa: E402
from app.backtest.dhan import dhan_client as DC        # noqa: E402
from app.backtest.dhan.dhan_client import RollingSeries  # noqa: E402
from app.backtest.util import compact_store as CS      # noqa: E402
from app.backtest.util import sensex_expiry as X       # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TMP = tempfile.mkdtemp(prefix="sensex_backfill_test_")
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
    strike = 77,000 + 100 x offset. Like Dhan it refuses more than two days."""

    def __init__(self, shut=()):
        self.calls, self.shut = [], set(shut)

    def fetch_rolling_option(self, **kw):
        self.calls.append(kw)
        a, b = D.fromisoformat(kw["from_date"]), D.fromisoformat(kw["to_date"])
        if (b - a).days > 1:
            raise DC.DhanDataError("Dhan error DH-905: Input exception — bad or missing parameter")
        off = 0 if kw["strike"] == "ATM" else int(kw["strike"][3:])
        rows = [(ts_of(d, 9, 15 + m), 77000.0 + 100 * off, 300.0 + m) for d in weekdays(a, b, self.shut) for m in range(3)]
        if not rows:
            return None
        n = len(rows)
        return RollingSeries(timestamp=[r[0] for r in rows], open=[r[2] for r in rows], high=[r[2] + 1 for r in rows],
                             low=[r[2] - 1 for r in rows], close=[r[2] for r in rows], volume=[10] * n,
                             strike=[r[1] for r in rows], spot=[77010.0] * n, oi=[5] * n, iv=[12.0] * n)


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
    CS.upsert(c, B._UPSERT, [(S.SPOT_TOKEN, ts_of(d, 15, 29), "SENSEX", S.SPOT_SYMBOL, "SPOT", 0, "",
                             77010.0, 77010.0, 77010.0, 77010.0, 0, 0) for d in days], on_conflict="replace")
    c.commit()
    c.close()


def run_opts(path, client, a, b, today=D(2026, 12, 25), **kw):
    return B.backfill_options(db_path=path, client=client, date_from=a, date_to=b, today=today,
                              do_monthly=False, spec=S.SENSEX, **kw)


print("Expiry days")
W = lambda d: str(X.weekly_expiry_for_day(d))   # noqa: E731
check("TC-SNX-0001", [W(D(2023, 5, 12)), W(D(2023, 5, 15)), W(D(2023, 5, 19)), W(D(2023, 5, 20)), W(D(2024, 6, 12)), W(D(2024, 6, 15))]
      == ["None", "2023-05-19", "2023-05-19", "2023-05-26", "2024-06-14", "2024-06-21"],
      "weekly expiry: Friday, the first one on 19 May 2023; before 15 May 2023 there is no weekly contract")
check("TC-SNX-0002", [W(D(2024, 12, 27)), W(D(2024, 12, 30)), W(D(2025, 1, 3)), W(D(2025, 1, 6)), W(D(2025, 1, 7)), W(D(2025, 1, 8))]
      == ["2024-12-27", "2025-01-03", "2025-01-03", "2025-01-07", "2025-01-07", "2025-01-14"],
      "the last Friday expiry is 3 Jan 2025 (Tue 31 Dec 2024 is none); from 7 Jan 2025 it is Tuesday")
check("TC-SNX-0003", [W(D(2025, 8, 19)), W(D(2025, 8, 20)), W(D(2025, 8, 27)), W(D(2025, 9, 2)), W(D(2025, 9, 4)), W(D(2025, 9, 5)), W(D(2026, 12, 24)), W(D(2026, 12, 25))]
      == ["2025-08-19", "2025-08-26", "2025-09-04", "2025-09-04", "2025-09-04", "2025-09-11", "2026-12-24", "2026-12-31"],
      "the last Tuesday expiry is 26 Aug 2025; Tue 2 Sep 2025 is none, the next one is Thu 4 Sep 2025, then every Thursday")
M = lambda y, m: X.monthly_expiry_of(y, m).isoformat()   # noqa: E731
check("TC-SNX-0004", [M(2023, 5), M(2024, 12), M(2025, 1), M(2025, 8), M(2025, 9), M(2026, 12)]
      == ["2023-05-26", "2024-12-27", "2025-01-28", "2025-08-26", "2025-09-25", "2026-12-31"]
      and [X.is_monthly_expiry(D(2024, 6, 28)), X.is_monthly_expiry(D(2024, 6, 21)), X.is_monthly_expiry(D(2025, 9, 25))] == [True, False, True],
      "the monthly contract: last Friday to Dec 2024, last Tuesday Jan-Aug 2025, last Thursday from Sep 2025")
sym = X.build_sensex_option_symbol
check("TC-SNX-0005", [sym(D(2026, 12, 31), 85000.0, "CE", True), sym(D(2024, 6, 14), 77000, "pe", False), sym(D(2025, 10, 9), 82000, "CE", False), sym(D(2025, 12, 24), 84000, "PE", True)]
      == ["SENSEX26DEC85000CE", "SENSEX2461477000PE", "SENSEX25O0982000CE", "SENSEX25DEC84000PE"],
      "contract names: monthly with the month's letters, weekly with year, month code and day")

print("Option candles")
p = db("a")
spot_days(p, list(weekdays(D(2024, 6, 3), D(2024, 7, 5))))
c1 = FakeDhan()
r1 = run_opts(p, c1, D(2024, 6, 10), D(2024, 6, 28), atm_window=2)
body = c1.calls[0]
check("TC-SNX-0006", body["security_id"] == 51 and body.get("exchange_segment") == "BSE_FNO" and body["instrument"] == "OPTIDX" and body["expiry_code"] == 1
      and {k["expiry_flag"] for k in c1.calls} == {"WEEK"} and {k.get("exchange_segment") for k in c1.calls} == {"BSE_FNO"}
      and {k["strike"] for k in c1.calls} == {"ATM", "ATM+1", "ATM-1", "ATM+2", "ATM-2"} and {k["option_type"] for k in c1.calls} == {"CALL", "PUT"},
      "it asks Dhan on BSE with index id 51, for the front weekly only, every strike and both sides; never for the monthly series", body)
got = q(p, "SELECT DISTINCT date(ts,'unixepoch','+330 minutes'), expiry, tradingsymbol, underlying FROM backtest_candles_1m WHERE strike=77000 AND instrument_type='CE' ORDER BY 1")
want = ([(str(d), "2024-06-14", "SENSEX2461477000CE", "SENSEX") for d in weekdays(D(2024, 6, 10), D(2024, 6, 14))]
        + [(str(d), "2024-06-21", "SENSEX2462177000CE", "SENSEX") for d in weekdays(D(2024, 6, 17), D(2024, 6, 21))]
        + [(str(d), "2024-06-28", "SENSEX24JUN77000CE", "SENSEX") for d in weekdays(D(2024, 6, 24), D(2024, 6, 28))])
check("TC-SNX-0007", got == want,
      "each day's candle is stored under that week's Friday contract; the day after an expiry belongs to the next week; the month's last week is named as the monthly contract", got[:6])
n = q(p, "SELECT COUNT(*), MIN(strike), MAX(strike) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')")[0]
row = q(p, "SELECT open, high, low, close, volume, oi FROM backtest_candles_1m WHERE tradingsymbol='SENSEX2461477100PE' AND ts=?", (ts_of(D(2024, 6, 10), 9, 16),))
check("TC-SNX-0007", n == (15 * 3 * 5 * 2, 76800.0, 77200.0) and r1["rows_upserted"] == n[0] and row == [(301.0, 302.0, 300.0, 301.0, 10, 5)]
      and CS.is_compact(sqlite3.connect(p)),
      "every candle of every strike is stored once with its prices, volume and open interest, in the smaller format", (n, row))
c2 = FakeDhan()
r2 = run_opts(p, c2, D(2024, 6, 10), D(2024, 6, 28), atm_window=2)
check("TC-SNX-0008", len(c2.calls) == 0 and r2["rows_upserted"] == 0 and r2["pieces_skipped_done"] == len(c1.calls),
      "a second run of the same range asks Dhan for nothing", (len(c2.calls), r2["pieces_skipped_done"]))
p2 = db("b")
c3 = FakeDhan()
run_opts(p2, c3, D(2023, 5, 8), D(2023, 5, 17), atm_window=0)
asked = sorted({k["from_date"] for k in c3.calls})
c4 = FakeDhan()
r4 = run_opts(db("c"), c4, D(2022, 6, 1), D(2023, 5, 12), atm_window=0)
check("TC-SNX-0009", asked and asked[0] == "2023-05-15" and len(c4.calls) == 0 and r4["rows_upserted"] == 0,
      "no option candle is asked for before 15 May 2023, the day the weekly contracts started", (asked, len(c4.calls)))
p3 = db("d")
open_days = list(weekdays(D(2025, 12, 1), D(2026, 1, 9), shut={D(2025, 12, 25)}))
spot_days(p3, open_days)
run_opts(p3, FakeDhan(shut={D(2025, 12, 25)}), D(2025, 12, 22), D(2025, 12, 26), atm_window=0)
got = q(p3, "SELECT DISTINCT date(ts,'unixepoch','+330 minutes'), expiry, tradingsymbol FROM backtest_candles_1m WHERE instrument_type='CE' ORDER BY 1")
check("TC-SNX-0010", got == [("2025-12-22", "2025-12-24", "SENSEX25DEC77000CE"), ("2025-12-23", "2025-12-24", "SENSEX25DEC77000CE"),
                             ("2025-12-24", "2025-12-24", "SENSEX25DEC77000CE"), ("2025-12-26", "2026-01-01", "SENSEX2610177000CE")],
      "Christmas 2025: the expiry of Thu 25 Dec is stored as Wed 24 Dec, and 26 Dec belongs to the first week of January", got)

print("BankNifty is asked as before")
c5 = FakeDhan()
B.backfill_options(db_path=db("e"), client=c5, date_from=D(2024, 6, 10), date_to=D(2024, 6, 11), today=D(2026, 12, 25), atm_window=0)
got = q(db("e"), "SELECT DISTINCT underlying, expiry FROM backtest_candles_1m ORDER BY 2")
check("TC-SNX-0011", {k["security_id"] for k in c5.calls} == {25} and all("exchange_segment" not in k for k in c5.calls)
      and {k["expiry_flag"] for k in c5.calls} == {"MONTH", "WEEK"} and got == [("BANKNIFTY", "2024-06-12"), ("BANKNIFTY", "2024-06-26")],
      "the BankNifty download still asks with index id 25, on NSE, for its monthly and weekly series, and stores BANKNIFTY contracts", (c5.calls[0], got))


class FakeSession:
    def __init__(self):
        self.bodies = []

    def post(self, url, headers=None, data=None, timeout=None):
        import json as _json
        self.bodies.append(_json.loads(data))

        class R:
            status_code = 200
            text = ""

            def json(self):
                return {"data": {"ce": {"timestamp": [1], "open": [1.0], "high": [1.0], "low": [1.0], "close": [1.0],
                                        "volume": [1], "strike": [77000.0], "spot": [77010.0], "oi": [1], "iv": [1.0]}}}
        return R()


cl = DC.DhanDataClient("c", "t")
cl._session = fs = FakeSession()
kw = dict(expiry_flag="WEEK", expiry_code=1, strike="ATM", option_type="CALL", from_date="2024-06-10", to_date="2024-06-11")
cl.fetch_rolling_option(**kw)
cl.fetch_rolling_option(**kw, security_id=51, exchange_segment="BSE_FNO")
check("TC-SNX-0012", [(b["exchangeSegment"], b["securityId"]) for b in fs.bodies] == [("NSE_FNO", 13), ("BSE_FNO", 51)],
      "the request to Dhan names NSE unless BSE is asked for; NIFTY's own request is unchanged", fs.bodies)

print("Index candles and the size of a run")


class IndexPost:
    """Dhan's SENSEX index candles: stamped at the start of the minute, the candle
    AT the from-time left out, and (as on the 2021 days) some before the open and
    after the close."""

    def __init__(self):
        self.bodies = []

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.bodies.append(json)

        class R:
            status_code = 200
            text = ""

            def json(self):
                a = datetime.strptime(json["fromDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
                b = datetime.strptime(json["toDate"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
                rows = []
                for d in weekdays(a.date(), b.date()):
                    for hh, mm in ((9, 7), (9, 15), (9, 16), (15, 29), (15, 30), (16, 59)):
                        t = ts_of(d, hh, mm)
                        if a.timestamp() < t:
                            rows.append((t, d.day * 100.0 + hh * 60 + mm))
                ts = [r[0] for r in rows]
                px = [r[1] for r in rows]
                return {"timestamp": ts, "open": px, "high": px, "low": px, "close": px, "volume": [0] * len(ts)}
        return R()


real_post = B.requests.post
B.requests.post = ip = IndexPost()
p4 = db("f")
rs = B.backfill_spot(db_path=p4, client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 12), today=D(2024, 6, 14), pause_s=0, spec=S.SENSEX)
B.requests.post = real_post
got = q(p4, "SELECT ts, tradingsymbol, instrument_type, instrument_token, underlying, close FROM backtest_candles_1m ORDER BY ts")
want = [(ts_of(d, hh, mm), "SENSEXSPOT", "SPOT", 265, "SENSEX", d.day * 100.0 + hh * 60 + mm)
        for d in (D(2024, 6, 10), D(2024, 6, 11), D(2024, 6, 12)) for hh, mm in ((9, 15), (9, 16), (15, 29))]
check("TC-SNX-0013", ip.bodies[0]["securityId"] == "51" and ip.bodies[0]["exchangeSegment"] == "IDX_I" and got == want
      and rs["after_close_left_out"] == 6 and rs["stamp_offset"] == 0,
      "index: asked with id 51; stored as SENSEXSPOT from 09:15 to 15:29 only, the candles before the open and after the close are left out and counted", (rs, got[:3]))
full = S.plan(D(2023, 5, 15), D(2026, 12, 25))
early = S.plan(D(2021, 9, 22), D(2023, 5, 12))
wide = S.plan(D(2023, 5, 15), D(2026, 12, 25), atm_window=50)
check("TC-SNX-0014", 20000 < full["requests"] < 28000 and 3 < full["est_hours"] < 6 and 0.5 <= full["est_gb"] <= 2 and early["requests"] < 60
      and wide["requests"] == full["requests"] and S.plan(D(2023, 5, 15), D(2026, 12, 25), do_spot=False, do_weekly=False)["requests"] == 0,
      "the size of a run: May 2023 to Dec 2026 is about 24,000 requests, about 4 hours and about 1 GB; before May 2023 only the index is fetched; never more than ten strikes a side", (full, early))

print("The whole run and the check of the expiry dates")
p5 = db("g")
B.requests.post = IndexPost()
rep = S.run_sensex_backfill(db_path=p5, client_id="c", access_token="t", date_from=D(2024, 6, 10), date_to=D(2024, 6, 14),
                            atm_window=1, client=FakeDhan(), today=D(2026, 12, 25))
B.requests.post = real_post
kinds = dict(q(p5, "SELECT instrument_type, COUNT(*) FROM backtest_candles_1m GROUP BY 1"))
check("TC-SNX-0015", rep["underlying"] == "SENSEX" and rep["spot"]["rows_upserted"] == 15 and rep["options"]["rows_upserted"] == 5 * 3 * 3 * 2
      and rep["options"]["expiries"] == ["2024-06-14"] and rep["options"]["holiday_shift"] == "on" and kinds == {"SPOT": 15, "CE": 45, "PE": 45}
      and "label_check" in rep,
      "one run stores the index and the weekly options into the same file and then checks the expiry dates", (rep, kinds))
p6 = db("h")
c = B._open(p6)
def put(exp, day, strike, typ, close):
    s = sym(D.fromisoformat(exp), strike, typ, False)
    CS.upsert(c, B._UPSERT, [(B._surrogate_token(s), ts_of(day, 15, 29), "SENSEX", s, typ, float(strike), exp, close, close, close, close, 0, 0)], on_conflict="replace")
for d in weekdays(D(2025, 8, 18), D(2025, 9, 19)):
    CS.upsert(c, B._UPSERT, [(S.SPOT_TOKEN, ts_of(d, 15, 29), "SENSEX", S.SPOT_SYMBOL, "SPOT", 0, "", 81030.0, 81030.0, 81030.0, 81030.0, 0, 0)], on_conflict="replace")
put("2025-08-26", D(2025, 8, 26), 81000, "CE", 31.0)        # worth its 30 points: fits
put("2025-08-26", D(2025, 8, 26), 81000, "PE", 0.5)
put("2025-09-02", D(2025, 9, 2), 81000, "CE", 420.0)        # named for the Tuesday that was no expiry: two days of time value left
put("2025-09-02", D(2025, 9, 2), 81000, "PE", 390.0)
put("2025-09-11", D(2025, 9, 9), 81000, "CE", 300.0)        # candles end two days before the named day
put("2025-09-11", D(2025, 9, 9), 81000, "PE", 280.0)
c.commit()
c.close()
lc = S.expiry_label_check(p6)
why = {s["expiry"]: s["why"] for s in lc["suspect"]}
check("TC-SNX-0015", lc["checked"] == 3 and sorted(why) == ["2025-09-02", "2025-09-11"] and "time value" in why["2025-09-02"] and "candles end on 2025-09-09" in why["2025-09-11"],
      "the check passes a contract that ends at its intrinsic value and lists one named for the wrong day", lc)

# ── EXPIRY_CHECK_SETTLE_20261227 ── (TD-383, DEF-334) TC-SNX-0034: the figures of Thu 19 Mar 2026 on Anbu's first full run.
# The index stood near 74,210 for most of the last half hour and ran up to 74,504 in the last five minutes.
p7 = db("i")
c = B._open(p7)
def last_half_hour(day, flat, end):
    px = [flat] * 25 + list(end)
    CS.upsert(c, B._UPSERT, [(S.SPOT_TOKEN, ts_of(day, 15, m), "SENSEX", S.SPOT_SYMBOL, "SPOT", 0, "", v, v, v, v, 0, 0) for m, v in enumerate(px)], on_conflict="replace")
for d in (D(2026, 3, 19), D(2026, 3, 26)):
    last_half_hour(d, 74210.0, (74300.0, 74380.0, 74440.0, 74480.0, 74504.3))
last_half_hour(D(2026, 3, 12), 80360.0, (80300.0, 80220.0, 80140.0, 80060.0, 80004.0))   # falls 356 points at the end
last_half_hour(D(2026, 3, 27), 74500.0, (74500.0,) * 5)       # a later day, so all three contracts count as expired
put("2026-03-12", D(2026, 3, 12), 80000, "CE", 4.5)         # priced on the LAST price, as on 3 Sep 2026: fits 80,004, not the average 80,324
put("2026-03-12", D(2026, 3, 12), 80000, "PE", 0.5)
put("2026-03-12", D(2026, 3, 12), 80300, "CE", 0.05)
put("2026-03-12", D(2026, 3, 12), 80300, "PE", 296.0)
put("2026-03-19", D(2026, 3, 19), 74500, "CE", 0.05)        # what the market paid at 15:29: settled near 74,245, not at 74,504
put("2026-03-19", D(2026, 3, 19), 74500, "PE", 291.75)
put("2026-03-19", D(2026, 3, 19), 74200, "CE", 45.0)
put("2026-03-19", D(2026, 3, 19), 74200, "PE", 0.1)
put("2026-03-26", D(2026, 3, 26), 74200, "CE", 420.0)       # named a week early: a week of time value left, with the same late move
put("2026-03-26", D(2026, 3, 26), 74200, "PE", 380.0)
put("2026-03-26", D(2026, 3, 26), 74500, "CE", 290.0)
put("2026-03-26", D(2026, 3, 26), 74500, "PE", 540.0)
c.commit()
c.close()
lc = S.expiry_label_check(p7)
why = {s["expiry"]: s["why"] for s in lc["suspect"]}
check("TC-SNX-0034", lc["checked"] == 3 and "2026-03-19" not in why,
      "an index that runs 290 points in the last five minutes of an expiry day does not get a rightly named contract flagged when its prices fit the last half hour's average", lc)
check("TC-SNX-0034", "2026-03-12" not in why,
      "nor when its prices fit the last index price and the average is 320 points away (as from August 2026)", lc)
check("TC-SNX-0034", sorted(why) == ["2026-03-26"] and "time value" in why["2026-03-26"],
      "a contract named a week early is still flagged on a day with the same late move", lc)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
