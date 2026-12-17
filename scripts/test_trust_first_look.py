#!/usr/bin/env python3
# scripts/test_trust_first_look.py — ── TRUST_RESCUE_KIT_20261217 ── (TD-274) TC-TRUST-0013…0033
#
# scripts/trust_first_look.py: the readers (Analytics export, Fleet Monitor legs, Kite tradebook), the fill
# linker, the backtest price rule per strategy, the sign of slippage, the exit classes (kill button = HUMAN),
# the ALL / EXCL_KILL / CLEAN views, the bootstrap, the bridge identity and the whole run (read-only).
#
#   python3 scripts/test_trust_first_look.py
import csv
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trust_first_look as fl      # noqa: E402

FAILS, PASSES = [], [0]
IST = timezone(timedelta(hours=5, minutes=30))


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


ROOT = Path(tempfile.mkdtemp(prefix="trust_first_look_test_"))


def write(path, header, rows):
    path = ROOT / path
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def ep(d, hhmm):
    return int(datetime.strptime(f"{d} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=IST).timestamp())


# a recorder with a few 1-minute candles (open, high, low, close)
REC = ROOT / "NIFTY.db"
con = sqlite3.connect(REC)
con.execute("CREATE TABLE backtest_candles_1m (instrument_token INT, ts INT, underlying TEXT, tradingsymbol TEXT, "
            "instrument_type TEXT, strike REAL, expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INT, oi INT)")
BARS = [
    ("NIFTY26N1725300PE", "2026-11-16", "10:10", 199.0, 201.0, 196.0, 197.20),
    ("NIFTY26N1725300PE", "2026-11-16", "10:11", 197.5, 200.0, 197.0, 199.90),
    ("NIFTY26N1725300PE", "2026-11-16", "11:13", 210.0, 215.0, 209.0, 212.00),
    ("NIFTY26N1725300PE", "2026-11-16", "11:14", 212.0, 214.0, 211.0, 213.50),
    ("NIFTY26N1723950PE", "2026-11-16", "10:10", 5.10, 5.20, 5.00, 5.05),
    ("NIFTY26N1723950PE", "2026-11-16", "11:14", 5.60, 5.70, 5.50, 5.55),
    ("NIFTY26N1725750CE", "2026-11-17", "09:17", 92.0, 94.0, 91.0, 93.00),
    ("NIFTY26N1725750CE", "2026-11-17", "09:18", 93.0, 93.5, 92.0, 92.50),
    ("NIFTY26N1725750CE", "2026-11-18", "09:16", 60.0, 61.0, 58.0, 58.50),
    ("NIFTY26N1725750CE", "2026-11-17", "15:14", 1.10, 1.20, 1.00, 1.05),
    ("NIFTY26N1725400PE", "2026-11-17", "09:19", 230.0, 233.0, 229.0, 231.75),
    ("NIFTY26N1725400PE", "2026-11-17", "12:19", 255.0, 257.0, 254.0, 256.00),
    ("NIFTY26N1725050CE", "2026-11-17", "15:14", 40.0, 41.0, 39.0, 40.50),
]
for sym, d, t, o, h, lo, c in BARS:
    con.execute("INSERT INTO backtest_candles_1m VALUES (1,?,?,?,?,0,?,?,?,?,?,0,0)",
                (ep(d, t), "NIFTY", sym, sym[-2:], "2026-11-17", o, h, lo, c))
con.commit()
con.close()
REC_SHA = hashlib.sha256(REC.read_bytes()).hexdigest()

print("TC-TRUST-0013 — contract symbols")
w = fl.parse_symbol("NIFTY26N1725750CE")
check("TC-TRUST-0013", "weekly symbol: expiry, strike, type", (w["expiry"], w["strike"], w["opt"]) == ("2026-11-17", 25750.0, "CE"), w)
m = fl.parse_symbol("NIFTY26NOV24300PE")
check("TC-TRUST-0013", "monthly symbol: month only", (m["expiry"], m["strike"], m["opt"], m["monthly"]) == ("2026-11", 24300.0, "PE", True), m)
check("TC-TRUST-0013", "unknown symbol: empty", fl.parse_symbol("XYZ")["opt"] == "")

print("TC-TRUST-0014 — the Analytics export reader")
EXP = write("export.csv", ["Symbol", "Strategy", "Group", "Leg", "Side", "Direction", "Entry", "Exit", "Qty", "PnL",
                           "Reason", "Entry Time", "Exit Time", "Duration"], [
    ["NIFTY26N1725300PE", "TMA_V2", "G1", "SELL", "PE", "SHORT", "199.75", "212.0", "65", "-800", "XOVER",
     "16 Nov 26 at 10:11", "16 Nov 26 at 11:14", "1h"],
    ["NIFTY26N1723950PE", "TMA_V2", "G1", "BUY", "PE", "LONG", "5.05", "5.55", "65", "30", "XOVER",
     "16 Nov 26 at 10:11", "16 Nov 26 at 11:14", "1h"],
    ["NIFTY26N1725750CE", "IC_V2", "G2", "L1", "CE", "SHORT", "92.0", "1.0", "65", "5900", "EOD",
     "17 Nov 26 at 09:18", "17 Nov 26 at 15:15", "6h"],
    ["NIFTY26N1725400PE", "VET_V1", "G3", "SHORT", "PE", "SHORT", "231.0", "257.0", "65", "-1700", "KILL",
     "17 Nov 26 at 09:19", "17 Nov 26 at 12:19", "3h"],
])
legs = fl.read_export(EXP)
check("TC-TRUST-0014", "four legs", len(legs) == 4, len(legs))
check("TC-TRUST-0014", "minute times, qty int, reason upper",
      legs[0]["entry_dt"] == datetime(2026, 11, 16, 10, 11) and legs[0]["qty"] == 65 and legs[3]["reason"] == "KILL", legs[0])

print("TC-TRUST-0015 — Fleet Monitor legs: seconds back to the minute the app booked")
POR = write("portal.csv", ["strategy", "leg", "symbol", "opt", "direction", "qty", "entry", "exit", "entry_time",
                           "exit_time", "reason", "pnl_gross", "pnl_reported", "pnl_basis", "group_pnl_reported",
                           "entry_event", "exit_event", "sl", "tp"], [
    ["VET_V1", "L1", "NIFTY26D1526000PE", "PE", "SHORT", "65", "51.9", "40.0", "2026-12-15 09:20:05",
     "2026-12-15 11:35:02", "FLIP", "", "", "", "", "", "", "", ""],
    ["TMA_V2", "PE", "NIFTY26D1525000PE", "PE", "SHORT", "65", "150", "140", "2026-12-15 10:11:03",
     "2026-12-15 12:31:09", "XOVER", "", "", "", "", "", "", "", ""],
    ["IC_V4", "L1", "NIFTY26D1526050CE", "CE", "SHORT", "65", "94.4", "60", "2026-12-14 09:18:12",
     "2026-12-15 09:16:02", "NEXT_OPEN", "", "", "", "", "", "", "", ""],
    ["TMA_V2", "PE", "NIFTY26D0126000PE", "PE", "SHORT", "", "199.2", "273.6", "(before portal)",
     "2026-11-27 09:15:21", "SL", "", "", "", "", "", "", "", ""],
])
pl = fl.read_portal(POR)
check("TC-TRUST-0015", "rows without an entry time or qty are skipped", len(pl) == 3, len(pl))
check("TC-TRUST-0015", "VET entry 09:20:05 -> booked 09:19", pl[0]["entry_dt"] == datetime(2026, 12, 15, 9, 19), pl[0]["entry_dt"])
check("TC-TRUST-0015", "VET FLIP exit 11:35:02 -> 11:34", pl[0]["exit_dt"] == datetime(2026, 12, 15, 11, 34), pl[0]["exit_dt"])
check("TC-TRUST-0015", "TMA2 entry keeps its minute, XOVER goes back one",
      (pl[1]["entry_dt"], pl[1]["exit_dt"]) == (datetime(2026, 12, 15, 10, 11), datetime(2026, 12, 15, 12, 30)))
check("TC-TRUST-0015", "IC keeps its minute", pl[2]["entry_dt"] == datetime(2026, 12, 14, 9, 18))

print("TC-TRUST-0016 — merging: the export wins, the portal adds the later days")
dup = dict(pl[0], strategy=legs[3]["strategy"], symbol=legs[3]["symbol"], direction="SHORT",
           exit_dt=legs[3]["exit_dt"], entry_dt=legs[3]["entry_dt"])
merged = fl.merge_legs(legs, [dup] + pl)
check("TC-TRUST-0016", "a leg both hold is kept once", sum(1 for x in merged if x["symbol"] == legs[3]["symbol"]) == 1)
check("TC-TRUST-0016", "later portal legs are added", len(merged) == 4 + 3, len(merged))

print("TC-TRUST-0017 — linking broker fills to booked legs")
TB = write("tradebook.csv", ["symbol", "isin", "trade_date", "exchange", "segment", "series", "trade_type", "auction",
                             "quantity", "price", "trade_id", "order_id", "order_execution_time"], [
    ["NIFTY26N1725300PE", "", "", "NFO", "FO", "", "sell", "false", "65", "199.75", "t1", "o1", "2026-11-16T10:11:05"],
    ["NIFTY26N1723950PE", "", "", "NFO", "FO", "", "buy", "false", "40", "5.00", "t2", "o2", "2026-11-16T10:11:03"],
    ["NIFTY26N1723950PE", "", "", "NFO", "FO", "", "buy", "false", "25", "5.10", "t3", "o2", "2026-11-16T10:11:03"],
    ["NIFTY26N1725750CE", "", "", "NFO", "FO", "", "sell", "false", "130", "92.0", "t4", "o4", "2026-11-17T09:18:04"],
])
fills = fl.read_tradebook(TB)
lk = fl.link_fills(legs, fills)
check("TC-TRUST-0017", "one leg, one order: ORDER at the order's price",
      lk[(0, "entry")]["link"] == "ORDER" and lk[(0, "entry")]["broker_px"] == 199.75, lk.get((0, "entry")))
check("TC-TRUST-0017", "split fills of one order: the volume-weighted price",
      abs(lk[(1, "entry")]["broker_px"] - (40 * 5.0 + 25 * 5.1) / 65) < 1e-9, lk.get((1, "entry")))
check("TC-TRUST-0017", "quantity that does not add up: no link (keeps the booked price)",
      lk[(2, "entry")]["link"] == "NONE", lk.get((2, "entry")))
two = [dict(legs[0], qty=65, entry_px=199.7), dict(legs[0], qty=65, entry_px=201.0)]
tb2 = [dict(fills[0], order_id="a", px=201.1), dict(fills[0], order_id="b", px=199.6)]
lk2 = fl.link_fills(two, tb2)
check("TC-TRUST-0017", "two legs on one contract-minute: one order each, nearest to what each booked",
      (lk2[(0, "entry")]["broker_px"], lk2[(1, "entry")]["broker_px"]) == (199.6, 201.1), lk2)

print("TC-TRUST-0018 — the backtest price rule read from the recorder")
bars = fl.Bars(REC)
t = datetime(2026, 11, 16, 10, 11)
check("TC-TRUST-0018", "C@t: close of the candle stamped t", fl.price_at(bars, "NIFTY26N1725300PE", t, "C", 0) == (199.90, "EXACT"))
check("TC-TRUST-0018", "C@t-1: close of the candle before", fl.price_at(bars, "NIFTY26N1725300PE", t, "C", -1) == (197.20, "EXACT"))
check("TC-TRUST-0018", "O@t: open of the candle stamped t", fl.price_at(bars, "NIFTY26N1725300PE", t, "O", 0) == (197.5, "EXACT"))
st = fl.price_at(bars, "NIFTY26N1725300PE", datetime(2026, 11, 16, 10, 12), "C", 0)
check("TC-TRUST-0018", "missing candle: latest close within 180 s, STALE", st == (199.90, "STALE"), st)
check("TC-TRUST-0018", "nothing near: NO_REF", fl.price_at(bars, "NIFTY26N1725300PE", datetime(2026, 11, 16, 13, 0), "C", 0) == (None, "NO_REF"))

print("TC-TRUST-0019 — sign: c = g·(F − D), positive is a cost")
def c_of(direction, which, F, D):
    g = 1 if fl.side_of(direction, which) == "BUY" else -1
    return round(g * (F - D), 4)
check("TC-TRUST-0019", "short entry sold below D costs", c_of("SHORT", "entry", 99.0, 100.0) == 1.0)
check("TC-TRUST-0019", "short exit bought above D costs", c_of("SHORT", "exit", 101.0, 100.0) == 1.0)
check("TC-TRUST-0019", "long entry bought above D costs", c_of("LONG", "entry", 5.10, 5.00) == 0.1)
check("TC-TRUST-0019", "long exit sold below D costs", c_of("LONG", "exit", 4.90, 5.00) == 0.1)
check("TC-TRUST-0019", "worked case: TMA2 sold 153.20 vs 159.30 = +6.10", c_of("SHORT", "entry", 153.20, 159.30) == 6.1)

print("TC-TRUST-0020 — exit classes: the kill button is HUMAN, never slippage")
def L(**k):
    base = {"strategy": "VET_V1", "symbol": "NIFTY26N1725400PE", "direction": "SHORT", "leg": "SHORT", "qty": 65,
            "entry_px": 231.0, "exit_px": 257.0, "reason": "FLIP", "entry_dt": datetime(2026, 11, 17, 9, 19),
            "exit_dt": datetime(2026, 11, 17, 12, 19), "src": "export", "src_row": 2}
    base.update(k)
    return base
check("TC-TRUST-0020", "VET KILL -> HUMAN", fl.classify(L(reason="KILL"), "exit")[0] == "HUMAN")
check("TC-TRUST-0020", "IC MANUAL (the IC kill) -> HUMAN", fl.classify(L(strategy="IC_V2", reason="MANUAL"), "exit")[0] == "HUMAN")
check("TC-TRUST-0020", "UNWIND -> OPS", fl.classify(L(strategy="TMA_V2", reason="UNWIND"), "exit")[0] == "OPS")
check("TC-TRUST-0020", "SL -> TRIGGER", fl.classify(L(strategy="IC_V2", reason="SL"), "exit")[0] == "TRIGGER")
check("TC-TRUST-0020", "FLIP -> RULE", fl.classify(L(), "exit")[0] == "RULE")
tma_model = L(strategy="TMA_V2", symbol="NIFTY26N1725050CE", reason="EOD", exit_dt=datetime(2026, 11, 17, 15, 14))
check("TC-TRUST-0020", "TMA2 EOD 15:14 on its expiry day -> RULE", fl.classify(tma_model, "exit", None, bars)[0] == "RULE")
tma_kill = dict(tma_model, exit_dt=datetime(2026, 11, 16, 15, 14))
check("TC-TRUST-0020", "TMA2 EOD on a day that is not its expiry -> HUMAN (the TMA2 kill books EOD)",
      fl.classify(tma_kill, "exit", None, bars)[0] == "HUMAN")
check("TC-TRUST-0020", "TMA2 EOD at 11:02 on expiry day -> HUMAN",
      fl.classify(dict(tma_model, exit_dt=datetime(2026, 11, 17, 11, 2)), "exit", None, bars)[0] == "HUMAN")
marks = {("2026-11-17", "IC_V2", "NIFTY26N1725750CE", "exit"): ("HUMAN", "hand buy-back")}
check("TC-TRUST-0020", "a mark overrides the booked reason",
      fl.classify(L(strategy="IC_V2", symbol="NIFTY26N1725750CE", reason="NEXT_OPEN"), "exit", marks)[0] == "HUMAN")
check("TC-TRUST-0020", "BROKER_EXIT without a mark -> UNPRICED", fl.classify(L(reason="BROKER_EXIT"), "exit")[0] == "UNPRICED")
check("TC-TRUST-0020", "a strategy P0 does not price -> UNPRICED", fl.classify(L(strategy="TSG_V1"), "entry")[0] == "UNPRICED")

print("TC-TRUST-0021 — the rule per strategy and side")
check("TC-TRUST-0021", "VET: close at t", fl.rule_for(L(), "entry") == ("C", 0) and fl.rule_for(L(), "exit") == ("C", 0))
check("TC-TRUST-0021", "TMA2: entry close at t-1, XOVER close at t",
      fl.rule_for(L(strategy="TMA_V2"), "entry") == ("C", -1) and fl.rule_for(L(strategy="TMA_V2", reason="XOVER"), "exit") == ("C", 0))
ic = L(strategy="IC_V2", leg="L1")
check("TC-TRUST-0021", "IC: entry close at t-1, adjustment open at t",
      fl.rule_for(ic, "entry") == ("C", -1) and fl.rule_for(dict(ic, leg="L2A", direction="LONG", entry_px=90.0), "entry") == ("O", 0))
check("TC-TRUST-0021", "IC: NEXT_OPEN open at t, EOD close at t-1",
      fl.rule_for(dict(ic, reason="NEXT_OPEN"), "exit") == ("O", 0) and fl.rule_for(dict(ic, reason="EOD"), "exit") == ("C", -1))
check("TC-TRUST-0021", "roles come from the label: an IC L3 at ₹7.50 and a VET LONG at ₹5.05 are wings, L2A an adjustment",
      fl.leg_role(L(strategy="IC_V2", leg="L3", direction="LONG", entry_px=7.5)) == "WING"
      and fl.leg_role(L(leg="LONG", direction="LONG", entry_px=5.05)) == "WING"
      and fl.leg_role(L(strategy="IC_V2", leg="L2A", direction="LONG", entry_px=90.0)) == "ADJ"
      and fl.leg_role(L()) == "MAIN")
check("TC-TRUST-0021", "replay: its condition says the role, every TMA2 buy is the hedge, an unlabelled long falls back to ₹5",
      fl.leg_role({"strategy": "IC_V2", "direction": "LONG", "condition": "L1·ADJ", "entry_px": 3.0}) == "ADJ"
      and fl.leg_role({"strategy": "IC_V2", "direction": "LONG", "condition": "L4", "entry_px": 6.0}) == "WING"
      and fl.leg_role({"strategy": "TMA_V2", "direction": "LONG", "entry_px": 9.0}) == "WING"
      and fl.leg_role({"strategy": "XYZ", "direction": "LONG", "entry_px": 4.5}) == "WING"
      and fl.leg_role({"strategy": "XYZ", "direction": "LONG", "entry_px": 6.0}) == "MAIN")

print("TC-TRUST-0022 — views: kill days and clean days")
frows = fl.build_fills(legs, lk, bars, None)
kills = fl.human_days(frows)
check("TC-TRUST-0022", "the KILL exit day is a human day", ("2026-11-17", "VET_V1") in kills, kills)
cal = {("2026-11-16", "TMA_V2"): {"clean": "Y"}, ("2026-11-17", "IC_V2"): {"clean": "N"}}
check("TC-TRUST-0022", "ALL keeps everything", fl.in_view("ALL", "2026-11-17", "VET_V1", kills, cal))
check("TC-TRUST-0022", "EXCL_KILL drops the kill day", not fl.in_view("EXCL_KILL", "2026-11-17", "VET_V1", kills, cal))
check("TC-TRUST-0022", "CLEAN keeps a calendar-clean day", fl.in_view("CLEAN", "2026-11-16", "TMA_V2", kills, cal))
check("TC-TRUST-0022", "CLEAN drops a defect day and an unknown day",
      not fl.in_view("CLEAN", "2026-11-17", "IC_V2", kills, cal) and not fl.in_view("CLEAN", "2026-11-18", "IC_V2", kills, cal))
kill_fill = [f for f in frows if f["strategy"] == "VET_V1" and f["which"] == "exit"][0]
check("TC-TRUST-0022", "the kill exit is out of S (class HUMAN)", kill_fill["cls"] == "HUMAN")
tma_entry = [f for f in frows if f["strategy"] == "TMA_V2" and f["which"] == "entry" and f["role"] == "MAIN"][0]
check("TC-TRUST-0022", "TMA2 entry: F broker 199.75, D close 10:10 = 197.20, c = −2.55",
      (tma_entry["F"], tma_entry["D"], tma_entry["c"]) == (199.75, 197.20, -2.55), tma_entry)

print("TC-TRUST-0023 — the session bootstrap")
rows = [{"day": f"2026-11-{10 + i}", "qty": 65, "c": v} for i, v in enumerate([0.2, 0.5, 0.1, 0.9, 0.3, 0.4])]
p1 = fl.bootstrap(rows)
check("TC-TRUST-0023", "repeatable with the fixed seed", p1 == fl.bootstrap(rows), p1)
check("TC-TRUST-0023", "the interval holds the point", p1[1] <= p1[0] <= p1[2], p1)
check("TC-TRUST-0023", "one session: no interval", fl.bootstrap(rows[:1])[1] is None)
check("TC-TRUST-0023", "below the gate reads early", fl.band_text(0.3, 0.1, 0.5, 6, 6, fl.GATE["S"]).startswith("early"))
check("TC-TRUST-0023", "clear below ₹0.25", fl.band_text(0.1, 0.05, 0.2, 40, 12, fl.GATE["S"]) == "below ₹0.25")

print("TC-TRUST-0024 — the bridge adds up (G = sum of its lines)")
cm = fl._charges_mod()
live = [
    L(strategy="TMA_V2", symbol="NIFTY26N1725300PE", reason="XOVER", entry_px=199.75, exit_px=212.0,
      entry_dt=datetime(2026, 11, 16, 10, 11), exit_dt=datetime(2026, 11, 16, 11, 14)),
    L(strategy="TMA_V2", symbol="NIFTY26N1723950PE", direction="LONG", leg="BUY", reason="XOVER", entry_px=5.05,
      exit_px=5.55, entry_dt=datetime(2026, 11, 16, 10, 11), exit_dt=datetime(2026, 11, 16, 11, 14)),
    L(strategy="TMA_V2", symbol="NIFTY26N1725350PE", reason="SL", entry_px=150.0, exit_px=170.0,
      entry_dt=datetime(2026, 11, 17, 10, 0), exit_dt=datetime(2026, 11, 17, 11, 0)),
    L(strategy="VET_V1", reason="KILL", entry_px=231.0, exit_px=257.0),
    L(strategy="VET_V1", symbol="NIFTY26N1724300PE", direction="LONG", leg="LONG", reason="KILL", entry_px=4.0, exit_px=3.0),
]
bt = {"TMA_V2": [
    {"symbol": "NIFTY26N1725300PE", "direction": "SHORT", "qty": 65, "entry_px": 197.20, "exit_px": 213.5,
     "entry_dt": datetime(2026, 11, 16, 10, 11), "exit_dt": datetime(2026, 11, 16, 11, 14), "reason": "XOVER", "gross": None, "charges": None},
    {"symbol": "NIFTY26N1723950PE", "direction": "LONG", "qty": 65, "entry_px": 5.05, "exit_px": 5.55,
     "entry_dt": datetime(2026, 11, 16, 10, 11), "exit_dt": datetime(2026, 11, 16, 11, 14), "reason": "XOVER", "gross": None, "charges": None},
    {"symbol": "NIFTY26N1725400PE", "direction": "SHORT", "qty": 65, "entry_px": 140.0, "exit_px": 150.0,
     "entry_dt": datetime(2026, 11, 17, 10, 1), "exit_dt": datetime(2026, 11, 17, 12, 0), "reason": "XOVER", "gross": None, "charges": None},
    {"symbol": "NIFTY26N1725500PE", "direction": "SHORT", "qty": 65, "entry_px": 120.0, "exit_px": 100.0,
     "entry_dt": datetime(2026, 11, 18, 10, 0), "exit_dt": datetime(2026, 11, 18, 12, 0), "reason": "XOVER", "gross": None, "charges": None}],
    "VET_V1": [
    {"symbol": "NIFTY26N1725400PE", "direction": "SHORT", "qty": 65, "entry_px": 231.75, "exit_px": 256.0,
     "entry_dt": datetime(2026, 11, 17, 9, 19), "exit_dt": datetime(2026, 11, 17, 12, 19), "reason": "FLIP",
     "gross": -1677.0, "charges": 131.36},
    {"symbol": "NIFTY26N1725000CE", "direction": "SHORT", "qty": 65, "entry_px": 100.0, "exit_px": 90.0,
     "entry_dt": datetime(2026, 11, 17, 12, 30), "exit_dt": datetime(2026, 11, 17, 14, 0), "reason": "FLIP",
     "gross": 600.0, "charges": 120.0}]}
fb = {}
for i, lg in enumerate(live):
    for which in ("entry", "exit"):
        fb[(i, which)] = {"cls": fl.classify(lg, which)[0]}
cal2 = {("2026-11-18", "TMA_V2"): {"live_status": "NOT_LIVE"}}
lines, det = fl.bridge(live, bt, fb, cm, lambda s, d: 1, cal2)
worst = max(abs(v["unexplained"]) for v in lines.values())
check("TC-TRUST-0024", "unexplained is 0 on every day", worst < 0.01, {k: dict(v) for k, v in lines.items()})
k16 = lines[("TMA_V2", "2026-11-16")]
check("TC-TRUST-0024", "matched pair: entry line = −q·(F − P) on a short = (199.75 − 197.20)·65",
      abs(k16["entry_px"] - 2.55 * 65) < 0.01, dict(k16))
check("TC-TRUST-0024", "same exit reason and minute: exit line", abs(k16["exit_px"] - (213.5 - 212.0) * 65) < 0.01, dict(k16))
k17 = lines[("TMA_V2", "2026-11-17")]
check("TC-TRUST-0024", "another strike: contract line", k17["contract"] != 0 and k17["entry_px"] == 0, dict(k17))
check("TC-TRUST-0024", "a day the strategy was not LIVE adds no missed leg", ("TMA_V2", "2026-11-18") not in lines)
v17 = lines[("VET_V1", "2026-11-17")]
check("TC-TRUST-0024", "VET folds its wing: LIVE's wing rides with the short (wing line, no extra)",
      v17["extra"] == 0 and v17["wing"] != 0, dict(v17))

print("TC-TRUST-0025 — kill days: the killed pair and later backtest trades go to the human line")
check("TC-TRUST-0025", "the KILL pair is on the human line", any(d["line"] == "human" and d["status"] == "MATCHED"
                                                                for d in det if d["strategy"] == "VET_V1"), det)
after = [d for d in det if d["strategy"] == "VET_V1" and d["status"] == "MISSED"]
check("TC-TRUST-0025", "a backtest entry after the kill is human, not missed", after and after[0]["line"] == "human", after)
check("TC-TRUST-0025", "human line equals the VET gap that day", abs(v17["human"] + v17["wing"] + v17["charges"] - v17["G"]) < 0.01, dict(v17))

print("TC-TRUST-0027 — the same trade decided at another minute pairs as timing, not as missed + extra")
lv = [L(strategy="VET_V1", symbol="NIFTY26D1525800CE", reason="FLIP", entry_px=120.0, exit_px=50.0,
        entry_dt=datetime(2026, 12, 10, 11, 4), exit_dt=datetime(2026, 12, 11, 12, 24))]
bt3 = {"VET_V1": [{"symbol": "NIFTY26D1525850CE", "direction": "SHORT", "qty": 65, "entry_px": 125.0, "exit_px": 46.0,
                   "entry_dt": datetime(2026, 12, 10, 9, 59), "exit_dt": datetime(2026, 12, 11, 12, 24), "reason": "FLIP",
                   "gross": 5135.0, "charges": 100.0}]}
fb3 = {(0, "entry"): {"cls": "RULE"}, (0, "exit"): {"cls": "RULE"}}
l3, d3 = fl.bridge(lv, bt3, fb3, cm, lambda s, d: 1, {})
check("TC-TRUST-0027", "entries 65 min apart, same exit minute: one TIMING pair",
      [r["status"] for r in d3] == ["TIMING"] and d3[0]["line"] == "timing", [(r["status"], r["line"]) for r in d3])
check("TC-TRUST-0027", "still adds up", all(abs(v["unexplained"]) < 0.01 for v in l3.values()), dict(l3))
far = [dict(lv[0], exit_dt=datetime(2026, 12, 11, 14, 0))]
_, d4 = fl.bridge(far, bt3, fb3, cm, lambda s, d: 1, {})
check("TC-TRUST-0027", "65 min apart with different exits: missed + extra", sorted(r["status"] for r in d4) == ["EXTRA", "MISSED"],
      [r["status"] for r in d4])
tr = [L(strategy="TMA_V2", symbol="NIFTY26N1725300PE", reason="SL", entry_px=150.0, exit_px=168.0,
        entry_dt=datetime(2026, 11, 16, 10, 11), exit_dt=datetime(2026, 11, 16, 11, 16))]
bt5 = {"TMA_V2": [{"symbol": "NIFTY26N1725300PE", "direction": "SHORT", "qty": 65, "entry_px": 150.0, "exit_px": 168.0,
                   "entry_dt": datetime(2026, 11, 16, 10, 11), "exit_dt": datetime(2026, 11, 16, 11, 14), "reason": "SL",
                   "gross": None, "charges": None}]}
_, d5 = fl.bridge(tr, bt5, {(0, "entry"): {"cls": "RULE"}, (0, "exit"): {"cls": "TRIGGER"}}, cm, lambda s, d: 1, {})
check("TC-TRUST-0027", "a stop 2 min after the replay's stop is trigger_px, not path", d5[0]["line"] == "trigger_px", d5[0]["line"])


RULE2 = {(0, "entry"): {"cls": "RULE"}, (0, "exit"): {"cls": "RULE"}, (1, "entry"): {"cls": "RULE"}, (1, "exit"): {"cls": "RULE"}}


def vet_replay(sym, e, x, we, wx, t0, t1, reason="FLIP"):
    """One VET replay row as the app writes it: the short with its wing folded into gross and charges (1 lot)."""
    gs, cs, _ = fl.leg_pnl("SHORT", e, x, 65, cm)
    gw, cw, _ = fl.leg_pnl("LONG", we, wx, 65, cm)
    return {"symbol": sym, "direction": "SHORT", "qty": 65, "entry_px": e, "exit_px": x, "entry_dt": t0,
            "exit_dt": t1, "reason": reason, "gross": round(gs + gw, 2), "charges": round(cs + cw, 2)}


print("TC-TRUST-0028 — VET at 2 and 3 lots: the replay's charges are rebuilt at LIVE's quantity, not scaled")
t0, t1 = datetime(2026, 11, 17, 9, 19), datetime(2026, 11, 17, 12, 19)
for n in (1, 2, 3):
    lv8 = [L(symbol="NIFTY26N1725400PE", entry_px=200.0, exit_px=150.0, qty=65 * n, entry_dt=t0, exit_dt=t1),
           L(symbol="NIFTY26N1724300PE", leg="LONG", direction="LONG", entry_px=4.0, exit_px=2.0, qty=65 * n,
             entry_dt=t0, exit_dt=t1)]
    l8, d8 = fl.bridge(lv8, {"VET_V1": [vet_replay("NIFTY26N1725400PE", 200.0, 150.0, 4.0, 2.0, t0, t1)]}, RULE2, cm,
                       lambda s, d: n, {})
    v8 = l8[("VET_V1", "2026-11-17")]
    check("TC-TRUST-0028", f"identical {n}-lot pair: G 0 and charges line 0", abs(v8["G"]) < 0.05 and abs(v8["charges"]) < 0.05,
          {k: round(v, 2) for k, v in v8.items()})
m0, m1 = datetime(2026, 11, 17, 13, 0), datetime(2026, 11, 17, 14, 30)
rb = vet_replay("NIFTY26N1725000CE", 120.0, 80.0, 4.5, 1.5, m0, m1)
_, d9 = fl.bridge(lv8[:1] + lv8[1:], {"VET_V1": [vet_replay("NIFTY26N1725400PE", 200.0, 150.0, 4.0, 2.0, t0, t1), rb]},
                  RULE2, cm, lambda s, d: 2, {})
mis = [r for r in d9 if r["status"] == "MISSED"]
want = 2 * rb["gross"] - (fl.leg_pnl("SHORT", 120.0, 80.0, 130, cm)[1] + fl.leg_pnl("LONG", 4.5, 1.5, 130, cm)[1])
check("TC-TRUST-0028", "a missed VET trade at 2 lots costs its net at 130 (each leg charged once)",
      mis and abs(mis[0]["bt_net"] - want) < 0.05, (mis and mis[0]["bt_net"], want))

print("TC-TRUST-0029 — roles in pairing: a ₹5.05 VET wing rides with its short; an IC wing at ₹7.50 pairs with the replay's at ₹4.05")
lw = [L(symbol="NIFTY26N1725400PE", entry_px=200.0, exit_px=150.0, entry_dt=t0, exit_dt=t1),
      L(symbol="NIFTY26N1724300PE", leg="LONG", direction="LONG", entry_px=5.05, exit_px=2.0, entry_dt=t0, exit_dt=t1)]
lw_l, lw_d = fl.bridge(lw, {"VET_V1": [vet_replay("NIFTY26N1725400PE", 200.0, 150.0, 5.05, 2.0, t0, t1)]}, RULE2, cm,
                       lambda s, d: 1, {})
check("TC-TRUST-0029", "VET wing at ₹5.05: one MATCHED record, no extra, G 0",
      [r["status"] for r in lw_d] == ["MATCHED"] and abs(lw_l[("VET_V1", "2026-11-17")]["G"]) < 0.05,
      [(r["status"], r["line"]) for r in lw_d])
i0, i1 = datetime(2026, 11, 11, 9, 20), datetime(2026, 11, 11, 15, 15)
lic = [L(strategy="IC_V2", symbol="NIFTY26N1726800CE", leg="L3", direction="LONG", entry_px=7.5, exit_px=3.0,
         reason="EOD", entry_dt=i0, exit_dt=i1)]
bic = {"IC_V2": [{"symbol": "NIFTY26N1727200CE", "direction": "LONG", "qty": 65, "entry_px": 4.05, "exit_px": 2.0,
                  "entry_dt": i0, "exit_dt": i1, "reason": "EOD", "gross": None, "charges": None, "condition": "L3"}]}
_, dic = fl.bridge(lic, bic, RULE2, cm, lambda s, d: 1, {})
check("TC-TRUST-0029", "IC L3 at ₹7.50 vs the replay's L3 at ₹4.05: one DIFF_CONTRACT pair, not missed + extra",
      [r["status"] for r in dic] == ["DIFF_CONTRACT"], [r["status"] for r in dic])

print("TC-TRUST-0030 — G per lot-session: ΣG / Σlots with unequal lots, inside its band; a carry closed after LIVE still counts")
cal30 = {(d, "TMA_V2"): {"live_status": "LIVE", "clean": "Y", "lots": str(n)}
         for d, n in (("2026-11-12", 3), ("2026-11-13", 2), ("2026-11-16", 1), ("2026-11-17", 1), ("2026-11-18", 1))}
cal30[("2026-11-19", "TMA_V2")] = {"live_status": "NOT_LIVE", "clean": "", "lots": ""}
g30 = {"2026-11-12": 4282.0, "2026-11-13": -900.0, "2026-11-16": -120.0, "2026-11-17": 310.0, "2026-11-18": -60.0,
       "2026-11-19": -175.0}
recs30 = [{"strategy": "TMA_V2", "anchor": d, "days": {d}, "amounts": {"path": g}, "live_net": g, "bt_net": 0.0}
          for d, g in g30.items()]
lots30 = (lambda s, d: int(cal30[(d, s)]["lots"]) if cal30.get((d, s), {}).get("lots") else 1)
gt = fl.g_table(recs30, set(), cal30, lots30)["TMA_V2"]["ALL"]
want30 = round(sum(g30.values()) / 8, 1)
check("TC-TRUST-0030", "point = ΣG / Σlots (the 19 Nov carry exit counted in the 18 Nov session)",
      gt["G_per_lot_session"] == want30 and gt["sessions"] == 5 and gt["lot_sessions"] == 8, (gt, want30))
check("TC-TRUST-0030", "the band holds that point", gt["G_lo"] <= gt["G_per_lot_session"] <= gt["G_hi"], gt)

print("TC-TRUST-0031 — another strike: the whole gap is contract, its other exit included (what follows from the strike)")
c0 = datetime(2026, 12, 15, 9, 30)
lc = [L(symbol="NIFTY26D1526000PE", entry_px=150.0, exit_px=120.0, entry_dt=c0, exit_dt=datetime(2026, 12, 15, 11, 4))]
bc = vet_replay("NIFTY26D1526050PE", 160.0, 110.0, 0.0, 0.0, c0, datetime(2026, 12, 15, 10, 14))
bc["gross"], bc["charges"] = round(fl.leg_pnl("SHORT", 160.0, 110.0, 65, cm)[0], 2), round(fl.leg_pnl("SHORT", 160.0, 110.0, 65, cm)[1], 2)
lc_l, lc_d = fl.bridge(lc, {"VET_V1": [bc]}, RULE2, cm, lambda s, d: 1, {})
a31 = lc_d[0]["amounts"]
check("TC-TRUST-0031", "exits 50 min apart: one DIFF_CONTRACT record, all on contract, no path",
      lc_d[0]["status"] == "DIFF_CONTRACT" and abs(a31.get("contract", 0) - (-(160.0 - 150.0) * 65 - (120.0 - 110.0) * 65)) < 0.01
      and not a31.get("path"), a31)
check("TC-TRUST-0031", "still adds up", all(abs(v["unexplained"]) < 0.01 for v in lc_l.values()), dict(lc_l))

print("TC-TRUST-0032 — a hand close of one carried leg does not stop the day; the kill button does")
k0 = datetime(2026, 11, 13, 9, 18)
l32 = [L(strategy="IC_V2", symbol="NIFTY26N1725600CE", reason="NEXT_OPEN", entry_px=80.0, exit_px=95.0,
         entry_dt=datetime(2026, 11, 12, 10, 0), exit_dt=datetime(2026, 11, 13, 9, 16)),
       L(strategy="IC_V2", symbol="NIFTY26N1725700CE", reason="EOD", entry_px=70.0, exit_px=30.0,
         entry_dt=k0, exit_dt=datetime(2026, 11, 13, 15, 15))]
b32 = {"IC_V2": [{"symbol": "NIFTY26N1725700CE", "direction": "SHORT", "qty": 65, "entry_px": 70.0, "exit_px": 30.0,
                  "entry_dt": k0, "exit_dt": datetime(2026, 11, 13, 15, 15), "reason": "EOD", "gross": None, "charges": None},
                 {"symbol": "NIFTY26N1725350PE", "direction": "SHORT", "qty": 65, "entry_px": 60.0, "exit_px": 20.0,
                  "entry_dt": datetime(2026, 11, 13, 11, 0), "exit_dt": datetime(2026, 11, 13, 15, 15), "reason": "EOD",
                  "gross": None, "charges": None}]}
hand = {**RULE2, (0, "exit"): {"cls": "HUMAN", "cause": "hand buy-back 09:16 after the false pre-market BROKER_EXIT (DEF-003)"}}
_, d32 = fl.bridge(l32, b32, hand, cm, lambda s, d: 1, {})
m32 = [r for r in d32 if r["status"] == "MISSED"]
check("TC-TRUST-0032", "after a hand buy-back of a carried leg, a replay trade LIVE did not take is 'missed'",
      m32 and m32[0]["line"] == "missed", [(r["status"], r["line"]) for r in d32])
kill = {**RULE2, (0, "exit"): {"cls": "HUMAN", "cause": "MANUAL"}}
_, d32k = fl.bridge(l32, b32, kill, cm, lambda s, d: 1, {})
m32k = [r for r in d32k if r["status"] == "MISSED"]
check("TC-TRUST-0032", "after the IC kill (MANUAL) the same trade is 'human'", m32k and m32k[0]["line"] == "human",
      [(r["status"], r["line"]) for r in d32k])

print("TC-TRUST-0033 — a hold through a day that is not clean stays out of CLEAN")
cal33 = {("2026-11-13", "VET_V1"): {"live_status": "LIVE", "clean": "Y", "lots": "1"},
         ("2026-11-16", "VET_V1"): {"live_status": "LIVE", "clean": "N", "lots": "1"},
         ("2026-11-17", "VET_V1"): {"live_status": "LIVE", "clean": "Y", "lots": "1"},
         ("2026-11-20", "VET_V1"): {"live_status": "NOT_LIVE", "clean": "", "lots": ""}}
l33 = [L(entry_px=200.0, exit_px=260.0, entry_dt=datetime(2026, 11, 13, 10, 0), exit_dt=datetime(2026, 11, 17, 11, 0))]
b33 = {"VET_V1": [vet_replay("NIFTY26N2025000CE", 100.0, 90.0, 0.0, 0.0, datetime(2026, 11, 20, 10, 0),
                             datetime(2026, 11, 20, 12, 0))]}
_, d33 = fl.bridge(l33, b33, RULE2, cm, lambda s, d: 1, cal33)
g33 = fl.g_table(d33, set(), cal33, lambda s, d: 1)["VET_V1"]
check("TC-TRUST-0033", "the record lists 16 Nov, the day it was held through", d33 and "2026-11-16" in d33[0]["days"],
      d33 and sorted(d33[0]["days"]))
check("TC-TRUST-0033", "ALL keeps it, CLEAN does not", g33["ALL"]["records"] == 1 and g33["CLEAN"]["records"] == 0,
      {v: g33[v]["records"] for v in g33})

print("TC-TRUST-0026 — the whole run: outputs written, inputs untouched")
HOME = ROOT / "home"
HOME.mkdir()
os.environ["HOME"] = str(HOME)
RJ = ROOT / "replay_TMA.json"
RJ.write_text(json.dumps({"result": {"strategy_id": "TMA_V2", "legs": [
    {"symbol": "NIFTY26N1725300PE", "side": "SELL", "type": "PE", "qty": 65, "entry_ts": ep("2026-11-16", "10:11"),
     "exit_ts": ep("2026-11-16", "11:14"), "entry": 197.2, "exit": 213.5, "reason": "XOVER", "synthetic": False},
    {"symbol": "SYN-NIFTY-20261117-23000PE", "side": "BUY", "type": "PE", "qty": 65, "entry_ts": ep("2026-11-16", "10:11"),
     "exit_ts": ep("2026-11-16", "11:14"), "entry": 1.0, "exit": 1.0, "reason": "XOVER", "synthetic": True}]}}))
before = sorted(p.name for p in ROOT.iterdir())
args = SimpleNamespace(export=[str(EXP)], portal=str(POR), tradebook=[str(TB)], days=None, marks=None,
                       replay=[str(RJ)], recorder=str(REC), machine="TEST", era="mac", out=None)
out, summ = fl.run(args)
check("TC-TRUST-0026", "output folder under ~/.scalp-app/trust/study", str(out).startswith(str(HOME / ".scalp-app" / "trust" / "study")), out)
check("TC-TRUST-0026", "six files written", sorted(p.name for p in out.iterdir()) ==
      ["README.md", "days.csv", "fills.csv", "legs.csv", "pairs.csv", "summary.json"], sorted(p.name for p in out.iterdir()))
check("TC-TRUST-0026", "tagged a study", summ["study"] == 1 and summ["era"] == "mac" and summ["config_src"] == "RECONSTRUCTED")
check("TC-TRUST-0026", "S and G present", "TMA_V2" in summ["S"] and "TMA_V2" in summ["G"], list(summ))
check("TC-TRUST-0026", "the recorder is unchanged (opened read-only)", hashlib.sha256(REC.read_bytes()).hexdigest() == REC_SHA)
check("TC-TRUST-0026", "no other file appeared beside the inputs", sorted(p.name for p in ROOT.iterdir()) == before)
dup_out = False
try:
    fl.run(SimpleNamespace(**{**vars(args), "out": str(out)}))
except FileExistsError:
    dup_out = True
check("TC-TRUST-0026", "never overwrites an earlier study folder", dup_out)
bars.close()

import shutil  # noqa: E402
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1)
