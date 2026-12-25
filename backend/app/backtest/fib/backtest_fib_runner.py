# backend/app/backtest/fib/backtest_fib_runner.py
#
# ── FIB_V1_20261224 ── FIB_V1 "Firebird" runner: the opening-candle Fibonacci
# breakout (rules E1–E5 in fib_v1_engine.py) traded with NIFTY weekly options.
# BACKTEST ONLY. Strictly intraday: every trade is closed at the square-off.
#
#   R1  Entry: the option's 1m OPEN of the minute after the trigger candle closed.
#   R2  Contract: the front weekly. leg_action BUY buys the side of the signal (up →
#       CE, down → PE); SELL sells the other side (up → PE, down → CE), with a bought
#       hedge further out unless hedge_mode is "none". A strike with no price in the
#       entry minute gives way to the next one, at most two strikes away.
#   R3  Exit price: a level touched on Nifty is filled at the option's 1m CLOSE of
#       that minute ("worst": its low when bought, its high when sold). A stop that
#       waits for the 1m close is filled at the next minute's open; the square-off at
#       that minute's open; the option's own stop / target at the level, or at the
#       open when the minute opened past it.
#   R4  slippage_rs is charged against the trade on every fill of every leg.
#   R5  The stored chain covers about ±500 points around the current spot, so a strike
#       can leave it while a trade runs. With no price in the last 5 minutes the exit is
#       ESTIMATED against the trade: a bought option is worth its intrinsic value
#       alone, a sold one its intrinsic value plus its last time value. Such a trade is
#       marked (Amb) and counted (exit_estimates).
#   R6  sl / tp of a trade row are NIFTY levels. `condition` carries the Nifty prices
#       and points: the page's points table is made from it.
#   R7  ── FIB_RULES_20261225 ── extra_rules: more rules in the same run (E6). Rule A is
#       the config itself; B, C, ... are given as what they change of it, the rest follows
#       rule A. `condition` then starts with the rule's letter ("B · Cross up | ...").

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional

from app.backtest.fib.fib_v1_engine import (
    DAY_MINUTES, SESSION_OPEN_MIN, Exit, Plan, Signal, day_matrix, walk_rules)

IST_OFFSET = 5 * 3600 + 30 * 60
INDEX_LOTS = {"NIFTY": 65}
LOOKBACK_MIN = 5                       # R5
STRIKE_SLACK = 2                       # R2
MIN_PRICE = 0.05

DEFAULTS: dict = {
    # ── range and levels (E1, E2) ──
    "range_minutes": 15,
    "range_rule": "opposite",          # opposite | first
    "range_mode": "fixed",             # fixed | rolling
    "setup_by": "",                    # HH:MM, the range must be complete by then ("" = any time)
    "min_range_pts": 0.0,
    "max_range_pts": 0.0,
    # ── entry (E3) ──
    "trigger_minutes": 15,
    "entry_level": 0.618,
    "entry_buffer_pts": 0.0,
    "entry_cross": "cross",            # cross | state | off
    "entry_reject": "close",           # close | break | off
    "direction": "BOTH",               # BOTH | FIRST | UP | DOWN
    # ── stop ──
    "stop_mode": "level",              # level | pct | points | tighter | wider (of level and pct)
    "stop_level": 0.382,
    "stop_pct": 0.2,
    "stop_points": 40.0,
    "stop_trigger": "touch",           # touch | close (1m)
    "min_stop_pts": 0.0,
    "max_stop_pts": 0.0,
    # ── target ──
    "target_mode": "multiple",         # multiple | points | pct | level | off
    "target_mult": 2.0,
    "target_from": None,               # level the distance is measured to (None = the stop)
    "target_points": 80.0,
    "target_pct": 0.4,
    "target_level": 1.618,
    # ── managing the trade ──
    "breakeven_r": 0.0,                # after this many times the risk the stop goes to the entry
    "trail_start_r": 0.0,
    "trail_gap_r": 1.0,
    "max_hold_min": 0,
    "prem_sl_pct": 0.0,
    "prem_tp_pct": 0.0,
    # ── day ──
    "entry_from": "09:15",
    "entry_until": "15:00",
    "eod_square_off": "15:15",
    "max_trades_per_day": 0,
    "max_losses_per_day": 0,           # losing / winning trades counted in Nifty points
    "max_wins_per_day": 0,
    "cooldown_min": 0,
    "skip_expiry_day": False,
    # ── option ──
    "leg_action": "BUY",               # BUY | SELL
    "strike_by": "offset",             # offset | premium
    "strike_offset": 0,                # strikes out of the money (negative = in)
    "premium_target": 150.0,
    "premium_min": 0.0,
    "premium_max": 0.0,
    "hedge_mode": "strikes",           # strikes | premium | none (SELL only)
    "hedge_strikes": 4,
    "hedge_max_premium": 10.0,
    "exit_fill": "close",              # close | worst
    "slippage_rs": 0.5,
    "lots": 1,
    "lot_size": 0,
    # ── FIB_RULES_20261225 ── several rules in one run (E6, R7) ──
    "rules_mode": "separate",          # separate | one
    "extra_rules": [],                 # [{setting: value, ...}, ...] = what rule B, C, ... change of rule A
}
LETTERS = "ABCDEFGHIJKL"
RUN_WIDE = ("slippage_rs", "skip_expiry_day", "dte_lot_mult", "lot_size", "rules_mode", "extra_rules")   # one value per run

_CHOICES = {
    "range_rule": ("opposite", "first"), "range_mode": ("fixed", "rolling"),
    "entry_cross": ("cross", "state", "off"), "entry_reject": ("close", "break", "off"),
    "direction": ("BOTH", "FIRST", "UP", "DOWN"),
    "stop_mode": ("level", "pct", "points", "tighter", "wider"), "stop_trigger": ("touch", "close"),
    "target_mode": ("multiple", "points", "pct", "level", "off"),
    "leg_action": ("BUY", "SELL"), "strike_by": ("offset", "premium"),
    "hedge_mode": ("strikes", "premium", "none"), "exit_fill": ("close", "worst"),
    "rules_mode": ("separate", "one"),
}
_INTS = ("range_minutes", "trigger_minutes", "max_hold_min", "max_trades_per_day", "max_losses_per_day",
         "max_wins_per_day", "cooldown_min", "strike_offset", "hedge_strikes", "lots", "lot_size")
_FLOATS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, float))
_TIMES = ("entry_from", "entry_until", "eod_square_off", "setup_by")


@dataclass
class FibTrade:
    """persist_run-compatible attribute surface (object, no hedge_symbol)."""
    tradingsymbol: str
    symbol: str
    instrument_type: str
    strike: Optional[float]
    expiry: Optional[str]
    direction: str                     # BUY | SELL
    entry_ts: int
    entry_price: float
    sl: Optional[float]                # NIFTY levels
    tp: Optional[float]
    exit_ts: int
    exit_price: float
    exit_reason: str
    qty: int
    condition: str
    ambiguous_fill: bool = False       # an exit price was estimated (R5)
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
    """"HH:MM" → minutes from 09:15, None when it is not a time."""
    try:
        h, m = str(s).split(":")
        v = int(h) * 60 + int(m)
        return v - SESSION_OPEN_MIN if 0 <= int(m) < 60 and 0 <= int(h) < 24 else None
    except ValueError:
        return None


def _day_start_epoch(d: date) -> int:
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST_OFFSET


def merge_cfg(override: Optional[dict]) -> tuple:
    """→ (config, reason). A value that cannot be read is an error, never a silent default."""
    cfg = {**DEFAULTS, **(override or {})}
    bad: List[str] = []
    for k, allowed in _CHOICES.items():
        v = str(cfg[k]).strip()
        v = v.upper() if allowed[0].isupper() else v.lower()
        if v not in allowed:
            bad.append(f"{k} must be one of {', '.join(allowed)} (got {cfg[k]!r})")
        cfg[k] = v
    for keys, cast in ((_INTS, int), (_FLOATS, float)):
        for k in keys:
            try:
                v = float(cfg[k] if cfg[k] not in (None, "") else 0)
                if v != v or abs(v) == float("inf") or (cast is int and v != int(v)):
                    raise ValueError
                cfg[k] = cast(v)
            except (TypeError, ValueError):
                bad.append(f"{k} must be a {'whole ' if cast is int else ''}number (got {cfg[k]!r})")
                cfg[k] = DEFAULTS[k]
            if cfg[k] < 0 and k != "strike_offset":
                bad.append(f"{k} cannot be negative")
    if cfg["target_from"] in (None, ""):
        cfg["target_from"] = None
    else:
        try:
            cfg["target_from"] = float(cfg["target_from"])
        except (TypeError, ValueError):
            bad.append(f"target_from must be a level or blank (got {cfg['target_from']!r})")
            cfg["target_from"] = None
    for k in _TIMES:
        cfg[k] = str(cfg[k] or "").strip()
        if (cfg[k] or k != "setup_by") and _minute(cfg[k]) is None:
            bad.append(f"{k} must be a time like 09:45 (got {cfg[k]!r})")
    cfg["skip_expiry_day"] = bool(cfg["skip_expiry_day"])
    from app.backtest.engine.dte_lots import parse_dte_lot_mult
    cfg["dte_lot_mult"] = parse_dte_lot_mult(cfg.get("dte_lot_mult"))
    extra, cfg["extra_rules"] = cfg["extra_rules"] or [], []
    why = bad[0] if bad else _refuse(cfg)
    return cfg, why or _merge_rules(cfg, extra)


def _merge_rules(cfg: dict, extra) -> str:   # ── FIB_RULES_20261225 ──
    """Reads the rules after A into cfg["extra_rules"]; → why they cannot run, or ""."""
    if not isinstance(extra, (list, tuple)) or not all(isinstance(r, dict) for r in extra):
        return "extra_rules must be a list of rules"
    if len(extra) >= len(LETTERS):
        return f"At most {len(LETTERS)} rules in one run (got {len(extra) + 1})"
    seen = {json.dumps(cfg, sort_keys=True, default=str): "A"}
    for letter, r in zip(LETTERS[1:], extra):
        odd = [k for k in r if k not in DEFAULTS or k in RUN_WIDE]
        if odd:
            return f"Rule {letter}: {odd[0]} cannot be set for one rule"
        one, why = merge_cfg({**cfg, **r, "extra_rules": []})
        if why:
            return f"Rule {letter}: {why}"
        twin = seen.setdefault(json.dumps(one, sort_keys=True, default=str), letter)
        if twin != letter:
            return f"Rule {letter} is the same as rule {twin}: change a setting or remove it"
        cfg["extra_rules"].append({k: one[k] for k in r})
    return ""


def rule_cfgs(cfg: dict) -> List[dict]:   # ── FIB_RULES_20261225 ──
    """A merged config → the full config of every rule: A, then the extra ones."""
    base = {**cfg, "extra_rules": []}
    return [base] + [{**base, **r} for r in cfg["extra_rules"]]


def _refuse(c: dict) -> str:
    """Settings that contradict each other, in words the page can show."""
    first, last, eod = _minute(c["entry_from"]), _minute(c["entry_until"]), _minute(c["eod_square_off"])
    ent = c["entry_level"]
    if not 1 <= c["range_minutes"] <= 120:
        return "Opening candle must be 1 to 120 minutes"
    if not 1 <= c["trigger_minutes"] <= 120:
        return "Trigger candle must be 1 to 120 minutes"
    if not (0 <= first < last <= eod < DAY_MINUTES):
        return "Times must run: entries from 09:15 or later, then last entry, then square-off, before 15:30"
    if c["entry_cross"] == "off" and c["entry_reject"] == "off":
        return "Switch on at least one entry: the level cross or the rejection"
    if not 0.5 <= ent <= 5:
        return "Entry level must be 0.5 to 5 (written for the CE side; the PE side is its mirror)"
    if c["stop_mode"] in ("level", "tighter", "wider") and c["stop_level"] >= ent:
        return f"Stop level {c['stop_level']:g} must be below the entry level {ent:g}"
    if c["stop_mode"] in ("pct", "tighter", "wider") and not 0 < c["stop_pct"] <= 5:
        return "Stop % is a % of Nifty: more than 0, at most 5 (0.2 is about 50 points)"
    if c["stop_mode"] == "points" and c["stop_points"] <= 0:
        return "Stop in points must be more than 0"
    if c["max_stop_pts"] and c["max_stop_pts"] <= c["min_stop_pts"]:
        return "The largest stop distance must be above the smallest"
    if c["max_range_pts"] and c["max_range_pts"] <= c["min_range_pts"]:
        return "The largest range must be above the smallest"
    tm = c["target_mode"]
    if tm == "multiple" and c["target_mult"] <= 0:
        return "Target multiple must be more than 0"
    if tm == "multiple" and c["target_from"] is not None and c["target_from"] >= ent:
        return f"Target distance is measured to a level below the entry level {ent:g}"
    if tm == "points" and c["target_points"] <= 0:
        return "Target in points must be more than 0"
    if tm == "pct" and not 0 < c["target_pct"] <= 10:
        return "Target % is a % of Nifty: more than 0, at most 10"
    if tm == "level" and c["target_level"] <= ent:
        return f"Target level {c['target_level']:g} must be above the entry level {ent:g}"
    if c["trail_start_r"] > 0 and c["trail_gap_r"] <= 0:
        return "A trailing stop needs a distance above 0"
    if c["leg_action"] == "BUY" and c["prem_sl_pct"] >= 100:
        return "Option stop % must be below 100 when buying"
    if c["leg_action"] == "SELL" and c["prem_tp_pct"] >= 100:
        return "Option target % must be below 100 when selling"
    if c["strike_by"] == "premium" and c["premium_target"] <= 0:
        return "Pick by premium needs a premium above 0"
    if c["premium_max"] and c["premium_max"] <= c["premium_min"]:
        return "The highest premium must be above the lowest"
    if abs(c["strike_offset"]) > 8:
        return "Strikes from ATM must be within 8: the stored chain ends about 10 strikes out"
    if c["leg_action"] == "SELL":
        if c["hedge_mode"] == "strikes" and not 1 <= c["hedge_strikes"] <= 8 - max(0, c["strike_offset"]):
            return "The hedge must be 1 strike or more further out and within 8 strikes of ATM"
        if c["hedge_mode"] == "premium" and c["hedge_max_premium"] <= 0:
            return "The hedge needs a highest premium above 0"
    if c["lots"] < 1:
        return "Lots must be 1 or more"
    return ""


def rules_of(cfg: dict) -> dict:
    """The engine's view of a config: clock times as minutes from 09:15."""
    return {**cfg, "_first": _minute(cfg["entry_from"]), "_last": _minute(cfg["entry_until"]),
            "_eod": _minute(cfg["eod_square_off"]),
            "_setup_by": _minute(cfg["setup_by"]) if cfg["setup_by"] else None}


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "gross_pnl": 0.0,
            "total_charges": 0.0, "net_pnl": 0.0, "max_drawdown": 0.0, "ambiguous_fills": 0}


def _abort(cfg, strategy_id, reason) -> Dict:
    return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
            "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}


def intrinsic(kind: str, strike: float, spot: float) -> float:
    return max(0.0, spot - strike if kind == "CE" else strike - spot)


class Leg:
    """One option leg of one trade, on the day's 1m bars {minute: candle}."""

    def __init__(self, contract: dict, bars: dict, m: int, sold: bool, cfg: dict):
        self.sym, self.kind = contract["tradingsymbol"], contract["instrument_type"]
        self.strike, self.expiry = float(contract["strike"]), contract.get("expiry")
        self.bars, self.m, self.sold, self.slip = bars, m, sold, cfg["slippage_rs"]
        self.worst = cfg["exit_fill"] == "worst"
        raw = float(bars[m].open)
        self.entry = max(MIN_PRICE, raw - self.slip if sold else raw + self.slip)
        d = -1.0 if sold else 1.0
        self.psl = self.entry * (1 - d * cfg["prem_sl_pct"] / 100) if cfg["prem_sl_pct"] else None
        self.ptp = self.entry * (1 + d * cfg["prem_tp_pct"] / 100) if cfg["prem_tp_pct"] else None
        self.exit = self.entry
        self.estimated = False

    def prem_hit(self, j: int, is_stop: bool) -> Optional[float]:
        lv, b = (self.psl if is_stop else self.ptp), self.bars.get(j)
        if lv is None or b is None:
            return None
        if is_stop == self.sold:                          # reached by a rise
            return max(lv, float(b.open)) if b.high >= lv else None
        return min(lv, float(b.open)) if b.low <= lv else None

    def close(self, ex: Exit, x, eod: int, main: bool = True) -> int:
        """Sets the exit price; returns the minute of the fill."""
        j, at, px = ex.minute, ex.minute, None
        if ex.fill == "level" and main:
            px = ex.prem
        elif ex.fill in ("open", "next_open"):
            at = j if ex.fill == "open" else min(j + 1, eod)
            b = self.bars.get(at)
            px = float(b.open) if b is not None and b.open else None
            j = at - 1
        if px is None:
            b = self.bars.get(j)
            if b is not None and ex.fill == "touch" and self.worst and main:
                px = float(b.high if self.sold else b.low)
            else:
                px = self._last_close(j, x, ex.spot)
        self.exit = max(MIN_PRICE, px + self.slip if self.sold else px - self.slip)
        return at

    def _last_close(self, j: int, x, spot: float) -> float:
        for k in range(j, max(self.m, j - LOOKBACK_MIN + 1) - 1, -1):
            if k in self.bars:
                return float(self.bars[k].close)
        self.estimated = True                             # R5
        if not self.sold:
            return intrinsic(self.kind, self.strike, spot)
        k = max((q for q in self.bars if self.m <= q <= j), default=self.m)
        time_value = max(0.0, float(self.bars[k].close) - intrinsic(self.kind, self.strike, x[3][k]))
        return intrinsic(self.kind, self.strike, spot) + time_value

    def pnl(self, qty: int) -> float:
        return (self.entry - self.exit if self.sold else self.exit - self.entry) * qty


def run_fib_backtest(*, db_path: str, strategy_id: str, underlying: str, date_from: date, date_to: date,
                     config_override: Optional[dict] = None,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None) -> Dict:
    from app.event_bus.audit_logger import audit_muted
    with audit_muted():
        return _impl(db_path, strategy_id, underlying, date_from, date_to, config_override, progress_cb, cancel_cb)


def _impl(db_path, strategy_id, underlying, date_from, date_to, config_override, progress_cb, cancel_cb) -> Dict:
    from app.backtest.charges.charges_model import charges_for_long_trade, charges_for_short_trade
    from app.backtest.data.candle_source import CandleSource
    from app.backtest.engine.dte_lots import dte_for_day, lots_for_day
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    from app.backtest.engine.lot_compounding import LotCompounder
    from app.backtest.util.lot_sizes import resolve_lot
    from app.event_bus.audit_logger import write_audit_log
    from app.utils.market_hours import is_trading_day

    cfg, reason = merge_cfg(config_override)
    if reason:
        return _abort(cfg, strategy_id, reason)
    if str(underlying).upper() not in INDEX_LOTS:
        return _abort(cfg, strategy_id, f"This strategy runs on NIFTY only, not {underlying}")
    lot_size, lot_source = resolve_lot(underlying=underlying, is_stock=False, cfg_lot=cfg["lot_size"],
                                       index_lot=INDEX_LOTS[underlying.upper()], db_path=db_path)
    if lot_size is None:
        return _abort(cfg, strategy_id, f"No lot size for {underlying}")
    comp = LotCompounder(config_override, date_from, cfg["lots"])
    cfgs = rule_cfgs(cfg)
    rules, many = [rules_of(c) for c in cfgs], len(cfgs) > 1

    days = [date_from + timedelta(days=i) for i in range((date_to - date_from).days + 1)]
    days = [d for d in days if is_trading_day(d)]
    diag: dict = {
        "days_total": len(days), "days_traded": 0, "days_no_spot": 0, "days_uncovered": 0, "days_no_setup": 0,
        "days_range_filter": 0, "days_skipped_expiry": 0, "dte_skipped_days": 0,
        "signals": 0, "skip_in_trade": 0, "skip_time": 0, "skip_day_limit": 0, "skip_no_option": 0,
        "skip_no_hedge": 0, "skip_premium_band": 0, "strike_moved": 0, "exit_estimates": 0,
        "points_total": 0.0, "hold_min_total": 0,
        "lot_size": lot_size, "lot_source": lot_source, "corpus_db": str(db_path).rsplit("/", 1)[-1],
    }
    dte_cal: List[str] = []
    if cfg["dte_lot_mult"]:
        from app.backtest.repo.trading_calendar import trading_dates
        dte_cal = trading_dates(underlying, db_path)

    trades: List[FibTrade] = []
    src = CandleSource(db_path)
    try:
        for i, day in enumerate(days):
            if cancel_cb and cancel_cb():
                break
            if progress_cb:
                progress_cb({"day": i + 1, "total_days": len(days), "date": day.isoformat(), "trades": len(trades)})
            ds = _day_start_epoch(day)
            want = expected_expiry_for_day(day).isoformat()
            if cfg["skip_expiry_day"] and want == day.isoformat():
                diag["days_skipped_expiry"] += 1
                continue
            lots = [c["lots"] for c in cfgs]
            if cfg["dte_lot_mult"]:
                dte = dte_for_day(dte_cal, day.isoformat(), want) if dte_cal else None
                sized = [lots_for_day(n, cfg["dte_lot_mult"], dte) for n in lots]
                lots = [n for n, _ in sized]
                if sized[0][1] == "skip":
                    diag["dte_skipped_days"] += 1
                    continue
            x = day_matrix([tuple(r) for r in src._conn().execute(
                """SELECT ts, open, high, low, close FROM backtest_candles_1m
                   WHERE underlying=? AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts""",
                (underlying, ds, ds + 86400))], ds)
            if x is None:
                diag["days_no_spot"] += 1
                continue
            comp.begin_day(day, trades)
            qty = [n * lot_size for n in lots]
            if comp.on:
                qty = [comp.scale_qty(q, lot_size, day) for q in qty]
            chain = _Chain(src, underlying, ds, want)
            uncovered = []

            def enter(i: int, sig: Signal, plan: Plan):
                quotes = chain.minute(sig.minute)
                if not quotes:
                    diag["skip_no_option"] += 1
                    uncovered.append(1)
                    return None
                return _open_legs(chain, quotes, sig, plan, cfgs[i], cfgs[i]["leg_action"] == "SELL", diag)

            done = walk_rules(x, rules, cfg["rules_mode"], enter=enter, diag=diag)
            diag["days_uncovered"] += bool(uncovered)
            diag["days_traded"] += bool(done)
            for i, sig, plan, legs, ex in done:
                t = _book(legs, sig, plan, ex, x, rules[i]["_eod"], ds, qty[i],
                          (charges_for_long_trade, charges_for_short_trade), f"{LETTERS[i]} · " if many else "")
                trades.append(t)
                diag["exit_estimates"] += t.ambiguous_fill
                diag["points_total"] += t.points
                diag["hold_min_total"] += t.hold_min
                for k in (f"exits_{t.exit_reason.lower()}", f"entries_{sig.kind}",
                          "entries_up" if sig.side > 0 else "entries_down"):
                    diag[k] = diag.get(k, 0) + 1
                yk = f"points_{day.year}"
                diag[yk] = round(diag.get(yk, 0.0) + t.points, 2)
    finally:
        src.close()

    summary = _summarize(trades, diag)
    write_audit_log(f"[BACKTEST][{strategy_id}] {underlying} {date_from}..{date_to}: {summary['total_trades']} trades, "
                    f"{diag['points_total']:,.0f} points, net {summary['net_pnl']:,.0f}, "
                    f"DD {summary['max_drawdown']:,.0f}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg, "trades": trades,
            "strategy_id": strategy_id}


class _Chain:
    """The front weekly of one day: one minute of the chain per signal, then the 1m bars of the legs
    taken. (Loading whole days, as preload_day does, was nine tenths of a run's time.)"""

    step = 50.0

    def __init__(self, src, underlying: str, ds: int, expiry: str):
        self._src, self._key, self.ds = src, (underlying, expiry), ds
        self._minutes: dict = {}                          # ── FIB_RULES_20261225 ── rules often share a minute or an option
        self._bars: dict = {}

    def minute(self, m: int) -> list:
        if m not in self._minutes:
            self._minutes[m] = self._read(m)
        return self._minutes[m]

    def _read(self, m: int) -> list:
        return [dict(r) for r in self._src._conn().execute(
            """SELECT tradingsymbol, instrument_type, strike, expiry, open FROM backtest_candles_1m
               WHERE underlying=? AND expiry=? AND ts=? AND instrument_type IN ('CE','PE')""",
            (*self._key, self.ds + (SESSION_OPEN_MIN + m) * 60)) if r["strike"] is not None and r["open"]]

    def bars(self, sym: str) -> dict:
        if sym not in self._bars:
            self._bars[sym] = {(c.ts - self.ds) // 60 - SESSION_OPEN_MIN: c for c in self._src.candles_1m_for_symbol_day(sym, self.ds)}
        return self._bars[sym]


def _open_legs(chain: _Chain, quotes: list, sig: Signal, plan: Plan, cfg: dict, selling: bool, diag: dict) -> Optional["Legs"]:
    m, out = sig.minute, (1 if (sig.side > 0) != selling else -1)
    kind = "CE" if out > 0 else "PE"                      # out = the direction that is further out of the money
    px = {float(c["strike"]): (c, float(c["open"])) for c in quotes if c["instrument_type"] == kind}
    if cfg["strike_by"] == "premium":
        k = min(px, key=lambda q: (abs(px[q][1] - cfg["premium_target"]), q), default=None)
    else:
        want = (int(plan.px / chain.step + 0.5) + out * cfg["strike_offset"]) * chain.step
        k = min(px, key=lambda q: (abs(q - want), q), default=None)
        if k is not None and abs(k - want) > STRIKE_SLACK * chain.step:
            k = None
        elif k is not None and k != want:
            diag["strike_moved"] += 1
    if k is None:
        diag["skip_no_option"] += 1
        return None
    p = px[k][1]
    if p < cfg["premium_min"] or (cfg["premium_max"] and p > cfg["premium_max"]):
        diag["skip_premium_band"] += 1
        return None
    main = Leg(px[k][0], chain.bars(px[k][0]["tradingsymbol"]), m, selling, cfg)
    if not selling or cfg["hedge_mode"] == "none":
        return Legs(main, None)
    further = {q: v for q, v in px.items() if (q - k) * out > 0}
    if cfg["hedge_mode"] == "strikes":
        h = k + out * cfg["hedge_strikes"] * chain.step
        h = h if h in further else None
    else:
        ok = [q for q in further if further[q][1] <= cfg["hedge_max_premium"]]
        h = max(ok, key=lambda q: (further[q][1], -abs(q - k)), default=None)
    if h is None:
        diag["skip_no_hedge"] += 1
        return None
    return Legs(main, Leg(px[h][0], chain.bars(px[h][0]["tradingsymbol"]), m, False, cfg))


@dataclass
class Legs:
    main: Leg
    hedge: Optional[Leg]

    def prem_hit(self, j: int, is_stop: bool) -> Optional[float]:
        return self.main.prem_hit(j, is_stop)


def _book(legs: Legs, sig: Signal, plan: Plan, ex: Exit, x, eod: int, ds: int, qty: int, charge_fns, rule: str) -> FibTrade:
    a, h = legs.main, legs.hedge
    at = a.close(ex, x, eod)
    long_ch, short_ch = charge_fns
    gross = a.pnl(qty)
    ch = (short_ch if a.sold else long_ch)(entry_price=a.entry, exit_price=a.exit, qty=qty).total_charges
    tag = ""
    if h is not None:
        h.close(ex, x, eod, main=False)
        gross += h.pnl(qty)
        ch += long_ch(entry_price=h.entry, exit_price=h.exit, qty=qty).total_charges
        tag = f" · hedge {h.strike:g}{h.kind} {h.entry:.2f} → {h.exit:.2f}"
    pts = round((ex.spot - plan.px) * sig.side, 2)
    held = [b for k, b in a.bars.items() if a.m <= k <= ex.minute] or [a.bars[a.m]]
    hi, lo = max(float(b.high) for b in held), min(float(b.low) for b in held)
    up, dn = ((a.entry - lo), (a.entry - hi)) if a.sold else ((hi - a.entry), (lo - a.entry))
    t = FibTrade(
        tradingsymbol=a.sym, symbol=a.sym, instrument_type=a.kind, strike=a.strike, expiry=a.expiry,
        direction="SELL" if a.sold else "BUY",
        entry_ts=ds + (SESSION_OPEN_MIN + a.m) * 60, entry_price=round(a.entry, 2),
        sl=round(plan.stop, 2), tp=round(plan.target, 2) if plan.target is not None else None,
        exit_ts=ds + (SESSION_OPEN_MIN + at) * 60, exit_price=round(a.exit, 2), exit_reason=ex.reason, qty=qty,
        condition=(f"{rule}{'Cross' if sig.kind == 'cross' else 'Rejection'} {'up' if sig.side > 0 else 'down'} | "
                   f"Nifty {plan.px:.2f} → {ex.spot:.2f} = {pts:+.2f} pts{tag}"),
        ambiguous_fill=a.estimated or bool(h and h.estimated),
        entry_spot=round(plan.px, 2), exit_spot=round(ex.spot, 2), points=pts, hold_min=at - a.m)
    t.ambiguous = t.ambiguous_fill
    t.pnl = t.gross = round(gross, 2)
    t.charges = round(ch, 2)
    t.net_pnl = t.net = round(gross - ch, 2)
    t.max_adverse, t.max_favorable = round(min(0.0, dn) * qty, 2), round(max(0.0, up) * qty, 2)
    return t


def merge_diag(parts: List[dict]) -> dict:
    """The counters of a run made of parts (stored history, then recorded days) added up."""
    out = dict(parts[0])
    for d in parts[1:]:
        for k, v in d.items():
            if isinstance(v, (int, float)) and k != "lot_size":
                out[k] = round(out.get(k, 0) + v, 2)
    return out


def _summarize(trades: List[FibTrade], diag: dict) -> dict:
    s = _empty_summary()
    n = len(trades)
    diag["points_total"] = round(diag["points_total"], 2)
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
    s["diag_fib"] = diag
    return s
