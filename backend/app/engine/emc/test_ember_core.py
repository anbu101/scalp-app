#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_core.py — ── EMBER_F_20270101 ── TC-EMF-0001…0062
#
# The rules of EMC_V1 "Ember", Edition F (ember_core.py) one by one, and the file that keeps the option chains of the days
# before (ember_lines.py). The two readings and the lines they are made of are worked out a second time here with plain
# loops, minute by minute, straight from the words of the rules. No broker, no network, a throw-away folder.
#
#   python3 backend/app/engine/emc/test_ember_core.py
import math
import os
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="emf_core_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                      # noqa: E402

from app.engine.emc import ember_core as C              # noqa: E402
from app.engine.emc import ember_lines as L             # noqa: E402

FAILS = []
nan = float("nan")


def check(tc, name, ok, note=""):
    note = "" if ok else str(note)[:500]
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {note}" if note else ""))
    if not ok:
        FAILS.append(tc)


CFG = dict(C.FLAT_DEFAULTS)
rnd = np.random.default_rng(7)
near = lambda a, b, e=1e-9: abs(a - b) <= e             # noqa: E731


def same(a, b, e=1e-9):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return a.shape == b.shape and (np.isfinite(a) == np.isfinite(b)).all() and float(np.nanmax(np.abs(np.where(np.isfinite(a), a - b, 0)))) <= e


def flat(v, **at):
    """A day standing at v, with some minutes put to other values: m12=(o, h, l, c) or a number for all four."""
    A = np.full((375, 4), float(v))
    for k, r in at.items():
        A[int(k[1:])] = r
    return A


def path(*knots):
    """A day through (minute, price) points, straight between them; the candle of a minute goes from the last close to its close."""
    c = np.interp(np.arange(375), [k[0] for k in knots], [k[1] for k in knots])
    o = np.r_[c[0], c[:-1]]
    return np.column_stack([o, np.maximum(o, c), np.minimum(o, c), c])


def before(close=25000.0, rng=200.0, n=14):
    """n quiet sessions: a range of rng points around the close, 09:15 to 15:29 at the close."""
    return [flat(close, m100=(close, close + rng / 2, close - rng / 2, close)) for _ in range(n)]


ZERO, ONE = np.zeros(375), np.ones(375)
HALF = np.full(375, 0.5)


def ema(x, *closes):
    a = C.Averages()
    for c in closes:
        a.close(c)
    return a


def day(X, prior=None, left=0, up=None):
    """A day to ask; up = the difference of its averages for all 75 candles when a test sets it by hand."""
    d = C.Day(X, before() if prior is None else prior, left, ema(None))
    if up is not None:
        d.up = np.asarray(up, float)
    return d


def cut(a, m):
    a = np.array(a, float)
    a[..., m + 1:] = nan
    return a


def ask(d, part, quiet=None, loud=None, share=None, cfg=CFG, upto=374):
    """[(minute, side)] of one way in."""
    e = C.signals(d, ZERO if quiet is None else quiet, ZERO if loud is None else loud, HALF if share is None else share, cfg, (part,), upto)
    return [(m, s) for m in sorted(e) for p, s in e[m]]


# ════════════════════════════════════════════════════════════════
print("── the lines of a session's option chain ──")


def chain(step=50, spot=25000.0, wide=12, seed=1, gaps=0.15):
    """A made-up chain: K, close, units, open interest, index closes."""
    g = np.random.default_rng(seed)
    ix = np.round(spot + np.cumsum(g.normal(0, spot * 3e-4, 375)), 2)
    at = step * np.rint(ix / step)
    K = np.arange(at.min() - wide * step, at.max() + wide * step + 1, step)
    fut = ix * (1 + 4e-4 + 2e-4 * np.sin(np.arange(375) / 40))
    cl, vo, oi = (np.full((len(K), 2, 375), nan) for _ in range(3))
    for i, k in enumerate(K):
        for s in (0, 1):
            tv = spot * 6e-3 * np.exp(-np.abs(fut - k) / (spot * 0.01)) * (1 + 0.1 * s)
            cl[i, s] = np.round(np.maximum((fut - k) * (1 - 2 * s), 0) + tv + 0.3 * np.abs(g.normal(0, 1, 375)), 2)
            vo[i, s] = np.where(g.random(375) < 0.05, 0, g.integers(1, 90, 375) * 65)
            oi[i, s] = np.where(g.random(375) < 0.05, 0, 40000 + np.cumsum(g.integers(-90, 100, 375)) * 65.0)
            off = g.random(375) < gaps
            for a in (cl, vo, oi):
                a[i, s, off] = nan
    return K, cl, vo, oi, ix


def slow_lines(K, cl, vo, oi, ix, step):
    """The seven lines minute by minute, from the words."""
    out, T = np.full((7, 375), nan), {float(k): i for i, k in enumerate(K)}
    last, lasto, seen, ratio = {}, {}, set(), nan
    w = max(1, int(round(0.01 * ix[0] / step)))
    val = {}
    for m in range(375):
        x, at = ix[m], step * np.rint(ix[m] / step)
        money = [0.0, 0.0]
        for k, i in T.items():
            if abs(k - at) > 10 * step:
                continue
            for s in (0, 1):
                c, v, o = cl[i, s, m], vo[i, s, m], oi[i, s, m]
                if np.isfinite(c):
                    last[(k, s)] = c
                    seen.add(k)
                    if np.isfinite(v) and v > 0:
                        money[s] += c * v
                if np.isfinite(o) and o > 0:
                    lasto[(k, s)] = o
            if all(np.isfinite(cl[i, s, m]) and np.nan_to_num(vo[i, s, m]) > 0 for s in (0, 1)):
                val[(k, m)] = k + cl[i, 0, m] - cl[i, 1, m]
        st = last.get((at, 0), nan) + last.get((at, 1), nan)

        def price(s, lev):
            if not np.isfinite(lev):
                return nan
            lo = step * math.floor(lev / step)
            f = (lev - lo) / step
            a, b = last.get((lo, s), nan), last.get((lo + step, s), nan) if f else last.get((lo, s), nan)
            return math.exp(math.log(a) * (1 - f) + math.log(b) * f) if np.isfinite(a) and np.isfinite(b) else nan
        for j, d in enumerate((0.5, 1.0, 1.5)):
            out[j, m] = (price(1, x - d * st) - price(0, x + d * st)) / st
        c, p = (sum(v for (k, q), v in lasto.items() if q == s and abs(k - at) <= w * step) for s in (0, 1))
        ratio = math.log(p / c) if p > 0 and c > 0 else ratio
        out[3, m], out[4, m], out[5, m] = ratio, *money
        three = sorted(seen, key=lambda k: (abs(k - x), k))[:3]
        f = x
        for q in range(m, max(-1, m - 6), -1):
            v = [val[(k, q)] for k in three if (k, q) in val]
            if v:
                f = float(np.median(v)) + x - ix[q]
                break
        out[6, m] = (f - x) / x
    return out


ok1 = ok2 = True
for seed, step, spot in ((1, 50, 25000.0), (2, 100, 81000.0), (3, 50, 17333.0)):
    K, cl, vo, oi, ix = chain(step, spot, seed=seed, gaps=0.15 if seed < 3 else 0.7)
    A = C.day_lines(K, cl, vo, oi, ix, step)
    ok1 &= same(A, slow_lines(K, cl, vo, oi, ix, step), 1e-9)
    for m in (0, 7, 101, 300):                              # the same day while it runs: nothing after minute m is known
        ok2 &= same(C.day_lines(K, *(cut(a, m) for a in (cl, vo, oi, ix)), step), cut(A, m), 1e-12)
check("TC-EMF-0001", "the seven lines of a session (three skews, open interest near the index, rupees of calls and of puts, the future's premium) are what plain loops over the words give", ok1)
check("TC-EMF-0002", "a line's value at a minute never uses a later candle: the day cut off there gives the same", ok2)

K, cl, vo, oi, ix = chain()
A = C.day_lines(K, cl, vo, oi, ix, 50)
far = np.r_[K[0] - 100, K[0] - 50, K, K[-1] + 50, K[-1] + 100]
pad = lambda a, v: np.concatenate([np.full((2, 2, 375), v), a, np.full((2, 2, 375), v)])                # noqa: E731
at = 50 * np.rint(ix / 50)
odd = [a.copy() for a in (cl, vo, oi)]
for a, v in zip(odd, (9999.0, 1e7, 1e9)):
    a[np.broadcast_to((np.abs(K[:, None] - at) > 500)[:, None], a.shape)] = v
check("TC-EMF-0003", "a candle more than ten strikes from the index of its own minute changes nothing, whatever it says (recorder, broker and download then read alike)",
      same(C.day_lines(far, pad(odd[0], 9999.0), pad(odd[1], 1e7), pad(odd[2], 1e9), ix, 50), A))
half = [i for i in range(len(K)) if i % 7 != 3]
check("TC-EMF-0004", "strikes that are not in the chain at all, or rows in between that are missing, are the same as empty rows",
      same(C.day_lines(K[half], cl[half], vo[half], oi[half], ix, 50), C.day_lines(K, *(np.where(np.isin(np.arange(len(K)), half)[:, None, None], a, nan) for a in (cl, vo, oi)), ix, 50)))
B = C.day_lines(K, cl, vo * 0, oi, ix, 50)
check("TC-EMF-0005", "a day whose whole chain has no units stored: skews and the future's premium stay, rupees and open interest are unknown",
      same(B[:3], A[:3]) and np.isfinite(B[6]).all() and np.isnan(B[3:6]).all())
none = C.day_lines(np.empty(0), *(np.empty((0, 2, 375)),) * 3, ix, 50)
check("TC-EMF-0006", "no chain, or no index: every line is unknown and nothing fails", np.isnan(none).all() and np.isnan(C.day_lines(K, cl, vo, oi, np.full(375, nan), 50)).all())

K3 = np.array([24950.0, 25000.0, 25050.0])
X3 = np.full(375, 25000.0)
c3 = np.full((3, 2, 375), nan)
v3 = np.full((3, 2, 375), 650.0)
for i, k in enumerate(K3):
    for m, f in ((10, (25010, 25020, 25060)[i]),):
        c3[i, 0, m], c3[i, 1, m] = max(f - k, 0) + 50, max(k - f, 0) + 50
P = C.day_lines(K3, c3, v3, v3 * nan, X3, 50)[6] * 25000
c4 = c3.copy()
c4[2, 1, 10] = nan
check("TC-EMF-0007", "the implied future is the middle one of three strikes, the mean of two; it lives five minutes on, then the index itself counts",
      near(P[10], 20) and near(P[15], 20) and P[16] == 0 and P[9] == 0 and near(C.day_lines(K3, c4, v3, v3 * nan, X3, 50)[6][10] * 25000, 15), P[8:18])

# ════════════════════════════════════════════════════════════════
print("── the two readings ──")


def made_lines(seed, dark=()):
    g = np.random.default_rng(seed)
    A = np.stack([0.05 * g.normal() + np.cumsum(g.normal(0, 0.004, 375)) for _ in range(3)] + [g.normal() * 0.2 + np.cumsum(g.normal(0, 0.01, 375))]
                 + [g.lognormal(15, 0.7, 375) for _ in range(2)] + [4e-4 + 1e-4 * g.normal(0, 1, 375)])
    A[:, g.random(375) < 0.03] = nan
    A[3, :4] = nan
    for j in dark:
        A[j] = nan
    return A


def slow_mean(z, k):
    return np.array([np.nanmean(z[max(0, m - k + 1):m + 1]) if np.isfinite(z[m]) else nan for m in range(375)])


def slow_quiet(past, today):
    s, n = np.zeros(375), np.zeros(375)
    for j in range(3):
        for k in (15, 30, 45):
            t, P_ = slow_mean(today[j], k), [slow_mean(p[j], k) if p is not None else np.full(375, nan) for p in past]
            for q in (7, 10, 14):
                for m in range(375):
                    v = [p[m] for p in P_[-q:] if np.isfinite(p[m])]
                    if len(v) >= 0.6 * q - 1e-9 and np.isfinite(t[m]):
                        s[m] += min(9, max(-9, (t[m] - np.mean(v)) / max(np.std(v), 1e-12)))
                        n[m] += 1
    return np.where(n > 0, s / np.maximum(n, 1), nan)


def slow_loud(past, today):
    if len(past) < 5:
        return np.full(375, nan)

    def raw(A):
        out = []
        for k in (20, 30, 45):
            r = np.full(375, nan)
            for m in range(375):
                a, b = (np.nansum(A[j][max(0, m - k + 1):m + 1]) for j in (4, 5))
                if np.isfinite(A[4][m]) and np.isfinite(A[5][m]) and a + b > 0:
                    r[m] = -math.log((a + 1) / (b + 1))
            out.append(r)
        return out + [A[3], A[6]]

    def mean(v):
        v = [x for x in v if np.isfinite(x)]
        return float(np.mean(v)) if v else nan
    T_, P_ = raw(today), [raw(p) if p is not None else None for p in past]
    out = np.full(375, nan)
    U = {}
    for j in range(5):
        for q in (14, 20, 30):
            days = [p[j] for p in P_[-q:] if p is not None and np.isfinite(p[j]).any()]
            c = float(np.mean([np.nanmean(x) for x in days])) if j == 4 and days else 0.0
            U[j, q] = (c, math.sqrt(max(float(np.mean([np.nanmean(x * x) for x in days])) - c * c, 1e-12)) if days else nan)
    for m in range(375):
        z = {(j, q): min(4, max(-4, (T_[j][m] - U[j, q][0]) / U[j, q][1])) if np.isfinite(T_[j][m]) and np.isfinite(U[j, q][1]) else nan for j in range(5) for q in (14, 20, 30)}
        out[m] = mean([mean([z[j, q] for j in (0, 1, 2) for q in (14, 20, 30)]), mean([z[3, q] for q in (14, 20, 30)]), -mean([z[4, q] for q in (14, 20, 30)])])
    return out


past = [made_lines(100 + i) if i not in (7, 21) else None for i in range(33)]
past[25] = made_lines(125, dark=(3, 4, 5))
today = made_lines(200)
SES = [C.Session(p) if p is not None else None for p in past]
U_, T_ = C.Usual(SES), C.Session(today)
check("TC-EMF-0008", "QUIET is the mean of 27 numbers: three skews over 15, 30 and 45 minutes against the same minute of the last 7, 10 and 14 sessions, each held to ±9",
      same(U_.quiet(T_), slow_quiet(past[-30:], today), 1e-7))
few = [made_lines(400 + i) if i in (0, 1, 2, 4, 5, 8, 9, 11, 13) else None for i in range(14)]      # of the last 7 four are known, of 10 six, of 14 nine
check("TC-EMF-0062", "six of ten sessions are enough for QUIET (60 %), four of seven are not", same(C.Usual([C.Session(p) if p is not None else None for p in few]).quiet(T_), slow_quiet(few, today), 1e-7))
check("TC-EMF-0009", "LOUD is the mean of three parts (rupees traded, open interest near the index, the future's premium), each in its usual size of 14, 20 and 30 sessions, held to ±4",
      same(U_.loud(T_), slow_loud(past[-30:], today), 1e-7))
ok = True
for m in (0, 3, 14, 50, 200):
    t = C.Session(cut(today, m))
    ok &= same(U_.quiet(t), cut(U_.quiet(T_), m), 1e-9) and same(U_.loud(t), cut(U_.loud(T_), m), 1e-9) and same(t.share, cut(T_.share, m), 1e-12)
check("TC-EMF-0010", "both readings and the puts' share at a minute are the same while the day still runs", ok)
S5 = [C.Session(made_lines(300 + i)) for i in range(5)]
full = lambda q: int(np.isfinite(q).sum())                     # noqa: E731
check("TC-EMF-0011", "too little history is an unknown reading, not a wrong one: QUIET needs 5 of 7 sessions, LOUD five sessions",
      full(C.Usual(S5).quiet(T_)) > 300 and full(C.Usual(S5[:4]).quiet(T_)) == 0 and full(C.Usual(S5).loud(T_)) > 300 and full(C.Usual(S5[:4]).loud(T_)) == 0
      and full(C.Usual([]).quiet(T_)) == full(C.Usual([None] * 14).loud(T_)) == 0 and (C.Usual(S5 + [None]).sessions, C.Usual(S5 + [None]).known) == (6, 5))
sh = np.array([nan if m < 29 else np.nansum(today[5][m - 29:m + 1]) / (np.nansum(today[4][m - 29:m + 1]) + np.nansum(today[5][m - 29:m + 1])) for m in range(375)])
sh[~(np.isfinite(today[4]) & np.isfinite(today[5]))] = nan
check("TC-EMF-0012", "the puts' share of the rupees is that of the last 30 minutes and is not known before 09:44", same(T_.share, sh, 1e-9) and np.isnan(T_.share[:29]).all())
C1, C2 = [25000 + np.cumsum(rnd.normal(0, 8, 375)) for _ in range(2)]
five = np.r_[C1, C2][4::5]
a, b = five[0], five[0]
D_ = [0.0]
for v in five[1:]:
    a, b = a + (2 / 8) * (v - a), b + (2 / 21) * (v - b)
    D_.append(a - b)
av = C.Averages()
first = av.day(C1)
av.close(C1)
check("TC-EMF-0013", "the averages (7 and 20 candles of 5 minutes) run on from session to session; asking for a day does not move them; an unfinished candle has none",
      same(first, D_[:75], 1e-9) and same(av.day(C2), D_[75:], 1e-9) and same(av.day(C2), D_[75:], 1e-9) and same(av.day(cut(C2, 13)), cut(D_[75:], 1), 1e-9))

# ════════════════════════════════════════════════════════════════
print("── the day and its levels ──")
pr = [flat(25000, m50=(25000, 25000 + 10 * i, 25000 - 5 * i, 25000)) for i in range(1, 17)]
pr[-4] = flat(25000, m50=(25000, 25400, 24990, 25000))          # four sessions back: too old for the high of three
pr[-1] = flat(25000, m50=(25000, 25100, 24900, 25000), m313=25010, m314=(25010, 25010, 25010, 25012), m374=(25000, 25040, 25000, 25030))
d = day(flat(25010), pr)
P_ = (25100 + 24900 + 25030) / 3
check("TC-EMF-0014", "usual range = mean of high − low of the 14 sessions before; yesterday's high, low, close; R1; the high of three sessions; yesterday's last hour",
      near(d.u, np.mean([15 * i for i in range(3, 16) if i != 13] + [410, 200])) and (d.ph, d.pl, d.pc) == (25100, 24900, 25030) and near(d.r1, 2 * P_ - 24900)
      and d.high3 == 25150 and near(d.hour, 18) and d.ready and not day(flat(25010), pr[-13:]).ready and C.signals(day(flat(25010), pr[-13:]), ONE * 5, ZERO, HALF, CFG) == {})

# ════════════════════════════════════════════════════════════════
print("── the pause ──")
low = path((0, 25100), (30, 25000), (374, 25000))              # fell, then stands at the bottom of its 40 minutes
hot = lambda v, *ms: np.array([v if m in ms else 0.0 for m in range(375)])      # noqa: E731
d = day(low, left=4)
check("TC-EMF-0015", "a call when calls are unusually cheap (QUIET over 2) and the index stands in the lower 60 % of the range of the last 40 minutes",
      ask(d, "pause", hot(2.1, 50)) == [(50, 0)] and ask(d, "pause", hot(2.0, 50)) == [] and ask(d, "pause", hot(1.9, 50)) == [])
flip = lambda X: np.column_stack([50000 - X[:, 0], 50000 - X[:, 2], 50000 - X[:, 1], 50000 - X[:, 3]])     # noqa: E731
check("TC-EMF-0016", "mirrored a put, and puts only with at most two sessions left to the expiry",
      ask(day(flip(low), left=2), "pause", hot(-2.1, 50)) == [(50, 1)] and ask(day(flip(low), left=3), "pause", hot(-2.1, 50)) == [] and ask(day(flip(low), left=2), "pause", hot(2.1, 50)) == [])
top = path((0, 25000), (30, 25000), (45, 25060), (374, 25060))
at60 = flat(25000, m20=(25000, 25100, 25000, 25000), m50=(25060, 25060, 25060, 25060))
check("TC-EMF-0017", "nothing at the top of the range; exactly 60 % is not lower than 60 %; a put needs more than 40 %",
      ask(day(top), "pause", hot(2.5, 50)) == [] and ask(day(at60), "pause", hot(2.5, 50)) == [] and ask(day(flip(at60)), "pause", hot(-2.5, 50)) == [])
check("TC-EMF-0018", "from 09:55 to 13:00 only (the setting last_signal); a running day is asked up to now",
      ask(day(low), "pause", ONE * 3)[0][0] == C.mm("09:55") and ask(day(low), "pause", ONE * 3)[-1][0] == C.mm("13:00")
      and ask(day(low), "pause", ONE * 3, upto=60)[-1][0] == 60 and ask(day(low), "pause", ONE * 3, cfg={**CFG, "last_signal": "10:30"})[-1][0] == 75
      and ask(day(low), "pause", np.full(375, nan)) == [])

print("── the trend ──")
fresh = np.r_[-ONE[:8], ONE[:67]]                               # the averages cross up with the candle that closes at 10:00 (minute 44)
under, over = flat(24990), flat(25050)
big = ONE * 0.5
check("TC-EMF-0019", "a call at the close of a 5-minute candle: EMA 7 over EMA 20, the crowd leans to puts (LOUD 0.3 or more), QUIET not under 0",
      ask(day(under, up=fresh), "trend", loud=big)[:2] == [(44, 0), (49, 0)] and ask(day(under, up=fresh), "trend", loud=ONE * 0.3)[0] == (44, 0)
      and ask(day(under, up=fresh), "trend", loud=ONE * 0.29) == [] and ask(day(under, up=fresh), "trend", -ONE * 0.01, big) == [] and ask(day(under, up=fresh), "trend", np.full(375, nan), big) == [])
check("TC-EMF-0020", "over yesterday's close only while the cross is fresh (15 minutes) and not more than 0.3 usual ranges up; at or under it at any age",
      ask(day(over, up=fresh), "trend", loud=big) == [(m, 0) for m in (44, 49, 54, 59)] and ask(day(flat(25061), up=fresh), "trend", loud=big) == []
      and len(ask(day(under, up=fresh), "trend", loud=big)) == (C.mm("13:00") - 44) // 5 + 1 and len(ask(day(flat(25000), up=ONE[:75]), "trend", loud=big)) == 39)
check("TC-EMF-0021", "mirrored a put with at most two sessions left; the first candle asked closes at 09:49",
      ask(day(flat(25010), up=-fresh, left=1), "trend", loud=-big)[0] == (44, 1) and ask(day(flat(25010), up=-fresh, left=3), "trend", loud=-big) == []
      and ask(day(under, up=ONE[:75]), "trend", loud=big)[0] == (34, 0))

print("── the turn ──")
fell = path((0, 25000), (60, 24870), (150, 24870), (160, 24905), (374, 24905))     # 130 points down (range 200: 0.65), an hour and a half flat, then up
r = ask(day(fell), "turn")
m0 = next(m for m in range(150, 170) if fell[m, 3] > fell[m - 75:m, 1].max())
check("TC-EMF-0022", "a call when a morning that fell 0.6 usual ranges closes over the high of the last hour (two of 60, 75 and 90 minutes), still under its open; the first time only",
      r == [] and ask(day(path((0, 25000), (60, 24870), (80, 24925), (150, 24870), (160, 24935), (374, 24935))), "turn")[:1] != [] and len(ask(day(path((0, 25000), (60, 24870), (80, 24925), (150, 24870), (160, 24935), (374, 24935))), "turn")) == 1,
      (r, m0))
wash = path((0, 25000), (60, 24870), (80, 24925), (150, 24870), (160, 24935), (374, 24935))
hit = ask(day(wash), "turn")[0][0]
up_over = lambda X, o: next(m for m in range(75, 211) if sum(m >= k and X[m, 3] > X[m - k:m, 1].max() for k in (60, 75, 90)) >= 2     # noqa: E731
                            and X[m - 75:m, 1].max() - X[m - 75:m, 2].min() >= 50 and X[m, 3] < o)
want = up_over(wash, 25000)
check("TC-EMF-0023", "it needs a span of a quarter usual range in those 75 minutes, and QUIET not under −0.4 for a call",
      hit == want and ask(day(wash), "turn", ONE * -0.41) == [] and ask(day(wash), "turn", ONE * -0.4)[0][0] == want and ask(day(wash), "turn", np.full(375, nan))[0][0] == want, (hit, want))
small = path((0, 25000), (60, 24885), (80, 24945), (150, 24885), (165, 24960), (374, 24960))
gapd = [flat(25060, m100=(25060, 25160, 24960, 25060)) for _ in range(14)]
check("TC-EMF-0024", "a smaller fall does not count from the open, but 0.8 usual ranges from yesterday's close do", ask(day(small), "turn") == [] and ask(day(small, gapd), "turn")[0][0] == up_over(small, 25000), (ask(day(small), "turn"), ask(day(small, gapd), "turn")))
paid = np.where((np.arange(375) >= 40) & (np.arange(375) <= 50), 0.7, 0.5)
rise = path((0, 25000), (70, 25000), (72, 25010), (374, 25010))
check("TC-EMF-0025", "the other way in: the puts had 68 % of the rupees in the last half hour and the minute closes over the high of the last 20 minutes",
      ask(day(rise), "turn", share=paid) == [(71, 0)] and ask(day(rise), "turn", share=np.where(paid > 0.6, 0.67, 0.5)) == [] and ask(day(rise), "turn", share=np.where(np.arange(375) == 41, 0.7, 0.5)) == []
      and ask(day(rise), "turn", share=np.where(np.arange(375) == 42, 0.7, nan)) == [(71, 0)]
      and ask(day(path((0, 25000), (50, 25000), (52, 25020), (54, 25000), (70, 25000), (75, 25015), (374, 25015))), "turn", share=np.where(np.arange(375) == 58, 0.7, 0.5)) == [(74, 0)])     # the high of 17 minutes ago still counts
check("TC-EMF-0026", "mirrored a put (calls had 68 %, a new low); from 10:00 to 12:45",
      ask(day(flip(rise)), "turn", share=1 - paid) == [(71, 1)] and ask(day(path((0, 25000), (30, 25000), (40, 25010), (374, 25010))), "turn", share=ONE * 0.8) == []
      and ask(day(path((0, 25000), (210, 25000), (214, 25010), (374, 25010))), "turn", share=ONE * 0.8) == [] and ask(day(path((0, 25000), (209, 25000), (212, 25010), (374, 25010))), "turn", share=ONE * 0.8) == [(210, 0)])

print("── the trap (puts only) ──")
gap = path((0, 24975), (20, 24975), (25, 25030), (374, 25030))
a_ = next(m for m in range(375) if gap[m, 3] - 25000 >= 25)
check("TC-EMF-0027", "a gap down of 0.1 usual ranges that is bought back to 0.125 over yesterday's close, 09:20 to 11:30",
      ask(day(gap), "trap") == [(a_, 1)] and ask(day(path((0, 24985), (20, 24985), (25, 25030), (374, 25030))), "trap") == []
      and ask(day(path((0, 24975), (20, 24975), (25, 25024), (374, 25024))), "trap") == [] and ask(day(path((0, 24975), (140, 24975), (145, 25030), (374, 25030))), "trap") == [] and ask(day(path((0, 24975), (3, 25030), (374, 25030))), "trap") == [])
deny = path((0, 25045), (10, 25135), (22, 25095), (374, 25095))      # opens 0.2 up, goes 35 over yesterday's high of 25,100, closes back under it
b_ = next(m for m in range(8, 375, 3) if deny[:m + 1, 1].max() >= 25130 and deny[m, 3] < 25100)
check("TC-EMF-0028", "opened higher, went 0.15 over a level of the days before, and a 3-minute candle closes back under it",
      ask(day(deny), "trap") == [(b_, 1)] and b_ % 3 == 2 and ask(day(path((0, 25035), (10, 25135), (22, 25095), (374, 25095))), "trap") == []
      and ask(day(path((0, 25045), (10, 25128), (22, 25095), (374, 25095))), "trap") == [], (b_, ask(day(deny), "trap")))
R1 = 25000 + 100 * 1.0                                          # high 25,100, low 24,900, close 25,000: R1 = 25,100
touch = path((0, 25010), (31, 25095), (36, 25085), (374, 25085))
c_ = next(m for m in range(14, 196, 5) if touch[m - 4:m + 1, 1].max() >= R1 - 6 and touch[m, 3] <= R1 - 10)
check("TC-EMF-0029", "a 5-minute candle that reaches R1 (0.03 usual ranges short of it) and closes 0.05 under it, 09:29 to 12:30",
      ask(day(touch), "trap") == [(c_, 1)] and ask(day(path((0, 25010), (31, 25092), (36, 25085), (374, 25085))), "trap") == [] and ask(day(path((0, 25010), (31, 25097), (34, 25090.8), (374, 25090.8))), "trap") == []
      and ask(day(path((0, 25010), (201, 25095), (206, 25085), (374, 25085))), "trap") == [], (c_, ask(day(touch), "trap")))
check("TC-EMF-0030", "each of the three only its first time of the day, QUIET at most 0.8 (unknown counts as 0), at most two sessions left",
      ask(day(gap), "trap", ONE * 0.81) == [] and ask(day(gap), "trap", ONE * 0.8) == [(a_, 1)] and ask(day(gap), "trap", np.full(375, nan)) == [(a_, 1)] and ask(day(gap, left=3), "trap") == []
      and ask(day(path((0, 24975), (20, 24975), (25, 25030), (40, 24990), (60, 25040), (374, 25040))), "trap") == [(a_, 1)])

print("── the morning put ──")
calm = before()
wide = before()[:-1] + [flat(25000, m100=(25000, 25125, 24900, 25000))]
late = before()[:-1] + [flat(25000, m100=(25000, 25100, 24900, 25000), m313=24970, m314=24970)]
check("TC-EMF-0031", "on the expiry day only, at 09:19, 09:24, 09:29 or 09:34, the first of them with QUIET at most 0.8, once",
      ask(day(flat(25000), calm), "morning") == [(4, 1)] and ask(day(flat(25000), calm, left=1), "morning") == []
      and ask(day(flat(25000), calm), "morning", hot(1.0, 4, 9)) == [(14, 1)] and ask(day(flat(25000), calm), "morning", ONE) == [])
check("TC-EMF-0032", "after a calm day: yesterday's range at most 1.1 usual ranges and its last hour up at most 0.1",
      near(day(flat(25000), wide).u, 200 + 25 / 14) and ask(day(flat(25000), wide), "morning") == [] and ask(day(flat(25000), late), "morning") == [])


def wild(seed):
    """A day that moves enough for every way in, with readings to match."""
    g = np.random.default_rng(seed)
    p = 25000 + np.cumsum(g.normal(0, 26 if seed % 2 else 9, 40)) + (-60, 40, 0, 90)[seed % 4]
    X = path(*zip(np.linspace(0, 374, 40), p))
    X[:, 1] += np.abs(g.normal(0, 2, 375))
    X[:, 2] -= np.abs(g.normal(0, 2, 375))
    wave = lambda s, k: np.convolve(g.normal(0, 1, 375 + k), np.ones(k) / k, "valid")[:375] * s * math.sqrt(k)       # noqa: E731
    return X, wave(1.6, 25), wave(0.8, 25), np.clip(0.5 + wave(0.09, 30), 0, 1)


ok, kinds, together = True, {}, set()
for seed in range(60):
    X, q, l_, s = wild(seed)
    pr = before(25000 + (seed % 5) * 10)
    av = ema(None, pr[-1][:, 3])
    whole = C.signals(C.Day(X, pr, seed % 3, av), q, l_, s, CFG)
    for v in whole.values():
        for p, _ in v:
            kinds[p] = kinds.get(p, 0) + 1
    loose = C.signals(C.Day(X, pr, seed % 3, av), q, l_, s, {**CFG, "quiet_in": 0.3, "loud_in": 0.2})     # (more minutes with two ways in)
    together |= {tuple(p for p, _ in v) for v in loose.values()}
    for m in (9, 47, 88, 131, 170, 212):
        Xc = X.copy()
        Xc[m + 1:] = nan
        got = C.signals(C.Day(Xc, pr, seed % 3, av), cut(q, m), cut(l_, m), cut(s, m), CFG, upto=m)
        ok &= got == {k: v for k, v in whole.items() if k <= m}
pairs = {t for t in together if len(set(t)) > 1}
check("TC-EMF-0033", "ways in of the same minute are asked in the order pause, trend, turn, trap, morning put (60 days, at least three different pairs)",
      len(pairs) >= 3 and all(list(t) == sorted(t, key=C.PARTS.index) for t in pairs), pairs)
check("TC-EMF-0034", "no signal needs a later minute: 60 days cut off at six minutes each give the same signals up to there (all five ways in occur)",
      ok and set(kinds) == set(C.PARTS), kinds)
sig = C.signals(day(wash), ONE * 3, ZERO, HALF, CFG, ("turn",))
check("TC-EMF-0035", "a way in that is not asked for gives nothing", {p for v in sig.values() for p, _ in v} == {"turn"} and C.signals(day(wash), ONE * 3, big, HALF, CFG, ()) == {})

# ════════════════════════════════════════════════════════════════
print("── the way out ──")
go = path((0, 25000), (60, 25000), (100, 25100), (374, 25100))
back = path((0, 25000), (60, 25000), (100, 24900), (374, 24900))
lv = lambda part, side, X, m, q=ONE, up=None, sig=50, bought=51: C.leaves(part, side, day(X, up=ONE[:75] if up is None else up), q, sig, bought, m, CFG)     # noqa: E731
first = lambda f: next((m for m in range(51, 375) if f(m)), None)        # noqa: E731
check("TC-EMF-0036", "pause: sold when QUIET is under 0.6 on its side, when the index has gone 0.3 usual ranges against it since the signal, at 15:01",
      lv("pause", 0, go, 200) is None and lv("pause", 0, go, 200, ONE * 0.59) == "READING" and lv("pause", 0, go, 200, ONE * 0.6) is None and lv("pause", 0, go, 200, np.full(375, nan)) is None
      and first(lambda m: lv("pause", 0, back, m)) == next(m for m in range(375) if back[m, 3] <= 24940 + 1e-9) and lv("pause", 0, back, 200) == "INDEX_SL"
      and lv("pause", 1, back, 200, -ONE) is None and lv("pause", 1, back, 200, -ONE * 0.5) == "READING" and first(lambda m: lv("pause", 0, go, m)) == C.mm("15:00"))
turned = np.r_[ONE[:30], -ONE[:45]]
check("TC-EMF-0037", "trend: sold when the averages have crossed back at the close of a 5-minute candle, index 0.3 against, 15:01; QUIET plays no part",
      first(lambda m: lv("trend", 0, go, m, -ONE * 5, turned)) == 154 and lv("trend", 0, go, 154, ONE, turned) == "XOVER" and lv("trend", 1, back, 200, ONE, ONE[:75]) == "XOVER"
      and lv("trend", 0, back, 200) == "INDEX_SL" and lv("trend", 0, go, C.mm("15:00")) == "EOD")
none_ = {**CFG, "index_stop": 0.0}
ln = lambda part, side, X, m, q=ONE: C.leaves(part, side, day(X, up=ONE[:75]), q, 50, 51, m, none_)     # noqa: E731
check("TC-EMF-0065", "index stop 0 is no index stop, as target 0 is no target: pause and trend go on whatever the index does, the trap keeps its own two distances",
      [first(lambda m, p_=p_, X=X: ln(p_, 0, X, m)) for p_ in ("pause", "trend") for X in (back, flat(25000), go)] == [C.mm("15:00")] * 6 and ln("pause", 0, back, 200, ONE * 0.5) == "READING" and ln("trap", 1, go, 200) == "INDEX_SL")
check("TC-EMF-0038", "turn and morning put: nothing but their stop, their target and 15:01",
      all(first(lambda m, p=p, X=X, s=s: lv(p, s, X, m, -ONE * 9 if s == 0 else ONE * 9, turned)) == C.mm("15:00") for p, X, s in (("turn", back, 0), ("morning", go, 1))))
drop = path((0, 25000), (60, 25000), (100, 24915), (374, 24915))
check("TC-EMF-0039", "trap: sold when the index has gone 0.4 usual ranges with it or 0.2 against it, 90 minutes after the buy, 15:11 at the latest",
      lv("trap", 1, drop, 200) == "INDEX_TP" and first(lambda m: lv("trap", 1, drop, m)) == next(m for m in range(375) if drop[m, 3] <= 24920 + 1e-9)
      and lv("trap", 1, go, 200) == "INDEX_SL" and first(lambda m: lv("trap", 1, go, m)) == next(m for m in range(375) if go[m, 3] >= 25040 - 1e-9) and first(lambda m: lv("trap", 1, flat(25000), m)) == 51 + 90 and lv("trap", 1, flat(25000), 141) == "TIME"
      and C.leaves("trap", 1, day(flat(25000)), ONE, 290, 291, 355, CFG) == "EOD")
check("TC-EMF-0040", "the minute by which it is sold at the latest: 15:01, a trap 91 minutes after the buy and 15:11 at the latest",
      C.hm(C.out_by("pause", 60, CFG)) == "15:01" and C.out_by("trap", 60, CFG) == 151 and C.hm(C.out_by("trap", 300, CFG)) == "15:11")

# ════════════════════════════════════════════════════════════════
print("── which option ──")
check("TC-EMF-0041", "the dearest price paid: 0.9 % of the index, and so much that the stop loses 3,000 rupees a lot (NIFTY 153.85, Sensex 500 at 20 units, 400 at 25)",
      near(C.dearest(25000, 65, CFG), 3000 / 19.5) and near(C.dearest(82000, 20, CFG), 500) and near(C.dearest(82000, 25, CFG), 400) and near(C.dearest(11000, 65, CFG), 99) and near(C.dearest(25000, 65, {**CFG, "cap_pct": 0.2}), 50))


def book_of(prices, units=None):
    return lambda k: (prices[k], (units or {}).get(k, 650)) if k in prices else None


CE = {25000.0 + 50 * i: 200.0 - 22 * i for i in range(-10, 9)}
check("TC-EMF-0042", "from ten strikes in the money outwards the first option at or under the limit with enough units traded in that minute",
      C.pick_strike("N", 25012, 0, 153.85, 650, book_of(CE), CFG) == (25150.0, 3) and C.pick_strike("N", 25012, 0, 134.0, 650, book_of(CE), CFG) == (25150.0, 3)
      and C.pick_strike("N", 25012, 0, 153.85, 650, book_of(CE, {25150.0: 649}), CFG) == (25200.0, 4) and C.pick_strike("N", 25012, 0, 153.85, 650, book_of({**CE, 24600.0: 90.0}), CFG) == (24600.0, -8))
PE = {k: v for k, v in zip(sorted(CE, reverse=True), [CE[k] for k in sorted(CE)])}
check("TC-EMF-0043", "a put is looked for from above downwards; the nearest strike of a tie is the even one; ten strikes each side and no further; none fits = no trade",
      C.pick_strike("N", 24988, 1, 153.85, 650, book_of({k - 100: v for k, v in PE.items()}), CFG)[1] == (25000 - C.pick_strike("N", 24988, 1, 153.85, 650, book_of({k - 100: v for k, v in PE.items()}), CFG)[0]) / 50
      and C.pick_strike("S", 80050, 0, 500, 200, book_of({79000.0: 400.0}), CFG) == (79000.0, -10) and C.pick_strike("S", 80150, 0, 500, 200, book_of({79000.0: 400.0}), CFG) is None
      and C.pick_strike("N", 25000, 0, 100, 650, book_of({25500.0: 5.0}), CFG) == (25500.0, 10) and C.pick_strike("N", 25000, 0, 100, 650, book_of({25550.0: 5.0}), CFG) is None
      and C.pick_strike("N", 25000, 0, 100, 650, lambda k: (nan, 9999), CFG) is None)
check("TC-EMF-0044", "an option without a candle to be sold at is worth the implied future against its strike, else half the nearest option's last price, never under 0.05",
      C.worked_price(25100, 25000, 0, 30) == 100 and C.worked_price(25100, 25000, 1, 30) == 15 and C.worked_price(24900, 25000, 1, None) == 100 and C.worked_price(25100, 25000, 1, None) == 0.05)

# ════════════════════════════════════════════════════════════════
print("── one trade at a time ──")
b = C.Book(CFG)
b.bought("turn", 0)
b.sold("turn", -900.0, 70)
one = b.may(120, [("turn", 0), ("morning", 1)]), b.may(120, [("turn", 1)])
b.bought("morning", 1)
b.sold("morning", 500.0, 130)
check("TC-EMF-0063", "one turn a side and one morning put a day, also when a reading that comes in late would name a second first time",
      one == ([("morning", 1)], [("turn", 1)]) and b.may(200, [("morning", 1), ("turn", 1), ("turn", 0)]) == [("turn", 1)], (one, b.may(200, [("morning", 1), ("turn", 1), ("turn", 0)])))
b = C.Book(CFG)
two = [("pause", 0), ("trend", 0)]
s0 = b.may(50, two)
b.bought("pause", 0)
s1 = b.may(51, two)
b.sold("pause", 500, 60)
check("TC-EMF-0045", "nothing is bought while an option is held, nor in the minute of the sale; from the next minute on again",
      s0 == two and s1 == [] and b.may(60, two) == [] and b.may(61, two) == [("trend", 0)] and b.may(61, [("pause", 1)]) == [("pause", 1)])
b = C.Book(CFG)
for i, (p, s, net) in enumerate((("trend", 0, 10), ("trend", 1, -10), ("trend", 0, 10))):
    b.bought(p, s)
    b.sold(p, net, 10 * i)
c = C.Book({**CFG, "max_losing": 9})
for i in range(2):
    c.bought("trend", 0)
    c.sold("trend", -1, 10 * i)
t = C.Book(CFG)
for i in range(2):
    t.bought("trap", 1)
    t.sold("trap", 1, 10 * i)
check("TC-EMF-0046", "a day has one pause each side, three trends (two when both lost), two traps",
      b.may(99, [("trend", 0), ("turn", 1)]) == [("turn", 1)] and not b.done and c.may(99, [("trend", 1), ("pause", 0)]) == [("pause", 0)] and t.may(99, [("trap", 1), ("morning", 1)]) == [("morning", 1)])
b = C.Book(CFG)
b.bought("pause", 0)
b.sold("pause", -1, 5)
one = b.done
b.bought("turn", 0)
b.sold("turn", 0.0, 9)
zero = b.done
b.bought("trap", 1)
b.sold("trap", -0.01, 12)
check("TC-EMF-0047", "two losing trades after costs end the day, whichever ways in they were; a trade that ends at nothing is no loss", not one and not zero and b.done and b.may(200, [("trend", 0)]) == [])

print("── which index, which size ──")
check("TC-EMF-0048", "Sensex is traded on the day its weekly contract ends and NIFTY's does not, when the switch is on; every other day NIFTY",
      C.index_of(3, 0, CFG) == "S" and C.index_of(0, 0, CFG) == "N" and C.index_of(3, 1, CFG) == "N" and C.index_of(0, 2, CFG) == "N" and C.index_of(3, None, CFG) == "N"
      and C.index_of(None, 0, CFG) == "S" and C.index_of(3, 0, {**CFG, "sensex_expiry_on": False}) == "N")
check("TC-EMF-0049", "a Sensex day has the pause, the trend and the morning put only; a way in that is off stays off",
      C.parts_of("N", CFG) == C.PARTS and C.parts_of("S", CFG) == ("pause", "trend", "morning") and C.parts_of("S", {**CFG, "pause_on": False}) == ("trend", "morning"))
work = lambda x: x.weekday() < 5 and x != date(2026, 12, 25)             # noqa: E731
S_ = [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)]
check("TC-EMF-0050", "sessions left: the stored ones, after the last of them the exchange's calendar (holidays do not count); 0 on the expiry day",
      C.sessions_left(date(2026, 12, 23), "2026-12-29", S_, work) == 3 and C.sessions_left(date(2026, 12, 21), "2026-12-22", S_, work) == 1 and C.sessions_left(date(2026, 12, 22), "2026-12-22", S_, work) == 0
      and C.sessions_left(date(2026, 12, 21), date(2026, 12, 29), S_, work) == 5 and C.sessions_left(date(2026, 12, 28), "2026-12-29", [], work) == 1)
check("TC-EMF-0051", "the live engine can change the size, the switches and nothing else; every setting it takes has a default",
      set(C.LIVE_KEYS) <= set(C.FLAT_DEFAULTS) and {k for k in C.FLAT_DEFAULTS if k.endswith("_on")} <= set(C.LIVE_KEYS) and C.FLAT_DEFAULTS["sensex_expiry_on"] is True and C.FLAT_DEFAULTS["edition"] == "F")

# ════════════════════════════════════════════════════════════════
print("── the file of the sessions before ──")
from app.backtest.emc import ember_data as ED           # noqa: E402
from app.backtest.snx import fixture_snx as FX          # noqa: E402
from app.backtest.snx import sphinx_data as SD          # noqa: E402

st = L.LinesStore(TMP / "a" / "ember_lines.db")
A, B = made_lines(1), made_lines(2)
d0 = date(2026, 12, 1)
r1 = st.put("N", d0, A, expiry="2026-12-01", src=L.LIVE)
r2 = st.put("N", d0, B, expiry="2026-12-01", src=L.HISTORY, sig="x")
r3 = st.put("N", d0, A, expiry="2026-12-01", src=L.LIVE)
bad = 0
for a in (("B", d0, A), ("N", d0, A[:6]), ("N", d0, A[:, :300])):
    try:
        st.put(*a, expiry="", src=L.LIVE)
    except ValueError:
        bad += 1
got = st.get("N", d0)
check("TC-EMF-0052", "a session is kept as it was given; a day worked out from stored candles takes the place of what the app saw, never the other way round; anything else is refused",
      r1 and r2 and not r3 and same(got["lines"], B, 0) and got["src"] == L.HISTORY and st.get("S", d0) is None and bad == 3 and st.days("N") == [d0], (r1, r2, r3, got and got["src"], bad, st.days("N")))
ses = [d0 + timedelta(days=i) for i in range(4)]
st.put("N", ses[2], A, expiry="2026-12-08", src=L.LIVE)
p = L.past(st, "N", ses, 3)
check("TC-EMF-0053", "the last sessions come oldest first, None for one without lines", [x is not None for x in L.past(st, "N", ses)] == [True, False, True, False] and [x is not None for x in p] == [False, True, False])
st.close()
(TMP / "b").mkdir()
(TMP / "b" / "ember_lines.db").write_bytes(b"this is no database" * 100)
st = L.LinesStore(TMP / "b" / "ember_lines.db")
check("TC-EMF-0054", "a damaged file is put aside and started new; the file stands beside the backtest stores", st.put("S", d0, A, expiry="2026-12-03", src=L.LIVE) and st.get("S", d0) is not None
      and L.path_for("/x/backtest/backtest.db") == Path("/x/backtest/ember_lines.db") and L.path_for().name == "ember_lines.db" and len(list((TMP / "b").glob("*"))) >= 2)
st.close()

FX.FIRST = date(2024, 7, 26)                             # 21 sessions are enough here
M = FX.market(TMP / "bt")
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM = M["early"], FX.REC_FROM
DAYS = [x for x in FX.sessions() if x != FX.SHORT]
ED.FIRST_DAY = {"N": DAYS[0], "S": DAYS[0]}
st = L.LinesStore(TMP / "bt" / "ember_lines.db")
h1 = L.ensure_history(st, M["db"], DAYS[-1], sessions=12)
h2 = L.ensure_history(st, M["db"], DAYS[-1].isoformat(), sessions=12)
check("TC-EMF-0055", "the history of both indexes is worked out from the stores once; the short session is none",
      (h1["built"], h1["kept"], h2["built"], h2["kept"]) == (24, 0, 0, 24) and h1["last"] == {"N": DAYS[-1].isoformat(), "S": DAYS[-1].isoformat()} and h1["why"] is None
      and h1["missing"] == {"N": [], "S": []} and st.days("N") == DAYS[-12:], (h1, h2))
src = ED.open_stores(M["db"])
src.load(DAYS[0], DAYS[-1])
ok = True
for ix_, x in (("S", DAYS[3]), ("N", DAYS[-6]), ("N", DAYS[-1])):
    e, _ = src.chain_of(ix_, x)
    K, cl, vo, oi = src.chain(ix_, x, e)
    L.build_day(st, src, ix_, x)
    ok &= same(st.get(ix_, x)["lines"], slow_lines(K, cl, vo, oi, src.index_day(ix_, x)[:, 3], C.STEP[ix_]), 1e-9)
check("TC-EMF-0056", "a stored session has the lines of its candles, also where the recorder fills the download's gaps", ok)
src.close()
import sqlite3                                          # noqa: E402

sig0 = st.signature("S", DAYS[-1])
c = sqlite3.connect(TMP / "bt" / "corpus" / "SENSEX.db")
t0 = FX.t915(DAYS[-1])
n = c.execute("DELETE FROM bt_c1m WHERE rowid IN (SELECT rowid FROM bt_c1m WHERE ts>=? AND ts<? LIMIT 40)", (t0, t0 + 22500)).rowcount
c.commit()
h3 = L.ensure_history(st, M["db"], DAYS[-1], sessions=12)
sig1 = st.signature("S", DAYS[-1])
c.execute("DELETE FROM bt_c1m WHERE ts>=? AND ts<? AND ts>? AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type IN ('CE','PE'))", (t0, t0 + 22500, t0 + 60 * 200))
c.commit()
c.close()
h4 = L.ensure_history(st, M["db"], DAYS[-1], sessions=12)
check("TC-EMF-0057", "a store that was changed since is read again; a day of which only the morning is stored is no history day any more",
      n == 40 and h3["built"] == 1 and sig0 != sig1 and h4["missing"]["S"] == h4["thin"]["S"] == [DAYS[-1].isoformat()] and st.get("S", DAYS[-1]) is None and h4["missing"]["N"] == [], (h3, h4))
x = DAYS[-4]
c = sqlite3.connect(TMP / "bt" / "corpus" / "SENSEX.db")
again = []
for what in ("volume=volume+13", "oi=oi+13", "c=c+5", "volume=volume"):                       # the same candles stored again, one thing in them changed; at last nothing
    c.execute(f"UPDATE bt_c1m SET {what} WHERE ts>=? AND ts<? AND grp_id IN (SELECT grp_id FROM bt_groups WHERE instrument_type IN ('CE','PE'))", (FX.t915(x), FX.t915(x) + 22500))
    c.commit()
    again.append(L.ensure_history(st, M["db"], DAYS[-1], sessions=12)["built"])
c.close()
check("TC-EMF-0064", "a day that was stored again with other prices, units or open interest is read again, also when it has as many candles as before", again == [1, 1, 1, 0], again)
check("TC-EMF-0058", "no stores, or none for these days: words instead of an error, and a stop is obeyed",
      L.ensure_history(st, str(TMP / "nowhere" / "backtest.db"), DAYS[-1])["why"] == "no NIFTY or Sensex history on this machine"
      and "no session up to" in L.ensure_history(st, M["db"], date(2024, 1, 5))["why"] and L.ensure_history(st, M["db"], DAYS[-1], cancelled=lambda: True)["why"] == "stopped")
st.close()

print("\n── the module itself ──")
code = (REPO / "backend" / "app" / "engine" / "emc" / "ember_core.py").read_text()
check("TC-EMF-0059", "the rules know no clock, no database, no broker and no thread-unsafe warning filter",
      not any(w in code for w in ("datetime.now", "time.time", "sqlite3", "kite", "import warnings", "requests", "import os")))
check("TC-EMF-0060", "every setting of the plan is there with its value", all(CFG[k] == v for k, v in dict(quiet_in=2.0, quiet_out=0.6, loud_in=0.3, stop_pct=30.0, target_pct=100.0, index_stop=0.3, cap_pct=0.9, risk_per_lot=3000.0,
      itm_steps=10, otm_steps=10, min_units_n=650, min_units_s=200, put_left=2, last_signal="13:00", out="15:01", max_losing=2, lots=10, lot_size_n=0, lot_size_s=0).items()) and CFG["dte_lot_mult"] == {})
flatday = day(flat(25000))
check("TC-EMF-0061", "a day on which nothing moves and every reading is unknown gives at most the morning put, and no error",
      set(p for v in C.signals(flatday, np.full(375, nan), np.full(375, nan), np.full(375, nan), CFG).values() for p, _ in v) <= {"morning"})
print()
shutil.rmtree(TMP, ignore_errors=True)
if FAILS:
    print(f"FAILED: {len(FAILS)} — {', '.join(FAILS)}")
    sys.exit(1)
print("ALL TESTS PASSED")
