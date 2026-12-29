#!/usr/bin/env python3
# backend/app/backtest/bb3/test_bb3_runner.py — ── BB3_BACKTEST_20261226 ── TC-BB3-0020…0038
# ── INDEX_HISTORY_20261228 ── TC-BB3-0105…0108
# ── LIVE_FILL_20261229 ── TC-BB3-0170…0179 (buys and timed sales at the live moment, and the older way)
#
# BB_V3 "Beacon" with option prices, on a made-up BankNifty market of 29 sessions (fixture_bnf.py). Every price of
# every trade is looked up again in the price table with plain SQL and every rupee is worked out again here. Then
# the same run through the queue, the stored run, and the lists that name a strategy.
# Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/bb3/test_bb3_runner.py
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="bb3_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.bb3.backtest_bb3_runner import DEFAULTS, WRONG_CONTRACT_DAYS, Corpus, merge_cfg, run_bb3_backtest   # noqa: E402
from app.backtest.bb3.fixture_bnf import market, t0                     # noqa: E402
from app.engine.bb_v3 import beacon_core as core                         # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:600]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


DB = str(TMP / "BANKNIFTY.db")
TRUTH, DAYS = market(DB)
EXACT = set(DAYS[::5])
C = sqlite3.connect(DB)
SLIP, QTY = 2.0, 300


def run(a=2, b=-1, db=DB, **o):
    r = run_bb3_backtest(db_path=db, strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[a], date_to=DAYS[b], config_override=o)
    assert not r.get("aborted"), r.get("reason")
    return r


def day_of(ts):
    return next(d for d in DAYS if t0(d) <= ts < t0(d) + 86400)


def minute(ts):
    return (ts - t0(day_of(ts))) // 60 - 555


def bar(sym, ts):
    return C.execute("SELECT c.o, c.h, c.l, c.c, c.volume FROM bt_c1m c JOIN bt_contracts k ON k.contract_id=c.contract_id "
                     "WHERE k.tradingsymbol=? AND c.ts=?", (sym, ts)).fetchone()


def chain(kind, ts):
    """{strike: (close, volume)} of the day's contract at that minute."""
    return {int(k): (c, v) for k, c, v in C.execute(
        "SELECT k.strike, c.c, c.volume FROM bt_c1m c JOIN bt_contracts k ON k.contract_id=c.contract_id "
        "JOIN bt_groups g ON g.grp_id=c.grp_id WHERE g.instrument_type=? AND c.ts=?", (kind, ts))}


def fees(first, last, q):
    """The app's charges for a bought option, in and out (the same sum as test_fib_runner.py)."""
    t = (first + last) * q
    return round((40 + .0003553 * t + .000001 * t) * 1.18 + .0015 * last * q + .00003 * first * q, 2)


def recheck(r, stop_pct=None):
    """Every trade again from the price table. -> list of what is wrong"""
    bad = []
    for t in r["trades"]:
        d, d2 = day_of(t.entry_ts), day_of(t.exit_ts)
        mi, mo = minute(t.entry_ts), minute(t.exit_ts)
        at = 0 if r["config"]["fill_moment"] == "open" else 3      # ── LIVE_FILL_20261229 ── the price of a buy and a planned sale
        raw_in = bar(t.tradingsymbol, t.entry_ts)[at]
        b = bar(t.tradingsymbol, t.exit_ts)
        if t.exit_reason == "SL":
            sl = raw_in * (1 - stop_pct[t.leg] / 100)
            raw_out = b[0] if b[0] < sl else sl
        else:
            raw_out = b[at]
        en, ex = raw_in + SLIP, max(.05, raw_out - SLIP)
        gross, ch = (ex - en) * QTY, fees(en, ex, QTY)
        s_in, s_out = TRUTH[(d, mi)][at], TRUTH[(d2, mo)][3 if t.exit_reason == "SL" else at]
        sign = 1 if t.instrument_type == "CE" else -1
        ok = (t.direction == "BUY" and t.qty == QTY and abs(t.entry_price - en) < .011 and abs(t.exit_price - ex) < .011
              and abs(t.pnl - gross) < .02 and abs(t.charges - ch) < .021 and abs(t.net_pnl - (gross - ch)) < .03
              and abs(t.entry_spot - s_in) < .011 and abs(t.exit_spot - s_out) < .011 and abs(t.points - (s_out - s_in) * sign) < .021
              and t.condition.startswith({"call": "Call · ", "put": "Put · ", "weekend": "Weekend call · "}[t.leg])
              and (t.instrument_type == "CE") == (t.leg != "put") and t.expiry and t.tradingsymbol.endswith(t.instrument_type))
        if not ok:
            bad.append((t.leg, t.tradingsymbol, d, mi, mo, t.exit_reason, t.entry_price, en, t.exit_price, ex, t.entry_spot, s_in))
    return bad


print("── every trade again from the price table ──")
base = run()
T = base["trades"]
legs = {x: [t for t in T if t.leg == x] for x in ("call", "put", "weekend")}
check("TC-BB3-0020", f"each of the {len(T)} trades buys at the open of the minute after its signal and sells at the open of its exit minute, "
      "less ₹2 a unit each way; its charges, net, index levels and points are worked out again here",
      len(T) >= 10 and all(legs.values()) and recheck(base) == [], recheck(base)[:3])


def first_ok(kind, ts_sig, spot, cap, itm=10, vol=300):
    q, a0, sg = chain(kind, ts_sig), int(round(spot / 100) * 100), 1 if kind == "CE" else -1
    for off in range(-itm, 11):
        K = a0 + sg * off * 100
        if K in q and q[K][0] <= cap and q[K][1] >= vol:
            return K
    return None


picks = []
for t in T:
    d = day_of(t.entry_ts)
    sig = minute(t.entry_ts) - 1                      # the weekend call: picked at 15:20, bought at 15:21
    cap = {"call": 800, "put": 800, "weekend": 500}[t.leg]
    picks.append(first_ok(t.instrument_type, t0(d) + (555 + sig) * 60, TRUTH[(d, sig)][3], cap) == int(t.strike))
check("TC-BB3-0021", "the option of every trade is the first from 10 strikes in the money outward that costs at most ₹800 (weekend call ₹500) and traded 300 units in the signal minute",
      all(picks), picks.count(False))

span = sorted((t.entry_ts, t.exit_ts) for t in T)
check("TC-BB3-0022", "never more than one trade open, whatever the leg", all(b0 >= a1 for (_, a1), (b0, _) in zip(span, span[1:])))

W = (core.mm("10:00"), core.mm("11:15"))
sigm = lambda t: minute(t.entry_ts) - 1          # noqa: E731
day_open_ok = []
for t in legs["put"]:
    d = day_of(t.entry_ts)
    prev = DAYS[DAYS.index(d) - 1]
    day_open_ok.append(TRUTH[(d, 0)][0] <= TRUTH[(prev, 374)][3])
wk = [(day_of(t.entry_ts), day_of(t.exit_ts), minute(t.entry_ts), minute(t.exit_ts), t.sl) for t in legs["weekend"]]
check("TC-BB3-0023", "calls from 09:15 to 15:10 and puts up to 12:30, none from a signal after 10:00 up to 11:15, out the same day by 15:21; "
      "puts only on days that opened at or under yesterday's close; the weekend call buys at 15:21 before a break and sells at 09:20, with no stop",
      all(0 <= sigm(t) <= core.mm("15:10") and day_of(t.exit_ts) == day_of(t.entry_ts) and minute(t.exit_ts) <= 366 for t in legs["call"])
      and all(sigm(t) <= core.mm("12:30") and minute(t.exit_ts) <= 366 for t in legs["put"])
      and not any(W[0] < sigm(t) <= W[1] for t in legs["call"] + legs["put"]) and all(day_open_ok)
      and all(m1 == core.mm("15:21") and m2 == core.mm("09:20") and (d2 - d1).days >= 2 and sl is None for d1, d2, m1, m2, sl in wk)
      and base["summary"]["diag_bb3"]["signals_watched"] > 0, (day_open_ok, wk))

later = []
for d in DAYS:
    calls = sorted((t for t in legs["call"] if day_of(t.entry_ts) == d), key=lambda t: t.entry_ts)
    later.append(not any(sum(1 for p in calls[:i] if p.net_pnl < 0) >= 2 for i in range(len(calls))))
check("TC-BB3-0024", "no call after two losing calls in a day", all(later))

dg = base["summary"]["diag_bb3"]
check("TC-BB3-0025", "no trade on a day whose stored candles are another contract (DEF-315); the day still counts for the index",
      "2024-03-28" in WRONG_CONTRACT_DAYS and DAYS[-1] == date(2024, 3, 28) and dg["days_wrong_contract"] == 1
      and not any(day_of(t.entry_ts) == DAYS[-1] for t in T), dg)
check("TC-BB3-0026", "index candles stored a minute early are read at their own minute (DEF-310); those stored right are left alone",
      dg["days_shifted"] == len([d for d in DAYS if d not in EXACT]) and dg["days_short"] == 0, dg)

# ── LIVE_FILL_20261229 ──
print("── the fill moment ──")
late_ = run(fill_moment="close")
sold_ = lambda r: {(t.entry_ts, t.tradingsymbol): t for t in r["trades"]}      # noqa: E731
A_, B_ = sold_(base), sold_(late_)
both_ = [(A_[k], B_[k]) for k in A_.keys() & B_.keys()]
check("TC-BB3-0170", "the older way buys and sells at the close of the same minutes, every price, charge and rupee worked out again; the two ways take mostly the same trades at other prices",
      recheck(late_) == [] and base["config"]["fill_moment"] == "open" and late_["config"]["fill_moment"] == "close" and len(both_) >= .7 * len(T)
      and all(a.entry_price != b.entry_price for a, b in both_) and {t.leg for t, _ in both_} == set(legs), (recheck(late_)[:2], len(both_), len(T)))
old_form = {k: v for k, v in DEFAULTS.items() if k != "fill_moment"}
read_as = {n: merge_cfg(o)[0]["fill_moment"] for n, o in (("whole", old_form), ("whole, changed", {**old_form, "lots": 3}), ("whole, named", {**old_form, "fill_moment": "open"}),
                                                       ("none", None), ("empty", {}), ("a few fields", {"lots": 3}), ("typed", {"fill_moment": " Close "}))}
again = run(**old_form)
check("TC-BB3-0171", "a stored run or form from before the setting repeats with its own fill, the minute's close; no settings or only a few have the live moment; another word is refused",
      read_as == {"whole": "close", "whole, changed": "close", "whole, named": "open", "none": "open", "empty": "open", "a few fields": "open", "typed": "close"}
      and [vars(t) for t in again["trades"]] == [vars(t) for t in late_["trades"]] and "fill_moment must be open" in merge_cfg({"fill_moment": "best"})[1], read_as)

print("── index days the first download left behind ──")
SEP, AUG, NOV, LATE = date(2021, 9, 15), date(2021, 8, 18), date(2022, 11, 3), date(2021, 9, 20)
ODD_DB = TMP / "OLD.db"
market(str(ODD_DB), days=[DAYS[0]])                                   # the file's layout; the index days below are added to it
real = {d: {m: (4500000 + 100 * m + i, 4500000 + 100 * m + 90, 4500000 + 100 * m - 90, 4500000 + 100 * m + 50) for m in range(375)}
        for i, d in enumerate((SEP, AUG, NOV, LATE))}
real[AUG][100] = real[AUG][101] = (4511000,) * 4                      # two minutes in a row without a trade: flat, at one price
put = []
for m, v in real[SEP].items():                                        # the second download, its odd minutes a second late; the first one, a minute early, in the gaps
    put.append((SEP, m, m % 2, v))
    if m and m % 2:
        put.append((SEP, m - 1, 1, v))
        put = [x for x in put if x[:3] != (SEP, m, 1)] + [(SEP, m, 1, v)]
put += [(SEP, 400, 0, (1, 1, 1, 1)), (SEP, 401, 0, (1, 1, 1, 1))]
put += [(AUG, m - 1, 0, v) for m, v in real[AUG].items() if m >= 45]
put += [(NOV, m, 0, v) for m, v in real[NOV].items() if m < 374]
put += [(LATE, m, 0, real[LATE][m] if m != 11 else real[LATE][10]) for m in range(375)]
c = sqlite3.connect(ODD_DB)
c.executemany("INSERT INTO bt_c1m (contract_id, grp_id, ts, o, h, l, c) VALUES (1, 1, ?, ?, ?, ?, ?)",
              [(t0(d) + (555 + m) * 60 + sec, *v) for d, m, sec, v in put])
c.commit()
c.close()
src = Corpus(ODD_DB)
got = src.spot_days(date(2021, 8, 1), date(2022, 12, 31))
src.close()
rs = lambda day, keep: {m: tuple(x / 100 for x in v) for m, v in day.items() if keep(m)}      # noqa: E731
check("TC-BB3-0105", "a day whose 15:29 candle is missing is left at its own minutes (DEF-340)", got[NOV] == rs(real[NOV], lambda m: m < 374))
check("TC-BB3-0106", "a day of August 2021, which starts at 09:59 and ends at 15:28, is still moved a minute later", got[AUG] == rs(real[AUG], lambda m: m >= 45))
check("TC-BB3-0107", "up to 17 Sep 2021 the first download's copies, a minute early, are not read and the candles a second past the minute are (DEF-341); after that a repeated candle stays",
      got[SEP] == rs(real[SEP], lambda m: True) and got[LATE] == {**rs(real[LATE], lambda m: True), 11: tuple(x / 100 for x in real[LATE][10])},
      ([(m, got[SEP].get(m), real[SEP][m]) for m in range(375) if got[SEP].get(m) != tuple(x / 100 for x in real[SEP][m])][:3], len(got[SEP])))

check("TC-BB3-0108", "two flat candles in a row at one price are two minutes, not a copy: both stay", got[AUG].get(100) == got[AUG].get(101) == (45110.0,) * 4, (got[AUG].get(100), got[AUG].get(101)))

print("── settings ──")
tight = run(call_stop_pct=1, put_stop_pct=1)
sls = [t for t in tight["trades"] if t.exit_reason == "SL"]
check("TC-BB3-0027", f"a 1% stop: {len(sls)} trades stopped, each at its stop or at the open of a minute that opened under it, all rechecked",
      len(sls) >= 3 and any(t.entry_ts == t.exit_ts for t in sls) and recheck(tight, {"call": 1, "put": 1}) == [] and all(t.sl is not None for t in sls), recheck(tight, {"call": 1, "put": 1})[:3])
none = run(min_volume=600)
nolegs = run(call_on=False, weekend_on=False, guard_on=False)
check("TC-BB3-0028", "a volume floor nobody meets: no calls or puts, and the run says why; calls and the weekend call off: puts only, nothing watched",
      not [t for t in none["trades"] if t.leg != "weekend"] and none["summary"]["diag_bb3"].get("skip: no option under the price ceiling with volume", 0) > 0
      and {t.leg for t in nolegs["trades"]} == {"put"} and nolegs["summary"]["diag_bb3"]["signals_watched"] == 0)

bad = {
    "call_until": ({"call_until": "15:25"}, "Calls: the last entry time must be before the square-off (15:20)"),
    "weekend_buy": ({"weekend_buy": "15:15"}, "The weekend call is bought after the square-off (15:20)"),
    "time": ({"put_until": "12.30"}, "put_until must be a time from 09:15 to 15:29 like 09:45 (got '12.30')"),
    "number": ({"call_cap": "lots"}, "call_cap must be a number (got 'lots')"),
    "negative": ({"min_volume": -5}, "min_volume cannot be negative"),
    "all off": ({"call_on": False, "put_on": False, "weekend_on": False}, "Turn on at least one of calls, puts and the weekend call"),
    "watch": ({"guard_from": "11:30"}, "The watch-only window must start before it ends"),
    "lots": ({"lots": 0}, "Lots must be 1 or more"),
}
said = {k: merge_cfg(o)[1] for k, (o, _) in bad.items()}
check("TC-BB3-0029", "settings that cannot work are refused in words; the defaults and the words 'on' / 'off' pass",
      all(said[k] == w for k, (_, w) in bad.items()) and merge_cfg(None)[1] == "" and merge_cfg({"put_on": "off", "candle_min": "2"})[0]["put_on"] is False,
      {k: v for k, v in said.items() if v != bad[k][1]})

s = base["summary"]
nets = [t.net_pnl for t in sorted(T, key=lambda t: (t.exit_ts, t.entry_ts))]
eq = peak = dd = 0.0
for n in nets:
    eq += n
    peak = max(peak, eq)
    dd = max(dd, peak - eq)
check("TC-BB3-0030", "the summary adds up: trades, wins, net, charges and the deepest fall; the counters per leg add up to the run",
      s["total_trades"] == len(T) and abs(s["net_pnl"] - sum(nets)) < .05 and abs(s["max_drawdown"] - dd) < .05
      and s["wins"] == sum(n > 0 for n in nets) and abs(sum(dg.get(f"net_{x}", 0) for x in legs) - s["net_pnl"]) < .1
      and sum(dg.get(f"trades_{x}", 0) for x in legs) == len(T), (s, dg))

part = run(a=12)
key = lambda t: (t.entry_ts, t.exit_ts, t.tradingsymbol, t.net_pnl)   # noqa: E731
check("TC-BB3-0031", "the indicators are warmed up on the days before the start: a run from day 13 trades as the full run does from day 14 on",
      [key(t) for t in part["trades"] if day_of(t.entry_ts) > DAYS[12]] == [key(t) for t in T if day_of(t.entry_ts) > DAYS[12]]
      and all(day_of(t.entry_ts) >= DAYS[12] for t in part["trades"]))

n = [0]


def stop_soon():
    n[0] += 1
    return n[0] > 8


cut = run_bb3_backtest(db_path=DB, strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[2], date_to=DAYS[-1], config_override={}, cancel_cb=stop_soon)
seen = []
done = run_bb3_backtest(db_path=DB, strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[2], date_to=DAYS[-1], config_override={}, progress_cb=seen.append)
check("TC-BB3-0032", "a cancelled run stops at once with what it has; the progress counts the days of the range",
      len(cut["trades"]) < len(T) and seen and seen[-1]["total_days"] == len(DAYS) - 2 and seen[-1]["day"] == len(DAYS) - 2
      and len(done["trades"]) == len(T), (len(cut["trades"]), seen[-1:] if seen else None))

print("── the rest of the app ──")
from app.backtest import queue_worker as Q                            # noqa: E402
from app.backtest.repo import backtest_repo as R                      # noqa: E402
tok = Q.DB_OVERRIDE.set(DB)
try:
    qr = Q._dispatch_run_impl(strategy_id="BB_V3", underlying="NIFTY", df=DAYS[2], dt=DAYS[-1], config={}, progress_cb=None, cancel_cb=None)
finally:
    Q.DB_OVERRIDE.reset(tok)
same = [key(t) for t in qr["trades"]] == [key(t) for t in T]
qr["meta"] = {"strategy_id": "BB_V3", "underlying": "BANKNIFTY", "date_from": str(DAYS[2]), "date_to": str(DAYS[-1])}
rid = R.persist_run(qr)
back = R.get_run(rid)
tr = back["trades"]
check("TC-BB3-0033", "the queue gives the same trades (whatever underlying the page sends), and a stored run comes back with every trade",
      same and "BB_V3" in Q._NO_PACK and len(tr) == len(T) and sorted(t["condition"] for t in tr) == sorted(t.condition for t in T)
      and abs(sum(t["net_pnl"] for t in tr) - s["net_pnl"]) < .1, (same, len(tr)))

empty = TMP / "backtest"
empty.mkdir()
(empty / "backtest.db").write_bytes(b"")
no = run_bb3_backtest(db_path=str(empty / "backtest.db"), strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[0], date_to=DAYS[-1])
(empty / "corpus").mkdir()
shutil.copy(DB, empty / "corpus" / "BANKNIFTY.db")
beside = run_bb3_backtest(db_path=str(empty / "backtest.db"), strategy_id="BB_V3", underlying="NIFTY", date_from=DAYS[2], date_to=DAYS[-1])
back_to_front = run_bb3_backtest(db_path=DB, strategy_id="BB_V3", underlying="BANKNIFTY", date_from=DAYS[5], date_to=DAYS[1])
check("TC-BB3-0034", "with no BankNifty download the run stops and says where to get it; the app's backtest.db finds the download beside it; dates back to front are refused",
      no["aborted"] and "BankNifty" in no["reason"] and [key(t) for t in beside["trades"]] == [key(t) for t in T]
      and back_to_front["aborted"] and "before the start" in back_to_front["reason"], (no.get("reason"), back_to_front.get("reason")))

from app.backtest.replay import replay_core as RC                     # noqa: E402
home_bt = Path(RC.runs_db_path()).parent
(home_bt / "corpus").mkdir(exist_ok=True)
shutil.copy(DB, home_bt / "corpus" / "BANKNIFTY.db")
drawn = []
for t in tr:
    ch = RC.build_replay(rid, int(t["id"]))
    ok = (ch.get("ok") and ch["spot"]["label"] == "BANKNIFTY spot" and len(ch["spot"]["bars"]) >= 300 and ch["legs_bars"].get(t["tradingsymbol"])
          and ch["config_brief"].startswith("Beacon · " + t["condition"].split(" · ")[0])
          and not [n for n in ch["notes"] if "no spot bars" in n or "no indicator builder" in n or "unavailable" in n])
    drawn.append(ok or (t["tradingsymbol"], ch.get("error"), ch.get("notes"), (ch.get("spot") or {}).get("label")))
check("TC-BB3-0038", "the chart of every trade draws the BankNifty index and the option from the BankNifty download, and names Beacon and the leg",
      len(drawn) == len(T) and all(d is True for d in drawn), [d for d in drawn if d is not True][:3])

js_src = (REPO / "frontend/src/pages/backtest/beaconConfig.js").read_text(encoding="utf-8")
fmt_src = (REPO / "frontend/src/components/kit/format.js").read_text(encoding="utf-8")
node = shutil.which("node") or next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), None)
if node:
    body = fmt_src + "\n" + "\n".join(l for l in js_src.split("\n") if not l.startswith("import ")) + "\nconsole.log(JSON.stringify(bb3ConfigOf(BB3_DEFAULTS)));\n"
    (TMP / "b.mjs").write_text(body, encoding="utf-8")
    form = json.loads(subprocess.run([node, str(TMP / "b.mjs")], capture_output=True, text=True, check=True).stdout)
    mine = {k: (float(v) if isinstance(v, float) else v) for k, v in DEFAULTS.items()}
    check("TC-BB3-0035", "the form's first values are the runner's defaults, field by field (the study's L)", form == mine,
          {k: (form.get(k), mine.get(k)) for k in {*form, *mine} if form.get(k) != mine.get(k)})
else:
    print("  skip TC-BB3-0035 (node is not installed)")

from app.config.strategy_display import STRATEGY_DISPLAY              # noqa: E402
text = lambda p: (REPO / p).read_text(encoding="utf-8")               # noqa: E731
lists = {"names": STRATEGY_DISPLAY.get("BB_V3") == ("BB V3", "Beacon"), "page names": 'code: "Beacon"' in text("frontend/src/strategies/displayNames.js"),
         "colour": 'BB_V3: "#' in text("frontend/src/strategies/displayNames.js"), "monitor": '"BB_V3": "Beacon"' in text("monitor_server/strategies.py"),
         "routes": text("backend/app/api/backtest_routes.py").count('"BB_V3"') == 2, "picker": 'id: "BB_V3"' in text("frontend/src/pages/Backtest.jsx"),
         "report": '"BB_V3": "BB3",' in text("backend/app/backtest/report/report_engine.py"), "queue": 'if strategy_id == "BB_V3":' in text("backend/app/backtest/queue_worker.py")}
check("TC-BB3-0036", "every list that names a strategy has Beacon", all(lists.values()), lists)

L = merge_cfg(None)[0]
check("TC-BB3-0037", "the defaults are the study's L: 10 lots of 30, ₹2 slippage, calls BB 1.5 / RSI 70 / ST 7,2 / stop 15%, puts BB 2 / RSI 25 / ST 10,2 / stop 10% "
      "up to 12:30 with the slow exit 20% / 10 min / ST 10,3, watch 10:00 to 11:15, weekend call ₹500",
      (L["lots"], L["slippage_rs"], L["call_bb_k"], L["call_rsi"], L["call_st_len"], L["call_stop_pct"], L["call_max_losing"],
       L["put_bb_k"], L["put_rsi"], L["put_st_len"], L["put_stop_pct"], L["put_until"], L["put_slow_arm_pct"], L["put_slow_min"],
       L["put_slow_st_mult"], L["guard_from"], L["guard_until"], L["weekend_cap"], L["eod_square_off"], L["itm_steps"], L["min_volume"])
      == (10, 2.0, 1.5, 70.0, 7, 15.0, 2, 2.0, 25.0, 10, 10.0, "12:30", 20.0, 10, 3.0, "10:00", "11:15", 500.0, "15:20", 10, 300), L)

C.close()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
