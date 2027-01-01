#!/usr/bin/env python3
# backend/app/backtest/snx/test_snx_runner.py — ── SNX_V1_20261228 ── TC-SPH-0030…0059, 0062…0067 (0057 on: ── SNX_WEEKEND_20261229 ──),
# 0405…0409 (── LIVE_FILL_20261229 ── buys and timed sales at the live moment, and the older way), 0410…0414, 0416, 0417 (── THIN_HISTORY_20261229 ──)
#
# SNX_V1 "Sphinx" with option prices, on a made-up market of three indexes and 40 sessions (fixture_snx.py). The same
# trades are worked out a second time by study() below: the study's own program (TD-386, pk1; the weekend trade and the
# yesterday rule of TD-405 written a second time), which reads the same files with plain SQL and shares no code with the app. Then every price, charge and rupee of every trade again from the price
# table, the settings, the kept option chains, the queue, the stored run, the chart, and the lists of the backtest.
# Throw-away folder; no network; no broker.
#
#   python3 backend/app/backtest/snx/test_snx_runner.py
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                                       # noqa: E402

from app.backtest.charges.charges_model import calculate_option_charges, charges_for_long_trade, charges_for_short_trade   # noqa: E402
from app.backtest.snx import backtest_snx_runner as RUN                  # noqa: E402
from app.backtest.snx import fixture_snx as FX                           # noqa: E402
from app.backtest.snx import sphinx_data as SD                           # noqa: E402
from app.backtest.snx import sphinx_sim as SIM                           # noqa: E402
from app.engine.snx_v1 import sphinx_core as core                        # noqa: E402
from app.engine.snx_v1 import sphinx_lines as SL                         # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:700]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


BT = TMP / "bt"
M = FX.market(BT)
DB = M["db"]
# the made-up market has its own early days, its own recorder start and its own wrong BankNifty contract
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
IST = FX.IST


def run(a=0, b=-1, db=DB, **o):
    r = RUN.run_snx_backtest(db_path=db, strategy_id="SNX_V1", underlying="SENSEX", date_from=DAYS[a], date_to=DAYS[b], config_override=o)
    assert not r.get("aborted"), r.get("reason")
    return r


def at(ts):
    z = datetime.fromtimestamp(ts, IST)
    return z.date(), z.hour * 60 + z.minute - 555


KEY = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.tradingsymbol, t.exit_reason, t.net_pnl)     # noqa: E731


# ── the study's program, shortened: rules4.md section by section, plain loops, its own reading of the files ──
def study(folder, cfg_units=200, average=50, pr=0):
    """pr: the price a buy and a timed sale get, 0 the open of the minute (── LIVE_FILL_20261229 ──), 3 its close as in the study."""
    folder, und = Path(folder), {"S": "SENSEX", "N": "NIFTY", "B": "BANKNIFTY"}
    con = {k: sqlite3.connect(folder / f) for k, f in (("S", "corpus/SENSEX.db"), ("N", "backtest.db"), ("B", "corpus/BANKNIFTY.db"), ("R", "recorder/NIFTY.db"))}
    step = {"S": 100, "N": 50, "B": 100}

    def rows(c, name, typ, exp, d):
        t0 = FX.t915(d)
        return [(k, ty, (ts - t0) // 60, o, h, l, cl, v, oi) for k, ty, ts, o, h, l, cl, v, oi in con[c].execute(
            "SELECT strike, instrument_type, ts, open, high, low, close, volume, oi FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<? "
            f"AND instrument_type IN ({typ}) ORDER BY ts", (und[name], exp, t0 - 60, t0 + 375 * 60))]

    def index(ix, d):
        by = {r[2]: r[3:7] for r in rows(ix, ix, "'SPOT'", "", d)}
        if ix == "N" and d in (FX.EARLY, FX.EARLY_PRINT):
            by = {m + 1: r for m, r in by.items()}                       # stamped a minute early
        elif ix == "N":
            by = {**{r[2]: r[3:7] for r in rows("R", "N", "'SPOT'", "", d)}, **by}
        A, last = np.full((375, 4), np.nan), None
        first = min(m for m in by if m >= 0)
        for m in range(375):
            if m in by:
                A[m] = by[m]
            else:
                A[m] = by[first][0] if m < first else last
            last = A[m, 3]
        return A
    days = [d for d in FX.sessions() if d != FX.SHORT]
    IX = {ix: {d: index(ix, d) for d in days} for ix in "SNB"}
    pos = {d: i for i, d in enumerate(days)}

    def ur(ix, d):
        w = days[max(0, pos[d] - 14):pos[d]]
        return float(np.mean([IX[ix][x][:, 1].max() - IX[ix][x][:, 2].min() for x in w])) if len(w) == 14 else None

    def chain(ix, d, full=False):
        exp = FX.expiry(ix, d)
        if ix == "B" and exp == FX.BAD_MONTHLY:
            return None
        R = [r for r in rows(ix, ix, "'CE','PE'", exp, d) if r[2] >= 0]
        if ix == "N" and d >= FX.REC_FROM:
            have = {r[:3] for r in R}
            R += [r for r in rows("R", "N", "'CE','PE'", exp, d) if r[2] >= 0 and r[:3] not in have]
        if not R:
            return None
        K = sorted({r[0] for r in R})
        X = np.full((len(K), 2, 375, 6), np.nan)
        for k, ty, m, *v in R:
            X[K.index(k), 0 if ty == "CE" else 1, m] = v
        return np.array(K), X

    def carry(A):
        out, last = A.copy(), np.full(A.shape[:-1], np.nan)
        for m in range(A.shape[-1]):
            last = np.where(np.isfinite(A[..., m]), A[..., m], last)
            out[..., m] = last
        return out

    def raw(ix, d):
        q, u = chain(ix, d), ur(ix, d)
        if q is None or u is None:
            return None
        K, X = q
        i_, st = IX[ix][d][:, 3], step[ix]
        OI, LP, at_ = carry(np.where(X[..., 5] > 0, X[..., 5], np.nan)), carry(X[..., 3]), {float(k): i for i, k in enumerate(K)}
        val, w = np.nan_to_num(X[..., 3] * np.nan_to_num(X[..., 4])), max(1, round(0.01 * i_[0] / st))
        C, b, A, P, p = (np.full(375, np.nan) for _ in range(5))
        for m in range(375):
            a = st * round(i_[m] / st)
            z = np.abs(K - a) <= w * st + 1e-6
            oc, op = OI[z, 0, m], OI[z, 1, m]
            if m >= 5 and np.isfinite(oc).any() and np.isfinite(op).any():
                C[m] = (np.nansum(op - OI[z, 1, 5]) - np.nansum(oc - OI[z, 0, 5])) / (np.nansum(oc) + np.nansum(op))
            i = at_.get(float(a))
            if i is not None:
                f = a + LP[i, 0, m] - LP[i, 1, m] - i_[m]
                b[m], p[m] = f / u, f / i_[m]
            z = np.abs(K - a) <= 10 * st + 1e-6
            A[m], P[m] = val[z, 0, m].sum(), val[z, 1, m].sum()
        b0 = np.nan_to_num(b)
        g = np.array([b0[max(0, m - 2):m + 1].sum() / 3 - b0[:m + 1].sum() / (m + 1) for m in range(375)])
        h = np.full(375, np.nan)
        for m in range(375):
            x, y = A[max(0, m - 29):m + 1].sum(), P[max(0, m - 29):m + 1].sum()
            if x + y > 0:
                h[m] = (x - y) / (x + y)
        return C, g, h, p
    GR = {ix: {d: v for d in days for v in [raw(ix, d)] if v is not None} for ix in "SNB"}

    def norm(R, d):
        out = np.full((3, 375), np.nan)
        prev = [R[x] for x in days[max(0, pos[d] - 20):pos[d]] if x in R]
        if d not in R or not prev:
            return out
        for j in range(3):
            Z = np.array([q[j] for q in prev])
            for m in range(375):
                z = Z[np.isfinite(Z[:, m]), m]
                if len(z) >= 8 and np.abs(z).mean() > 0 and (j < 2 or z.std() > 0):
                    out[j, m] = (R[d][j][m] - z.mean()) / z.std() if j == 2 else R[d][j][m] / np.abs(z).mean()
        return out

    def mean3(a):
        n = np.isfinite(a).sum(0)
        return np.where(n > 0, np.nansum(a, 0) / np.maximum(n, 1), np.nan)

    def gauge(d):
        Q, clip = np.array([norm(GR[ix], d) for ix in "SNB"]), lambda v: np.clip(v, -2.5, 2.5)
        c, g, h = clip(mean3(Q[:, 0])), mean3(clip(Q[:, 1])), clip(mean3(Q[:, 2]))
        return np.where(np.isfinite(c), c - np.nan_to_num(g) - np.nan_to_num(h), np.nan)
    UP, DN = {d: set() for d in days}, {d: set() for d in days}

    def pivots(d):
        y = IX["S"][days[pos[d] - 1]]
        h, l, c = y[:, 1].max(), y[:, 2].min(), y[374, 3]
        p = (h + l + c) / 3
        return c, 2 * p - l, 2 * p - h
    for n in (3, 4, 5, 6):
        key = [(d, (j + 1) * n - 1) for d in days for j in range(375 // n)]
        x = [IX["S"][d][m, 3] for d, m in key]
        ag = al = 0.0
        for i, (d, m) in enumerate(key):
            if 1 <= i <= 14:
                ag, al = ag + max(x[i] - x[i - 1], 0) / 14, al + max(x[i - 1] - x[i], 0) / 14
            elif i > 14:
                ag, al = (ag * 13 + max(x[i] - x[i - 1], 0)) / 14, (al * 13 + max(x[i - 1] - x[i], 0)) / 14
            if i < 19 or pos[d] == 0:
                continue
            rsi, w = 100 - 100 / (1 + ag / al), np.array(x[i - 19:i + 1])
            _, r1, s1 = pivots(d)
            if x[i] > w.mean() + 2 * w.std() and x[i] > r1 and rsi > 70:
                UP[d].add(m)
            if x[i] < w.mean() - 2 * w.std() and x[i] < s1 and rsi < 30:
                DN[d].add(m)

    def real(o, i, s, m):
        return np.isfinite(o["X"][i, s, m, 3]) and o["X"][i, s, m, 4] > 0

    def options(d):
        q = chain("S", d)
        if q is None:
            return None
        K, X = q
        a, b = np.fmin(X[..., 0], X[..., 3]), np.fmax(X[..., 0], X[..., 3])
        lo, hi = (a > 20) & (X[..., 2] < 0.4 * a), (a > 20) & (X[..., 1] > 2.5 * b)
        X[..., 2][lo], X[..., 1][hi] = 0.9 * a[lo], 1.1 * b[hi]
        return {"d": d, "K": K, "X": X, "at": {float(k): i for i, k in enumerate(K)}}

    def worked(o, m, k, s, at_=3):
        ix, f = IX["S"][o["d"]][:, at_], None
        for q in range(m, max(-1, m - 6), -1):
            three = sorted(range(len(o["K"])), key=lambda i: (abs(o["K"][i] - ix[q]), o["K"][i]))[:3]
            v = [o["K"][i] + o["X"][i, 0, q, at_] - o["X"][i, 1, q, at_] for i in three if real(o, i, 0, q) and real(o, i, 1, q)]
            if v:
                f = float(np.median(v)) + ix[m] - ix[q]
                break
        f = ix[m] if f is None else f
        v = f - k if s == 0 else k - f
        if v > 0:
            return v
        n = [(abs(o["K"][i] - k), i) for i in range(len(o["K"])) if real(o, i, s, m)]
        return max(.05, .5 * o["X"][min(n)[1], s, m, at_]) if n else .05
    LEG = {"weekend": (.006, None, None, 5), "evening": (.005, None, None, 1), "morning": (.00875, .12, 1.0, 346), "break": (.00875, .25, None, 356)}
    night = ("weekend", "evening")

    def trend(d):
        """The six hourly candles of every session up to 15:14 of d against their 50-candle average."""
        avg, x = None, None
        for q in days[:pos[d] + 1]:
            for m in (59, 119, 179, 239, 299, 359):
                x = IX["S"][q][m, 3]
                avg = x if avg is None else avg + (x - avg) * 2 / (average + 1)
        return 0 if x > avg else 1 if x < avg else None

    def trade(leg, o, m, s, nxt):
        cap, sl, tg, out = LEG[leg]
        ix = IX["S"][o["d"]][:, 3]
        a, i = 100 * round(ix[m] / 100), None
        for n in range(-10, 11):
            j = o["at"].get(float(a + (1 if s == 0 else -1) * n * 100))
            if j is not None and real(o, j, s, m) and o["X"][j, s, m, 4] >= cfg_units and o["X"][j, s, m, 3] <= cap * ix[m]:
                i = j
                break
        if i is None:
            return None
        fm = next((q for q in range(m + 1, min(375, m + 6)) if real(o, i, s, q)), None)
        if fm is None:
            return None
        k, buy, why, sale, sm = float(o["K"][i]), float(o["X"][i, s, fm, pr]), None, None, None
        o2 = o if leg not in night else nxt
        if leg not in night:
            stop, tgt = buy * (1 - sl), buy * (1 + tg) if tg else None
            for q in range(fm if pr == 0 else fm + 1, out):
                if real(o, i, s, q):
                    op, h, l = o["X"][i, s, q, :3]
                    if op <= stop + 1e-6:
                        why, sm, sale = "SL", q, op
                    elif l <= stop + 1e-6:
                        why, sm, sale = "SL", q, stop
                    elif tgt is not None and h >= tgt - 1e-6:
                        why, sm, sale = "TP", q, max(tgt, op)
                elif tgt is not None and (ix[q] - k if s == 0 else k - ix[q]) / 100 > 9.5 and worked(o, q, k, s) >= tgt:
                    why, sm, sale = "TP", q, tgt
                if why:
                    break
        elif nxt is None:
            return None
        if sale is None:
            j, why = o2["at"].get(k), "NEXT_MORNING" if leg in night else "TIME"
            sm = next((q for q in range(out, min(375, out + 16)) if j is not None and real(o2, j, s, q)), None)
            sale, sm = (float(o2["X"][j, s, sm, pr]), sm) if sm is not None else (worked(o2, out, k, s, pr), out)
        slip = 2 / 80000 * ix[m]
        b, z, U = buy + slip, max(.05, sale - slip), 250      # ── SNX_LOT25_20270101 ── ten lots of 25
        ex, se = .000325 * (b + z) * U, .000001 * (b + z) * U
        net = U * (z - b) - (40 + .0015 * z * U + ex + se + .00003 * b * U + .18 * (40 + ex + se))
        return (leg, str(o["d"]), m, s, k, buy, float(sale), str(o2["d"]), sm, net, fm, why)

    def left(d):
        e = date.fromisoformat(FX.expiry("S", d))
        ahead = [days[-1] + timedelta(days=n) for n in range(1, 8)]      # after the last stored session: the weekdays (no holiday there)
        return sum(1 for x in days if d < x <= e) + sum(1 for x in ahead if d < x <= e and x.weekday() < 5)
    T, free, late = [], ("", -1), {d: float(np.nanmean(v[3][344:375])) for d, v in GR["S"].items()}
    for a, d in enumerate(days):
        o, nd = options(d), days[a + 1] if a + 1 < len(days) else None
        if o is None or d not in GR["S"]:
            continue
        S, u = [], ur("S", d)
        mv = [(IX[ix][d][359, 3] - IX[ix][d][0, 0]) / ur(ix, d) for ix in "SNB"]
        if (min(mv) > 0 or max(mv) < 0) and abs(sum(mv) / 3) >= .25 and nd and FX.expiry("S", nd) == FX.expiry("S", d):
            y = [late[x] for x in days[max(0, a - 59):a] if x in late and left(x) == left(d)][-4:]
            now, s = float(np.nanmean(GR["S"][d][3][330:360])), 0 if sum(mv) > 0 else 1
            if len(y) < 2 or (now <= np.mean(y) if s == 0 else now >= np.mean(y)):
                S.append((359, 0, s, "evening"))
        if nd and (nd - d).days >= 2:                                    # before a break: the weekend trade, or nothing
            s, other = trend(d), {z[2] for z in S}
            S = [(359, 0, s, "weekend")] if s is not None and not (other and s not in other) and FX.expiry("S", nd) == FX.expiry("S", d) else []
        far = (IX["S"][days[a - 1]][374, 3] - IX["S"][days[a - 2]][374, 3]) / u if a >= 2 and u else 0
        no = 1 if far > 1.2 else 0 if far < -1.2 else None               # the side that is not bought on the day after such a session
        c, r1, s1 = pivots(d)
        for s, Z, ok in ((0, UP[d], r1 - c <= .45 * u), (1, DN[d], c - s1 <= .45 * u)):
            S += [(m, 1, s, "morning") for m in Z if ok and m <= 165 and not any(m - 30 <= q <= m - 1 for q in Z)]
        X, I_, was = gauge(d), IX["S"][d], (False,) * 4
        for m in range(20, 256):
            w = I_[max(0, m - 40):m]
            now = (I_[m, 3] > I_[:20, 1].max(), I_[m, 3] > w[:, 1].max(), I_[m, 3] < I_[:20, 2].min(), I_[m, 3] < w[:, 2].min())
            e = [p and not q for p, q in zip(now, was)]
            was = now
            S += [(m, 2, 0, "break")] if (e[0] or e[1]) and X[m] >= 1.25 else []
            S += [(m, 2, 1, "break")] if (e[2] or e[3]) and X[m] <= -1.25 else []
        S, lost = [z for z in S if z[3] in night or z[2] != no], {}
        nxt = options(nd) if nd else None
        for m, _, s, leg in sorted(S):
            if (str(d), m) <= free or (leg not in night and lost.get(leg, 0) >= 2):
                continue
            t = trade(leg, o, m, s, nxt)
            if t is None:
                continue
            T.append(t)
            free = (t[7], t[8])
            lost[leg] = lost.get(leg, 0) + (t[9] < 0)
    for c in con.values():
        c.close()
    return T


print("── the study's program and the app's, trade by trade ──")
base = run()
T, dg = base["trades"], base["summary"]["diag_snx"]
C = {n: sqlite3.connect(f"file:{BT / f}?mode=ro", uri=True) for n, f in (("S", "corpus/SENSEX.db"), ("N", "backtest.db"))}
SPOT, OPENS = {}, {}                                                     # the Sensex closes and opens, by plain SQL
for ts, c, o_ in C["S"].execute("SELECT ts, close, open FROM backtest_candles_1m WHERE instrument_type='SPOT' ORDER BY ts"):
    SPOT[at(ts)], OPENS[at(ts)] = c, o_


def spot(d, m):
    while (d, m) not in SPOT:
        m -= 1
    return SPOT[(d, m)]


def begins(d, m):
    """The index at the start of a minute (a minute that never came: the last close)."""
    return OPENS.get((d, m)) or spot(d, m)


def sig_minute(t):
    s = t.condition.split("signal ")[1][:5]
    return int(s[:2]) * 60 + int(s[3:]) - 555


def apart(ST, T, spot=spot):
    """The trades that are not the same in the study's program and in the app."""
    mine, diff = {}, []
    for t in T:
        (d, bm), (d2, sm) = at(t.entry_ts), at(t.exit_ts)
        m = sig_minute(t)
        mine[(str(d), m, t.leg)] = (t, 0.0025 / 100 * spot(d, m), str(d2), sm, bm)
    for leg, d, m, s, k, buy, sale, d2, sm, net, bm, why in ST:
        x = mine.pop((d, m, leg), None)
        if x is None:
            diff.append(("only the study", leg, d, m))
            continue
        t, slip, e2, esm, ebm = x
        if not (t.instrument_type == ("CE", "PE")[s] and t.strike == k and abs(t.entry_price - buy - slip) < .011 and (abs(t.exit_price - sale + slip) < .011 or t.exit_price == .05)
                and (e2, esm, ebm) == (d2, sm, bm) and t.exit_reason == why and abs(t.net_pnl - net) < .03):
            diff.append((leg, d, m, (t.tradingsymbol, t.entry_price, t.exit_price, e2, esm, t.exit_reason, t.net_pnl), (s, k, buy, sale, d2, sm, why, net)))
    return diff + [("only the app", *k) for k in mine]


ST = study(BT)
diff = apart(ST, T)
legs = {x: [t for t in T if t.leg == x] for x in core.LEGS}
check("TC-SPH-0030", f"the {len(ST)} trades of the study's program on this market are the app's, one by one: signal minute, side, strike, buy and sale minute, both prices, why, net",
      len(T) == len(ST) >= 30 and not diff and all(len(v) >= 4 for x, v in legs.items() if x != "weekend") and {t.exit_reason for t in T} == {"SL", "TP", "TIME", "NEXT_MORNING"}
      and {t.instrument_type for t in T} == {"CE", "PE"}, (len(T), len(ST), diff[:3]))


print("── every trade again from the price table ──")


def bar(sym, ts):
    return C["S"].execute("SELECT open, high, low, close, volume FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?", (sym, ts)).fetchone()


def fees(first, last, q, rate=.000325):
    """The charges of a bought Sensex option, in and out."""
    t = (first + last) * q
    return round((40 + rate * t + .000001 * t) * 1.18 + .0015 * last * q + .00003 * first * q, 2)


def again_(T, pr):
  """Every trade of a run from the price table. pr: 0 bought and sold on time at the open of the minute, 3 at its close. -> (wrong ones, worked out)"""
  bad, worked_out, level = [], 0, begins if pr == 0 else spot
  for t in T:
      (d, bm), (d2, sm), m = at(t.entry_ts), at(t.exit_ts), sig_minute(t)
      slip = 0.0025 / 100 * spot(d, m)
      b = bar(t.tradingsymbol, t.entry_ts)
      x = bar(t.tradingsymbol, t.exit_ts)
      stop = {"morning": .88, "break": .75}.get(t.leg)
      ok = b[4] > 0 and abs(t.entry_price - b[pr] - slip) < .011 and 1 <= bm - m <= 5 and (t.sl is None) == (t.leg in core.NIGHTS) and (t.tp is None) == (t.leg != "morning")
      ok = ok and (t.sl is None or abs(t.sl - b[pr] * stop) < .011) and (t.tp is None or abs(t.tp - b[pr] * 2) < .011)
      if t.exit_reason == "SL":
          ok = ok and abs(t.exit_price + slip - (x[0] if x[0] < b[pr] * stop else b[pr] * stop)) < .011 and x[4] > 0
      elif t.exit_reason == "TP" and not t.ambiguous_fill:
          ok = ok and abs(t.exit_price + slip - max(b[pr] * 2, x[0])) < .011 and x[1] >= b[pr] * 2 - .01
      elif t.ambiguous_fill:
          worked_out += 1
          ok = ok and (x is None or x[4] == 0) and t.ambiguous
      else:
          ok = ok and abs(t.exit_price + slip - x[pr]) < .011
      gross = (t.exit_price - t.entry_price) * 250
      out_ = level(d2, sm) if t.exit_reason in ("TIME", "NEXT_MORNING") else spot(d2, sm)
      pts = (out_ - level(d, bm)) * (1 if t.instrument_type == "CE" else -1)
      ok = (ok and t.direction == "BUY" and t.qty == 250 and abs(t.pnl - gross) < 2.6 and abs(t.charges - fees(t.entry_price, t.exit_price, 250)) < .021
            and abs(t.net_pnl - (t.pnl - t.charges)) < .02 and abs(t.points - pts) < .021 and abs(t.entry_spot - level(d, bm)) < .011 and t.hold_min == (t.exit_ts - t.entry_ts) // 60
            and t.tradingsymbol.endswith(t.instrument_type) and t.expiry == FX.expiry("S", d))
      if not ok:
          bad.append((t.leg, t.tradingsymbol, str(d), bm, sm, t.exit_reason, t.entry_price, t.exit_price, b, x))
  return bad, worked_out


bad, worked_out = again_(T, 0)
check("TC-SPH-0031", f"each buy is the open of the first minute the option traded after its signal, each sale the stop, the target or the open of its minute, less 0.0025 % of the index each way; charges at 0.0325 % and the net again ({worked_out} sales worked out, marked so)",
      not bad and worked_out == dg["exit_estimates"] == base["summary"]["ambiguous_fills"] > 0, bad[:3])


# ── LIVE_FILL_20261229 ──
late_ = run(fill_moment="close")
ST_, T_ = study(BT, pr=3), late_["trades"]
bad_, n_ = again_(T_, 3)
check("TC-SPH-0405", f"the older way (the close of the same minutes): the {len(ST_)} trades of the study's own program one by one, and every price, charge and rupee again from the price table",
      len(T_) == len(ST_) >= 30 and not apart(ST_, T_) and not bad_ and n_ == late_["summary"]["ambiguous_fills"] and [KEY(t) for t in T_] != [KEY(t) for t in T], (len(T_), len(ST_), apart(ST_, T_)[:2], bad_[:2]))
in_buy = [t for t in T if t.entry_ts == t.exit_ts]
tight_ = run(morning_stop_pct=1, break_stop_pct=1)
in_buy += [t for t in tight_["trades"] if t.entry_ts == t.exit_ts]
waited = [t for t in T if at(t.entry_ts)[1] - sig_minute(t) > 1]
check("TC-SPH-0406", f"with the live moment a stop touched in the buying minute sells in that minute, at the stop ({len(in_buy)} times with stops of 1% as well), never with the older way; {len(waited)} options that did not trade in the next minute are bought in the first one they did",
      in_buy and all(t.exit_reason == "SL" and abs(t.exit_price + 0.0025 / 100 * spot(at(t.entry_ts)[0], sig_minute(t)) - t.sl) < .011 for t in in_buy) and not [t for t in T_ if t.entry_ts == t.exit_ts] and waited,
      [(t.entry_price, t.sl, t.exit_price, t.exit_reason) for t in in_buy][:3])
old_form = {k: v for k, v in RUN.DEFAULTS.items() if k != "fill_moment"}
older = {k: v for k, v in old_form.items() if not k.startswith("weekend_") and k != "yesterday_max"}
read_as = [RUN.merge_cfg(o)[0]["fill_moment"] for o in (old_form, {**old_form, "lots": 3}, older, {**older, "fill_moment": "open"}, None, {}, {"lots": 3}, {"fill_moment": " Close "})]
rep = run(**old_form)
check("TC-SPH-0407", "a stored run or form from before the setting repeats with its own fill, the minute's close (also one from before the weekend trade, still without that trade); no settings or only a few have the live moment; another word is refused",
      read_as == ["close"] * 3 + ["open"] * 4 + ["close"] and [vars(t) for t in rep["trades"]] == [vars(t) for t in T_] and RUN.merge_cfg(older)[0]["weekend_on"] is False
      and RUN.merge_cfg({**older, "fill_moment": "open"})[0]["weekend_on"] is False and "fill_moment must be open" in RUN.merge_cfg({"fill_moment": "best"})[1], read_as)


# one option by hand; its minute 40 has no candle, and what comes after a minute's open is wild
class Opt:
    strikes = [49900.0, 50000.0, 50100.0]
    symbol = "X"

    def __init__(self, cells, wild=False):
        self.a, self.wild = SD.Option([(m, *v) for m, v in cells.items()], "X"), wild

    def option(self, k, s):
        return self.a

    def open_px(self, k, s, m):
        return None if k == 48000.0 else max(0.0, (50000.0 - k) * (1 if s == 0 else -1)) + 100.0

    def px(self, k, s, m):
        return 9999.0 if self.wild and s == 0 else self.open_px(k, s, m)


ix_ = np.full((375, 4), 50000.0)
wild_ix = ix_.copy()
wild_ix[:, 1:] = 60000.0
cells = {m: (100.0, 102.0, 99.0, 101.0, 500) for m in range(8, 35)}
rules_ = {"stop": .12, "target": 1.0, "out": 40}
wk_ = lambda c, moment="open", opt2=None, r=rules_: SIM.walk(Opt(c), opt2, ix_, wild_ix if opt2 else None, 10, 0, 48000.0, r, moment)      # noqa: E731
both_hit = wk_({**cells, 11: (100.0, 210.0, 80.0, 150.0, 500)})
tp_hit = wk_({**cells, 11: (100.0, 210.0, 95.0, 150.0, 500)})
check("TC-SPH-0408", "in the buying minute: stop and target both touched counts as the stop, the target alone sells at the target",
      (both_hit["why"], both_hit["m_out"], both_hit["raw_out"]) == ("stop", 11, 88.0) and (tp_hit["why"], tp_hit["m_out"], tp_hit["raw_out"]) == ("target", 11, 200.0), (both_hit, tp_hit))
night = {"stop": None, "target": None, "out": 1}
n1 = wk_(cells, opt2=Opt({3: (300.0, 310.0, 290.0, 305.0, 500)}, wild=True), r=night)
n2 = wk_(cells, opt2=Opt({30: (300.0, 310.0, 290.0, 305.0, 500)}, wild=True), r=night)
n3 = wk_(cells, "close", opt2=Opt({3: (300.0, 310.0, 290.0, 305.0, 500)}), r=night)
check("TC-SPH-0409", "a night trade is sold at the open of the first minute it trades in the next session; one that does not trade is priced from the opens of its minute alone (its closes and the index after it are wild here)",
      (n1["raw_out"], n1["m_out"], n1["how"]) == (300.0, 3, "late") and (n2["raw_out"], n2["m_out"], n2["how"]) == (2000.0, 1, "modelled") and n3["raw_out"] == 305.0, (n1, n2, n3))


def first_ok(t):
    d, m = at(t.entry_ts)[0], sig_minute(t)
    s = spot(d, m)
    q = {int(k): (c, v) for k, c, v in C["S"].execute("SELECT strike, close, volume FROM backtest_candles_1m WHERE instrument_type=? AND expiry=? AND ts=?", (t.instrument_type, t.expiry, FX.t915(d) + m * 60))}
    cap = s * {"evening": .005, "weekend": .006}.get(t.leg, .00875)
    for n in range(-10, 11):
        k = int(100 * round(s / 100)) + (1 if t.instrument_type == "CE" else -1) * n * 100
        if k in q and q[k][1] >= 200 and q[k][0] <= cap:
            return k
    return None


wrong = [(t.tradingsymbol, first_ok(t)) for t in T if first_ok(t) != int(t.strike)]
span = sorted((t.entry_ts, t.exit_ts) for t in T)
check("TC-SPH-0032", "the option of every trade is the first from ten strikes in the money outwards that traded 200 units in the signal minute and costs at most 0.6 % (weekend), 0.5 % (evening) or 0.875 % of the index; never two trades at once",
      not wrong and all(b0 > a1 for (_, a1), (b0, _) in zip(span, span[1:])), wrong[:3])
when = {x: [] for x in core.LEGS}
for t in T:
    (d, bm), (d2, sm), m = at(t.entry_ts), at(t.exit_ts), sig_minute(t)
    nd = DAYS[DAYS.index(d) + 1] if d != DAYS[-1] else None
    when[t.leg].append({"evening": m == 359 and d2 == nd and 1 <= sm <= 16 and FX.expiry("S", d2) == t.expiry and (d2 - d).days == 1,
                        "weekend": m == 359 and d2 == nd and 5 <= sm <= 20 and FX.expiry("S", d2) == t.expiry and (d2 - d).days >= 2,
                        "morning": m <= 165 and d2 == d and sm <= 361 and (t.exit_reason != "TIME" or sm >= 346),
                        "break": 20 <= m <= 255 and d2 == d and sm <= 371 and (t.exit_reason != "TIME" or sm >= 356)}[t.leg])
losing = all(sum(1 for q in T if q.leg == t.leg and at(q.entry_ts)[0] == at(t.entry_ts)[0] and q.entry_ts < t.entry_ts and q.net_pnl < 0) < 2 for t in legs["morning"] + legs["break"])
check("TC-SPH-0033", "evening: read 15:14, sold 09:16 next session, never on the contract's last day; weekend: the same minute before a break of two days or more, sold 09:20; morning until 12:00, out 15:01; break 09:35 to 13:30, out 15:11; none after two losing ones of its kind that day",
      all(all(v) for v in when.values()) and losing, when)


print("── the stored candles and their repairs ──")
src = SD.open_stores(DB)
ses = src.load(FX.FIRST, FX.LAST)
n0 = src.index_day("N", FX.EARLY)
raw0 = C["N"].execute("SELECT open, high, low, close FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts=?", (FX.t915(FX.EARLY),)).fetchone()
check("TC-SPH-0034", "a session needs 200 index candles (the short Saturday is left out, the full one is in); a NIFTY day stamped a minute early is moved, also when the 15:30 print stands at 15:29; a missing index minute carries the last close",
      ses == DAYS and FX.SATURDAY in ses and FX.SHORT not in ses and src.moved == 2 and list(n0[1]) == list(raw0) and (n0[0] == raw0[0]).all()
      and dg["days_moved"] == 2 and dg["days_total"] == len(DAYS) and (src.index_day("S", date(2024, 8, 12))[50] == src.index_day("S", date(2024, 8, 12))[49, 3]).all())
K1, c1, v1, o1 = src.chain("N", date(2024, 8, 14), src.expiry("N", date(2024, 8, 14)))
only = src.chain_of("N", date(2024, 8, 20))
check("TC-SPH-0035", "NIFTY's gaps come from the recorder: single minutes, a week the download does not have, the index of the last days; the BankNifty contract that is not the monthly one is left out",
      np.isfinite(c1).mean() > .5 and np.isfinite(c1[:, :, 3::7]).any() and only[0] == FX.REC_ONLY_EXPIRY and only[1].startswith("0+") and src.index_day("N", FX.LAST) is not None
      and src.chain_of("B", date(2024, 7, 30)) == "not the monthly contract" and isinstance(src.chain_of("B", date(2024, 8, 1)), tuple) and dg["days_no_banknifty_chain"] == sum(d <= date(2024, 7, 31) for d in DAYS))
src.close()

fixed = TMP / "fixed"
shutil.copytree(BT, fixed)
(fixed / SL.FILE_NAME).unlink()
q = sqlite3.connect(fixed / "backtest.db")
for d in (FX.EARLY, FX.EARLY_PRINT):                                     # what TD-389 will do: every candle to its own minute
    q.execute("UPDATE bt_c1m SET ts=ts+86400*900 WHERE grp_id=(SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT') AND ts>=? AND ts<?", (FX.t915(d), FX.t915(d) + 375 * 60))
    q.execute("UPDATE bt_c1m SET ts=ts-86400*900+60 WHERE grp_id=(SELECT grp_id FROM bt_groups WHERE instrument_type='SPOT') AND ts>?", (FX.t915(FX.LAST) + 86400 * 100,))
q.commit(), q.close()
again = run(db=str(fixed / "backtest.db"))
check("TC-SPH-0036", "once the store has these days at their own minute nothing is moved a second time: the same trades",
      again["summary"]["diag_snx"]["days_moved"] == 0 and [KEY(t) for t in again["trades"]] == [KEY(t) for t in T], again["summary"]["diag_snx"]["days_moved"])
small = TMP / "small"
FX.market(small, recorder_plain=False)
sm_ = run(db=str(small / "backtest.db"))
shutil.rmtree(small), shutil.rmtree(fixed)
check("TC-SPH-0037", "the recorder's file in the smaller format gives the same trades", [KEY(t) for t in sm_["trades"]] == [KEY(t) for t in T])


print("── the kept option chains ──")
store = SL.LinesStore(BT / SL.FILE_NAME)
have = {ix: store.days(ix) for ix in "SNB"}
two = run()
check("TC-SPH-0038", "the first run reads every chain once and keeps it beside the stores; the second reads none and gives the same trades",
      dg["chains_read_now"] == sum(len(v) for v in have.values()) > 60 and two["summary"]["diag_snx"]["chains_read_now"] == 0 and [KEY(t) for t in two["trades"]] == [KEY(t) for t in T]
      and have["S"][0] == DAYS[14] and have["S"][-1] == DAYS[-1])
part = run(a=30)
cutoff = FX.t915(DAYS[31])
check("TC-SPH-0039", "a run that starts later reads the sessions before its start and trades as the whole run does from then on",
      [KEY(t) for t in part["trades"] if t.entry_ts >= cutoff] == [KEY(t) for t in T if t.entry_ts >= cutoff] and all(t.entry_ts >= FX.t915(DAYS[30]) for t in part["trades"]) and part["trades"])

fresh = SL.LinesStore(TMP / "hist" / "sphinx_lines.db")
seen = []
h1 = SL.ensure_history(fresh, DB, DAYS[-2], sessions=10, progress=lambda a, b: seen.append((a, b)))
h2 = SL.ensure_history(fresh, DB, DAYS[-2].isoformat(), sessions=10)
same = all(np.array_equal(fresh.get(ix, d)[k], store.get(ix, d)[k], equal_nan=True) for ix in "SNB" for d in fresh.days(ix) for k in "cghp")
check("TC-SPH-0040", "the live engine's history: the last 10 sessions of all three indexes up to a day, the same lines as the backtest's; asked again it finds everything there",
      h1["built"] == 30 and h1["why"] is None and h1["last"] == DAYS[-2].isoformat() and seen[-1] == (10, 10) and fresh.days("S") == DAYS[-11:-1] and h2["built"] == 0 and h2["kept"] == 30 and same, (h1, h2))
d7 = DAYS[-5]
wc = sqlite3.connect(BT / "corpus" / "SENSEX.db")
one_row = wc.execute("SELECT rowid, contract_id, grp_id, ts, o, h, l, c, volume, oi FROM bt_c1m WHERE grp_id=(SELECT grp_id FROM bt_groups WHERE instrument_type='CE' AND expiry=?) AND ts>=? ORDER BY ts LIMIT 1", (FX.expiry("S", d7), FX.t915(d7))).fetchone()
wc.execute("DELETE FROM bt_c1m WHERE rowid=?", (one_row[0],))
wc.commit()
h3 = SL.ensure_history(fresh, DB, DAYS[-2], sessions=10)
wc.execute("INSERT INTO bt_c1m (rowid, contract_id, grp_id, ts, o, h, l, c, volume, oi) VALUES (?,?,?,?,?,?,?,?,?,?)", one_row)
wc.commit(), wc.close()
fresh.put("N", DAYS[-4], store.get("N", DAYS[-4]), expiry="x", src="live")
fresh.drop("B", DAYS[-4])
fresh.put("B", DAYS[-4], {k: np.zeros(375) for k in "cghp"}, expiry="x", src="live")
h4 = SL.ensure_history(fresh, DB, DAYS[-2], sessions=10)
check("TC-SPH-0041", "a day whose stored candles changed is read again, and only that one; what the app had only seen live is replaced from the store",
      h3["built"] == 1 and h3["kept"] == 29 and h4["built"] == 2 and fresh.get("B", DAYS[-4])["src"] == "history" and fresh.get("N", DAYS[-4])["src"] == "history", (h3, h4))
broken = TMP / "broken"
(broken / "corpus").mkdir(parents=True)
(broken / "corpus" / "SENSEX.db").write_bytes(b"no database" * 900)
nothing = SL.ensure_history(fresh, str(TMP / "nowhere" / "backtest.db"), DAYS[-1])
odd = SL.ensure_history(fresh, str(broken / "backtest.db"), DAYS[-1])
stop_ = SL.ensure_history(fresh, DB, DAYS[-1], cancelled=lambda: True)
early_ = SL.ensure_history(fresh, DB, date(2020, 1, 1))
check("TC-SPH-0042", "it never raises: no stores on this machine, a damaged one, a day before all of them or a stop are said in words",
      nothing["built"] == odd["built"] == 0 and "no Sensex" in nothing["why"] and odd["why"] and stop_["why"] == "stopped" and "no session" in early_["why"], (nothing, odd, stop_, early_))
half = TMP / "half"
(half / "corpus").mkdir(parents=True), (half / "recorder").mkdir()
for f in ("backtest.db", "corpus/SENSEX.db", "corpus/BANKNIFTY.db", "recorder/NIFTY.db"):
    shutil.copy(BT / f, half / f)
wc = sqlite3.connect(half / "corpus" / "SENSEX.db")
wc.execute("DELETE FROM bt_c1m WHERE ts>=?", (FX.t915(DAYS[-1]) + 226 * 60,))        # a download at 13:00 of the last day
wc.commit(), wc.close()
hs = SL.LinesStore(half / SL.FILE_NAME)
odd_day = {k: np.full(375, 9.0) for k in "cghp"}                         # what the app might have seen: nothing like the candles
for ix, d in (("S", DAYS[-1]), ("B", DAYS[16]), ("B", DAYS[17]), ("B", DAYS[18])):
    hs.put(ix, d, odd_day, expiry="x", src="live")                      # (BankNifty has no monthly contract on those three days)
h5 = SL.ensure_history(hs, str(half / "backtest.db"), DAYS[-1], sessions=1)
pr = run(db=str(half / "backtest.db"))
eve = FX.t915(DAYS[-2]) + 359 * 60
check("TC-SPH-0056", "a stored day that stops at 13:00 is not read and takes no live day's place; days only the running app saw play no part in a backtest",
      h5["missing"]["S"] == [DAYS[-1].isoformat()] and hs.get("S", DAYS[-1])["src"] == "live" and hs.get("B", DAYS[17])["src"] == "live" and pr["summary"]["diag_snx"]["days_no_options"] == 15
      and [KEY(t) for t in pr["trades"]] == [KEY(t) for t in T if t.entry_ts < eve], (h5, pr["summary"]["diag_snx"], len(pr["trades"]), len([t for t in T if t.entry_ts < eve])))
hs.close(), shutil.rmtree(half)

# ── THIN_HISTORY_20261229 ── (TD-422, DEF-409) a store that holds too little of the option chain
few = TMP / "few"
shutil.copytree(BT, few)
fdb, few_day, late_day, no_oi = str(few / "backtest.db"), DAYS[-3], DAYS[-4], DAYS[-2]      # NIFTY options of these days are only in the recorder
sc = SD.open_stores(DB)
sc.load(DAYS[0], DAYS[-1])
atm = 50 * round(float(sc.index_day("N", few_day)[0, 3]) / 50)
wc = sqlite3.connect(few / "recorder" / "NIFTY.db")
OF = "instrument_type IN ('CE','PE') AND ts>=? AND ts<?"
on_day = lambda d, a=0, b=375: (FX.t915(d) + a * 60, FX.t915(d) + b * 60)      # noqa: E731
wc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF} AND strike NOT IN (?,?,?,?)", (*on_day(few_day), atm - 50, atm, atm + 50, atm + 100))      # 8 contracts, as the server had them
wc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF}", on_day(late_day, 0, 120))                      # the recorder was started at 11:15
wc.execute(f"UPDATE backtest_candles_1m SET oi=0, volume=0 WHERE {OF}", on_day(no_oi))                   # as the recorder wrote them in September 2026
left_ = wc.execute(f"SELECT COUNT(*) FROM backtest_candles_1m WHERE {OF}", on_day(few_day)).fetchone()[0]
wc.commit(), wc.close()
wc = sqlite3.connect(few / "corpus" / "BANKNIFTY.db")
wc.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND (rowid % 5)=0 AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type<>'SPOT')", on_day(few_day))
wc.commit(), wc.close()
(few / SL.FILE_NAME).unlink()
fs = SL.LinesStore(few / SL.FILE_NAME)
seen_live = {k: np.full(375, 0.25) for k in "cghp"}
kept_as = lambda ix, d: (fs.get(ix, d) or {}).get("src")                                             # noqa: E731
is_live = lambda: kept_as("N", few_day) == "live" and all(np.array_equal(fs.get("N", few_day)[k], seen_live[k]) for k in "cghp")      # noqa: E731
fs.put("N", few_day, seen_live, expiry="x", src="live")
f1 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)
f2 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)
check("TC-SPH-0410", "a day the store holds only 8 option contracts of never takes the place of the lines the running app kept, today or on the next start; it is named as a day with too few strikes",
      2000 < left_ < 3000 and is_live() and f1.get("thin", {}).get("N") == f2["thin"]["N"] == [late_day.isoformat(), few_day.isoformat()] == f1["missing"]["N"] and f1["thin"]["S"] == f1["thin"]["B"] == []
      and f1["built"] == 28 and f2["kept"] == 28 and f1["why"] is None, (left_, kept_as("N", few_day), f1, f2))
old_sig = lambda rules: f"{rules}|{FX.expiry('N', few_day)}|0+{left_}|00000000|1.0000"               # noqa: E731
gone = []
for rules in (1, SL.RULES):
    fs.drop("N", few_day)
    fs.put("N", few_day, {k: np.zeros(375) for k in "cghp"}, expiry="x", src="history", sig=old_sig(rules))
    SL.ensure_history(fs, fdb, DAYS[-1], sessions=5)
    gone.append(kept_as("N", few_day))
back = fs.put("N", few_day, seen_live, expiry="x", src="live")
SL.ensure_history(fs, fdb, DAYS[-1], sessions=5)
check("TC-SPH-0411", "such a day that an older version had kept as history is taken out, so the good lines can be put back, and they stay",
      gone == [None, None] and back and is_live() and SL.RULES > 1, (gone, back, SL.RULES))
check("TC-SPH-0412", "a day whose recorder began at 11:15 is not read; a whole chain without open interest and volume is, and so is a BankNifty day with a fifth of its candles missing",
      kept_as("N", late_day) is None and kept_as("N", no_oi) == "history" and not np.isfinite(fs.get("N", no_oi)["c"]).any() and np.isfinite(fs.get("N", no_oi)["g"]).all()
      and kept_as("B", few_day) == "history", (kept_as("N", late_day), kept_as("N", no_oi), kept_as("B", few_day)))


def held_by_hand(K, close, ixc, step):
    """The share of the strikes the rules read that has had a price, minute by minute with plain loops."""
    out = []
    for each in (max(1, round(0.01 * ixc[0] / step)), 10):
        n = 0
        for i, k in enumerate(K):
            for s in (0, 1):
                m0 = next((m for m in range(375) if close[i, s, m] == close[i, s, m]), 375)
                n += sum(abs(k - step * round(ixc[m] / step)) <= each * step + 1e-6 for m in range(m0, 375))
        out.append(n / (2 * (2 * each + 1) * 375))
    return min(out)


sf = SD.open_stores(fdb)
sf.load(DAYS[0], DAYS[-1])
shares = []
for src_, d_ in ((sc, few_day), (sf, few_day), (sf, late_day)):
    K_, cl_, _, _ = src_.chain("N", d_, FX.expiry("N", d_))
    ic_ = src_.index_day("N", d_)[:, 3]
    shares.append((SL.held_share(K_, cl_, ic_, 50) if hasattr(SL, "held_share") else -1, held_by_hand(K_, cl_, ic_, 50)))
K_, cl_, _, _ = sc.chain("N", few_day, FX.expiry("N", few_day))
ic_, near_ = sc.index_day("N", few_day)[:, 3], np.abs(K_ - atm) > 100
hole = SL.held_share(K_[near_], cl_[near_], ic_, 50) if hasattr(SL, "held_share") else 1
sc.close(), sf.close()
check("TC-SPH-0413", "the share of the chain that is held, worked out a second time by hand: whole day over 99 %, 8 contracts under 20 %, from 11:15 on about two thirds; a hole around the index counts although most of the ten strikes each side are there; the limit is 75 %",
      all(abs(a - b) < 1e-9 for a, b in shares) and shares[0][0] > .99 and shares[1][0] < .2 and .6 < shares[2][0] < .72 and hole < .75 and getattr(SL, "ENOUGH", 0) == .75, (shares, hole))
# candles that stop, or have a hole of hours: every strike has had a price, so only the minutes show it
hole_day, stop_day = DAYS[-6], DAYS[-7]
for d_, a_, b_ in ((hole_day, 60, 100), (stop_day, 45, 375), (DAYS[-8], 60, 90)):        # 40 minutes, from 10:00 on, half an hour
    for f_ in ("backtest.db", "recorder/NIFTY.db"):
        wc = sqlite3.connect(few / f_)
        if wc.execute("SELECT 1 FROM sqlite_master WHERE name='bt_c1m' AND type='table'").fetchone():
            wc.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type<>'SPOT')", on_day(d_, a_, b_))
        else:
            wc.execute(f"DELETE FROM backtest_candles_1m WHERE {OF}", on_day(d_, a_, b_))
        wc.commit(), wc.close()
for d_ in (hole_day, stop_day, DAYS[-8]):
    fs.drop("N", d_), fs.put("N", d_, seen_live, expiry="x", src="live")
s2 = SD.open_stores(fdb)
s2.load(DAYS[0], DAYS[-1])
mins = []
for d_ in (hole_day, stop_day, DAYS[-8]):
    K_, cl_, _, _ = s2.chain("N", d_, FX.expiry("N", d_))
    ic_ = s2.index_day("N", d_)[:, 3]
    by_hand = sum(sum(cl_[i, s, m] == cl_[i, s, m] for i, k in enumerate(K_) for s in (0, 1) if abs(k - 50 * round(ic_[m] / 50)) <= 500) >= 10.5 for m in range(375))
    mins.append((SL.filled_minutes(K_, cl_, ic_, 50) if hasattr(SL, "filled_minutes") else -1, by_hand, SL.held_share(K_, cl_, ic_, 50) if hasattr(SL, "held_share") else -1))
s2.close()
f3 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=10)
check("TC-SPH-0416", "a day whose option candles stop at 10:00, or have a hole of 40 minutes, takes no live day's place although every strike has had a price; a gap of half an hour is no reason to leave a day out",
      [kept_as("N", d_) for d_ in (hole_day, stop_day, DAYS[-8])] == ["live", "live", "history"] and {hole_day.isoformat(), stop_day.isoformat()} <= set(f3.get("thin", {}).get("N", []))
      and [m[0] for m in mins] == [m[1] for m in mins] == [335, 45, 345] and all(m[2] > .95 for m in mins), (f3, mins))
with_oi, without = dict(seen_live), {**seen_live, "c": np.full(375, np.nan)}
got_ = []
for x in (with_oi, without):
    fs.drop("N", no_oi), fs.put("N", no_oi, x, expiry="x", src="live")
    f4 = SL.ensure_history(fs, fdb, DAYS[-1], sessions=3)
    got_.append((kept_as("N", no_oi), no_oi.isoformat() in f4.get("thin", {}).get("N", [])))
check("TC-SPH-0417", "a stored day without open interest does not take the place of a live day that has it; one that has none either is replaced",
      got_ == [("live", True), ("history", False)], got_)
fs.close()
fr = run(db=fdb)
before_ = FX.t915(stop_day)
check("TC-SPH-0414", "a backtest leaves the thin days of that index out, says how many, and trades every day before them as with the whole store",
      fr["summary"]["diag_snx"].get("days_no_nifty_chain", 0) == dg.get("days_no_nifty_chain", 0) + 4 and [KEY(t) for t in fr["trades"] if t.exit_ts < before_] == [KEY(t) for t in T if t.exit_ts < before_], fr["summary"]["diag_snx"])
shutil.rmtree(few)
fresh.close(), store.close()


print("── settings ──")
only_leg = {x: run(**{f"{y}_on": y == x for y in core.LEGS}) for x in core.LEGS}
free_ = run(evening_price_check=False)
check("TC-SPH-0043", "each trade can be switched off by itself; without the price check there are more evening trades",
      all({t.leg for t in r["trades"]} == {x} for x, r in only_leg.items()) and len([t for t in free_["trades"] if t.leg == "evening"]) > len(legs["evening"])
      and dg.get("skip: evening: the options were already priced for it", 0) > 0)
tight = run(morning_stop_pct=0, morning_target_pct=0, break_stop_pct=0)
none = run(min_units=10 ** 7)
lots = run(lots=3, lot_size=50, slippage_pct=0)
check("TC-SPH-0044", "no stop and no target: morning and break trades run to their time; nobody trades ten million units a minute: no trades and the run says why; lots and lot size are taken as given, slippage can be 0",
      {t.exit_reason for t in tight["trades"]} == {"TIME", "NEXT_MORNING"} and all(t.sl is None and t.tp is None for t in tight["trades"]) and none["trades"] == []
      and none["summary"]["diag_snx"].get("skip: no option under the price limit that traded enough", 0) > 0 and {t.qty for t in lots["trades"]} == {150}
      and all(abs(t.entry_price - bar(t.tradingsymbol, t.entry_ts)[0]) < .006 for t in lots["trades"]))

# ── SNX_LOT25_20270101 ── (TD-437) a run stored before 1 Jan 2027 holds lot_size 0
was = run(**{**core.FLAT_DEFAULTS, "slippage_pct": 0.0025, "fill_moment": "open"})["trades"]
same = lambda t: (t.leg, t.entry_ts, t.exit_ts, t.tradingsymbol, t.exit_reason, t.entry_price, t.exit_price)     # noqa: E731
check("TC-SPH-0461", "a run stored before 1 January 2027 repeats with its 20 units a lot; today's 25 change the units alone: the same trades at the same prices, 200 and 250 units, the result and the charges worked out for them",
      [same(t) for t in was] == [same(t) for t in T] and {t.qty for t in was} == {200} and {t.qty for t in T} == {250}
      and all(abs(t.pnl - (t.exit_price - t.entry_price) * 200) < 2.1 and abs(t.charges - fees(t.entry_price, t.exit_price, 200)) < .021 for t in was),
      (len(was), len(T), {t.qty for t in was}, {t.qty for t in T}))

# ── SNX_WEEKEND_20261229 ── the weekend trade and the yesterday rule, setting by setting
# on a second made-up market, whose Sensex contracts end on Tuesdays: only then can an option be held over a weekend
FX.SENSEX_WEEKDAY, FX.SHIFT = 1, 1
M2 = FX.market(TMP / "bt2", seed=5)
DB2, SD.NIFTY_EARLY_DAYS = M2["db"], M2["early"]
con2 = sqlite3.connect(f"file:{TMP / 'bt2' / 'corpus/SENSEX.db'}?mode=ro", uri=True)
SPOT2 = {at(ts): c for ts, c in con2.execute("SELECT ts, close FROM backtest_candles_1m WHERE instrument_type='SPOT'")}
con2.close()
spot2 = lambda d, m: next(SPOT2[(d, q)] for q in range(m, -1, -1) if (d, q) in SPOT2)      # noqa: E731
base2, ST2 = run(db=DB2), study(TMP / "bt2")
T2 = base2["trades"]
diff2 = apart(ST2, T2, spot2)
slow2 = run(db=DB2, weekend_ema=300)                                     # a longer average follows the days less: two nights the evening rule asks for the other side
diff3, dg2 = apart(study(TMP / "bt2", average=300), slow2["trades"], spot2), slow2["summary"]["diag_snx"]
before = run(db=DB2, weekend_on=False)
gaps = {d: (n - d).days for d, n in zip(DAYS, DAYS[1:])}
night_of = lambda r, leg: {at(t.entry_ts)[0]: t for t in r["trades"] if t.leg == leg}      # noqa: E731
wk, ev, ev0 = night_of(base2, "weekend"), night_of(base2, "evening"), night_of(before, "evening")
check("TC-SPH-0057", f"the {len(ST2)} trades of the study's program on a market with Tuesday contracts are the app's, {len(wk)} weekend trades among them, calls and puts",
      len(T2) == len(ST2) >= 20 and not diff2 and not diff3 and len(wk) >= 3 and {t.instrument_type for t in wk.values()} == {"CE", "PE"} and all(t.sl is None and t.tp is None and t.exit_reason == "NEXT_MORNING" for t in wk.values())
      and all(at(t.exit_ts) >= (DAYS[DAYS.index(d) + 1], 5) for d, t in wk.items()), (len(T2), len(ST2), diff2[:3], diff3[:3], sorted(wk)))
check("TC-SPH-0063", "before a break of two days or more only the weekend trade is taken; switched off, the evening trade is taken on those nights as on any other",
      wk and all(gaps[d] >= 2 for d in wk) and all(gaps[d] == 1 for d in ev) and any(gaps[d] >= 2 for d in ev0) and not night_of(before, "weekend"), (sorted(wk), sorted(ev0)))
wk3, off3 = night_of(slow2, "weekend"), night_of(run(db=DB2, weekend_ema=300, evening_on=False), "weekend")
veto = [d for d in ev0 if gaps[d] >= 2 and d not in wk3]
both = [d for d in ev0 if d in wk]
check("TC-SPH-0058", "no weekend trade when the evening rule asks for the other side, also while the evening trade is switched off; when both ask for the same side it is taken",
      len(veto) == dg2.get("skip: weekend: the evening rule asks for the other side", 0) >= 1 and both and all(ev0[d].instrument_type == wk[d].instrument_type for d in both)
      and set(off3) >= set(wk3) and not set(off3) & set(veto), (veto, both, dg2))
later, dear, wide = run(db=DB2, weekend_sell="10:00"), run(db=DB2, weekend_cap_pct=0.1), run(db=DB2, weekend_gap_days=9)
check("TC-SPH-0059", "its sale minute, its price limit and what counts as a break are settings of their own",
      all(45 <= at(t.exit_ts)[1] <= 60 for t in later["trades"] if t.leg == "weekend") and len(night_of(later, "weekend")) > 0
      and all(t.entry_price <= .001 * t.entry_spot * 1.6 for t in dear["trades"] if t.leg == "weekend") and not night_of(wide, "weekend") and set(night_of(wide, "evening")) == set(ev0))
FX.SENSEX_WEEKDAY, FX.SHIFT, SD.NIFTY_EARLY_DAYS = 4, 0, M["early"]
shutil.rmtree(TMP / "bt2")
free2 = run(yesterday_max=0)
barred, moved = [], {}
for a_, b_, c_ in zip(DAYS, DAYS[1:], DAYS[2:]):
    n_ = DAYS.index(c_)
    if n_ >= 14:
        hl = []
        for q_ in DAYS[n_ - 14:n_]:
            z_ = C["S"].execute("SELECT MAX(high), MIN(low) FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?", (FX.t915(q_), FX.t915(q_) + 375 * 60)).fetchone()
            hl.append(z_[0] - z_[1])
        moved[c_] = (spot(b_, 374) - spot(a_, 374)) / (sum(hl) / 14)
is_bad = lambda t: t.leg in ("morning", "break") and (moved[at(t.entry_ts)[0]] > 1.2 and t.instrument_type == "PE" or moved[at(t.entry_ts)[0]] < -1.2 and t.instrument_type == "CE")      # noqa: E731
barred = [t for t in free2["trades"] if is_bad(t)]
check("TC-SPH-0066", "the day after a session that closed more than 1.2 usual ranges up no put is bought, after one down no call; the weekend and the evening trade are not asked; 0 = off",
      barred and not [t for t in T if is_bad(t)] and sum(v for k, v in dg.items() if "against yesterday's move" in k) > 0
      and not [k for k in free2["summary"]["diag_snx"] if "yesterday" in k], (len(barred), [(str(k), round(v, 2)) for k, v in moved.items() if abs(v) > 1.2]))
A_ = [np.full((375, 4), 100.0) for _ in range(3)]
A_[2][359, 3], A_[2][360:, 3] = 101.0, 1.0
flat_ = core.hourly_trend(A_[:2], core.FLAT_DEFAULTS)
check("TC-SPH-0067", "the weekend trade reads the six whole hourly candles up to 15:15: 15:14's close counts, nothing after it does; no candle, or a close on the average, is no side",
      core.hourly_trend(A_, core.FLAT_DEFAULTS) == 1 and core.hourly_trend(A_[:2] + [core.seen_until(A_[2], 359)], core.FLAT_DEFAULTS) == 1 and core.hourly_trend(A_[:2] + [core.seen_until(A_[2], 358)], core.FLAT_DEFAULTS) == 0
      and flat_ == 0 and core.hourly_trend([], core.FLAT_DEFAULTS) == 0 and np.isfinite(A_[2][374, 3]) and core.weekend_side(0, None)[0] is None and core.weekend_side(-1, None) == (1, None) and core.weekend_side(1, 1)[0] is None)
check("TC-SPH-0062", "exactly 1.2 usual ranges is not too far; an unknown day before bars nothing", core.blocked_side(1.2, core.FLAT_DEFAULTS) is None and core.blocked_side(1.21, core.FLAT_DEFAULTS) == 1
      and core.blocked_side(-1.21, core.FLAT_DEFAULTS) == 0 and core.blocked_side(None, core.FLAT_DEFAULTS) is None and core.blocked_side(5.0, {**core.FLAT_DEFAULTS, "yesterday_max": 0}) is None
      and core.yesterday_move(1.0, float("nan"), 5.0) is None and core.yesterday_move(1.0, 2.0, None) is None and core.yesterday_move(106.0, 100.0, 5.0) == 1.2)
new_ = {"weekend_on", "weekend_cap_pct", "weekend_sell", "weekend_ema", "weekend_gap_days", "yesterday_max"}
old_ = {k: v for k, v in RUN.DEFAULTS.items() if k not in new_}
o1, o2 = RUN.merge_cfg({**old_, "morning_target_pct": 75, "morning_until": "13:30"}), RUN.merge_cfg({**old_, "weekend_on": True})
check("TC-SPH-0064", "a whole form of before these rules runs as it was meant: no weekend trade, no yesterday rule; a form that names one of the new fields, or only a few fields, has the defaults of today",
      not o1[1] and (o1[0]["weekend_on"], o1[0]["yesterday_max"], o1[0]["morning_target_pct"], o1[0]["morning_until"]) == (False, 0.0, 75.0, "13:30") and (o2[0]["weekend_on"], o2[0]["yesterday_max"]) == (True, 1.2)
      and all(RUN.merge_cfg(o)[0][k] == RUN.DEFAULTS[k] for o in (None, {}, {"evening_on": False}, {"lots": 1}) for k in new_), (o1, o2[0]["weekend_on"]))
class Cut:                                                    # the store ends on day i
    expiry = staticmethod(lambda ix, d: date(2030, 1, 1))
r_ = SIM.weekend_reading(Cut, DAYS[:3], 2, A_, 0, core.FLAT_DEFAULTS)
check("TC-SPH-0065", "the last stored session: whether a break follows is not known, so neither night trade is taken and the run says why", (r_["side"], r_["night"], r_["why"]) == (None, True, "weekend and evening: no session stored after this day"), r_)
lot, day25 = RUN.lot_of(RUN.merge_cfg({"lot_size": 0})[0]), RUN.lot_of(RUN.merge_cfg(None)[0])
check("TC-SPH-0045", "a lot is 25 units on every day unless the form says otherwise; with 0 it is what each contract had: 20 units, 25 from the expiry of 7 Jan 2027 on",
      (lot("2026-12-31"), lot("2027-01-07"), lot("2027-06-24"), RUN.lot_of(RUN.merge_cfg({"lot_size": 10})[0])("2027-01-07"), day25("2024-08-23"), day25("2027-01-07")) == (20, 25, 25, 10, 25, 25))
wrong_set = {
    "all off": ({"weekend_on": "no", "evening_on": False, "morning_on": "off", "break_on": 0}, "Turn on at least one of the weekend trade, the evening trade, the morning breakout and the range break"),
    "lots": ({"lots": 0}, "Lots must be 1 or more"), "deep": ({"itm_steps": 11}, "At most 10 strikes in the money"),
    "read": ({"evening_read": "14:30"}, "Weekend and evening trade: the reading time must be from 14:45 to 15:20"),
    "weekend sale": ({"weekend_sell": "15:10"}, "Weekend trade: the sale of the next session must be at 15:00 at the latest"),
    "weekend price": ({"weekend_cap_pct": 0}, "Weekend trade: the price limit must be above 0"), "average": ({"weekend_ema": 1}, "Weekend trade: the average needs 2 candles or more"),
    "gap": ({"weekend_gap_days": 1}, "Weekend trade: a break is 2 days or more"),
    "until": ({"morning_until": "14:56"}, "Morning breakout: the last signal must be more than 5 minutes before the sale (15:01)"),
    "break": ({"break_until": "15:06"}, "Range break: the last signal must be more than 5 minutes before the sale (15:11)"),
    "stop": ({"break_stop_pct": 100}, "Range break: the stop must be under 100% (0 = no stop)"),
    "time": ({"break_from": "9.35"}, "break_from must be a time from 09:15 to 15:29 like 09:45 (got '9.35')"),
    "number": ({"evening_cap_pct": "much"}, "evening_cap_pct must be a number (got 'much')"),
    "negative": ({"min_units": -1}, "min_units cannot be negative"), "rsi": ({"rsi_low": 75}, "Morning breakout: the RSI marks must be from 0 to 100, the low one under the high one"),
}
said = {k: RUN.merge_cfg(o)[1] for k, (o, _) in wrong_set.items()}
check("TC-SPH-0046", "settings that cannot work are refused in words; the defaults pass and are the study's",
      all(said[k] == w for k, (_, w) in wrong_set.items()) and RUN.merge_cfg(None) == ({**core.FLAT_DEFAULTS, "lot_size": 25, "slippage_pct": 0.0025, "fill_moment": "open"}, "")
      and RUN.merge_cfg({"evening_on": "off", "lots": "7"})[0]["lots"] == 7, {k: v for k, v in said.items() if v != wrong_set[k][1]})


print("── dates, stores, stopping ──")


def words(db=DB, a=FX.FIRST, b=FX.LAST):
    r = RUN.run_snx_backtest(db_path=db, strategy_id="SNX_V1", underlying="NIFTY", date_from=a, date_to=b)
    return r.get("reason") if r.get("aborted") and r["trades"] == [] else None


bare = TMP / "bare"
(bare / "corpus").mkdir(parents=True)
shutil.copy(BT / "corpus" / "SENSEX.db", bare / "corpus" / "SENSEX.db")
w = [words(db=str(TMP / "nowhere" / "backtest.db")), words(db=str(bare / "backtest.db")), words(a=FX.LAST, b=FX.FIRST), words(a=date(2022, 1, 1), b=date(2023, 7, 31)), words(a=date(2024, 9, 1), b=date(2024, 9, 9))]
early_start = RUN.run_snx_backtest(db_path=DB, strategy_id="SNX_V1", underlying="SENSEX", date_from="2021-10-01", date_to=FX.LAST.isoformat())
check("TC-SPH-0047", "nothing stored, NIFTY and BankNifty missing, dates back to front, dates before 1 Aug 2023 or after the last session: each said in words; a start before 1 Aug 2023 begins there",
      "No Sensex and no NIFTY and no BankNifty history" in w[0] and "No NIFTY and no BankNifty history" in w[1] and "Backfill" in w[1] and "before the start" in w[2] and "1 Aug 2023" in w[3]
      and "2024-08-23" in w[4] and [KEY(t) for t in early_start["trades"]] == [KEY(t) for t in T] and early_start["summary"]["diag_snx"]["started"] == "2023-08-01", w)
n, seen = [0], []


def stop_soon():
    n[0] += 1
    return n[0] > 30


cut = RUN.run_snx_backtest(db_path=DB, strategy_id="SNX_V1", underlying="SENSEX", date_from=DAYS[0], date_to=DAYS[-1], cancel_cb=stop_soon)
RUN.run_snx_backtest(db_path=DB, strategy_id="SNX_V1", underlying="SENSEX", date_from=DAYS[20], date_to=DAYS[-1], progress_cb=seen.append)
check("TC-SPH-0048", "a cancelled run stops with what it has; the progress counts the days of the range, the sessions read before the start as day 0",
      0 < len(cut["trades"]) < len(T) and seen[0]["day"] == 0 and seen[-1] == {"day": len(DAYS) - 20, "total_days": len(DAYS) - 20, "date": DAYS[-1].isoformat(), "trades": seen[-1]["trades"]}, (len(cut["trades"]), seen[-1]))
s = base["summary"]
nets = [t.net_pnl for t in sorted(T, key=lambda t: (t.exit_ts, t.entry_ts))]
eq = peak = dd = 0.0
for x in nets:
    eq += x
    peak = max(peak, eq)
    dd = max(dd, peak - eq)
check("TC-SPH-0049", "the summary adds up: trades, wins, net, charges, the deepest fall, and the counters of the four trades",
      s["total_trades"] == len(T) and abs(s["net_pnl"] - sum(nets)) < .05 and abs(s["max_drawdown"] - dd) < .05 and s["wins"] == sum(x > 0 for x in nets) and abs(s["total_charges"] - sum(t.charges for t in T)) < .05
      and sum(dg.get(f"trades_{x}", 0) for x in core.LEGS) == len(T) and abs(sum(dg.get(f"net_{x}", 0) for x in core.LEGS) - s["net_pnl"]) < .1, (s, dg))
left = RUN.left_of([date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)])
check("TC-SPH-0050", "sessions left until the expiry: the stored sessions, after the last of them the exchange's calendar (25 Dec 2026 is a holiday)",
      (left(date(2026, 12, 22), "2026-12-24"), left(date(2026, 12, 24), "2026-12-24"), left(date(2026, 12, 24), "2026-12-31"), left(date(2026, 12, 23), "2026-12-31")) == (2, 0, 4, 5))
def_ = dict(entry_price=512.35, exit_price=640.1, qty=200)
nse = charges_for_long_trade(**def_)
bse = charges_for_long_trade(**def_, exchange="BSE")
turn = (512.35 + 640.1) * 200
check("TC-SPH-0051", "charges at BSE's rate differ from NSE's by the exchange part and its GST alone; everybody who does not ask gets NSE as before",
      nse == charges_for_long_trade(**def_, exchange="NSE") == calculate_option_charges(**def_) and nse.exchange_charges == round(.0003553 * turn, 2) and bse.exchange_charges == round(.000325 * turn, 2)
      and bse.total_charges == fees(512.35, 640.1, 200) and nse.total_charges == fees(512.35, 640.1, 200, .0003553) and bse.stt == nse.stt and bse.stamp_duty == nse.stamp_duty
      and charges_for_short_trade(**def_).exchange_charges == nse.exchange_charges, (nse, bse))


print("── the rest of the backtest ──")
from app.backtest import queue_worker as Q                               # noqa: E402
from app.backtest.repo import backtest_repo as R                         # noqa: E402
tok = Q.DB_OVERRIDE.set(DB)
try:
    qr = Q._dispatch_run_impl(strategy_id="SNX_V1", underlying="NIFTY", df=DAYS[0], dt=DAYS[-1], config={}, progress_cb=None, cancel_cb=None)
finally:
    Q.DB_OVERRIDE.reset(tok)
key_same = [KEY(t) for t in qr["trades"]] == [KEY(t) for t in T]
qr["meta"] = {"strategy_id": "SNX_V1", "underlying": "SENSEX", "date_from": str(DAYS[0]), "date_to": str(DAYS[-1])}
rid = R.persist_run(qr)
back = R.get_run(rid)
tr = back["trades"]
check("TC-SPH-0052", "the queue gives the same trades (whatever underlying the page sends), and a stored run comes back with every trade",
      key_same and "SNX_V1" in Q._NO_PACK and not Q.recorded_wanted("SNX_V1", "NIFTY", DAYS[-1], {}) and len(tr) == len(T) and sorted(t["condition"] for t in tr) == sorted(t.condition for t in T)
      and abs(sum(t["net_pnl"] for t in tr) - s["net_pnl"]) < .1, (key_same, len(tr)))

from app.backtest.replay import replay_core as RC                        # noqa: E402
home_bt = Path(RC.runs_db_path()).parent
(home_bt / "corpus").mkdir(exist_ok=True)
shutil.copy(BT / "corpus" / "SENSEX.db", home_bt / "corpus" / "SENSEX.db")
drawn = []
for t in tr:
    ch = RC.build_replay(rid, int(t["id"]))
    ok = (ch.get("ok") and ch["spot"]["label"] == "SENSEX spot" and len(ch["spot"]["bars"]) >= 300 and ch["legs_bars"].get(t["tradingsymbol"])
          and ch["config_brief"].startswith("Sphinx · " + t["condition"].split(" · ")[0]) and "one trade at a time" in ch["config_brief"]
          and not [x for x in ch["notes"] if "no spot bars" in x or "no indicator builder" in x or "unavailable" in x])
    drawn.append(ok or (t["tradingsymbol"], ch.get("error"), ch.get("notes"), (ch.get("spot") or {}).get("label"), ch.get("config_brief")))
check("TC-SPH-0053", "the chart of every trade draws the Sensex index and the option from the Sensex download, and names Sphinx and the trade",
      len(drawn) == len(T) and all(d is True for d in drawn), [d for d in drawn if d is not True][:3])

text = lambda p: (REPO / p).read_text(encoding="utf-8")                  # noqa: E731
lists = {"routes": text("backend/app/api/backtest_routes.py").count('"SNX_V1"') == 2, "refusal": "BB_V3, SNX_V1, IC_V4" in text("backend/app/api/backtest_routes.py"),
         "queue": 'if strategy_id == "SNX_V1":' in text("backend/app/backtest/queue_worker.py"), "report": '"SNX_V1": "SNX",' in text("backend/app/backtest/report/report_engine.py"),
         "chart": '"SNX_V1": _snx,' in text("backend/app/backtest/replay/overlays.py")}
check("TC-SPH-0054", "the lists of the backtest name Sphinx: the Run button, the queue, the reports, the chart", all(lists.values()), lists)

cfgjs = REPO / "frontend/src/pages/backtest/sphinxConfig.js"
node = shutil.which("node") or next((p for p in ("/usr/local/bin/node", "/opt/homebrew/bin/node") if os.path.exists(p)), None)
if node and cfgjs.exists() and "SNX_DEFAULTS" in text("frontend/src/pages/backtest/sphinxConfig.js"):
    js = text("frontend/src/components/kit/format.js") + "\n" + "\n".join(x for x in text("frontend/src/pages/backtest/sphinxConfig.js").split("\n") if not x.startswith("import "))
    (TMP / "b.mjs").write_text(js + "\nconsole.log(JSON.stringify(snxConfigOf(SNX_DEFAULTS)));\n", encoding="utf-8")
    p = subprocess.run([node, str(TMP / "b.mjs")], capture_output=True, text=True)
    form = json.loads(p.stdout) if p.returncode == 0 else {"node": p.stderr[-300:]}
    mine_ = {k: (float(v) if isinstance(v, float) else v) for k, v in RUN.DEFAULTS.items()}
    check("TC-SPH-0055", "the form's first values are the runner's defaults, field by field", form == mine_, {k: (form.get(k), mine_.get(k)) for k in {*form, *mine_} if form.get(k) != mine_.get(k)})
else:
    print("  skip TC-SPH-0055 (node or the form's settings file is not there)")

for c in C.values():
    c.close()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
