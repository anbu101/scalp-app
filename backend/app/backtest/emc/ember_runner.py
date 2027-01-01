# backend/app/backtest/emc/ember_runner.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: runner of the new rules. NIFTY weekly options, bought; on the day Sensex's
# own weekly contract ends, Sensex's instead (setting sensex_expiry_on). The rules are in app/engine/emc/ember_core.py, the stored
# candles in ember_data.py, the simulation in ember_sim.py; this file checks the settings and books the trades the way every runner
# does. Runs of the older rules (Edition E) go to backtest_emc_runner.py, whose run_emc_backtest is the way in for both.
#
#   R1  Data, beside db_path and read-only: backtest.db (NIFTY, from 1 Sep 2026 on with recorder/NIFTY.db), corpus/SENSEX.db and
#       recorder/SENSEX.db. A session = a day with 200 or more one-minute candles of the index. Weekly options are stored from 3 Aug 2020
#       (NIFTY) and 1 Aug 2023 (Sensex): before that Sensex's expiry days are NIFTY days. The NIFTY index history is put right first
#       (corpus_sanitizer), as every NIFTY run does.
#   R2  Both option chains of every session are read once and kept in ember_lines.db beside the stores (engine/emc/ember_lines.py): the
#       first run over years takes a few minutes, later ones do not. The file may be deleted.
#   R3  Fills as live: buys and sales at the open of the minute after the signal, stop and target on touch: see ember_sim.py.
#   R4  Slippage: slippage_n / slippage_s rupees a unit against the trade on both fills. Charges: NSE's rate for NIFTY, BSE's for Sensex.
#   R5  lot_size_n / lot_size_s 0 = today's lot, for every year: 65 for NIFTY, 20 for Sensex and 25 from the expiry of 7 Jan 2027 on (the
#       real lots of older years were others). The price limit of an option follows the size of a lot (risk_per_lot rupees at the stop).
#   R6  dte_lot_mult {sessions left: x lots}: sessions left to the expiry of the contract that is traded that day, 0 = its expiry day; x 0 =
#       no trades that day. The other sessions still count as history.
#   R7  Days whose candles are not stored are named in diag "data_notes", with what that means for the run.

from __future__ import annotations

import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from app.backtest.emc import ember_data as data
from app.backtest.emc import ember_sim as sim
from app.backtest.engine.dte_lots import parse_dte_lot_mult
from app.backtest.util import index_days as idd
from app.engine.emc import ember_core as core
from app.engine.emc import ember_lines as lines

LOT_N = 65                                               # R5: units a lot
LOT_S, NEW_LOT_S, NEW_LOT_S_FROM = 20, 25, "2027-01-07"
BACK_DAYS = 100                            # calendar days that hold the 30 sessions of the readings and make the averages exact
AFTER_DAYS = 14                            # the sessions up to the last expiry

DEFAULTS: dict = {**core.FLAT_DEFAULTS, "slippage_n": 0.25, "slippage_s": 2.0}
_BOOLS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, bool))
_INTS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, int) and not isinstance(v, bool))
_FLOATS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, float))
_TIMES = ("last_signal", "out")
PART_WORDS = {"pause": "Pause", "trend": "Trend", "turn": "Turn", "trap": "Trap", "morning": "Morning put"}


@dataclass
class EmberTrade:
    """persist_run-compatible attribute surface (object, like SphinxTrade)."""
    tradingsymbol: str
    symbol: str
    instrument_type: str
    strike: float
    expiry: str
    direction: str
    entry_ts: int
    entry_price: float
    sl: Optional[float]                # the option's stop (premium)
    tp: Optional[float]                # the option's target (premium): turn and morning put only
    exit_ts: int
    exit_price: float
    exit_reason: str
    qty: int
    condition: str
    leg: str = ""                      # pause | trend | turn | trap | morning
    underlying: str = "NIFTY"          # NIFTY | SENSEX
    dte: int = 0                       # sessions left to the expiry
    lots: int = 0
    ambiguous_fill: bool = False       # the exit price was worked out, the option had no candle then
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
        v = core.mm(f"{int(h):02d}:{m}") if len(m) == 2 and 0 <= int(m) < 60 else -1
        return v if 0 <= v < core.NB else None
    except (TypeError, ValueError):
        return None


def _dte_map(raw) -> tuple:
    """-> ({sessions left: x lots}, what cannot be read)."""
    if raw in (None, "", {}, []):
        return {}, ""
    got = parse_dte_lot_mult(raw)
    asked = len(raw) if isinstance(raw, (dict, list, tuple)) else len([p for p in str(raw).replace(";", ",").split(",") if p.strip()])
    if len(got) != asked or re.search("-|nan|inf", str(raw).lower()):      # (the parser reads a negative number as 0)
        return got, f'DTE x lots must be like "0:2, 3:0" (sessions left : times the lots, each once; got {raw!r})'
    return got, ""


def merge_cfg(override: Optional[dict]) -> tuple:
    """-> (config, reason). A value that cannot be read is an error, never a silent default."""
    cfg = {**DEFAULTS, **{k: v for k, v in (override or {}).items() if k in DEFAULTS}}
    bad: List[str] = []
    if cfg["edition"] != core.EDITION:
        bad.append(f"Edition {core.EDITION} of Ember's rules is the one this app runs (got {cfg['edition']!r})")
    for k in _BOOLS:
        v = cfg[k]
        if isinstance(v, str):
            v = {"true": True, "1": True, "yes": True, "on": True,
                 "false": False, "0": False, "no": False, "off": False}.get(v.strip().lower(), v)
        if not isinstance(v, (bool, int)):
            bad.append(f"{k} must be on or off (got {cfg[k]!r})")
            v = DEFAULTS[k]
        cfg[k] = bool(v)
    for keys, cast in ((_INTS, int), (_FLOATS, float)):
        for k in keys:
            if cfg[k] in (None, ""):
                bad.append(f"{k} is empty")
                cfg[k] = DEFAULTS[k]
            try:
                v = float(cfg[k])
                if v != v or abs(v) == float("inf") or (cast is int and v != int(v)):
                    raise ValueError
                cfg[k] = cast(v)
            except (TypeError, ValueError):
                bad.append(f"{k} must be a {'whole ' if cast is int else ''}number (got {cfg[k]!r})")
                cfg[k] = DEFAULTS[k]
            if cfg[k] < 0:
                bad.append(f"{k} cannot be negative")
    for k in _TIMES:
        m = _minute(cfg[k])
        if m is None:
            bad.append(f"{k} must be a time from 09:15 to 15:29 like 13:00 (got {cfg[k]!r})")
        else:
            cfg[k] = core.hm(m)
    if any(str(k).startswith("lot_comp_") for k in (override or {})):
        bad.append("Ember's Edition F takes no lot compounding: the lots are what the form says, times DTE x lots")
    mult, why = _dte_map(cfg["dte_lot_mult"])
    if why:
        bad.append(why)
    cfg["dte_lot_mult"] = {str(k): v for k, v in sorted(mult.items())}      # as it is stored and shown
    return cfg, (bad[0] if bad else _refuse(cfg))


def _refuse(c: dict) -> str:
    """Settings that contradict each other, in words the page can show."""
    if not any(c[f"{p}_on"] for p in core.PARTS):
        return "Turn on at least one of the five ways in"
    if c["lots"] < 1:
        return "Lots must be 1 or more"
    if c["itm_steps"] > core.WINDOW or c["otm_steps"] > core.WINDOW:
        return f"At most {core.WINDOW} strikes in the money and {core.WINDOW} out of it: more are not stored"
    if not 0 < c["stop_pct"] < 100:
        return "The stop must be above 0% and under 100%"
    if c["cap_pct"] <= 0 or c["risk_per_lot"] <= 0:
        return "The price limits must be above 0"
    if c["max_losing"] < 1:
        return "Losing trades a day must be 1 or more"
    if _minute(c["last_signal"]) + core.BUY_WITHIN >= _minute(c["out"]):
        return f"The last signal must be more than {core.BUY_WITHIN} minutes before the sale ({c['out']})"
    return ""


def lot_of(cfg: dict) -> Callable[[str, str], int]:
    """(index, expiry) -> units a lot (R5)."""
    n, s = int(cfg["lot_size_n"]), int(cfg["lot_size_s"])
    return lambda ix, expiry: (n or LOT_N) if ix == "N" else s or (NEW_LOT_S if str(expiry)[:10] >= NEW_LOT_S_FROM else LOT_S)


def left_of(days: Dict[str, List[date]]) -> Callable[[str, date, str], int]:
    """(index, day, expiry) -> sessions after the day up to and including the expiry day (ember_core.sessions_left). A session is a
    day that either index has stored: a hole in one store must not make the day before it the expiry day. From 2026 on, and after
    the last stored day, the exchange's calendar counts too; before 2026 the app has no list of holidays."""
    from app.utils.market_hours import is_trading_day
    have = {d for ix in core.INDEXES for d in days[ix]}
    since = min(idd.CALENDAR_FROM, max(have) + timedelta(days=1)) if have else idd.CALENDAR_FROM
    seen: Dict[tuple, int] = {}

    def session(d: date) -> bool:
        return d in have or (d >= since and is_trading_day(d))

    def f(ix: str, d: date, expiry: str) -> int:
        k = (d, str(expiry)[:10])
        if k not in seen:
            seen[k] = core.sessions_left(d, expiry, (), session)
        return seen[k]
    return f


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "gross_pnl": 0.0,
            "total_charges": 0.0, "net_pnl": 0.0, "max_drawdown": 0.0, "ambiguous_fills": 0}


def _abort(cfg, strategy_id, reason) -> Dict:
    return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
            "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}


def run_ember_backtest(*, db_path: str, strategy_id: str, underlying: str, date_from: date, date_to: date,
                       config_override: Optional[dict] = None,
                       progress_cb: Optional[Callable[[dict], None]] = None,
                       cancel_cb: Optional[Callable[[], bool]] = None, lines_path: Optional[str] = None) -> Dict:
    """lines_path: where the read option chains are kept; None = ember_lines.db beside db_path."""
    from app.event_bus.audit_logger import audit_muted
    with audit_muted():
        return _impl(db_path, strategy_id, date_from, date_to, config_override, progress_cb, cancel_cb, lines_path)


def _impl(db_path, strategy_id, date_from, date_to, config_override, progress_cb, cancel_cb, lines_path) -> Dict:
    from app.backtest.charges.charges_model import charges_for_long_trade
    from app.backtest.tools.corpus_sanitizer import ensure_corpus_sane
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
    if date_to < data.FIRST_DAY["N"]:
        return _abort(cfg, strategy_id, "NIFTY weekly options are stored from 3 Aug 2020 on: nothing to test before that day")
    ensure_corpus_sane(db_path)                           # R1; never raises, one look when it is done already
    src = data.open_stores(db_path)
    if src is None or "N" not in src.files:
        if src is not None:
            src.close()
        return _abort(cfg, strategy_id, "Ember reads NIFTY and Sensex. No NIFTY history on this machine: download it on Backtest, Backfill, NIFTY (Dhan) first")
    store = None
    try:
        begin = max(date_from, data.FIRST_DAY["N"])
        src.load(begin - timedelta(days=BACK_DAYS), date_to + timedelta(days=AFTER_DAYS))
        if not any(begin <= d <= date_to for ix in core.INDEXES for d in src.days[ix]):
            last = src.days["N"][-1] if src.days["N"] else None
            return _abort(cfg, strategy_id, f"No NIFTY session is stored from {begin.isoformat()} to {date_to.isoformat()}"
                                            + (f" (the last one before is {last.isoformat()})" if last and last < begin else ""))
        try:
            store = lines.LinesStore(lines_path or lines.path_for(db_path))
        except (OSError, sqlite3.Error):                  # no room, a folder that cannot be written: work it out for this run only
            store = lines.LinesStore(":memory:")

        def prog(k, n, d, trades):
            if progress_cb:
                progress_cb({"day": k, "total_days": n, "date": d.isoformat(), "trades": trades})

        lot = lot_of(cfg)
        res = sim.run(src, store, cfg, start=begin, end=date_to, lot_of=lot, slip={"N": cfg["slippage_n"], "S": cfg["slippage_s"]},
                      charges=lambda ix, a, b, q: charges_for_long_trade(entry_price=a, exit_price=b, qty=q, exchange="NSE" if ix == "N" else "BSE").total_charges,
                      left_of=left_of(src.days), progress=prog, cancelled=cancel_cb)
        notes = _notes(src, res, cfg, begin, date_to)
    finally:
        if store is not None:
            store.close()
        src.close()

    trades = [_book(t) for t in res["trades"]]
    diag = {"edition": core.EDITION, "started": begin.isoformat(), "days_total": res["days"], "days_traded": res["days_traded"],
            "days_nifty": len(res["by_index"]["N"]), "days_sensex": len(res["by_index"]["S"]), "days_skipped_dte": res["skipped_dte"],
            "days_no_options": len(res["no_options"]), **{f"lot_size_{ix.lower()}": _units(trades, ix) or lot(ix, date_to.isoformat()) for ix in core.INDEXES},
            "chains_read_now": res["hist"].built, "exits_late": sum(t["how"] == "late" for t in res["trades"]),
            "exit_estimates": sum(t["how"] == "modelled" for t in res["trades"])}
    for ix in core.INDEXES:                                # only when there is something to say
        n = sum(d in src.recorded.get(ix, ()) for d in res["span"])
        if n:
            diag[f"days_recorded_{data.WORDS[ix].lower()}"] = n
    if notes:
        diag["data_notes"] = notes
    for part, n in res["signals"].items():
        diag[f"signals_{part}"] = n
    for t in trades:
        for key in (t.leg, "nifty" if t.underlying == "NIFTY" else "sensex", f"dte_{t.dte}"):
            diag[f"trades_{key}"] = diag.get(f"trades_{key}", 0) + 1
            diag[f"net_{key}"] = round(diag.get(f"net_{key}", 0.0) + t.net_pnl, 2)
        diag[f"exits_{t.exit_reason.lower()}"] = diag.get(f"exits_{t.exit_reason.lower()}", 0) + 1
    for why, n in sorted(res["skipped"].items()):
        diag["skip: " + why] = n
    summary = _summarize(trades, diag)
    write_audit_log(f"[BACKTEST][{strategy_id}] Edition {core.EDITION} {begin}..{date_to}: {summary['total_trades']} trades, "
                    f"net {summary['net_pnl']:,.0f}, DD {summary['max_drawdown']:,.0f}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg, "trades": trades, "strategy_id": strategy_id}


def _units(trades: List[EmberTrade], ix: str):
    """The units a lot that the trades of an index had: 25, or "20, 25" when the lot changed during the run; None without a trade."""
    got = sorted({t.qty // t.lots for t in trades if t.underlying == data.NAMES[ix]})
    return ", ".join(map(str, got)) if len(got) > 1 else got[0] if got else None


def _notes(src, res: dict, cfg: dict, begin: date, end: date) -> List[str]:
    """What the run says about candles that are not stored, in words: which days, what it did there."""
    out: List[str] = []
    hist, have = res["hist"], {ix: set(src.days[ix]) for ix in core.INDEXES}
    held = {ix: {d for d, n in src._n[ix].items() if n >= core.MIN_CANDLES} for ix in core.INDEXES}
    look = begin - timedelta(days=int(core.BACK * 1.55) + 8)                    # what the first days are compared with
    due = set(idd.finished_sessions(look, end)) | {d for ix in core.INDEXES for d in held[ix] if look <= d <= end and d.weekday() < 5}
    for ix in core.INDEXES:
        first = data.FIRST_DAY[ix]
        if ix == "S" and not cfg["sensex_expiry_on"]:
            continue
        name = data.WORDS[ix]
        gone = {d for d in due if d >= first and (d not in have[ix] or (ix, d) in hist.gaps)}
        if ix == "S" and "S" not in src.files:
            if end >= first:
                out.append(f"This machine has no Sensex history: the days Sensex's own weekly contract ended were tested on NIFTY. {idd.GET_THEM}")
            continue
        live = {d for d in gone if (ix, d) in hist.live}
        inside, before = {d for d in gone if d >= begin}, {d for d in gone - live if d < begin}
        if inside:
            what = f"{idd.these(inside)} {'was' if len(inside) == 1 else 'were'} not tested" if ix == "N" else "where Sensex's weekly contract ended, NIFTY was tested instead"
            out.append(f"{name} candles are missing for {idd.days_words(inside)}: {what}, and the days after can differ from live. {idd.GET_THEM}")
        if before:
            out.append(f"{name} candles are missing for {idd.days_words(before)}, before the first day of this run. Ember compares each day with the 30 sessions "
                       f"before it, so the first trades of this run can differ from live. {idd.GET_THEM}")
        back = sum(first <= d < begin for d in have[ix])
        if not before and back < core.BACK and (begin - first).days > core.BACK * 1.55 + 8:       # (the first weeks of what can be stored have no more)
            out.append(f"{name}: only {back} session{'s are' if back != 1 else ' is'} stored before the first day of this run. Ember compares each day with the 30 "
                       f"sessions before it, so the first trades of this run can differ from live. {idd.GET_THEM}")
        if live:
            out.append(f"{name}: for {idd.days_words(live)} the run compared with what the app itself had seen while it ran.")
    return out


def _book(t: dict) -> EmberTrade:
    side, off, left = data.SIDES[t["side"]], t["off"], t["left"]
    pts = round((t["idx_out"] - t["idx_in"]) * (1 if side == "CE" else -1), 2)
    where = "at the money" if off == 0 else f"{abs(off)} strike{'s' if abs(off) > 1 else ''} {'in' if off < 0 else 'out of'} the money"
    ends = "expiry day" if left == 0 else f"{left} session{'s' if left > 1 else ''} left"
    how = {"late": " · exit price from a later minute", "modelled": " · exit price worked out"}.get(t["how"], "")
    t_in, t_out = data.epoch(t["day"], t["m_in"]), data.epoch(t["day"], t["m_out"])
    s = EmberTrade(
        tradingsymbol=t["symbol"], symbol=t["symbol"], instrument_type=side, strike=float(t["strike"]), expiry=t["expiry"],
        direction="BUY", entry_ts=t_in, entry_price=round(t["entry_price"], 2), sl=round(t["stop"], 2),
        tp=round(t["target"], 2) if t["target"] is not None else None, exit_ts=t_out, exit_price=round(t["exit_price"], 2),
        exit_reason=t["why"], qty=int(t["qty"]), leg=t["part"], underlying=data.NAMES[t["ix"]], dte=left, lots=int(t["lots"]),
        condition=(f"{PART_WORDS[t['part']]} · signal {core.hm(t['m_sig'])} · {where} · {ends} | {data.WORDS[t['ix']]} "
                   f"{t['idx_in']:.2f} → {t['idx_out']:.2f} = {pts:+.2f} pts{how}"),
        ambiguous_fill=t["how"] == "modelled", entry_spot=round(t["idx_in"], 2), exit_spot=round(t["idx_out"], 2),
        points=pts, hold_min=(t_out - t_in) // 60)
    s.ambiguous = s.ambiguous_fill
    s.pnl = s.gross = round(t["gross"], 2)
    s.charges = round(t["charges"], 2)
    s.net_pnl = s.net = round(t["net"], 2)
    return s


def _summarize(trades: List[EmberTrade], diag: dict) -> dict:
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
    s["diag_ember"] = diag
    return s
