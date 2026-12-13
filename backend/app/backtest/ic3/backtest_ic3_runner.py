# backend/app/backtest/ic3/backtest_ic3_runner.py
#
# ── IC3_BACKTEST_20261205 ── IC_V3 ("Ionic") backtest runner. BACKTEST ONLY.
#
# Rules live in ic3_engine.py (pure, unit-tested). This file is the plumbing:
# corpus days, the cycle calendar, strike selection on the 09:18 ladder,
# candles per leg per day, charges, ICTrade rows (persist_run's non-hedge
# branch, same shape as IC_V1/V2) and the DIAG funnel.
#
# Data honesty:
#   * Real candles only — no synthetic strikes. A day whose CE or PE has no
#     strike ≤ cap (or whose expiry is not in the corpus) enters nothing.
#   * A carried leg can leave the corpus's ATM band ("dark"). Mid-week its
#     check uses its last observed close (counted: stale_marks). On the
#     expiry day a dark leg closes at intrinsic off the NIFTY spot (counted:
#     dark_marks) — on its own expiry day that is the defensible value.
#   * Trading days for the cycle count come from the corpus itself (the days
#     that have option candles), so a cycle can never count a day the data
#     does not have; dates before the corpus starts use the NSE calendar.
#   * Lot size is fixed (default 65, NIFTY today), as in IC_V1/V2.
#
# ── IC3_HEDGED_20261213 ── Edition 1 (Bible IC_V3_Ionic_Bible_Ed1, 13 Dec 2026),
# four rules on top, every one OFF unless the config carries it, so an older
# saved config or export reproduces to the rupee:
#   W  wing_max      with each short, buy the same-side strike whose premium is
#                    the dearest ≤ ₹cap (further from the market); sold the minute
#                    its short closes. No real strike ≤ cap in the corpus → priced
#                    from the chain with the IC_SYNTH_WING convention (IV of the
#                    cheapest real strike, SYN- symbol); none at all → the cheapest
#                    real strike, counted in diag (wing_cheapest_fb).
#   C  loss_buf_pct  the daily check closes a short only when it is more than this
#                    % above its entry; smaller losers carry with their stop live.
#   R  reentry_days  a side closed in loss (stop or check) on cycle day 1 is sold
#                    again at the entry time on cycle days 2..N: the dearest strike
#                    ≤ cap again, with its wing, stop, cushion and trail. Once per
#                    side per cycle; the other side is never touched.
#   T  trail_pct     once a short's low has given back this % of its entry premium,
#                    its stop moves to the entry price (engine).

from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional

try:
    from app.backtest.ic3.ic3_engine import (
        cycle_position, expiry_session, is_entry_day, short_sl, select_strike, entry_close,
        short_pnl, run_day, PRICE_FLOOR,
    )
except ImportError:  # standalone test harness
    from ic3_engine import (  # type: ignore
        cycle_position, expiry_session, is_entry_day, short_sl, select_strike, entry_close,
        short_pnl, run_day, PRICE_FLOOR,
    )

try:   # ── IC3_HEDGED_20261213 ── synthetic wing pricing (TMA/VET convention)
    from app.backtest.ic import ic_synth_wing as SW
except ImportError:  # standalone test harness
    SW = None  # type: ignore

IST = 5 * 3600 + 30 * 60
STRATEGY_ID = "IC_V3"

DEFAULT_LEGS = [
    {"id": "L1", "opt_type": "CE", "lots": 24, "premium_max": 85,
     "sl_val": 120, "sl_mode": "pct"},
    {"id": "L2", "opt_type": "PE", "lots": 24, "premium_max": 85,
     "sl_val": 120, "sl_mode": "pct"},
]


def _hm_to_min(hm, default_min: int) -> int:
    try:
        h, m = str(hm).strip().split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return default_min


def _day_start_epoch(d: date) -> int:
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)
                ).total_seconds()) - IST


def norm_leg(raw: dict) -> dict:
    return {
        "id": str(raw.get("id") or ""),
        "opt_type": str(raw.get("opt_type", "CE")).upper(),
        "lots": int(raw.get("lots") or 0),
        "premium_max": float(raw.get("premium_max") or 0),
        "sl_val": float(raw.get("sl_val") or 0),
        "sl_mode": "pts" if str(raw.get("sl_mode", "pct")) == "pts" else "pct",
    }


def merge_cfg(cfg: Optional[dict]) -> dict:
    """Config with every default filled in (what the run actually used)."""
    cfg = dict(cfg or {})
    check = str(cfg.get("check_time") or "15:15")
    out = {
        "entry_time": str(cfg.get("entry_time") or "09:18"),
        "check_time": check,
        "expiry_exit_time": str(cfg.get("expiry_exit_time") or check),
        "entry_days": max(1, int(cfg.get("entry_days") or 3)),
        "lot_size": int(cfg.get("lot_size") or 65),
        "legs": [norm_leg(x) for x in (cfg.get("legs") or DEFAULT_LEGS)],
    }
    for k, v in cfg.items():           # keep anything else the caller sent
        out.setdefault(k, v)
    return out


def _empty_summary() -> dict:
    return {"total_trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "gross_pnl": 0.0, "total_charges": 0.0, "net_pnl": 0.0,
            "max_drawdown": 0.0, "ambiguous_fills": 0}


def summarize(trades: list, diag: dict) -> dict:
    closed = [t for t in trades if t.exit_price is not None]
    if not closed:
        s = _empty_summary()
        s["diag_ic3"] = diag
        return s
    eq = peak = mdd = 0.0
    # legs overlap across days: the equity curve is booked at EXIT time
    for t in sorted(closed, key=lambda x: (x.exit_ts or 0, x.entry_ts or 0, x.condition)):
        eq += t.net_pnl
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    nets = [t.net_pnl for t in closed]
    wins = sum(1 for n in nets if n > 0)
    return {
        "total_trades": len(closed), "wins": wins,
        "losses": sum(1 for n in nets if n < 0),
        "win_rate": round(100.0 * wins / len(closed), 2),
        "gross_pnl": round(sum(t.pnl for t in closed), 2),
        "total_charges": round(sum(t.charges for t in closed), 2),
        "net_pnl": round(sum(nets), 2),
        "max_drawdown": round(mdd, 2),
        "ambiguous_fills": 0,
        "diag_ic3": diag,
    }


def run_ic3_backtest(*, db_path: str, strategy_id: str = STRATEGY_ID,
                     underlying: str = "NIFTY", date_from: date, date_to: date,
                     config_override: Optional[dict] = None,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None) -> Dict:
    """config keys (all optional):
      entry_time        "HH:MM"  09:18  — fills at the close of the 09:17 candle
      check_time        "HH:MM"  15:15  — daily close-the-losers check
      expiry_exit_time  "HH:MM"  = check_time — expiry day: close everything
      entry_days        int      3      — entries on cycle days 1..N
      lot_size          int      65
      legs              [{id, opt_type CE|PE, lots, premium_max, sl_val, sl_mode pct|pts}]
    """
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
    check_min = _hm_to_min(cfg["check_time"], 15 * 60 + 15)
    exp_min = _hm_to_min(cfg["expiry_exit_time"], check_min)
    entry_days = cfg["entry_days"]
    lot_size = cfg["lot_size"]
    legs_cfg = [l for l in cfg["legs"] if l["lots"] > 0 and l["opt_type"] in ("CE", "PE")]
    # ── IC3_HEDGED_20261213 ── Edition 1 rules, each off at 0 / blank
    wing_max = float(cfg.get("wing_max") or 0)        # W
    loss_buf = float(cfg.get("loss_buf_pct") or 0)    # C
    reentry_days = int(cfg.get("reentry_days") or 0)  # R
    trail_pct = float(cfg.get("trail_pct") or 0)      # T
    lost_sides: Dict = {}      # (expiry, side) → day-1 losses; (expiry, side, "re") → re-entries made

    def _abort(reason):
        return {"run_id": None, "aborted": True, "reason": reason, "trades": [],
                "summary": _empty_summary(), "config": cfg, "strategy_id": strategy_id}

    if not legs_cfg:
        return _abort(f"{strategy_id} needs at least one leg with lots > 0")
    # lot compounding (Backtest form, all strategies): NEW entries take the
    # day's lots; legs already open keep theirs
    from app.backtest.engine.lot_compounding import LotCompounder
    _comp = LotCompounder(cfg, date_from, max(l["lots"] for l in legs_cfg))
    legs0 = legs_cfg

    charges_short, charges_long = _resolve_charges()   # ── IC3_HEDGED_20261213 ── wings are long legs
    conn = sqlite3.connect(db_path, timeout=30)
    cur = conn.cursor()
    src = CandleSource(db_path)

    try:
        lo = _day_start_epoch(date_from - timedelta(days=20))
        hi = _day_start_epoch(date_to) + 86400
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
        corpus_lo = corpus_days[0]

        def is_trading(t: date) -> bool:
            if corpus_lo <= t <= date_to:
                return t in corpus_set
            return bool(_cal_trading(t))

        diag = {
            "days_total": len(sim_days), "entry_days_setting": entry_days,
            "entry_sessions": 0, "entries_skipped_no_strike": 0,
            "entries_skipped_uncovered": 0, "legs_entered": 0,
            "sl_exits": 0, "late_sl_exits": 0, "gap_fills": 0,
            "loss_closes": 0, "expiry_closes": 0, "carried_leg_nights": 0,
            "stale_marks": 0, "dark_marks": 0, "dark_no_spot": 0,
            "expired_no_data": 0, "eor_closes": 0, "max_open_legs": 0,
            "cycles_entered": 0,
            # ── IC3_HEDGED_20261213 ──
            "reentries": 0, "wing_real": 0, "wing_synth": 0, "wing_cheapest_fb": 0,
            "wing_missing": 0, "wing_dark": 0, "wing_stale": 0, "trail_stops": 0,
        }
        trades: List = []
        open_legs: List[dict] = []
        cycles_seen = set()

        def _emit(lt: dict) -> None:
            qty = int(lt["lots"]) * lot_size
            gross = short_pnl(lt["entry_price"], lt["exit_price"], qty)
            charges = 0.0
            if charges_short is not None:
                try:
                    cr = charges_short(entry_price=lt["entry_price"],
                                       exit_price=lt["exit_price"], qty=qty)
                    charges = float(getattr(cr, "total_charges", 0.0))
                    gross = float(getattr(cr, "gross_pnl", gross))
                except Exception:
                    charges = 0.0
            trades.append(ICTrade(
                tradingsymbol=lt["symbol"], symbol=lt["symbol"],
                instrument_type=lt["opt_type"], strike=lt.get("strike"),
                expiry=lt.get("expiry"), direction="SELL",
                entry_ts=lt["entry_ts"], entry_price=round(lt["entry_price"], 2),
                sl=(round(lt["sl"], 2) if lt.get("sl") is not None else None),
                tp=None, exit_ts=lt["exit_ts"],
                exit_price=round(lt["exit_price"], 2),
                exit_reason=lt["exit_reason"], qty=qty, condition=lt["tag"],
                pnl=round(gross, 2), charges=round(charges, 2),
                net_pnl=round(gross - charges, 2),
                gross=round(gross, 2), net=round(gross - charges, 2),
            ))

        # ── IC3_HEDGED_20261213 BEGIN ── the wing rows
        def _emit_wing(lt: dict, w: dict, exit_ts: int, exit_px: float) -> None:
            qty = int(lt["lots"]) * lot_size
            gross = (float(exit_px) - float(w["entry_price"])) * qty
            charges = 0.0
            if charges_long is not None:
                try:
                    cr = charges_long(entry_price=w["entry_price"], exit_price=exit_px, qty=qty)
                    charges = float(getattr(cr, "total_charges", 0.0))
                    gross = float(getattr(cr, "gross_pnl", gross))
                except Exception:
                    charges = 0.0
            trades.append(ICTrade(
                tradingsymbol=w["symbol"], symbol=w["symbol"],
                instrument_type=lt["opt_type"], strike=w.get("strike"),
                expiry=lt.get("expiry"), direction="BUY",
                entry_ts=lt["entry_ts"], entry_price=round(w["entry_price"], 2),
                sl=None, tp=None, exit_ts=exit_ts, exit_price=round(exit_px, 2),
                exit_reason="WING_" + str(lt.get("exit_reason")), qty=qty, condition=lt["tag"] + "·W",
                pnl=round(gross, 2), charges=round(charges, 2),
                net_pnl=round(gross - charges, 2), gross=round(gross, 2), net=round(gross - charges, 2)))

        def _wing_px(w: dict, cds: List[dict], ts: int, day_start: int, inclusive: bool, dark_px=None):
            """Last real close before (or at, for a stop fill) ts today; else the dark
            value; else the wing's last mark."""
            best = None
            for cd in cds:
                if day_start <= cd["ts"] and (cd["ts"] <= ts if inclusive else cd["ts"] < ts):
                    if best is None or cd["ts"] > best[0]:
                        best = (cd["ts"], float(cd["close"]))
            if best is not None:
                return max(PRICE_FLOOR, best[1])
            if dark_px is not None:
                diag["wing_dark"] += 1
                return max(PRICE_FLOOR, dark_px)
            diag["wing_stale"] += 1
            return max(PRICE_FLOOR, float(w.get("last_close") or w["entry_price"]))

        def _close_wing(lt: dict, cbs_, day_start: int, is_exp_: bool):
            w = lt.get("wing")
            if not w:
                return
            ex_ts = int(lt["exit_ts"])
            inclusive = str(lt.get("exit_reason")) == "SL"
            dpx = None
            if is_exp_ and w.get("strike") is not None:
                sp = _spot_close_before(ex_ts + (60 if inclusive else 0), day_start)
                if sp is not None:
                    k_ = float(w["strike"])
                    dpx = max(PRICE_FLOOR, (sp - k_) if lt["opt_type"] == "CE" else (k_ - sp))
            if w.get("iv"):                       # synthetic: the model prices the exit too
                spx = _spot_close_before(ex_ts + (60 if inclusive else 0), day_start)
                if spx is not None and SW is not None:
                    px = SW.price_wing(lt["opt_type"] == "CE", spx, float(w["strike"]),
                                       SW.tau_years(ex_ts, w["exp_ts"]), w["iv"])
                else:
                    px = dpx if dpx is not None else float(w["entry_price"])
                _emit_wing(lt, w, ex_ts, max(PRICE_FLOOR, px))
                return
            _emit_wing(lt, w, ex_ts, _wing_px(w, cbs_.get(w["symbol"], []), ex_ts, day_start, inclusive, dpx))

        def _pick_wing(lc: dict, short_sym: str, cand_side: List, meta: Dict, day_start: int,
                       entry_ts: int, want: str):
            """W: the dearest strike ≤ wing_max beyond the short; synthetic, then the
            cheapest real strike, when the corpus has none. None = no wing possible."""
            ks = float(meta[short_sym].get("strike") or 0)
            sgn = 1 if lc["opt_type"] == "CE" else -1
            further = [(s, p) for s, p in cand_side
                       if sgn * (float(meta[s].get("strike") or 0) - ks) > 0 and p and p > 0]
            if not further:
                diag["wing_missing"] += 1
                return None
            wk = select_strike(further, wing_max)
            if wk is not None:
                diag["wing_real"] += 1
                return {"symbol": wk[0], "strike": meta[wk[0]].get("strike"),
                        "entry_price": float(wk[1]), "last_close": float(wk[1])}
            if SW is not None:
                # IC_SYNTH_WING convention (TMA/VET): IV from the cheapest REAL strike on
                # that side at the entry minute, then the first strike ≤ cap.
                e_sym, e_px = min(further, key=lambda c: (c[1], c[0]))
                e_k = float(meta[e_sym].get("strike") or 0)
                sp_now = _spot_close_before(entry_ts, day_start)
                exp_ts_ = _day_start_epoch(date.fromisoformat(want)) + (15 * 60 + 30) * 60
                if e_k and e_px > 0 and sp_now:
                    is_call = lc["opt_type"] == "CE"
                    tau = SW.tau_years(entry_ts, exp_ts_)
                    iv_ = SW.implied_vol(e_px, is_call, sp_now, e_k, tau)
                    if iv_ is not None:
                        sol = SW.solve_wing_strike(is_call, sp_now, tau, iv_, target_premium=wing_max,
                                                   start_strike=e_k + (50.0 if is_call else -50.0))
                        if sol is not None:
                            diag["wing_synth"] += 1
                            return {"symbol": SW.synth_symbol(underlying, want, sol[0], is_call),
                                    "strike": sol[0], "entry_price": float(sol[1]),
                                    "last_close": float(sol[1]), "iv": iv_, "exp_ts": exp_ts_}
            wk = min(further, key=lambda c: (c[1], c[0]))    # fail open to reality, counted
            diag["wing_cheapest_fb"] += 1
            return {"symbol": wk[0], "strike": meta[wk[0]].get("strike"),
                    "entry_price": float(wk[1]), "last_close": float(wk[1])}
        # ── IC3_HEDGED_20261213 END ──

        def _spot_close_before(ts: int, day_start: int):
            r = cur.execute(
                "SELECT close FROM backtest_candles_1m WHERE underlying=? "
                "AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts DESC LIMIT 1",
                (underlying, day_start, ts)).fetchone()
            return float(r[0]) if r else None

        def _candles(sym: str, day_start: int) -> List[dict]:
            return [{"ts": x.ts, "open": x.open, "high": x.high, "low": x.low,
                     "close": x.close}
                    for x in src.candles_1m_for_symbol_day(sym, day_start)]

        for di, d in enumerate(sim_days, start=1):
            if cancel_cb and cancel_cb():
                break
            if progress_cb:
                progress_cb({"day": di, "total_days": len(sim_days), "date": d.isoformat()})
            _comp.begin_day(d, trades)
            if _comp.on:
                legs_cfg = _comp.scale_legs(legs0, d)
            day_start = _day_start_epoch(d)
            entry_ts = day_start + entry_min * 60
            check_ts = day_start + check_min * 60
            exp_check_ts = day_start + exp_min * 60
            day_end = day_start + (15 * 60 + 30) * 60
            k, exp = cycle_position(d, expected_expiry_for_day, is_trading)
            # holiday-stamped expiry (e.g. Tue 3 Mar 2026 → really Mon 2 Mar)
            is_exp = d == expiry_session(exp, is_trading)
            want = exp.isoformat()

            # a leg whose expiry passed with no corpus day: close at its last mark
            keep = []
            for lg in open_legs:
                if lg.get("expiry") and lg["expiry"] < d.isoformat():
                    _lt = dict(lg, exit_ts=lg.get("last_ts") or lg["entry_ts"],
                               exit_price=max(PRICE_FLOOR, float(lg.get("last_close") or lg["entry_price"])),
                               exit_reason="EXPIRED_NO_DATA")
                    _emit(_lt)
                    if lg.get("wing"):   # ── IC3_HEDGED_20261213 ──
                        _emit_wing(_lt, lg["wing"], _lt["exit_ts"],
                                   max(PRICE_FLOOR, float(lg["wing"].get("last_close") or lg["wing"]["entry_price"])))
                    diag["expired_no_data"] += 1
                else:
                    keep.append(lg)
            open_legs = keep

            # ── entries ──
            new_legs: List[dict] = []
            cbs: Dict[str, List[dict]] = {}
            # ── IC3_HEDGED_20261213 ── R: on cycle days 2..reentry_days a side that was
            # closed in loss earlier in the cycle (and is not open now) is sold again, once.
            need: List[dict] = []
            is_re = False
            if not is_exp and is_entry_day(d, k, exp, entry_days):
                need = list(legs_cfg)
            elif reentry_days and not is_exp and 2 <= k <= reentry_days:
                held = {lg["opt_type"] for lg in open_legs if lg.get("expiry") == want}
                need = [lc for lc in legs_cfg if lc["opt_type"] not in held
                        and lost_sides.get((want, lc["opt_type"]), 0) > 0
                        and lost_sides.get((want, lc["opt_type"], "re"), 0) < 1]
                is_re = True
            if need:
                universe = [c for c in (src.contracts_active_on_day(
                    underlying, day_start, expiry=want) or [])
                    if c.get("expiry") == want]
                if not universe:
                    diag["entries_skipped_uncovered"] += 1
                    write_audit_log(f"[BACKTEST][{strategy_id}] {d}: expiry {want} "
                                    f"not in corpus — no entry")
                else:
                    cand: Dict[str, List] = {"CE": [], "PE": []}
                    meta: Dict[str, dict] = {}
                    for c in universe:
                        sym = c["tradingsymbol"]
                        if c.get("instrument_type") not in cand:
                            continue
                        cds = _candles(sym, day_start)
                        ec = entry_close(cds, entry_ts)
                        if ec is not None:
                            cand[c["instrument_type"]].append((sym, ec[1]))
                            meta[sym] = dict(c, _ec=ec)
                            cbs[sym] = cds
                    picks = []
                    wings: Dict[str, dict] = {}
                    for lc in need:
                        pk = select_strike(cand[lc["opt_type"]], lc["premium_max"])
                        if pk is None:
                            picks = None
                            break
                        picks.append((lc, pk))
                        if wing_max > 0:   # ── IC3_HEDGED_20261213 ── W
                            wg = _pick_wing(lc, pk[0], cand[lc["opt_type"]], meta, day_start, entry_ts, want)
                            if wg is None:
                                picks = None
                                break
                            wings[lc["id"]] = wg
                    if picks is None:
                        diag["entries_skipped_no_strike"] += 1
                    else:
                        diag["entry_sessions"] += 1
                        if exp not in cycles_seen:
                            cycles_seen.add(exp)
                            diag["cycles_entered"] += 1
                        for lc, (sym, px) in picks:
                            m = meta[sym]
                            if is_re:   # ── IC3_HEDGED_20261213 ──
                                lost_sides[(want, lc["opt_type"], "re")] = lost_sides.get((want, lc["opt_type"], "re"), 0) + 1
                                diag["reentries"] += 1
                            new_legs.append({
                                "key": f"{d.isoformat()}:{lc['id']}",
                                "tag": f"D{k}·{lc['id']}",
                                "symbol": sym, "opt_type": lc["opt_type"],
                                "strike": m.get("strike"), "expiry": want,
                                "lots": lc["lots"], "entry_ts": m["_ec"][0] + 60,
                                "entry_price": float(px),
                                "sl": short_sl(float(px), lc["sl_val"], lc["sl_mode"]),
                                "last_close": float(px), "last_ts": m["_ec"][0],
                                # ── IC3_HEDGED_20261213 ── T and W ride on the leg
                                "trail_pct": trail_pct,
                                "wing": (dict(wings[lc["id"]]) if lc["id"] in wings else None),
                            })
                        diag["legs_entered"] += len(new_legs)

            if not open_legs and not new_legs:
                continue

            for lg in open_legs + new_legs:
                if lg["symbol"] not in cbs:
                    cbs[lg["symbol"]] = _candles(lg["symbol"], day_start)
                if lg.get("wing") and lg["wing"]["symbol"] not in cbs:   # ── IC3_HEDGED_20261213 ──
                    cbs[lg["wing"]["symbol"]] = _candles(lg["wing"]["symbol"], day_start)

            # expiry day: a leg with no candle before the close → intrinsic off spot
            chk = exp_check_ts if is_exp else check_ts
            dark: Dict[str, tuple] = {}
            if is_exp:
                for lg in open_legs:
                    if not any(day_start <= c["ts"] < chk for c in cbs.get(lg["symbol"], [])):
                        sp = _spot_close_before(chk, day_start)
                        if sp is None or lg.get("strike") is None:
                            diag["dark_no_spot"] += 1
                            continue
                        k_ = float(lg["strike"])
                        intr = (sp - k_) if lg["opt_type"] == "CE" else (k_ - sp)
                        dark[lg["key"]] = (chk, round(max(PRICE_FLOOR, intr), 2))

            res = run_day(open_legs=open_legs, new_legs=new_legs, candles_by_sym=cbs,
                          day_start=day_start, entry_ts=entry_ts, check_ts=check_ts,
                          day_end=day_end, is_expiry=is_exp,
                          expiry_check_ts=exp_check_ts, dark_marks=dark,
                          loss_buf_pct=loss_buf)   # ── IC3_HEDGED_20261213 ── C
            f = res["flags"]
            for key_ in ("sl_exits", "late_sl_exits", "gap_fills", "loss_closes",
                         "expiry_closes", "stale_marks", "dark_marks"):
                diag[key_] += f[key_]
            diag["carried_leg_nights"] += f["carried"]
            diag["max_open_legs"] = max(diag["max_open_legs"], len(open_legs) + len(new_legs))
            for lt in res["closed"]:
                _emit(lt)
                # ── IC3_HEDGED_20261213 ── a loss today earns the side its R; the wing goes with the short
                if lt.get("exit_reason") in ("EOD_LOSS", "SL"):
                    kk = (lt.get("expiry"), lt["opt_type"])
                    lost_sides[kk] = lost_sides.get(kk, 0) + 1
                if lt.get("exit_reason") == "SL" and lt.get("trailed"):
                    diag["trail_stops"] += 1
                _close_wing(lt, cbs, day_start, is_exp)
            open_legs = res["open"]
            for lg in open_legs:                   # ── IC3_HEDGED_20261213 ── wing marks carried overnight
                w = lg.get("wing")
                if w:
                    tod = [c for c in cbs.get(w["symbol"], []) if day_start <= c["ts"] < day_end]
                    if tod:
                        w["last_close"] = float(max(tod, key=lambda c: c["ts"])["close"])

        for lg in open_legs:                       # range ended with legs open
            _lt = dict(lg, exit_ts=lg.get("last_ts") or lg["entry_ts"],
                       exit_price=max(PRICE_FLOOR, float(lg.get("last_close") or lg["entry_price"])),
                       exit_reason="EOR")
            _emit(_lt)
            if lg.get("wing"):   # ── IC3_HEDGED_20261213 ──
                _emit_wing(_lt, lg["wing"], _lt["exit_ts"],
                           max(PRICE_FLOOR, float(lg["wing"].get("last_close") or lg["wing"]["entry_price"])))
            diag["eor_closes"] += 1
    finally:
        conn.close()
        try:
            src.close()
        except Exception:
            pass

    trades.sort(key=lambda t: (t.entry_ts or 0, t.condition))
    summary = summarize(trades, diag)
    write_audit_log(
        f"[BACKTEST][{strategy_id}] {underlying} {date_from}→{date_to}: "
        f"{diag['entry_sessions']} entry days ({diag['cycles_entered']} cycles), "
        f"{len(trades)} legs, net {summary['net_pnl']}, SL {diag['sl_exits']}, "
        f"loss-closes {diag['loss_closes']}, expiry-closes {diag['expiry_closes']}, "
        f"skips noStrike {diag['entries_skipped_no_strike']} / uncovered "
        f"{diag['entries_skipped_uncovered']}, stale {diag['stale_marks']}, dark {diag['dark_marks']}")
    return {"run_id": str(uuid.uuid4()), "summary": summary, "config": cfg,
            "trades": trades, "strategy_id": strategy_id}
