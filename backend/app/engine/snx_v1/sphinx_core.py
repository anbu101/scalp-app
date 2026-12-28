# backend/app/engine/snx_v1/sphinx_core.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the rules, as plain functions (numpy; no broker, no database,
# no clock). The backtest and the live engine both decide with these, so a signal means the same thing in both.
# ── SNX_WEEKEND_20261229 ── (TD-406) the weekend trade and the yesterday rule (study TD-405); morning target 100 %, until 12:00.
"""SNX_V1 "Sphinx" - buys Sensex weekly options, one position at a time.

Four kinds of trade (studies TD-386 and TD-405, 28 Dec 2026):
  weekend   the last session before a break of two or more days: the hourly Sensex candle that closed at 15:15 lies over its
            50-candle average (a call) or under it (a put): bought 15:15, sold 09:20 next session. Not when the evening rule
            asks for the other side.
  evening   (any other session) Sensex, NIFTY and BankNifty all moved the same way today, 0.25 usual day ranges or more on
            average, and the options are not already priced for more of it than usual: bought 15:15, sold 09:16 next session.
  morning   a 3-, 4-, 5- or 6-minute Sensex candle closes outside its Bollinger band, beyond yesterday's pivot R1 / S1,
            with RSI stretched, the first time in 30 minutes, until 12:00: stop 12 %, target 100 %, out 15:01.
  break     Sensex leaves its first 20 minutes' range or its last 40 minutes' range, and the option market agrees (the
            gauge X of three option chains): stop 25 %, out 15:11.
Yesterday rule, for morning and break: no put on the day after a session that closed more than 1.2 usual day ranges up, no
call on the day after one that closed so much down.

Words: minute m = 0 is 09:15, 374 is 15:29. side 0 = call (CE), 1 = put (PE). An index day is an array (375, 4) of
open, high, low, close; minutes not known yet are NaN. S, N, B = Sensex, NIFTY, BankNifty."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

NB = 375
OPEN_MIN = 9 * 60 + 15
INDEXES = ("S", "N", "B")
STEP = {"S": 100, "N": 50, "B": 100}
CHARTS = (3, 4, 5, 6)                    # the morning trade's candle lengths, minutes
LEGS = ("weekend", "evening", "morning", "break")      # also the order inside one minute
NIGHTS = ("weekend", "evening")          # ── SNX_WEEKEND_20261229 ── bought at 15:15, sold the next session; no stop, no target
TREND_CANDLE = 60                        # the weekend trade reads candles of so many minutes, counted from 09:15, whole ones only
SIDES = ("CE", "PE")
RANGE_DAYS = 14                          # usual range = mean high - low of so many sessions before today
GAUGE_DAYS, GAUGE_MIN = 20, 8            # the gauge is read against so many sessions before today (at least 8 of them)
BASE_M = 5                               # open interest is counted from 09:20
CLIP = 2.5
NOW_M = (330, 360)                       # price check: 14:45..15:14 of today ...
USUAL_M = (344, 375)                     # ... against 14:59..15:29 of the sessions before
USUAL_N, USUAL_MIN, USUAL_BACK = 4, 2, 59
MIN_CANDLES = 200                        # a session with fewer index candles does not count
NAN = float("nan")

FLAT_DEFAULTS: dict = {
    "weekend_on": True, "evening_on": True, "morning_on": True, "break_on": True,
    "lots": 10, "lot_size": 0,
    "itm_steps": 10, "min_units": 200, "max_losing": 2,
    "evening_read": "15:14", "evening_move": 0.25, "evening_price_check": True, "evening_cap_pct": 0.5,
    "evening_sell": "09:16",
    "weekend_cap_pct": 0.6, "weekend_sell": "09:20", "weekend_ema": 50, "weekend_gap_days": 2,      # (it is read at evening_read too)
    "yesterday_max": 1.2,                # x usual day range, 0 = off
    "morning_until": "12:00", "morning_near": 0.45, "morning_quiet": 30, "bb_len": 20, "bb_mult": 2.0, "rsi_len": 14,
    "rsi_high": 70.0, "rsi_low": 30.0, "morning_stop_pct": 12.0, "morning_target_pct": 100.0, "morning_out": "15:01",
    "morning_cap_pct": 0.875,
    "break_from": "09:35", "break_lookback": 40, "break_gauge": 1.25, "break_until": "13:30", "break_stop_pct": 25.0,
    "break_out": "15:11", "break_cap_pct": 0.875,
}


def mm(hhmm: str) -> int:
    """'HH:MM' -> minute of the session (09:15 = 0)."""
    h, m = str(hhmm).split(":")
    return int(h) * 60 + int(m) - OPEN_MIN


def hm(m: int) -> str:
    t = OPEN_MIN + int(m)
    return f"{t // 60:02d}:{t % 60:02d}"


def nearest(x: float, step: int) -> float:
    """The strike nearest to x; a tie goes to the even multiple of the step."""
    return float(step * round(float(x) / step))


def carry(A: np.ndarray) -> np.ndarray:
    """The last known value along the last axis (NaN before the first)."""
    i = np.where(np.isfinite(A), np.arange(A.shape[-1]), -1)
    np.maximum.accumulate(i, axis=-1, out=i)
    return np.where(i >= 0, np.take_along_axis(A, np.maximum(i, 0), -1), np.nan)


# ---------------------------------------------------------------- the index
def index_day(rows: Dict[int, Sequence[float]], upto: int = NB - 1) -> Optional[np.ndarray]:
    """{minute: (o, h, l, c, ...)} -> a day (375, 4). A missing minute carries the last close; minutes before the first
    stored one stand flat at its open; minutes after `upto` stay NaN (a day that is still running)."""
    A = np.full((NB, 4), np.nan)
    for m, r in rows.items():
        if 0 <= m <= upto and r is not None:
            A[m] = [float(v) for v in r[:4]]
    ok = np.flatnonzero(np.isfinite(A[:, 3]))
    if not len(ok):
        return None
    if ok[0] > 0:
        A[:ok[0]] = A[ok[0], 0]
    for m in range(int(ok[0]) + 1, min(int(upto), NB - 1) + 1):
        if not np.isfinite(A[m, 3]):
            A[m] = A[m - 1, 3]
    return A


def usual_range(prior: Sequence[np.ndarray], n: int = RANGE_DAYS) -> Optional[float]:
    """Mean of high - low of the n sessions before today (today is not in it)."""
    w = list(prior)[-n:]
    return float(np.mean([np.nanmax(x[:, 1]) - np.nanmin(x[:, 2]) for x in w])) if len(w) == n else None


def day_levels(prev: np.ndarray) -> dict:
    """Yesterday's high, low, last price (the 15:29 close) and the first pivots R1 and S1."""
    h, l, c = float(np.nanmax(prev[:, 1])), float(np.nanmin(prev[:, 2])), float(prev[NB - 1, 3])
    p = (h + l + c) / 3
    return {"h": h, "l": l, "c": c, "r1": 2 * p - l, "s1": 2 * p - h}


# ---------------------------------------------------------------- the morning trade
def _band_rsi(x: np.ndarray, cfg: dict) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    n, k, r = int(cfg["bb_len"]), float(cfg["bb_mult"]), int(cfg["rsi_len"])
    N = len(x)
    rsi = np.full(N, np.nan)
    if N > r:
        ch = np.diff(x)
        g, l = np.maximum(ch, 0), np.maximum(-ch, 0)
        ag, al = g[:r].mean(), l[:r].mean()
        rsi[r] = 100 - 100 / (1 + ag / al) if al > 0 else 100.0
        for i in range(r + 1, N):
            ag = (ag * (r - 1) + g[i - 1]) / r
            al = (al * (r - 1) + l[i - 1]) / r
            rsi[i] = 100 - 100 / (1 + ag / al) if al > 0 else (100.0 if al == 0 else np.nan)
    if N < n:
        z = np.full(N, np.nan)
        return z, z, rsi
    w = np.lib.stride_tricks.sliding_window_view(x, n)
    pad = np.full(n - 1, np.nan)
    mu, sd = np.r_[pad, w.mean(1)], np.r_[pad, w.std(1)]
    return mu + k * sd, mu - k * sd, rsi


def morning_marks(days: Sequence[np.ndarray], levels: Sequence[Optional[dict]], cfg: dict) -> List[Tuple[Set[int], Set[int]]]:
    """For each index day, in order: (minutes in which an UP candle closed, the same for DOWN) on any of the four charts.
    levels[i] = day_levels of the session before days[i], None = no marks wanted there (warm-up). The closes run on from day
    to day; the last day may still be running (NaN after now)."""
    out: List[Tuple[Set[int], Set[int]]] = [(set(), set()) for _ in days]
    for n in CHARTS:
        ends = np.arange(1, NB // n + 1) * n - 1
        x = np.concatenate([d[ends, 3] for d in days])
        up, lo, rsi = _band_rsi(x, cfg)
        k = len(ends)
        for i, lv in enumerate(levels):
            if lv is None:
                continue
            s = slice(i * k, (i + 1) * k)
            with np.errstate(invalid="ignore"):
                u = (x[s] > up[s]) & (x[s] > lv["r1"]) & (rsi[s] > float(cfg["rsi_high"]))
                d = (x[s] < lo[s]) & (x[s] < lv["s1"]) & (rsi[s] < float(cfg["rsi_low"]))
            out[i][0].update(int(m) for m in ends[u])
            out[i][1].update(int(m) for m in ends[d])
    return out


def morning_signals(up: Set[int], dn: Set[int], lv: dict, ur: Optional[float], cfg: dict) -> List[Tuple[int, int]]:
    """[(minute, side)]: the first burst after so many quiet minutes, on a day with the pivot near yesterday's close."""
    out: List[Tuple[int, int]] = []
    if ur is None:
        return out
    last, quiet, near = mm(cfg["morning_until"]), int(cfg["morning_quiet"]), float(cfg["morning_near"]) * ur
    for side, S, room in ((0, up, lv["r1"] - lv["c"]), (1, dn, lv["c"] - lv["s1"])):
        if room > near:
            continue
        for m in sorted(S):
            if m <= last and not any(m - quiet <= q <= m - 1 for q in S):
                out.append((m, side))
    return out


# ---------------------------------------------------------------- the gauge
def chain_lines(K: np.ndarray, close: np.ndarray, vol: np.ndarray, oi: np.ndarray, ix: np.ndarray, ur: float, step: int,
                upto: int = NB - 1, missed: Sequence[int] = ()) -> Dict[str, np.ndarray]:
    """One day of one index's option chain -> its raw lines, each (375,), NaN where unknown:
      c  open interest added in puts minus in calls since 09:20, as a share of all of it (strikes within 1 % of the index)
      g  the implied future's stretch above the index, last 3 minutes against the day so far, in usual ranges
      h  rupees traded in calls against puts over the last 30 minutes, -1 .. +1 (10 strikes each side)
      p  the implied future's distance from the index, as a share of the index (the evening's price check)
    K = strikes, sorted; close, vol, oi = (strikes, 2, 375), NaN / 0 where nothing is known; ix = index closes (375,).
    missed: minutes whose prices never came (live only): the stretch stays where it was, it never counts as nothing."""
    K = np.asarray(K, float)
    ok = np.arange(NB) <= upto
    a = np.where(ok, step * np.round(np.where(np.isfinite(ix), ix, 0.0) / step), np.nan)
    OI = carry(np.where(np.nan_to_num(oi) > 0, oi, np.nan))
    LP = carry(close)
    val = np.nan_to_num(np.nan_to_num(close) * np.nan_to_num(vol))
    w = max(1, round(0.01 * float(ix[0]) / step))
    out = {k: np.full(NB, np.nan) for k in ("c", "g", "h", "p", "b")}
    if not len(K):
        return out
    dist = np.abs(K[:, None] - a[None, :])
    with np.errstate(invalid="ignore", divide="ignore"):
        near = dist <= w * step + 1e-6
        oc, op = np.where(near, OI[:, 0], np.nan), np.where(near, OI[:, 1], np.nan)
        has = np.isfinite(oc).any(0) & np.isfinite(op).any(0)
        dc = np.nan_to_num(oc - OI[:, 0, BASE_M][:, None]).sum(0)
        dp = np.nan_to_num(op - OI[:, 1, BASE_M][:, None]).sum(0)
        c = (dp - dc) / (np.nan_to_num(oc).sum(0) + np.nan_to_num(op).sum(0))
        out["c"] = np.where(has & (np.arange(NB) >= BASE_M) & ok, c, np.nan)
        pos = np.searchsorted(K, np.nan_to_num(a))
        hit = ok & (pos < len(K)) & (K[np.minimum(pos, len(K) - 1)] == a)
        pos = np.minimum(pos, len(K) - 1)
        mi = np.arange(NB)
        gap = np.where(hit, a + LP[pos, 0, mi] - LP[pos, 1, mi] - ix, np.nan)
        b = gap / ur if ur else np.full(NB, np.nan)
        for m in sorted(int(q) for q in missed):
            if 0 < m <= upto:
                b[m] = b[m - 1]
                gap[m] = np.nan
        out["b"], out["p"] = b, gap / ix
        b0 = np.nan_to_num(b)
        cs = np.cumsum(b0)
        n3 = cs - np.r_[np.zeros(3), cs[:-3]]
        out["g"] = np.where(ok, n3 / 3 - cs / (mi + 1), np.nan)
        wide = dist <= 10 * step + 1e-6
        A, P = np.where(wide, val[:, 0], 0.0).sum(0), np.where(wide, val[:, 1], 0.0).sum(0)
        ca, cp = np.r_[0, np.cumsum(A)], np.r_[0, np.cumsum(P)]
        lo = np.maximum(0, mi - 29)
        x, y = ca[mi + 1] - ca[lo], cp[mi + 1] - cp[lo]
        out["h"] = np.where(ok & (x + y > 0), (x - y) / np.where(x + y > 0, x + y, 1.0), np.nan)
    return out


def _against_usual(today: Optional[dict], past: Sequence[dict]) -> np.ndarray:
    """c, g, h of one index, each against the same minute of its sessions before today."""
    n3 = np.full((3, NB), np.nan)
    if today is None or not past:
        return n3
    PC, PG, PH = (np.array([p[k] for p in past], float) for k in ("c", "g", "h"))
    nc, ng, nh = (np.isfinite(z).sum(0) for z in (PC, PG, PH))
    with np.errstate(invalid="ignore", divide="ignore"):
        uc = np.where(nc >= GAUGE_MIN, np.nansum(np.abs(PC), 0) / np.maximum(nc, 1), np.nan)
        ug = np.where(ng >= GAUGE_MIN, np.nansum(np.abs(PG), 0) / np.maximum(ng, 1), np.nan)
        mh = np.nansum(PH, 0) / np.maximum(nh, 1)
        sh = np.sqrt(np.nansum((PH - mh) ** 2, 0) / np.maximum(nh, 1))
        n3[0], n3[1] = today["c"] / uc, today["g"] / ug
        n3[2] = np.where(nh >= GAUGE_MIN, (today["h"] - mh) / sh, np.nan)
    return n3


def gauge(today: Dict[str, Optional[dict]], past: Dict[str, Sequence[dict]]) -> np.ndarray:
    """X (375,): positive = the option market is leaning up. today {index: its lines, None = no chain}; past {index: the
    lines of its sessions with data among the last 20 sessions}. NaN = no reading, so no break trade."""
    Q = np.array([_against_usual(today.get(k), past.get(k) or []) for k in INDEXES])

    def mean(a):
        k = np.isfinite(a).sum(0)
        return np.where(k > 0, np.nansum(a, 0) / np.maximum(k, 1), np.nan)
    C = np.clip(mean(Q[:, 0]), -CLIP, CLIP)
    G = mean(np.clip(Q[:, 1], -CLIP, CLIP))
    H = np.clip(mean(Q[:, 2]), -CLIP, CLIP)
    return np.where(np.isfinite(C), C - np.nan_to_num(G) - np.nan_to_num(H), np.nan)


# ---------------------------------------------------------------- the range break
def break_events(ix: np.ndarray, cfg: dict, upto: int = NB - 1) -> List[Tuple[int, int]]:
    """[(minute, side)] of the range breaks, before the gauge is asked: the close leaves the opening range, or the range of
    the last 40 minutes, and did not in the minute before."""
    c, H, L = ix[:, 3], ix[:, 1], ix[:, 2]
    first, back = mm(cfg["break_from"]), int(cfg["break_lookback"])
    out: List[Tuple[int, int]] = []
    if upto < first:
        return out
    oh, ol = H[:first].max(), L[:first].min()
    was = (False,) * 4
    for m in range(first, min(mm(cfg["break_until"]), upto) + 1):
        a = max(0, m - back)
        now = (c[m] > oh, c[m] > H[a:m].max(), c[m] < ol, c[m] < L[a:m].min())
        ev = [x and not y for x, y in zip(now, was)]
        was = now
        if ev[0] or ev[1]:
            out.append((m, 0))
        if ev[2] or ev[3]:
            out.append((m, 1))
    return out


def gauge_agrees(x: float, side: int, cfg: dict) -> bool:
    g = float(cfg["break_gauge"])
    return bool(np.isfinite(x)) and (x >= g if side == 0 else x <= -g)


def break_signals(ix: np.ndarray, X: np.ndarray, cfg: dict, upto: int = NB - 1) -> List[Tuple[int, int]]:
    return [(m, s) for m, s in break_events(ix, cfg, upto) if gauge_agrees(X[m], s, cfg)]


# ---------------------------------------------------------------- the evening trade
def evening_move(day: Optional[np.ndarray], ur: Optional[float], cfg: dict) -> Optional[float]:
    """Today's move from the open to the reading minute, in usual ranges."""
    m = mm(cfg["evening_read"])
    if day is None or not ur or not np.isfinite(day[m, 3]):
        return None
    return float((day[m, 3] - day[0, 0]) / ur)


def evening_side(moves: Sequence[Optional[float]], cfg: dict) -> Tuple[Optional[int], float]:
    """-> (side or None, mean move). All known moves on one side, and big enough on average."""
    z = [v for v in moves if v is not None]
    if not z:
        return None, 0.0
    av = sum(z) / len(z)
    if not (all(v > 0 for v in z) or all(v < 0 for v in z)) or abs(av) < float(cfg["evening_move"]):
        return None, av
    return (0 if av > 0 else 1), av


def price_now(p: Optional[np.ndarray]) -> Optional[float]:
    """Mean of p over 14:45..15:14 of today."""
    return _mean(p, *NOW_M)


def price_late(p: Optional[np.ndarray]) -> Optional[float]:
    """Mean of p over 14:59..15:29: what a finished session leaves for the days after it."""
    return _mean(p, *USUAL_M)


def _mean(p, a, b):
    if p is None:
        return None
    z = np.asarray(p, float)[a:b]
    z = z[np.isfinite(z)]
    return float(z.mean()) if len(z) else None


def price_usual(before: Sequence[Tuple[int, Optional[float]]], left: int) -> Optional[float]:
    """before = [(sessions left to expiry, price_late)] of the 59 sessions before today, oldest first. The mean of the last
    four with as many sessions left as today; None when there are fewer than two."""
    y = [v for n, v in list(before)[-USUAL_BACK:] if n == left and v is not None][-USUAL_N:]
    return float(np.mean(y)) if len(y) >= USUAL_MIN else None


def price_ok(side: int, now: Optional[float], usual: Optional[float]) -> bool:
    """A call only while the options are priced no higher above the index than usual, a put no lower. No reading = yes."""
    if now is None or usual is None:
        return True
    return now <= usual if side == 0 else now >= usual


# ---------------------------------------------------------------- ── SNX_WEEKEND_20261229 ── the weekend trade, the yesterday rule
def seen_until(day: np.ndarray, m: int) -> np.ndarray:
    """The index day as it is known at the close of minute m: everything later is NaN."""
    x = day.copy()
    x[m + 1:] = np.nan
    return x


def weekend_night(gap_days: Optional[int], cfg: dict) -> bool:
    """Is this the last session before a break? gap_days = calendar days to the next session (Friday to Monday = 3)."""
    return gap_days is not None and int(gap_days) >= int(cfg["weekend_gap_days"])


def hourly_trend(days: Sequence[np.ndarray], cfg: dict) -> int:
    """+1 / -1 / 0: the close of the last finished 60-minute candle against the average (EMA) of those closes. days = the index
    days up to today, oldest first, today cut off after the reading minute (seen_until)."""
    ends = np.arange(1, NB // TREND_CANDLE + 1) * TREND_CANDLE - 1
    x = np.concatenate([d[ends, 3] for d in days]) if len(days) else np.zeros(0)
    x = x[np.isfinite(x)]
    a, e = 2.0 / (int(cfg["weekend_ema"]) + 1), None
    for v in x:
        e = float(v) if e is None else e + a * (float(v) - e)
    return 0 if e is None else int(np.sign(x[-1] - e))


def weekend_side(trend: int, evening: Optional[int]) -> Tuple[Optional[int], Optional[str]]:
    """-> (side, why not). evening = the side the evening rule asks for tonight, its price check included (None = no trade):
    when it is the other one there is no trade at all."""
    if trend == 0:
        return None, "the last hourly candle closed on its average"
    side = 0 if trend > 0 else 1
    return (None, "the evening rule asks for the other side") if evening is not None and evening != side else (side, None)


def yesterday_move(last: float, before: float, ur: Optional[float]) -> Optional[float]:
    """The last session's close against the close before it, in usual day ranges; None = not known."""
    return (float(last) - float(before)) / ur if ur and np.isfinite(last) and np.isfinite(before) else None


def blocked_side(move: Optional[float], cfg: dict) -> Optional[int]:
    """The side no morning or break trade takes today: puts (1) after a session that closed far up, calls (0) after one far down."""
    x = float(cfg["yesterday_max"])
    return None if not x or move is None or abs(move) <= x else 1 if move > 0 else 0


# ---------------------------------------------------------------- the option, its exits, a price that was not traded
def leg_rules(cfg: dict) -> Dict[str, dict]:
    """cap = price limit as a share of the index; stop, target as shares of the buying price (None = none); out = the minute
    it is sold at the latest (the weekend and the evening trade: of the next session)."""
    pc = lambda v: float(v) / 100.0 if v else None
    return {"weekend": {"on": bool(cfg["weekend_on"]), "cap": float(cfg["weekend_cap_pct"]) / 100, "stop": None, "target": None,
                        "out": mm(cfg["weekend_sell"])},
            "evening": {"on": bool(cfg["evening_on"]), "cap": float(cfg["evening_cap_pct"]) / 100, "stop": None, "target": None,
                        "out": mm(cfg["evening_sell"])},
            "morning": {"on": bool(cfg["morning_on"]), "cap": float(cfg["morning_cap_pct"]) / 100,
                        "stop": pc(cfg["morning_stop_pct"]), "target": pc(cfg["morning_target_pct"]), "out": mm(cfg["morning_out"])},
            "break": {"on": bool(cfg["break_on"]), "cap": float(cfg["break_cap_pct"]) / 100, "stop": pc(cfg["break_stop_pct"]),
                      "target": None, "out": mm(cfg["break_out"])}}


def pick_strike(spot: float, side: int, cap: float, quote: Callable[[float], Optional[Tuple[float, float]]], cfg: dict,
                step: int = STEP["S"]) -> Optional[Tuple[float, int]]:
    """From ten strikes in the money outwards: the first that traded min_units in the signal minute and costs no more than
    cap (rupees). quote(strike) -> (price, units) or None. -> (strike, steps out of the money; negative = in) or None."""
    a, sg = nearest(spot, step), (1 if side == 0 else -1)
    n = int(cfg["itm_steps"])
    for k in range(-n, 11):
        K = a + sg * k * step
        q = quote(K)
        if q is not None and q[1] >= float(cfg["min_units"]) and q[0] <= cap:
            return K, k
    return None


Price = Callable[[float, int, int], Optional[float]]    # (strike, side, minute) -> close of a minute it traded in, or None


def forward(strikes: Sequence[float], px: Price, ix: np.ndarray, m: int) -> float:
    """What the options of this expiry are priced on at minute m: strike + call - put, the middle of the three strikes nearest
    the index (up to five minutes back, moved along with the index; the index itself when there is none)."""
    for back in range(6):
        q = m - back
        if q < 0:
            break
        near = sorted(strikes, key=lambda k: (abs(k - ix[q]), k))[:3]
        f = [k + ce - pe for k, ce, pe in ((k, px(k, 0, q), px(k, 1, q)) for k in near) if ce is not None and pe is not None]
        if f:
            return float(np.median(f)) + float(ix[m]) - float(ix[q])
    return float(ix[m])


def worked_price(strikes: Sequence[float], px: Price, ix: np.ndarray, m: int, strike: float, side: int) -> float:
    """The value of a strike that has no candle in minute m (too deep in the money for the stored history)."""
    f = forward(strikes, px, ix, m)
    v = f - strike if side == 0 else strike - f
    if v > 0:
        return float(v)
    near = [(abs(k - strike), k) for k in strikes if px(k, side, m) is not None]
    return max(0.05, 0.5 * px(min(near)[1], side, m)) if near else 0.05
