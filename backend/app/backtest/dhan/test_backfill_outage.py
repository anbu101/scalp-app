# backend/app/backtest/dhan/test_backfill_outage.py
# ── BACKFILL_OUTAGE_20261227 ── (TD-381, DEF-333) TC-BNF-0040…0046
# A BankNifty or Sensex download while the internet is away: it waits and asks
# for the same piece again, stops only after half an hour, can be cancelled
# while it waits, and says how many pieces it really put to Dhan (the time left
# is worked out from those). Dhan and the clock are fakes: no network, no token,
# and no real waiting.
#
#   cd backend && python3 app/backtest/dhan/test_backfill_outage.py
# 10-14 Jun 2024 with one strike each side of the money is 3 pieces x 3 strikes x 2 sides = 18 requests.
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent.parent))     # backend/
from app.backtest.dhan import banknifty_backfill as B  # noqa: E402
from app.backtest.dhan.dhan_client import DhanDataClient, DhanDataError, RollingSeries  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
TMP = tempfile.mkdtemp(prefix="backfill_outage_test_")
OK, FAILS = [0], []
D = date
NO_NET = ("network error: ConnectionError(MaxRetryError(\"HTTPSConnectionPool(host='api.dhan.co', port=443): Max retries "
          "exceeded (Caused by NameResolutionError: Failed to resolve 'api.dhan.co')\"))")     # the words of 27 Dec 2026


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:500]}]")


class Clock:
    """Stands in for time.sleep and time.monotonic: a wait takes no real time.
    `jump` is added once, during the first sleep: a machine that went to sleep."""

    def __init__(self, jump=0.0):
        self.t, self.slept, self.jump = 0.0, [], jump

    def sleep(self, s):
        self.slept.append(s)
        self.t += s + self.jump
        self.jump = 0.0

    def now(self):
        return self.t


def clock(jump=0.0):
    c = Clock(jump)
    B._sleep, B._now = c.sleep, c.now
    return c


def ts_of(d, hh=9, mm=15):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


def weekdays(a, b):
    d = a
    while d <= b:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


class Net:
    """Dhan with 3 candles a weekday. The requests numbered in `down` get no
    answer (the internet is away); from `down_from` on none does; the one
    numbered `dead_at` is told the token has expired."""

    def __init__(self, down=(), down_from=None, dead_at=None):
        self.calls, self.down, self.down_from, self.dead_at = [], set(down), down_from, dead_at

    def fetch_rolling_option(self, **kw):
        self.calls.append(kw)
        n = len(self.calls)
        if n in self.down or (self.down_from and n >= self.down_from):
            raise DhanDataError(NO_NET)
        if n == self.dead_at:
            raise DhanDataError("Dhan error 807: Access token expired — regenerate on web.dhan.co")
        a, b = D.fromisoformat(kw["from_date"]), D.fromisoformat(kw["to_date"])
        off = 0 if kw["strike"] == "ATM" else int(kw["strike"][3:])
        rows = [(ts_of(d, 9, 15 + m), 50000.0 + 100 * off, 200.0 + m) for d in weekdays(a, b) for m in range(3)]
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


def stored(path):
    return q(path, "SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')")[0][0]


def run_opts(path, client, a=D(2024, 6, 10), b=D(2024, 6, 14), **kw):
    kw.setdefault("atm_window", 1)
    return B.backfill_options(db_path=path, client=client, date_from=a, date_to=b, do_monthly=False,
                              today=D(2026, 12, 25), **kw)


same = lambda calls: len({tuple(sorted(k.items())) for k in calls}) == 1      # noqa: E731
ALL = 5 * 3 * 3 * 2                                                           # candles of the whole week

print("The internet goes away in the middle of a run")
ck = clock()
seen = []
c1 = Net(down=range(4, 16))                       # twelve requests in a row get no answer
r1 = run_opts(db("a"), c1, progress_cb=seen.append)
waits = [p for p in seen if p.get("waiting_s") is not None]
check("TC-BNF-0040", r1["errors"] == [] and r1["rows_upserted"] == ALL == stored(db("a")) and len(c1.calls) == 18 + 12 and same(c1.calls[3:16])
      and len(q(db("a"), "SELECT 1 FROM bnf_backfill_done")) == 18,
      "twelve requests in a row with no internet: the run waits, asks for the same piece again and stores every candle; no request is listed as failed",
      (r1["errors"][:1], r1["rows_upserted"], len(c1.calls)))
check("TC-BNF-0040", r1["waited_s"] == 5 + 10 + 20 + 9 * 30 == round(ck.t) and max(ck.slept) <= 1.0,
      "it asks again after 5, 10 and 20 seconds and then every 30", (r1["waited_s"], ck.t))
check("TC-BNF-0040", waits and waits[-1]["waiting_s"] > 240 and all(p["wait_max_s"] == 1800 and p["phase"] == "options" and p["done"] == 4 for p in waits)
      and seen[-1].get("waiting_s") is None and seen[-1]["waited_s"] == 305 and seen[-1]["done"] == 18,
      "while it waits the progress says so and for how long; once Dhan answers the note is gone", (waits[-1:], seen[-1]))

print("The internet stays away")
ck = clock()
c2 = Net(down_from=4)
try:
    run_opts(db("b"), c2)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
kept = stored(db("b"))
check("TC-BNF-0041", "could not be reached for 30 minutes" in said and "kept" in said and "goes on where it stopped" in said and "NameResolutionError" in said
      and "failed requests in a row" not in said and 1800 <= ck.t < 1800 + 60 and same(c2.calls[3:]),
      "after half an hour without an answer the run stops and says why, in plain words; it never went on to the next piece", (said[:200], ck.t, len(c2.calls)))
c3 = Net()
r3 = run_opts(db("b"), c3)
check("TC-BNF-0041", kept == 3 * 3, "what was stored before the stop is kept: the three requests of Friday that were answered", kept)
check("TC-BNF-0041", len(c3.calls) == 18 - 3 and stored(db("b")) == ALL and r3["errors"] == [],
      "the next press fetches only the 15 pieces that are missing", (len(c3.calls), stored(db("b"))))

print("Cancel, a sleeping machine, a dead token")
ck = clock()
c4 = Net(down_from=4)
r4 = run_opts(db("c"), c4, cancel_cb=lambda: ck.t > 12)
check("TC-BNF-0042", r4.get("cancelled") is True and stored(db("c")) == kept and ck.t < 20,
      "Cancel works while the run waits for the internet, and what was stored is kept", (r4, ck.t))
ck = clock(jump=3 * 3600.0)                       # the lid was closed for three hours during the first wait
c5 = Net(down=range(4, 7))
r5 = run_opts(db("d"), c5)
check("TC-BNF-0043", r5["rows_upserted"] == ALL and r5["errors"] == [] and r5["waited_s"] < 300,
      "a machine that slept for three hours has not used the half hour up: the run goes on when it wakes", (r5["waited_s"], ck.t))
ck = clock()
c6 = Net(down=(4, 5), dead_at=6)
try:
    run_opts(db("e"), c6)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
check("TC-BNF-0044", "token" in said and "Connections" in said and len(c6.calls) == 6 and ck.t == 15,
      "an expired token right after the internet is back still stops the run at once, with the words about the token", (said[:120], ck.t))
real = DhanDataClient("c", "t")


class NoNet:
    def post(self, *a, **k):
        raise requests.exceptions.ConnectionError("Failed to resolve 'api.dhan.co'")


real._session = NoNet()
try:
    real.fetch_rolling_option(expiry_flag="WEEK", expiry_code=1, strike="ATM", option_type="CALL",
                              from_date="2024-06-10", to_date="2024-06-11")
    err = None
except DhanDataError as e:
    err = e
check("TC-BNF-0044", err is not None and B._unreachable(err) and not B._unreachable(DhanDataError("Dhan error DH-905: Input exception"))
      and not B._unreachable(DhanDataError("non-JSON response (HTTP 502): Bad Gateway")),
      "what the Dhan client says when a request gets no answer is taken as 'no internet'; a refusal or a broken answer is not", err)

print("The index part")


class Post:
    """requests.post for the index: two candles a weekday from 09:15; the posts numbered in `down` get no answer."""

    def __init__(self, down=()):
        self.n, self.down = 0, set(down)

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.n += 1
        if self.n in self.down:
            raise requests.exceptions.ConnectionError("Failed to resolve 'api.dhan.co'")

        class R:
            status_code = 200
            text = ""

            def json(self):
                a, b = D.fromisoformat(json["fromDate"][:10]), D.fromisoformat(json["toDate"][:10])
                ts = [ts_of(d, 9, 15 + m) for d in weekdays(a, b) for m in range(2)]
                px = [50000.0] * len(ts)
                return {"timestamp": ts, "open": px, "high": px, "low": px, "close": px, "volume": [0] * len(ts)}
        return R()


real_post = B.requests.post
ck = clock()
seen = []
B.requests.post = po = Post(down=range(3, 9))     # post 1 finds the stamp, 2 is the first piece; the second piece fails twice (3 tries each)
rs = B.backfill_spot(db_path=db("f"), client_id="c", access_token="t", date_from=D(2024, 6, 3), date_to=D(2024, 6, 28),
                     today=D(2024, 7, 1), pause_s=0, progress_cb=seen.append)
days = q(db("f"), "SELECT COUNT(DISTINCT date(ts + 19800, 'unixepoch')) FROM backtest_candles_1m WHERE instrument_type='SPOT'")[0][0]
waits = [p for p in seen if p.get("waiting_s") is not None]
check("TC-BNF-0045", rs["requests"] == 2 and days == 20 and rs["rows_upserted"] == 40 and rs["waited_s"] > 0 and po.n == 9
      and waits and all(p["phase"] == "spot" and p["done"] == 1 for p in waits) and seen[-1].get("waiting_s") is None and seen[-1]["done"] == 2,
      "the index part waits through a loss of the internet too, and then stores every day", (rs, days, po.n))
ck = clock()
B.requests.post = Post(down=range(1, 99))
try:
    B.backfill_spot(db_path=db("g"), client_id="c", access_token="t", date_from=D(2024, 6, 3), date_to=D(2024, 6, 28), today=D(2024, 7, 1), pause_s=0)
    said = ""
except B.BankNiftyBackfillError as e:
    said = str(e)
B.requests.post = real_post
check("TC-BNF-0045", "Could not reach Dhan" in said and ck.t < 60,
      "a run started with no internet says so within a minute; it does not sit there for half an hour", (said[:80], ck.t))

print("How many pieces a run really asked for")
ck = clock()
seen = []
run_opts(db("h"), Net(), progress_cb=seen.append)
first = seen[-1]
seen = []
c8 = Net()
run_opts(db("h"), c8, b=D(2024, 6, 21), progress_cb=seen.append)
steps = [(p["done"], p["asked"]) for p in seen]
check("TC-BNF-0046", (first["done"], first["planned"], first["asked"]) == (18, 18, 17) and len(c8.calls) == 18 and seen[-1]["planned"] == 36,
      "the progress counts the pieces Dhan has answered in this run (the one being asked right now is not in yet)", (first, len(c8.calls)))
check("TC-BNF-0046", steps == [(5, 4), (10, 9), (15, 14), (20, 18), (25, 18), (30, 18), (35, 18), (36, 18)],
      "a second run over a new week and a stored one: the new week is fetched first, and the 18 stored pieces it passes over add nothing to the count", steps)

B._sleep, B._now = B.time.sleep, B.time.monotonic
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
