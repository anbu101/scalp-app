# backend/app/engine/emc/ember_core.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: the rules, as plain functions (numpy; no broker, no database,
# no clock). The backtest and the live engine both decide with these, so a signal means the same thing in both.
"""EMC_V1 "Ember", Edition F (study TD-436, 31 Dec 2026) - buys one weekly option at a time, never sells first.

The idea: buy against what the option crowd is paying for. Five ways in, one position over all of them:
  pause    calls are unusually cheap against puts (QUIET over 2) and the index has not run yet: a call; mirrored: a put.
           Once a day each side. Sold when the reading is gone, when the index goes 0.3 usual day ranges against it, 15:01.
  trend    the 5-minute EMA 7 is over EMA 20, the cross is fresh or the index is not above yesterday's close, the crowd
           leans to puts (LOUD) and calls are not dear. Sold when the averages cross back, index 0.3 against, 15:01.
  turn     a washed-out morning turns, or everybody paid for puts and the index makes a new high: a call; mirrored: a put.
           10:00 to 12:45, the first time only. Target 100 %, 15:01.
  trap     puts only: a gap down that is bought back, a level that does not hold, a high at R1 that is sold.
           Sold after 90 minutes or when the index has gone 0.4 with it or 0.2 against it.
  morning  expiry day only, at 09:19, 09:24, 09:29 or 09:34 after a calm day: a put. Target 100 %, 15:01.
Every option has a stop 30 % under the buying price. Puts only with at most two sessions left to the expiry. The last signal
is at 13:00, two losing trades end the day. The day trades NIFTY; on the day Sensex's weekly contract expires (and NIFTY's
does not) it trades Sensex, with pause, trend and morning only.

Words: minute m = 0 is 09:15, 374 is 15:29. side 0 = call (CE), 1 = put (PE). An index day is an array (375, 4) of open,
high, low, close; minutes not known yet are NaN. N, S = NIFTY, Sensex. "Known at minute m" = its candle has closed. Nothing
at minute m reads a later minute: cutting a day off at m gives the same answer (test_ember_core.py, test_ember_runner.py).
A limit that is met to within EPS counts as standing on it: "at least" and "at most" take it, "over" and "under" do not."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from app.engine.snx_v1.sphinx_core import NB, OPEN_MIN, SIDES, STEP, carry, hm, index_day, mm, nearest  # noqa: F401  (shared with the others)

EDITION = "F"
INDEXES = ("N", "S")
PARTS = ("pause", "trend", "turn", "trap", "morning")       # also the order inside one minute
SENSEX_PARTS = ("pause", "trend", "morning")                # turn and trap did not prove themselves there
EPS = 1e-9
NAN = float("nan")
MIN_CANDLES = 200                       # a session with fewer index candles (Diwali evening, a test hour) does not count
RANGE_DAYS = 14                         # usual range = mean high - low of so many sessions before today

# what a session leaves behind for the days after it: seven lines of 375 minutes (day_lines)
LINES = ("skew05", "skew10", "skew15", "near", "calls", "puts", "prem")
WINDOW = 10                             # option candles count only within so many strikes of the index in their own minute
SKEW_AT = (0.5, 1.0, 1.5)               # x the straddle
QUIET_MEANS, QUIET_BACK, QUIET_KNOWN = (15, 30, 45), (7, 10, 14), 0.6
MONEY_MEANS, LOUD_BACK, LOUD_AFTER = (20, 30, 45), (14, 20, 30), 5
BACK = 30                               # the most sessions a reading looks back
SHARE_MIN = 30                          # the turn's money: rupees of the last 30 minutes
FUTURE_LOOK = 5                         # the implied future comes from a minute at most so far back

FLAT_DEFAULTS: dict = {
    "edition": EDITION,                 # tells these settings from those of the older editions (EMA 7 / 20 crosses)
    "sensex_expiry_on": True,           # the day Sensex's weekly contract expires is traded on Sensex
    "pause_on": True, "trend_on": True, "turn_on": True, "trap_on": True, "morning_on": True,
    "lots": 10, "lot_size_n": 0, "lot_size_s": 0,           # 0 = the contract's own lot
    "dte_lot_mult": {},                 # {sessions left: x lots}, 0 = no trades on that day
    "quiet_in": 2.0, "quiet_out": 0.6, "loud_in": 0.3,
    "stop_pct": 30.0, "target_pct": 100.0, "index_stop": 0.3,
    "cap_pct": 0.9, "risk_per_lot": 3000.0,                 # dearest option: 0.9 % of the index, and at most 3,000 rupees a lot lost at the stop
    "itm_steps": 10, "otm_steps": 10, "min_units_n": 650, "min_units_s": 200,
    "put_left": 2, "last_signal": "13:00", "out": "15:01", "max_losing": 2,
}
LIVE_KEYS = ("sensex_expiry_on", "pause_on", "trend_on", "turn_on", "trap_on", "morning_on", "lots", "lot_size_n", "lot_size_s",
             "dte_lot_mult")            # what Settings can change; every other rule of the live engine is FLAT_DEFAULTS

# parts of the rules that are not settings
PLACE_BACK, PLACE = 40, 0.6                                 # pause: where the index stands in the range of the 40 minutes before
TREND_FROM, CROSS_AGE, CROSS_ROOM, TREND_MAX, TREND_LOSERS = 30, 15, 0.3, 3, 2
TURN_FROM, TURN_UNTIL = 45, 210                             # 10:00 to 12:45
FALL_OPEN, FALL_CLOSE, TURN_BACK, TURN_VOTES, TURN_SPAN = 0.6, 0.8, (60, 75, 90), 2, 0.25
MONEY_SHARE, MONEY_HIGH, TURN_QUIET = 0.68, 20, -0.4
TRAP_MAX, TRAP_QUIET, TRAP_GAIN, TRAP_LOSS, TRAP_HOLD, TRAP_LAST = 2, 0.8, 0.4, 0.2, 90, 355
MORNING_AT, MORNING_QUIET, MORNING_RANGE, MORNING_HOUR = (4, 9, 14, 19), 0.8, 1.1, 0.1
BUY_WITHIN = 6                                              # minutes after the signal in which the option has to trade
TARGETS = ("turn", "morning")


def _mean(a: np.ndarray, axis=None) -> np.ndarray:
    """The mean of what is known; NaN where nothing is. (np.nanmean warns there, and silencing it is not safe with several threads.)"""
    g = np.isfinite(a)
    n = g.sum(axis)
    return np.where(n > 0, np.where(g, a, 0.0).sum(axis) / np.maximum(n, 1), np.nan)


def _spread(a: np.ndarray, mid: np.ndarray) -> np.ndarray:
    """The standard deviation of what is known over the first axis, around its mean `mid`."""
    g = np.isfinite(a)
    return np.sqrt(_mean(np.where(g, a - np.nan_to_num(mid), np.nan) ** 2, 0))


# ---------------------------------------------------------------- what one session's option chain says: seven lines
def _ladder(K, arrays, step):
    """Every strike from the lowest to the highest, a row of NaN where the chain has none."""
    K = np.asarray(K, float)
    ok = np.isfinite(K) & (np.abs(K / step - np.rint(K / step)) < 1e-9)
    K, arrays = K[ok], [a[ok] for a in arrays]
    if not len(K):
        return K, arrays
    n = int(round((K.max() - K.min()) / step)) + 1
    if n == len(K) and np.all(np.diff(K) > 0):
        return K, arrays
    G, at = K.min() + step * np.arange(n), np.rint((K - K.min()) / step).astype(int)
    out = []
    for a in arrays:
        b = np.full((n,) + a.shape[1:], np.nan)
        b[at] = a
        out.append(b)
    return G, out


def day_lines(K, close, vol, oi, ix, step: int, first: Optional[float] = None) -> np.ndarray:
    """(7, 375): the lines LINES of one session. K = strikes (n,), close / vol / oi = (n, 2, 375) of the 1-minute candles (NaN =
    no candle in that minute), ix = the index closes (375,), NaN from the minute on that is not known yet. first = the day's
    first index close when ix does not start at 09:15.
      skew..  (price of the put so many straddles UNDER the index - price of the call as far OVER it) / straddle
      near    log(open interest of puts / calls) around the index (1 % of it to each side), the last known one
      calls, puts   rupees traded in the minute, ten strikes to each side
      prem    (implied future - index) / index
    A day whose whole chain has no units stored: every candle counts as traded; open interest and rupees are unknown."""
    L = np.full((len(LINES), NB), np.nan)
    K, (close, vol, oi) = _ladder(K, [np.asarray(x, float) for x in (close, vol, oi)], step)
    known = np.isfinite(ix)
    if not len(K) or not known.any():
        return L
    n, mi = len(K), np.arange(NB)
    x = np.where(known, ix, np.nan)
    with np.errstate(invalid="ignore"):
        at = step * np.rint(x / step)
        dist = np.abs(K[:, None] - at[None]) / step
        near = dist <= WINDOW + EPS                         # (n, 375); False where the index is not known
    cl = np.where(near[:, None], close, np.nan)
    seen = np.isfinite(cl)
    un = np.where(seen, np.nan_to_num(vol), 0.0)
    blind = not (un > 0).any()                              # not one unit in the whole chain
    traded = seen if blind else un > 0
    C = carry(cl)
    a = np.where(known, (np.nan_to_num(at) - K[0]) / step, -1).astype(int)
    ok = (a >= 0) & (a < n)
    a = np.clip(a, 0, n - 1)
    s = np.where(ok, C[a, 0, mi] + C[a, 1, mi], np.nan)     # the straddle

    def price(side: int, lev: np.ndarray) -> np.ndarray:
        """The last close at a level between two strikes: straight between the logs of the two."""
        z = (lev - K[0]) / step
        z = np.where(np.isfinite(z), z, -5.0)
        lo = np.floor(z).astype(int)
        w = z - lo
        there = (lo >= 0) & ((lo + 1 < n) | ((w == 0) & (lo < n)))
        lo = np.clip(lo, 0, n - 1)
        p = C[lo, side, mi]
        q = np.where(w == 0, p, C[np.clip(lo + 1, 0, n - 1), side, mi])
        return np.where(there, np.exp(np.log(p) * (1 - w) + np.log(q) * w), np.nan)
    with np.errstate(all="ignore"):
        for j, d in enumerate(SKEW_AT):
            L[j] = (price(1, x - d * s) - price(0, x + d * s)) / s
        # open interest near the index
        if not blind:
            O = carry(np.where(near[:, None] & (oi > 0), oi, np.nan))
            f = float(first) if first is not None and np.isfinite(first) else float(x[np.flatnonzero(known)[0]])
            w = max(1, int(round(0.01 * f / step)))
            by = [np.where((dist <= w + EPS), O[:, k], np.nan) for k in (0, 1)]
            c, p = (np.where(np.isfinite(b).any(0), np.nansum(b, 0), np.nan) for b in by)
            L[3] = np.where(known, carry(np.log(np.where(p > 0, p, np.nan) / np.where(c > 0, c, np.nan))), np.nan)
            money = np.nansum(np.where(un > 0, cl * un, 0.0), 0)
            L[4], L[5] = np.where(known, money[0], np.nan), np.where(known, money[1], np.nan)
        L[6] = (implied_future(K, cl, traded, x) - x) / x
    return L


def implied_future(K, cl, traded, x) -> np.ndarray:
    """Of the three strikes nearest to the index that have a candle so far today: strike + call - put, the middle one (of two
    their mean), from the last minute, at most five back, in which a call and a put of the same strike both traded, plus
    what the index has done since; the index itself when there is none."""
    mi = np.arange(NB)
    both = traded[:, 0] & traded[:, 1]
    val = K[:, None] + cl[:, 0] - cl[:, 1]
    had = np.logical_or.accumulate(np.isfinite(cl).any(1), axis=1)
    d = np.where(had & np.isfinite(x)[None], np.abs(K[:, None] - np.nan_to_num(x)[None]), np.inf)
    i3 = np.argsort(d, axis=0, kind="stable")[:3]
    there = np.isfinite(np.take_along_axis(d, i3, 0))
    f, got = x.astype(float).copy(), ~np.isfinite(x)
    for back in range(FUTURE_LOOK + 1):
        q = np.maximum(mi - back, 0)
        b = both[i3, q] & there & (mi >= back)[None] & np.isfinite(x[q])[None]
        v, n = np.sort(np.where(b, val[i3, q], np.inf), axis=0), b.sum(0)      # the known ones first
        take = (n > 0) & ~got
        j = np.flatnonzero(take)
        f[j] = (v[(n[j] - 1) // 2, j] + v[n[j] // 2, j]) / 2 + x[j] - x[q[j]]
        got |= take
    return f


# ---------------------------------------------------------------- the two crowd readings
def last_mean(z: np.ndarray, k: int) -> np.ndarray:
    """Mean of the known values of the last k minutes of the day (since 09:15 while it is shorter); NaN where the minute itself
    is unknown."""
    v, g = np.nan_to_num(z), np.isfinite(z)
    a, b = window_sum(v, k), window_sum(g.astype(float), k)
    return np.where(g, a / np.maximum(b, 1), np.nan)


def window_sum(v: np.ndarray, k: int) -> np.ndarray:
    """Sum of the last k minutes, this one included. Added up afresh for every minute: a window without trades is exactly 0."""
    pad = np.zeros(v.shape[:-1] + (k - 1,))
    return np.lib.stride_tricks.sliding_window_view(np.concatenate([pad, v], -1), k, axis=-1).sum(-1)


class Session:
    """What the lines of one session say by themselves. Today's are made afresh every minute, a finished one once."""

    __slots__ = ("z", "x", "m1", "m2", "share")

    def __init__(self, lines: np.ndarray):
        L = np.asarray(lines, float)
        self.z = np.stack([[last_mean(L[j], k) for k in QUIET_MEANS] for j in range(3)])                      # (3, 3, 375)
        dark = ~(np.isfinite(L[4]) & np.isfinite(L[5]))
        c, p = np.nan_to_num(L[4]), np.nan_to_num(L[5])
        money = []
        with np.errstate(all="ignore"):
            for k in MONEY_MEANS:
                a, b = window_sum(c, k), window_sum(p, k)
                money.append(np.where(dark | (a + b <= 0), np.nan, -np.log((a + 1) / (b + 1))))
            self.x = np.stack(money + [L[3], L[6]])                                                          # (5, 375)
            a, b = window_sum(c, SHARE_MIN), window_sum(p, SHARE_MIN)
            s = np.where(dark | (a + b <= 0), np.nan, b / (a + b))
        s[:SHARE_MIN - 1] = np.nan
        self.share = s                                      # the puts' part of the rupees of the last 30 minutes
        self.m1, self.m2 = _mean(self.x, 1), _mean(self.x * self.x, 1)


class Usual:
    """The sessions before today, ready to judge today against. past = the Session of each of them, oldest first (30 are enough),
    None for a session that has no lines."""

    def __init__(self, past: Sequence[Optional[Session]]):
        P = list(past)[-BACK:]
        self.sessions, self.known = len(P), sum(p is not None for p in P)
        n = QUIET_BACK[-1]
        Z = np.full((n, len(SKEW_AT), len(QUIET_MEANS), NB), np.nan)
        for i, p in enumerate(reversed(P[-n:])):
            if p is not None:
                Z[n - 1 - i] = p.z
        M1, M2 = np.full((max(len(P), 1), 5), np.nan), np.full((max(len(P), 1), 5), np.nan)
        for i, p in enumerate(P):
            if p is not None:
                M1[i], M2[i] = p.m1, p.m2
        self._q, self._l = [], []
        for q in QUIET_BACK:
            A = Z[n - q:]
            mid = _mean(A, 0)
            self._q.append((np.isfinite(A).sum(0) >= QUIET_KNOWN * q - EPS, mid, np.maximum(_spread(A, mid), 1e-12)))
        if len(P) >= LOUD_AFTER:
            for q in LOUD_BACK:
                mid = _mean(M1[-q:], 0)
                mid[:4] = 0.0                                # only the future's premium is measured from its own mean
                size = _mean(M2[-q:], 0) - mid * mid
                self._l.append((mid, np.sqrt(np.where(np.isfinite(size), np.maximum(size, 1e-12), np.nan))))

    def quiet(self, t: Session) -> np.ndarray:
        """(375,), + = calls are the cheap side. The mean of those of 27 numbers that are known, NaN when none is: three skews,
        each averaged over 15, 30 and 45 minutes, each against the same minute of the last 7, 10 and 14 sessions."""
        s, n, g = np.zeros(NB), np.zeros(NB), np.isfinite(t.z)
        for ok, mid, sd in self._q:
            k = ok & g
            with np.errstate(invalid="ignore"):
                s += np.where(k, np.clip((t.z - mid) / sd, -9, 9), 0.0).sum((0, 1))
            n += k.sum((0, 1))
        return np.where(n > 0, s / np.maximum(n, 1), np.nan)

    def loud(self, t: Session) -> np.ndarray:
        """(375,), + = the crowd leans to puts. The mean of the known ones of three: rupees traded in calls against puts, open
        interest near the index, the implied future's premium, each in its usual size of the last 14, 20 and 30 sessions."""
        if not self._l:
            return np.full(NB, np.nan)
        with np.errstate(invalid="ignore"):
            V = np.stack([np.clip((t.x - mid[:, None]) / size[:, None], -4, 4) for mid, size in self._l])     # (3, 5, 375)
        return _mean(np.stack([_mean(V[:, :3], (0, 1)), _mean(V[:, 3], 0), -_mean(V[:, 4], 0)]), 0)


# ---------------------------------------------------------------- the index
class Averages:
    """EMA 7 and EMA 20 of the 5-minute closes; they run on across all sessions."""

    def __init__(self):
        self.fast = self.slow = None

    def day(self, closes: np.ndarray) -> np.ndarray:
        """EMA 7 - EMA 20 at the end of each of a day's 75 five-minute candles, NaN from the first unfinished one on."""
        return self._run(closes)[0]

    def close(self, closes: np.ndarray) -> None:
        """A session is over: the averages go on from here."""
        _, self.fast, self.slow = self._run(closes)

    def _run(self, closes):
        a, b, out = self.fast, self.slow, np.full(NB // 5, np.nan)
        for k, v in enumerate(np.asarray(closes, float)[4::5]):
            if v != v:
                break
            a = v if a is None else a + (2 / 8) * (v - a)
            b = v if b is None else b + (2 / 21) * (v - b)
            out[k] = a - b
        return out, a, b


class Day:
    """One session of one index, with what the sessions before it say. X = (375, 4), NaN where not known yet; prior = the
    session arrays before it, oldest first; left = sessions after this one up to and including the contract's last one."""

    def __init__(self, X: np.ndarray, prior: Sequence[np.ndarray], left: int, averages: Averages):
        self.X, self.left = X, int(left)
        self.o, self.h, self.l, self.c = X.T
        w = list(prior)[-RANGE_DAYS:]
        self.u = float(np.mean([x[:, 1].max() - x[:, 2].min() for x in w])) if len(w) == RANGE_DAYS else NAN
        y = w[-1] if w else np.full((NB, 4), np.nan)
        self.ph, self.pl, self.pc = float(y[:, 1].max()), float(y[:, 2].min()), float(y[NB - 1, 3])
        self.hour = self.pc - float(y[NB - 61, 3])          # what yesterday's last hour did
        self.r1 = 2 * (self.ph + self.pl + self.pc) / 3 - self.pl
        self.high3 = float(max(x[:, 1].max() for x in w[-3:])) if w else NAN
        self.up = averages.day(self.c)

    @property
    def ready(self) -> bool:
        return self.u > 0 and np.isfinite(self.pc)


# ---------------------------------------------------------------- the five ways in
def signals(d: Day, quiet: np.ndarray, loud: np.ndarray, share: np.ndarray, cfg: dict, parts: Iterable[str] = PARTS,
            upto: int = NB - 1) -> Dict[int, List[Tuple[str, int]]]:
    """{minute: [(part, side)]} of a day up to minute `upto`, in the order they are asked. What was bought or not plays no part
    here (Book does that), so this can be worked out afresh every minute and after every restart."""
    E: Dict[int, List[Tuple[str, int]]] = {}
    parts, last = set(parts), min(mm(cfg["last_signal"]), int(upto), NB - 1)
    if not d.ready:
        return E
    o, h, l, c, u, pc = d.o[0], d.h, d.l, d.c, d.u, d.pc
    q0 = np.nan_to_num(quiet)
    puts = d.left <= int(cfg["put_left"])

    def add(m: int, part: str, side: int):
        if side == 0 or puts:
            E.setdefault(m, []).append((part, side))
    if "pause" in parts:
        need = float(cfg["quiet_in"])
        for m in range(PLACE_BACK, last + 1):
            q = quiet[m]
            if not abs(q) > need + EPS:
                continue
            lo, hi = l[m - PLACE_BACK:m].min(), h[m - PLACE_BACK:m].max()
            place = (c[m] - lo) / max(hi - lo, 1e-9)
            if q > 0 and place < PLACE - EPS:
                add(m, "pause", 0)
            if q < 0 and place > 1 - PLACE + EPS:
                add(m, "pause", 1)
    if "trend" in parts:
        for m in range(TREND_FROM + 4, last + 1, 5):        # only when a 5-minute candle closes
            k = m // 5
            for side, g in ((0, 1), (1, -1)):
                if not d.up[k] * g > 0:
                    continue
                age = next((5 * (k - j) for j in range(k, 0, -1) if not d.up[j - 1] * g > 0), 999)
                x = (c[m] - pc) * g / u
                if ((age <= CROSS_AGE and x <= CROSS_ROOM + EPS) or x <= EPS) and loud[m] * g >= cfg["loud_in"] - EPS and quiet[m] * g >= -EPS:
                    add(m, "trend", side)
    if "turn" in parts:
        for side, g in ((0, 1), (1, -1)):
            hh, ll, cc = (h, l, c) if g > 0 else (-l, -h, -c)
            part = share if g > 0 else 1 - share
            for m in range(TURN_FROM, min(TURN_UNTIL, last) + 1):
                if (_washed_out(hh, ll, cc, o * g, pc * g, u, m) or _paid_out(hh, cc, part, m)) and q0[m] * g >= TURN_QUIET - EPS:
                    add(m, "turn", side)
                    break                                   # the first time only, bought or not
    if "trap" in parts:
        for m in _traps(d, last):
            if q0[m] <= TRAP_QUIET + EPS:
                add(m, "trap", 1)
    if "morning" in parts and d.left == 0:
        if (d.ph - d.pl) / u <= MORNING_RANGE + EPS and d.hour / u <= MORNING_HOUR + EPS:
            for m in MORNING_AT:
                if m <= last and np.isfinite(c[m]) and q0[m] <= MORNING_QUIET + EPS:
                    add(m, "morning", 1)
                    break
    for v in E.values():
        v.sort(key=lambda e: (PARTS.index(e[0]), e[1]))
    return E


def _washed_out(h, l, c, o, pc, u, m: int) -> bool:
    """The turn's first trigger, for a call: the day fell far, is still under its open, and closes over the high of the last hour."""
    if m < TURN_BACK[1]:
        return False
    low = l[:m + 1].min()
    if not (o - low >= FALL_OPEN * u - EPS or max(o, pc) - low >= FALL_CLOSE * u - EPS) or not c[m] < o - EPS:
        return False
    votes = sum(m >= k and c[m] > h[m - k:m].max() + EPS for k in TURN_BACK)
    k = TURN_BACK[1]
    return votes >= TURN_VOTES and h[m - k:m].max() - l[m - k:m].min() >= TURN_SPAN * u - EPS


def _paid_out(h, c, share, m: int) -> bool:
    """Its second trigger: in the last half hour the puts had 68 % of the rupees, and the minute closes over the 20-minute high."""
    s = share[max(0, m - SHARE_MIN + 1):m + 1]
    return bool((s >= MONEY_SHARE - EPS).any()) and bool(c[m] > h[m - MONEY_HIGH:m].max() + EPS)


def _traps(d: Day, last: int) -> List[int]:
    """The minutes at which one of the three traps springs, each its first time of the day only."""
    o, h, c, u, pc, r1 = d.o[0], d.h, d.c, d.u, d.pc, d.r1
    out = set()
    if (o - pc) / u <= -0.1 + EPS:                          # A: opened lower, bought back over yesterday's close
        a = next((m for m in range(0, last + 1) if (c[m] - pc) / u >= 0.125 - EPS), None)
        if a is not None and 5 <= a <= 135:
            out.add(a)
    if (o - pc) / u >= 0.2 - EPS:                           # B: opened higher, was over a level, a 3-minute candle closes under it
        top = np.maximum.accumulate(h)
        for m in range(8, last + 1, 3):
            if any(top[m] >= v + 0.15 * u - EPS and c[m] < v - EPS for v in (d.ph, d.high3, r1)):
                out.add(m)
                break
    for m in range(14, min(195, last) + 1, 5):              # C: a 5-minute candle reaches R1 and closes back under it
        if h[m - 4:m + 1].max() >= r1 - 0.03 * u - EPS and c[m] <= r1 - 0.05 * u + EPS:
            out.add(m)
            break
    return sorted(out)


# ---------------------------------------------------------------- the way out
def leaves(part: str, side: int, d: Day, quiet: np.ndarray, sig: int, bought: int, m: int, cfg: dict) -> Optional[str]:
    """Why an option is sold at the open of the next minute, read at the close of minute m (from the buying minute on), or None.
    The option's own stop and target are not here: they work on touch, before this is asked."""
    g = 1 - 2 * side
    moved = (d.c[m] - d.c[sig]) * g / d.u
    if part == "trap":
        if moved >= TRAP_GAIN - EPS:
            return "INDEX_TP"
        if moved <= -TRAP_LOSS + EPS:
            return "INDEX_SL"
        return "TIME" if m - bought >= TRAP_HOLD else "EOD" if m >= TRAP_LAST else None
    if part in ("pause", "trend") and 0 < float(cfg["index_stop"]) <= EPS - moved:        # 0 = none
        return "INDEX_SL"
    if part == "pause" and quiet[m] * g < float(cfg["quiet_out"]) - EPS:
        return "READING"
    k = (m + 1) // 5 - 1
    if part == "trend" and k >= 0 and d.up[k] * g < 0:
        return "XOVER"
    return "EOD" if m >= mm(cfg["out"]) - 1 else None


def out_by(part: str, bought: int, cfg: dict) -> int:
    """The minute by which an option bought in minute `bought` is sold whatever the readings say (trap: 90 minutes and one)."""
    return min(bought + TRAP_HOLD, TRAP_LAST) + 1 if part == "trap" else mm(cfg["out"])


# ---------------------------------------------------------------- which option
def dearest(spot: float, lot: int, cfg: dict) -> float:
    """The dearest price paid: cap_pct of the index, and so much that the stop loses risk_per_lot rupees on one lot."""
    return min(float(cfg["cap_pct"]) / 100 * float(spot), float(cfg["risk_per_lot"]) / (float(cfg["stop_pct"]) / 100 * int(lot)))


def pick_strike(ix: str, spot: float, side: int, cap: float, min_units: float, quote: Callable[[float], Optional[Tuple[float, float]]],
                cfg: dict) -> Optional[Tuple[float, int]]:
    """(strike, steps out of the money) or None: from ten strikes in the money to ten out of it the first option that costs at
    most `cap` at the signal minute's close and traded min_units units in it. quote(strike) -> (close, units) or None."""
    step, g = STEP[ix], 1 - 2 * side
    at = nearest(spot, step)
    for k in range(-int(cfg["itm_steps"]), int(cfg["otm_steps"]) + 1):
        K = at + g * k * step
        q = quote(K)
        if q is not None and q[0] == q[0] and q[0] <= cap + EPS and q[1] >= min_units - EPS:
            return K, k
    return None


def worked_price(future: float, strike: float, side: int, nearest_close: Optional[float]) -> float:
    """Backtest only: what an option is worth that has no candle to be sold at. The implied future of the last minute known at
    the sale against the strike; when that is nothing, half the last price of the nearest option that traded."""
    v = (future - strike) * (1 - 2 * side)
    return float(v) if v > 0 else max(0.5 * float(nearest_close or 0.0), 0.05)


# ---------------------------------------------------------------- one trade at a time
class Book:
    """What was bought and sold today, over all five ways in: it says which signals may still be bought."""

    def __init__(self, cfg: dict):
        self.max_losing = int(cfg["max_losing"])
        self.count: Dict[Tuple[str, int], int] = {}
        self.losing: Dict[str, int] = {}
        self.open = False
        self.sold_m = -1

    @property
    def done(self) -> bool:
        """Two losing trades end the day."""
        return self.max_losing > 0 and sum(self.losing.values()) >= self.max_losing

    def _n(self, part: str) -> int:
        return self.count.get((part, 0), 0) + self.count.get((part, 1), 0)

    def full(self, part: str, side: int) -> bool:
        """Has this way in had its trades of the day? Turn and morning put come only once anyway (signals()); live a reading that
        is filled in later can move that one time, and the book keeps it at one trade."""
        if part == "trend":
            return self._n(part) >= TREND_MAX or self.losing.get(part, 0) >= TREND_LOSERS
        if part == "trap":
            return self._n(part) >= TRAP_MAX
        return self.count.get((part, side), 0) >= 1

    def may(self, m: int, found: Sequence[Tuple[str, int]]) -> List[Tuple[str, int]]:
        """The signals of minute m that may be bought now, in the order to try them. After a sale in a minute the next signal is
        that of the minute after it."""
        if self.open or self.done or m <= self.sold_m:
            return []
        return [(p, s) for p, s in found if not self.full(p, s)]

    def bought(self, part: str, side: int) -> None:
        self.open = True
        self.count[(part, side)] = self.count.get((part, side), 0) + 1

    def sold(self, part: str, net: float, minute: int) -> None:
        self.open, self.sold_m = False, max(self.sold_m, int(minute))
        if net < 0:
            self.losing[part] = self.losing.get(part, 0) + 1


# ---------------------------------------------------------------- which index, which size
def parts_of(ix: str, cfg: dict) -> Tuple[str, ...]:
    """The ways in that are on for a day on this index."""
    return tuple(p for p in (PARTS if ix == "N" else SENSEX_PARTS) if cfg.get(f"{p}_on", True))


def sessions_left(d: date, expiry, known: Sequence[date], trades: Callable[[date], bool]) -> int:
    """Sessions after d up to and including the contract's date (0 = its expiry day): the known ones, after the last of them the
    exchange's calendar. known = session dates, oldest first (today itself may be the last)."""
    e = date.fromisoformat(expiry[:10]) if isinstance(expiry, str) else expiry
    last = known[-1] if known else d
    n = sum(1 for s in known if d < s <= e)
    x = max(d, last) + timedelta(days=1)
    while x <= e:
        n += bool(trades(x))
        x += timedelta(days=1)
    return n


def index_of(left_n: Optional[int], left_s: Optional[int], cfg: dict) -> str:
    """"S" on the day Sensex's weekly contract expires and NIFTY's does not, when the switch is on; else "N". None = no contract
    of that index can be traded that day."""
    return "S" if cfg.get("sensex_expiry_on", True) and left_s == 0 and left_n != 0 else "N"
