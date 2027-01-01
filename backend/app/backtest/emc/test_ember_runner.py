#!/usr/bin/env python3
# backend/app/backtest/emc/test_ember_runner.py — ── EMBER_F_20270101 ── TC-EMF-0080…0127
#
# EMC_V1 "Ember", Edition F, with option prices, on two made-up markets of 40 sessions (fixture_snx.py). The same trades are worked
# out a second time by fixture_ember.py, which was written from the words of the rules, reads the same files with plain SQL and shares
# no code with the app. Then every price and rupee of every trade again from the price table, the settings, the kept option chains, a
# day that was changed after a minute, days without candles, the queue, a stored run, and the runs of the older rules.
# Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/emc/test_ember_runner.py
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

TMP = Path(tempfile.mkdtemp(prefix="emf_run_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))
warnings.simplefilter("ignore")

import numpy as np                                                       # noqa: E402

from app.backtest.charges.charges_model import charges_for_long_trade     # noqa: E402
from app.backtest.emc import backtest_emc_runner as OLD                  # noqa: E402
from app.backtest.emc import ember_data as ED                            # noqa: E402
from app.backtest.emc import ember_runner as RUN                         # noqa: E402
from app.backtest.emc import ember_sim as SIM                            # noqa: E402
from app.backtest.emc import fixture_ember as FE                         # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402
from app.engine.emc import ember_core as core                            # noqa: E402
from app.engine.emc import ember_lines as EL                             # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    note = "" if ok else str(note)[:700]
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {note}" if note else ""))
    if not ok:
        FAILS.append(tc)


DAYS = [d for d in FX.sessions() if d != FX.SHORT]
SD.RECORDER_FROM = FX.REC_FROM
ED.FIRST_DAY = {"N": DAYS[0], "S": DAYS[0]}
A = FX.market(TMP / "a", seed=14)                                        # Sensex's week ends on Fridays, NIFTY's on Thursdays
FX.SENSEX_WEEKDAY = 3
B = FX.market(TMP / "b", seed=3)                                         # both on Thursdays
FX.SENSEX_WEEKDAY = 4


def on(M, weekday=4):
    SD.NIFTY_EARLY_DAYS, FX.SENSEX_WEEKDAY = M["early"], weekday


def raw_run(db, a=0, b=-1, cb=None, stop=None, **o):
    return OLD.run_emc_backtest(db_path=str(db), strategy_id="EMC_V1", underlying="NIFTY", date_from=a if isinstance(a, date) else DAYS[a], date_to=b if isinstance(b, date) else DAYS[b],
                                config_override=o, progress_cb=cb, cancel_cb=stop)


def run(M=A, a=0, b=-1, **o):
    r = raw_run(M["db"], a, b, **o)
    assert not r.get("aborted"), r.get("reason")
    return r


def at(ts):
    z = datetime.fromtimestamp(ts, FX.IST)
    return z.date(), z.hour * 60 + z.minute - 555


KEY = lambda t: (t.leg, t.underlying, t.entry_ts, t.exit_ts, t.tradingsymbol, t.exit_reason, t.qty, t.net_pnl)       # noqa: E731
SIG = lambda t: core.mm(re.search(r"signal (\d\d:\d\d)", t.condition).group(1))                                       # noqa: E731
diag = lambda r: r["summary"]["diag_ember"]                              # noqa: E731


def apart(S, T):
    """What is not the same in the second program (S) and in the app (T)."""
    out, mine = [], {(at(t.entry_ts)[0], SIG(t), t.leg): t for t in T}
    for d, ix, p, s, m, K, m_in, m_out, buy, sale, why, qty, net in S:
        t = mine.pop((d, m, p), None)
        if t is None:
            out.append(("only the second program", str(d), p, m))
            continue
        slip = FE.SLIP[ix]
        if not (t.underlying == FE.UND[ix] and t.instrument_type == ("CE", "PE")[s] and t.strike == K and at(t.entry_ts)[1] == m_in and at(t.exit_ts)[1] == m_out and t.qty == qty
                and abs(t.entry_price - buy - slip) < .011 and abs(t.exit_price - max(sale - slip, .05)) < .011 and t.exit_reason == why.rstrip("*") and t.ambiguous_fill == why.endswith("*")
                and abs(t.net_pnl - net) < .02):
            out.append(((str(d), p, m), (t.tradingsymbol, at(t.entry_ts)[1], at(t.exit_ts)[1], t.entry_price, t.exit_price, t.exit_reason, t.net_pnl), (K, m_in, m_out, buy, sale, why, net)))
    return out + [("only the app", *map(str, k)) for k in mine]


print("── the second program and the app's, trade by trade ──")
on(A)
MA = FE.Market(TMP / "a", A["early"])
base = run()
T, dg = base["trades"], diag(base)
SA = FE.study(MA)
check("TC-EMF-0080", f"the {len(SA)} trades of the second program are the app's, one by one: signal, side, strike, both minutes, both prices, reason, units, net; all five ways in are there",
      len(T) == len(SA) >= 20 and not apart(SA, T) and {t.leg for t in T} == set(core.PARTS) and {t.underlying for t in T} == {"NIFTY", "SENSEX"} and {t.instrument_type for t in T} == {"CE", "PE"}
      and {t.exit_reason for t in T} >= {"SL", "XOVER", "READING", "TIME", "EOD"}, (len(T), len(SA), apart(SA, T)[:3]))
r2 = run(sensex_expiry_on=False, lots=3, lot_size_n=75)
S2 = FE.study(MA, sensex=False, lots=3, lot_n=75)
r3 = run(lot_size_s=25, lot_size_n=65)
S3 = FE.study(MA, lot_s=25)
r4 = [run(**{f"{q}_on": q == p for q in core.PARTS}) for p in core.PARTS]
S4 = [FE.study(MA, parts=(p,)) for p in core.PARTS]
check("TC-EMF-0081", "the same with the switch off, with other lots and lot sizes (they move the price limit), with 25 units a Sensex lot, and with each way in alone",
      not apart(S2, r2["trades"]) and not apart(S3, r3["trades"]) and not any(apart(s, r["trades"]) for s, r in zip(S4, r4)) and len(r2["trades"]) >= 12
      and [t.strike for t in r3["trades"]] != [t.strike for t in T] and all(r["trades"] and {t.leg for t in r["trades"]} == {p} for p, r in zip(core.PARTS, r4)),
      (apart(S2, r2["trades"])[:2], apart(S3, r3["trades"])[:2], [len(r["trades"]) for r in r4]))
on(B, 3)
MB = FE.Market(TMP / "b", B["early"])
b1, b2 = run(B), run(B, sensex_expiry_on=False)
SB = FE.study(MB)
check("TC-EMF-0082", "when both weekly contracts end on the same day that day is NIFTY's: with the switch on and off the same trades",
      len(SB) >= 12 and not apart(SB, b1["trades"]) and [KEY(t) for t in b1["trades"]] == [KEY(t) for t in b2["trades"]] and diag(b1)["days_sensex"] == 0, (len(SB), apart(SB, b1["trades"])[:3]))

print("── every trade again from the price table ──")
on(A)
con = {f: sqlite3.connect(f"file:{TMP / 'a' / p}?mode=ro", uri=True) for f, p in (("NIFTY", "backtest.db"), ("SENSEX", "corpus/SENSEX.db"), ("REC", "recorder/NIFTY.db"))}


def bar(t, ts):
    for f in (t.underlying, "REC") if t.underlying == "NIFTY" else (t.underlying,):
        r = con[f].execute("SELECT open, high, low, close, volume, tradingsymbol FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND strike=? AND instrument_type=? AND ts=?",
                           (t.underlying, t.expiry, t.strike, t.instrument_type, ts)).fetchone()
        if r:
            return r


wrong = []
for t in T:
    slip, b_, x_ = {"NIFTY": .25, "SENSEX": 2.0}[t.underlying], bar(t, t.entry_ts), bar(t, t.exit_ts)
    ok = b_[4] > 0 and abs(t.entry_price - b_[0] - slip) < .011 and 1 <= at(t.entry_ts)[1] - SIG(t) <= 6 and abs(t.sl - .7 * b_[0]) < .011 and b_[5] == t.tradingsymbol
    ok &= (t.tp is None) == (t.leg not in ("turn", "morning")) and (t.tp is None or abs(t.tp - 2 * b_[0]) < .011)
    if t.ambiguous_fill:
        ok &= (x_ is None or not x_[4]) and t.ambiguous and "exit price worked out" in t.condition
    else:
        sold = min(t.sl, x_[0]) if t.exit_reason == "SL" and t.exit_ts > t.entry_ts else t.sl if t.exit_reason == "SL" else max(t.tp, x_[0]) if t.exit_reason == "TP" else x_[0]
        ok &= abs(t.exit_price - max(sold - slip, .05)) < .016 and x_[4] > 0
    turn = (t.entry_price + t.exit_price) * t.qty
    ex = (.0003553 if t.underlying == "NIFTY" else .000325) * turn + 1e-6 * turn
    ok &= abs(t.charges - ((40 + ex) * 1.18 + .0015 * t.exit_price * t.qty + .00003 * t.entry_price * t.qty)) < .06 and abs(t.net_pnl - ((t.exit_price - t.entry_price) * t.qty - t.charges)) < 13
    ok &= t.qty == 10 * {"NIFTY": 65, "SENSEX": 20}[t.underlying] and t.lots == 10 and t.direction == "BUY" and t.hold_min == (t.exit_ts - t.entry_ts) // 60
    if not ok:
        wrong.append((t.tradingsymbol, t.entry_ts, t.entry_price, t.sl, t.tp, t.exit_price, t.exit_reason, b_, x_))
check("TC-EMF-0083", "every trade once more from the stored candles: bought at the open 1 to 6 minutes after the signal, stop 30 % under it, target only for turn and morning put, slippage on both sides, NSE's and BSE's charges", not wrong, wrong[:2])
order = [(t.entry_ts, t.exit_ts) for t in T]
bad_days = []
for d in {at(t.entry_ts)[0] for t in T}:
    q = [t for t in T if at(t.entry_ts)[0] == d]
    lost = [i for i, t in enumerate(q) if t.net_pnl < 0]
    if len({t.underlying for t in q}) != 1 or (len(lost) >= 2 and lost[1] != len(q) - 1) or (q[0].underlying == "SENSEX") != (d.weekday() == 4 and FX.expiry("S", d) == d.isoformat() and FX.expiry("N", d) != d.isoformat()):
        bad_days.append(d)
check("TC-EMF-0084", "one position at a time, one index a day, Sensex only on its own expiry day, nothing after the second losing trade; a new signal only from the minute after a sale",
      all(b_[0] > a_[1] for a_, b_ in zip(order, order[1:])) and not bad_days and any(sum(at(t.entry_ts)[0] == d and t.net_pnl < 0 for t in T) == 2 for d in DAYS), bad_days)
s = base["summary"]
eq = peak = dd = 0.0
for t in sorted(T, key=lambda q: (q.exit_ts, q.entry_ts)):
    eq += t.net_pnl
    peak = max(peak, eq)
    dd = max(dd, peak - eq)
check("TC-EMF-0085", "the summary adds up: trades, wins, losses, net, charges, the deepest fall in the order of sale; so do the counters by way in, index and sessions left",
      s["total_trades"] == len(T) and abs(s["net_pnl"] - eq) < .05 and abs(s["max_drawdown"] - dd) < .05 and s["wins"] == sum(t.net_pnl > 0 for t in T) and abs(s["total_charges"] - sum(t.charges for t in T)) < .05
      and all(sum(dg.get(f"trades_{k}", 0) for k in g) == len(T) and abs(sum(dg.get(f"net_{k}", 0) for k in g) - eq) < .1 for g in (core.PARTS, ("nifty", "sensex"), [f"dte_{i}" for i in range(6)]))
      and dg["edition"] == "F" and dg["days_total"] == len(DAYS) == dg["days_nifty"] + dg["days_sensex"] and dg["days_sensex"] == 8 and dg["exit_estimates"] == sum(t.ambiguous_fill for t in T), dg)

spot = {}
for f, name in (("NIFTY", "NIFTY"), ("REC", "NIFTY"), ("SENSEX", "SENSEX")):
    for ts, o in con[f].execute("SELECT ts, open FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' AND expiry=''", (name,)):
        spot.setdefault((name, ts + 60 * (f == "NIFTY" and at(ts)[0].isoformat() in A["early"])), o)      # two days of the made-up download stand a minute early
gone_ = [t.condition for t in T if (t.underlying, t.entry_ts) in spot and (t.underlying, t.exit_ts) in spot and (abs(t.entry_spot - spot[(t.underlying, t.entry_ts)]) > .011 or abs(t.exit_spot - spot[(t.underlying, t.exit_ts)]) > .011)]
check("TC-EMF-0116", "the index shown for a trade is the one at the opening of the minute it was bought and sold in", not gone_ and sum((t.underlying, t.entry_ts) in spot for t in T) >= 20, gone_[:3])

print("── settings ──")
lot = RUN.lot_of(RUN.merge_cfg(None)[0])
own = RUN.lot_of(RUN.merge_cfg({"lot_size_n": 75, "lot_size_s": "25"})[0])
check("TC-EMF-0086", "a lot is the contract's own: 65 NIFTY, 20 Sensex, 25 Sensex from the expiry of 7 Jan 2027 on; or what the form says for the whole run",
      (lot("N", "2027-01-05"), lot("S", "2026-12-31"), lot("S", "2027-01-07"), own("N", "2024-01-04"), own("S", "2024-01-05")) == (65, 20, 25, 75, 25)
      and {(t.underlying, t.qty) for t in r3["trades"]} == {("NIFTY", 650), ("SENSEX", 250)} and diag(r3)["lot_size_s"] == 25)
two, none = run(dte_lot_mult={"0": 2, "1": 0}), run(dte_lot_mult="0:0,1:0,2:0,3:0,4:0,5:0")
want = {(t.entry_ts, t.tradingsymbol, t.qty * (2 if t.dte == 0 else 1)) for t in T if t.dte != 1}
check("TC-EMF-0087", "DTE x lots: twice the lots on expiry days, nothing with one session left, the other days as they were; the map may come as text",
      {(t.entry_ts, t.tradingsymbol, t.qty) for t in two["trades"]} == want and any(t.dte == 1 for t in T) and any(t.dte == 0 for t in T) and none["trades"] == [] and diag(none)["days_skipped_dte"] == len(DAYS)
      and two["config"]["dte_lot_mult"] == {"0": 2, "1": 0} and {t.lots for t in two["trades"]} == {10, 20} and not apart(FE.study(MA, times={0: 2, 1: 0}), two["trades"]), (len(two["trades"]), len(want), diag(two)))
check("TC-EMF-0088", "sessions left of a trade are those up to the contract that was bought, 0 on its last day",
      all(t.dte == sum(at(t.entry_ts)[0] < d <= date.fromisoformat(t.expiry) for d in DAYS) + sum(DAYS[-1] < x <= date.fromisoformat(t.expiry) and x.weekday() < 5 for x in (DAYS[-1] + timedelta(days=i) for i in range(1, 9))) for t in T)
      and all(t.dte <= 2 for t in T if t.instrument_type == "PE") and all(t.dte == 0 for t in T if t.leg == "morning"))
dec = [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)]
left = RUN.left_of({"N": dec, "S": dec})
check("TC-EMF-0089", "sessions left up to a day beyond the stored ones follow the exchange's calendar (25 Dec 2026 is a holiday), and the last stored session counts once",
      (left("N", dec[0], "2026-12-24"), left("N", dec[3], "2026-12-24"), left("N", dec[0], "2026-12-22"), left("N", dec[3], "2026-12-29"), left("S", dec[2], "2026-12-31")) == (3, 0, 1, 2, 5),
      (left("N", dec[0], "2026-12-24"), left("N", dec[3], "2026-12-24"), left("N", dec[0], "2026-12-22"), left("N", dec[3], "2026-12-29"), left("S", dec[2], "2026-12-31")))
old_, new_ = [date(2024, 7, 15), date(2024, 7, 16), date(2024, 7, 18), date(2024, 7, 19)], [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 24), date(2026, 12, 28)]
without = lambda ds, *off: [d for d in ds if d.day not in off]      # noqa: E731
got_ = (RUN.left_of({"N": old_, "S": old_})("N", old_[0], "2024-07-18"),                             # 17 Jul 2024, a holiday the calendar does not know
        RUN.left_of({"N": without(old_, 18), "S": old_})("N", old_[1], "2024-07-18"),                # NIFTY's expiry day is not stored for NIFTY, but Sensex has it
        RUN.left_of({"N": old_, "S": without(old_, 18, 19)})("S", old_[1], "2024-07-19"),
        RUN.left_of({"N": new_, "S": new_})("N", new_[1], "2026-12-24"),                             # 23 Dec 2026 stored for neither: the calendar knows it was a trading day
        RUN.left_of({"N": new_, "S": new_})("S", new_[2], "2026-12-29"))                             # 25 Dec 2026 is a holiday
check("TC-EMF-0115", "a session that is missing in one index's store, or from 2026 on in both, still counts when the sessions left are counted; a weekday before 2026 that neither has does not",
      got_ == (2, 1, 2, 2, 2), got_)
refused = {
    "ways": ({f"{p}_on": "off" for p in core.PARTS}, "Turn on at least one of the five ways in"),
    "lots": ({"lots": 0}, "Lots must be 1 or more"), "half": ({"lots": 1.5}, "lots must be a whole number (got 1.5)"), "deep": ({"itm_steps": 11}, "At most 10 strikes in the money"),
    "stop": ({"stop_pct": 100}, "The stop must be above 0% and under 100%"), "cap": ({"cap_pct": 0}, "The price limits must be above 0"), "losing": ({"max_losing": 0}, "Losing trades a day must be 1 or more"),
    "late": ({"last_signal": "14:55"}, "The last signal must be more than 6 minutes before the sale (15:01)"), "time": ({"out": "15.01"}, "out must be a time from 09:15 to 15:29 like 13:00 (got '15.01')"),
    "number": ({"slippage_n": "x"}, "slippage_n must be a number (got 'x')"), "empty": ({"lots": ""}, "lots is empty"), "negative": ({"slippage_s": -1}, "slippage_s cannot be negative"),
    "dte": ({"dte_lot_mult": "0:2, 0:3"}, "DTE x lots must be like"), "dte2": ({"dte_lot_mult": "expiry"}, "DTE x lots must be like"),
    "dte3": ({"dte_lot_mult": "0:-1"}, "DTE x lots must be like"), "dte4": ({"dte_lot_mult": {"0": "nan"}}, "DTE x lots must be like"), "dte5": ({"dte_lot_mult": "0:inf"}, "DTE x lots must be like"),
    "grow": ({"lot_comp_mode": "equity", "lot_comp_capital_per_lot": 200000}, "Ember's Edition F takes no lot compounding"), "switch": ({"sensex_expiry_on": "perhaps"}, "sensex_expiry_on must be on or off (got 'perhaps')"),
    "edition": ({"edition": "E"}, "Edition F of Ember's rules is the one this app runs (got 'E')"),
}
said = {k: RUN.merge_cfg(o)[1] for k, (o, _) in refused.items()}
ab = raw_run(A["db"], lots=0, edition="F")
check("TC-EMF-0090", "settings that cannot be read or contradict each other stop the run in words, never a silent default; the defaults pass",
      all(said[k].startswith(w) for k, (_, w) in refused.items()) and RUN.merge_cfg(None)[1] == "" and ab["aborted"] and ab["reason"] == "Lots must be 1 or more" and ab["trades"] == [] and ab["summary"]["total_trades"] == 0,
      {k: v for k, v in said.items() if not v.startswith(refused[k][1])})
empty = {k: RUN.merge_cfg({k: v})[1] for k in ("lots", "quiet_in", "stop_pct", "slippage_s") for v in (None, "")}
check("TC-EMF-0128", "a number that is missing is called empty, not taken for 0", set(empty.values()) == {f"{k} is empty" for k in empty} and RUN.merge_cfg({"quiet_in": "x"})[1] == "quiet_in must be a number (got 'x')", empty)
c_ = RUN.merge_cfg({"lots": "7", "trap_on": "off", "last_signal": "9:59", "dte_lot_mult": {"2": "1.5", "0": 0}, "unknown": 1})[0]
check("TC-EMF-0091", "values as a form or a saved run sends them are read: numbers as text, on / off, 9:59, the map; a field nobody knows is left out",
      (c_["lots"], c_["trap_on"], c_["last_signal"], c_["dte_lot_mult"]) == (7, False, "09:59", {"0": 0, "2": 1.5}) and "unknown" not in c_ and base["config"] == RUN.merge_cfg(base["config"])[0] == RUN.DEFAULTS
      and [KEY(t) for t in run(**base["config"])["trades"]] == [KEY(t) for t in T])

print("── nothing reads the future, nothing depends on where a run starts ──")
late = run(a=25)
check("TC-EMF-0092", "a run that starts later has the trades the long run has from that day on", [KEY(t) for t in late["trades"]] == [KEY(t) for t in T if at(t.entry_ts)[0] >= DAYS[25]] and len(late["trades"]) >= 5)


def changed(folder, d, m, up):
    """The market with everything after minute m of day d, and all later days, moved: the index a little (its strikes stay the stored ones), the options a lot."""
    shutil.copytree(TMP / "a", folder)
    lo = FX.t915(d) + 60 * (m + 1)
    for f in ("backtest.db", "corpus/SENSEX.db", "recorder/NIFTY.db"):
        c = sqlite3.connect(folder / f)
        small = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='bt_c1m'").fetchone()[0]
        table, cols, spot = ("bt_c1m", "ohlc", "grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT')") if small else ("backtest_candles_1m", ("open", "high", "low", "close"), "instrument_type='SPOT'")
        for which, k in ((spot, 1 + up / 400), (f"NOT ({spot})", 1 + up / 3)):
            new = lambda x: f"CASE typeof({x}) WHEN 'integer' THEN CAST(ROUND({x}*{k}) AS INTEGER) ELSE ROUND({x}*{k}, 2) END"      # noqa: E731,B023
            c.execute(f"UPDATE {table} SET " + ", ".join(f"{x}={new(x)}" for x in cols) + f", volume=volume*3, oi=oi/2 WHERE ts>=? AND {which}", (lo,))
        c.commit()
        c.close()
    return folder / "backtest.db"


ok, seen_, i_ = True, 0, 0
held = [t for t in T if t.exit_ts - t.entry_ts > 1500]                   # changed in the middle of a trade, and between two
for d, m, up in ((at(held[2].entry_ts)[0], at(held[2].entry_ts)[1] + 11, 1), (DAYS[30], 47, -1), (at(held[-2].entry_ts)[0], at(held[-2].entry_ts)[1] + 20, -1)):
    i_ += 1
    db = changed(TMP / f"c{i_}", d, m, up)
    got = raw_run(db)["trades"]
    known = lambda ts: at(ts) <= (d, m)                                  # noqa: E731,B023
    cut = lambda q: [(t.leg, t.entry_ts, t.tradingsymbol, t.entry_price) + ((t.exit_ts, t.exit_price, t.exit_reason) if known(t.exit_ts) and not (t.exit_ts == t.entry_ts and at(t.entry_ts) == (d, m)) else ())      # noqa: E731,B023
                     for t in q if known(t.entry_ts)]
    ok &= cut(got) == cut(T) and [KEY(t) for t in got] != [KEY(t) for t in T]
    seen_ += len(cut(T))
    shutil.rmtree(TMP / f"c{i_}")
    apart_ = [q for q in zip(cut(got), cut(T)) if q[0] != q[1]]
    if apart_ or len(cut(got)) != len(cut(T)):
        print("      ", d, m, apart_[:2], len(cut(got)), len(cut(T)))
check("TC-EMF-0093", "changing every candle after a minute changes nothing that was bought or sold up to it", ok and seen_ >= 20, seen_)

print("── the kept option chains ──")
lines_db = TMP / "a" / "ember_lines.db"
again = run()
check("TC-EMF-0094", "both option chains of every session are read once and kept beside the stores; the next run reads none", lines_db.exists() and dg["chains_read_now"] == 2 * len(DAYS) and diag(again)["chains_read_now"] == 0
      and [KEY(t) for t in again["trades"]] == [KEY(t) for t in T])
for x in (TMP / "a").glob("ember_lines*"):
    x.unlink()
(TMP / "a" / "ember_lines.db").mkdir()                                   # cannot be a file: worked out for this run only
nofile = run()
(TMP / "a" / "ember_lines.db").rmdir()
check("TC-EMF-0095", "when the file cannot be written the run works the chains out for itself; when it was deleted it is made anew", [KEY(t) for t in nofile["trades"]] == [KEY(t) for t in T] == [KEY(t) for t in run()["trades"]] and lines_db.exists())

print("── days without candles ──")


def hurt(name, *sql):
    """A copy of the market with something taken away: (file, SQL, values)."""
    shutil.copytree(TMP / "a", TMP / name)
    for f, q, v in sql:
        c = sqlite3.connect(TMP / name / f)
        c.execute(q, v)
        c.commit()
        c.close()
    return TMP / name / "backtest.db"


span = lambda d, m=0: (FX.t915(d) + 60 * m, FX.t915(d) + 22500)          # noqa: E731
opts = "grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type IN ('CE','PE'))"
fri = next(at(t.entry_ts)[0] for t in T if t.underlying == "SENSEX")
db = hurt("s", ("corpus/SENSEX.db", f"DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND {opts}", span(fri)))
rs = raw_run(db)
on_fri = [t for t in rs["trades"] if at(t.entry_ts)[0] == fri]
note = " ".join(diag(rs).get("data_notes", []))
check("TC-EMF-0096", "Sensex's expiry day without its option candles is a NIFTY day, as the live engine would have it, and the run says so",
      all(t.underlying == "NIFTY" for t in on_fri) and diag(rs)["days_sensex"] == 7 and "Sensex candles are missing for" in note and "NIFTY was tested instead" in note, note)
rs = raw_run(hurt("part", ("corpus/SENSEX.db", f"DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND {opts}", span(fri, 105))))
note = " ".join(diag(rs).get("data_notes", []))
check("TC-EMF-0121", "Sensex's expiry day of which only the morning is stored is a NIFTY day too, so what the run says about it is true",
      [KEY(t) for t in rs["trades"] if at(t.entry_ts)[0] == fri] == [KEY(t) for t in on_fri] and diag(rs)["days_sensex"] == 7 and "NIFTY was tested instead" in note, (diag(rs)["days_sensex"], note))
end = next(e for e in sorted({t.expiry for t in T if t.underlying == "NIFTY" and t.dte > 0}) if date.fromisoformat(e) < FX.REC_FROM)
gone = date.fromisoformat(end)
rh = raw_run(hurt("hole", ("backtest.db", "DELETE FROM bt_c1m WHERE ts>=? AND ts<?", span(gone))))
early = lambda r: [(*KEY(t), t.dte) for t in r["trades"] if at(t.entry_ts)[0] < gone]      # noqa: E731
check("TC-EMF-0122", "when NIFTY's expiry day is missing in the store, the day before it does not become the expiry day",
      early(rh) == early(base) and any(d == 1 for *_, d in early(base)), (len(early(rh)), len(early(base)), [x for x in early(rh) if x not in early(base)][:2]))
thu = next(at(t.entry_ts)[0] for t in T if t.underlying == "NIFTY" and at(t.entry_ts)[0] < FX.REC_FROM)
db = hurt("n", ("backtest.db", f"DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND {opts}", span(thu)))
rn = raw_run(db)
note = " ".join(diag(rn).get("data_notes", []))
check("TC-EMF-0097", "a NIFTY day without option candles is not tested, the others go on, and the run says so", not [t for t in rn["trades"] if at(t.entry_ts)[0] == thu] and diag(rn)["days_no_options"] == 1 and len(rn["trades"]) >= 15
      and "NIFTY candles are missing for" in note and "was not tested" in note, note)
st = EL.LinesStore(TMP / "n" / "ember_lines.db")
sa = EL.LinesStore(TMP / "a" / "ember_lines.db")
st.put("N", thu, sa.get("N", thu)["lines"], expiry=FX.expiry("N", thu), src=EL.LIVE)
sa.close()
st.close()
rl = raw_run(db)
after = lambda r: [KEY(t) for t in r["trades"] if at(t.entry_ts)[0] > thu]      # noqa: E731
note = " ".join(diag(rl).get("data_notes", []))
check("TC-EMF-0098", "what the running app saw of such a day itself is used as history: the days after it trade as if nothing was missing, and the run says so; the day itself stays untested",
      after(rl) == [KEY(t) for t in T if at(t.entry_ts)[0] > thu] and not [t for t in rl["trades"] if at(t.entry_ts)[0] == thu] and "compared with what the app itself had seen" in note, (len(after(rl)), note))
half_ = SIM.History.get


def seen_only(self, ix, d):                                              # the store says: too few candles of this day are stored, the app saw it itself
    x = half_(self, ix, d)
    if (ix, d) == ("N", thu):
        self.gaps[(ix, d)] = "too few minutes with a reading"
        self.live.add((ix, d))
    return x


SIM.History.get = seen_only
try:
    rh = run()
finally:
    SIM.History.get = half_
check("TC-EMF-0117", "a day of which too few candles are stored is not tested, also when the running app had seen it whole; the others trade as before",
      not [t for t in rh["trades"] if at(t.entry_ts)[0] == thu] and [KEY(t) for t in rh["trades"]] == [KEY(t) for t in T if at(t.entry_ts)[0] != thu] and [t for t in T if at(t.entry_ts)[0] == thu] != []
      and (diag(rh)["days_no_options"], diag(rh)["days_nifty"]) == (1, diag(base)["days_nifty"] - 1), (len(rh["trades"]), diag(rh)["days_no_options"], diag(rh)["days_nifty"]))
ED.FIRST_DAY, keep = {"N": date(2020, 8, 3), "S": date(2023, 8, 1)}, ED.FIRST_DAY      # as in the app: this market begins in the middle of what could be stored
short, enough = (diag(raw_run(A["db"], k)).get("data_notes", []) for k in (5, 30))
ED.FIRST_DAY = keep
check("TC-EMF-0123", "a run that begins soon after the stored history does says that its first trades have too little to be compared with, whatever the year; with 30 sessions before it there is nothing to say",
      len(short) == 2 and all(x.startswith(f"{ix}: only 5 sessions are stored before the first day of this run") for ix, x in zip(("NIFTY", "Sensex"), short)) and enough == [], (short, enough))
own = TMP / "own"
(own / "recorder").mkdir(parents=True)
for f_, to in (("backtest.db", "backtest.db"), ("recorder/NIFTY.db", "recorder/NIFTY.db"), ("corpus/SENSEX.db", "recorder/SENSEX.db")):
    shutil.copy(TMP / "a" / f_, own / to)
c = sqlite3.connect(own / "recorder" / "SENSEX.db")
c.execute("CREATE TABLE day_status (day TEXT, quality TEXT)")
c.executemany("INSERT INTO day_status VALUES (?, 'clean')", [(d.isoformat(),) for d in DAYS])
c.commit()
c.close()
rr = raw_run(own / "backtest.db")
check("TC-EMF-0124", "a machine that has no Sensex download and records Sensex itself trades Sensex's expiry days from its own recording",
      [KEY(t) for t in rr["trades"]] == [KEY(t) for t in T] and not diag(rr).get("data_notes") and diag(rr).get("days_recorded_sensex") == len(DAYS), (len(rr["trades"]), diag(rr).get("data_notes"), diag(rr).get("days_recorded_sensex")))
on(B, 3)
bt = run(B)["trades"]
both_ = next(d for d in DAYS[15:] if FX.expiry("N", d) == FX.expiry("S", d) == d.isoformat() and d < FX.REC_FROM and [t for t in bt if at(t.entry_ts)[0] == d])
shutil.copytree(TMP / "b", TMP / "bn")
c = sqlite3.connect(TMP / "bn" / "backtest.db")
c.execute(f"DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND {opts}", span(both_))
c.commit()
c.close()
rb = raw_run(TMP / "bn" / "backtest.db")
on(A)
note = " ".join(diag(rb).get("data_notes", []))
check("TC-EMF-0125", "a day on which both contracts end is NIFTY's also when NIFTY's options of that day are not stored: nothing is traded, and the run says so",
      [t for t in rb["trades"] if at(t.entry_ts)[0] == both_] == [] and (diag(rb)["days_sensex"], diag(rb)["days_no_options"]) == (0, 1) and "was not tested" in note, (str(both_), diag(rb)["days_sensex"], note))
keep = RUN.NEW_LOT_S_FROM
ends = sorted({t.expiry for t in T if t.underlying == "SENSEX"})
RUN.NEW_LOT_S_FROM = (date.fromisoformat(ends[-1]) + timedelta(days=1)).isoformat()
a_, RUN.NEW_LOT_S_FROM = diag(run(b=date.fromisoformat(ends[-1]) + timedelta(days=5)))["lot_size_s"], ends[-1]
b_, RUN.NEW_LOT_S_FROM = diag(run())["lot_size_s"], keep
check("TC-EMF-0126", "the summary names the units a lot that the trades had, both when the lot changed during the run", (a_, b_, diag(base)["lot_size_n"], len(ends) > 1) == (20, "20, 25", 65, True), (a_, b_, ends))
only = TMP / "only"
only.mkdir()
shutil.copy(TMP / "a" / "backtest.db", only / "backtest.db")
shutil.copytree(TMP / "a" / "recorder", only / "recorder")
ro = raw_run(only / "backtest.db")
SD.RECORDER_FROM = FX.REC_FROM
check("TC-EMF-0099", "a machine without Sensex history tests NIFTY on every day and says so; with the switch off there is nothing to say",
      [KEY(t) for t in ro["trades"]] == [KEY(t) for t in run(sensex_expiry_on=False)["trades"]] and "This machine has no Sensex history" in diag(ro)["data_notes"][0] and not diag(raw_run(only / "backtest.db", sensex_expiry_on=False)).get("data_notes"),
      diag(ro).get("data_notes"))
db = hurt("dark", ("backtest.db", "UPDATE bt_c1m SET volume=0 WHERE ts>=? AND ts<?", span(thu)))
c = sqlite3.connect(TMP / "dark" / "ember_lines.db")                     # as many candles as before: the kept day has to go by hand
c.execute("DELETE FROM sphinx_lines WHERE ix='N' AND day=?", (thu.isoformat(),))
c.commit()
c.close()
rd = raw_run(db)
SD_ = FE.study(FE.Market(TMP / "dark", A["early"], like=MA, new=(thu,)))
check("TC-EMF-0100", "a day whose whole chain has no units stored is traded on its candles, with the readings that need units unknown: the same as the second program",
      not apart(SD_, rd["trades"]) and [t for t in rd["trades"] if at(t.entry_ts)[0] == thu] != [] and diag(rd)["chains_read_now"] == 1, (apart(SD_, rd["trades"])[:3], diag(rd)["chains_read_now"]))
t0 = next(t for t in T if t.underlying == "NIFTY" and at(t.entry_ts)[0] < FX.REC_FROM and t.exit_reason not in ("SL", "TP") and t.exit_ts - t.entry_ts > 600)
db = hurt("e", ("backtest.db", "DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND contract_id IN (SELECT contract_id FROM bt_contracts WHERE tradingsymbol=?)", (t0.exit_ts, t0.exit_ts + 5400, t0.tradingsymbol)))
re_ = raw_run(db)
t1 = next((t for t in re_["trades"] if t.entry_ts == t0.entry_ts), None)
SE = FE.study(FE.Market(TMP / "e", A["early"], like=MA, new=(at(t0.entry_ts)[0],)))
check("TC-EMF-0101", "an option without a candle to be sold at has a worked-out price, which is marked on the trade and counted",
      t1 is not None and t1.ambiguous_fill and t1.exit_ts == t0.exit_ts and "exit price worked out" in t1.condition and re_["summary"]["ambiguous_fills"] == diag(re_)["exit_estimates"] >= 1 and not apart(SE, re_["trades"]),
      (t1 and KEY(t1), KEY(t0), apart(SE, re_["trades"])[:2]))

print("── which candle counts ──")


class File:
    """One stored file with made-up rows: day {strike: {minute: (o, h, l, c, units)}}."""

    def __init__(self, by):
        self.by = by

    def strike_rows(self, expiry, side, strike, d):
        return [(m, *v, 0) for m, v in self.by.get(float(strike), {}).items()], f"X{int(strike)}"

    def minute_rows(self, expiry, side, d, m):
        return {k: (v[m][3], v[m][4], 0) for k, v in self.by.items() if m in v}


one = lambda v, u=1000: (v, v, v, v, u)                                  # noqa: E731
f1, f2 = File({25000.0: {60: one(100), 61: one(101)}}), File({25000.0: {61: one(201), 62: one(202)}, 25050.0: {61: one(150, 700)}})
both = ED.Options([f1, f2], "N", DAYS[20], "x", np.full(375, 25010.0), False, cut=False)
q61 = both.quote(0, 61)
check("TC-EMF-0118", "a minute that the download and the recorder both hold counts once, as the download has it; the recorder fills the rest",
      q61(25000.0) == (101.0, 1000.0) and q61(25050.0) == (150.0, 700.0) and [float(both.option(25000.0, 0).c[m]) for m in (60, 61, 62)] == [100.0, 101.0, 202.0], (q61(25000.0), q61(25050.0)))
runs = np.where(np.arange(375) < 100, 75000.0, 76200.0)                  # the index runs twelve strikes away from the option that is held
long_ = {75000.0: {m: one(300) for m in range(375)}}
cut_, all_ = (ED.Options([File(long_)], "S", DAYS[20], "x", runs, False, cut=c).option(75000.0, 0).real for c in (True, False))
src_ = ED.open_stores(A["db"])
src_.load(DAYS[0], DAYS[-1])
kinds_ = [src_.trade("N", DAYS[20], FX.expiry("N", DAYS[20]), False).cut, src_.trade("S", DAYS[20], FX.expiry("S", DAYS[20]), False).cut]
src_.recorded["S"], src_.own["S"] = {DAYS[20]}, src_.files["S"]            # as if this machine had recorded that day itself
kinds_.append(src_.trade("S", DAYS[20], FX.expiry("S", DAYS[20]), False).cut)
src_.recorded.pop("S"), src_.own.pop("S")
src_.close()
check("TC-EMF-0119", "candles of Sensex's download further than ten strikes from the index do not count (many stand under a wrong strike); NIFTY's do, and so do those a machine recorded itself",
      cut_[:100].all() and not cut_[100:].any() and all_.all() and kinds_ == [False, True, False], kinds_)
small = [dict(part="pause", side=0, m_sig=40), dict(part="trend", side=0, m_sig=60), dict(part="trend", side=1, m_sig=80), dict(part="turn", side=0, m_sig=100)]


def book_day(gains):
    """A session with four signals; every trade is sold ten minutes later with the next gain in rupees a unit (650 units). -> how many were bought."""
    left_, real_walk, real_sig, real_pick = list(gains), SIM.walk, core.signals, core.pick_strike
    core.signals = lambda *a, **k: {z["m_sig"]: [(z["part"], z["side"])] for z in small}
    core.pick_strike = lambda *a, **k: (25000.0, 0)
    SIM.walk = lambda o_, d_, q_, p_, part, side, strike, sig, cfg: {"m_in": sig + 1, "m_out": sig + 11, "raw_in": 100.0, "raw_out": 100.5 + left_.pop(0), "stop": 70.0, "target": None, "why": "EOD", "how": None}
    try:
        s_ = ED.open_stores(A["db"])
        s_.load(DAYS[0], DAYS[-1])
        st_ = EL.LinesStore(TMP / "a" / "ember_lines.db")
        cfg_ = RUN.merge_cfg(None)[0]
        got_ = SIM.run(s_, st_, cfg_, start=DAYS[20], end=DAYS[20], lot_of=RUN.lot_of(cfg_), slip={"N": .25, "S": 2.0}, charges=lambda ix, a, b, q: charges_for_long_trade(entry_price=a, exit_price=b, qty=q, exchange="NSE").total_charges, left_of=RUN.left_of(s_.days))
        s_.close()
        st_.close()
        return [round(t["gross"]) for t in got_["trades"]], [t["net"] < 0 for t in got_["trades"]]
    finally:
        SIM.walk, core.signals, core.pick_strike = real_walk, real_sig, real_pick


thin_, fat_ = book_day([.05, .05, 5, 5]), book_day([5, 5, 5, 5])
check("TC-EMF-0120", "a trade counts as losing after its costs: two gains of a few rupees that the charges eat up end the day",
      thin_ == ([32, 32], [True, True]) and len(fat_[0]) == 4 and not any(fat_[1]), (thin_, fat_))

print("── one trade, minute by minute ──")


class Opt:
    """One made-up option: {minute: (o, h, l, c)}; a minute that is not there did not trade."""

    def __init__(self, by, other=None):
        X = np.full((375, 4), np.nan)
        for m, v in by.items():
            X[m] = v
        self.x = SimpleNamespace(o=X[:, 0], h=X[:, 1], l=X[:, 2], c=X[:, 3], real=np.isfinite(X[:, 3]))
        self.other = other

    def option(self, strike, side):
        return self.x

    def nearest_close(self, strike, side, m):
        return self.other


still = np.full((375, 4), 25000.0)
prior = [np.column_stack([np.full(375, 25000.0), np.full(375, 25100.0), np.full(375, 24900.0), np.full(375, 25000.0)]) for _ in range(14)]
avg = core.Averages()
C_ = core.FLAT_DEFAULTS


def walk(by, part="turn", side=0, X=still, quiet=None, other=None, strike=25000.0, prem=0.0, sig=60):
    w = SIM.walk(Opt(by, other), core.Day(X, prior, 0, avg), np.full(375, 9.0) if quiet is None else quiet, np.full(375, prem), part, side, strike, sig, C_)
    return w and (w["m_in"], w["m_out"], round(w["raw_in"], 2), round(w["raw_out"], 2), w["why"], w["how"])


flat_ = lambda v, a=61, b=375: {m: (v, v, v, v) for m in range(a, b)}     # noqa: E731
check("TC-EMF-0102", "bought at the open of the first minute the option trades in, one to six minutes after the signal; later is no trade",
      walk({**flat_(100, 64), 64: (90, 101, 89, 100)})[:3] == (64, 346, 90.0) and walk(flat_(100, 66))[0] == 66 and walk(flat_(100, 67)) is None)
check("TC-EMF-0103", "the stop, 30 % under that open: on touch at the stop price, also in the buying minute; a minute that opens under it sells at its open",
      walk({**flat_(100), 90: (80, 81, 70, 75)}) == (61, 90, 100, 70, "SL", None) and walk({**flat_(100), 90: (65, 81, 60, 75)}) == (61, 90, 100, 65, "SL", None)
      and walk({**flat_(100), 61: (100, 101, 69, 90)}) == (61, 61, 100, 70, "SL", None) and walk({**flat_(100), 90: (80, 81, 70.01, 75)})[1] == 346)
check("TC-EMF-0104", "the target, twice that open: on touch, at the open when that is higher; the stop is looked at first; only turn and morning put have one",
      walk({**flat_(100), 90: (150, 200, 140, 180)}) == (61, 90, 100, 200, "TP", None) and walk({**flat_(100), 90: (210, 220, 190, 205)}) == (61, 90, 100, 210, "TP", None)
      and walk({**flat_(100), 90: (150, 230, 69, 180)}) == (61, 90, 100, 70, "SL", None) and walk({**flat_(100), 61: (100, 205, 99, 180)}) == (61, 61, 100, 200, "TP", None)
      and walk({**flat_(100), 90: (150, 260, 140, 180)}, "pause")[1] == 346 and walk({**flat_(100), 90: (150, 260, 140, 180)}, "morning", 1)[4] == "TP")
fade = np.where(np.arange(375) >= 100, 0.5, 9.0)
check("TC-EMF-0105", "a reason read at the close of a minute sells at the open of the next minute with a trade, six minutes at most; after 15:00 eleven",
      walk({**flat_(100), 101: (88, 99, 87, 98)}, "pause", quiet=fade) == (61, 101, 100, 88, "READING", None) and walk({**flat_(100, b=101), **flat_(97, 106)}, "pause", quiet=fade) == (61, 106, 100, 97, "READING", "late")
      and walk({**flat_(100, b=346), **flat_(97, 356)}) == (61, 356, 100, 97, "EOD", "late") and walk(flat_(100))[1] == 346)
check("TC-EMF-0106", "no trade in those minutes: the price is worked out from the implied future of the minute the reason was read, nothing later",
      walk(flat_(100, b=101), "pause", quiet=fade, strike=24900.0, prem=.001) == (61, 101, 100, 125, "READING", "modelled") and walk(flat_(100, b=101), "pause", quiet=fade, strike=25100.0, other=30.0) == (61, 101, 100, 15, "READING", "modelled")
      and walk(flat_(100, b=346), strike=24900.0)[1:] == (346, 100, 100, "EOD", "modelled"))
gone = still.copy()
gone[120:] = 24930.0
check("TC-EMF-0107", "a stop on the index does not wait for the option to trade, and an option that stops trading is still sold by the rules",
      walk(flat_(100), "pause", X=gone) == (61, 121, 100, 100, "INDEX_SL", None) and walk({m: v for m, v in flat_(100).items() if not 118 <= m <= 122}, "pause", X=gone) == (61, 123, 100, 100, "INDEX_SL", "late"))

print("── dates, stopping, the two ways to a run ──")
far = raw_run(A["db"], date(2020, 1, 1), DAYS[-1])
ED.FIRST_DAY = {"N": DAYS[0], "S": DAYS[0]}
said = [raw_run(TMP / "nowhere" / "backtest.db").get("reason"), raw_run(A["db"], DAYS[-1], DAYS[0]).get("reason"), raw_run(A["db"], date(2019, 1, 1), date(2020, 1, 1)).get("reason"), raw_run(A["db"], date(2024, 9, 2), date(2024, 9, 6)).get("reason")]
check("TC-EMF-0108", "nothing stored, dates back to front, dates before the first option or after the last session: each said in words; a start before the first option begins there",
      "No NIFTY history on this machine" in said[0] and "before the start" in said[1] and "3 Aug 2020" in said[2] and "2024-08-23" in said[3] and [KEY(t) for t in far["trades"]] == [KEY(t) for t in T] and diag(far)["started"] == DAYS[0].isoformat(), said)
n, seen = [0], []


def stop_soon():
    n[0] += 1
    return n[0] > 25


half = raw_run(A["db"], stop=stop_soon)["trades"]
raw_run(A["db"], 20, cb=seen.append)
check("TC-EMF-0109", "a cancelled run stops with what it has; the progress counts the days of the range", 0 < len(half) < len(T) and [KEY(t) for t in half] == [KEY(t) for t in T][:len(half)] and seen[-1]["day"] == seen[-1]["total_days"] == 20
      and seen[-1]["date"] == DAYS[-1].isoformat() and [q["day"] for q in seen] == sorted(q["day"] for q in seen), (len(half), seen[-1:]))
form = re.compile(r"^(Pause|Trend|Turn|Trap|Morning put) · signal \d\d:\d\d · (at the money|\d+ strikes? (in|out of) the money) · (expiry day|\d+ sessions? left) \| (NIFTY|Sensex) [\d.]+ → [\d.]+ = [+-][\d.]+ pts( · exit price (worked out|from a later minute))?$")
check("TC-EMF-0110", "the line of a trade says the way in, the signal minute, the strike, the sessions left, and what the index did from buying to selling, from the option's side",
      all(form.match(t.condition) for t in T) and all(abs(t.points - (t.exit_spot - t.entry_spot) * (1 if t.instrument_type == "CE" else -1)) < .011 for t in T) and all(("Sensex" in t.condition) == (t.underlying == "SENSEX") for t in T),
      [t.condition for t in T if not form.match(t.condition)][:3])

old_cfg = {"ema_fast": 7, "ema_slow": 20, "sel_prem_min": 100, "sel_prem_max": 150, "lots": 2, "slippage_pts": 0.25}
kinds = {"none": None, "empty": {}, "f": {"edition": "F", "lots": 2}, "lots": {"lots": 5, "dte_lot_mult": {"0": 2}, "slippage_n": 0.5}, "e": old_cfg, "e2": {"sl_pts": 20}, "both": {**old_cfg, "edition": "F"}}
check("TC-EMF-0111", "a saved run of the older rules is known by its settings and runs as it did; everything else is Edition F",
      {k: OLD.older_rules(v) for k, v in kinds.items()} == {"none": False, "empty": False, "f": False, "lots": False, "e": True, "e2": True, "both": False})
ro_ = OLD.run_emc_backtest(db_path=A["db"], strategy_id="EMC_V1", underlying="NIFTY", date_from=DAYS[0], date_to=DAYS[10], config_override=old_cfg)
check("TC-EMF-0112", "the older rules still answer with their own settings and their own counters", "diag_ember" not in ro_["summary"] and ro_["config"].get("ema_slow") == 20 and "edition" not in ro_["config"], (ro_.get("reason"), list(ro_["summary"])[:12]))
from app.backtest import queue_worker as Q                               # noqa: E402
from app.backtest.repo import backtest_repo as R                         # noqa: E402

tok = Q.DB_OVERRIDE.set(A["db"])
try:
    qr = Q._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=DAYS[0], dt=DAYS[-1], config={}, progress_cb=None, cancel_cb=None)
finally:
    Q.DB_OVERRIDE.reset(tok)
qr["meta"] = {"strategy_id": "EMC_V1", "underlying": "NIFTY", "date_from": str(DAYS[0]), "date_to": str(DAYS[-1])}
rid = R.persist_run(qr)
back = R.get_run(rid)
tr = back["trades"]
check("TC-EMF-0113", "the queue gives the same trades, and a stored run comes back with every trade and its line",
      [KEY(t) for t in qr["trades"]] == [KEY(t) for t in T] and len(tr) == len(T) and sorted(t["condition"] for t in tr) == sorted(t.condition for t in T) and abs(sum(t["net_pnl"] for t in tr) - s["net_pnl"]) < .1, len(tr))
text = R.run_trades_csv(rid)
check("TC-EMF-0127", "the server's own table of a stored run has every trade, the two columns Ember does not fill are empty", len(text.splitlines()) == len(T) + 1 and T[0].tradingsymbol in text, text[:200])
from app.recorder import rec_db as _RD                                   # noqa: E402
from app.recorder import rec_seam as _RS                                 # noqa: E402

keep = _RD.db_path, _RS.last
_RD.db_path, _RS.last = lambda: Path(A["db"]), lambda: {"ok": True}
try:
    ask = lambda c, sid="EMC_V1": Q.recorded_wanted(sid, "NIFTY", date(2026, 12, 1), c)      # noqa: E731
    packs = (ask({}), ask({"edition": "F"}), ask(old_cfg), ask({}, "VET_V1"), ask({"edition": "F", "data_source": "recorded"}))
finally:
    _RD.db_path, _RS.last = keep
check("TC-EMF-0114", "the new rules read the recorder themselves; runs of the older rules and of other strategies take the recorded part as before", packs == (False, False, True, True, False), packs)

for c in con.values():
    c.close()
shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILS:
    print(f"FAILED: {len(FAILS)} — {', '.join(FAILS)}")
    sys.exit(1)
print("ALL TESTS PASSED")
