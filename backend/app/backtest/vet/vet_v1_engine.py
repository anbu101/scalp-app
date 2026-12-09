# backend/app/backtest/vet/vet_v1_engine.py
#
# ── VET_V1 ENGINE ── dual-EMA trend follower with an SMA±ATR regime
# filter, ported PARITY-BY-CONSTRUCTION from the Pine v5 "Vivek Equity
# Tool" indicator. Spot signals at a selectable timeframe; the runner
# (backtest_vet_runner) maps the ±1/0 condition chain onto NIFTY/stock
# option BUY legs.
#
# PURE MODULE by design (IC/TMA/GC doctrine): no app imports, no DB, no
# I/O. Bars in, per-bar states out. Every branch of the state machine is
# unit-tested against synthetic candles with hand-computed expectations
# (test_vet_engine.py).
#
# ── PINE PARITY NOTES (locked 2026-08-26) ────────────────────────────────
#   P1  ta.ema seeds with the FIRST source value (not an SMA), then
#       alpha = 2/(len+1) recursive. Reproduced exactly.
#   P2  ta.sma is None (na) until `len` bars exist.
#   P3  ta.atr = ta.rma(ta.tr(true), len). tr on the first bar (no prev
#       close) = high - low. ta.rma is None until `len` inputs exist,
#       seeds with SMA(len) at that bar, then Wilder recursive
#       (alpha = 1/len). Reproduced exactly.
#   P4  RANGE TEST IS LITERAL AND LOOSE (source quirk, kept on purpose):
#         (open <= top OR close <= top) AND (open >= bot OR close >= bot)
#       A bar straddling the WHOLE channel (open below bot, close above
#       top) still counts as "range". Do NOT "fix" this — parity first;
#       tightening it is a D-round, not a port decision.
#   P5  dirTrend: range → 0, else close >= sma → +1, else −1. Source is
#       CLOSE (the Pine input default); other sources are not supported.
#   P6  STATE MACHINE, literal Pine order (buy branch wins ties — though
#       buy/sell/close are mutually exclusive by construction):
#         cond := cond[1] != +1 and buyCond  ? +1
#               : cond[1] != −1 and sellCond ? −1
#               : cond[1] !=  0 and closeCond?  0
#               : nz(cond[1])
#       Consequences the runner RELIES on (unit-tested):
#         * RANGE-HOLD: dirTrend dropping to 0 does NOT close a position —
#           closeCond requires dirTrend == ±1. The state carries through
#           chop untouched.
#         * DIRECT FLIP: +1 → −1 (and −1 → +1) in a single bar when the
#           regime and both EMAs invert together. No intermediate flat.
#         * TRANSITION-ONLY: signals are edges of `condition`, never
#           levels — cond[1] != X guards re-entry while already in X.
#   P7  WARMUP DIVERGENCE (deliberate, documented): during the first
#       `trend_len` bars Pine's na-semantics leak a dirTrend of −1
#       (na comparisons fall through ternaries to the else branch). We
#       SUPPRESS instead: a bar is `valid` only once SMA and ATR both
#       exist, and the machine holds condition = 0 until then. The runner
#       seeds ≥ trend_len bars of prior sessions before date_from, so no
#       in-range bar is ever decided by warmup semantics either way.
#
# The engine knows NOTHING about options, premiums, expiries, lots or
# overlays (SL/TP/EOD) — those are runner concerns. The condition chain
# is invariant under every overlay.

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

TREND_LEN_DEFAULT = 40
EMA_FAST1_DEFAULT = 10
EMA_FAST2_DEFAULT = 20
RANGE_LEN_DEFAULT = 0.618


@dataclass
class VetBarState:
    """Per-bar indicator + machine state, all values AT THIS BAR'S CLOSE."""
    idx: int
    ema_f1: float
    ema_f2: float
    sma_t: Optional[float]      # None until trend_len bars (P2)
    atr: Optional[float]        # None until trend_len TRs (P3)
    ch_top: Optional[float]
    ch_bot: Optional[float]
    in_range: bool              # P4 literal test; False while invalid
    dir_trend: int              # −1 | 0 | +1 ; 0 while invalid
    condition: int              # −1 | 0 | +1 ; the Pine f_condition
    valid: bool                 # sma_t and atr both available (P7)
    # ── VET_FLIP_GUARD_20261207 ── the engine's own condition before the
    # opening flip guard, and whether the guard held this bar. Without a
    # window: raw_condition == condition, guard_held False.
    raw_condition: Optional[int] = None
    guard_held: bool = False


def ema_series(vals: Sequence[float], period: int) -> List[float]:
    """Pine ta.ema (P1): seed = first value, alpha = 2/(period+1)."""
    if period < 1:
        raise ValueError("ema period must be >= 1")
    out: List[float] = []
    alpha = 2.0 / (period + 1.0)
    prev: Optional[float] = None
    for v in vals:
        prev = float(v) if prev is None else alpha * float(v) + (1.0 - alpha) * prev
        out.append(prev)
    return out


def sma_series(vals: Sequence[float], period: int) -> List[Optional[float]]:
    """Pine ta.sma (P2): None until `period` values exist."""
    if period < 1:
        raise ValueError("sma period must be >= 1")
    out: List[Optional[float]] = []
    acc = 0.0
    for i, v in enumerate(vals):
        acc += float(v)
        if i >= period:
            acc -= float(vals[i - period])
        out.append(acc / period if i >= period - 1 else None)
    return out


def rma_series(vals: Sequence[float], period: int) -> List[Optional[float]]:
    """Pine ta.rma (P3): None until `period` inputs, seeds with SMA(period)
    at that bar, then Wilder recursive (alpha = 1/period)."""
    if period < 1:
        raise ValueError("rma period must be >= 1")
    out: List[Optional[float]] = []
    prev: Optional[float] = None
    acc = 0.0
    for i, v in enumerate(vals):
        v = float(v)
        if prev is None:
            acc += v
            if i == period - 1:
                prev = acc / period
                out.append(prev)
            else:
                out.append(None)
        else:
            prev = (prev * (period - 1) + v) / period
            out.append(prev)
    return out


def atr_series(bars: Sequence, period: int) -> List[Optional[float]]:
    """Pine ta.atr (P3). `bars` need .high/.low/.close. First TR (no prev
    close) = high − low."""
    trs: List[float] = []
    prev_close: Optional[float] = None
    for b in bars:
        h, lo, c = float(b.high), float(b.low), float(b.close)
        if prev_close is None:
            trs.append(h - lo)
        else:
            trs.append(max(h - lo, abs(h - prev_close), abs(lo - prev_close)))
        prev_close = c
    return rma_series(trs, period)


# ── VET_FLIP_GUARD_20261207 BEGIN ── opening flip guard (TD-163)
# Study 7 Dec 2026 (real engine, 2020–Aug 2026, 10 lots): ignoring flips on
# bars that START 09:30–09:55 and following the engine again from 10:00 gave
# net ₹72.1L vs ₹66.0L, max DD ₹6.9L vs ₹7.9L, better in 6 of 7 years. The
# 5-minute SMA/ATR treat the overnight gap as one ordinary bar, so flips just
# after the open are often gap noise. Off by default: the sealed config is
# unchanged unless a user switches it on.
#
# Lives HERE, in the pure engine, so the backtest runner and the live signal
# engine (which re-runs vet_states every bar) apply the identical rule —
# parity by construction, not by porting.
SESSION_OPEN_MINUTE = 9 * 60 + 15
SESSION_CLOSE_MINUTE = 15 * 60 + 30
FLIP_GUARD_START_DEFAULT = "09:25"   # ── VET_FG_LIVE_20261209 ── (was 09:30)
FLIP_GUARD_END_DEFAULT = "11:00"     # ── VET_FG_LIVE_20261209 ── (was 10:00)
_IST_OFFSET_S = 19800


def _hm(s) -> Optional[int]:
    try:
        hh, mm = str(s).strip().split(":")[:2]
        h, m = int(hh), int(mm)
    except (TypeError, ValueError):
        return None
    if not (0 <= h < 24 and 0 <= m < 60):
        return None
    return h * 60 + m


def flip_guard_window_from_cfg(cfg: Optional[dict]
                               ) -> Tuple[Optional[Tuple[int, int]], Optional[str]]:
    """→ ((start_min, end_min), None) when the guard is on and valid,
    (None, None) when it is off, (None, reason) when on but invalid.
    Keys (same names live and in the backtest): flip_guard_enabled,
    flip_guard_start, flip_guard_end ("HH:MM" IST, start inclusive, end
    exclusive, both inside the 09:15–15:30 session)."""
    c = cfg or {}
    if not bool(c.get("flip_guard_enabled", False)):
        return None, None
    s_raw = c.get("flip_guard_start") or FLIP_GUARD_START_DEFAULT
    e_raw = c.get("flip_guard_end") or FLIP_GUARD_END_DEFAULT
    s, e = _hm(s_raw), _hm(e_raw)
    if s is None or e is None:
        return None, f"flip guard window {s_raw!r}–{e_raw!r} is not HH:MM"
    if not (SESSION_OPEN_MINUTE <= s < e <= SESSION_CLOSE_MINUTE):
        return None, (f"flip guard window {s_raw}–{e_raw} must have start < end, "
                      f"both inside 09:15–15:30")
    return (s, e), None


def apply_flip_guard(raw: Sequence[int], bar_minutes: Sequence[int],
                     window: Optional[Tuple[int, int]]
                     ) -> Tuple[List[int], List[bool]]:
    """Guard a condition chain. `bar_minutes[i]` = IST minute of day at which
    bar i STARTS. Inside [start, end) an edge to a NEW SIDE (+1/−1) is
    ignored and the previous condition carries; an edge to 0 (close) always
    passes. On the first bar outside the window the chain re-joins the
    engine's condition (which may flip right there). Causal: output i reads
    raw[0..i] only, so it is prefix-stable like vet_states itself.
    Returns (guarded chain, held flags)."""
    raw = [int(x) for x in raw]
    if window is None or not raw:
        return list(raw), [False] * len(raw)
    a, b = window
    out: List[int] = []
    held: List[bool] = []
    cur = raw[0]
    for i, r in enumerate(raw):
        in_win = a <= int(bar_minutes[i]) < b
        edge = i > 0 and r != raw[i - 1]
        if edge:
            if r == 0 or not in_win:
                cur = r
        elif cur != r and not in_win:
            cur = r                        # window over: follow the engine again
        out.append(cur)
        held.append(cur != r)
    return out, held
# ── VET_FLIP_GUARD_20261207 END ──


def vet_states(
    bars: Sequence,
    *,
    ema_fast1: int = EMA_FAST1_DEFAULT,
    ema_fast2: int = EMA_FAST2_DEFAULT,
    trend_len: int = TREND_LEN_DEFAULT,
    range_len: float = RANGE_LEN_DEFAULT,
    flip_guard_window: Optional[Tuple[int, int]] = None,
) -> List[VetBarState]:
    """One pass over `bars` (need .open/.high/.low/.close), returning the
    full per-bar state chain. Deterministic, allocation-light, no lookahead:
    state at index i uses bars[0..i] only.

    flip_guard_window (IST minutes, from flip_guard_window_from_cfg): apply
    the opening flip guard to `condition`; bars then also need `.ts` (epoch
    seconds of the bar's start). None = the Pine chain untouched."""
    closes = [float(b.close) for b in bars]
    e1 = ema_series(closes, int(ema_fast1))
    e2 = ema_series(closes, int(ema_fast2))
    sm = sma_series(closes, int(trend_len))
    at = atr_series(bars, int(trend_len))

    out: List[VetBarState] = []
    cond = 0
    for i, b in enumerate(bars):
        sma_t, atr = sm[i], at[i]
        valid = sma_t is not None and atr is not None
        if not valid:
            out.append(VetBarState(
                idx=i, ema_f1=e1[i], ema_f2=e2[i], sma_t=sma_t, atr=atr,
                ch_top=None, ch_bot=None, in_range=False, dir_trend=0,
                condition=cond, valid=False))
            continue
        basis = atr * float(range_len)
        top, bot = sma_t + basis, sma_t - basis
        o, c = float(b.open), float(b.close)
        # P4 — literal, loose containment. Kept verbatim.
        in_range = ((o <= top or c <= top) and (o >= bot or c >= bot))
        dir_trend = 0 if in_range else (1 if c >= sma_t else -1)

        buy_cond = dir_trend == 1 and e1[i] > e2[i]
        sell_cond = dir_trend == -1 and e1[i] < e2[i]
        close_cond = ((dir_trend == 1 and e1[i] < e2[i])
                      or (dir_trend == -1 and e1[i] > e2[i]))

        # P6 — literal Pine ternary chain.
        if cond != 1 and buy_cond:
            cond = 1
        elif cond != -1 and sell_cond:
            cond = -1
        elif cond != 0 and close_cond:
            cond = 0
        # else: nz(cond[1]) — carry.

        out.append(VetBarState(
            idx=i, ema_f1=e1[i], ema_f2=e2[i], sma_t=sma_t, atr=atr,
            ch_top=top, ch_bot=bot, in_range=in_range, dir_trend=dir_trend,
            condition=cond, valid=True))
    # ── VET_FLIP_GUARD_20261207 ──
    for s in out:
        s.raw_condition = s.condition
    if flip_guard_window is not None and out:
        try:
            mins = [((int(b.ts) + _IST_OFFSET_S) % 86400) // 60 for b in bars]
        except (AttributeError, TypeError, ValueError):
            raise ValueError("flip_guard_window needs bars with .ts (epoch seconds)")
        guarded, held = apply_flip_guard([s.condition for s in out], mins,
                                         flip_guard_window)
        for s, g, h in zip(out, guarded, held):
            s.condition, s.guard_held = g, h
    return out


def transitions(states: Sequence[VetBarState],
                start_idx: int = 0) -> List[Tuple[int, int, int]]:
    """Edges of `condition` from start_idx on: (bar_idx, prev, new).
    A trade decision exists ONLY at an edge (P6 transition-only). The bar
    at start_idx itself compares against the PRIOR bar's condition (or 0
    at the very beginning) so a warmup-carried state entering the tradable
    window does not fabricate an edge."""
    out: List[Tuple[int, int, int]] = []
    prev = states[start_idx - 1].condition if start_idx > 0 else 0
    for st in states[start_idx:]:
        if st.condition != prev:
            out.append((st.idx, prev, st.condition))
        prev = st.condition
    return out
