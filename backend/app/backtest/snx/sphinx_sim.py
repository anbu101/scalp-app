# backend/app/backtest/snx/sphinx_sim.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the session-by-session simulation over the stored candles.
"""Every signal comes from engine/snx_v1/sphinx_core.py; here are only the fills, the walk of one trade and the book.

Fills. ── LIVE_FILL_20261229 ── moment "open" (the default of the settings) is when the live engine trades, "close" is the study's
CLOSE rule (runs from before 29 Dec 2026), up to a minute later:
  * a signal at the close of minute m buys at the open (close) of the first minute m + 1 .. m + 5 the option traded in; none = no
    trade
  * from the buying minute on, whose low and high come after its open ("close": from the minute after the buy): a minute that opens at or under the stop sells at that open, one whose low touches
    the stop sells at the stop; then a high that touches the target sells at the target (at the open when that is higher)
  * a minute without a candle, more than 9.5 strikes in the money (outside the stored strikes): the target is met when the
    worked-out price reaches it
  * the timed sale at minute t: the open (close) of the first minute t .. t + 15 the option traded in ("late" after t), else the
    price worked out from the opens (closes) of minute t ("modelled"): nothing in it is later than the sale
  * slippage: a share of the index at the signal minute, against the trade on both fills; charges at BSE's rate.
One position at a time: a signal while something is held is gone, one counts again from the minute after the sale on. Morning
and break trades each stop for the day after so many of their own trades of that day lost money after charges.
A weekend or evening trade never pushes out a held option here (the live engine makes room at 15:14); the option is long sold
by then except on the few days it did not trade at its exit minute.
── SNX_WEEKEND_20261229 ── On the last session before a break the weekend trade stands in the evening trade's place; the evening
rule is still read then, because the weekend trade is left out when it asks for the other side."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from app.backtest.snx.sphinx_data import NOT_A_GAP
from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1 import sphinx_lines as SL
from app.engine.snx_v1.sphinx_core import NB, mm

BUY_WAIT, SELL_WAIT = 5, 15                # minutes a buy / a timed sale may wait for a candle
DEEP = 9.5                                 # strikes in the money: further in, the store may have no candles
EPS = 1e-6


class Reader:
    """The days' lines out of the store, kept in memory for as long as the gauge and the price check look back. Only days
    worked out from the stored candles: what the running app saw itself (src "live") would make two machines differ.
    ── INDEX_RECORDER_20261229 ── Only the gauge, and only on a day whose candles are not stored anywhere (gaps), reads what the
    running app saw: a reading that is there is nearer to live than none. The run says so."""

    def __init__(self, store):
        self.store, self._seen = store, {}
        self.gaps: Dict[tuple, str] = {}                  # (index, day) -> why no candles
        self.live: Dict[str, set] = {}                    # {index: the days read as the app saw them}

    def seen(self, ix, d):
        """The day's lines for the gauge."""
        x = self.get(ix, d)
        if x is None and (ix, d) in self.gaps:
            x = self.store.get(ix, d)
            if x is not None:
                self.live.setdefault(ix, set()).add(d)
        return x

    def get(self, ix, d):
        k = (ix, d)
        if k not in self._seen:
            if len(self._seen) > 4 * core.USUAL_BACK * len(core.INDEXES):
                for old in sorted(self._seen, key=lambda q: q[1])[:len(self._seen) // 2]:
                    del self._seen[old]
            x = self.store.get(ix, d)
            self._seen[k] = x if x is not None and x["src"] == SL.HISTORY else None
        return self._seen[k]


def walk(opt, opt2, ix: np.ndarray, ix2: Optional[np.ndarray], m: int, side: int, strike: float, rules: dict,
         moment: str = "close", still: bool = False) -> Optional[dict]:
    """One option bought on a signal at minute m, up to its sale. opt2 / ix2 = the next session, where a weekend or evening
    trade is sold (rules["stop"] and ["target"] are None then). -> raw prices, minutes, why; None = never traded after the signal.
    moment: "open" or "close" of the minutes a buy and a timed sale are filled in."""
    q1, live = opt.option(strike, side), moment == "open"
    fill = next((q for q in range(m + 1, min(NB, m + 1 + BUY_WAIT)) if q1.real[q] and np.isfinite(q1.o[q])), None)
    if fill is None:
        return None
    buy, out = float((q1.o if live else q1.c)[fill]), rules["out"]
    t = {"m_in": fill, "raw_in": buy, "stop": buy * (1 - rules["stop"]) if rules["stop"] else None,
         "target": buy * (1 + rules["target"]) if rules["target"] else None, "how": None}
    if still:                                             # ── VPS_PARITY_20261229 ── bought, not sold yet
        return {**t, "m_out": None, "raw_out": None, "why": "open"}
    over = opt2 is not None
    if not over:
        for q in range(fill if live else fill + 1, out):
            if q1.real[q]:
                o, h, lo = float(q1.o[q]), float(q1.h[q]), float(q1.l[q])
                if t["stop"] is not None and o <= t["stop"] + EPS:
                    return {**t, "m_out": q, "raw_out": o, "why": "stop"}
                if t["stop"] is not None and lo <= t["stop"] + EPS:
                    return {**t, "m_out": q, "raw_out": t["stop"], "why": "stop"}
                if t["target"] is not None and h >= t["target"] - EPS:
                    return {**t, "m_out": q, "raw_out": max(t["target"], o), "why": "target"}
            elif t["target"] is not None:
                deep = (float(ix[q, 3]) - strike) * (1 if side == 0 else -1) / core.STEP["S"]
                if deep > DEEP and core.worked_price(opt.strikes, opt.px, ix[:, 3], q, strike, side) >= t["target"]:
                    return {**t, "m_out": q, "raw_out": t["target"], "why": "target", "how": "modelled"}
    b, bx = (opt2, ix2) if over else (opt, ix)
    q2 = b.option(strike, side)
    for q in range(out, min(NB, out + SELL_WAIT + 1)):
        if q2.real[q]:
            return {**t, "m_out": q, "raw_out": float((q2.o if live else q2.c)[q]), "why": "time", "how": "late" if q > out else None}
    return {**t, "m_out": out, "raw_out": core.worked_price(b.strikes, b.open_px if live else b.px, bx[:, 0 if live else 3], out, strike, side),
            "why": "time", "how": "modelled"}


def evening_reading(src, lines, days: List[date], i: int, cfg: dict, left_of: Callable[[date, str], int]) -> dict:
    """What the evening trade sees at 15:14 of session i: {"moves", "mean", "side", "now", "usual", "why"}; side None = no
    trade, why = in words."""
    d = days[i]
    moves = {ix: core.evening_move(src.index_day(ix, d), src.usual(ix, d), cfg) for ix in core.INDEXES}
    side, av = core.evening_side([moves[ix] for ix in core.INDEXES], cfg)
    r = {"moves": moves, "mean": av, "side": side, "now": None, "usual": None, "why": None}
    if side is None:
        return r
    e = src.expiry("S", d)
    if i + 1 >= len(days):
        return {**r, "side": None, "why": "evening: no session stored after this day"}
    if src.expiry("S", days[i + 1]) != e:
        return {**r, "side": None, "why": "evening: the contract ends before the next session"}
    if not cfg["evening_price_check"]:
        return r
    x = lines.get("S", d)
    if x is not None:
        p = x["p"].copy()
        p[mm(cfg["evening_read"]) + 1:] = np.nan          # nothing after the reading minute
        r["now"] = core.price_now(p)
        r["usual"] = core.price_usual(SL.late_prices(lines, days[:i], left_of), left_of(d, e))
    if not core.price_ok(side, r["now"], r["usual"]):
        return {**r, "side": None, "why": "evening: the options were already priced for it"}
    return r


def weekend_reading(src, days: List[date], i: int, A: list, evening: Optional[int], cfg: dict) -> dict:
    """── SNX_WEEKEND_20261229 ── What the weekend trade sees at 15:14 of session i: {"night": is a break ahead, "side", "why" in
    words, "gap": calendar days to the next session}. evening = the side the evening rule asks for."""
    gap = (days[i + 1] - days[i]).days if i + 1 < len(days) else None
    r = {"night": core.weekend_night(gap, cfg), "side": None, "why": None, "gap": gap}
    if gap is None:                                       # whether a break follows is not known
        return {**r, "night": True, "why": "weekend and evening: no session stored after this day"}
    if not r["night"]:
        return r
    if src.expiry("S", days[i + 1]) != src.expiry("S", days[i]):
        return {**r, "why": "weekend: the contract ends before the next session"}
    side, why = core.weekend_side(core.hourly_trend(A[:i] + [core.seen_until(A[i], mm(cfg["evening_read"]))], cfg), evening)
    return {**r, "side": side, "why": f"weekend: {why}" if why else None}


def asks_for_a_night(src, lines, days: List[date], i: int, A: list, cfg: dict, left_of: Callable[[date, str], int]) -> bool:
    """── INDEX_RECORDER_20261229 ── Do the rules want a weekend or evening option on session i? days = the sessions, with the one
    it would be sold in also when its candles are not stored."""
    r = evening_reading(src, lines, days, i, cfg, left_of)
    wk = weekend_reading(src, days, i, A, r["side"], cfg) if cfg["weekend_on"] else {"night": False, "side": None}
    return wk["side"] is not None or bool(cfg["evening_on"] and not wk["night"] and r["side"] is not None)


def run(src, store, cfg: dict, *, start: date, end: date, first_day: date, lot_of: Callable[[str], int], slip_pct: float,
        charges: Callable[[float, float, int], float], left_of: Callable[[date, str], int],
        sold_in: Optional[Dict[date, date]] = None,
        progress: Optional[Callable[[int, int, date, int], None]] = None, cancelled: Optional[Callable[[], bool]] = None,
        held_into: Optional[date] = None) -> dict:
    """-> {"trades", "skipped": {words: count}, "days", "days_traded", "cancelled", "built", "read", "signals": {leg: n}}.
    ── INDEX_RECORDER_20261229 ── sold_in = {a session: the one after it, when that one is not stored}: a weekend or evening trade
    asked for there is left out and its day is in "unsold", and is never sold on a later day.
    src = sphinx_data.Stores with the index loaded; store = the LinesStore. Trades open on sessions from start to end; the
    sessions before start are only read, the one after end only sells a weekend or evening option.
    ── VPS_PARITY_20261229 ── held_into = the session after the last stored one: a weekend or evening option bought on that last day
    comes back as why "open", with no sale. None (every normal run) = such a night is left out, as before."""
    days, rules, moment = src.sessions, core.leg_rules(cfg), cfg.get("fill_moment", "close")
    at = 0 if moment == "open" else 3                     # the index at the buy and at a timed sale; at a stop or target the minute's close
    ahead = days + [held_into] if held_into and days and held_into > days[-1] else days      # ── VPS_PARITY_20261229 ──
    lines, skipped, trades = Reader(store), {}, []
    gauge_days = SimpleNamespace(get=lines.seen)
    out = {"trades": trades, "skipped": skipped, "days": 0, "cancelled": False, "built": 0, "read": 0,
           "signals": {leg: 0 for leg in core.LEGS}, "missing": {ix: 0 for ix in core.INDEXES}, "no_options": 0, "no_gauge": 0,
           "gaps": lines.gaps, "live": lines.live, "span": [], "before": [], "unsold": []}
    span = [i for i, d in enumerate(days) if max(start, first_day) <= d <= end]
    out["days"], out["span"] = len(span), [days[i] for i in span]
    if not span:
        return out

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    def read(i):
        for ix, how in SL.build_day(store, src, days[i]).items():
            out["built"] += how == "built"
            out["missing"][ix] += how not in ("built", "kept") and i >= span[0]
            if how not in ("built", "kept") and how not in NOT_A_GAP:
                lines.gaps[(ix, days[i])] = how           # ── INDEX_RECORDER_20261229 ──
        out["read"] += 1

    # what the first day looks back on
    back = range(max(0, span[0] - core.USUAL_BACK), span[0])
    out["before"] = [days[i] for i in back]
    for i in back:
        if cancelled and cancelled():
            return {**out, "cancelled": True}
        if progress:
            progress(0, len(span), days[i], 0)
        if days[i] >= first_day:
            read(i)
    A = [src.index_day("S", d) for d in days]
    levels = [None] + [core.day_levels(a) for a in A[:-1]]
    wanted = set(span)
    marks = core.morning_marks(A, [lv if i in wanted else None for i, lv in enumerate(levels)], cfg) if rules["morning"]["on"] else None
    chains: Dict[int, object] = {}

    def options(i):
        if i not in chains:
            for k in [k for k in chains if k < i - 1]:
                del chains[k]
            chains[i] = src.options(days[i])
        return chains[i]

    free: Tuple[int, int] = (-1, -1)
    for n, i in enumerate(span):
        if cancelled and cancelled():
            out["cancelled"] = True
            break
        d, lost, asked = days[i], {leg: 0 for leg in core.LEGS}, False
        if progress:
            progress(n + 1, len(span), d, len(trades))
        read(i)
        x = lines.get("S", d)
        if x is None:
            out["no_options"] += 1
            continue
        S: List[Tuple[int, int, int, str, str]] = []      # minute, order inside the minute, side, leg, words
        if rules["evening"]["on"] or rules["weekend"]["on"]:
            r = evening_reading(src, lines, ahead, i, cfg, left_of)
            wk = weekend_reading(src, ahead, i, A, r["side"], cfg) if rules["weekend"]["on"] else {"night": False, "side": None, "why": None}
            to = (sold_in or {}).get(d)                    # ── INDEX_RECORDER_20261229 ──
            if to is not None:
                asked = asks_for_a_night(src, lines, days[:i + 1] + [to], i, A, cfg, left_of)
                if i + 1 < len(days):
                    r, wk = {"side": None, "why": None}, {"night": True, "side": None, "why": "weekend and evening: the next session is not stored" if asked else None}
            why = wk["why"] if wk["night"] else r["why"] if rules["evening"]["on"] else None
            if why:
                skip(why)
            if wk["side"] is not None:
                S.append((mm(cfg["evening_read"]), 0, wk["side"], "weekend", f"{wk['gap']} days to the next session"))
            elif not wk["night"] and rules["evening"]["on"] and r["side"] is not None:
                S.append((mm(cfg["evening_read"]), 0, r["side"], "evening", f"the three indexes moved {r['mean']:+.2f} usual ranges"))
        if marks is not None and levels[i] is not None:
            S += [(m, 1, s, "morning", "") for m, s in core.morning_signals(*marks[i], levels[i], src.usual("S", d), cfg)]
        if rules["break"]["on"]:
            X = core.gauge({ix: lines.seen(ix, d) for ix in core.INDEXES}, SL.recent(gauge_days, days[:i]))
            if not np.isfinite(X[mm(cfg["break_from"]):mm(cfg["break_until"]) + 1]).any():
                out["no_gauge"] += 1
            S += [(m, 2, s, "break", f"gauge {X[m]:+.2f}") for m, s in core.break_signals(A[i], X, cfg)]
        if i >= 2:                                         # ── SNX_WEEKEND_20261229 ── the yesterday rule
            no = core.blocked_side(core.yesterday_move(A[i - 1][NB - 1, 3], A[i - 2][NB - 1, 3], src.usual("S", d)), cfg)
            for z in [z for z in S if no is not None and z[2] == no and z[3] not in core.NIGHTS]:
                S.remove(z)
                skip(f"{z[3]}: against yesterday's move")
        for m, _, side, leg, words in sorted(S):
            out["signals"][leg] += 1
            if (i, m) <= free:
                skip("something was held already")
                continue
            if leg not in core.NIGHTS and cfg["max_losing"] and lost[leg] >= cfg["max_losing"]:
                skip(f"{leg}: {cfg['max_losing']} losing trades that day")
                continue
            opt, R = options(i), rules[leg]
            if opt is None:                                # cannot be: the day has lines
                continue
            still = leg in core.NIGHTS and i + 1 == len(days)      # ── VPS_PARITY_20261229 ── sold on a session that is not there yet
            nxt = options(i + 1) if leg in core.NIGHTS and not still else None
            if leg in core.NIGHTS and nxt is None and not still:
                skip(f"{leg}: the next session has no option candles")
                asked = True
                continue
            spot = float(A[i][m, 3])
            k = core.pick_strike(spot, side, R["cap"] * spot, opt.quote(side, m), cfg)
            if k is None:
                skip("no option under the price limit that traded enough")
                continue
            w = walk(opt, nxt, A[i], A[i + 1] if nxt is not None else None, m, side, k[0], R, moment, still)
            if w is None:
                skip("the option did not trade after the signal")
                continue
            if still:                                      # ── VPS_PARITY_20261229 ──
                trades.append({**w, "leg": leg, "side": side, "strike": k[0], "off": k[1], "day": d, "exit_day": None, "m_sig": m,
                               "expiry": opt.expiry, "symbol": opt.option(k[0], side).symbol, "qty": int(cfg["lots"]) * lot_of(opt.expiry),
                               "entry_price": w["raw_in"] + slip_pct / 100.0 * spot, "exit_price": None, "gross": 0.0, "charges": 0.0,
                               "net": 0.0, "words": words, "idx_in": float(A[i][w["m_in"], at]), "idx_out": None})
                free = (i + 1, 0)
                continue
            j = i + 1 if nxt is not None else i
            slip, qty = slip_pct / 100.0 * spot, int(cfg["lots"]) * lot_of(opt.expiry)
            bi, so = w["raw_in"] + slip, max(0.05, w["raw_out"] - slip)
            chg = float(charges(bi, so, qty))
            net = (so - bi) * qty - chg
            trades.append({**w, "leg": leg, "side": side, "strike": k[0], "off": k[1], "day": d, "exit_day": days[j], "m_sig": m,
                           "expiry": opt.expiry, "symbol": opt.option(k[0], side).symbol, "qty": qty, "entry_price": bi, "exit_price": so,
                           "gross": (so - bi) * qty, "charges": chg, "net": net, "words": words,
                           "idx_in": float(A[i][w["m_in"], at]), "idx_out": float(A[j][w["m_out"], at if w["why"] == "time" else 3])})
            free = (j, w["m_out"])
            lost[leg] += net < 0
        if asked and (i, mm(cfg["evening_read"])) > free and not any(t["day"] == d and t["leg"] in core.NIGHTS for t in trades[-2:]):
            out["unsold"].append(d)
    out["days_traded"] = len({t["day"] for t in trades})
    return out
