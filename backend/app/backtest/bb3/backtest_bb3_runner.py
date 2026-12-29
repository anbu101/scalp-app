# backend/app/backtest/bb3/backtest_bb3_runner.py
#
# ── BB3_BACKTEST_20261226 ── BB_V3 "Beacon" runner (TD-370): BankNifty monthly options bought on
# signals from the BankNifty index (BB3 study, candidate L, 26 Dec 2026). The rules are in
# app/engine/bb_v3/beacon_core.py, the simulation in beacon_sim.py; this file reads the data,
# checks the settings and books the trades the way every runner does.
#
#   R1  Data: the BankNifty download (backtest/corpus/BANKNIFTY.db), opened read-only. Index candles
#       stored a minute early (DEF-310: any candle before 09:15; in Aug 2021, whose days start at 09:59,
#       none at 15:29) are moved a minute later. ── INDEX_HISTORY_20261228 ── until 28 Dec 2026 a missing
#       15:29 candle did it on any day and moved 11 right days (DEF-340); and a first download left copies
#       of 1-17 Sep 2021 a minute early between the candles of the second, which are not read (DEF-341).
#       Only 09:15..15:29 on weekdays; a session with fewer than 300 index candles is left out.
#   R2  Contract: the current monthly (the nearest expiry with candles that day). On the days in
#       WRONG_CONTRACT_DAYS the stored candles are another contract (DEF-315): no trade, the index still counts.
#   R3  Fills (beacon_sim.py). ── LIVE_FILL_20261229 ── fill_moment "open" (default): buy at the open of the first
#       minute the option traded in (signal + 1 .. + 5), sell at the open of the exit minute, the moments the
#       live engine trades. "close": at those minutes' closes, as in the study and in every run until 29 Dec 2026;
#       a whole form or stored run without the field is such a run and keeps "close", a call that names only a
#       few fields has the default. A sale waits up to 15 minutes for a candle (after the first minute, with
#       "close" after the fourth = "late"), else the price is worked out from the future, the calls and the puts
#       of that minute = "estimated", marked Amb; ── BB3_DEEP_EXIT_20261226 ── before 26 Dec 2026 from the index, which was too high, DEF-323).
#       A resting stop fills at the stop, or at the minute's open when it opened through it.
#   R4  slippage_rs is charged against the trade on both fills (study: Rs 2 a unit).
#   R5  The indicators run on across sessions: the run reads WARMUP_DAYS calendar days before date_from
#       to warm them up (no trade there). A weekend call bought on the last day is sold on the next
#       session when it is stored.
#   R6  One trade open at a time, whatever the leg.
#   R7  ── INDEX_RECORDER_20261229 ── (DEF-410) A day the download does not have is read from recorder/BANKNIFTY.db beside
#       db_path when this computer recorded it whole (the index alone also from a day recorded in part). Days that are
#       stored nowhere are named in diag "data_notes"; a run over whole days has no such entry.

from __future__ import annotations

import math
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.backtest.bb3 import beacon_sim as sim
from app.backtest.util import index_days as idd
from app.backtest.util.day_source import dhan_chain_whole
from app.engine.bb_v3 import beacon_core as core

IST = timezone(timedelta(hours=5, minutes=30))
UNDERLYING = "BANKNIFTY"
INDEX_LOT = 30                          # BankNifty lot (units); lot_size 0 = this
WARMUP_DAYS = 60                        # R5
SHIFT_EARLY = 60                        # R1, seconds
EARLY_BY_ITS_END = date(2021, 9, 1)     # R1: before this day, no candle at 15:29 = stored a minute early
COPIES_UNTIL = date(2021, 9, 17)        # R1: the last day with copies of the first download
MIN_PRICE = 0.05

# R2 (DEF-315): Dhan's "monthly" series in Jan and Apr 2024 is a weekly that expired after the monthly,
# and Aug / Sep 2021 start with another contract; the BB3 study left these days out.
WRONG_CONTRACT_DAYS = frozenset((
    "2021-08-04", "2021-08-05", "2021-08-06", "2021-09-08", "2023-12-29",
    "2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09",
    "2024-01-10", "2024-01-11", "2024-01-12", "2024-01-15", "2024-01-16", "2024-01-17", "2024-01-18",
    "2024-01-19", "2024-01-23", "2024-01-24", "2024-01-25", "2024-01-29", "2024-01-30", "2024-01-31",
    "2024-03-28", "2024-04-01", "2024-04-02", "2024-04-03", "2024-04-04", "2024-04-05", "2024-04-08",
    "2024-04-09", "2024-04-10", "2024-04-12", "2024-04-15", "2024-04-16", "2024-04-18", "2024-04-19",
    "2024-04-22", "2024-04-23", "2024-04-24", "2024-04-25", "2024-04-26", "2024-04-29", "2024-04-30"))

DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_rs": 2.0, "fill_moment": "open"}
FILL_MOMENTS = ("open", "close")           # ── LIVE_FILL_20261229 ── the open of a minute = when the live engine trades; its close = runs from before
_BOOLS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, bool))
_INTS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, int) and not isinstance(v, bool))
_FLOATS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, float))
_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str) and k != "fill_moment")
LEG_WORDS = {"call": "Call", "put": "Put", "weekend": "Weekend call"}


@dataclass
class BeaconTrade:
    """persist_run-compatible attribute surface (object, like FibTrade)."""
    tradingsymbol: str
    symbol: str
    instrument_type: str
    strike: Optional[float]
    expiry: Optional[str]
    direction: str
    entry_ts: int
    entry_price: float
    sl: Optional[float]                # the option's resting stop (premium), None for the weekend call
    tp: Optional[float]
    exit_ts: int
    exit_price: float
    exit_reason: str
    qty: int
    condition: str
    leg: str = ""                      # call | put | weekend
    ambiguous_fill: bool = False       # the exit price was estimated (R3)
    pnl: float = 0.0
    charges: float = 0.0
    net_pnl: float = 0.0
    max_adverse: Optional[float] = None
    max_favorable: Optional[float] = None
    gross: float = field(default=0.0)
    net: float = field(default=0.0)
    ambiguous: bool = field(default=False)
    synthetic: bool = field(default=False)
    synth_kind: Optional[str] = field(default=None)
    entry_spot: float = 0.0
    exit_spot: float = 0.0
    points: float = 0.0
    hold_min: int = 0


def _minute(s) -> Optional[int]:
    """'HH:MM' -> minutes from 09:15 (None when it is not a session time)."""
    try:
        h, m = str(s).strip().split(":")
        if len(m) != 2 or not (0 <= int(m) < 60):
            return None
        v = core.mm(f"{int(h):02d}:{m}")
        return v if 0 <= v < core.NB else None
    except (TypeError, ValueError):
        return None


def merge_cfg(override: Optional[dict]) -> tuple:
    """-> (config, reason). A value that cannot be read is an error, never a silent default."""
    cfg = {**DEFAULTS, **{k: v for k, v in (override or {}).items() if k in DEFAULTS}}
    if override and "fill_moment" not in override and set(DEFAULTS) - {"fill_moment"} <= set(override):
        cfg["fill_moment"] = "close"        # ── LIVE_FILL_20261229 ── a run from before the setting repeats as it was
    bad: List[str] = []
    for k in _BOOLS:
        v = cfg[k]
        if isinstance(v, str):
            v = {"true": True, "1": True, "yes": True, "on": True,
                 "false": False, "0": False, "no": False, "off": False}.get(v.strip().lower(), v)
        if not isinstance(v, (bool, int)) or isinstance(v, float):
            bad.append(f"{k} must be on or off (got {cfg[k]!r})")
            v = DEFAULTS[k]
        cfg[k] = bool(v)
    for keys, cast in ((_INTS, int), (_FLOATS, float)):
        for k in keys:
            try:
                v = float(cfg[k] if cfg[k] not in (None, "") else "x")
                if v != v or abs(v) == float("inf") or (cast is int and v != int(v)):
                    raise ValueError
                cfg[k] = cast(v)
            except (TypeError, ValueError):
                bad.append(f"{k} must be a {'whole ' if cast is int else ''}number (got {cfg[k]!r})")
                cfg[k] = DEFAULTS[k]
            if cfg[k] < 0 and k != "put_gap_max":
                bad.append(f"{k} cannot be negative")
    for k in _TIMES:
        cfg[k] = str(cfg[k] or "").strip()
        m = _minute(cfg[k])
        if m is None:
            bad.append(f"{k} must be a time from 09:15 to 15:29 like 09:45 (got {cfg[k]!r})")
        else:
            cfg[k] = core.hm(m)
    cfg["fill_moment"] = str(cfg["fill_moment"] or "").strip().lower()      # ── LIVE_FILL_20261229 ──
    if cfg["fill_moment"] not in FILL_MOMENTS:
        bad.append(f"fill_moment must be open (the moment live trades) or close (the minute's close, older runs) (got {cfg['fill_moment']!r})")
    return cfg, (bad[0] if bad else _refuse(cfg))


def _refuse(c: dict) -> str:
    """Settings that contradict each other, in words the page can show."""
    m = {k: _minute(c[k]) for k in _TIMES}
    eod = m["eod_square_off"]
    if not c["call_on"] and not c["put_on"] and not c["weekend_on"]:
        return "Turn on at least one of calls, puts and the weekend call"
    if c["candle_min"] < 1 or c["candle_min"] > 15:
        return "Candle minutes must be from 1 to 15"
    if c["bb_len"] < 2 or c["rsi_len"] < 2:
        return "Bollinger and RSI lengths must be 2 or more"
    for p in ("call", "put"):
        word = "Calls" if p == "call" else "Puts"
        if c[f"{p}_st_len"] < 1 or c[f"{p}_st_mult"] <= 0:
            return f"{word}: SuperTrend length and multiplier must be above 0"
        if m[f"{p}_from"] > m[f"{p}_until"]:
            return f"{word}: the first entry time is after the last one"
        if m[f"{p}_until"] >= eod:
            return f"{word}: the last entry time must be before the square-off ({c['eod_square_off']})"
        if c[f"{p}_cap"] <= 0:
            return f"{word}: the price ceiling must be above 0"
        if c[f"{p}_stop_pct"] >= 100:
            return f"{word}: the stop must be under 100% (0 = no stop)"
    if c["put_slow_arm_pct"] and (c["put_slow_min"] < 1 or c["put_slow_st_len"] < 1 or c["put_slow_st_mult"] <= 0):
        return "Puts: the slow exit needs candle minutes, a SuperTrend length and a multiplier above 0"
    if c["guard_on"] and m["guard_from"] >= m["guard_until"]:
        return "The watch-only window must start before it ends"
    if c["weekend_on"]:
        if m["weekend_buy"] <= eod:
            return f"The weekend call is bought after the square-off ({c['eod_square_off']})"
        if eod < 60:
            return "The weekend call needs the square-off at least an hour after 09:15"
        if c["weekend_cap"] <= 0 or c["weekend_gap_days"] < 1:
            return "The weekend call needs a price ceiling above 0 and a break of 1 day or more"
    if c["itm_steps"] > 10:
        return "At most 10 strikes in the money"
    if c["lots"] < 1:
        return "Lots must be 1 or more"
    return ""


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "gross_pnl": 0.0,
            "total_charges": 0.0, "net_pnl": 0.0, "max_drawdown": 0.0, "ambiguous_fills": 0}


def _abort(cfg, strategy_id, reason) -> Dict:
    return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
            "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}


def _day_epoch(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


def corpus_for(db_path: str) -> Optional[Path]:
    """The file that holds the BankNifty download: db_path itself when it does (tests), else
    corpus/BANKNIFTY.db beside it (the app passes backtest/backtest.db)."""
    for p in (Path(db_path), Path(db_path).parent / "corpus" / f"{UNDERLYING}.db"):
        if p.is_file() and _spot_group(p) is not None:
            return p
    return None


def _ro(p: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=30)


def _spot_group(p: Path) -> Optional[int]:
    try:
        c = _ro(p)
        try:
            r = c.execute("SELECT grp_id FROM bt_groups WHERE underlying=? AND instrument_type='SPOT'",
                          (UNDERLYING,)).fetchone()
            return int(r[0]) if r else None
        finally:
            c.close()
    except sqlite3.Error:
        return None


def _px(v):
    if v is None:
        return None
    return v / 100.0 if isinstance(v, int) else round(float(v), 2)


def early_day(d: date, minutes) -> bool:
    """R1 (DEF-310): a day whose index candles were stored a minute early."""
    return any(m < 0 for m in minutes) or (d < EARLY_BY_ITS_END and (core.NB - 1) not in minutes)


class Corpus:
    """Read-only access to the BankNifty download, and to the days this computer recorded itself (R7)."""

    def __init__(self, path: Path, own: Optional[Path] = None):
        self.own = Corpus(own) if own is not None and _spot_group(own) is not None else None      # ── INDEX_RECORDER_20261229 ──
        self.whole = idd.whole_days(own) if self.own else set()
        self.recorded: set = set()                        # the days read from there, options and index
        self.conn = _ro(path)
        self.spot = _spot_group(path)
        g = self.conn.execute("SELECT grp_id, expiry, instrument_type FROM bt_groups WHERE underlying=? "
                              "AND instrument_type IN ('CE','PE')", (UNDERLYING,)).fetchall()
        self.groups: Dict[str, Dict[str, int]] = {}
        for gid, exp, typ in g:
            self.groups.setdefault(str(exp)[:10], {})[typ] = int(gid)
        self.expiries = sorted(self.groups)
        self.contracts = {int(r[0]): (float(r[1]), r[2]) for r in
                          self.conn.execute("SELECT contract_id, strike, tradingsymbol FROM bt_contracts")}
        self.shifted = 0

    def close(self):
        self.conn.close()
        if self.own:
            self.own.close()

    def _add_recorded(self, out: Dict[date, dict], d0: date, d1: date) -> None:
        """R7: the download goes first, one source a day."""
        for d, day in self.own.spot_days(d0, d1).items():
            if len(day) < sim.MIN_CANDLES:
                continue
            there = len(out.get(d, {})) >= sim.MIN_CANDLES
            if there and dhan_chain_whole(self.conn, d, UNDERLYING):      # (a download that was cut off has too few strikes)
                continue
            if d.isoformat() in self.whole:
                out[d] = day
                self.recorded.add(d)
            elif not there:
                out[d] = day

    def spot_days(self, d0: date, d1: date) -> Dict[date, dict]:
        """{session date: {minute: (o, h, l, c)}} from d0 to d1, R1 applied."""
        rows = self.conn.execute("SELECT ts, o, h, l, c FROM bt_c1m WHERE grp_id=? AND ts>=? AND ts<? ORDER BY ts",
                                 (self.spot, _day_epoch(d0), _day_epoch(d1) + 86400)).fetchall()
        at = {ts: v for ts, *v in rows}
        raw: Dict[date, dict] = {}
        for ts, o, h, l, c in rows:
            t = datetime.fromtimestamp(ts, IST)
            if t.date() <= COPIES_UNTIL and h != l and at.get(ts + 60) == [o, h, l, c]:
                continue                                    # the same candle a minute early (DEF-341)
            raw.setdefault(t.date(), {})[t.hour * 60 + t.minute - 555] = (_px(o), _px(h), _px(l), _px(c))
        out = {}
        for d, by in raw.items():
            if d.weekday() >= 5:
                continue
            if early_day(d, by):
                self.shifted += 1
                by = {m + 1: v for m, v in by.items()}
            day = {m: v for m, v in by.items() if 0 <= m < core.NB}
            if day:
                out[d] = day
        if self.own:
            self._add_recorded(out, d0, d1)
        return out

    def front_expiry(self, d: date) -> Optional[str]:
        """R2: the nearest expiry with option candles that day."""
        if d in self.recorded:
            return self.own.front_expiry(d)
        t0 = _day_epoch(d) + 555 * 60
        lo = (d - timedelta(days=7)).isoformat()
        for e in self.expiries:
            if e < lo:
                continue
            for gid in self.groups[e].values():
                if self.conn.execute("SELECT 1 FROM bt_c1m WHERE grp_id=? AND ts>=? AND ts<? LIMIT 1",
                                     (gid, t0, t0 + core.NB * 60)).fetchone():
                    return e
        return None

    def option_day(self, d: date, expiry: str):
        """-> ({(strike, side): {minute: (o, h, l, c, volume)}}, {(strike, side): tradingsymbol})."""
        if d in self.recorded:
            return self.own.option_day(d, expiry)
        t0 = _day_epoch(d) + 555 * 60
        g = self.groups.get(expiry) or {}
        side_of = {gid: typ for typ, gid in g.items()}
        if not side_of:
            return {}, {}
        q = ",".join("?" * len(side_of))
        rows = self.conn.execute(f"SELECT contract_id, grp_id, ts, o, h, l, c, volume FROM bt_c1m "
                                 f"WHERE grp_id IN ({q}) AND ts>=? AND ts<?",
                                 (*side_of, t0, t0 + core.NB * 60)).fetchall()
        # Dhan files never-traded filler candles under strikes far from BankNifty (DEF-316): a strike that
        # never traded that day is kept only within 1,500 points of the ones that did.
        traded = {int(round(self.contracts[r[0]][0])) for r in rows if (r[7] or 0) > 0 and r[0] in self.contracts}
        lo, hi = (min(traded) - 1500, max(traded) + 1500) if traded else (-math.inf, math.inf)
        opt: Dict[tuple, dict] = {}
        sym: Dict[tuple, str] = {}
        for cid, gid, ts, o, h, l, c, v in rows:
            k = self.contracts.get(cid)
            if k is None:
                continue
            K = int(round(k[0]))
            if K not in traded and not (lo <= K <= hi):
                continue
            key = (K, side_of[gid])
            opt.setdefault(key, {})[(ts - t0) // 60] = (_px(o), _px(h), _px(l), _px(c), v or 0)
            sym[key] = k[1]
        return opt, sym


def run_bb3_backtest(*, db_path: str, strategy_id: str, underlying: str, date_from: date, date_to: date,
                     config_override: Optional[dict] = None,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None, held_into: Optional[date] = None) -> Dict:
    """── VPS_PARITY_20261229 ── held_into (the parity report only) = the session after date_to: nothing after date_to is
    read, and a weekend call bought on date_to is in the trades as exit_reason "OPEN", with no sale and no money."""
    from app.event_bus.audit_logger import audit_muted
    with audit_muted():
        return _impl(db_path, strategy_id, underlying, date_from, date_to, config_override, progress_cb, cancel_cb, held_into)


def _impl(db_path, strategy_id, underlying, date_from, date_to, config_override, progress_cb, cancel_cb, held_into=None) -> Dict:
    from app.backtest.charges.charges_model import charges_for_long_trade
    from app.event_bus.audit_logger import write_audit_log

    cfg, reason = merge_cfg(config_override)
    if reason:
        return _abort(cfg, strategy_id, reason)
    if isinstance(date_from, str):
        date_from = date.fromisoformat(date_from[:10])
    if isinstance(date_to, str):
        date_to = date.fromisoformat(date_to[:10])
    if date_to < date_from:
        return _abort(cfg, strategy_id, "The end date is before the start date")
    path = corpus_for(db_path)
    if path is None:
        return _abort(cfg, strategy_id, "No BankNifty history on this machine: download it on Backtest, "
                                        "Backfill, BankNifty (Dhan) first")
    lot_size = int(cfg["lot_size"]) or INDEX_LOT
    qty = int(cfg["lots"]) * lot_size
    ncfg = core.nested(cfg)
    slip = float(cfg["slippage_rs"])
    src = Corpus(path, idd.recorded_path(db_path, UNDERLYING))
    diag: dict = {"underlying": UNDERLYING, "lot_size": lot_size, "corpus_db": path.name,
                  "days_total": 0, "days_traded": 0, "days_wrong_contract": 0, "days_no_options": 0,
                  "days_shifted": 0, "days_short": 0, "signals_watched": 0,
                  "exits_late": 0, "exit_estimates": 0}
    try:
        spot = src.spot_days(date_from - timedelta(days=WARMUP_DAYS), date_to + timedelta(days=0 if held_into else 6))   # ── VPS_PARITY_20261229 ──
        dates = sorted(spot)
        diag["days_shifted"] = src.shifted
        syms: Dict[tuple, str] = {}
        short = [d for d in dates if sum(1 for v in spot[d].values() if v[3] is not None) < sim.MIN_CANDLES]
        diag["days_short"] = sum(1 for d in short if date_from <= d <= date_to)
        dates = [d for d in dates if d not in set(short)]       # left out, as in the study (R1)
        expiry: Dict[date, Optional[str]] = {}
        sessions = []
        for d in dates:
            e = src.front_expiry(d)
            expiry[d] = e

            def load(d=d, e=e):
                if d.isoformat() in WRONG_CONTRACT_DAYS:
                    return {}
                if e is None:
                    return {}
                o, s = src.option_day(d, e)
                syms.update({(d, *k): v for k, v in s.items()})
                return o
            sessions.append({"date": d, "epoch": _day_epoch(d), "spot": spot[d], "expiry": e, "opt": load})
        inrange = [s for s in sessions if date_from <= s["date"] <= date_to]
        diag["days_total"] = len(inrange)
        diag["days_wrong_contract"] = sum(1 for s in inrange if s["date"].isoformat() in WRONG_CONTRACT_DAYS)
        diag["days_no_options"] = sum(1 for s in inrange if s["expiry"] is None)
        n_rec = sum(1 for s in inrange if s["date"] in src.recorded)      # ── INDEX_RECORDER_20261229 ──
        if n_rec:
            diag["days_recorded"] = n_rec
        _sold_in(sessions)
        first = next((i for i, s in enumerate(sessions) if s["date"] >= date_from), len(sessions))
        n_in = max(1, len(inrange))

        def prog(i, n):
            if progress_cb and i >= first:
                k = min(i - first + 1, n_in)
                progress_cb({"day": k, "total_days": n_in, "date": sessions[i]["date"].isoformat(), "trades": 0})

        res = sim.run(sessions, ncfg, slip=slip, qty=qty, held_into=held_into, live=cfg["fill_moment"] == "open",
                      charges=lambda a, b, q: charges_for_long_trade(entry_price=a, exit_price=b, qty=q).total_charges,
                      start=date_from, end=date_to, progress=prog, cancelled=cancel_cb)
        nights = {t["day"] for t in res["trades"] if t["leg"] == "weekend"}
        notes = _notes(sessions, inrange, date_from, date_to, [d for d in res["unsold"] if d not in nights])
        if notes:                                                         # ── INDEX_RECORDER_20261229 ──
            diag["data_notes"] = notes
    finally:
        src.close()

    held = [_book_open(t, syms) for t in res["trades"] if t["why"] == "open"]      # ── VPS_PARITY_20261229 ──
    res["trades"] = [t for t in res["trades"] if t["why"] != "open"]
    trades = [_book(t, syms, ncfg) for t in res["trades"]]
    for t in trades:
        diag[f"trades_{t.leg}"] = diag.get(f"trades_{t.leg}", 0) + 1
        diag[f"net_{t.leg}"] = round(diag.get(f"net_{t.leg}", 0.0) + t.net_pnl, 2)
        diag[f"exits_{t.exit_reason.lower()}"] = diag.get(f"exits_{t.exit_reason.lower()}", 0) + 1
    diag["exits_late"] = sum(1 for t in res["trades"] if t["fallback"] == "late")
    diag["exit_estimates"] = sum(1 for t in res["trades"] if t["fallback"] == "modelled")
    diag["days_traded"] = len({t["day"] for t in res["trades"]})
    diag["signals_watched"] = res.get("watched", 0)
    for why, n in sorted(res["skipped"].items()):
        diag["skip: " + why] = n
    summary = _summarize(trades, diag)
    write_audit_log(f"[BACKTEST][{strategy_id}] {UNDERLYING} {date_from}..{date_to}: {summary['total_trades']} trades, "
                    f"net {summary['net_pnl']:,.0f}, DD {summary['max_drawdown']:,.0f}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg, "trades": trades + held,
            "strategy_id": strategy_id}


def _sold_in(sessions: list) -> None:
    """── INDEX_RECORDER_20261229 ── s["sold_in"] = the trading day after a session, only where that day is not stored."""
    from app.utils.market_hours import is_trading_day
    if not sessions:
        return
    gone = sorted(set(idd.finished_sessions(sessions[0]["date"], sessions[-1]["date"])) - {s["date"] for s in sessions})
    for s, nxt in zip(sessions, sessions[1:]):
        x = next((g for g in gone if s["date"] < g), None)
        if x is not None and x < nxt["date"]:
            s["sold_in"] = x
    x = sessions[-1]["date"] + timedelta(days=1)
    while not is_trading_day(x):
        x += timedelta(days=1)
    sessions[-1]["sold_in"] = x


def _notes(sessions: list, inrange: list, d0: date, d1: date, unsold: List[date]) -> List[str]:
    """── INDEX_RECORDER_20261229 ── What the run says about candles that are not stored, in words (R7). unsold = the days on
    which a weekend call was asked for whose next session is not stored."""
    out: List[str] = []
    lost = set(idd.finished_sessions(d0, d1)) - {s["date"] for s in sessions}
    if lost:
        out.append(f"BankNifty candles are missing for {idd.days_words(lost)}: {idd.these(lost)} {'was' if len(lost) == 1 else 'were'} not tested, "
                   f"and the signals of the days after can differ from live. {idd.GET_THEM}")
    bare = {s["date"] for s in inrange if s["expiry"] is None and s["date"].isoformat() not in WRONG_CONTRACT_DAYS}
    if bare:
        out.append(f"BankNifty option candles are missing for {idd.days_words(bare)}: no trade could be made on {idd.these(bare)}. {idd.GET_THEM}")
    if unsold:
        n = len(unsold)
        out.append(f"Beacon asked for a weekend call on {idd.days_words(unsold)}. {'It is' if n == 1 else 'They are'} left out: "
                   f"the session{'' if n == 1 else 's'} {'it' if n == 1 else 'they'} would be sold in {'is' if n == 1 else 'are'} not stored.")
    return out


def _reason(t: dict, eod: int) -> str:
    if t["leg"] == "weekend":
        return "NEXT_MORNING"
    if t["why"] == "stop":
        return "SL"
    if t["why"] == "slow":
        return "SLOW_EXIT"
    m = (t["exit_ts"] - _day_epoch(t["exit_day"])) // 60 - 555
    return "EOD" if m >= eod else "SUPERTREND"


def _book(t: dict, syms: dict, ncfg: dict) -> BeaconTrade:
    side, K = t["side"], t["strike"]
    sym = syms.get((t["day"], K, side)) or f"{UNDERLYING} {t['expiry']} {K}{side}"
    stop_pct = ncfg["calls" if t["leg"] == "call" else "puts"]["stop_pct"] if t["leg"] != "weekend" else 0
    sign = 1 if side == "CE" else -1
    pts = round((t["idx_out"] - t["idx_in"]) * sign, 2)
    off = t["off"]
    where = "at the money" if off == 0 else f"{abs(off)} strike{'s' if abs(off) > 1 else ''} {'in' if off < 0 else 'out of'} the money"
    hold = (t["exit_ts"] - t["entry_ts"]) // 60
    fb = {"late": " · exit price from a later minute", "modelled": " · exit price estimated"}.get(t["fallback"], "")
    bt = BeaconTrade(
        tradingsymbol=sym, symbol=sym, instrument_type=side, strike=float(K), expiry=t["expiry"], direction="BUY",
        entry_ts=int(t["entry_ts"]), entry_price=round(t["entry_price"], 2),
        sl=round(t["raw_in"] * (1 - stop_pct / 100.0), 2) if stop_pct else None, tp=None,
        exit_ts=int(t["exit_ts"]), exit_price=round(t["exit_price"], 2), exit_reason=_reason(t, core.mm(ncfg["eod"])),
        qty=int(t["qty"]), leg=t["leg"],
        condition=(f"{LEG_WORDS[t['leg']]} · signal {core.hm(t['sigm'])} · {where} | BankNifty "
                   f"{t['idx_in']:.2f} → {t['idx_out']:.2f} = {pts:+.2f} pts{fb}"),
        ambiguous_fill=t["fallback"] == "modelled",
        entry_spot=round(t["idx_in"], 2), exit_spot=round(t["idx_out"], 2), points=pts, hold_min=int(hold))
    bt.ambiguous = bt.ambiguous_fill
    bt.pnl = bt.gross = round(t["gross"], 2)
    bt.charges = round(t["charges"], 2)
    bt.net_pnl = bt.net = round(t["net"], 2)
    return bt


def _book_open(t: dict, syms: dict) -> BeaconTrade:
    """── VPS_PARITY_20261229 ── a weekend call that is bought and not sold yet."""
    sym = syms.get((t["day"], t["strike"], t["side"])) or f"{UNDERLYING} {t['expiry']} {t['strike']}{t['side']}"
    return BeaconTrade(
        tradingsymbol=sym, symbol=sym, instrument_type=t["side"], strike=float(t["strike"]), expiry=t["expiry"], direction="BUY",
        entry_ts=int(t["entry_ts"]), entry_price=round(t["entry_price"], 2), sl=None, tp=None, exit_ts=None, exit_price=None,
        exit_reason="OPEN", qty=int(t["qty"]), leg=t["leg"],
        condition=f"{LEG_WORDS[t['leg']]} · signal {core.hm(t['sigm'])} · still held", entry_spot=round(t["idx_in"], 2))


def _summarize(trades: List[BeaconTrade], diag: dict) -> dict:
    s = _empty_summary()
    n = len(trades)
    if n:
        eq = peak = mdd = 0.0
        for t in sorted(trades, key=lambda q: (q.exit_ts, q.entry_ts)):
            eq += t.net_pnl
            peak = max(peak, eq)
            mdd = max(mdd, peak - eq)
        wins = sum(t.net_pnl > 0 for t in trades)
        s.update(total_trades=n, wins=wins, losses=sum(t.net_pnl < 0 for t in trades),
                 win_rate=round(100.0 * wins / n, 2), gross_pnl=round(sum(t.pnl for t in trades), 2),
                 total_charges=round(sum(t.charges for t in trades), 2),
                 net_pnl=round(sum(t.net_pnl for t in trades), 2), max_drawdown=round(mdd, 2),
                 ambiguous_fills=sum(t.ambiguous_fill for t in trades))
    s["diag_bb3"] = diag
    return s
