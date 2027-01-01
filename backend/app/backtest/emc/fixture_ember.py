# backend/app/backtest/emc/fixture_ember.py — ── EMBER_F_20270101 ── tests only: the rules of EMC_V1 "Ember", Edition F, a second time
"""Written from the words of the rules, with its own reading of the stored candles (plain SQL). It shares nothing with the app's code:
the trades of the app's runner have to be the trades of this program. The program it comes from repeated every trade of the study
(31 Dec 2026). The market is the made-up one of Sphinx's tests (fixture_snx.py)."""
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from app.backtest.snx import fixture_snx as FX

NB, NAN = 375, float("nan")
PARTS = ("pause", "trend", "turn", "trap", "morning")
STEP, UND = {"N": 50, "S": 100}, {"N": "NIFTY", "S": "SENSEX"}
OWN_LOT, SLIP, FEE = {"N": 65, "S": 20}, {"N": 0.25, "S": 2.0}, {"N": 0.0003553, "S": 0.000325}
RANGE, HISTORY = 14, 30


def forward(a):
    """Every gap takes the last known value of the day."""
    out = a.copy()
    for m in range(1, NB):
        gap = ~np.isfinite(out[..., m])
        out[..., m][gap] = out[..., m - 1][gap]
    return out


def mean(parts):
    """Mean of the known ones of a list of equal arrays."""
    A = np.stack(parts)
    n = np.isfinite(A).sum(0)
    return np.where(n > 0, np.nansum(A, 0) / np.maximum(n, 1), NAN)


class Market:
    """Everything the made-up stores hold, read once. early = {day: ...}: NIFTY index days that stand a minute early.
    like = another Market these stores are a copy of, but for the options of the days `new`: only those are read."""

    def __init__(self, folder, early, like=None, new=()):
        folder = Path(folder)
        self.con = {k: sqlite3.connect(f"file:{folder / f}?mode=ro", uri=True)
                    for k, f in (("N", "backtest.db"), ("S", "corpus/SENSEX.db"), ("R", "recorder/NIFTY.db"))}
        self.early = {date.fromisoformat(d) for d in early}
        self.days = [d for d in FX.sessions() if d != FX.SHORT]
        self.I = {ix: np.stack([self.index(ix, d) for d in self.days]) for ix in "NS"}          # (day, minute, o h l c)
        self.raw, self.numbers, self.kept = {}, {}, {}
        for ix in "NS":
            got = [self.chain(ix, d) if like is None or d in new else like.raw[ix][i] for i, d in enumerate(self.days)]
            self.raw[ix] = got
            self.numbers[ix] = [None if q is None else self.read(ix, i, *q) if like is None or self.days[i] in new else like.numbers[ix][i] for i, q in enumerate(got)]
        for c in self.con.values():
            c.close()

    def rows(self, file, ix, kinds, expiry, d):
        t0 = FX.t915(d)
        return self.con[file].execute(
            f"SELECT strike, instrument_type='PE', (ts-{t0})/60, open, high, low, close, volume, oi FROM backtest_candles_1m WHERE underlying=? AND expiry=? "
            f"AND ts>=? AND ts<? AND instrument_type IN ({kinds})", (UND[ix], expiry, t0, t0 + NB * 60)).fetchall()

    def index(self, ix, d):
        by = {int(r[2]) + (ix == "N" and d in self.early): r[3:7] for r in self.rows(ix, ix, "'SPOT'", "", d)}
        if ix == "N":
            for r in self.rows("R", ix, "'SPOT'", "", d):
                by.setdefault(int(r[2]), r[3:7])
        A, first = np.full((NB, 4), NAN), min(by)
        A[:first] = by[first][0]
        for m in range(first, NB):
            A[m] = by[m] if m in by else A[m - 1, 3]
        return A

    def chain(self, ix, d):
        """(strikes, candles (strike, call/put, minute, o h l c units open-interest)), within ten strikes of the index, or None."""
        e, i = FX.expiry(ix, d), self.days.index(d)
        by = {}
        for f in (ix, "R") if ix == "N" else (ix,):
            for k, s, m, *v in self.rows(f, ix, "'CE','PE'", e, d):
                if abs(k - STEP[ix] * np.rint(self.I[ix][i, m, 3] / STEP[ix])) <= 10 * STEP[ix]:
                    by.setdefault((k, s, m), v)
        if not by:
            return None
        lo, hi = min(q[0] for q in by), max(q[0] for q in by)
        X = np.full((int((hi - lo) / STEP[ix]) + 1, 2, NB, 6), NAN)
        for (k, s, m), v in by.items():
            X[int((k - lo) / STEP[ix]), s, m] = v
        return lo + STEP[ix] * np.arange(len(X)), X

    def read(self, ix, i, K, X):
        """What the crowd paid, minute by minute: three skews, rupees and open interest of calls and puts, the future's premium."""
        x, step, mi = self.I[ix][i, :, 3], STEP[ix], np.arange(NB)
        at = step * np.rint(x / step)
        away = np.abs(K[:, None] - at) / step
        close, units = X[..., 3], np.nan_to_num(X[..., 4])
        dark = not (units > 0).any()
        traded = np.isfinite(close) & ((units > 0) | dark)
        last, oi = forward(close), forward(np.where(X[..., 5] > 0, X[..., 5], NAN))
        row = ((at - K[0]) / step).astype(int)
        good = (row >= 0) & (row < len(K))
        s = np.where(good, last[np.clip(row, 0, len(K) - 1), 0, mi] + last[np.clip(row, 0, len(K) - 1), 1, mi], NAN)
        out = {"skew": np.full((3, NB), NAN), "money": np.full((2, NB), NAN), "oi": np.full((2, NB), NAN)}

        def paid(side, level, m):
            j = (level - K[0]) / step
            a = int(np.floor(j)) if j == j else -1
            if a < 0 or a + (j > a) >= len(K):
                return NAN
            p, q = last[a, side, m], last[a + (j > a), side, m]
            return np.exp(np.log(p) + (np.log(q) - np.log(p)) * (j - a))
        with np.errstate(all="ignore"):
            for j, d in enumerate((0.5, 1.0, 1.5)):
                out["skew"][j] = [(paid(1, x[m] - d * s[m], m) - paid(0, x[m] + d * s[m], m)) / s[m] for m in range(NB)]
        w = max(1, int(round(x[0] / 100 / step)))
        for side in (0, 1):
            if not dark:
                out["money"][side] = (np.nan_to_num(close[:, side]) * units[:, side]).sum(0)
                z = np.where(away <= w, oi[:, side], NAN)
                out["oi"][side] = np.where(np.isfinite(z).any(0), np.nansum(z, 0), NAN)
        seen, future = set(), x.copy()
        for m in range(NB):
            seen |= {int(k) for k in np.flatnonzero(np.isfinite(close[:, :, m]).any(1))}
            three = sorted(seen, key=lambda k: (abs(K[k] - x[m]), k))[:3]
            for q in range(m, max(-1, m - 6), -1):
                v = [K[k] + close[k, 0, q] - close[k, 1, q] for k in three if traded[k, 0, q] and traded[k, 1, q]]
                if v:
                    future[m] = np.median(v) + x[m] - x[q]
                    break
        out["future"] = future
        return out


def gauges(M, ix):
    """(QUIET, LOUD, the puts' share) of every session, (day, minute) each."""
    if ix not in M.kept:
        M.kept[ix] = _gauges(M, ix)
    return M.kept[ix]


def _gauges(M, ix):
    N, n = M.numbers[ix], len(M.days)
    blank = np.full(NB, NAN)
    get = lambda f: np.stack([f(q) if q is not None else blank for q in N])                     # noqa: E731

    def over(a, k):
        """Sum of the last k minutes of the day."""
        c = np.concatenate([np.zeros((n, 1)), np.cumsum(np.nan_to_num(a), 1)], 1)
        return c[:, 1:] - c[:, np.maximum(np.arange(NB) + 1 - k, 0)]
    S, C = np.zeros((n, NB)), np.zeros((n, NB))
    for j in range(3):
        z = get(lambda q: q["skew"][j])
        for k in (15, 30, 45):
            y = np.where(np.isfinite(z), over(z, k) / np.maximum(over(np.isfinite(z), k), 1), NAN)
            for back in (7, 10, 14):
                for i in range(1, n):
                    A = y[max(0, i - back):i]
                    ok = (np.isfinite(A).sum(0) >= 0.6 * back) & np.isfinite(y[i])
                    if ok.any():
                        S[i, ok] += np.clip((y[i, ok] - np.nanmean(A[:, ok], 0)) / np.maximum(np.nanstd(A[:, ok], 0), 1e-12), -9, 9)
                        C[i, ok] += 1
    quiet = np.where(C > 0, S / np.maximum(C, 1), NAN)

    def size(a, back, centre=False):
        out = np.full((n, NB), NAN)
        for i in range(5, n):
            past = [q for q in a[max(0, i - back):i] if np.isfinite(q).any()]
            if past:
                mid = np.mean([np.nanmean(q) for q in past]) if centre else 0.0
                out[i] = np.clip((a[i] - mid) / np.sqrt(max(np.mean([np.nanmean(q * q) for q in past]) - mid * mid, 1e-12)), -4, 4)
        return out
    calls, puts = get(lambda q: q["money"][0]), get(lambda q: q["money"][1])
    near = get(lambda q: np.log(q["oi"][1] / q["oi"][0]))
    premium = np.stack([(q["future"] - x) / x if q is not None else blank for q, x in zip(N, M.I[ix][:, :, 3])])
    with np.errstate(all="ignore"):
        flow = []
        for k in (20, 30, 45):
            a, b = over(calls, k), over(puts, k)
            flow.append(np.where(np.isfinite(calls) & (a + b > 0), -np.log((a + 1) / (b + 1)), NAN))
        share = np.where(np.isfinite(calls) & (over(calls, 30) + over(puts, 30) > 0), over(puts, 30) / (over(calls, 30) + over(puts, 30)), NAN)
    share[:, :29] = NAN
    loud = mean([mean([size(f, k) for f in flow for k in (14, 20, 30)]), mean([size(forward(near), k) for k in (14, 20, 30)]),
                 mean([-size(premium, k, True) for k in (14, 20, 30)])])
    return quiet, loud, share


def study(M, *, lots=10, lot_n=0, lot_s=0, sensex=True, parts=PARTS, times=None, start=None):
    """The trades, in the order of buying: (day, index, way in, call 0 / put 1, signal minute, strike, buying minute, sale minute, raw prices of both, reason, units, net)."""
    I, days, n = M.I, M.days, len(M.days)
    G = {ix: gauges(M, ix) for ix in "NS"}
    EMA = {}
    for ix in "NS":
        a = b = None
        out = []
        for v in I[ix][:, 4::5, 3].ravel():
            a = v if a is None else a + (v - a) * 2 / 8
            b = v if b is None else b + (v - b) * 2 / 21
            out.append(a - b)
        EMA[ix] = np.array(out).reshape(n, 75)
    ahead = [days[-1] + timedelta(days=k) for k in range(1, 9)]

    def left(ix, d):
        e = date.fromisoformat(FX.expiry(ix, d))
        return sum(d < x <= e for x in days) + sum(d < x <= e and x.weekday() < 5 for x in ahead)
    T = []
    for i, d in enumerate(days):
        if i < RANGE or (start and d < start):
            continue
        to = {ix: left(ix, d) if M.raw[ix][i] is not None else None for ix in "NS"}
        ix = "S" if sensex and to["S"] == 0 and to["N"] != 0 else "N"
        x_lots = lots * (times or {}).get(to[ix], 1)
        if to[ix] is None or not x_lots:
            continue
        lot = {"N": lot_n, "S": lot_s}[ix] or OWN_LOT[ix]
        qty, on = int(x_lots * lot), [p for p in parts if ix == "N" or p in ("pause", "trend", "morning")]
        o, h, l, c = I[ix][i].T
        y, step = I[ix][i - 1], STEP[ix]
        u = np.mean([q[:, 1].max() - q[:, 2].min() for q in I[ix][i - RANGE:i]])
        ph, pl, pc = y[:, 1].max(), y[:, 2].min(), y[-1, 3]
        r1 = 2 * (ph + pl + pc) / 3 - pl
        Q, L, share = (g[i] for g in G[ix])
        q0, up, K, X = np.nan_to_num(Q), EMA[ix][i], *M.raw[ix][i]
        near, tried = to[ix] <= 2, {}

        def asked(m):
            """The ways in whose signal stands at the close of minute m."""
            S = []
            if m >= 40:
                lo, hi = l[m - 40:m].min(), h[m - 40:m].max()
                place = (c[m] - lo) / max(hi - lo, 1e-9)
                S += [("pause", 0)] if Q[m] > 2 and place < 0.6 else []
                S += [("pause", 1)] if Q[m] < -2 and place > 0.4 else []
            if m >= 30 and m % 5 == 4:
                k = m // 5
                for s, g in ((0, 1), (1, -1)):
                    if up[k] * g > 0:
                        j = k
                        while j > 0 and up[j - 1] * g > 0:
                            j -= 1
                        fresh, far = j > 0 and (k - j) * 5 <= 15, (c[m] - pc) * g / u
                        if (far <= 0 or (fresh and far <= 0.3)) and L[m] * g >= 0.3 and Q[m] * g >= 0:
                            S.append(("trend", s))
            if 45 <= m <= 210:
                for s, g in ((0, 1), (1, -1)):
                    if ("turn", s) in tried:
                        continue
                    H_, L_, C_, O_, P_ = (h, l, c, o[0], pc) if s == 0 else (-l, -h, -c, -o[0], -pc)
                    low, wash = L_[:m + 1].min(), False
                    if m >= 75 and C_[m] < O_ and (O_ - low >= 0.6 * u or max(O_, P_) - low >= 0.8 * u):
                        wash = sum(m >= k and C_[m] > H_[m - k:m].max() for k in (60, 75, 90)) >= 2 and H_[m - 75:m].max() - L_[m - 75:m].min() >= 0.25 * u
                    part = [q if s == 0 else 1 - q for q in share[max(0, m - 29):m + 1] if q == q]
                    if (wash or (part and max(part) >= 0.68 and C_[m] > H_[m - 20:m].max())) and q0[m] * g >= -0.4:
                        tried["turn", s] = m
                        S.append(("turn", s))
            sprung = False
            if "A" not in tried and o[0] - pc <= -0.1 * u and c[m] - pc >= 0.125 * u:
                tried["A"] = m
                sprung = 5 <= m <= 135
            if "B" not in tried and m >= 8 and m % 3 == 2 and o[0] - pc >= 0.2 * u:
                high3 = max(q[:, 1].max() for q in I[ix][i - 3:i])
                if any(h[:m + 1].max() >= v + 0.15 * u and c[m] < v for v in (ph, high3, r1)):
                    tried["B"], sprung = m, True
            if "C" not in tried and 14 <= m <= 195 and m % 5 == 4 and h[m - 4:m + 1].max() >= r1 - 0.03 * u and c[m] <= r1 - 0.05 * u:
                tried["C"], sprung = m, True
            if sprung and q0[m] <= 0.8:
                S.append(("trap", 1))
            if m in (4, 9, 14, 19) and to[ix] == 0 and "morning" not in tried and ph - pl <= 1.1 * u and y[-1, 3] - y[-61, 3] <= 0.1 * u and q0[m] <= 0.8:
                tried["morning"] = m
                S.append(("morning", 1))
            return [(p, s) for p, s in S if p in on and (s == 0 or near)]
        dark = not (np.nan_to_num(X[..., 4]) > 0).any()
        fixed = X.copy()                                    # broken candles: a low or a high far from open and close
        a, b = np.fmin(X[..., 0], X[..., 3]), np.fmax(X[..., 0], X[..., 3])
        low, high = (a > 20) & (X[..., 2] < 0.4 * a), (a > 20) & (X[..., 1] > 2.5 * b)
        fixed[..., 2][low], fixed[..., 1][high] = 0.9 * a[low], 1.1 * b[high]

        def real(k, s, m):
            return np.isfinite(X[k, s, m, 3]) and (dark or X[k, s, m, 4] > 0)

        def trade(p, s, m):
            top, best = min(0.009 * c[m], 3000 / (0.3 * lot)), None
            for k, strike in enumerate(K):
                if real(k, s, m) and (dark or X[k, s, m, 4] >= {"N": 650, "S": 200}[ix]) and X[k, s, m, 3] <= top:
                    deep = (strike - step * np.rint(c[m] / step)) * (1 - 2 * s) / step
                    if abs(deep) <= 10 and (best is None or deep < best[0]):
                        best = (deep, k)
            if best is None:
                return None
            k = best[1]
            m_in = next((q for q in range(m + 1, m + 7) if real(k, s, q)), None)
            if m_in is None:
                return None
            buy, g = X[k, s, m_in, 0], 1 - 2 * s
            for q in range(m_in, NB):
                if real(k, s, q):
                    if q > m_in and X[k, s, q, 0] <= 0.7 * buy + 1e-6:
                        return k, m_in, q, buy, X[k, s, q, 0], "SL"
                    if fixed[k, s, q, 2] <= 0.7 * buy + 1e-6:
                        return k, m_in, q, buy, 0.7 * buy, "SL"
                    if p in ("turn", "morning") and fixed[k, s, q, 1] >= 2 * buy - 1e-6:
                        return k, m_in, q, buy, 2 * buy if q == m_in else max(2 * buy, X[k, s, q, 0]), "TP"
                gone, why = (c[q] - c[m]) * g / u, None
                if p == "trap":
                    why = "INDEX_TP" if gone >= 0.4 else "INDEX_SL" if gone <= -0.2 else "TIME" if q - m_in >= 90 else "EOD" if q >= 355 else None
                elif p in ("pause", "trend") and gone <= -0.3:
                    why = "INDEX_SL"
                elif p == "pause" and Q[q] * g < 0.6:
                    why = "READING"
                elif p == "trend" and q >= 4 and up[(q + 1) // 5 - 1] * g < 0:
                    why = "XOVER"
                if why is None and p != "trap" and q >= 345:
                    why = "EOD"
                if why:
                    z = next((r for r in range(q + 1, min(NB, q + (12 if q >= 345 else 7))) if real(k, s, r)), None)
                    if z is not None:
                        return k, m_in, z, buy, X[k, s, z, 0], why
                    worth = (M.numbers[ix][i]["future"][q] - K[k]) * g
                    if worth <= 0:
                        other = [(abs(K[j] - K[k]), j) for j in range(len(K)) if real(j, s, q)]
                        worth = max(0.05, 0.5 * X[min(other)[1], s, q, 3]) if other else 0.05
                    return k, m_in, q + 1, buy, worth, why + "*"
            raise AssertionError("never sold")
        count, lost, free = {}, {}, -1
        for m in range(226):
            now = asked(m)
            if m <= free or sum(lost.values()) >= 2:
                continue
            for p, s in sorted(now, key=lambda z: (PARTS.index(z[0]), z[1])):
                had = sum(v for (q, _), v in count.items() if q == p)
                if (p == "pause" and count.get((p, s))) or (p == "trend" and (had >= 3 or lost.get(p, 0) >= 2)) or (p == "trap" and had >= 2):
                    continue
                t = trade(p, s, m)
                if t is None:
                    continue
                k, m_in, m_out, buy, sale, why = t
                a, b = buy + SLIP[ix], max(sale - SLIP[ix], 0.05)
                fees = FEE[ix] * (a + b) * qty + 1e-6 * (a + b) * qty
                net = (b - a) * qty - (40 + fees) * 1.18 - 0.0015 * b * qty - 0.00003 * a * qty
                T.append((d, ix, p, s, m, float(K[k]), m_in, m_out, float(buy), float(sale), why, qty, float(net)))
                count[p, s] = count.get((p, s), 0) + 1
                lost[p] = lost.get(p, 0) + (net < 0)
                free = m_out
                break
    return T
