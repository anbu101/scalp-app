#!/usr/bin/env python3
# backend/app/backtest/fib/test_fib_runner.py — ── FIB_V1_20261224 ── TC-FIB-0017…0035, 0055…0057, 0065
#
# The Fibonacci breakout with option prices, on a made-up market of 16 sessions. Every price of every trade is
# looked up again in the price table with plain SQL and every rupee is worked out again here. Then the same run
# through the queue, the stored run, the trade chart, and the lists that name a strategy.
# Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/fib/test_fib_runner.py
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="fib_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

from app.backtest.engine.expiry_calendar import expected_expiry_for_day   # noqa: E402
from app.backtest.fib.backtest_fib_runner import DEFAULTS, Leg, merge_cfg, merge_diag, run_fib_backtest   # noqa: E402
from app.backtest.fib.fixture_market import market, sessions, t0      # noqa: E402
from app.backtest.fib.fib_v1_engine import Exit                       # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:600]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


DAYS = sessions(date(2026, 3, 9), 16)
DB = str(TMP / "bt.db")
C = market(DB, DAYS, 5)


def run(db=DB, a=0, b=-1, **o):
    r = run_fib_backtest(db_path=db, strategy_id="FIB_V1", underlying="NIFTY", date_from=DAYS[a], date_to=DAYS[b], config_override={"lot_size": 65, "trigger_minutes": 5, **o})
    assert not r.get("aborted"), r.get("reason")
    return r


def bar(sym, ts):
    return C.execute("SELECT open,high,low,close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?", (sym, ts)).fetchone()


def fees(first, last, q, sold_first=False):
    """The app's charges for one option, in and out. Stamp duty is on the purchase: the second price when it was sold first (CHARGES_OPEN_LEGS_20261231)."""
    t = (first + last) * q
    return round((40 + .0003553 * t + .000001 * t) * 1.18 + .0015 * (first if sold_first else last) * q + .00003 * (last if sold_first else first) * q, 2)


POINTS = re.compile(r"^(Cross|Rejection) (up|down) \| Nifty ([\d.]+) → ([\d.]+) = ([+-][\d.]+) pts(?: · hedge (\d+)(CE|PE) ([\d.]+) → ([\d.]+))?$")


def recheck(r):
    """Every trade again from the price table. → list of what is wrong"""
    c, bad = r["config"], []
    sell, slip = c["leg_action"] == "SELL", c["slippage_rs"]
    for t in r["trades"]:
        m = POINTS.match(t.condition)
        if not m:
            bad.append(("label", t.condition))
            continue
        up, spot_in, spot_out = m[2] == "up", float(m[3]), float(m[4])
        before = bar("NIFTY", t.entry_ts - 60)
        at = {"SL": 3, "TP": 3, "TRAIL": 3, "EOD": 0}[t.exit_reason]
        px_in, px_out = bar(t.tradingsymbol, t.entry_ts)[0], bar(t.tradingsymbol, t.exit_ts)[at]
        s = -1 if sell else 1
        en, ex = max(.05, px_in + s * slip), max(.05, px_out - s * slip)
        gross = s * (ex - en) * t.qty
        ch = fees(en, ex, t.qty, sell)
        if m[6]:
            h = t.tradingsymbol.replace(f"{t.strike:.0f}", m[6])
            hi, ho = bar(h, t.entry_ts)[0] + slip, max(.05, bar(h, t.exit_ts)[at] - slip)
            gross += (ho - hi) * t.qty
            ch += fees(hi, ho, t.qty)
            if abs(hi - float(m[8])) > .011 or abs(ho - float(m[9])) > .011 or (float(m[6]) > t.strike) != (t.instrument_type == "CE"):
                bad.append(("hedge", t))
        kind = ("CE" if up else "PE") if not sell else ("PE" if up else "CE")
        ok = (t.instrument_type == kind and t.direction == ("SELL" if sell else "BUY") and abs(before[3] - spot_in) < .011
              and abs(t.points - (spot_out - spot_in) * (1 if up else -1)) < .021 and abs(t.points - float(m[5])) < .001
              and abs(t.entry_price - en) < .011 and abs(t.exit_price - ex) < .011
              and abs(t.pnl - gross) < .02 and abs(t.charges - ch) < .021 and abs(t.net_pnl - (gross - ch)) < .03
              and (t.sl < spot_in) == up and (t.tp is None or (t.tp > spot_in) == up)
              and not (t.exit_reason == "SL" and abs(spot_out - t.sl) > .011) and not (t.exit_reason == "TP" and abs(spot_out - t.tp) > .011))
        if not ok:
            bad.append((t, px_in, px_out, gross, ch))
    return bad


print("── prices and rupees ──")
b = run()
check("TC-FIB-0017", f"buying at ATM: all {len(b['trades'])} trades match the price table, the charges and the points", len(b["trades"]) > 20 and not recheck(b), recheck(b)[:1])
atm = [t for t in b["trades"] if abs(t.strike - t.entry_spot) > 25.01]
itm = run(strike_offset=-4)
check("TC-FIB-0018", "strikes: ATM is the nearest 50; minus 4 is 200 points in the money on either side",
      not atm and not recheck(itm) and all((t.entry_spot - t.strike) * (1 if t.instrument_type == "CE" else -1) > 170 for t in itm["trades"]), atm[:1])
s = run(leg_action="SELL")
check("TC-FIB-0019", f"selling the other side with a hedge 4 strikes further out: all {len(s['trades'])} trades match, both options and both charges",
      len(s["trades"]) == len(b["trades"]) and not recheck(s) and all(abs(float(POINTS.match(t.condition)[6]) - t.strike) == 200 for t in s["trades"]), recheck(s)[:1])
p = run(leg_action="SELL", strike_by="premium", premium_target=60, hedge_mode="premium", hedge_max_premium=30)
near = [abs(t.entry_price + .5 - 60) for t in p["trades"]]
check("TC-FIB-0020", "strike by premium takes the price nearest to the amount, and the hedge costs no more than its limit",
      p["trades"] and not recheck(p) and max(near) < 26 and all(float(POINTS.match(t.condition)[8]) <= 30.5 for t in p["trades"]), (near, recheck(p)[:1]))
n = run(leg_action="SELL", hedge_mode="none")
check("TC-FIB-0021", "selling without a hedge: one option per trade", not recheck(n) and all("hedge" not in t.condition for t in n["trades"]))
z = run(slippage_rs=0)
check("TC-FIB-0022", "slippage: ₹0.50 costs ₹1 a unit on every bought trade, nothing else changes",
      all(abs(a.pnl - c.pnl - 65) < .02 and a.exit_ts == c.exit_ts for a, c in zip(z["trades"], b["trades"])) and not recheck(z))
w = run(exit_fill="worst")
check("TC-FIB-0023", "worst price: a touched level is filled at the low of that minute, the square-off is not",
      all(c.exit_reason == "EOD" or abs(a.exit_price - max(.05, bar(a.tradingsymbol, a.exit_ts)[2] - .5)) < .011 for a, c in zip(w["trades"], b["trades"])) and w["summary"]["net_pnl"] < b["summary"]["net_pnl"])
q = run(stop_trigger="close")
late = [t for t in q["trades"] if t.exit_reason == "SL"]
check("TC-FIB-0024", "a stop on the 1-minute close sells at the next minute's open",
      late and all(abs(t.exit_price - max(.05, bar(t.tradingsymbol, t.exit_ts)[0] - .5)) < .011 and abs(bar("NIFTY", t.exit_ts - 60)[3] - t.exit_spot) < .011 for t in late))
o = run(prem_sl_pct=10, prem_tp_pct=15)
hit = {r: [t for t in o["trades"] if t.exit_reason == r] for r in ("PSL", "PTP")}
check("TC-FIB-0025", "the option's own stop and target are filled at their level, or at the open when the minute opened past it",
      hit["PSL"] and hit["PTP"] and all(t.exit_price <= t.entry_price * .9 - .5 + .011 for t in hit["PSL"]) and all(t.exit_price >= t.entry_price * 1.15 - .5 - .011 for t in hit["PTP"]), hit)

print("── gaps in the prices ──")


class B:
    def __init__(self, o, h, l, c):
        self.open, self.high, self.low, self.close = o, h, l, c


cfg = merge_cfg({"slippage_rs": 0})[0]
x = ([24000.0] * 375, [24000.0] * 375, [24000.0] * 375, [24000.0] * 200 + [24300.0] * 175)
leg = lambda sold, k=24000: Leg({"tradingsymbol": "X", "instrument_type": "CE", "strike": k}, {60: B(80, 82, 79, 80), 61: B(80, 81, 78, 79)}, 60, sold, cfg)   # noqa: E731
a, c2, a3 = leg(False), leg(True), leg(False)
for g, mm in ((a, 250), (c2, 250), (a3, 64)):
    g.close(Exit("SL", mm, 24300.0 if mm == 250 else 24000.0, "touch"), x, 360)
check("TC-FIB-0026", "no price at the exit: bought = intrinsic value alone (300), sold = intrinsic plus the last time value (379), both marked; a price up to 5 minutes old is used as it is",
      (a.exit, a.estimated, c2.exit, c2.estimated, a3.exit, a3.estimated) == (300.0, True, 379.0, True, 79.0, False), (a.exit, c2.exit, a3.exit))
C2 = str(TMP / "gap.db")
shutil.copy(DB, C2)
g = sqlite3.connect(C2)
first = b["trades"][0]
g.execute("DELETE FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?", (first.tradingsymbol, first.entry_ts))
last = t0(date.fromisoformat(str((datetime(1970, 1, 1) + timedelta(seconds=b["trades"][-1].entry_ts + 19800)).date())))
g.execute("DELETE FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE') AND ts>=?", (last,))
g.commit()
r = run(C2)
dg = r["summary"]["diag_fib"]
check("TC-FIB-0027", "a strike without a price gives way to the next one; a day without options is not traded and counted",
      abs(r["trades"][0].strike - first.strike) == 50 and dg["strike_moved"] >= 1 and dg["days_uncovered"] == 1 and dg["skip_no_option"] >= 1 and r["trades"][-1].entry_ts < last, dg)

print("── days, size, refusals ──")
often = dict(entry_cross="state", trigger_minutes=1, a=0, b=12)            # enough entries to have some on every expiry day
day_of = lambda t: str((datetime(1970, 1, 1) + timedelta(seconds=t.entry_ts + 19800)).date())   # noqa: E731
exp_days = {str(d) for d in DAYS[:13] if expected_expiry_for_day(d) == d}
eve = {str(DAYS[i - 1]) for i in range(1, 13) if str(DAYS[i]) in exp_days}
every, noexp, sized = run(**often), run(skip_expiry_day=True, **often), run(dte_lot_mult="0:2, 1:0", **often)
on = lambda q: {day_of(t) for t in q["trades"]}                       # noqa: E731
lots = {k: {t.qty for t in sized["trades"] if (day_of(t) in exp_days) == k} for k in (True, False)}
check("TC-FIB-0028", "expiry days can be left out; lots by days to expiry: double on the expiry day, none the day before",
      on(every) & exp_days and on(every) & eve and not on(noexp) & exp_days and on(noexp) == on(every) - exp_days
      and lots == {True: {130}, False: {65}} and on(sized) == on(every) - eve, (exp_days, eve, sorted(on(every)), lots))
cp = run(lots=1, lot_comp_mode="equity", lot_comp_capital_per_lot=3000)
check("TC-FIB-0029", "lot compounding sizes this strategy too", len({t.qty for t in cp["trades"]}) > 1 and all(t.qty % 65 == 0 for t in cp["trades"]), {t.qty for t in cp["trades"]})
bad = run_fib_backtest(db_path=DB, strategy_id="FIB_V1", underlying="NIFTY", date_from=DAYS[0], date_to=DAYS[1], config_override={"stop_level": .7})
bn = run_fib_backtest(db_path=DB, strategy_id="FIB_V1", underlying="BANKNIFTY", date_from=DAYS[0], date_to=DAYS[1])
check("TC-FIB-0030", "a refused setting and Bank Nifty end with a reason and no run", bad["aborted"] and "below the entry level" in bad["reason"] and bad["run_id"] is None and "NIFTY only" in bn["reason"], bad)
s1 = b["summary"]
nets, eq, peak, dd = [t.net_pnl for t in b["trades"]], 0, 0, 0
for v in nets:
    eq += v
    peak = max(peak, eq)
    dd = max(dd, peak - eq)
h1, h2 = run(b=7), run(a=8)
md = merge_diag([h1["summary"]["diag_fib"], h2["summary"]["diag_fib"]])
check("TC-FIB-0031", "the summary adds up, and the counters of two halves add up to those of the whole run",
      s1["total_trades"] == len(nets) and abs(s1["net_pnl"] - sum(nets)) < .02 and abs(s1["max_drawdown"] - dd) < .02
      and {k: v for k, v in md.items() if isinstance(v, (int, float))} == {k: v for k, v in s1["diag_fib"].items() if isinstance(v, (int, float))}, (md, s1["diag_fib"]))

print("── the rest of the app ──")
from app.backtest import queue_worker as Q                            # noqa: E402
from app.backtest.repo import backtest_repo as R                      # noqa: E402
tok = Q.DB_OVERRIDE.set(DB)
try:
    qr = Q._dispatch_run_impl(strategy_id="FIB_V1", underlying="NIFTY", df=DAYS[0], dt=DAYS[-1], config={"lot_size": 65, "trigger_minutes": 5}, progress_cb=None, cancel_cb=None)
finally:
    Q.DB_OVERRIDE.reset(tok)
same = [(t.entry_ts, t.net_pnl) for t in qr["trades"]] == [(t.entry_ts, t.net_pnl) for t in b["trades"]]
R.ensure_schema() if hasattr(R, "ensure_schema") else None
qr["meta"] = {"strategy_id": "FIB_V1", "underlying": "NIFTY", "date_from": str(DAYS[0]), "date_to": str(DAYS[-1])}
rid = R.persist_run(qr)
back = R.get_run(rid)
tr = back["trades"]
check("TC-FIB-0032", "the queue gives the same trades, and a stored run comes back with its points and Nifty levels",
      same and len(tr) == len(nets) and sorted(t["condition"] for t in tr) == sorted(t.condition for t in b["trades"]) and {t["direction"] for t in tr} == {"BUY"}
      and sorted(t["sl"] for t in tr) == sorted(t.sl for t in b["trades"]))

from app.backtest.replay import overlays as OV                        # noqa: E402


class Ctx:
    def __init__(self, t, conf):
        self.cfg, self.days, self.run_from, self.t = conf, [date.fromisoformat(day_of(t))], DAYS[0], t
        self.corpus = self

    def primary(self):
        return {"entry_ts": self.t.entry_ts, "instrument_type": self.t.instrument_type, "sl": self.t.sl}

    def spot_1m(self, d):
        return [dict(zip(("ts", "open", "high", "low", "close"), v)) for v in
                C.execute("SELECT ts,open,high,low,close FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts", (t0(d), t0(d) + 86400))]


# ── FIB_RULES_20261225 ── several rules in one run
R4, R7 = dict(entry_level=.618, stop_level=.5, target_from=.382), dict(entry_level=1, stop_level=.764, target_from=None)
SOLD = dict(leg_action="SELL", strike_offset=1, hedge_strikes=3, lots=2, eod_square_off="14:30", entry_until="14:00")
alone = [run(**R4), run(**R7), run(**{**R4, **SOLD})]
trio = run(**R4, extra_rules=[R7, SOLD])
key = lambda t: (t.entry_ts, t.exit_ts, t.tradingsymbol, t.direction, t.qty, t.sl, t.tp, t.net_pnl, t.points)   # noqa: E731
got = {q: sorted(key(t) for t in trio["trades"] if t.condition.startswith(q + " · ")) for q in "ABC"}
check("TC-FIB-0055", f"rules 4 and 7 and a sold one in one run ({len(trio['trades'])} trades): each rule's trades, rupees, lots and square-off are those of its own run, and the run is their sum",
      all(got[q] == sorted(map(key, r["trades"])) and got[q] for q, r in zip("ABC", alone)) and abs(trio["summary"]["net_pnl"] - sum(r["summary"]["net_pnl"] for r in alone)) < .05
      and [t.entry_ts for t in trio["trades"]] == sorted(t.entry_ts for t in trio["trades"]) and {t.qty for t in trio["trades"] if t.condition[0] == "C"} == {130}, {q: len(v) for q, v in got.items()})
single = run(**R4, extra_rules=[R7], rules_mode="one")
span = [(t.entry_ts, t.exit_ts) for t in single["trades"]]
halves = [run(**R4, extra_rules=[R7], b=7), run(**R4, extra_rules=[R7], a=8)]
no = run_fib_backtest(db_path=DB, strategy_id="FIB_V1", underlying="NIFTY", date_from=DAYS[0], date_to=DAYS[1], config_override={**R4, "extra_rules": [dict(stop_level=.9)]})
check("TC-FIB-0056", "one trade at a time: no two overlap and both rules get trades; a rule that cannot run ends with its letter and reason; two halves add up",
      all(b0 >= a1 for (_, a1), (b0, _) in zip(span, span[1:])) and {t.condition[0] for t in single["trades"]} == {"A", "B"} and len(span) < len(got["A"]) + len(got["B"])
      and no["aborted"] and no["reason"].startswith("Rule B: Stop level") and sum(len(r["trades"]) for r in halves) == len(got["A"]) + len(got["B"]), (len(span), no.get("reason")))
trio["meta"] = qr["meta"]
kept = R.get_run(R.persist_run(trio))
conf = kept.get("config") or kept["run"]["config"]
conf = json.loads(conf) if isinstance(conf, str) else conf
from app.backtest.fib.backtest_fib_runner import rule_cfgs           # noqa: E402
lv = []
for t in trio["trades"]:
    ctx = Ctx(t, conf)
    ctx.primary = lambda t=t: {"entry_ts": t.entry_ts, "instrument_type": t.instrument_type, "sl": t.sl, "condition": t.condition}
    o, c1 = OV.REGISTRY["FIB_V1"](ctx), rule_cfgs(merge_cfg(conf)[0])["ABC".index(t.condition[0])]
    lv.append(any(abs(v.get("value", 0) - t.sl) < .02 for v in o["spot_overlays"]) and o["config_brief"].startswith(f"rule {t.condition[0]} · ") and f"past {c1['entry_level']:g} " in o["config_brief"])
check("TC-FIB-0057", f"a stored run keeps its rules, and the chart of each trade draws the levels of the rule that took it ({len(lv)} trades)",
      conf["extra_rules"] == trio["config"]["extra_rules"] and len(conf["extra_rules"]) == 2 and all(lv), lv.count(False))

from app.backtest.replay import replay_core as RC                    # noqa: E402
mate = {}
for t in kept["trades"]:
    mate.setdefault((t["entry_ts"], t["tradingsymbol"][:11]), []).append(t)
two = next(v for v in mate.values() if {q["condition"][0] for q in v} >= {"A", "B"})     # two rules, one minute
stand_in = {**kept, "config": conf, "strategy_id": "FIB_V1", "underlying": "NIFTY", "date_from": str(DAYS[0]), "date_to": str(DAYS[-1])}
groups = RC.build_groups(kept["trades"])
alone1 = [next(g for g in groups if any(q["id"] == t["id"] for q in g)) for t in two]
check("TC-FIB-0065", "two rules that enter in the same minute are two trades in the chart window, each opened by its own play button",
      len(groups) == len(kept["trades"]) and all(len(g) == 1 and g[0]["id"] == t["id"] for g, t in zip(alone1, two)), (len(groups), len(kept["trades"])))

ok = []
for rr in (b, run(range_mode="rolling")):
    for t in rr["trades"]:
        o = OV.REGISTRY["FIB_V1"](Ctx(t, rr["config"]))
        ok.append(not o["notes"] and o["sl_basis"] == "spot" and any(abs(v.get("value", 0) - t.sl) < .02 for v in o["spot_overlays"]) and o["spot_overlays"][0]["type"] == "box")
check("TC-FIB-0033", f"the trade chart draws the range and the levels; the stop of every trade lies on one of them ({len(ok)} trades)", all(ok) and len(ok) > 40, ok.count(False))

js = (REPO / "frontend/src/pages/backtest/fibConfig.js").read_text(encoding="utf-8")
node = shutil.which("node") or next((n for n in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(n)), None)
if node:
    (TMP / "f.mjs").write_text(js + "\nconsole.log(JSON.stringify(fibConfigOf(FIB_DEFAULTS)));\n", encoding="utf-8")
    form = json.loads(subprocess.run([node, str(TMP / "f.mjs")], capture_output=True, text=True, check=True).stdout)
    mine = {**DEFAULTS, "dte_lot_mult": ""}
    check("TC-FIB-0034", "the form's first values are the runner's defaults, field by field", form == mine, {k: (form.get(k), mine.get(k)) for k in {*form, *mine} if form.get(k) != mine.get(k)})
else:
    print("  skip TC-FIB-0034 (node is not installed)")

from app.config.strategy_display import STRATEGY_DISPLAY              # noqa: E402
text = lambda p: (REPO / p).read_text(encoding="utf-8")               # noqa: E731
lists = {"names": STRATEGY_DISPLAY.get("FIB_V1") == ("FIB V1", "Firebird"), "page names": 'code: "Firebird"' in text("frontend/src/strategies/displayNames.js"),
         "monitor": '"FIB_V1": "Firebird"' in text("monitor_server/strategies.py"),
         "routes": text("backend/app/api/backtest_routes.py").count('"FIB_V1"') == 2, "picker": 'id: "FIB_V1"' in text("frontend/src/pages/Backtest.jsx"),
         "not live": "FIB_V1" not in text("backend/app/config/strategy_loader.py") and "FIB_V1" not in text("frontend/src/pages/Settings.jsx")}
check("TC-FIB-0035", "every list that names a strategy has it, and Paper / Live does not", all(lists.values()), lists)

C.close()
g.close()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
