# backend/app/backtest/snx/backtest_snx_runner.py
#
# ── SNX_V1_20261228 ── SNX_V1 "Sphinx" runner (TD-390): Sensex weekly options, bought: weekend trade, evening trade, morning
# breakout, range break (studies TD-386 and TD-405; ── SNX_WEEKEND_20261229 ── the weekend trade and the yesterday rule). The rules are in app/engine/snx_v1/sphinx_core.py, the stored candles
# in sphinx_data.py, the simulation in sphinx_sim.py; this file checks the settings and books the trades the way every
# runner does.
#
#   R1  Data: corpus/SENSEX.db, backtest.db (NIFTY, gaps from recorder/NIFTY.db) and corpus/BANKNIFTY.db, all beside
#       db_path and read-only. A session = a day with 200 or more one-minute Sensex candles, weekend sessions included.
#       Sensex weekly options are whole from 1 Aug 2023: an earlier start begins there.
#   R2  Contract: the nearest weekly expiry on or after the day. The option chains of all three indexes are read once and
#       kept in sphinx_lines.db beside the stores (engine/snx_v1/sphinx_lines.py): the first run over years takes a few
#       minutes, later ones do not. The file is a cache: it may be deleted.
#   R3  Fills, stops, the timed sale and the one-position book: see sphinx_sim.py. ── LIVE_FILL_20261229 ── fill_moment "open" (default) = buys
#       and timed sales at the open of the minute after the signal, when the live engine trades; "close" = at that minute's
#       close, as the study did and every run did until 29 Dec 2026. A whole form or stored run without the field is such a run
#       and keeps "close"; a call that names only a few fields has the default.
#   R4  Slippage: slippage_pct of the index at the signal minute (0.0025 % = Rs 2 a unit at 80,000), against the trade on
#       both fills. Charges at BSE's exchange rate (0.0325 % of the premium).
#   R5  The run reads up to 59 sessions before date_from (the price check and the gauge look back) and the session after
#       date_to (it sells the last weekend or evening option). No trade is opened there.
#   R7  ── INDEX_RECORDER_20261229 ── (DEF-410) Days whose candles are not stored are named in diag "data_notes", with what that
#       means for the run (_notes). A weekend or evening option whose next session is not stored is left out, never sold a day later.
#   R6  25 units a lot on every day (── SNX_LOT25_20270101 ──); lot_size 0, as in the runs stored before 1 Jan 2027 = the
#       contract's own lot: 20 units, 25 from the expiry of 7 Jan 2027 on.

from __future__ import annotations

import bisect
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

from app.backtest.snx import sphinx_data as data
from app.backtest.snx import sphinx_sim as sim
from app.backtest.util import index_days as idd
from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1 import sphinx_lines as lines

UNDERLYING = "SENSEX"
LOT, NEW_LOT, NEW_LOT_FROM = 20, 25, "2027-01-07"      # R6: units a lot, by the expiry
BACK_DAYS = 125                            # calendar days that hold 59 + 14 sessions (R5)
AFTER_DAYS = 14

DEFAULTS: dict = {**core.FLAT_DEFAULTS, "lot_size": 25, "slippage_pct": 0.0025, "fill_moment": "open"}
FILL_MOMENTS = ("open", "close")           # ── LIVE_FILL_20261229 ── the open of a minute = when the live engine trades; its close = runs from before
_BOOLS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, bool))
_INTS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, int) and not isinstance(v, bool))
_FLOATS = tuple(k for k, v in DEFAULTS.items() if isinstance(v, float))
_TIMES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, str) and k != "fill_moment")
LEG_WORDS = {"weekend": "Weekend trade", "evening": "Evening trade", "morning": "Morning breakout", "break": "Range break"}


@dataclass
class SphinxTrade:
    """persist_run-compatible attribute surface (object, like BeaconTrade)."""
    tradingsymbol: str
    symbol: str
    instrument_type: str
    strike: Optional[float]
    expiry: Optional[str]
    direction: str
    entry_ts: int
    entry_price: float
    sl: Optional[float]                # the option's stop (premium), None for the weekend and the evening trade
    tp: Optional[float]                # the option's target (premium), morning trade only
    exit_ts: int
    exit_price: float
    exit_reason: str
    qty: int
    condition: str
    leg: str = ""                      # weekend | evening | morning | break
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
        if len(m) != 2 or not (0 <= int(m) < 60):
            return None
        v = core.mm(f"{int(h):02d}:{m}")
        return v if 0 <= v < core.NB else None
    except (TypeError, ValueError):
        return None


def merge_cfg(override: Optional[dict]) -> tuple:
    """-> (config, reason). A value that cannot be read is an error, never a silent default."""
    cfg = {**DEFAULTS, **{k: v for k, v in (override or {}).items() if k in DEFAULTS}}
    new = {"weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max"}
    whole = bool(override) and set(DEFAULTS) - new - {"fill_moment"} <= set(override)
    if whole and "fill_moment" not in override:
        cfg["fill_moment"] = "close"                      # ── LIVE_FILL_20261229 ── a run from before the setting repeats as it was
    if whole and not new & set(override):
        cfg.update(weekend_on=False, yesterday_max=0)     # ── SNX_WEEKEND_20261229 ── a whole form of before these rules: its run as it was meant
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
            if cfg[k] < 0:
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
    if not any(c[f"{leg}_on"] for leg in core.LEGS):
        return "Turn on at least one of the weekend trade, the evening trade, the morning breakout and the range break"
    if c["lots"] < 1:
        return "Lots must be 1 or more"
    if c["itm_steps"] > 10:
        return "At most 10 strikes in the money"
    if c["weekend_on"] or c["evening_on"]:
        if not (core.NOW_M[0] <= m["evening_read"] <= core.mm("15:20")):
            return "Weekend and evening trade: the reading time must be from 14:45 to 15:20"
    if c["weekend_on"]:                                    # ── SNX_WEEKEND_20261229 ──
        if m["weekend_sell"] > core.mm("15:00"):
            return "Weekend trade: the sale of the next session must be at 15:00 at the latest"
        if c["weekend_cap_pct"] <= 0:
            return "Weekend trade: the price limit must be above 0"
        if c["weekend_ema"] < 2:
            return "Weekend trade: the average needs 2 candles or more"
        if c["weekend_gap_days"] < 2:
            return "Weekend trade: a break is 2 days or more"
    if c["evening_on"]:
        if m["evening_sell"] > core.mm("15:00"):
            return "Evening trade: the sale the next day must be at 15:00 at the latest"
        if c["evening_cap_pct"] <= 0:
            return "Evening trade: the price limit must be above 0"
    if c["morning_on"]:
        if c["bb_len"] < 2 or c["rsi_len"] < 2:
            return "Morning breakout: Bollinger and RSI lengths must be 2 or more"
        if c["bb_mult"] <= 0:
            return "Morning breakout: the Bollinger band needs a width above 0"
        if not (0 <= c["rsi_low"] < c["rsi_high"] <= 100):
            return "Morning breakout: the RSI marks must be from 0 to 100, the low one under the high one"
        if m["morning_until"] + sim.BUY_WAIT >= m["morning_out"]:
            return f"Morning breakout: the last signal must be more than {sim.BUY_WAIT} minutes before the sale ({c['morning_out']})"
        if c["morning_cap_pct"] <= 0:
            return "Morning breakout: the price limit must be above 0"
        if c["morning_stop_pct"] >= 100:
            return "Morning breakout: the stop must be under 100% (0 = no stop)"
    if c["break_on"]:
        if m["break_from"] < 1 or m["break_from"] > m["break_until"]:
            return "Range break: the first signal time must be after 09:15 and not after the last one"
        if c["break_lookback"] < 1:
            return "Range break: the look back must be 1 minute or more"
        if m["break_until"] + sim.BUY_WAIT >= m["break_out"]:
            return f"Range break: the last signal must be more than {sim.BUY_WAIT} minutes before the sale ({c['break_out']})"
        if c["break_cap_pct"] <= 0:
            return "Range break: the price limit must be above 0"
        if c["break_stop_pct"] >= 100:
            return "Range break: the stop must be under 100% (0 = no stop)"
    return ""


def lot_of(cfg: dict) -> Callable[[str], int]:
    """expiry -> units a lot (R6)."""
    own = int(cfg["lot_size"])
    return lambda expiry: own or (NEW_LOT if str(expiry)[:10] >= NEW_LOT_FROM else LOT)


def left_of(sessions: List[date]) -> Callable[[date, str], int]:
    """(day, expiry) -> sessions after the day up to and including the expiry day: the stored ones, after the last of them
    the exchange's calendar."""
    from app.utils.market_hours import is_trading_day
    seen: Dict[tuple, int] = {}

    def f(d: date, expiry: str) -> int:
        k = (d, expiry)
        if k not in seen:
            e = date.fromisoformat(expiry)
            n = bisect.bisect_right(sessions, e) - bisect.bisect_right(sessions, d)
            x = max(d, sessions[-1]) + timedelta(days=1) if sessions else e + timedelta(days=1)
            while x <= e:
                n += is_trading_day(x)
                x += timedelta(days=1)
            seen[k] = n
        return seen[k]
    return f


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "gross_pnl": 0.0,
            "total_charges": 0.0, "net_pnl": 0.0, "max_drawdown": 0.0, "ambiguous_fills": 0}


def _abort(cfg, strategy_id, reason) -> Dict:
    return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
            "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}


def run_snx_backtest(*, db_path: str, strategy_id: str, underlying: str, date_from: date, date_to: date,
                     config_override: Optional[dict] = None,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None, lines_path: Optional[str] = None,
                     held_into: Optional[date] = None) -> Dict:
    """lines_path: where the read option chains are kept; None = sphinx_lines.db beside db_path.
    ── VPS_PARITY_20261229 ── held_into (the parity report only) = the session after date_to: nothing after date_to is read, and a
    weekend or evening option bought on date_to is in the trades as exit_reason "OPEN", with no sale and no money."""
    from app.event_bus.audit_logger import audit_muted
    with audit_muted():
        return _impl(db_path, strategy_id, date_from, date_to, config_override, progress_cb, cancel_cb, lines_path, held_into)


def _impl(db_path, strategy_id, date_from, date_to, config_override, progress_cb, cancel_cb, lines_path, held_into=None) -> Dict:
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
    if date_to < data.FIRST_DAY:
        return _abort(cfg, strategy_id, "Sensex weekly options are stored from 1 Aug 2023 on: nothing to test before that day")
    src = data.open_stores(db_path)
    gone = [data.WORDS[ix] for ix in core.INDEXES if src is None or ix not in src.files]
    if gone:
        if src is not None:
            src.close()
        where = {"Sensex": "Sensex (Dhan)", "BankNifty": "BankNifty (Dhan)", "NIFTY": "NIFTY (Dhan)"}
        return _abort(cfg, strategy_id, f"Sphinx reads Sensex, NIFTY and BankNifty. No {' and no '.join(gone)} history on this machine: "
                                        f"download it on Backtest, Backfill, {' and '.join(where[g] for g in gone)} first")
    store = None
    try:
        begin = max(date_from, data.FIRST_DAY)
        src.load(begin - timedelta(days=BACK_DAYS), date_to + timedelta(days=0 if held_into else AFTER_DAYS))   # ── VPS_PARITY_20261229 ──
        if not any(begin <= d <= date_to for d in src.sessions):
            last = src.sessions[-1] if src.sessions else None
            return _abort(cfg, strategy_id, f"No Sensex session is stored from {begin.isoformat()} to {date_to.isoformat()}"
                                            + (f" (the last one before is {last.isoformat()})" if last and last < begin else ""))
        try:
            store = lines.LinesStore(lines_path or lines.path_for(db_path))
        except (OSError, sqlite3.Error):                  # no room, a folder that cannot be written: work it out for this run only
            store = lines.LinesStore(":memory:")

        def prog(k, n, d, trades):
            if progress_cb:
                progress_cb({"day": k, "total_days": n, "date": d.isoformat(), "trades": trades})

        lot = lot_of(cfg)
        res = sim.run(src, store, cfg, start=date_from, end=date_to, first_day=data.FIRST_DAY, lot_of=lot,
                      slip_pct=float(cfg["slippage_pct"]), left_of=left_of(src.sessions), progress=prog, cancelled=cancel_cb, sold_in=_sold_in(src, begin, date_to),
                      charges=lambda a, b, q: charges_for_long_trade(entry_price=a, exit_price=b, qty=q, exchange="BSE").total_charges,
                      held_into=held_into)
    finally:
        if store is not None:
            store.close()
        src.close()

    trades = [_book(t) for t in res["trades"] if t["why"] != "open"]
    held = [_book_open(t) for t in res["trades"] if t["why"] == "open"]      # ── VPS_PARITY_20261229 ──
    diag = {"underlying": UNDERLYING, "lot_size": trades[-1].qty // int(cfg["lots"]) if trades else lot(date_to.isoformat()),
            "started": begin.isoformat(), "days_total": res["days"], "days_traded": res.get("days_traded", 0),
            "days_no_options": res["no_options"], "days_no_gauge": res["no_gauge"], "days_moved": src.moved,
            "chains_read_now": res["built"],
            "exits_late": sum(1 for t in res["trades"] if t["how"] == "late"),
            "exit_estimates": sum(1 for t in res["trades"] if t["how"] == "modelled")}
    for ix, n in res["missing"].items():
        if n:
            diag[f"days_no_{data.WORDS[ix].lower()}_chain"] = n
    for ix in core.INDEXES:                                # ── INDEX_RECORDER_20261229 ── only when there is something to say
        n = sum(d in src.recorded.get(ix, ()) for d in res["span"])
        if n:
            diag[f"days_recorded_{data.WORDS[ix].lower()}"] = n
        n = len(res["live"].get(ix, ()))                   # also of the sessions the first days look back on
        if n:
            diag[f"days_gauge_seen_by_app_{data.WORDS[ix].lower()}"] = n
    notes = _notes(src, res, cfg, begin, date_to)
    if notes:
        diag["data_notes"] = notes
    for leg, n in res["signals"].items():
        diag[f"signals_{leg}"] = n
    for t in trades:
        diag[f"trades_{t.leg}"] = diag.get(f"trades_{t.leg}", 0) + 1
        diag[f"net_{t.leg}"] = round(diag.get(f"net_{t.leg}", 0.0) + t.net_pnl, 2)
        diag[f"exits_{t.exit_reason.lower()}"] = diag.get(f"exits_{t.exit_reason.lower()}", 0) + 1
    for why, n in sorted(res["skipped"].items()):
        diag["skip: " + why] = n
    summary = _summarize(trades, diag)
    write_audit_log(f"[BACKTEST][{strategy_id}] {UNDERLYING} {begin}..{date_to}: {summary['total_trades']} trades, "
                    f"net {summary['net_pnl']:,.0f}, DD {summary['max_drawdown']:,.0f}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg, "trades": trades + held,
            "strategy_id": strategy_id}


def _not_there(src, a: date, b: date) -> set:
    """── INDEX_RECORDER_20261229 ── The trading days from a to b without Sensex candles: the exchange's calendar knows them, or the
    other two indexes have them (not the special sessions of a Saturday or Sunday: the app does not trade them)."""
    held = {d for ix in ("N", "B") for d, n in src._n[ix].items() if n >= core.MIN_CANDLES and a <= d <= b and d.weekday() < 5}
    return (held | set(idd.finished_sessions(a, b))) - set(src.sessions)


def _sold_in(src, begin: date, end: date) -> Dict[date, date]:
    """── INDEX_RECORDER_20261229 ── {a tested session: the trading day after it}, only where that day is not stored."""
    from app.utils.market_hours import is_trading_day
    s, out = src.sessions, {}
    gone = sorted(_not_there(src, begin, s[-1]))
    for d, nxt in zip(s, s[1:] + [None]):
        if not begin <= d <= end:
            continue
        x = next((g for g in gone if d < g), None) if nxt else d + timedelta(days=1)
        while nxt is None and not is_trading_day(x):
            x += timedelta(days=1)
        if x is not None and (nxt is None or x < nxt):
            out[d] = x
    return out


def _notes(src, res: dict, cfg: dict, begin: date, end: date) -> List[str]:
    """── INDEX_RECORDER_20261229 ── What the run says about candles that are not stored, in words: which days, what it did there."""
    out: List[str] = []
    span, gaps, live = [d for d in res["span"] if d.weekday() < 5], res["gaps"], res["live"]
    USUAL = "no usual range yet"

    def cause(ix, d) -> set:
        """The days whose candles are missing when index ix cannot be read on day d: that day, or some of those its usual day range is made of."""
        if (ix, d) not in gaps:
            return set()
        if gaps[(ix, d)] != USUAL:
            return {d}
        i = src._pos[d]
        return {x for x in src.sessions[max(0, i - core.RANGE_DAYS):i] if src.index_day(ix, x) is None}

    # Sensex: a session without it is not there at all; a session without its options is not tested.
    lost = _not_there(src, begin, end) | {d for d in span if gaps.get(("S", d), USUAL) != USUAL}
    if lost:
        out.append(f"Sensex candles are missing for {idd.days_words(lost)}: {idd.these(lost)} {'was' if len(lost) == 1 else 'were'} not tested, "
                   f"and the days after can differ from live. {idd.GET_THEM}")
    night = " and ".join(w for w, on in (("weekend", cfg["weekend_on"]), ("evening", cfg["evening_on"])) if on)
    named = {"S": set(lost)}
    for ix in ("N", "B"):
        by = {d: cause(ix, d) for d in span if d not in lost}
        by = {d: c for d, c in by.items() if c}
        why = named[ix] = set().union(*by.values())       # the days without candles
        late = {d for d in by if gaps[(ix, d)] == USUAL}  # the days that only miss the usual day range because of them
        seen = {d for d in by if d in live.get(ix, ())}
        blind = set(by) - seen
        other = "B" if ix == "N" else "N"
        few = "one index" if any((other, d) in gaps and d not in live.get(other, ()) for d in blind) else "two indexes"
        say = []
        if cfg["break_on"] and blind:
            on = f" on {idd.days_words(blind)}" if seen else ""
            which = "the days after can" if not blind & why else f"{idd.these(blind & why)} {'and the days after ' if blind & late else ''}can"
            say.append(f"The range break was judged on {few} instead of three{on}, so {which} differ from live.")
        if cfg["break_on"] and seen:
            say.append(f"The range break used what the app itself had read while it ran{' on ' + idd.days_words(seen) if blind else ''}.")
        if night and any(gaps[(ix, d)] in ("no index candles", USUAL) for d in by):
            say.append(f"The {night} trade was judged without {data.WORDS[ix]}{' as well' if say else ', so it can differ from live'}.")
        if say:
            out.append(f"{data.WORDS[ix]} candles are missing for {idd.days_words(why)}. {' '.join(say)} {idd.GET_THEM}")
    # what the first days look back on: the gauge over 20 sessions, the evening trade's price check over 59
    for ix in core.INDEXES:
        far = core.USUAL_BACK if ix == "S" and cfg["evening_on"] and cfg["evening_price_check"] else core.GAUGE_DAYS if cfg["break_on"] else 0
        past = [d for d in res["before"][-far:] if d.weekday() < 5] if far else []
        if not past:
            continue
        seen = {d for d in past if cause(ix, d) and d in live.get(ix, ())}
        blind = set().union(*(cause(ix, d) for d in past if d not in seen)) | (_not_there(src, past[0], begin - timedelta(days=1)) if ix == "S" else set())
        for days, words in ((blind - named[ix], "Sphinx compares each day with the sessions before it, so the first trades of this run can differ from live."),
                            (set().union(*(cause(ix, d) for d in seen)) - blind - named[ix], "The range break used what the app itself had read while it ran.")):
            if days:
                out.append(f"{data.WORDS[ix]} candles are missing for {idd.days_words(days)}, before the first day of this run. {words} {idd.GET_THEM}")
    if res["unsold"]:
        n = len(res["unsold"])
        out.append(f"Sphinx asked for a trade on the evening of {idd.days_words(res['unsold'])}. {'It is' if n == 1 else 'They are'} left out: "
                   f"the session{'' if n == 1 else 's'} {'it' if n == 1 else 'they'} would be sold in {'is' if n == 1 else 'are'} not stored.")
    return out


def _reason(t: dict) -> str:
    if t["why"] == "stop":
        return "SL"
    if t["why"] == "target":
        return "TP"
    return "NEXT_MORNING" if t["leg"] in core.NIGHTS else "TIME"


def _book(t: dict) -> SphinxTrade:
    side, off = data.SIDES[t["side"]], t["off"]
    pts = round((t["idx_out"] - t["idx_in"]) * (1 if side == "CE" else -1), 2)
    where = "at the money" if off == 0 else f"{abs(off)} strike{'s' if abs(off) > 1 else ''} {'in' if off < 0 else 'out of'} the money"
    how = {"late": " · exit price from a later minute", "modelled": " · exit price worked out"}.get(t["how"], "")
    words = f" · {t['words']}" if t["words"] else ""
    t_in, t_out = data.epoch(t["day"], t["m_in"]), data.epoch(t["exit_day"], t["m_out"])
    s = SphinxTrade(
        tradingsymbol=t["symbol"], symbol=t["symbol"], instrument_type=side, strike=float(t["strike"]), expiry=t["expiry"],
        direction="BUY", entry_ts=t_in, entry_price=round(t["entry_price"], 2),
        sl=round(t["stop"], 2) if t["stop"] is not None else None, tp=round(t["target"], 2) if t["target"] is not None else None,
        exit_ts=t_out, exit_price=round(t["exit_price"], 2), exit_reason=_reason(t), qty=int(t["qty"]), leg=t["leg"],
        condition=(f"{LEG_WORDS[t['leg']]} · signal {core.hm(t['m_sig'])}{words} · {where} | Sensex "
                   f"{t['idx_in']:.2f} → {t['idx_out']:.2f} = {pts:+.2f} pts{how}"),
        ambiguous_fill=t["how"] == "modelled", entry_spot=round(t["idx_in"], 2), exit_spot=round(t["idx_out"], 2),
        points=pts, hold_min=(t_out - t_in) // 60)
    s.ambiguous = s.ambiguous_fill
    s.pnl = s.gross = round(t["gross"], 2)
    s.charges = round(t["charges"], 2)
    s.net_pnl = s.net = round(t["net"], 2)
    return s


def _book_open(t: dict) -> SphinxTrade:
    """── VPS_PARITY_20261229 ── a weekend or evening option that is bought and not sold yet."""
    side = data.SIDES[t["side"]]
    return SphinxTrade(
        tradingsymbol=t["symbol"], symbol=t["symbol"], instrument_type=side, strike=float(t["strike"]), expiry=t["expiry"],
        direction="BUY", entry_ts=data.epoch(t["day"], t["m_in"]), entry_price=round(t["entry_price"], 2), sl=None, tp=None,
        exit_ts=None, exit_price=None, exit_reason="OPEN", qty=int(t["qty"]), leg=t["leg"],
        condition=f"{LEG_WORDS[t['leg']]} · signal {core.hm(t['m_sig'])} · still held", entry_spot=round(t["idx_in"], 2))


def _summarize(trades: List[SphinxTrade], diag: dict) -> dict:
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
    s["diag_snx"] = diag
    return s
