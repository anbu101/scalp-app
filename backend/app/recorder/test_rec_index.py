# backend/app/recorder/test_rec_index.py — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) TC-REC-0240…0252, 0255…0258
#
# The Sensex and BankNifty candles of the day, kept every trading evening (rec_index.py). A throw-away HOME, a fake Kite,
# made-up contract lists; no network, no login, no broker. The clock is the test's own.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_rec_index.py
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

HOME = tempfile.mkdtemp(prefix="rec_index_")
os.environ["HOME"] = os.environ["USERPROFILE"] = HOME
for _v in ("SCALP_APP_HOME", "SCALP_RECORDER", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)

import pandas as pd                                                      # noqa: E402

import app.backtest.backfill.kite_backfill as KB                         # noqa: E402
from app.recorder import rec_db as RD                                    # noqa: E402
from app.recorder import rec_index as RX                                 # noqa: E402
from app.recorder import rec_jobs as RJ                                  # noqa: E402
from app.recorder import rec_pull as RP                                  # noqa: E402

KB.THROTTLE_S = KB.BACKOFF_BASE_S = 0.0
IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []
assert str(RD.app_home()).startswith(HOME)


def check(tc, name, ok, note=""):
    if ok:
        OK[0] += 1
    else:
        FAILS.append(tc)
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + (f"  [{str(note)[:700]}]" if not ok else ""))


def ts(d, hh, mm):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


MON, TUE, WED, THU = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)
SX_EXP, SX_NEXT, BN_EXP, BN_NEXT = "2026-12-17", "2026-12-24", "2026-12-29", "2027-01-25"
LEVEL = {265: 80000.0, 260105: 52000.0}
CON = {}
for name, exch, mid, exps in (("SENSEX", "BFO", 80000, (SX_EXP, SX_NEXT)), ("BANKNIFTY", "NFO", 52000, (BN_EXP, BN_NEXT))):
    for e in exps:
        for k in range(mid - 3000, mid + 3001, 100):
            for typ in ("CE", "PE"):
                t = 1000 + len(CON)
                CON[t] = {"instrument_token": t, "tradingsymbol": f"{name}{e[2:].replace('-', '')}{k}{typ}", "name": name, "expiry": e, "strike": float(k),
                          "instrument_type": typ, "segment": f"{exch}-OPT", "exchange": exch, "lot_size": 20}
JUNK = [dict(next(iter(CON.values())), instrument_token=9, name="SENSEX50", tradingsymbol="SENSEX5026DEC25000CE"),
        dict(next(iter(CON.values())), instrument_token=8, instrument_type="FUT", tradingsymbol="SENSEX26DECFUT")]


class Kite:
    def __init__(self):
        self.calls, self.fail, self.down, self.tick, self.short = [], set(), None, 0, set()

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        t = int(instrument_token)
        self.calls.append((t, from_date[:16], to_date[:16], interval, oi))
        NOW[0] += self.tick
        if self.down:
            raise self.down
        if t in self.fail:
            raise RuntimeError("Kite says no")
        lo, hi = (int(datetime.fromisoformat(x).replace(tzinfo=IST).timestamp()) for x in (from_date, to_date))
        out = []
        for i, x in enumerate(range(lo - lo % 60, hi + 1, 60)):
            if t in self.short and i > 200:
                break
            p = LEVEL.get(t, 100.0) + (i % 40) * (5.0 if t in LEVEL else 0.05)
            out.append({"date": datetime.fromtimestamp(x, IST), "open": p, "high": p + 1, "low": p - 1, "close": p, "volume": 0 if t in LEVEL else 20, "oi": 0 if t in LEVEL else 1000 + i})
        return out


NOW, SAID, KITE = [0], [], [Kite()]
RP.now_ts = lambda: NOW[0]
RJ._audit = lambda m: SAID.append(m)
RJ.is_trading_day = lambda d: d.weekday() < 5
RJ.is_admin = lambda: True
HELD = {}
RP.app_contracts = lambda d, name="NIFTY": set(HELD.get((d, name), ()))
LIST = [None]


def lists(day=None, rows=None):
    """The list the app has now, and the ones it kept, as the real files."""
    import app.fetcher.zerodha_instruments as ZI
    ZI.load_instruments_df = lambda *a, **k: pd.DataFrame([dict(r, expiry=date.fromisoformat(r["expiry"])) for r in [*CON.values(), *JUNK] if r["expiry"] >= RP.ist_date(NOW[0]).isoformat()])


lists()


def keep_list(d):
    RP._snapshot_dir().mkdir(parents=True, exist_ok=True)
    for exch in ("NFO", "BFO"):
        pd.DataFrame([r for r in [*CON.values(), *JUNK] if r["exchange"] == exch and r["expiry"] >= d.isoformat()]).to_csv(RP._snapshot_dir() / f"{exch}_{d.isoformat()}.csv", index=False)


def reset(d=None, hh=0, mm=0):
    shutil.rmtree(RD.app_home() / "backtest", ignore_errors=True)
    shutil.rmtree(RP._snapshot_dir(), ignore_errors=True)
    RD._SCHEMA_DONE.clear(), RX._HAS.clear(), SAID.clear(), HELD.clear()
    RX.STATE.last_error, RX.STATE.last_try, RJ.STATE.kite_backoff_until = None, 0, 0
    KITE[0] = Kite()
    if d:
        NOW[0] = ts(d, hh, mm)


def go(d, hh, mm, only_today=True):
    """One pass at that time. only_today: the days before are not looked at."""
    NOW[0] = ts(d, hh, mm)
    back, RX.DAYS_BACK = RX.DAYS_BACK, 0 if only_today else RX.DAYS_BACK
    try:
        return RX.run(NOW[0], kite_factory=lambda: KITE[0])["days"]
    finally:
        RX.DAYS_BACK = back


def rows(und, sql, *a):
    c = sqlite3.connect(RX.path_for(und))
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def status(und, d):
    c = RD.connect(RX.path_for(und))
    try:
        return RP.day_status(c, d)
    finally:
        c.close()


print("── the evening ──")
reset()
HELD[(WED, "SENSEX")] = {f"SENSEX26122483000PE", f"SENSEX26121780000CE"}
early = [go(WED, *t) for t in ((8, 55), (9, 20), (12, 0), (15, 40), (15, 49))]
no_calls = len(KITE[0].calls)
done = go(WED, 15, 50)
K = {und: rows(und, "SELECT DISTINCT expiry, strike, instrument_type, tradingsymbol FROM backtest_candles_1m WHERE instrument_type<>'SPOT'") for und in RX.SPEC}
sx = sorted({k for e, k, _, _ in K["SENSEX"] if e == SX_EXP})
check("TC-REC-0240", "Kite is asked from 15:50 on, not once between 08:55 and 15:50 of a trading day; then both indexes are recorded whole",
      early == [[]] * 5 and no_calls == 0 and done == [("SENSEX", "2026-12-16", "clean"), ("BANKNIFTY", "2026-12-16", "clean")], (early, no_calls, done, status("SENSEX", WED)))
check("TC-REC-0241", "the nearest Sensex week and BankNifty month, calls and puts, from 16 strikes under the day's low to 16 over its high, and a contract a strategy held outside of that; no SENSEX50, no future",
      sx[0] == 79900 - 1600 and sx[-1] == 80200 + 1600 + 0 and len(sx) == (sx[-1] - sx[0]) / 100 + 1 and {(e, k) for e, k, _, _ in K["SENSEX"] if e != SX_EXP} == {(SX_NEXT, 83000.0)}
      and {e for e, *_ in K["BANKNIFTY"]} == {BN_EXP} and all(n == 2 * len(sx) for n in [sum(e == SX_EXP for e, *_ in K["SENSEX"])]) and not [s for *_, s in K["SENSEX"] if "SENSEX50" in s], (sx[0], sx[-1], len(sx)))
t0 = ts(WED, 9, 15)
opt = rows("SENSEX", "SELECT MIN(ts), MAX(ts), COUNT(*), MIN(oi) FROM backtest_candles_1m WHERE tradingsymbol='SENSEX26121780000CE'")[0]
spot = rows("BANKNIFTY", "SELECT MIN(ts), MAX(ts), COUNT(*), MIN(tradingsymbol), MIN(instrument_token) FROM backtest_candles_1m WHERE instrument_type='SPOT'")[0]
check("TC-REC-0242", "the index from 09:15 to 15:29 and the options to 15:44, minute by minute with open interest, in files of their own beside the NIFTY one; the downloads are not written",
      opt == (t0, ts(WED, 15, 44), 390, 1000) and spot == (t0, ts(WED, 15, 29), 375, "BANKNIFTYSPOT", 260105) and RX.path_for("SENSEX") == RD.db_path().with_name("SENSEX.db")
      and not (RD.main_db_path().parent / "corpus").exists() and not RD.db_path().exists() and all(c[3] == "minute" and c[4] is True for c in KITE[0].calls), (opt, spot))
n = len(KITE[0].calls)
again = go(WED, 16, 30)
check("TC-REC-0243", "a day that is whole is not asked for again", again == [] and len(KITE[0].calls) == n and len({c[0] for c in KITE[0].calls}) == n, (again, n))

print("── when something fails ──")
reset()
bad = next(t for t, r in CON.items() if r["tradingsymbol"] == "SENSEX26121780100PE")
KITE[0].fail = {bad}
one = go(WED, 15, 50)
n = len(KITE[0].calls)
soon = go(WED, 16, 5)
KITE[0].fail = set()
KITE[0].calls.clear()
two = go(WED, 16, 10)
check("TC-REC-0244", "one contract that failed keeps the day open; twenty minutes later only that one is asked for, and the day is whole",
      one[0] == ("SENSEX", "2026-12-16", "partial") and one[1][2] == "clean" and soon == [] and two == [("SENSEX", "2026-12-16", "clean")] and [c[0] for c in KITE[0].calls] == [bad], (one, soon, two, len(KITE[0].calls)))
reset()
KITE[0].fail = {bad}
tries = [go(WED, 16 + i // 2, 30 * (i % 2)) for i in range(7)]
st = status("SENSEX", WED)
check("TC-REC-0245", "after five tries the day stays as it is, marked as recorded in part, and is not asked for any more",
      [bool(x) for x in tries] == [True] * 5 + [False] * 2 and st["quality"] == "partial" and st["attempts"] == 5 and st["final_at"] and not RX.day_ready("SENSEX", WED) and RX.day_ready("BANKNIFTY", WED), (tries, st))
reset()
KITE[0].down = ConnectionError("no route")
off = go(WED, 15, 50)
n = len(KITE[0].calls)
soon = go(WED, 15, 55)
st = status("SENSEX", WED)
KITE[0].down = None
on = go(WED, 16, 11)
NOW[0] = ts(WED, 16, 11)
check("TC-REC-0246", "no internet: the pull stops at once, uses up no try, waits, and the day is whole later the same evening",
      off == [("SENSEX", "2026-12-16", "lost")] and n <= 4 and soon == [] and st["attempts"] == 0 and not st["final_at"] and [x[2] for x in on] == ["clean", "clean"] and RX.STATE.last_error is None, (off, n, soon, st, on))
reset()
r = RX.run(ts(WED, 15, 50), kite_factory=lambda: None)
NOW[0] = ts(WED, 15, 50)
said = [x for x in SAID if "not recorded" in x]
w1 = RX.status()["why"]
reset()
KITE[0].short = {265}
sh = go(WED, 15, 50)
KITE[0].short = set()
sh2 = go(WED, 16, 20)
check("TC-REC-0247", "no Zerodha login is said and nothing raises; an index that stops at 12:36 is no whole day and is asked for again",
      r["days"] == [] and len(said) == 1 and w1 == "login" and sh[0][2] == "partial" and sh2[0] == ("SENSEX", "2026-12-16", "clean"), (r, said, w1, sh, sh2))

print("── missed days ──")
reset()
keep_list(MON)
c = go(WED, 7, 0, only_today=False)
check("TC-REC-0248", "days the app was closed are fetched the next morning before 08:55 while their contracts live, newest first and three a pass; the list of contracts kept that week shows that none had expired",
      c == [("SENSEX", "2026-12-15", "clean"), ("BANKNIFTY", "2026-12-15", "clean"), ("SENSEX", "2026-12-14", "clean")], c)
reset()
keep_list(MON)
gone = go(date(2026, 12, 19), 10, 0, only_today=False) + go(date(2026, 12, 19), 10, 5, only_today=False)     # a Saturday: the week of the 17th has left Kite
got = status("SENSEX", THU)
bn = status("BANKNIFTY", THU)
idx = rows("SENSEX", "SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?", ts(THU, 0, 0), ts(THU, 23, 59))[0][0]
nxt = rows("SENSEX", "SELECT COUNT(*) FROM backtest_candles_1m WHERE expiry=? AND ts>=? AND ts<?", SX_NEXT, ts(THU, 0, 0), ts(THU, 23, 59))[0][0]
RP._snapshot_dir().joinpath("BFO_2026-12-14.csv").unlink()
conn = RD.connect(RX.path_for("SENSEX"))
nolist = RX.pull_day(conn, KITE[0], "SENSEX", WED, now=NOW[0])
conn.close()
check("TC-REC-0249", "a week that has expired cannot be fetched any more: the day is never marked whole, next week's contracts are not taken for it, its index is kept; without a kept list the day is not trusted either",
      got["quality"] == "partial" and got["lost_n"] > 60 and idx == 375 and nxt == 0 and bn["quality"] == "clean" and nolist["quality"] == "partial" and "no contract list of that day was kept" in nolist["notes"], (gone, got, idx, nxt, bn["quality"], nolist))
reset()
keep_list(MON)
KITE[0].tick = 60                                                    # every question takes a minute
late = go(WED, 8, 40, only_today=False)
check("TC-REC-0250", "a pull still running at 08:55 stops there and the day stays open, without using up a try",
      late == [("SENSEX", "2026-12-15", "partial")] and len(KITE[0].calls) == 15 and status("SENSEX", TUE)["attempts"] == 0 and not status("SENSEX", TUE)["final_at"], (late, len(KITE[0].calls)))

print("── who asks, and who reads ──")
reset(WED, 15, 50)
from app.backtest.util import compact_store as CS                        # noqa: E402
(RD.main_db_path().parent / "corpus").mkdir(parents=True)
w = sqlite3.connect(RD.main_db_path().parent / "corpus" / "SENSEX.db")
CS.create_compact(w)
R_ = [(1, ts(TUE, 9, 15) + 60 * i, "SENSEX", "SENSEXSPOT", "SPOT", 0.0, "", 1.0, 1.0, 1.0, 1.0, 0, 0) for i in range(375)]
R_ += [(9_000_000_100 + 2 * k + s, ts(TUE, 9, 15), "SENSEX", f"X{k}{s}", ("CE", "PE")[s], float(k), SX_EXP, 1.0, 1.0, 1.0, 1.0, 5, 5) for k in range(20) for s in (0, 1)]
RD.write_candles(w, R_)
w.commit(), w.close()
keep_list(MON)
NOW[0] = ts(WED, 7, 0)
due = RX.due_days(NOW[0])
ready = (RX.day_ready("SENSEX", TUE), RX.day_ready("SENSEX", "2026-12-14"), RX.day_ready("BANKNIFTY", TUE), RX.day_ready("NIFTY", TUE))
calls = []
real, RX.run = RX.run, lambda: calls.append(1)
rp, wm, RJ.run_pass, RJ.watch_missed = RJ.run_pass, RJ.watch_missed, lambda: calls.append("nifty"), lambda: None
RJ._driver_pass()
spawned, sp = [], RJ._spawn
RJ._spawn = lambda f, *a, **k: spawned.append(f)
os.environ["SCALP_SUPERVISED"] = "systemd"
RJ.recorder_driver_job()
os.environ.pop("SCALP_SUPERVISED")
RJ.recorder_driver_job()
RJ._spawn, RX.run, RJ.run_pass, RJ.watch_missed = sp, real, rp, wm
check("TC-REC-0251", "a missed day the download has is not fetched again and counts as ready to read; the pull runs after the NIFTY one on the same worker, and never on a server",
      ("SENSEX", TUE) not in due and ("BANKNIFTY", TUE) in due and ready == (True, False, False, False) and calls == ["nifty", 1] and spawned == [RJ._driver_pass], (due, ready, calls, spawned))
go(WED, 15, 50)
s = RX.status()
check("TC-REC-0252", "the recorder card gets the last day of both, whether it is whole, and when it was stored",
      s["why"] is None and s["files"]["BANKNIFTY"] == {"say": "BankNifty", "day": "2026-12-16", "quality": "clean", "at": ts(WED, 15, 50), "open": False, "missed": []}, s)

print("── what stays incomplete ──")
reset()
HELD[(TUE, "SENSEX")] = HELD[(WED, "SENSEX")] = {"SENSEX26121081000CE"}      # bought in the week before, never closed in the app
old = [go(d, 15, 50) for d in (TUE, WED)]
HELD[(THU, "SENSEX")] = {"SENSEX26121799900CE"}
odd = go(THU, 15, 50)
check("TC-REC-0255", "an open trade in a contract that expired before the day is no part of the day: the day is whole; a held contract of a week that lives and is in no list keeps it open",
      [x[0][2] for x in old] == ["clean", "clean"] and RX.day_ready("SENSEX", WED) and odd[0][2] == "partial" and "SENSEX26121799900CE" in status("SENSEX", THU)["notes"], (old, odd, status("SENSEX", WED)))

reset()
KITE[0].fail = {bad}
MSG, CHAT = [], [False]


def tell(title, text):
    MSG.append((title, text))
    return CHAT[0]


w0 = []
for i in range(5):
    w0.append((go(WED, 16 + i // 2, 30 * (i % 2)), RX.watch(NOW[0], notify=tell) if i < 4 else None)[1])
w1 = RX.watch(ts(WED, 18, 0), notify=tell)
CHAT[0] = True
w2, w3 = RX.watch(ts(WED, 18, 30), notify=tell), RX.watch(ts(WED, 19, 0), notify=tell)
w4 = RX.watch(ts(WED, 21, 0), notify=tell)
NOW[0] = ts(THU, 15, 55)
KITE[0].fail = set()
go(THU, 15, 55)
s = RX.status()["files"]
wd = RX.watch(ts(THU, 12, 0), notify=tell)
(RD.main_db_path().parent / "corpus").mkdir(parents=True, exist_ok=True)
w = sqlite3.connect(RD.main_db_path().parent / "corpus" / "SENSEX.db")
CS.create_compact(w)
RD.write_candles(w, [(*r[:1], r[1] + 86400, *r[2:]) for r in R_])
w.commit(), w.close()
s2 = RX.status()["files"]["SENSEX"]
check("TC-REC-0256", "a day given up as incomplete is told to the owner on Telegram once (again after an hour when no chat took it) and stays on the card after the next evening, until it is downloaded",
      w0 == [[], [], [], [], None] and w1 == w3 == [("SENSEX", "2026-12-16")] and w2 == w4 == wd == [] and len(MSG) == 2 and MSG[0] == ("MARKET DATA NOT RECORDED",
      "Sensex: Wed 16 Dec (recorded only in part).\nThe app has stopped trying. A Sphinx, Ember or Beacon backtest reads this day only after a download: Backtest, Backfill.")
      and s["SENSEX"]["day"] == "2026-12-17" and s["SENSEX"]["quality"] == "clean" and s["SENSEX"]["missed"] == [{"day": "2026-12-16", "why": "partial"}] and s["BANKNIFTY"]["missed"] == [] and s2["missed"] == [],
      (w0, w1, w2, w3, w4, MSG, s, s2["missed"]))
reset()
keep_list(MON)
sat = date(2026, 12, 19)
for i in range(12):
    go(sat, 10 + i // 2, 30 * (i % 2), only_today=False)
n = rows("SENSEX", "SELECT COUNT(*) FROM day_status WHERE final_at IS NOT NULL AND quality<>'clean'")[0][0]
MSG.clear()
first = (RX.watch(ts(sat, 17, 0), notify=tell), RX.status()["files"]["SENSEX"]["missed"])
check("TC-REC-0257", "days before the first evening of this computer are fetched when Kite still has them, and nothing is said about those it has not", n > 0 and first == ([], []) and MSG == [], (n, first))


class Proc:
    ended = False

    def poll(self):
        return None

    def terminate(self):
        self.ended = True


reset()
RX.STATE.awake_day = None
until, ea, first_one = [], RJ.ensure_awake, Proc()
RJ.STATE.awake, RJ.ensure_awake = first_one, lambda now, m: until.append(m) or True
go(WED, 15, 50)
whole = list(until)
reset()
KITE[0].fail = {bad}
go(WED, 15, 50), go(WED, 16, 10)
RJ.ensure_awake, RJ.STATE.awake = ea, None
check("TC-REC-0258", "while today is not whole the Mac is kept awake for all five tries (until 17:25), asked for once; not when the first try was enough",
      whole == [] and until == [17 * 60 + 25] and first_one.ended and RX.AWAKE_RETRY > RX.FROM_MIN + (RX.TRIES - 1) * RX.RETRY_S // 60, (whole, until, first_one.ended))

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
