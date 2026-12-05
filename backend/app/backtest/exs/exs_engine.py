# backend/app/backtest/exs/exs_engine.py
#
# ── EXS_BACKTEST_20261205 ── EXS_V1 ("Exodus"), backtest only.
#
# Expiry-signal credit spread, one per weekly cycle:
#
#   SIGNAL  NIFTY's expiry-day Close vs Open: RED (close < open), GREEN
#           (close > open) or FLAT. The expiry day is the session the weekly
#           really expired on (a holiday-stamped one = the day before).
#   MODE    which side, if any, that signal trades:
#             A  red_ce           RED   -> sell CE spread
#             B  always_ce        every expiry -> sell CE spread (baseline for A)
#             C  red_ce_green_pe  RED -> CE spread, GREEN -> PE spread
#             D  green_pe         GREEN -> sell PE spread
#             E  always_pe        every expiry -> sell PE spread (baseline for D)
#           FLAT trades only in the "always" modes.
#   ENTRY   the first trading day after that expiry, at entry_time (09:18 =
#           close of the 09:17 candle, as IC V1/V2/V3): sell one option of the
#           NEXT weekly and buy a hedge further OTM on the same side.
#   STRIKE  "atm":     the strike nearest spot, then atm_offset strikes away
#                      (+ = OTM, - = ITM), as VET.
#           "premium": the highest premium <= premium_max, as IC V2.
#   HEDGE   "points":  hedge_width points further OTM than the sold strike
#                      (the nearest listed strike at least that far).
#           "premium": the highest premium <= hedge_premium_max further OTM.
#   EXIT    the expiry session of that weekly at exit_time, or earlier on the
#           optional SL / TP — ── EXS_IC2_SLTP_20261205 ── IC2 style, on the
#           SOLD leg's own premium (ic_v1_engine.sl_price / tp_price):
#             SL  entry + sl_val (pts)  or entry x (1 + sl/100) (pct)
#             TP  entry - tp_val (pts)  or entry x (1 - tp/100) (pct), floor 0.05
#           triggered on the 1-minute HIGH (SL) / LOW (TP) and filled AT the
#           level (ic_v1_engine._eval_candle); a candle that opens beyond the
#           level after the entry session (overnight gap) fills at its OPEN, as
#           IC2's carried legs. SL and TP in one candle → SL, flagged ambiguous.
#           The hedge is then sold at the next minute's OPEN (IC2 HEDGE_FLAT).
#
# PURE MODULE: no DB, no I/O (test_exs_engine.py); the only import is IC's
# pure ic_v1_engine, so the SL / TP rules are IC2's own code.
# Candle convention (IC): a candle stamped ts covers [ts, ts+60); the price
# "at HH:MM" is the close of the candle stamped HH:MM-1.

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

try:   # ── EXS_IC2_SLTP_20261205 ──
    from app.backtest.ic.ic_v1_engine import sl_price, tp_price, _eval_candle
except ImportError:  # standalone test harness
    from ic_v1_engine import sl_price, tp_price, _eval_candle  # type: ignore

PRICE_FLOOR = 0.05
MODES = ("red_ce", "always_ce", "red_ce_green_pe", "green_pe", "always_pe")
MODE_LETTER = {"red_ce": "A", "always_ce": "B", "red_ce_green_pe": "C",
               "green_pe": "D", "always_pe": "E"}


def signal_of(day_open: Optional[float], day_close: Optional[float]) -> Optional[str]:
    if day_open is None or day_close is None:
        return None
    if day_close < day_open:
        return "RED"
    if day_close > day_open:
        return "GREEN"
    return "FLAT"


def side_for(mode: str, signal: Optional[str]) -> Optional[str]:
    """CE / PE to sell, or None for no trade this cycle."""
    if signal is None:
        return None
    if mode == "always_ce":
        return "CE"
    if mode == "always_pe":
        return "PE"
    if mode == "red_ce":
        return "CE" if signal == "RED" else None
    if mode == "green_pe":
        return "PE" if signal == "GREEN" else None
    if mode == "red_ce_green_pe":
        return {"RED": "CE", "GREEN": "PE"}.get(signal)
    return None


def _otm_key(side: str, strike: float) -> float:
    """Sort key that grows as a strike gets further OTM for `side`."""
    return strike if side == "CE" else -strike


def pick_atm(ladder: List[Tuple[float, str, float]], spot: float, side: str,
             offset: int) -> Optional[Tuple[float, str, float]]:
    """ladder = [(strike, symbol, price)] of one side. The strike nearest spot,
    then `offset` strikes OTM-ward (+) or ITM-ward (-). None if off the ladder."""
    lad = sorted((x for x in ladder if x[0] and x[2] and x[2] > 0), key=lambda x: x[0])
    if not lad or spot is None:
        return None
    ai = min(range(len(lad)), key=lambda i: (abs(lad[i][0] - spot), lad[i][0]))
    ti = ai + (int(offset) if side == "CE" else -int(offset))
    if not 0 <= ti < len(lad):
        return None
    return lad[ti]


def pick_premium(ladder: List[Tuple[float, str, float]], cap: float
                 ) -> Optional[Tuple[float, str, float]]:
    """Highest premium <= cap (ties: symbol)."""
    ok = [x for x in ladder if x[2] and 0 < x[2] <= cap]
    if not ok:
        return None
    return sorted(ok, key=lambda x: (-x[2], x[1]))[0]


def pick_hedge(ladder: List[Tuple[float, str, float]], side: str, sell_strike: float,
               mode: str, width: float, cap: float
               ) -> Optional[Tuple[float, str, float]]:
    """A strike strictly further OTM than the sold one.
    points : the nearest listed strike at least `width` points away.
    premium: the highest premium <= cap among the further-OTM strikes."""
    far = [x for x in ladder if x[2] and x[2] > 0
           and _otm_key(side, x[0]) > _otm_key(side, sell_strike)]
    if not far:
        return None
    if mode == "premium":
        return pick_premium(far, cap)
    need = [x for x in far if abs(x[0] - sell_strike) >= float(width) - 1e-9]
    if not need:
        return None
    return min(need, key=lambda x: (abs(x[0] - sell_strike), x[1]))


# ── EXS_SYNTH_HEDGE_20261205 ── where a points-mode wing sits when the corpus
# has no strike that far out: exactly `width` beyond the sold strike, pushed
# outward onto the strike grid.
def points_wing_strike(side: str, sell_strike: float, width: float,
                       step: float = 50.0) -> float:
    if side == "CE":
        return math.ceil((float(sell_strike) + float(width)) / step - 1e-9) * step
    return math.floor((float(sell_strike) - float(width)) / step + 1e-9) * step


def short_levels(entry: float, sl_val: float, sl_mode: str, tp_val: float,
                 tp_mode: str) -> Tuple[Optional[float], Optional[float]]:
    """── EXS_IC2_SLTP_20261205 ── (sl, tp) premium levels for the SOLD leg,
    IC2's own sl_price / tp_price. 0 / None = off."""
    return (sl_price("SELL", float(entry), float(sl_val or 0), sl_mode),
            tp_price("SELL", float(entry), float(tp_val or 0), tp_mode))


def scan_short(candles: List[dict], start_ts: int, end_ts: int, sl: Optional[float],
               tp: Optional[float], gap_from_ts: int) -> Optional[dict]:
    """── EXS_IC2_SLTP_20261205 ── first candle (start_ts <= ts < end_ts) whose
    HIGH reaches sl or LOW reaches tp, judged by IC2's _eval_candle. Candles
    from gap_from_ts on may fill at their OPEN when they open beyond the level
    (IC2's carried-leg gap rule). → {"hit", "ts", "fill", "ambiguous", "gap"}
    or None. SL outranks TP in the same candle (ambiguous = True), as IC2."""
    if sl is None and tp is None:
        return None
    for cd in sorted(candles, key=lambda c: int(c["ts"])):
        ts = int(cd["ts"])
        if ts < start_ts or ts >= end_ts:
            continue
        hit_sl, sl_fill, hit_tp, tp_fill = _eval_candle("SELL", cd, sl, tp, ts >= gap_from_ts)
        if hit_sl:
            return {"hit": "SL", "ts": ts, "fill": float(sl_fill), "ambiguous": bool(hit_tp),
                    "gap": float(sl_fill) != float(sl)}
        if hit_tp:
            return {"hit": "TP", "ts": ts, "fill": float(tp_fill), "ambiguous": False,
                    "gap": float(tp_fill) != float(tp)}
    return None


def bounded(value: float, width: float) -> float:
    """A same-side credit spread is worth between 0 and the strike distance."""
    return min(max(value, 0.0), width)


def intrinsic(side: str, strike: float, spot: float) -> float:
    return max(0.0, spot - strike) if side == "CE" else max(0.0, strike - spot)


def walk(sell_c: List[dict], hedge_c: List[dict], start_ts: int, end_ts: int,
         sell_mark: float, hedge_mark: float, width: float,
         sl: Optional[float], tp: Optional[float]) -> dict:
    """Walk both legs' 1m candles with start_ts <= ts < end_ts, carrying each
    leg's last close. After every minute with a print, value = bounded(sold -
    hedge); SL when value >= sl, TP when value <= tp. Exits fill at those
    closes, at the END of that minute (ts + 60).

    Returns {"hit": "SL"|"TP"|None, "exit_ts", "sell", "hedge", "sell_ts",
    "hedge_ts", "worst", "best", "clamped"} — worst/best = the highest and
    lowest bounded value seen (the spread's MAE / MFE vs credit)."""
    ev: Dict[int, List[Tuple[str, float]]] = {}
    for leg, cs in (("s", sell_c), ("h", hedge_c)):
        for c in cs:
            ts = int(c["ts"])
            if start_ts <= ts < end_ts:
                ev.setdefault(ts, []).append((leg, float(c["close"])))
    last = {"s": float(sell_mark), "h": float(hedge_mark)}
    seen = {"s": None, "h": None}
    worst = best = bounded(last["s"] - last["h"], width)
    clamped = 0
    for ts in sorted(ev):
        for leg, px in ev[ts]:
            last[leg] = px
            seen[leg] = ts
        raw = last["s"] - last["h"]
        val = bounded(raw, width)
        clamped += 1 if val != raw else 0
        worst, best = max(worst, val), min(best, val)
        hit = None
        if sl is not None and val >= sl:
            hit = "SL"
        elif tp is not None and val <= tp:
            hit = "TP"
        if hit:
            return {"hit": hit, "exit_ts": ts + 60, "sell": last["s"], "hedge": last["h"],
                    "sell_ts": seen["s"], "hedge_ts": seen["h"], "worst": worst,
                    "best": best, "clamped": clamped}
    return {"hit": None, "exit_ts": None, "sell": last["s"], "hedge": last["h"],
            "sell_ts": seen["s"], "hedge_ts": seen["h"], "worst": worst, "best": best,
            "clamped": clamped}


def settle_pair(side: str, sell_strike: float, hedge_strike: float,
                sell_px: float, hedge_px: float) -> Tuple[float, float, bool]:
    """Exit prices for the two legs, made consistent: the spread is worth
    0..width. A pair outside that (one leg's print is stale) is pulled back by
    moving the HEDGE price, which is the thinner, staler leg in practice.
    Returns (sell, hedge, adjusted)."""
    width = abs(hedge_strike - sell_strike)
    s, h = max(PRICE_FLOOR, float(sell_px)), max(PRICE_FLOOR, float(hedge_px))
    v = s - h
    if v < 0:
        return s, s, True
    if v > width:
        return s, round(s - width, 2), True
    return s, h, False


def short_pnl(entry: float, exit_: float, qty: int) -> float:
    return (float(entry) - float(exit_)) * qty


def long_pnl(entry: float, exit_: float, qty: int) -> float:
    return (float(exit_) - float(entry)) * qty
