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
#   * Real candles only. A cycle whose sold or hedge strike has no price at the
#     entry minute enters nothing (counted).
#   * The corpus holds about ATM ±500 points. A leg that drifts out of it goes
#     dark: SL/TP checks carry its last close, and the spread value is held in
#     0..width. At the expiry exit a leg with no print in the last
#     stale_minutes is valued at intrinsic off the NIFTY spot (dark_marks).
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
        pick_hedge, levels, walk, settle_pair, intrinsic, short_pnl, long_pnl,
    )
    from app.backtest.exs.exs_daily_ohlc import OFFICIAL_OC
    from app.backtest.ic3.ic3_engine import cycle_position, expiry_session, entry_close
except ImportError:  # standalone test harness
    from exs_engine import (  # type: ignore
        MODES, MODE_LETTER, signal_of, side_for, pick_atm, pick_premium,
        pick_hedge, levels, walk, settle_pair, intrinsic, short_pnl, long_pnl,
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
    "hedge_mode": "points",        # points | premium
    "hedge_width": 300.0,          # points mode: at least this far further OTM
    "hedge_premium_max": 20.0,     # premium mode: highest premium <= this, further OTM
    "sl_val": 0.0, "sl_mode": "pts",   # on the net spread; 0 = off
    "tp_val": 0.0, "tp_mode": "pts",
    "lots": 1, "lot_size": 65,
    "signal_source": "official",   # official (falls back to 1m per day) | 1m
    "stale_minutes": 15,
}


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
    out["hedge_mode"] = "premium" if str(out["hedge_mode"]).lower() == "premium" else "points"
    out["sl_mode"] = "pct" if str(out["sl_mode"]) == "pct" else "pts"
    out["tp_mode"] = "pct" if str(out["tp_mode"]) == "pct" else "pts"
    out["signal_source"] = "1m" if str(out["signal_source"]).lower() == "1m" else "official"
    for k in ("atm_offset", "lots", "lot_size", "stale_minutes"):
        out[k] = int(float(out[k]))
    for k in ("premium_max", "hedge_width", "hedge_premium_max", "sl_val", "tp_val"):
        out[k] = float(out[k])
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
        "ambiguous_fills": 0,
        "legs": 2 * len(spreads),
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

        def _leg_row(sym, side, strike, exp_iso, direction, qty, e_ts, e_px, x_ts, x_px, reason, tag,
                     mae=None, mfe=None):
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
                entry_price=round(e_px, 2), sl=None, tp=None, exit_ts=x_ts,
                exit_price=round(x_px, 2), exit_reason=reason, qty=qty, condition=tag,
                pnl=round(gross, 2), charges=round(charges, 2),
                net_pnl=round(gross - charges, 2), gross=round(gross, 2),
                net=round(gross - charges, 2), max_adverse=mae, max_favorable=mfe)
            trades.append(t)
            return t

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
            ladder = _cands(day_start, want, side, entry_ts)
            if not ladder:
                diag["skipped_uncovered"] += 1
                write_audit_log(f"[BACKTEST][{strategy_id}] {d}: {want} {side} not in corpus — no entry")
                continue
            lad3 = [(k_, s_, p_) for k_, s_, p_, _ in ladder]
            if cfg["strike_selection"] == "atm":
                spot = src.spot_at(underlying, entry_ts)
                if spot is None:
                    diag["skipped_no_spot"] += 1
                    continue
                sell = pick_atm(lad3, spot, side, cfg["atm_offset"])
            else:
                spot = src.spot_at(underlying, entry_ts)
                sell = pick_premium(lad3, cfg["premium_max"])
            if sell is None:
                diag["skipped_no_strike"] += 1
                continue
            hedge = pick_hedge(lad3, side, sell[0], cfg["hedge_mode"], cfg["hedge_width"],
                               cfg["hedge_premium_max"])
            if hedge is None:
                diag["skipped_no_hedge"] += 1
                continue
            credit = sell[2] - hedge[2]
            if credit <= 0:
                diag["skipped_no_credit"] += 1
                continue
            width = abs(hedge[0] - sell[0])
            sl, tp = levels(credit, cfg["sl_val"], cfg["sl_mode"], cfg["tp_val"], cfg["tp_mode"])
            e_ts = next(t_ for k_, s_, p_, t_ in ladder if s_ == sell[1]) + 60
            h_ts = next(t_ for k_, s_, p_, t_ in ladder if s_ == hedge[1]) + 60
            lots = _comp.scale_lots(cfg["lots"], d) if _comp.on else cfg["lots"]
            qty = int(lots) * lot_size

            # exit window: the expiry session at exit_time, or the end of the range
            in_range = exp_sess <= date_to and exp_sess in corpus_set
            end_day = exp_sess if in_range else max(x for x in corpus_days if x <= date_to)
            end_ts = _day_start_epoch(end_day) + (exit_min if in_range else 15 * 60 + 30) * 60
            sc = [{"ts": x.ts, "close": x.close}
                  for x in src.candles_1m_for_symbol_range(sell[1], entry_ts, end_ts)]
            hc = [{"ts": x.ts, "close": x.close}
                  for x in src.candles_1m_for_symbol_range(hedge[1], entry_ts, end_ts)]
            w = walk(sc, hc, entry_ts, end_ts, sell[2], hedge[2], width, sl, tp)
            diag["clamped_minutes"] += w["clamped"]
            if w["hit"]:
                x_ts, reason = w["exit_ts"], w["hit"]
                xs, xh = w["sell"], w["hedge"]
                diag["sl_exits" if reason == "SL" else "tp_exits"] += 1
            elif in_range:
                x_ts, reason = end_ts, "EXPIRY"
                diag["expiry_exits"] += 1
                xs, xh = w["sell"], w["hedge"]
                stale_lim = end_ts - cfg["stale_minutes"] * 60 - 60
                spot_x = None
                for leg, strike, ts_ in (("s", sell[0], w["sell_ts"]), ("h", hedge[0], w["hedge_ts"])):
                    if ts_ is not None and ts_ >= stale_lim:
                        continue
                    if spot_x is None:
                        spot_x = src.spot_at(underlying, end_ts)
                    if spot_x is None:
                        diag["dark_no_spot"] += 1
                        continue
                    diag["dark_marks"] += 1
                    if leg == "s":
                        xs = intrinsic(side, strike, spot_x)
                    else:
                        xh = intrinsic(side, strike, spot_x)
            else:
                x_ts, reason = end_ts, "EOR"
                diag["eor_exits"] += 1
                xs, xh = w["sell"], w["hedge"]
            xs, xh, adj = settle_pair(side, sell[0], hedge[0], xs, xh)
            diag["pair_adjusted"] += 1 if adj else 0
            tag = f"{letter}·{sig}"
            mae = round(w["worst"] - credit, 2)
            mfe = round(credit - w["best"], 2)
            a = _leg_row(sell[1], side, sell[0], want, "SELL", qty, e_ts, sell[2], x_ts, xs,
                         reason, tag + "·S", mae, mfe)
            b = _leg_row(hedge[1], side, hedge[0], want, "BUY", qty, h_ts, hedge[2], x_ts, xh,
                         reason, tag + "·H")
            spreads.append({"entry_ts": e_ts, "exit_ts": x_ts,
                            "gross": a.pnl + b.pnl, "charges": a.charges + b.charges,
                            "net": a.net_pnl + b.net_pnl})
            diag["entries"] += 1
            diag["entries_" + side.lower()] += 1
            busy_until = exp_sess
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
        f"hedge {diag['skipped_no_hedge']}, dark {diag['dark_marks']}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg,
            "trades": trades, "strategy_id": strategy_id}
