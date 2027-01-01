# backend/app/backtest/emc/ember_sim.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: the session-by-session simulation over the stored candles.
"""Every signal, every reason to sell, the strike and the book come from engine/emc/ember_core.py; here are only the fills and the
walk of one trade, filled when the live engine trades:
  * a signal at the close of minute m buys at the open of the first minute m + 1 .. m + 6 the option traded in; none = no trade, the
    next way in with a signal in that minute is asked
  * stop and target count from that open. From the buying minute on: a minute that opens at or under the stop sells at its open (not
    in the buying minute), one whose low touches it sells at the stop; then a high that touches the target sells at the target (at
    the open when that is higher)
  * a reason read at the close of minute q sells at the open of the first minute q + 1 .. q + 6 the option traded in (from 15:01 on: eleven
    minutes). None: a price worked out from the implied future of minute q, the last one known then ("modelled")
  * slippage in rupees a unit, against the trade on both fills; the app's charges, NSE's or BSE's rate.
One index a day, one position at a time, two losing trades (after costs) end the day."""
from __future__ import annotations

from datetime import date
from typing import Callable, Dict, List, Optional

import numpy as np

from app.backtest.emc import ember_data as data
from app.backtest.engine.dte_lots import lots_for_day, parse_dte_lot_mult
from app.engine.emc import ember_core as core
from app.engine.emc import ember_lines as EL
from app.engine.emc.ember_core import NB, mm

LATE = mm("15:00")                         # from this minute's close on a sale may wait longer for a candle
SELL_WITHIN, SELL_WITHIN_LATE = 6, 11
TOUCH = 1e-6


def walk(opts: data.Options, day: core.Day, quiet: np.ndarray, prem: np.ndarray, part: str, side: int, strike: float, sig: int, cfg: dict) -> Optional[dict]:
    """One option bought on the signal of minute sig, up to its sale: raw prices, minutes, why. None = it did not trade after the signal."""
    x = opts.option(strike, side)
    e = next((q for q in range(sig + 1, min(sig + core.BUY_WITHIN, NB - 1) + 1) if x.real[q] and np.isfinite(x.o[q])), None)
    if e is None:
        return None
    buy = float(x.o[e])
    stop = buy * (1 - float(cfg["stop_pct"]) / 100)
    target = buy * (1 + float(cfg["target_pct"]) / 100) if part in core.TARGETS and float(cfg["target_pct"]) > 0 else None
    t = {"m_in": e, "raw_in": buy, "stop": stop, "target": target, "how": None}
    for q in range(e, NB):
        if x.real[q]:
            o, h, lo = float(x.o[q]), float(x.h[q]), float(x.l[q])
            if q > e and o <= stop + TOUCH:
                return {**t, "m_out": q, "raw_out": o, "why": "SL"}
            if lo <= stop + TOUCH:
                return {**t, "m_out": q, "raw_out": stop, "why": "SL"}
            if target is not None and h >= target - TOUCH:
                return {**t, "m_out": q, "raw_out": target if q == e else max(target, o), "why": "TP"}
        why = core.leaves(part, side, day, quiet, sig, e, q, cfg)
        if why:
            room = SELL_WITHIN_LATE if q >= LATE else SELL_WITHIN
            y = next((k for k in range(q + 1, min(q + room, NB - 1) + 1) if x.real[k]), None)
            if y is not None:
                return {**t, "m_out": y, "raw_out": float(x.o[y]), "why": why, "how": "late" if y > q + 1 else None}
            f = float(day.c[q]) * (1 + float(np.nan_to_num(prem[q])))
            return {**t, "m_out": min(q + 1, NB - 1), "raw_out": core.worked_price(f, strike, side, opts.nearest_close(strike, side, q)), "why": why, "how": "modelled"}
    return {**t, "m_out": NB - 1, "raw_out": float(x.c[np.flatnonzero(np.isfinite(x.c))[-1]]), "why": "EOD", "how": "late"}


class History:
    """The sessions' lines of both indexes out of the store, each worked out once. A session whose candles are not stored (or too
    few of them, the live engine's own marks) is not tested; the days after it are compared with what the running app itself
    saw of it, when it did: a reading that is there is nearer to live than none. The run says so."""

    def __init__(self, src: data.Stores, store: EL.LinesStore):
        self.src, self.store, self.built = src, store, 0
        self._seen: Dict[tuple, Optional[core.Session]] = {}
        self._prem: Dict[tuple, np.ndarray] = {}
        self.blind = set()                                # sessions whose whole chain has no units stored
        self.gaps: Dict[tuple, str] = {}                  # {(index, day): why its candles cannot be read}
        self.live = set()                                 # those of them the running app had seen

    def get(self, ix: str, d: date) -> Optional[core.Session]:
        k = (ix, d)
        if k not in self._seen:
            how = EL.build_day(self.store, self.src, ix, d)
            self.built += how == "built"
            x = self.store.get(ix, d)
            if how not in ("built", "kept"):
                self.gaps[k] = how
                if x is not None:
                    self.live.add(k)
            elif x is not None:
                self._prem[k] = x["lines"][6]
                if not np.isfinite(x["lines"][4]).any():
                    self.blind.add(k)
            self._seen[k] = core.Session(x["lines"]) if x is not None else None
            for old in [q for q in self._seen if q[0] == ix][:-2 * core.BACK]:      # as far as anybody looks back
                self._seen.pop(old)
                self._prem.pop(old, None)
        return self._seen[k]

    def prem(self, ix: str, d: date) -> np.ndarray:
        return self._prem[(ix, d)]

    def usual(self, ix: str, d: date) -> core.Usual:
        """The sessions before d that the store has options for, ready to judge d against."""
        i = self.src.at[ix][d]
        return core.Usual([self.get(ix, x) for x in self.src.days[ix][max(0, i - core.BACK):i] if x >= data.FIRST_DAY[ix]])


def averages_before(src: data.Stores, ix: str) -> Dict[date, core.Averages]:
    """{session: the running averages as they stand when it opens}."""
    out, a = {}, core.Averages()
    for d in src.days[ix]:
        b = core.Averages()
        b.fast, b.slow = a.fast, a.slow
        out[d] = b
        a.close(src.index_day(ix, d)[:, 3])
    return out


def run(src: data.Stores, store: EL.LinesStore, cfg: dict, *, start: date, end: date, lot_of: Callable[[str, str], int], slip: Dict[str, float],
        charges: Callable[[str, float, float, int], float], left_of: Callable[[str, date, str], int],
        progress: Optional[Callable[[int, int, date, int], None]] = None, cancelled: Optional[Callable[[], bool]] = None) -> dict:
    """The trades of all sessions from start to end (dicts, in the order of buying) and what happened besides."""
    hist, avg = History(src, store), {ix: averages_before(src, ix) for ix in core.INDEXES}
    mult, days = parse_dte_lot_mult(cfg["dte_lot_mult"]), sorted({d for ix in core.INDEXES for d in src.days[ix] if start <= d <= end})
    out = {"trades": [], "days": 0, "days_traded": 0, "by_index": {"N": [], "S": []}, "no_options": [], "skipped_dte": 0, "signals": {}, "skipped": {}, "hist": hist, "span": days}

    def skip(why):
        out["skipped"][why] = out["skipped"].get(why, 0) + 1
    for n, d in enumerate(days):
        if cancelled and cancelled():
            out["cancelled"] = True
            break
        how = {ix: src.chain_of(ix, d) if d in src.at[ix] else "no index candles" for ix in core.INDEXES}
        left = {ix: None if isinstance(how[ix], str) else left_of(ix, d, how[ix][0]) for ix in core.INDEXES}
        out["days"] += 1
        for x in core.INDEXES:                             # both indexes are read on every session: they are the history of later days
            if d in src.at[x]:
                hist.get(x, d)
        ends_n = left["N"] == 0 or (left["N"] is None and src.expiry("N", d) == d.isoformat())      # NIFTY's day, also when it is not stored
        for x in core.INDEXES:                             # no option candles that day, or too few. Sensex: a NIFTY day, as the live engine has it
            if (x, d) in hist.gaps:
                left[x] = None
        ix = core.index_of(0 if ends_n else left["N"], left["S"], cfg)
        if left[ix] is None:
            out["no_options"].append(d)
            continue
        out["by_index"][ix].append(d)
        lots, tag = lots_for_day(int(cfg["lots"]), mult, left[ix])
        if tag == "skip":
            out["skipped_dte"] += 1
            continue
        got = _day(src, hist, avg[ix][d], cfg, ix, d, how[ix][0], left[ix], lots, lot_of(ix, how[ix][0]), slip[ix], charges, out, skip)
        out["trades"] += got
        out["days_traded"] += bool(got)
        if progress:
            progress(n + 1, len(days), d, len(out["trades"]))
    return out


def _day(src, hist: History, avg: core.Averages, cfg, ix, d, expiry, left, lots, lot, slip, charges, out, skip) -> List[dict]:
    today, i = hist.get(ix, d), src.at[ix][d]
    X = src.index_day(ix, d)
    day = core.Day(X, [src.index_day(ix, x) for x in src.days[ix][max(0, i - core.RANGE_DAYS):i]], left, avg)
    if today is None or (ix, d) in hist.gaps or not day.ready:
        return []
    usual = hist.usual(ix, d)
    quiet, loud = usual.quiet(today), usual.loud(today)
    found = core.signals(day, quiet, loud, today.share, cfg, core.parts_of(ix, cfg))
    for v in found.values():
        for part, _ in v:
            out["signals"][part] = out["signals"].get(part, 0) + 1
    if not found:
        return []
    opts, book, trades, qty = src.trade(ix, d, expiry, (ix, d) in hist.blind), core.Book(cfg), [], lots * lot
    units = float(cfg["min_units_n" if ix == "N" else "min_units_s"])
    for m in sorted(found):
        for part, side in book.may(m, found[m]):
            pick = core.pick_strike(ix, X[m, 3], side, core.dearest(X[m, 3], lot, cfg), units, opts.quote(side, m), cfg)
            if pick is None:
                skip("no option fits the price limit and traded enough")
                continue
            t = walk(opts, day, quiet, hist.prem(ix, d), part, side, pick[0], m, cfg)
            if t is None:
                skip("the option did not trade after the signal")
                continue
            a, b = t["raw_in"] + slip, max(t["raw_out"] - slip, 0.05)
            cost = float(charges(ix, a, b, qty))
            gross = (b - a) * qty
            t.update(day=d, ix=ix, part=part, side=side, strike=pick[0], off=pick[1], expiry=expiry, left=left, m_sig=m, lots=lots, qty=qty,
                     symbol=opts.option(pick[0], side).symbol, entry_price=a, exit_price=b, gross=gross, charges=cost, net=gross - cost,
                     idx_sig=float(X[m, 3]), idx_in=float(X[t["m_in"], 0]), idx_out=float(X[t["m_out"], 0]),
                     quiet=float(quiet[m]), loud=float(loud[m]))
            trades.append(t)
            book.bought(part, side)
            book.sold(part, t["net"], t["m_out"])
            break
    return trades
