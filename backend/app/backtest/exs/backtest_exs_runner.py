# backend/app/backtest/exs/backtest_exs_runner.py
#
# ── EXS_BACKTEST_20261205 ── EXS_V1 ("Exodus") backtest runner. BACKTEST ONLY.
#
# Rules live in exs_engine.py (pure, unit-tested). This file is the plumbing:
# the cycle calendar (shared with IC_V3), the expiry-day signal, strike + hedge
# selection on the entry-minute ladder, candles from entry to exit, charges,
# ICTrade rows (two per spread: SELL + BUY hedge) and the DIAG funnel.
#
# Data honesty:
#   * Signal = the OFFICIAL NIFTY open/close of the expiry session
#     (exs_daily_ohlc.py). A day missing there falls back to the 1m SPOT corpus
#     (09:15 open, last close) and is counted (signal_from_1m).
#   * The sold leg is always a real print; a cycle whose sold strike has no
#     price at the entry minute enters nothing (counted).
#   * ── EXS_SYNTH_HEDGE_20261205 ── the hedge follows the VET / TMA V2 / IC
#     convention: a REAL strike first (premium mode: the dearest further-OTM
#     strike at or under the cap; points mode: the nearest listed strike at
#     least `width` out). When the corpus has none — a cheap wing is exactly the
#     contract that is not stored — a wing is MODEL-PRICED with the IC synthetic
#     primitives (ic_synth_wing): IV implied off the cheapest real strike on that
#     side at the entry minute, strikes walked out from beyond the real band
#     (premium mode) or set at sold ± width (points mode). It is marked every
#     minute off the 1m SPOT close at that entry IV (TMA V2's convention) so the
#     net-spread SL / TP still sees it. Rows carry a SYN- symbol and
#     synthetic=True; diag hedge_synth / hedge_synth_pnl_gross show how much of a
#     run is modelled. hedge_synth_enabled = False restores "no real hedge → no
#     trade" (counted skipped_no_hedge).
#   * The corpus holds about ATM ±500 points. A leg that drifts out of it goes
#     dark: SL/TP checks carry its last close, and the spread value is held in
#     0..width. At the expiry exit a leg with no print in the last
#     stale_minutes is valued at intrinsic off the NIFTY spot (dark_marks).
#   * ── EXS_IC2_SLTP_20261205 ── SL / TP are IC2's, on the SOLD leg's premium
#     (exs_engine.short_levels / scan_short → ic_v1_engine): touched on the 1m
#     high / low, filled at the level (an overnight-gap open fills at the
#     open), SL before TP in one candle (ambiguous). The hedge is then sold at
#     the next minute's OPEN (reason HEDGE_FLAT); a real hedge with no candle
#     left before the exit window ends is booked at its last close
#     (hedge_flat_stale), a modelled one is priced off spot at that minute.
#   * ── EXS_ADD_LEG_20261206 ── optional ADDITIONAL LEG (add_enabled): while the
#     main sold leg is open, NIFTY spot is watched from the main entry minute;
#     the first 1m SPOT close that has moved add_move_val points (or % of the
#     entry spot) AGAINST the position (down for a sold PE, up for a sold CE)
#     opens ONE more spread on the same side and weekly at the next minute
#     (regular-session closes 09:15–15:28 on trading days only),
#     with its own strike / hedge / model-priced wing / IC2 SL-TP settings
#     (add_* keys) and the main leg's lots. It exits at the same expiry exit or
#     on its own SL / TP. Rows are tagged ·ADD·S / ·ADD·H; its counters are the
#     main ones with an add_ prefix (keys only when the leg is on).
#   * ── EXS_HEDGE_OFF_20261206 ── hedge_mode / add_hedge_mode "off": that leg is
#     sold NAKED — one SELL row, no wing, no HEDGE_FLAT, P&L and margin are the
#     sold leg's alone (diag hedge_off / add_hedge_off).
#   * Lot size is fixed (default 65) as IC V1/V2/V3; lot compounding (Backtest
#     form) sizes each new spread.

from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional

try:
    from app.backtest.exs.exs_engine import (
        MODES, MODE_LETTER, signal_of, side_for, pick_atm, pick_premium,
        pick_hedge, short_levels, scan_short, walk, settle_pair, intrinsic, short_pnl, long_pnl,
        points_wing_strike, PRICE_FLOOR,
    )
    from app.backtest.exs.exs_daily_ohlc import OFFICIAL_OC
    from app.backtest.ic3.ic3_engine import cycle_position, expiry_session, entry_close
except ImportError:  # standalone test harness
    from exs_engine import (  # type: ignore
        MODES, MODE_LETTER, signal_of, side_for, pick_atm, pick_premium,
        pick_hedge, short_levels, scan_short, walk, settle_pair, intrinsic, short_pnl, long_pnl,
        points_wing_strike, PRICE_FLOOR,
    )
    from exs_daily_ohlc import OFFICIAL_OC  # type: ignore
    from ic3_engine import cycle_position, expiry_session, entry_close  # type: ignore

IST = 5 * 3600 + 30 * 60
STRATEGY_ID = "EXS_V1"

DEFAULTS = {
    "mode": "red_ce",              # red_ce | always_ce | red_ce_green_pe | green_pe | always_pe
    "entry_time": "09:18",
    "exit_time": "15:15",          # on the expiry session
    "strike_selection": "atm",     # atm | premium
    "atm_offset": 2,               # strikes; + OTM, - ITM
    "premium_max": 100.0,          # premium mode: highest premium <= this
    "hedge_mode": "points",        # points | premium | off (naked, EXS_HEDGE_OFF_20261206)
    "hedge_width": 300.0,          # points mode: at least this far further OTM
    "hedge_premium_max": 20.0,     # premium mode: highest premium <= this, further OTM
    "hedge_synth_enabled": True,   # no real hedge → model-priced wing (VET / TMA V2 / IC)
    "hedge_skew_mult": 1.0,        # × the modelled wing premium (IC's skew knob)
    "sl_val": 0.0, "sl_mode": "pct",   # IC2: on the SOLD leg's premium; 0 = off
    "tp_val": 0.0, "tp_mode": "pct",
    "lots": 1, "lot_size": 65,
    "signal_source": "official",   # official (falls back to 1m per day) | 1m
    "stale_minutes": 15,
}


# ── EXS_ADD_LEG_20261206 ── filled in only when add_enabled is on, so a run
# without the additional leg keeps its config byte-identical.
ADD_DEFAULTS = {
    "add_move_val": 250.0, "add_move_mode": "pts",      # spot move against the position
    "add_strike_selection": "atm", "add_atm_offset": 0, "add_premium_max": 100.0,
    "add_hedge_mode": "points", "add_hedge_width": 300.0, "add_hedge_premium_max": 20.0,
    "add_hedge_synth_enabled": True,
    "add_sl_val": 0.0, "add_sl_mode": "pct", "add_tp_val": 0.0, "add_tp_mode": "pct",
}
LEG_KEYS = ("strike_selection", "atm_offset", "premium_max", "hedge_mode", "hedge_width",
            "hedge_premium_max", "hedge_synth_enabled", "sl_val", "sl_mode", "tp_val", "tp_mode")


def _on(v) -> bool:
    return str(v).strip().lower() not in ("false", "0", "off", "no", "none", "")


def _hedge_mode(v) -> str:
    """points | premium | off (── EXS_HEDGE_OFF_20261206 ── naked)."""
    v = str(v).strip().lower()
    return v if v in ("premium", "off") else "points"


def _hm_to_min(hm, default_min: int) -> int:
    try:
        h, m = str(hm).strip().split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return default_min


def _day_start_epoch(d: date) -> int:
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)
                ).total_seconds()) - IST


def merge_cfg(cfg: Optional[dict]) -> dict:
    """Config with every default filled in (what the run actually used)."""
    cfg = dict(cfg or {})
    out = dict(DEFAULTS)
    for k, v in cfg.items():
        if v is not None and v != "":
            out[k] = v
    out["mode"] = out["mode"] if out["mode"] in MODES else DEFAULTS["mode"]
    out["strike_selection"] = "premium" if str(out["strike_selection"]).lower() == "premium" else "atm"
    out["hedge_mode"] = _hedge_mode(out["hedge_mode"])
    out["sl_mode"] = "pct" if str(out["sl_mode"]) == "pct" else "pts"
    out["tp_mode"] = "pct" if str(out["tp_mode"]) == "pct" else "pts"
    out["signal_source"] = "1m" if str(out["signal_source"]).lower() == "1m" else "official"
    for k in ("atm_offset", "lots", "lot_size", "stale_minutes"):
        out[k] = int(float(out[k]))
    for k in ("premium_max", "hedge_width", "hedge_premium_max", "sl_val", "tp_val"):
        out[k] = float(out[k])
    out["hedge_synth_enabled"] = str(out["hedge_synth_enabled"]).strip().lower() not in (
        "false", "0", "off", "no")
    out["hedge_skew_mult"] = max(0.1, float(out["hedge_skew_mult"] or 1.0))
    # ── EXS_ADD_LEG_20261206 ── the additional leg's keys exist only when it is on
    if _on(out.get("add_enabled", False)):
        out["add_enabled"] = True
        for k, v in ADD_DEFAULTS.items():
            if out.get(k) is None or out.get(k) == "":
                out[k] = v
        out["add_move_mode"] = "pct" if str(out["add_move_mode"]).lower() == "pct" else "pts"
        out["add_strike_selection"] = ("premium" if str(out["add_strike_selection"]).lower() == "premium"
                                       else "atm")
        out["add_hedge_mode"] = _hedge_mode(out["add_hedge_mode"])
        out["add_hedge_synth_enabled"] = _on(out["add_hedge_synth_enabled"])
        out["add_sl_mode"] = "pct" if str(out["add_sl_mode"]) == "pct" else "pts"
        out["add_tp_mode"] = "pct" if str(out["add_tp_mode"]) == "pct" else "pts"
        out["add_atm_offset"] = int(float(out["add_atm_offset"]))
        for k in ("add_move_val", "add_premium_max", "add_hedge_width", "add_hedge_premium_max",
                  "add_sl_val", "add_tp_val"):
            out[k] = float(out[k])
    else:
        for k in [k for k in out if k.startswith("add_")]:
            out.pop(k)
    out["entry_time"], out["exit_time"] = str(out["entry_time"]), str(out["exit_time"])
    return out


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "gross_pnl": 0.0, "total_charges": 0.0, "net_pnl": 0.0,
            "max_drawdown": 0.0, "ambiguous_fills": 0}


def summarize(spreads: List[dict], diag: dict) -> dict:
    """One trade = one spread (its SELL and BUY legs together)."""
    if not spreads:
        s = _empty_summary()
        s["diag_exs"] = diag
        return s
    eq = peak = mdd = 0.0
    for sp in sorted(spreads, key=lambda x: (x["exit_ts"], x["entry_ts"])):
        eq += sp["net"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    nets = [sp["net"] for sp in spreads]
    wins = sum(1 for n in nets if n > 0)
    return {
        "total_trades": len(spreads), "wins": wins,
        "losses": sum(1 for n in nets if n < 0),
        "win_rate": round(100.0 * wins / len(spreads), 2),
        "gross_pnl": round(sum(sp["gross"] for sp in spreads), 2),
        "total_charges": round(sum(sp["charges"] for sp in spreads), 2),
        "net_pnl": round(sum(nets), 2),
        "max_drawdown": round(mdd, 2),
        "ambiguous_fills": sum(1 for sp in spreads if sp.get("ambiguous")),
        "legs": sum(sp.get("legs", 2) for sp in spreads),
        "diag_exs": diag,
    }


def run_exs_backtest(*, db_path: str, strategy_id: str = STRATEGY_ID,
                     underlying: str = "NIFTY", date_from: date, date_to: date,
                     config_override: Optional[dict] = None,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None) -> Dict:
    """config keys: see DEFAULTS (all optional)."""
    from app.backtest.data.candle_source import CandleSource
    from app.backtest.ic.backtest_ic_runner import ICTrade, _resolve_charges
    from app.backtest.ic.backtest_ic_runner import (   # ── EXS_SYNTH_HEDGE_20261205 ──
        _minute_ladder, _anchor_iv, _spot_from_ladder, STRIKE_STEP)
    from app.backtest.ic import ic_synth_wing as SW
    try:
        from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    except ImportError:
        from app.backtest.engine.backtest_selector import expected_expiry_for_day
    try:
        from app.utils.market_hours import is_trading_day as _cal_trading
    except Exception:
        def _cal_trading(x):
            return x.weekday() < 5
    try:
        from app.event_bus.audit_logger import write_audit_log
    except Exception:
        def write_audit_log(_m):
            return None

    cfg = merge_cfg(config_override)
    entry_min = _hm_to_min(cfg["entry_time"], 9 * 60 + 18)
    exit_min = _hm_to_min(cfg["exit_time"], 15 * 60 + 15)
    lot_size = cfg["lot_size"]
    letter = MODE_LETTER[cfg["mode"]]

    def _abort(reason):
        return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
                "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}

    if cfg["lots"] <= 0:
        return _abort(f"{strategy_id} needs lots > 0")
    if cfg["hedge_mode"] == "points" and cfg["hedge_width"] <= 0:
        return _abort(f"{strategy_id} needs a hedge width > 0")
    add_on = bool(cfg.get("add_enabled"))   # ── EXS_ADD_LEG_20261206 ──
    if add_on and cfg["add_move_val"] <= 0:
        return _abort(f"{strategy_id} additional leg needs a spot move > 0")
    if add_on and cfg["add_hedge_mode"] == "points" and cfg["add_hedge_width"] <= 0:
        return _abort(f"{strategy_id} additional leg needs a hedge width > 0")
    main_lc = {k_: cfg[k_] for k_ in LEG_KEYS}       # the settings one spread is opened with
    add_lc = {k_: cfg["add_" + k_] for k_ in LEG_KEYS} if add_on else None
    from app.backtest.engine.lot_compounding import LotCompounder
    _comp = LotCompounder(cfg, date_from, cfg["lots"])

    charges_short, charges_long = _resolve_charges()
    conn = sqlite3.connect(db_path, timeout=30)
    cur = conn.cursor()
    src = CandleSource(db_path)

    try:
        lo = _day_start_epoch(date_from - timedelta(days=20))
        hi = _day_start_epoch(date_to + timedelta(days=12)) + 86400
        rows = cur.execute(
            """SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') AS d
               FROM backtest_candles_1m
               WHERE underlying = ? AND instrument_type IN ('CE','PE')
                 AND ts >= ? AND ts < ? ORDER BY d""",
            (underlying, lo, hi)).fetchall()
        corpus_days = [date.fromisoformat(r[0]) for r in rows]
        sim_days = [x for x in corpus_days if date_from <= x <= date_to]
        if not sim_days:
            return _abort(f"no {underlying} option data in range")
        corpus_set = set(corpus_days)
        corpus_lo, corpus_hi = corpus_days[0], corpus_days[-1]

        def is_trading(t: date) -> bool:
            if corpus_lo <= t <= corpus_hi:
                return t in corpus_set
            return bool(_cal_trading(t))

        def prev_trading(t: date) -> Optional[date]:
            x = t - timedelta(days=1)
            for _ in range(15):
                if is_trading(x):
                    return x
                x -= timedelta(days=1)
            return None

        def spot_oc_1m(d: date):
            ds = _day_start_epoch(d)
            r = cur.execute(
                "SELECT ts, open, close FROM backtest_candles_1m WHERE underlying=? "
                "AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts",
                (underlying, ds + (9 * 60 + 15) * 60, ds + (15 * 60 + 30) * 60)).fetchall()
            return (float(r[0][1]), float(r[-1][2])) if r else (None, None)

        diag = {
            "mode": cfg["mode"], "mode_letter": letter,
            "cycles_seen": 0, "signal_red": 0, "signal_green": 0, "signal_flat": 0,
            "signal_missing": 0, "signal_from_1m": 0, "no_trade_by_mode": 0,
            "entries": 0, "entries_ce": 0, "entries_pe": 0,
            "skipped_uncovered": 0, "skipped_no_spot": 0, "skipped_no_strike": 0,
            "skipped_no_hedge": 0, "skipped_no_credit": 0,
            "sl_exits": 0, "tp_exits": 0, "expiry_exits": 0, "eor_exits": 0,
            "dark_marks": 0, "dark_no_spot": 0, "pair_adjusted": 0, "clamped_minutes": 0,
            "hedge_real": 0, "hedge_synth": 0, "hedge_synth_fail": 0,
            "hedge_synth_pnl_gross": 0.0, "hedge_synth_enabled": cfg["hedge_synth_enabled"],
            "ambiguous": 0, "gap_fills": 0, "hedge_flat_closes": 0, "hedge_flat_stale": 0,
        }
        trades: List = []
        spreads: List[dict] = []
        busy_until: Optional[date] = None

        def _cands(day_start: int, want: str, side: str, entry_ts: int):
            ladder = []
            for c in (src.contracts_active_on_day(underlying, day_start, expiry=want) or []):
                if c.get("expiry") != want or c.get("instrument_type") != side:
                    continue
                cds = [{"ts": x.ts, "close": x.close}
                       for x in src.candles_1m_for_symbol_day(c["tradingsymbol"], day_start)]
                ec = entry_close(cds, entry_ts)
                if ec is not None and ec[1] > 0:
                    ladder.append((float(c.get("strike") or 0), c["tradingsymbol"], float(ec[1]), ec[0]))
            return ladder

        def _model_wing(day_start: int, entry_ts: int, exp_ts: int, want: str, side: str,
                        sell_k: float, spot: Optional[float], lc: dict):
            """── EXS_SYNTH_HEDGE_20261205 ── a model-priced wing when the corpus
            has no real one. → ((strike, symbol, price), iv) | (None, reason)."""
            week = [c for c in (src.contracts_active_on_day(underlying, day_start, expiry=want) or [])
                    if c.get("expiry") == want]
            meta = {c["tradingsymbol"]: {"strike": c.get("strike")} for c in week}
            lad = _minute_ladder(src, week, day_start, entry_ts - 60)   # the 09:17 close, as the real picks
            tau = SW.tau_years(entry_ts, exp_ts)
            sp = spot if spot else _spot_from_ladder(lad, meta, tau)
            if not sp or sp <= 0:
                return None, "spot"
            anch = _anchor_iv(lad, meta, side, sp, tau)
            if anch is None:
                return None, "iv"
            iv = anch[0]
            is_call = side == "CE"
            if lc["hedge_mode"] == "premium":
                ks = [float((meta.get(sym) or {}).get("strike") or 0) for sym, _px in lad.get(side, [])]
                ks = [k_ for k_ in ks if k_ > 0] + [float(sell_k)]
                start = (max(ks) + STRIKE_STEP) if is_call else (min(ks) - STRIKE_STEP)
                sol = SW.solve_wing_strike(is_call, sp, tau, iv, target_premium=lc["hedge_premium_max"],
                                           strike_step=STRIKE_STEP, start_strike=start,
                                           skew_mult=cfg["hedge_skew_mult"])
                if sol is None:
                    return None, "solve"
                k_, px = sol
            else:
                k_ = points_wing_strike(side, sell_k, lc["hedge_width"], STRIKE_STEP)
                px = SW.price_wing(is_call, sp, k_, tau, iv, skew_mult=cfg["hedge_skew_mult"])
            return (k_, SW.synth_symbol(underlying, want, k_, is_call), px), iv

        def _wing_marks(k_: float, iv: float, is_call: bool, t0: int, t1: int, exp_ts: int):
            """Minute 'candles' for a modelled wing: BS off each 1m SPOT close at the
            entry IV, priced at the end of that minute (ts + 60)."""
            rows_ = cur.execute(
                "SELECT ts, close FROM backtest_candles_1m WHERE underlying=? AND "
                "instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts", (underlying, t0, t1)).fetchall()
            return [{"ts": int(t_), "close": SW.price_wing(is_call, float(c_), k_, SW.tau_years(int(t_) + 60, exp_ts),
                                                           iv, skew_mult=cfg["hedge_skew_mult"])}
                    for t_, c_ in rows_ if c_]

        def _leg_row(sym, side, strike, exp_iso, direction, qty, e_ts, e_px, x_ts, x_px, reason, tag,
                     mae=None, mfe=None, synth_kind=None, sl=None, tp=None, ambiguous=False):
            fn = charges_short if direction == "SELL" else charges_long
            gross = (short_pnl if direction == "SELL" else long_pnl)(e_px, x_px, qty)
            charges = 0.0
            if fn is not None:
                try:
                    cr = fn(entry_price=e_px, exit_price=x_px, qty=qty)
                    charges = float(getattr(cr, "total_charges", 0.0))
                    gross = float(getattr(cr, "gross_pnl", gross))
                except Exception:
                    charges = 0.0
            t = ICTrade(
                tradingsymbol=sym, symbol=sym, instrument_type=side, strike=strike,
                expiry=exp_iso, direction=direction, entry_ts=e_ts,
                entry_price=round(e_px, 2), sl=(round(sl, 2) if sl is not None else None),
                tp=(round(tp, 2) if tp is not None else None), exit_ts=x_ts,
                exit_price=round(x_px, 2), exit_reason=reason, qty=qty, condition=tag,
                ambiguous_fill=bool(ambiguous), ambiguous=bool(ambiguous),
                pnl=round(gross, 2), charges=round(charges, 2),
                net_pnl=round(gross - charges, 2), gross=round(gross, 2),
                net=round(gross - charges, 2), max_adverse=mae, max_favorable=mfe,
                synthetic=bool(synth_kind), synth_kind=synth_kind)
            trades.append(t)
            return t

        def _spread(lc: dict, px: str, day_start: int, entry_ts: int, side: str, want: str,
                    exp_sess: date, tag: str) -> Optional[dict]:
            """Open ONE spread with leg settings `lc` at entry_ts and walk it to its exit
            (IC2 SL / TP or the expiry exit). px = "" for the main leg, "add_" for the
            additional leg (── EXS_ADD_LEG_20261206 ──; its diag counters carry the
            prefix). → {"x_ts": the sold leg's exit, "end_ts"} or None (counted skip)."""
            def bump(key: str, n: int = 1) -> None:
                diag[px + key] = diag.get(px + key, 0) + n

            d_e = date(1970, 1, 1) + timedelta(days=(day_start + IST) // 86400)
            ladder = _cands(day_start, want, side, entry_ts)
            if not ladder:
                bump("skipped_uncovered")
                write_audit_log(f"[BACKTEST][{strategy_id}] {d_e} {((entry_ts + IST) % 86400) // 3600:02d}:{((entry_ts + IST) % 3600) // 60:02d}: {want} {side} not in corpus — no entry")
                return None
            lad3 = [(k_, s_, p_) for k_, s_, p_, _ in ladder]
            if lc["strike_selection"] == "atm":
                spot = src.spot_at(underlying, entry_ts)
                if spot is None:
                    bump("skipped_no_spot")
                    return None
                sell = pick_atm(lad3, spot, side, lc["atm_offset"])
            else:
                spot = src.spot_at(underlying, entry_ts)
                sell = pick_premium(lad3, lc["premium_max"])
            if sell is None:
                bump("skipped_no_strike")
                return None
            naked = lc["hedge_mode"] == "off"   # ── EXS_HEDGE_OFF_20261206 ──
            hedge = None if naked else pick_hedge(lad3, side, sell[0], lc["hedge_mode"], lc["hedge_width"],
                                                  lc["hedge_premium_max"])
            exp_ts = _day_start_epoch(exp_sess) + (15 * 60 + 30) * 60
            h_iv = None                     # ── EXS_SYNTH_HEDGE_20261205 ── set when modelled
            if hedge is None and not naked and lc["hedge_synth_enabled"]:
                try:
                    hedge, why = _model_wing(day_start, entry_ts, exp_ts, want, side, sell[0], spot, lc)
                except Exception:
                    hedge, why = None, "error"
                if hedge is None:
                    bump("hedge_synth_fail")
                    fr = diag.setdefault(px + "hedge_synth_fail_reasons", {})
                    fr[why or "?"] = fr.get(why or "?", 0) + 1
                else:
                    h_iv = why
            if hedge is None and not naked:
                bump("skipped_no_hedge")
                return None
            credit = sell[2] - (hedge[2] if hedge else 0.0)
            if credit <= 0:
                bump("skipped_no_credit")
                return None
            width = abs(hedge[0] - sell[0]) if hedge else float("inf")   # naked: no cap on the value
            sl, tp = short_levels(sell[2], lc["sl_val"], lc["sl_mode"], lc["tp_val"], lc["tp_mode"])
            e_ts = next(t_ for k_, s_, p_, t_ in ladder if s_ == sell[1]) + 60
            h_ts = (None if naked else entry_ts if h_iv is not None
                    else next(t_ for k_, s_, p_, t_ in ladder if s_ == hedge[1]) + 60)
            lots = _comp.scale_lots(cfg["lots"], d_e) if _comp.on else cfg["lots"]
            qty = int(lots) * lot_size

            # exit window: the expiry session at exit_time, or the end of the range
            in_range = exp_sess <= date_to and exp_sess in corpus_set
            end_day = exp_sess if in_range else max(x for x in corpus_days if x <= date_to)
            end_ts = _day_start_epoch(end_day) + (exit_min if in_range else 15 * 60 + 30) * 60
            sc = [{"ts": x.ts, "open": x.open, "high": x.high, "low": x.low, "close": x.close}
                  for x in src.candles_1m_for_symbol_range(sell[1], entry_ts, end_ts)]
            if naked:
                hc = []
            elif h_iv is not None:
                hc = _wing_marks(hedge[0], h_iv, side == "CE", entry_ts, end_ts, exp_ts)
            else:
                hc = [{"ts": x.ts, "open": x.open, "close": x.close}
                      for x in src.candles_1m_for_symbol_range(hedge[1], entry_ts, end_ts)]
            # ── EXS_IC2_SLTP_20261205 ── IC2 stop / target on the sold leg
            hit = scan_short(sc, entry_ts, end_ts, sl, tp, day_start + 86400)
            w = walk(sc, hc, entry_ts, (hit["ts"] + 60) if hit else end_ts,
                     sell[2], hedge[2] if hedge else 0.0, width, None, None)
            bump("clamped_minutes", w["clamped"])
            hx_ts, h_reason, amb = None, None, False
            if hit:
                x_ts, reason, xs = hit["ts"], hit["hit"], hit["fill"]
                amb = hit["ambiguous"]
                bump("sl_exits" if reason == "SL" else "tp_exits")
                bump("ambiguous", 1 if amb else 0)
                bump("gap_fills", 1 if hit["gap"] else 0)
                # the hedge goes at the next minute's OPEN (IC2 HEDGE_FLAT)
                if naked:
                    xh = 0.0
                elif h_iv is not None:
                    hx_ts, h_reason = x_ts + 60, "HEDGE_FLAT"
                    bump("hedge_flat_closes")
                    sp_ = src.spot_at(underlying, hx_ts)
                    xh = (SW.price_wing(side == "CE", sp_, hedge[0], SW.tau_years(hx_ts, exp_ts), h_iv,
                                        skew_mult=cfg["hedge_skew_mult"]) if sp_ else w["hedge"])
                else:
                    hx_ts, h_reason = x_ts + 60, "HEDGE_FLAT"
                    bump("hedge_flat_closes")
                    nxt = next((c_ for c_ in sorted(hc, key=lambda c_: c_["ts"])
                                if hx_ts <= c_["ts"] < end_ts), None)
                    if nxt is not None:
                        hx_ts, xh = int(nxt["ts"]), float(nxt["open"])
                    else:
                        xh = w["hedge"]
                        bump("hedge_flat_stale")
            elif in_range:
                x_ts, reason = end_ts, "EXPIRY"
                bump("expiry_exits")
                xs, xh = w["sell"], w["hedge"]
                stale_lim = end_ts - cfg["stale_minutes"] * 60 - 60
                spot_x = None
                legs_ = [("s", sell[0], w["sell_ts"])] + ([("h", hedge[0], w["hedge_ts"])] if hedge else [])
                for leg, strike, ts_ in legs_:
                    if ts_ is not None and ts_ >= stale_lim:
                        continue
                    if spot_x is None:
                        spot_x = src.spot_at(underlying, end_ts)
                    if spot_x is None:
                        bump("dark_no_spot")
                        continue
                    bump("dark_marks")
                    if leg == "s":
                        xs = intrinsic(side, strike, spot_x)
                    else:
                        xh = intrinsic(side, strike, spot_x)
            else:
                x_ts, reason = end_ts, "EOR"
                bump("eor_exits")
                xs, xh = w["sell"], w["hedge"]
            if not hit and hedge:   # IC2 fills are real prints; only a carried pair is pulled into 0..width
                xs, xh, adj = settle_pair(side, sell[0], hedge[0], xs, xh)
                bump("pair_adjusted", 1 if adj else 0)
            elif not hit:        # ── EXS_HEDGE_OFF_20261206 ── naked: the same 0.05 floor settle_pair gives
                xs = max(PRICE_FLOOR, float(xs))
            mae = round(w["worst"] - credit, 2)
            mfe = round(credit - w["best"], 2)
            a = _leg_row(sell[1], side, sell[0], want, "SELL", qty, e_ts, sell[2], x_ts, xs,
                         reason, tag + "·S", mae, mfe, sl=sl, tp=tp, ambiguous=amb)
            b = (_leg_row(hedge[1], side, hedge[0], want, "BUY", qty, h_ts, hedge[2], hx_ts or x_ts, xh,
                          h_reason or reason, tag + "·H", synth_kind=("wing" if h_iv is not None else None))
                 if hedge else None)
            if naked:
                bump("hedge_off")
            elif h_iv is not None:
                bump("hedge_synth")
                diag[px + "hedge_synth_pnl_gross"] = round(diag.get(px + "hedge_synth_pnl_gross", 0.0) + b.pnl, 2)
            else:
                bump("hedge_real")
            legs = [a] + ([b] if b else [])
            spreads.append({"entry_ts": e_ts, "exit_ts": hx_ts or x_ts, "ambiguous": amb, "add": bool(px),
                            "legs": len(legs), "gross": sum(t.pnl for t in legs),
                            "charges": sum(t.charges for t in legs), "net": sum(t.net_pnl for t in legs)})
            bump("entries")
            bump("entries_" + side.lower())
            return {"x_ts": x_ts, "end_ts": end_ts}

        def _additional(res: dict, entry_ts: int, side: str, want: str, exp_sess: date, tag: str) -> None:
            """── EXS_ADD_LEG_20261206 ── watch spot from the main entry while the main sold
            leg is open; on the first 1m close add_move_val against the position, open the
            additional spread at the next minute."""
            spot0 = src.spot_at(underlying, entry_ts)
            if not spot0:
                diag["add_no_spot"] = diag.get("add_no_spot", 0) + 1
                return
            thr = (spot0 * cfg["add_move_val"] / 100.0 if cfg["add_move_mode"] == "pct"
                   else cfg["add_move_val"])
            stop = min(res["x_ts"], res["end_ts"] - 60)
            rows_ = cur.execute(
                "SELECT ts, close FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                "AND ts>=? AND ts<? ORDER BY ts", (underlying, entry_ts, stop)).fetchall()
            # regular-session closes on trading days only: the SPOT corpus also holds pre-open
            # (09:00–09:14) and special-session rows, where no option trades (entry 09:16–15:29)
            def _in_session(t_: int) -> bool:
                sec = (t_ + IST) % 86400
                day_ = date(1970, 1, 1) + timedelta(days=(t_ + IST) // 86400)
                return (9 * 3600 + 15 * 60) <= sec <= (15 * 3600 + 28 * 60) and day_ in corpus_set
            trig = next((int(t_) for t_, c_ in rows_ if c_ and _in_session(int(t_)) and
                         ((float(c_) - spot0) if side == "CE" else (spot0 - float(c_))) >= thr - 1e-9), None)
            if trig is None:
                diag["add_not_triggered"] = diag.get("add_not_triggered", 0) + 1
                return
            diag["add_triggered"] = diag.get("add_triggered", 0) + 1
            a_ts = trig + 60
            _spread(add_lc, "add_", a_ts - ((a_ts + IST) % 86400), a_ts, side, want, exp_sess, tag + "·ADD")

        for di, d in enumerate(sim_days, start=1):
            if cancel_cb and cancel_cb():
                break
            if progress_cb:
                progress_cb({"day": di, "total_days": len(sim_days), "date": d.isoformat()})
            _comp.begin_day(d, trades)
            if busy_until is not None and d <= busy_until:
                continue
            k, exp = cycle_position(d, expected_expiry_for_day, is_trading)
            exp_sess = expiry_session(exp, is_trading)
            if k != 1 or d == exp_sess:
                continue
            sig_day = prev_trading(d)
            if sig_day is None:
                continue
            diag["cycles_seen"] += 1
            o = c = None
            if cfg["signal_source"] == "official" and sig_day.isoformat() in OFFICIAL_OC:
                o, c = OFFICIAL_OC[sig_day.isoformat()]
            else:
                o, c = spot_oc_1m(sig_day)
                if o is not None:
                    diag["signal_from_1m"] += 1
            sig = signal_of(o, c)
            if sig is None:
                diag["signal_missing"] += 1
                continue
            diag["signal_" + sig.lower()] += 1
            side = side_for(cfg["mode"], sig)
            if side is None:
                diag["no_trade_by_mode"] += 1
                continue

            day_start = _day_start_epoch(d)
            entry_ts = day_start + entry_min * 60
            want = exp.isoformat()
            tag = f"{letter}·{sig}"
            res = _spread(main_lc, "", day_start, entry_ts, side, want, exp_sess, tag)
            if res is None:
                continue
            busy_until = exp_sess
            if add_on:                                   # ── EXS_ADD_LEG_20261206 ──
                _additional(res, entry_ts, side, want, exp_sess, tag)
    finally:
        conn.close()
        try:
            src.close()
        except Exception:
            pass

    trades.sort(key=lambda t: (t.entry_ts or 0, t.direction != "SELL"))
    summary = summarize(spreads, diag)
    if _comp.on:
        summary["lot_compounding"] = _comp.diag()
    write_audit_log(
        f"[BACKTEST][{strategy_id}] {underlying} {date_from}→{date_to} mode {cfg['mode']}: "
        f"{diag['entries']} spreads of {diag['cycles_seen']} cycles, net {summary['net_pnl']}, "
        f"SL {diag['sl_exits']} TP {diag['tp_exits']} expiry {diag['expiry_exits']}, "
        f"skips uncovered {diag['skipped_uncovered']} / strike {diag['skipped_no_strike']} / "
        f"hedge {diag['skipped_no_hedge']}, dark {diag['dark_marks']}, "
        f"wings real {diag['hedge_real']} / modelled {diag['hedge_synth']}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg,
            "trades": trades, "strategy_id": strategy_id}
