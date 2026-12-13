# backend/app/backtest/ic3/ic3_engine.py
#
# ── IC3_BACKTEST_20261205 ── IC_V3 ("Ionic"), backtest only.
#
# A short strangle built up over the first days of each weekly cycle:
#
#   ENTRY   On the first `entry_days` TRADING days after a weekly expiry
#           (Tuesday expiry → Wed, Thu, Fri; Thursday era → Fri, Mon, Tue), at
#           entry_time (09:18 = close of the 09:17 candle) sell one CE and one
#           PE of the CURRENT weekly (the expiry that ends the cycle), each at
#           the highest premium ≤ its cap. No entry on any later cycle day and
#           never on the expiry day itself. A day whose CE or PE has no
#           strike ≤ cap enters nothing (fail closed, as IC_V2).
#   STOP    Each short has its own SL (default +120% of its entry premium).
#           A touched SL fills at the level; a carried leg whose candle OPENS
#           through it (overnight gap) fills at the open. Nothing re-opens.
#   CHECK   At check_time (default 15:15 = close of the 15:14 candle) on EVERY
#           trading day, every open leg — whichever day it was entered — whose
#           mark is above its own entry premium (in loss) is closed at that
#           mark. A leg at or below entry carries overnight; its SL stays
#           live for the rest of the session and the next days.
#   EXPIRY  On the expiry day the check closes EVERY open leg, winners too
#           (at expiry_exit_time, default = check_time). Nothing expires.
#
# PURE MODULE: no app imports, no DB, no I/O — the runner feeds candles and
# persists what comes back, so every branch here is unit-tested on synthetic
# candles (test_ic3_engine.py).
#
# Candle convention (IC_V1/V2): a candle stamped ts covers [ts, ts+60). The
# price "at HH:MM" is the CLOSE of the candle stamped HH:MM−1.

from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple

PRICE_FLOOR = 0.05


# ──────────────────────────────────────────────────────────────────────
# cycle calendar
# ──────────────────────────────────────────────────────────────────────
def cycle_position(d: date, expiry_of: Callable[[date], date],
                   is_trading: Callable[[date], bool],
                   max_back: int = 20) -> Tuple[int, date]:
    """(k, expiry): d is the k-th trading day of the cycle that ends on
    `expiry` (k = 1 is the first trading day after the previous expiry).

    The cycle of d = the trading days whose expected weekly expiry equals
    d's. Walk back over trading days while they map to the same expiry."""
    exp = expiry_of(d)
    k = 1 if is_trading(d) else 0
    t = d - timedelta(days=1)
    for _ in range(max_back):
        if is_trading(t):
            if expiry_of(t) != exp:
                break
            k += 1
        t -= timedelta(days=1)
    return k, exp


def expiry_session(expiry: date, is_trading: Callable[[date], bool],
                   max_back: int = 10) -> date:
    """The session the contract really expires on: the last trading day on
    or before its stamped expiry. Before 15 Oct 2026 the corpus stamps a
    holiday-shifted weekly with the holiday date itself (e.g. Tue 3 Mar 2026,
    really Mon 2 Mar) — the close-everything day must be the Monday."""
    t = expiry
    for _ in range(max_back):
        if is_trading(t):
            return t
        t -= timedelta(days=1)
    return expiry


def is_entry_day(d: date, k: int, expiry: date, entry_days: int) -> bool:
    """Entries on cycle days 1..entry_days, never on the expiry day."""
    return d != expiry and 1 <= k <= int(entry_days)


# ──────────────────────────────────────────────────────────────────────
# levels
# ──────────────────────────────────────────────────────────────────────
def short_sl(entry: float, val: float, mode: str = "pct") -> Optional[float]:
    """SL level of a SHORT (loss when the premium rises). 0 / None = off."""
    if not val or val <= 0:
        return None
    return entry * (1 + val / 100.0) if mode == "pct" else entry + val


def select_strike(candidates: List[Tuple[str, float]], premium_max: float):
    """Highest premium ≤ cap; ties broken on symbol. (symbol, price) or None."""
    eligible = [(s, p) for s, p in candidates if p and 0 < p <= premium_max]
    if not eligible:
        return None
    return sorted(eligible, key=lambda c: (-c[1], c[0]))[0]


def entry_close(candles: List[dict], entry_ts: int,
                max_stale_s: int = 180) -> Optional[Tuple[int, float]]:
    """Close of the candle ENDING at entry_ts (latest ts < entry_ts, within
    max_stale_s). (ts, close) or None."""
    best = None
    for cd in candles:
        if entry_ts - max_stale_s <= cd["ts"] < entry_ts:
            if best is None or cd["ts"] > best[0]:
                best = (cd["ts"], float(cd["close"]))
    return best


def short_pnl(entry: float, exit_: float, qty: int) -> float:
    return (float(entry) - float(exit_)) * qty


# ──────────────────────────────────────────────────────────────────────
# one leg over a window of candles
# ──────────────────────────────────────────────────────────────────────
def _scan(leg: dict, candles: List[dict], lo: int, hi: int,
          gap_ok: bool) -> Optional[dict]:
    """Walk candles with lo <= ts < hi. Returns an SL exit dict, or None
    (leg['last_close'] / leg['last_ts'] advanced to the last candle seen)."""
    sl = leg.get("sl")
    for cd in candles:
        ts = int(cd["ts"])
        if ts < lo or ts >= hi:
            continue
        if sl is not None:
            o, h = float(cd["open"]), float(cd["high"])
            if gap_ok and o >= sl:
                return {"exit_ts": ts, "exit_price": o, "exit_reason": "SL",
                        "gap_fill": True}
            if h >= sl:
                return {"exit_ts": ts, "exit_price": sl, "exit_reason": "SL",
                        "gap_fill": False}
        # ── IC3_HEDGED_20261213 ── T, the trail: once the short's low has given back
        # trail_pct of its entry premium, its stop moves to the entry price (once).
        tr = leg.get("trail_pct")
        if tr and not leg.get("trailed") and float(cd["low"]) <= float(leg["entry_price"]) * (1 - float(tr) / 100.0):
            new_sl = float(leg["entry_price"])
            if sl is None or new_sl < sl:
                leg["sl"] = sl = new_sl
            leg["trailed"] = True
        leg["last_close"] = float(cd["close"])
        leg["last_ts"] = ts
    return None


def run_day(*, open_legs: List[dict], new_legs: List[dict],
            candles_by_sym: Dict[str, List[dict]], day_start: int,
            entry_ts: int, check_ts: int, day_end: int, is_expiry: bool,
            expiry_check_ts: Optional[int] = None,
            dark_marks: Optional[Dict[str, Tuple[int, float]]] = None,
            loss_buf_pct: float = 0.0) -> dict:
    """Advance every leg through one session.

    open_legs  legs carried from earlier days (monitored from day_start, gap
               fills allowed).
    new_legs   legs entered today at entry_ts (monitored from entry_ts).
    leg dict   {key, symbol, entry_price, sl, last_close, last_ts, ...}
    dark_marks {key: (ts, price)} — runner-supplied mark for a leg with no
               candle before the check today (expiry day: intrinsic off spot).
    loss_buf_pct ── IC3_HEDGED_20261213 ── C, the cushion: the check closes a leg
               only when its mark is more than this % above its entry (0 = any loss).

    Returns {"closed": [leg+exit], "open": [legs], "flags": {...}}."""
    dark_marks = dark_marks or {}
    chk = expiry_check_ts if (is_expiry and expiry_check_ts) else check_ts
    flags = {"sl_exits": 0, "gap_fills": 0, "loss_closes": 0,
             "expiry_closes": 0, "carried": 0, "stale_marks": 0,
             "dark_marks": 0, "late_sl_exits": 0}
    closed: List[dict] = []
    still: List[dict] = []

    def _close(leg, ex):
        out = dict(leg)
        out.update(ex)
        closed.append(out)

    work = [(lg, True, day_start) for lg in open_legs] + \
           [(lg, False, entry_ts) for lg in new_legs]
    for leg, carried, lo in work:
        cds = candles_by_sym.get(leg["symbol"]) or []
        hit = _scan(leg, cds, lo, chk, gap_ok=carried)
        if hit:
            flags["sl_exits"] += 1
            flags["gap_fills"] += 1 if hit["gap_fill"] else 0
            _close(leg, hit)
            continue

        # ── the check: mark = close of the last candle before chk TODAY ──
        lt = leg.get("last_ts")
        if lt is not None and day_start <= lt < chk:
            mark, stale, dark = float(leg["last_close"]), False, False
        elif leg["key"] in dark_marks:
            mark, stale, dark = float(dark_marks[leg["key"]][1]), False, True
        else:
            mark, stale, dark = float(leg.get("last_close") or leg["entry_price"]), True, False
        mark = max(PRICE_FLOOR, mark)
        flags["stale_marks"] += 1 if stale else 0
        flags["dark_marks"] += 1 if dark else 0

        if is_expiry:
            flags["expiry_closes"] += 1
            _close(leg, {"exit_ts": chk, "exit_price": mark,
                         "exit_reason": "EXPIRY", "gap_fill": False,
                         "stale_mark": stale, "dark_mark": dark})
            continue
        if mark > float(leg["entry_price"]) * (1 + float(loss_buf_pct or 0) / 100.0):   # ── IC3_HEDGED_20261213 ──
            flags["loss_closes"] += 1
            _close(leg, {"exit_ts": chk, "exit_price": mark,
                         "exit_reason": "EOD_LOSS", "gap_fill": False,
                         "stale_mark": stale, "dark_mark": dark})
            continue

        # ── survivor: its SL stays live to the end of the session ──
        hit = _scan(leg, cds, chk, day_end, gap_ok=carried)
        if hit:
            flags["sl_exits"] += 1
            flags["late_sl_exits"] += 1
            flags["gap_fills"] += 1 if hit["gap_fill"] else 0
            _close(leg, hit)
            continue
        flags["carried"] += 1
        still.append(leg)
    return {"closed": closed, "open": still, "flags": flags}
