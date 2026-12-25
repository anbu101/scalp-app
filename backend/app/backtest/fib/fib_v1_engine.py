# backend/app/backtest/fib/fib_v1_engine.py
#
# ── FIB_V1_20261224 ── FIB_V1 "Firebird": opening-candle Fibonacci breakout.
# BACKTEST ONLY (no Paper / Live wiring). Pure rules on NIFTY spot, no I/O.
#
# The rules come from the TD-329 study (Edition 3) and give the same trades for
# the same settings (443,473 trades compared, none different). test_fib_engine.py keeps an
# independent plain-loop version of the rules to compare with.
#
#   E1  Range. The first candle of `range_minutes` sets the day: red looks for a
#       green one, green for a red one. The range is the high and low from 09:15
#       to the end of that candle. range_rule "first" uses the first candle alone.
#       range_mode "fixed" keeps it all day; "rolling" takes the day's high and
#       low up to the start of each trigger candle.
#   E2  Levels are fractions of the range written for the UP side (0 = low,
#       1 = high). The DOWN side is the mirror image: 0.618 up = 0.382 down.
#   E3  Triggers, on finished candles of `trigger_minutes` that start at or after
#       the end of the range:
#         cross   closes past the level, the candle before closed on the other side
#         state   closes past the level, whatever came before (re-enters at once)
#         reject  candle A opens and closes past the level but its wick goes back
#                 through it; candle B closes past the level in the trade's colour
#                 ("break": and past A's own low / high)
#   E4  The reference price of a trade is the close of its trigger candle. Entry
#       minute m = the first minute after it. One position at a time; the next one
#       can start in the minute after the exit.
#   E5  Inside one minute: stop, option stop, target, option target, time limit.
#       A trailing stop moves on finished minutes only. Square-off at the open of
#       the square-off minute.
#   E6  ── FIB_RULES_20261225 ── Several rules in one run (walk_rules). "separate":
#       every rule trades as if it were alone, so the trades of the run are the trades
#       of the rules added up. "one": one trade at a time over all rules; the first
#       signal wins, in the same minute the rule that comes first; the day limits
#       count the trades of all rules.
#
# Minutes are 0..374 from 09:15. x = (open, high, low, close), four lists of 375.

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

SESSION_OPEN_MIN = 9 * 60 + 15
DAY_MINUTES = 375
MIN_SPOT_MINUTES = 360                 # fewer = a short or broken day, not traded (as in the study)

Bars = Tuple[List[float], List[float], List[float], List[float]]


@dataclass
class Setup:
    side0: int                         # +1 first candle red (looks up), -1 green, 0 doji
    end: int                           # first minute after the range
    hi: float
    lo: float


@dataclass
class Signal:
    minute: int                        # entry minute
    side: int                          # +1 up, -1 down
    kind: str                          # cross | reject
    hi: float                          # the range the levels were read from
    lo: float


@dataclass
class Plan:
    px: float
    stop: float
    target: Optional[float]
    risk: float


@dataclass
class Exit:
    reason: str                        # SL TRAIL TP PSL PTP TIME EOD
    minute: int                        # the minute it happened in
    spot: float
    fill: str                          # touch | close | next_open | level | open
    prem: Optional[float] = None       # option price when the option's own level decided


def day_matrix(bars: Sequence, ds: int) -> Optional[Bars]:
    """1m spot rows of one day → 375 minutes; a missing minute is flat at the last
    close. None when 09:15 or more than 15 minutes are missing."""
    slot: Dict[int, tuple] = {}
    for ts, o, h, l, c in bars:
        m = (ts - ds) // 60 - SESSION_OPEN_MIN
        if 0 <= m < DAY_MINUTES:
            slot[m] = (o, h, l, c)
    if 0 not in slot or len(slot) < MIN_SPOT_MINUTES:
        return None
    x: Bars = ([], [], [], [])
    last = slot[0][3]
    for m in range(DAY_MINUTES):
        b = slot.get(m) or (last,) * 4
        for i in range(4):
            x[i].append(float(b[i]))
        last = b[3]
    return x


def candles(x: Bars, tf: int) -> List[tuple]:
    """Whole candles of tf minutes from 09:15; an unfinished last one is left out."""
    return [(x[0][k], max(x[1][k:k + tf]), min(x[2][k:k + tf]), x[3][k + tf - 1])
            for k in range(0, DAY_MINUTES - tf + 1, tf)]


def day_setup(x: Bars, range_minutes: int, rule: str = "opposite") -> Optional[Setup]:
    cs = candles(x, range_minutes)
    if not cs:
        return None
    o, c = cs[0][0], cs[0][3]
    s = 1 if c < o else -1 if c > o else 0
    if rule == "first":
        return Setup(s, range_minutes, cs[0][1], cs[0][2])
    if s == 0:
        return None
    for k in range(1, len(cs)):
        if (cs[k][3] - cs[k][0]) * s > 0:
            e = (k + 1) * range_minutes
            return Setup(s, e, max(x[1][:e]), min(x[2][:e]))
    return None


def level(hi: float, lo: float, frac: float, side: int) -> float:
    """E2: the price of a level for the up side, or its mirror for the down side."""
    return lo + (frac if side > 0 else 1.0 - frac) * (hi - lo)


def signals(x: Bars, su: Setup, cfg: dict) -> List[Signal]:
    tf, ent, buf = cfg["trigger_minutes"], cfg["entry_level"], cfg["entry_buffer_pts"]
    cross, rej, dirs = cfg["entry_cross"], cfg["entry_reject"], cfg["direction"]
    rolling = cfg["range_mode"] == "rolling"
    cs = candles(x, tf)
    out: List[Signal] = []
    hi, lo = su.hi, su.lo
    for k in range(max(1, -(-su.end // tf)), len(cs)):
        if rolling:
            hi, lo = max(x[1][:k * tf]), min(x[2][:k * tf])
        up, dn = level(hi, lo, ent, 1) + buf, level(hi, lo, ent, -1) - buf
        o, _h, _l, c = cs[k]
        ao, ah, al, ac = cs[k - 1]
        whole = (k - 1) * tf >= su.end          # candle A lies after the range
        g = None
        if cross != "off" and c > up and (cross == "state" or ac <= up):
            g = (1, "cross")
        elif cross != "off" and c < dn and (cross == "state" or ac >= dn):
            g = (-1, "cross")
        elif rej != "off" and whole and ao < dn and ac < dn and ah >= dn and c < dn and c < o \
                and (rej == "close" or c < al):
            g = (-1, "reject")
        elif rej != "off" and whole and ao > up and ac > up and al <= up and c > up and c > o \
                and (rej == "close" or c > ah):
            g = (1, "reject")
        if g is None or (dirs == "FIRST" and g[0] != su.side0) \
                or (dirs == "UP" and g[0] < 0) or (dirs == "DOWN" and g[0] > 0):
            continue
        out.append(Signal((k + 1) * tf, g[0], g[1], hi, lo))
    return out


def make_plan(px: float, sig: Signal, cfg: dict) -> Tuple[Optional[Plan], str]:
    """→ (plan, "") or (None, why the trade is skipped)."""
    s, mode = sig.side, cfg["stop_mode"]
    by_level = level(sig.hi, sig.lo, cfg["stop_level"], s)
    by_pct = px * (1.0 - s * cfg["stop_pct"] / 100.0)
    if mode == "pct":
        st = by_pct
    elif mode == "points":
        st = px - s * cfg["stop_points"]
    elif mode == "tighter":
        st = max(by_level * s, by_pct * s) * s
    elif mode == "wider":
        st = min(by_level * s, by_pct * s) * s
    else:
        st = by_level
    risk = (px - st) * s
    if risk <= 0:
        return None, "stop_behind"
    if cfg["min_stop_pts"] > 0 and risk < cfg["min_stop_pts"]:
        return None, "stop_small"
    if cfg["max_stop_pts"] > 0 and risk > cfg["max_stop_pts"]:
        return None, "stop_big"
    tm, tp = cfg["target_mode"], None
    if tm == "multiple":
        base = risk if cfg["target_from"] is None else (px - level(sig.hi, sig.lo, cfg["target_from"], s)) * s
        tp = px + s * cfg["target_mult"] * base
    elif tm == "points":
        tp = px + s * cfg["target_points"]
    elif tm == "pct":
        tp = px * (1.0 + s * cfg["target_pct"] / 100.0)
    elif tm == "level":
        tp = level(sig.hi, sig.lo, cfg["target_level"], s)
    if tp is not None and (tp - px) * s <= 0:
        return None, "target_behind"
    return Plan(px, st, tp, risk), ""


def scan_exit(x: Bars, m: int, side: int, plan: Plan, cfg: dict, eod: int,
              prem_hit: Optional[Callable[[int, bool], Optional[float]]] = None) -> Exit:
    """E5. prem_hit(minute, is_stop) → the option's fill price when its own stop or
    target was reached in that minute, else None."""
    s, st, tp, risk = side, plan.stop, plan.target, plan.risk
    hold, on_close = cfg["max_hold_min"], cfg["stop_trigger"] == "close"
    be, tr_at, tr_gap = cfg["breakeven_r"] * risk, cfg["trail_start_r"] * risk, cfg["trail_gap_r"] * risk
    best, moved = 0.0, False
    for j in range(m, eod):
        adv, fav = (x[2][j], x[1][j]) if s > 0 else (x[1][j], x[2][j])
        why = "TRAIL" if moved else "SL"
        if on_close:
            if (x[3][j] - st) * s <= 0:
                return Exit(why, j, x[3][j], "next_open")
        elif (adv - st) * s <= 0:
            return Exit(why, j, st, "touch")
        if prem_hit is not None:
            p = prem_hit(j, True)
            if p is not None:
                return Exit("PSL", j, x[3][j], "level", p)
        if tp is not None and (fav - tp) * s >= 0:
            return Exit("TP", j, tp, "touch")
        if prem_hit is not None:
            p = prem_hit(j, False)
            if p is not None:
                return Exit("PTP", j, x[3][j], "level", p)
        if hold and j - m + 1 >= hold:
            return Exit("TIME", j, x[3][j], "close")
        best = max(best, (fav - plan.px) * s)
        new = st
        if be > 0 and best >= be:
            new = max(new * s, plan.px * s) * s
        if tr_at > 0 and best >= tr_at:
            new = max(new * s, (plan.px + s * (best - tr_gap)) * s) * s
        if new != st:
            st, moved = new, True
    return Exit("EOD", eod, x[3][eod - 1], "open")


def day_signals(x: Bars, cfg: dict) -> Tuple[List[Signal], str]:
    """→ (the day's signals, "") or ([], the counter that says why the day is left out)."""
    su = day_setup(x, cfg["range_minutes"], cfg["range_rule"])
    if su is None or (cfg["_setup_by"] and su.end > cfg["_setup_by"]):
        return [], "days_no_setup"
    rng = su.hi - su.lo
    if rng <= 0 or (cfg["min_range_pts"] and rng < cfg["min_range_pts"]) \
            or (cfg["max_range_pts"] and rng > cfg["max_range_pts"]):
        return [], "days_range_filter"
    return signals(x, su, cfg), ""


def walk_day(x: Bars, cfg: dict, *, enter: Optional[Callable] = None,
             diag: Optional[dict] = None) -> List[tuple]:
    """One day of one rule → [(signal, plan, leg, exit)]. enter(signal, plan) → leg (any
    object; its .prem_hit is used when it has one) or None to pass on the signal. Without
    `enter` the day is walked on Nifty alone."""
    one = None if enter is None else (lambda _i, sig, plan: enter(sig, plan))
    return [t[1:] for t in walk_rules(x, [cfg], enter=one, diag=diag)]


def walk_rules(x: Bars, cfgs: Sequence[dict], mode: str = "separate", *,
               enter: Optional[Callable] = None, diag: Optional[dict] = None) -> List[tuple]:
    """E6. One day of all rules → [(rule number, signal, plan, leg, exit)] in order of
    entry. enter(rule number, signal, plan) as in walk_day."""
    d = diag if diag is not None else {}
    found = [day_signals(x, c) for c in cfgs]
    if all(why for _, why in found):               # a day counts as left out when no rule could use it
        d[found[0][1]] = d.get(found[0][1], 0) + 1
        return []
    todo = [[(i, s) for s in sigs] for i, (sigs, _) in enumerate(found)]
    if mode == "one":
        todo = [sorted((t for part in todo for t in part), key=lambda t: (t[1].minute, t[0]))]
    out = [t for part in todo for t in _trades(x, cfgs, part, enter, d)]
    return sorted(out, key=lambda t: (t[1].minute, t[0]))


def _trades(x: Bars, cfgs: Sequence[dict], todo: List[tuple], enter: Optional[Callable], d: dict) -> List[tuple]:
    """The trades of one line of signals [(rule number, signal)], one at a time."""
    def n(key: str) -> None:
        d[key] = d.get(key, 0) + 1

    out: List[tuple] = []
    free = lost = won = 0
    for i, sig in todo:
        cfg = cfgs[i]
        n("signals")
        m = sig.minute
        if m < free:
            n("skip_in_trade")
            continue
        if m < cfg["_first"] or m >= cfg["_last"] or m >= cfg["_eod"]:
            n("skip_time")
            continue
        if (cfg["max_trades_per_day"] and len(out) >= cfg["max_trades_per_day"]) \
                or (cfg["max_losses_per_day"] and lost >= cfg["max_losses_per_day"]) \
                or (cfg["max_wins_per_day"] and won >= cfg["max_wins_per_day"]):
            n("skip_day_limit")
            continue
        plan, why = make_plan(x[3][m - 1], sig, cfg)
        if plan is None:
            n("skip_" + why)
            continue
        leg = enter(i, sig, plan) if enter is not None else True
        if leg is None:
            continue                               # the caller counted why
        ex = scan_exit(x, m, sig.side, plan, cfg, cfg["_eod"], getattr(leg, "prem_hit", None))
        out.append((i, sig, plan, leg, ex))
        pts = (ex.spot - plan.px) * sig.side
        lost, won = lost + (pts < 0), won + (pts > 0)
        free = ex.minute + 1 + cfg["cooldown_min"]
    return out
