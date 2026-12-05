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
#           optional SL / TP on the NET spread value (sold - hedge), checked
#           on 1-minute closes:
#             SL  value >= credit + sl_val      (pts)  or credit x (1 + sl/100) (pct)
#             TP  value <= credit - tp_val      (pts)  or credit x (1 - tp/100) (pct)
#
# PURE MODULE: no app imports, no DB, no I/O (test_exs_engine.py).
# Candle convention (IC): a candle stamped ts covers [ts, ts+60); the price
# "at HH:MM" is the close of the candle stamped HH:MM-1.

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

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


def levels(credit: float, sl_val: float, sl_mode: str, tp_val: float,
           tp_mode: str) -> Tuple[Optional[float], Optional[float]]:
    """(sl_value, tp_value) on the net spread value. 0 / None = off."""
    sl = tp = None
    if sl_val and sl_val > 0:
        sl = credit * (1 + sl_val / 100.0) if sl_mode == "pct" else credit + sl_val
    if tp_val and tp_val > 0:
        tp = credit * (1 - tp_val / 100.0) if tp_mode == "pct" else credit - tp_val
        if tp < 0:
            tp = None          # a target below zero can never be reached
    return sl, tp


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
