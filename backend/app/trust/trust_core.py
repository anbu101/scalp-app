# backend/app/trust/trust_core.py
#
# ── TRUST_BRIDGE_20261217 ── (TD-277, phase P2 of the backtest-trust design TD-273)
# The backtest-trust engine: S (what LIVE pays per unit per fill against the backtest's own price), W (the same
# for wings) and the bridge G (LIVE net − replay net, split into named lines that add up exactly).
# It is the engine of the Mac-month study (TRUST_RESCUE_KIT_20261217, scripts/trust_first_look.py), moved into
# the app unchanged so the evening job (trust_job.py) and the study script run the same code;
# scripts/trust_first_look.py is now a thin command-line wrapper around this module.
# Added here: compute() (the whole calculation from legs, fills, a calendar and replay legs, no files), and
# fills that link by ORDER ID when a leg carries its order ids (the mirror's trade tables do).
# Stdlib only; the recorder is opened read-only.
#
#
# Backtest trust, first look: what LIVE paid per fill against the backtest's own price rule (S), and how
# far LIVE's day net sits from a replay of the same days (G), with kill-button days and early defect days
# kept apart. A STUDY: every row is tagged study=1 and nothing here is a verdict. P2a (trust core) replaces it.
#
# READS (never writes): Analytics → Export CSV(s) of LIVE legs; optionally a legs CSV from the Fleet Monitor
# portal for the days after the export; Zerodha Console tradebook CSV(s); a day calendar CSV; a marks CSV
# (hand-known human / ops closes hidden behind a model reason); replay JSON(s); the recorder's 1-minute
# candles (~/.scalp-app/backtest/recorder/NIFTY.db, opened mode=ro).
# WRITES: one new folder, ~/.scalp-app/trust/study/<stamp>-<machine>/ (or --out; never an existing one):
# fills.csv, legs.csv, days.csv, pairs.csv, summary.json, README.md.
#
#   python3 scripts/trust_first_look.py --export EXPORT.csv [--portal LEGS.csv] [--tradebook TB.csv ...] \
#       [--days CAL.csv] [--marks MARKS.csv] [--replay window_X.json ...] [--machine DHIV_MAC] [--era mac]
#
# THE PRICE RULE (D) — the strategy's own backtest fill, read from the recorder at LIVE's decision minute t
# (the minute the app books; checked against every rule-priced leg of the app's 11 Nov–11 Dec backtest
# exports, 100% equal):
#   VET     entry, FLIP, SIGNAL_EXIT, EXPIRY_EXIT ............ close of the candle stamped t
#   IC      L1..L4 (and N) entries at the entry minute ........ close of the candle stamped t-1
#           L1A/L2A adjustments ............................... open of the candle stamped t (adjust_fill open)
#           NEXT_OPEN, HEDGE_FLAT ............................. open of the candle stamped t
#           EOD, EOD_MTC (booked 15:15) ....................... close of the candle stamped t-1
#   TMA2    entries (booked sig_ts+60) ........................ close of the candle stamped t-1
#           XOVER, MTM_CUT, model EOD (booked 15:14) .......... close of the candle stamped t
#   TSG_V2  every rule-priced side (basket, re-entered short, adjustment and noon buy entries; EOD,
#           MTM_TARGET, MTM_BANK, ADJ_SL / ADJ_TP / ADJ_TRAIL, NOON_TIME) close of the candle stamped t-1
#           (── TRUST_TSG2_20261218 ── the engine decides on a 1-minute close and books the minute the order goes out)
#   BB_V3, SNX_V1  (── SLIP_REPORT_20261229 ──) entry .......... open of the minute after the signal minute
#           planned sales ..................................... open of the minute of the sale (Sphinx: of its fixed minute)
#           (── LIVE_FILL_20261229 ── as their backtests fill now; until then the close of those minutes)
#           a minute without a trade: the next one that has one, as their backtests do (5 minutes for a buy, 15 for a sale)
#           never the price before it; their candles: trust_prices.py
#   EMC_V1  (── EMBER_F_20270101 ──) as those two; its fixed sales are the trap's after 90 minutes and the last one at 15:01
# A missing candle falls back to the latest close within 180 s (STALE); none = NO_REF.
#
# SIGN. c = g·(F − D), g = +1 for a BUY fill and −1 for a SELL fill; c > 0 is a cost. F is the broker
# fill (tradebook) when one links, else the booked price (flag BOOKED). S = Σ q·c / Σ q.
#
# CLASSES. RULE fills are in S (main legs and adjustments) or W (wings, by the leg's own label: IC L3/L4,
# VET LONG/L2, every TMA2 buy; only an unlabelled long falls back to 'bought at ₹5 or less').
# TRIGGER fills (SL, TP, MTC_COST …) are listed, not averaged. HUMAN (kill button, manual square-off,
# a TMA2 'EOD' that is really a kill, marks) and OPS (UNWIND, marks) are kept out of S and get their own
# bridge lines. The kill button books KILL for VET/TSG, MANUAL for IC, and EOD for TMA2.
#
# VIEWS. Every number is given three ways: ALL sessions, EXCL_KILL (sessions of a strategy with a HUMAN
# exit dropped) and CLEAN (only sessions the calendar marks clean, and no HUMAN exit).
#
# BRIDGE (with --replay). G = LIVE net − replay net at LIVE's quantity, split into lines that add up to G
# exactly (days.csv 'unexplained' is the check): missed / extra (a trade only one side took), contract
# (another strike, with all that followed from it, its exit included: often the exit differs because the
# strike does), timing (the same trade decided 3–15 min apart, or the same exit with overlapping holds),
# human / ops (a pair with a HUMAN / OPS side, and replay trades entered after the kill button stopped the
# strategy that day), entry_px, exit_px, trigger_px (same exit within 1 min, 3 for SL/TP), path (another
# exit on the same contract), wing (VET's replay folds the wing into the short; its charges are
# rebuilt at LIVE's quantity) and charges (LOCKED v4). G per lot-session = ΣG / Σlots over the view's
# sessions; its 80% band resamples whole sessions of that same ratio. A record counts in a view only when
# every session it was held through is in the view.
# The replay JSONs come from a read-only run of the app's own parity replay over the window (see the
# TD-273 design doc); the study only reads them.
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
LOT = 65
BANDS = (0.25, 0.50)
WING_MAX = 5.0
GATE = {"S": (30, 10), "W": (20, 8)}
SEED = 20261217
RESAMPLES = 2000
REPO = Path(__file__).resolve().parents[3]
DEFAULT_RECORDER = Path.home() / ".scalp-app" / "backtest" / "recorder" / "NIFTY.db"

HUMAN_REASONS = {"MANUAL", "KILL", "KILL_SWITCH", "MANUAL_EXIT", "SQUAREOFF", "SQUARE_OFF", "USER"}
OPS_REASONS = {"UNWIND"}
TRIGGER_REASONS = {"SL", "TP", "MTC_COST", "MTC_MARKET_OUT", "IV_SL", "IV_SL_HEDGE", "MTM_SL", "GTT_SL",
                   "NOON_SL", "NOON_BE"}                   # ── TRUST_TSG2_20261218 ── the Tigris 2 noon buy's resting stop
OPEN_REASONS = {"RANGE_END_OPEN", "OPEN", "EOR"}
RULE_EXITS = {
    "VET": {"FLIP", "SIGNAL_EXIT", "EXPIRY_EXIT", "EOD", "EXPIRY_FORCE", "ROLL"},
    "IC": {"NEXT_OPEN", "HEDGE_FLAT", "EOD", "EOD_MTC"},
    "TMA": {"XOVER", "MTM_CUT", "EOD", "KICK_TIME"},
    # ── TRUST_TSG2_20261218 ── Tigris 2: closes decided on a 1-minute close
    "TSG": {"EOD", "MTM_TARGET", "MTM_TRAIL", "MTM_BANK", "BANK", "ADJ_SL", "ADJ_TP", "ADJ_TRAIL", "NOON_TIME"},
}
# ── SLIP_REPORT_20261229 ── Beacon and Sphinx. What is not named here (Sphinx's MAKE_ROOM and EOD, STALE, BROKER_FLAT) has no price in the backtest
RULE_EXITS["BB3"] = {"XOVER", "SLOW", "EOD", "WEEKEND"}
RULE_EXITS["SNX"] = {"TIME", "NEXT_MORNING"}
LOTS = {"BB3": 30, "SNX": 25}               # units of a lot; NIFTY = LOT
LOTS_UNTIL = {"SNX": (date(2026, 12, 31), 20)}   # ── SNX_LOT25_20270101 ── the last day a trade was opened with the lot of before
PLAN = {"BB3": 2.0, "SNX": 2.0}             # ₹ a unit an order may cost: what the backtest itself charges (Beacon ₹2, Sphinx 0.0025% of Sensex); others BANDS[1]
# ── EMBER_F_20270101 ── (TD-438) Ember: these are its amounts on NIFTY, lot_in and plan_in below have those on Sensex
RULE_EXITS["EMC"] = {"READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD"}
LOTS["EMC"], PLAN["EMC"] = LOT, 0.25
BUY_WAIT, SELL_WAIT = 5, 16                 # minutes looked at, the planned one included (sphinx_sim, beacon_sim)
T_UPPER_90 = {1: 3.078, 2: 1.886, 3: 1.638, 4: 1.533, 5: 1.476, 6: 1.440, 7: 1.415, 8: 1.397, 9: 1.383,
              10: 1.372, 11: 1.363, 12: 1.356, 13: 1.350, 14: 1.345, 15: 1.341, 16: 1.337, 17: 1.333,
              18: 1.330, 19: 1.328}


def family(sid: str):
    s = (sid or "").upper()
    if s.startswith("VET"):
        return "VET"
    if s.startswith("IC_"):
        return "IC"
    if s.startswith("TMA"):
        return "TMA"
    if s == "TSG_V2":                                      # ── TRUST_TSG2_20261218 ── Tigris 2 only; Tigris (V1) is not bridged
        return "TSG"
    return {"BB_V3": "BB3", "SNX_V1": "SNX", "EMC_V1": "EMC"}.get(s)        # ── SLIP_REPORT_20261229 ── ── EMBER_F_20270101 ──


def lot_units(sid: str, opened=None) -> int:
    """Units of a lot today, or of a trade opened that day."""
    last, before = LOTS_UNTIL.get(family(sid), (None, None))
    return before if opened and last and opened <= last else LOTS.get(family(sid), LOT)


def plan_of(sid: str) -> float:
    return PLAN.get(family(sid), BANDS[1])


# ── EMBER_F_20270101 ── by the contract too: Ember trades NIFTY and Sensex. Sensex contracts of 2027 (the first ends on 7 January) have 25 units a lot
def lot_in(sid: str, sym: str) -> int:
    return lot_units(sid) if family(sid) != "EMC" or not sym.startswith("SENSEX") else 20 if sym[6:8] < "27" else 25


def plan_in(sid: str, sym: str) -> float:
    return 2.0 if family(sid) == "EMC" and sym.startswith("SENSEX") else plan_of(sid)


# ── symbols ──────────────────────────────────────────────────────────────────────────────────────────────
_MON3 = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT",
                                     "NOV", "DEC"], 1)}
_MCODE = {**{str(i): i for i in range(1, 10)}, "O": 10, "N": 11, "D": 12}
_WEEKLY = re.compile(r"^NIFTY(\d{2})([1-9OND])(\d{2})(\d+)(CE|PE)$")
_MONTHLY = re.compile(r"^NIFTY(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d+)(CE|PE)$")


def parse_symbol(sym):
    """NIFTY26N1725750CE -> expiry 2026-11-17, strike 25750, CE. A monthly symbol gives expiry 'YYYY-MM'."""
    s = (sym or "").strip().upper()
    m = _WEEKLY.match(s)
    if m:
        yy, mc, dd, k, typ = m.groups()
        try:
            exp = date(2000 + int(yy), _MCODE[mc], int(dd)).isoformat()
        except ValueError:
            exp = ""
        return {"expiry": exp, "strike": float(k), "opt": typ, "monthly": False}
    m = _MONTHLY.match(s)
    if m:
        yy, mon, k, typ = m.groups()
        return {"expiry": f"{2000 + int(yy)}-{_MON3[mon]:02d}", "strike": float(k), "opt": typ, "monthly": True}
    return {"expiry": "", "strike": 0.0, "opt": "", "monthly": False}


def _minute(dt):
    return dt.replace(second=0, microsecond=0) if dt else None


# ── readers ──────────────────────────────────────────────────────────────────────────────────────────────
def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def read_export(path):
    """Analytics → Export CSV: one dict per closed LIVE leg. Times are the minutes the app booked."""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for i, r in enumerate(csv.DictReader(f)):
            def ts(s):
                s = (s or "").strip()
                return datetime.strptime(s, "%d %b %y at %H:%M") if s else None
            ent, ext = ts(r.get("Entry Time")), ts(r.get("Exit Time"))
            if ent is None:
                continue
            out.append({
                "src": "export", "src_row": i + 2, "strategy": (r.get("Strategy") or "").strip(),
                "group": (r.get("Group") or "").strip(), "leg": (r.get("Leg") or "").strip(),
                "direction": (r.get("Direction") or "").strip().upper(),
                "symbol": (r.get("Symbol") or "").strip().upper(),
                "qty": int(round(float(r.get("Qty") or 0))),
                "entry_px": _num(r.get("Entry")), "exit_px": _num(r.get("Exit")),
                "reason": (r.get("Reason") or "").strip().upper(),
                "entry_dt": ent, "exit_dt": ext, "entry_seen": None, "exit_seen": None})
    return out


def portal_booked_minute(strategy, which, reason, seen):
    """The Fleet Monitor stamps an event when it is sent (a few seconds after the fill). The app books the
    decision minute: VET's last 1-minute candle of the 5-minute bar (≈62–67 s earlier), TMA2's crossover
    candle (≈63–71 s earlier); IC and every entry other than VET's book the minute the order went out."""
    if seen is None:
        return None
    fam = family(strategy)
    lag = 0
    if fam == "VET" and (which == "entry" or reason in RULE_EXITS["VET"]):
        lag = 60
    elif fam == "TMA" and which == "exit" and reason in {"XOVER", "TP", "MTM_CUT"}:
        lag = 60
    elif fam == "TMA" and which == "exit" and reason == "EOD":
        lag = 120
    return _minute(seen - timedelta(seconds=lag))


def read_portal(path):
    """Legs CSV rebuilt from the Fleet Monitor portal's trade events (one row per leg; times to the second,
    when the event was sent). Rows without an entry, an exit or a quantity are skipped."""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for i, r in enumerate(csv.DictReader(f)):
            try:
                en = datetime.fromisoformat((r.get("entry_time") or "").strip())
                ex = datetime.fromisoformat((r.get("exit_time") or "").strip())
            except ValueError:
                continue
            q = _num(r.get("qty"))
            if not q:
                continue
            sid, reason = (r.get("strategy") or "").strip(), (r.get("reason") or "").strip().upper()
            out.append({
                "src": "portal", "src_row": i + 2, "strategy": sid, "group": "", "leg": (r.get("leg") or "").strip(),
                "direction": (r.get("direction") or "").strip().upper(),
                "symbol": (r.get("symbol") or "").strip().upper(), "qty": int(round(q)),
                "entry_px": _num(r.get("entry")), "exit_px": _num(r.get("exit")), "reason": reason,
                "entry_dt": portal_booked_minute(sid, "entry", reason, en),
                "exit_dt": portal_booked_minute(sid, "exit", reason, ex),
                "entry_seen": en, "exit_seen": ex, "sl": _num(r.get("sl")), "tp": _num(r.get("tp"))})
    return out


def merge_legs(export_legs, portal_legs):
    """Export legs win. A portal leg is added only when the export has no leg of the same strategy, contract,
    direction and exit day (the export is a snapshot; the portal covers the days after it)."""
    seen = {(lg["strategy"], lg["symbol"], lg["direction"], lg["exit_dt"].date() if lg["exit_dt"] else None)
            for lg in export_legs}
    cutoff = max((lg["exit_dt"] for lg in export_legs if lg["exit_dt"]), default=None)
    out = list(export_legs)
    for lg in portal_legs:
        k = (lg["strategy"], lg["symbol"], lg["direction"], lg["exit_dt"].date() if lg["exit_dt"] else None)
        if k in seen or (cutoff and lg["exit_dt"] and lg["exit_dt"] <= cutoff):
            continue
        out.append(lg)
    return out


def read_tradebook(path):
    """Zerodha Console F&O tradebook CSV -> fills."""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try:
                dt = datetime.fromisoformat((r.get("order_execution_time") or "").strip().replace("Z", ""))
            except ValueError:
                continue
            out.append({"symbol": (r.get("symbol") or "").strip().upper(),
                        "side": (r.get("trade_type") or "").strip().upper(),
                        "qty": int(round(float(r.get("quantity") or 0))), "px": float(r.get("price") or 0),
                        "order_id": (r.get("order_id") or "").strip(), "ts": dt})
    return out


def read_days(path):
    """Day calendar CSV (day, strategy, live_status, lots, flags, defect_ids, clean, …) -> {(day, sid): row}."""
    if not path:
        return {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {(r["day"], r["strategy"]): r for r in csv.DictReader(f)}


def read_marks(path):
    """Marks CSV (day, strategy, symbol, which, cls, cause): a leg side whose booked reason hides a hand
    close (HUMAN) or an operational event (OPS). -> {(day, sid, symbol, which): (cls, cause)}"""
    if not path:
        return {}
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            out[(r["day"], r["strategy"], r["symbol"].upper(), r["which"])] = (r["cls"].upper(), r.get("cause", ""))
    return out


# ── broker fills ─────────────────────────────────────────────────────────────────────────────────────────
def side_of(direction, which):
    short = direction == "SHORT"
    if which == "entry":
        return "SELL" if short else "BUY"
    return "BUY" if short else "SELL"


def _orders(fills):
    agg = {}
    for f in fills:
        q, v, t = agg.get(f["order_id"], (0, 0.0, f["ts"]))
        agg[f["order_id"]] = (q + f["qty"], v + f["qty"] * f["px"], min(t, f["ts"]))
    return {k: (q, v / q, t) for k, (q, v, t) in agg.items() if q}


def _assign(members, legs, cand, need, dt):
    orders = _orders(cand)
    none = {m: ("NONE", None, None, None) for m in members}
    if not orders:
        return none
    if len(members) == 1:
        (i, which), = members
        pick, q = [], 0
        for oid, (oq, _, ot) in sorted(orders.items(), key=lambda kv: abs((kv[1][2] - dt).total_seconds())):
            if q + oq <= legs[i]["qty"]:
                pick.append(oid)
                q += oq
            if q == legs[i]["qty"]:
                break
        if q != legs[i]["qty"]:
            return none
        px = sum(orders[o][0] * orders[o][1] for o in pick) / q
        return {members[0]: ("ORDER", px, tuple(pick), min(orders[o][2] for o in pick))}
    if len(orders) == len(members) and len(members) <= 6:
        best, best_cost = None, None
        for perm in permutations(list(orders)):
            if not all(orders[o][0] == legs[i]["qty"] for o, (i, _) in zip(perm, members)):
                continue
            cost = sum(abs(orders[o][1] - legs[i][w + "_px"]) for o, (i, w) in zip(perm, members))
            if best_cost is None or cost < best_cost:
                best, best_cost = perm, cost
        if best is not None:
            return {m: ("ORDER", orders[o][1], (o,), orders[o][2]) for o, m in zip(best, members)}
    if sum(o[0] for o in orders.values()) == need:
        px = sum(o[0] * o[1] for o in orders.values()) / need
        return {m: ("POOLED", px, tuple(orders), min(o[2] for o in orders.values())) for m in members}
    return none


def link_fills(legs, fills, before_s=120, after_s=180):
    """Broker price for every leg side. Fills of the same contract and side from before_s before the booked
    minute to after_s after it are candidates; legs sharing a contract, side and minute link as a group."""
    by_key = defaultdict(list)
    for f in fills:
        by_key[(f["symbol"], f["side"])].append(f)
    events = defaultdict(list)
    for i, lg in enumerate(legs):
        for which in ("entry", "exit"):
            if lg.get(which + "_dt") is None or lg.get(which + "_px") is None:
                continue
            events[(lg["symbol"], side_of(lg["direction"], which), lg[which + "_dt"])].append((i, which))
    used, out = set(), {}
    by_oid = defaultdict(list)
    for f in fills:
        if f.get("order_id"):
            by_oid[str(f["order_id"])].append(f)
    for i, lg in enumerate(legs):                       # a leg that names its order links to that order's fills
        for which in ("entry", "exit"):
            oid = str(lg.get(which + "_order_id") or "")
            got = [f for f in by_oid.get(oid, []) if f["symbol"] == lg["symbol"]
                   and f["side"] == side_of(lg["direction"], which) and id(f) not in used] if oid else []
            q = sum(f["qty"] for f in got)
            if got and q == lg["qty"] and lg.get(which + "_dt") is not None:
                out[(i, which)] = {"link": "ORDER_ID", "broker_px": sum(f["qty"] * f["px"] for f in got) / q,
                                   "order_ids": (oid,), "fill_ts": min(f["ts"] for f in got)}
                used.update(id(f) for f in got)
    for key in list(events):
        events[key] = [m for m in events[key] if m not in out]
        if not events[key]:
            del events[key]
    for (sym, side, dt), members in sorted(events.items(), key=lambda kv: kv[0][2]):
        lo, hi = dt - timedelta(seconds=before_s), dt + timedelta(seconds=after_s + 59)
        cand = [f for f in by_key.get((sym, side), []) if lo <= f["ts"] <= hi and id(f) not in used]
        need = sum(legs[i]["qty"] for i, _ in members)
        for (i, which), (link, px, oids, fl) in _assign(members, legs, cand, need, dt).items():
            out[(i, which)] = {"link": link, "broker_px": px, "order_ids": oids, "fill_ts": fl}
            if px is not None:
                used.update(id(f) for f in cand if f["order_id"] in (oids or ()))
    return out


# ── recorder candles ─────────────────────────────────────────────────────────────────────────────────────
class Bars:
    """1-minute candles of one contract-day from the recorder, opened read-only."""

    def __init__(self, path, extra=None):
        self.path = Path(path)
        self.extra = extra or {}                           # ── SLIP_REPORT_20261229 ── trust_prices.gather: contracts of the other indexes
        self.con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        self.cache = {}

    def day(self, sym, d):
        k = (sym, d)
        if sym in self.extra:                              # ── SLIP_REPORT_20261229 ──
            return self.extra[sym].get(d.isoformat()) or {}
        if k not in self.cache:
            d0 = int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())
            self.cache[k] = {r[0]: (r[1], r[2], r[3], r[4]) for r in self.con.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<?",
                (sym, d0, d0 + 86400))}
        return self.cache[k]

    def expiry(self, sym):
        r = self.con.execute("SELECT expiry FROM backtest_candles_1m WHERE tradingsymbol=? LIMIT 1", (sym,)).fetchone()
        return str(r[0])[:10] if r and r[0] else ""

    def close(self):
        self.con.close()


def _epoch(dt):
    return int(dt.replace(tzinfo=IST).timestamp())


def next_traded(bars, sym, t, wait):
    """── SLIP_REPORT_20261229 ── Open (── LIVE_FILL_20261229 ──) of the first minute from t on in which the option traded, `wait`
    minutes looked at."""
    day, ts = bars.day(sym, t.date()), _epoch(t)
    for q in range(wait):
        if ts + 60 * q in day:
            return day[ts + 60 * q][0], "EXACT" if q == 0 else "LATER"
    return None, "NO_REF"


def price_at(bars, sym, t, kind, offset):
    """The rule price: kind 'C' (close) or 'O' (open) of the candle stamped t+offset minutes.
    A missing candle: the latest close strictly before the candle's end within 180 s (STALE)."""
    day = bars.day(sym, t.date())
    ts = _epoch(t) + 60 * offset
    row = day.get(ts)
    if row:
        return (row[0] if kind == "O" else row[3]), "EXACT"
    end = ts + (60 if kind == "C" else 0)
    best = None
    for cts, r in day.items():
        if end - 180 <= cts < end and (best is None or cts > best[0]):
            best = (cts, r[3])
    return (best[1], "STALE") if best else (None, "NO_REF")


# ── classes, roles, rules ────────────────────────────────────────────────────────────────────────────────
WING_LABELS = {"IC": {"L3", "L4"}, "VET": {"LONG", "L2"}, "TSG": {"L3", "L4"}}


def leg_role(lg):
    """MAIN / WING / ADJ from the leg's own label, never its price: LIVE IC L3/L4 are wings and L1A/L2A
    adjustments, VET LONG/L2 wings; every Timberwolf buy is its hedge; the replay's condition says the same
    ('L3', 'L1·ADJ'). Only a long leg with no label falls back to the ₹5 line (WING_MAX)."""
    fam = family(lg.get("strategy"))
    if fam in LOTS:
        return "MAIN"                                      # ── SLIP_REPORT_20261229 ── one bought option, whatever it costs
    lab = str(lg.get("leg") or "").upper()
    cond = str(lg.get("condition") or "").upper()
    if fam == "IC" and ("ADJ" in cond or re.fullmatch(r"L\dA+", lab)):
        return "ADJ"                                       # ── ADJ_PART_FILL_20270102 ── A+: one that was bought in parts (L1A, L1AA)
    if fam == "TSG" and ("ADJ" in lab or "ADJ" in cond or "NOON" in (lab, cond.split("·")[0])):
        return "ADJ"                                       # ── TRUST_TSG2_20261218 ── the adjustment buys and the noon buy
    if lg["direction"] != "LONG":
        return "MAIN"
    if fam == "TMA":
        return "WING"
    if lab and fam in WING_LABELS:
        return "WING" if lab in WING_LABELS[fam] else "MAIN"
    if fam in ("IC", "TSG") and cond.split("·")[0] in ("L3", "L4"):
        return "WING"
    return "WING" if (lg.get("entry_px") or 0) <= WING_MAX else "MAIN"


def tma_eod_is_model(lg, bars=None):
    """A TMA2 'EOD' is the model's expiry-day close only when booked 15:14 on its contract's expiry day;
    otherwise it is the kill button (kill_close books 'EOD' at any time)."""
    t = lg["exit_dt"]
    if t is None or (t.hour, t.minute) != (15, 14):
        return False
    exp = parse_symbol(lg["symbol"])["expiry"]
    if len(exp) != 10 and bars is not None:
        exp = bars.expiry(lg["symbol"])
    return exp == t.date().isoformat()


def classify(lg, which, marks=None, bars=None):
    """RULE / TRIGGER / HUMAN / OPS / UNPRICED / OPEN for one leg side, and the cause."""
    marks = marks or {}
    t = lg.get(which + "_dt")
    k = (t.date().isoformat() if t else "", lg["strategy"], lg["symbol"], which)
    if k in marks:
        return marks[k]
    fam = family(lg["strategy"])
    if which == "entry":
        return ("RULE", "") if fam else ("UNPRICED", "strategy not priced in P0")
    r = lg["reason"]
    if lg.get("exit_px") is None:
        return ("UNPRICED", "no exit price")
    if r in HUMAN_REASONS:
        return ("HUMAN", r)
    if r in OPS_REASONS:
        return ("OPS", r)
    if r in OPEN_REASONS:
        return ("OPEN", r)
    if r in TRIGGER_REASONS:
        return ("TRIGGER", r)
    if fam == "TMA" and r == "EOD" and not tma_eod_is_model(lg, bars):
        return ("HUMAN", "TMA2 EOD outside the model's expiry-day close (kill button)")
    if fam and r in RULE_EXITS[fam]:
        return ("RULE", "")
    if r == "BROKER_EXIT":
        return ("UNPRICED", "BROKER_EXIT without a mark")
    return ("UNPRICED", f"reason {r} has no rule")


def rule_for(lg, which):
    """(kind, offset) of the price rule for a RULE side; None when the side has no rule."""
    fam, r = family(lg["strategy"]), lg["reason"]
    if fam == "VET":
        return ("C", 0)
    if fam == "TMA":
        return ("C", -1) if which == "entry" else ("C", 0)
    if fam in LOTS:                                        # ── SLIP_REPORT_20261229 ── (build_fills looks for the next traded minute)
        return ("O", 0)                                    # ── LIVE_FILL_20261229 ── the moment their backtests fill
    if fam == "TSG":                                       # ── TRUST_TSG2_20261218 ──
        return ("C", -1)
    if fam == "IC":
        if which == "entry":
            return ("O", 0) if leg_role(lg) == "ADJ" else ("C", -1)
        if r in ("NEXT_OPEN", "HEDGE_FLAT"):
            return ("O", 0)
        if r in ("EOD", "EOD_MTC"):
            return ("C", -1)
    return None


# ── fills table ──────────────────────────────────────────────────────────────────────────────────────────
def build_fills(legs, links, bars, marks=None):
    """One row per leg side with F, D, c and its class."""
    rows = []
    for i, lg in enumerate(legs):
        for which in ("entry", "exit"):
            t, px = lg.get(which + "_dt"), lg.get(which + "_px")
            if t is None or px is None:
                continue
            cls, cause = classify(lg, which, marks, bars)
            ln = links.get((i, which)) or {}
            f_px = ln.get("broker_px") if ln.get("broker_px") is not None else px
            flags = [] if ln.get("broker_px") is not None else ["BOOKED"]
            side = side_of(lg["direction"], which)
            g = 1 if side == "BUY" else -1
            d_px, ref = None, ""
            rule = rule_for(lg, which) if cls == "RULE" else None
            if cls == "RULE" and rule is None:
                cls, cause = "UNPRICED", "no rule"
            if rule and family(lg["strategy"]) in LOTS:    # ── SLIP_REPORT_20261229 ──
                d_px, ref = next_traded(bars, lg["symbol"], lg.get(which + "_rule_dt") or t, BUY_WAIT if which == "entry" else SELL_WAIT)
                if d_px is None:
                    flags.append("NO_REF")
            elif rule:
                d_px, ref = price_at(bars, lg["symbol"], t, *rule)
                if d_px is None:
                    flags.append("NO_REF")
            c = round(g * (f_px - d_px), 4) if d_px is not None else None
            rows.append({
                "leg_i": i, "strategy": lg["strategy"], "day": t.date().isoformat(), "minute": t.strftime("%H:%M"),
                "symbol": lg["symbol"], "leg": lg["leg"], "role": leg_role(lg), "which": which, "side": side,
                "qty": lg["qty"], "reason": lg["reason"] if which == "exit" else "ENTRY", "cls": cls, "cause": cause,
                "booked_px": px, "broker_px": ln.get("broker_px"), "link": ln.get("link", "NONE"),
                "order_ids": "|".join(ln.get("order_ids") or ()), "F": f_px,
                "rule": f"{rule[0]}@t{rule[1]:+d}" if rule else "", "D": d_px, "ref": ref, "c": c,
                "cost_rs": round(c * lg["qty"], 2) if c is not None else None,
                "flags": ";".join(flags), "src": lg["src"]})
    return rows


# ── day flags and views ──────────────────────────────────────────────────────────────────────────────────
def human_days(fills):
    """{(day, sid)} where the strategy had a HUMAN exit."""
    return {(f["day"], f["strategy"]) for f in fills if f["which"] == "exit" and f["cls"] == "HUMAN"}


def in_view(view, day, sid, kills, cal):
    if view == "ALL":
        return True
    if (day, sid) in kills:
        return False
    if view == "EXCL_KILL":
        return True
    row = cal.get((day, sid))
    return bool(row) and row.get("clean", "").upper() == "Y"


VIEWS = ("ALL", "EXCL_KILL", "CLEAN")


# ── statistics ───────────────────────────────────────────────────────────────────────────────────────────
def weighted(rows):
    q = sum(r["qty"] for r in rows)
    return (sum(r["c"] * r["qty"] for r in rows) / q) if q else None


def bootstrap(rows, key="day", seed=SEED, n=RESAMPLES):
    """80% session-block bootstrap of the qty-weighted mean c; half-widths widened while k < 20."""
    by = defaultdict(list)
    for r in rows:
        by[r[key]].append(r)
    days = sorted(by)
    k = len(days)
    point = weighted(rows)
    if k < 2 or point is None:
        return point, None, None
    rng = random.Random(seed)
    stats = []
    for _ in range(n):
        pick = [r for _ in range(k) for r in by[days[rng.randrange(k)]]]
        stats.append(weighted(pick))
    stats.sort()
    lo, hi = stats[int(0.10 * n)], stats[int(0.90 * n) - 1]
    if k < 20:
        w = T_UPPER_90.get(k - 1, 1.325) / 1.2816 * math.sqrt(k / (k - 1))
        lo, hi = point - (point - lo) * w, point + (hi - point) * w
    return point, lo, hi


def band_text(point, lo, hi, n, k, gate, bands=BANDS):
    if point is None:
        return "no fills"
    if n < gate[0] or k < gate[1]:
        return f"early: n {n}/{gate[0]}, sessions {k}/{gate[1]}"
    if hi is not None and hi <= bands[0]:
        return f"below ₹{bands[0]:.2f}"
    if lo is not None and lo > bands[1]:
        return f"above ₹{bands[1]:.2f}"
    if hi is not None and hi <= bands[1]:
        return f"below ₹{bands[1]:.2f}"
    return f"not clear of ₹{bands[1]:.2f}"


def s_table(fills, kills, cal):
    """S (main + adjustments) and W (wings) per strategy and view."""
    out = {}
    sids = sorted({f["strategy"] for f in fills if family(f["strategy"])})
    for sid in sids:
        out[sid] = {}
        for view in VIEWS:
            v = {}
            for metric, roles in (("S", ("MAIN", "ADJ")), ("W", ("WING",))):
                rows = [f for f in fills if f["strategy"] == sid and f["cls"] == "RULE" and f["role"] in roles
                        and f["c"] is not None and in_view(view, f["day"], sid, kills, cal)]
                point, lo, hi = bootstrap(rows)
                n, k = len(rows), len({r["day"] for r in rows})
                # ── EMBER_F_20270101 ── the allowance of a unit and the units of a lot over these orders (Ember's differ by the index)
                units = sum(r["qty"] for r in rows)
                plan = sum(r["qty"] * plan_in(sid, r["symbol"]) for r in rows) / units if units else plan_of(sid)
                lot = units / sum(r["qty"] / lot_in(sid, r["symbol"]) for r in rows) if units else lot_units(sid)
                v[metric] = {"value": _r(point), "lo": _r(lo), "hi": _r(hi), "n": n, "sessions": k,
                             "rupees": round(sum(r["c"] * r["qty"] for r in rows), 2),
                             "median": _r(_median([r["c"] for r in rows])),
                             "booked_share": _r(sum(1 for r in rows if "BOOKED" in r["flags"]) / n) if n else None,
                             "plan": _r(plan, 4), "lot": _r(lot, 4),
                             "read": band_text(point, lo, hi, n, k, GATE[metric], (plan / 2, plan))}
            allx = [f for f in fills if f["strategy"] == sid and in_view(view, f["day"], sid, kills, cal)]
            v["excluded"] = {c: sum(1 for f in allx if f["cls"] == c)
                             for c in ("TRIGGER", "HUMAN", "OPS", "UNPRICED", "OPEN")}
            v["no_ref"] = sum(1 for f in allx if "NO_REF" in f["flags"])
            out[sid][view] = v
    return out


def _r(x, nd=3):
    return None if x is None else round(x, nd)


def _median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


# ── charges and leg P&L ──────────────────────────────────────────────────────────────────────────────────
def _charges_mod():
    """LOCKED v4 charges (the app's own model)."""
    from app.backtest.charges import charges_model
    return charges_model


def leg_pnl(direction, entry, exit_, qty, cm, symbol=""):
    """Gross, LOCKED v4 charges and net of one closed leg (both sides charged the same way)."""
    fn = cm.charges_for_short_trade if direction == "SHORT" else cm.charges_for_long_trade
    kw = {"exchange": "BSE"} if str(symbol).startswith("SENSEX") else {}      # ── SLIP_REPORT_20261229 ──
    r = fn(entry_price=float(entry), exit_price=float(exit_), qty=int(qty), **kw)
    sgn = -1 if direction == "SHORT" else 1
    gross = sgn * (float(exit_) - float(entry)) * int(qty)
    return round(gross, 2), round(r.total_charges, 2), round(gross - r.total_charges, 2)


# ── replay legs and the bridge (G) ───────────────────────────────────────────────────────────────────────
def read_replay(paths):
    """Replay JSON(s) (result.strategy_id, result.legs[] with symbol, side, type, qty, entry_ts, exit_ts,
    entry, exit, reason, synthetic, gross, charges). -> {sid: [legs]}, runner minute stamps as IST datetimes.
    Synthetic contracts (SYN-…) never pair and are dropped."""
    out = defaultdict(list)
    for p in paths or ():
        d = json.loads(Path(p).read_text())
        res = d.get("result", d)
        sid = res.get("strategy_id")
        for lg in res.get("legs", []):
            if lg.get("synthetic") or str(lg.get("symbol", "")).startswith("SYN"):
                continue
            ent = datetime.fromtimestamp(int(lg["entry_ts"]), IST).replace(tzinfo=None)
            ext = datetime.fromtimestamp(int(lg["exit_ts"]), IST).replace(tzinfo=None) if lg.get("exit_ts") else None
            side = str(lg.get("side") or lg.get("direction_raw") or "").upper()
            out[sid].append({"strategy": sid, "symbol": lg["symbol"].upper(),
                             "direction": "SHORT" if side == "SELL" else "LONG",
                             "qty": int(lg.get("qty") or LOT), "entry_px": float(lg["entry"]),
                             "exit_px": float(lg["exit"]) if lg.get("exit") is not None else None,
                             "entry_dt": ent, "exit_dt": ext, "reason": str(lg.get("reason") or "").upper(),
                             "gross": _num(lg.get("gross")), "charges": _num(lg.get("charges")),
                             "condition": lg.get("condition", "")})
    return out


def pair_legs(live, bt, tol_s=180, timing_s=900):
    """Pairs a LIVE leg with a backtest leg of the same direction, option type and role: entries within tol_s
    on the same contract (MATCHED), else another strike (DIFF_CONTRACT); then TIMING, the same trade decided at
    another minute: entries up to timing_s apart, or exits within 3 min with overlapping holds."""
    pairs, used_b, used_l = [], set(), set()
    for status, lim, same in (("MATCHED", tol_s, True), ("DIFF_CONTRACT", tol_s, False), ("TIMING", timing_s, False)):
        for li, L in enumerate(live):
            if li in used_l:
                continue
            best = None
            for bi, B in enumerate(bt):
                if bi in used_b or B["direction"] != L["direction"]:
                    continue
                if parse_symbol(B["symbol"])["opt"] != parse_symbol(L["symbol"])["opt"]:
                    continue
                if leg_role({**B, "strategy": B.get("strategy") or L["strategy"]}) != leg_role(L):
                    continue
                dt = abs((B["entry_dt"] - L["entry_dt"]).total_seconds())
                if same and B["symbol"] != L["symbol"]:
                    continue
                if dt > lim and not (status == "TIMING" and _same_exit_overlap(L, B)):
                    continue
                key = (dt, abs(parse_symbol(B["symbol"])["strike"] - parse_symbol(L["symbol"])["strike"]))
                if best is None or key < best[0]:
                    best = (key, bi)
            if best:
                used_b.add(best[1])
                used_l.add(li)
                pairs.append((li, best[1], status))
    # ── ADJ_PART_FILL_20270102 ── an adjustment that was bought in parts (L1A, L1AA) is one purchase in the backtest: every part meets that one
    part = {i: m.group(1) for i, L in enumerate(live) if family(L.get("strategy")) == "IC" and (m := re.fullmatch(r"(L\d)A+", str(L.get("leg") or "").upper()))}
    for li in [i for i in part if i not in used_l]:
        L = live[li]
        mate = next((p for p in pairs if part.get(p[0]) == part[li] and live[p[0]]["symbol"] == L["symbol"] and live[p[0]]["strategy"] == L["strategy"]
                     and live[p[0]]["entry_dt"].date() == L["entry_dt"].date()), None)
        if mate:
            used_l.add(li)
            pairs.append((li, mate[1], mate[2]))
    return pairs, [i for i in range(len(live)) if i not in used_l], [i for i in range(len(bt)) if i not in used_b]


def _same_exit_overlap(L, B, exit_s=180):
    """The same trade decided at another minute: exits within exit_s and the two holds overlap."""
    if not (L["exit_dt"] and B["exit_dt"]):
        return False
    return (abs((L["exit_dt"] - B["exit_dt"]).total_seconds()) <= exit_s
            and L["entry_dt"] < B["exit_dt"] and B["entry_dt"] < L["exit_dt"])


def _live_ok(cal, sid, day):
    row = cal.get((day, sid))
    return True if not row else str(row.get("live_status", "")).upper().startswith("LIVE")


def _d(dt):
    return dt.date().isoformat() if dt else None


def bridge(live_legs, bt_legs, fills_by_side, cm, lots_of, cal=None, era_end=None):
    """The live-vs-replay bridge. Returns (lines, records): lines[(sid, anchor day)][line] in ₹, and one record
    per pair or unpaired leg with its amounts, its anchor (the later exit day) and every day it touched.

    A pair goes to one line: human / ops (a HUMAN or OPS side); contract (another strike, with what followed
    from it, its exit included); timing (entries 3–15 min apart); otherwise entry_px + exit_px (same exit reason within a minute), trigger_px (the same for SL/TP-type
    exits within 3 min) or path (another exit, or the same one at another time). Backtest legs LIVE never
    took: 'missed' at that day's LIVE lots, 'human' when entered after the kill button (or a mark that says
    the strategy was stopped) that day, never after a hand close of one leg; 'ops' beside a LIVE leg an ops event
    cut short. LIVE legs with no backtest leg: 'extra' ('human' / 'ops' when a person or an ops event ended or
    caused them). When the backtest folds the wing into the short (VET), LIVE's wing rides with its short and
    the difference is 'wing'. Charges: LOCKED v4 both sides (the backtest's own figure when it folds a wing).
    Backtest legs still open after the era's last LIVE day stay out (OPEN_BT)."""
    cal = cal or {}
    recs = []
    by_sid = defaultdict(list)
    for i, L in enumerate(live_legs):
        if L["exit_dt"] is not None and L["exit_px"] is not None and L["entry_px"] is not None and family(L["strategy"]):
            by_sid[L["strategy"]].append(i)

    def cls(gi, which):
        return (fills_by_side.get((gi, which)) or {}).get("cls", "")

    def stopped(gi):
        """A HUMAN exit that stopped the strategy for the day: the kill button (KILL, IC MANUAL, a TMA2 EOD
        outside the model's close) or a mark whose cause says kill/stop; a hand close of one leg is not."""
        f = fills_by_side.get((gi, "exit")) or {}
        if f.get("cls") != "HUMAN":
            return False
        cause = str(f.get("cause") or "").upper()
        if "cause" not in f:
            return True
        return (cause in HUMAN_REASONS or "KILL" in cause or "STOP" in cause)

    stop_at, ops_min = {}, set()
    for i, L in enumerate(live_legs):
        if stopped(i) and L["exit_dt"]:
            k = (_d(L["exit_dt"]), L["strategy"])
            stop_at[k] = min(stop_at.get(k, L["exit_dt"]), L["exit_dt"])
        if "OPS" in (cls(i, "entry"), cls(i, "exit")) and L["entry_dt"]:
            ops_min.add((L["strategy"], L["entry_dt"]))
    for sid, idxs in by_sid.items():
        if not bt_legs.get(sid):
            continue
        end = era_end or max(live_legs[i]["exit_dt"] for i in idxs).date()
        bt_all = [b for b in bt_legs[sid] if b["entry_dt"].date() <= end and _live_ok(cal, sid, _d(b["entry_dt"]))]
        is_open = [b["exit_dt"] is None or b["exit_px"] is None or b["reason"] in OPEN_REASONS
                   or b["exit_dt"].date() > end for b in bt_all]
        fold = not any(b["direction"] == "LONG" for b in bt_legs[sid])
        wings_of = defaultdict(list)
        mains = list(idxs)
        if fold:
            mains = [i for i in idxs if leg_role(live_legs[i]) != "WING"]
            for i in idxs:
                if leg_role(live_legs[i]) == "WING":
                    W = live_legs[i]
                    host = next((m for m in mains if live_legs[m]["entry_dt"] == W["entry_dt"]
                                 and live_legs[m]["exit_dt"] == W["exit_dt"]), None)
                    wings_of[host].append(i)
        live = [live_legs[i] for i in mains]

        def live_side(gi):
            L = live_legs[gi]
            g_, c_, _ = leg_pnl(L["direction"], L["entry_px"], L["exit_px"], L["qty"], cm)
            wg = wc = 0.0
            for wi in wings_of.get(gi, ()):
                W = live_legs[wi]
                g2, c2, _ = leg_pnl(W["direction"], W["entry_px"], W["exit_px"], W["qty"], cm)
                wg, wc = wg + g2, wc + c2
            return g_, c_, wg, wc

        flat = getattr(cm, "BROKERAGE", 40.0) * (1 + getattr(cm, "GST", 0.18))   # LOCKED v4: per leg, any qty

        def bt_side(B, q):
            s_ = q / (B["qty"] or LOT)
            g_, c_, _ = leg_pnl(B["direction"], B["entry_px"], B["exit_px"], q, cm)
            if fold and B.get("gross") is not None:
                # the replay's figures are for its own qty and include the folded wing: its gross scales with
                # qty; its charges do not (the flat brokerage is once per leg), so the short is re-charged at q
                # and the wing keeps one flat brokerage plus its turnover part scaled
                wc1 = (B.get("charges") or 0.0) - leg_pnl(B["direction"], B["entry_px"], B["exit_px"],
                                                          B["qty"] or LOT, cm)[1]
                wc = flat + (wc1 - flat) * s_ if wc1 > flat / 2 else 0.0
                return B["gross"] * s_, c_ + wc
            return g_, c_

        pairs, extra, missed = pair_legs(live, bt_all)
        for li, bi, status in pairs:
            L, B, gi = live[li], bt_all[bi], mains[li]
            q = L["qty"]
            base = {"strategy": sid, "status": status, "live_symbol": L["symbol"], "bt_symbol": B["symbol"],
                    "live_entry": L["entry_dt"].isoformat(sep=" "), "bt_entry": B["entry_dt"].isoformat(sep=" "),
                    "live_exit": L["exit_dt"].isoformat(sep=" "), "live_reason": L["reason"],
                    "bt_reason": B["reason"], "qty": q}
            if is_open[bi]:
                recs.append({**base, "status": "OPEN_BT", "line": "open_bt", "anchor": _d(L["exit_dt"]),
                             "days": {_d(L["entry_dt"]), _d(L["exit_dt"])}, "amounts": {}, "live_net": 0.0, "bt_net": 0.0})
                continue
            lg_, lc, wg, wc = live_side(gi)
            bg, bc = bt_side(B, q)
            bmain = (-1 if B["direction"] == "SHORT" else 1) * (B["exit_px"] - B["entry_px"]) * q
            live_net, bt_net = lg_ + wg - lc - wc, bg - bc
            amt = defaultdict(float)
            amt["charges"] += -(lc + wc - bc)
            if fold:
                amt["wing"] += wg - (bg - bmain)
            gsgn = 1 if L["direction"] == "LONG" else -1
            e_part = gsgn * (B["entry_px"] - L["entry_px"]) * q      # = −q·c_entry against the paired price
            x_part = gsgn * (L["exit_px"] - B["exit_px"]) * q        # = −q·c_exit against the paired price
            if "HUMAN" in (cls(gi, "exit"), cls(gi, "entry")):
                line = "human"
            elif "OPS" in (cls(gi, "exit"), cls(gi, "entry")):
                line = "ops"
            elif status == "DIFF_CONTRACT":
                # another strike, with all that followed from it: its exit often differs because the strike
                # does (a TP one strike reaches and the other never can), so no part is split off as path
                line = "contract"
            elif status == "TIMING":
                line = "timing"
            else:
                line = None
            if line:
                amt[line] += e_part + x_part
            else:
                amt["entry_px"] += e_part
                trig = L["reason"] in TRIGGER_REASONS
                same_exit = (L["reason"] == B["reason"]
                             and abs((L["exit_dt"] - B["exit_dt"]).total_seconds()) <= (180 if trig else 60))
                line = ("trigger_px" if trig else "exit_px") if same_exit else "path"
                amt[line] += x_part
            recs.append({**base, "line": line, "anchor": max(_d(L["exit_dt"]), _d(B["exit_dt"])),
                         "days": {_d(L["entry_dt"]), _d(L["exit_dt"]), _d(B["entry_dt"]), _d(B["exit_dt"])},
                         "bt_exit": B["exit_dt"].isoformat(sep=" "), "live_entry_px": L["entry_px"],
                         "bt_entry_px": B["entry_px"], "live_exit_px": L["exit_px"], "bt_exit_px": B["exit_px"],
                         "amounts": dict(amt), "live_net": live_net, "bt_net": bt_net})
        for li in extra:
            L, gi = live[li], mains[li]
            lg_, lc, wg, wc = live_side(gi)
            ln = lg_ + wg - lc - wc
            c_e, c_x = cls(gi, "entry"), cls(gi, "exit")
            line = "human" if c_x == "HUMAN" else "ops" if "OPS" in (c_e, c_x) else "extra"
            recs.append({"strategy": sid, "status": "EXTRA", "line": line, "anchor": _d(L["exit_dt"]),
                         "days": {_d(L["entry_dt"]), _d(L["exit_dt"])}, "live_symbol": L["symbol"],
                         "live_entry": L["entry_dt"].isoformat(sep=" "), "live_exit": L["exit_dt"].isoformat(sep=" "),
                         "live_reason": L["reason"], "qty": L["qty"], "amounts": {line: ln}, "live_net": ln, "bt_net": 0.0})
        for wi in wings_of.get(None, ()):
            W = live_legs[wi]
            ln = leg_pnl(W["direction"], W["entry_px"], W["exit_px"], W["qty"], cm)[2]
            recs.append({"strategy": sid, "status": "EXTRA", "line": "extra", "anchor": _d(W["exit_dt"]),
                         "days": {_d(W["entry_dt"]), _d(W["exit_dt"])}, "live_symbol": W["symbol"],
                         "live_reason": W["reason"], "qty": W["qty"], "amounts": {"extra": ln}, "live_net": ln, "bt_net": 0.0})
        for bi in missed:
            B = bt_all[bi]
            if is_open[bi]:
                continue
            eday = _d(B["entry_dt"])
            q = B["qty"] * max(1, lots_of(sid, eday))
            bg, bc = bt_side(B, q)
            bn = bg - bc
            stop = stop_at.get((eday, sid))
            line = ("human" if stop is not None and B["entry_dt"] >= stop
                    else "ops" if (sid, B["entry_dt"]) in ops_min else "missed")
            row = cal.get((eday, sid), {})
            recs.append({"strategy": sid, "status": "MISSED", "line": line, "anchor": _d(B["exit_dt"]),
                         "days": {eday, _d(B["exit_dt"])}, "bt_symbol": B["symbol"],
                         "bt_entry": B["entry_dt"].isoformat(sep=" "), "bt_exit": B["exit_dt"].isoformat(sep=" "),
                         "bt_reason": B["reason"], "qty": q, "amounts": {line: -bn}, "live_net": 0.0, "bt_net": bn,
                         "day_flags": row.get("flags", ""), "defect_ids": row.get("defect_ids", "")})
    cal_days = defaultdict(set)
    for (d, s_) in cal:
        cal_days[s_].add(d)
    for r in recs:   # every session the record was held through, not only its end days (views judge them all)
        ends = sorted(d for d in r["days"] if d)
        if ends:
            r["days"] = set(ends) | {d for d in cal_days.get(r["strategy"], ()) if ends[0] <= d <= ends[-1]}
    lines = defaultdict(lambda: defaultdict(float))
    for r in recs:
        k = (r["strategy"], r["anchor"])
        lines[k]["live_net"] += r["live_net"]
        lines[k]["bt_net"] += r["bt_net"]
        for x, v in r["amounts"].items():
            lines[k][x] += v
    for k, v in lines.items():
        v["G"] = v["live_net"] - v["bt_net"]
        v["unexplained"] = v["G"] - sum(v[x] for x in LINES)
    return lines, recs


LINES = ("missed", "extra", "contract", "timing", "human", "ops", "entry_px", "exit_px", "trigger_px", "path",
         "wing", "charges")


def live_days(cal, sid, first, last):
    """Sessions the strategy was LIVE (calendar), first..last."""
    return sorted(d for (d, s), row in cal.items() if s == sid and first <= d <= last
                  and str(row.get("live_status", "")).upper().startswith("LIVE"))


def g_table(recs, kills, cal, lots_of):
    """G per lot-session and the bridge lines per strategy and view. A record counts in a view only when every
    day it touched is in the view (a pair entered on a defect day stays out of CLEAN even if it closed on a
    clean one). The lot-sessions are the calendar's LIVE sessions in the view (all of them when no calendar)."""
    out = {}
    for sid in sorted({r["strategy"] for r in recs}):
        mine = [r for r in recs if r["strategy"] == sid]
        first = min(d for r in mine for d in r["days"] if d)
        last = max(r["anchor"] for r in mine)
        out[sid] = {}
        for view in VIEWS:
            keep = [r for r in mine if all(in_view(view, d, sid, kills, cal) for d in r["days"] if d)]
            days = live_days(cal, sid, first, last) or sorted({r["anchor"] for r in mine})
            days = [d for d in days if in_view(view, d, sid, kills, cal)]
            lots = sum(max(1, lots_of(sid, d)) for d in days)
            tot = {x: round(sum(r["amounts"].get(x, 0.0) for r in keep), 2) for x in LINES}
            tot["live_net"] = round(sum(r["live_net"] for r in keep), 2)
            tot["bt_net"] = round(sum(r["bt_net"] for r in keep), 2)
            tot["G"] = round(tot["live_net"] - tot["bt_net"], 2)
            # each record's G goes to its anchor session; one that ends on a day outside the sessions (a carry
            # closed after the strategy left LIVE) goes to the last session before it, so nothing drops out
            per_day = defaultdict(float)
            for r in keep:
                if days:
                    a = r["anchor"]
                    b = a if a in days else (max((d for d in days if d <= a), default=None) or min(days))
                    per_day[b] += r["live_net"] - r["bt_net"]
            g_l = [(per_day.get(d, 0.0), max(1, lots_of(sid, d))) for d in days]
            point, lo, hi = _boot_ratio(g_l)
            out[sid][view] = {"sessions": len(days), "lot_sessions": lots, "records": len(keep), **tot,
                              "G_per_lot_session": _r(point, 1), "G_lo": _r(lo, 1), "G_hi": _r(hi, 1)}
    return out


def _boot_ratio(g_l, seed=SEED, n=RESAMPLES):
    """G per lot-session = ΣG / Σlots over the sessions, and its 80% band from resampling whole sessions
    (the same statistic), widened around that point while fewer than 20 sessions."""
    k = len(g_l)
    tl = sum(x[1] for x in g_l)
    point = sum(x[0] for x in g_l) / tl if tl else None
    if k < 2 or point is None:
        return point, None, None
    rng = random.Random(seed)
    ms = []
    for _ in range(n):
        pick = [g_l[rng.randrange(k)] for _ in range(k)]
        ms.append(sum(x[0] for x in pick) / sum(x[1] for x in pick))
    ms.sort()
    lo, hi = ms[int(0.10 * n)], ms[int(0.90 * n) - 1]
    if k < 20:
        w = T_UPPER_90.get(k - 1, 1.325) / 1.2816 * math.sqrt(k / (k - 1))
        lo, hi = point - (point - lo) * w, point + (hi - point) * w
    return point, lo, hi


# ── output ───────────────────────────────────────────────────────────────────────────────────────────────
def write_csv(path, rows):
    if not rows:
        Path(path).write_text("")
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def default_out(machine):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path.home() / ".scalp-app" / "trust" / "study" / f"{stamp}-{machine}"


def compute(legs, fills, cal, marks, bt_by_sid, recorder, tag, calib=None, replay_files=0, prices=None):
    """The whole calculation, no files written: legs (LIVE, the readers' shape), broker fills, the day
    calendar, marks and the replay's legs per strategy -> {"summary", "fills", "legs", "days", "pairs"}."""
    links = link_fills(legs, fills) if fills else {}
    bars = Bars(recorder, prices)
    try:
        frows = build_fills(legs, links, bars, marks)
    finally:
        bars.close()
    kills = human_days(frows)
    cm = _charges_mod()
    lots = lots_by_day(legs)

    def lots_of(sid, d):
        row = cal.get((d, sid))
        try:
            return int(str(row.get("lots", "")).strip().rstrip("?")) if row else lots.get((sid, d), 1)
        except ValueError:
            return lots.get((sid, d), 1)

    fills_by_side = {(f["leg_i"], f["which"]): f for f in frows}
    lines, detail = bridge(legs, bt_by_sid, fills_by_side, cm, lots_of, cal)
    detail_rows = [{**{k: v for k, v in r.items() if k not in ("days", "amounts")},
                    "days": ";".join(sorted(d for d in r["days"] if d)),
                    **{x: round(r["amounts"].get(x, 0.0), 2) for x in LINES},
                    "live_net": round(r["live_net"], 2), "bt_net": round(r["bt_net"], 2),
                    "gap": round(r["live_net"] - r["bt_net"], 2)} for r in detail]
    leg_rows = []
    for i, lg in enumerate(legs):
        g, c, n = (leg_pnl(lg["direction"], lg["entry_px"], lg["exit_px"], lg["qty"], cm, lg["symbol"])
                   if lg["exit_px"] is not None and lg["entry_px"] is not None else (None, None, None))
        leg_rows.append({**tag, "i": i, "src": lg["src"], "src_row": lg["src_row"], "strategy": lg["strategy"],
                         "leg": lg["leg"], "symbol": lg["symbol"], "direction": lg["direction"], "qty": lg["qty"],
                         "entry": lg["entry_dt"].isoformat(sep=" ") if lg["entry_dt"] else "",
                         "exit": lg["exit_dt"].isoformat(sep=" ") if lg["exit_dt"] else "",
                         "entry_px": lg["entry_px"], "exit_px": lg["exit_px"], "reason": lg["reason"],
                         "gross": g, "charges": c, "net": n})
    day_rows = []
    for (sid, d) in sorted({(f["strategy"], f["day"]) for f in frows} | set(lines)):
        v = lines.get((sid, d), {})
        row = cal.get((d, sid), {})
        day_rows.append({**tag, "strategy": sid, "day": d, "lots": lots_of(sid, d),
                         "human_exit": (d, sid) in kills, "clean": row.get("clean", ""),
                         "flags": row.get("flags", ""), "defect_ids": row.get("defect_ids", ""),
                         **{x: round(v.get(x, 0.0), 2) for x in ("live_net", "bt_net", "G") + LINES + ("unexplained",)}})
    summary = {**tag, "generated": datetime.now().isoformat(timespec="seconds"),
               "inputs": {"export_legs": sum(1 for lg in legs if lg["src"] == "export"),
                          "portal_legs": sum(1 for lg in legs if lg["src"] == "portal"),
                          "mirror_legs": sum(1 for lg in legs if lg["src"] == "mirror"),
                          "tradebook_fills": len(fills),
                          "linked_sides": sum(1 for v in links.values() if v.get("broker_px") is not None),
                          "replay_files": replay_files},
               "portal_calibration": calib or {},
               "kill_days": sorted(f"{d} {s}" for d, s in kills),
               "S": s_table(frows, kills, cal),
               "G": g_table(detail, kills, cal, lots_of) if detail else {},
               "rule": "c = g·(F − D), g = +1 BUY / −1 SELL; positive = cost. S = Σq·c/Σq.",
               "views": {"ALL": "every session", "EXCL_KILL": "sessions with a HUMAN exit of that strategy dropped",
                         "CLEAN": "calendar clean=Y and no HUMAN exit"}}
    return {"summary": summary, "fills": [{**tag, **{k: v for k, v in f.items() if k != "leg_i"}} for f in frows],
            "legs": leg_rows, "days": day_rows, "pairs": [{**tag, **r} for r in detail_rows]}


def run(args):
    legs = []
    for p in args.export or ():
        legs.extend(read_export(p))
    portal = read_portal(args.portal) if args.portal else []
    calib = portal_calibration(legs, portal)
    legs = merge_legs(legs, portal)
    fills = []
    for p in args.tradebook or ():
        fills.extend(read_tradebook(p))
    out = Path(args.out) if args.out else default_out(args.machine)
    tag = {"era": args.era, "machine": args.machine, "study": 1, "config_src": "RECONSTRUCTED"}
    res = compute(legs, fills, read_days(args.days), read_marks(args.marks), read_replay(args.replay),
                  args.recorder, tag, calib, len(args.replay or ()))
    out.mkdir(parents=True, exist_ok=False)
    summary = res["summary"]
    write_csv(out / "fills.csv", res["fills"])
    write_csv(out / "legs.csv", res["legs"])
    write_csv(out / "days.csv", res["days"])
    write_csv(out / "pairs.csv", res["pairs"])
    (out / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    (out / "README.md").write_text(readme(summary))
    return out, summary


def lots_by_day(legs):
    """Main-leg lots per (sid, entry day), from the legs themselves."""
    out = {}
    for lg in legs:
        if lg["entry_dt"] and leg_role(lg) == "MAIN":
            k = (lg["strategy"], lg["entry_dt"].date().isoformat())
            out[k] = max(out.get(k, 0), max(1, lg["qty"] // lot_units(lg["strategy"], lg["entry_dt"].date())))
            if family(lg["strategy"]) == "EMC":            # ── EMBER_F_20270101 ──
                out[k] = max(out[k], lg["qty"] // lot_in(lg["strategy"], lg["symbol"]))
    return out


def portal_calibration(export_legs, portal_legs):
    """How often the portal's converted minute equals the export's booked minute, on legs both hold."""
    ex = {(lg["strategy"], lg["symbol"], lg["direction"], lg["exit_dt"].date()): lg
          for lg in export_legs if lg["exit_dt"]}
    n = ok_e = ok_x = 0
    for p in portal_legs:
        e = ex.get((p["strategy"], p["symbol"], p["direction"], p["exit_dt"].date() if p["exit_dt"] else None))
        if not e:
            continue
        n += 1
        ok_e += p["entry_dt"] == e["entry_dt"]
        ok_x += p["exit_dt"] == e["exit_dt"]
    return {"overlap_legs": n, "entry_minute_equal": ok_e, "exit_minute_equal": ok_x}


def readme(s):
    lines = [f"# Backtest trust — first look ({s['machine']}, era {s['era']}, study)", "",
             "A study, not a verdict. c = g·(F − D): positive is a cost. S covers main legs and adjustments; "
             "W covers wings (longs at ₹5 or less). Views: ALL, EXCL_KILL (kill-button sessions dropped), "
             "CLEAN (calendar-clean sessions only).", "", "## S and W (₹ per unit per fill)", "",
             "| Strategy | View | S | 80% | n / sessions | read | W | n |", "|---|---|---|---|---|---|---|---|"]
    for sid, views in s["S"].items():
        for v, d in views.items():
            S, W = d["S"], d["W"]
            band = f"{S['lo']} to {S['hi']}" if S["lo"] is not None else "–"
            lines.append(f"| {sid} | {v} | {S['value']} | {band} | {S['n']} / {S['sessions']} | {S['read']} | "
                         f"{W['value']} | {W['n']} |")
    if s.get("G"):
        lines += ["", "## G: LIVE net − replay net (₹; G per lot-session, lines in ₹ over the view)", "",
                  "| Strategy | View | sessions | G/lot-session | 80% | " + " | ".join(LINES) + " |",
                  "|---" * (5 + len(LINES)) + "|"]
        for sid, views in s["G"].items():
            for v, d in views.items():
                lines.append(f"| {sid} | {v} | {d['sessions']} | {d['G_per_lot_session']} | {d['G_lo']} to {d['G_hi']} | "
                             + " | ".join(str(d[x]) for x in LINES) + " |")
    lines += ["", f"Kill / hand-close sessions: {', '.join(s['kill_days']) or 'none'}", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest trust, first look (a study; read-only).")
    ap.add_argument("--export", action="append", help="Analytics → Export CSV of LIVE legs (repeatable)")
    ap.add_argument("--portal", help="legs CSV rebuilt from the Fleet Monitor portal (days after the export)")
    ap.add_argument("--tradebook", action="append", help="Zerodha Console tradebook CSV (repeatable)")
    ap.add_argument("--days", help="day calendar CSV (day, strategy, lots, flags, clean, …)")
    ap.add_argument("--marks", help="marks CSV (day, strategy, symbol, which, cls, cause)")
    ap.add_argument("--replay", action="append", help="replay JSON (result.legs) per strategy (repeatable)")
    ap.add_argument("--recorder", default=str(DEFAULT_RECORDER))
    ap.add_argument("--machine", default="MAC")
    ap.add_argument("--era", default="mac")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if not args.export and not args.portal:
        ap.error("give --export and/or --portal")
    out, s = run(args)
    print(f"written: {out}")
    for sid, views in s["S"].items():
        a = views["ALL"]["S"]
        print(f"  {sid:7s} S {a['value']} (n {a['n']}, sessions {a['sessions']}) {a['read']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
