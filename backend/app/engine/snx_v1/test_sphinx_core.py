#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_core.py — ── SNX_V1_20261228 ── TC-SPH-0001…0024
#
# The rules of SNX_V1 "Sphinx" (sphinx_core.py) one by one, and the file that keeps the option chains of the days before
# (sphinx_lines.py). The bigger ones are worked out a second time here with plain loops, minute by minute, straight from
# the words of the rules. No broker, no network, a throw-away folder.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_core.py
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_core_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                      # noqa: E402

from app.engine.snx_v1 import sphinx_core as C          # noqa: E402
from app.engine.snx_v1 import sphinx_lines as L         # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:500]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


near = lambda a, b, e=1e-9: abs(a - b) <= e             # noqa: E731
CFG = dict(C.FLAT_DEFAULTS)
rnd = np.random.default_rng(11)


def flat_day(v, **at):
    """A day standing at v, with some minutes put to other values: m12=(o, h, l, c)."""
    A = np.full((375, 4), float(v))
    for k, r in at.items():
        A[int(k[1:])] = r
    return A


print("── words, days, levels ──")
check("TC-SPH-0001", "minute 0 is 09:15 and 374 is 15:29; the nearest strike of a tie is the even multiple (80,050 → 80,000, 80,150 → 80,200)",
      C.mm("09:15") == 0 and C.mm("15:29") == 374 and C.hm(359) == "15:14" and C.hm(C.mm("13:30")) == "13:30"
      and C.nearest(80050, 100) == 80000 and C.nearest(80150, 100) == 80200 and C.nearest(80049, 100) == 80000 and C.nearest(24126, 50) == 24150)

d = C.index_day({2: (10, 12, 9, 11), 5: (11, 13, 10, 12.5), 374: (20, 21, 19, 20.5)})
r = C.index_day({0: (10, 12, 9, 11), 3: (11, 13, 10, 12)}, upto=4)
check("TC-SPH-0002", "a missing minute carries the last close; minutes before the first candle stand flat at its open; a running day knows nothing after now",
      list(d[0]) == [10] * 4 and list(d[1]) == [10] * 4 and list(d[3]) == [11] * 4 and list(d[5]) == [11, 13, 10, 12.5] and list(d[373]) == [12.5] * 4
      and list(r[2]) == [11] * 4 and list(r[4]) == [12] * 4 and np.isnan(r[5:]).all() and C.index_day({}) is None, (d[:6], r[:6]))

hist = [flat_day(100, m3=(100, 100 + i, 100 - i, 100)) for i in range(1, 17)]
lv = C.day_levels(flat_day(100, m9=(100, 130, 80, 100), m374=(100, 100, 100, 112)))
P = (130 + 80 + 112) / 3
check("TC-SPH-0003", "the usual range is the mean of high - low of the 14 sessions before today, nothing with fewer; yesterday's last price is its 15:29 close, R1 = 2P − low, S1 = 2P − high",
      near(C.usual_range(hist), np.mean([2 * i for i in range(3, 17)])) and C.usual_range(hist[:13]) is None
      and (lv["h"], lv["l"], lv["c"]) == (130, 80, 112) and near(lv["r1"], 2 * P - 80) and near(lv["s1"], 2 * P - 130), lv)


print("── the morning trade ──")


def walk_day(start, sd=9.0):
    c = start + np.cumsum(rnd.normal(0, sd, 375))
    o = np.r_[start, c[:-1]]
    return np.column_stack([o, np.maximum(o, c) + rnd.random(375) * 4, np.minimum(o, c) - rnd.random(375) * 4, c])


def slow_marks(days, levels):
    """The words of the rule: per chart, candle by candle."""
    out = [(set(), set()) for _ in days]
    for n in (3, 4, 5, 6):
        x, key = [], []
        for i, dd in enumerate(days):
            for j in range(375 // n):
                x.append(dd[(j + 1) * n - 1, 3]), key.append((i, (j + 1) * n - 1))
        ag = al = None
        for q in range(len(x)):
            if q == 14:
                ag = sum(max(x[z] - x[z - 1], 0) for z in range(1, 15)) / 14
                al = sum(max(x[z - 1] - x[z], 0) for z in range(1, 15)) / 14
            elif q > 14:
                ag, al = (ag * 13 + max(x[q] - x[q - 1], 0)) / 14, (al * 13 + max(x[q - 1] - x[q], 0)) / 14
            i, m = key[q]
            if q < 19 or levels[i] is None:
                continue
            rsi = 100 - 100 / (1 + ag / al) if al > 0 else 100.0
            w = x[q - 19:q + 1]
            mu = sum(w) / 20
            sd = math.sqrt(sum((v - mu) ** 2 for v in w) / 20)
            if x[q] > mu + 2 * sd and x[q] > levels[i]["r1"] and rsi > 70:
                out[i][0].add(m)
            if x[q] < mu - 2 * sd and x[q] < levels[i]["s1"] and rsi < 30:
                out[i][1].add(m)
    return out


days = [walk_day(50000)]
for _ in range(11):
    days.append(walk_day(days[-1][-1, 3] + rnd.normal(0, 40)))
levels = [None] + [C.day_levels(q) for q in days[:-1]]
fast, slow = C.morning_marks(days, levels, CFG), slow_marks(days, levels)
now = 200
cut = days[-1].copy()
cut[now + 1:] = np.nan
live = C.morning_marks([*days[:-1], cut], levels, CFG)[-1]
check("TC-SPH-0004", f"the marks of 11 made-up days on the 3-, 4-, 5- and 6-minute charts are those of a plain candle-by-candle count ({sum(len(a) + len(b) for a, b in slow)} candles)",
      fast == slow and sum(len(a) for a, _ in slow) > 5 and sum(len(b) for _, b in slow) > 5, [(a, b) for a, b in zip(fast, slow) if a != b][:2])
check("TC-SPH-0005", "a day that is still running has the same marks up to now as the finished day, and none after",
      live == tuple({m for m in s if m <= now} for s in fast[-1]), (live, fast[-1]))

lv5 = {"h": 0, "l": 0, "c": 100.0, "r1": 104.0, "s1": 95.0}
sg = C.morning_signals({20, 23, 50, 81, 165, 199}, {10, 41, 166}, lv5, 10.0, CFG)
check("TC-SPH-0006", "a signal is the first close outside the band after 30 quiet minutes, up to 12:00; no call when R1 is more than 0.45 usual ranges over yesterday's close, no put when S1 is as far under it",
      sg == [(20, 0), (81, 0), (165, 0)] and C.morning_signals({20}, {10, 41, 166}, dict(lv5, s1=95.5), 10.0, CFG) == [(20, 0), (10, 1), (41, 1)]
      and C.morning_signals({20}, {10}, dict(lv5, r1=104.51, s1=95.0), 10.0, CFG) == [] and C.morning_signals({20}, set(), lv5, None, CFG) == [], sg)


print("── the gauge ──")


def made_chain(step=100, mid=50000, n=13, holes=0.12):
    K = mid + step * np.arange(-n, n + 1.0)
    K = np.delete(K, 4)                                 # one strike was never stored
    ix = mid + np.cumsum(rnd.normal(0, step / 12, 375))
    cl = np.empty((len(K), 2, 375))
    for i, k in enumerate(K):
        cl[i, 0], cl[i, 1] = np.maximum(ix - k, 0) + 200, np.maximum(k - ix, 0) + 180
    cl += rnd.normal(0, 3, cl.shape)
    vol = rnd.integers(0, 900, cl.shape).astype(float)
    oi = np.cumsum(rnd.normal(5, 60, cl.shape), axis=-1) + 9000
    gone = rnd.random(cl.shape) < holes
    cl[gone], vol[gone], oi[gone] = np.nan, np.nan, np.nan
    oi[rnd.random(cl.shape) < 0.05] = 0                 # a stored 0 is "not stored"
    return K, cl, vol, oi, ix


def slow_lines(K, cl, vol, oi, ix, ur, step):
    """c, g, h, p minute by minute, from the words of the rule."""
    at = {float(k): i for i, k in enumerate(K)}

    def last(A, i, s, m, zero_is_nothing=False):
        for q in range(m, -1, -1):
            v = A[i, s, q]
            if np.isfinite(v) and not (zero_is_nothing and v <= 0):
                return float(v)
        return None
    out = {k: np.full(375, np.nan) for k in "cghp"}
    w = max(1, round(0.01 * ix[0] / step))
    b, A, PP = [], [], []
    for m in range(375):
        a = step * round(ix[m] / step)
        inn = [i for i, k in enumerate(K) if abs(k - a) <= w * step + 1e-6]
        oc = {i: last(oi, i, 0, m, True) for i in inn}
        op = {i: last(oi, i, 1, m, True) for i in inn}
        if m >= 5 and any(v is not None for v in oc.values()) and any(v is not None for v in op.values()):
            tot = sum(v for v in (*oc.values(), *op.values()) if v is not None)
            dc = sum(oc[i] - last(oi, i, 0, 5, True) for i in inn if oc[i] is not None and last(oi, i, 0, 5, True) is not None)
            dp = sum(op[i] - last(oi, i, 1, 5, True) for i in inn if op[i] is not None and last(oi, i, 1, 5, True) is not None)
            out["c"][m] = (dp - dc) / tot
        i = at.get(float(a))
        ce, pe = (last(cl, i, 0, m), last(cl, i, 1, m)) if i is not None else (None, None)
        if ce is not None and pe is not None:
            out["p"][m] = (a + ce - pe - ix[m]) / ix[m]
            b.append((a + ce - pe - ix[m]) / ur)
        else:
            b.append(0.0)
        out["g"][m] = sum(b[max(0, m - 2):]) / 3 - sum(b) / (m + 1)
        wide = [i for i, k in enumerate(K) if abs(k - a) <= 10 * step + 1e-6]
        rs = lambda s: sum(float(cl[i, s, m] * vol[i, s, m]) for i in wide if np.isfinite(cl[i, s, m]) and np.isfinite(vol[i, s, m]))   # noqa: E731
        A.append(rs(0)), PP.append(rs(1))
        x, y = sum(A[max(0, m - 29):]), sum(PP[max(0, m - 29):])
        if x + y > 0:
            out["h"][m] = (x - y) / (x + y)
    return out


def same(a, b, tol=1e-9):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return bool((np.isnan(a) == np.isnan(b)).all() and np.nanmax(np.abs(a - b), initial=0) <= tol)


bad = []
for step, mid in ((100, 50000), (50, 24000), (100, 52000)):
    K, cl, vol, oi, ix = made_chain(step, mid)
    f, s = C.chain_lines(K, cl, vol, oi, ix, 480.0, step), slow_lines(K, cl, vol, oi, ix, 480.0, step)
    bad += [(step, k) for k in "cghp" if not same(f[k], s[k])]
check("TC-SPH-0007", "open interest added, stretch of the implied future, rupees traded and the price check's distance: three made-up chains with holes give the same four lines as a plain minute-by-minute count", not bad, bad)

part = C.chain_lines(K, np.where(np.arange(375) <= 120, cl, np.nan), np.where(np.arange(375) <= 120, vol, np.nan),
                     np.where(np.arange(375) <= 120, oi, np.nan), np.where(np.arange(375) <= 120, ix, np.nan), 480.0, step, upto=120)
check("TC-SPH-0008", "a day that is still running gives the finished day's lines up to now and nothing after",
      all(same(part[k][:121], f[k][:121]) and np.isnan(part[k][121:]).all() for k in "cghp"))

hole = [60, 61, 200]
cl2, vol2 = cl.copy(), vol.copy()
cl2[..., hole], vol2[..., hole] = np.nan, np.nan
got, miss = C.chain_lines(K, cl2, vol2, oi, ix, 480.0, step), C.chain_lines(K, cl2, vol2, oi, ix, 480.0, step, missed=hole)
check("TC-SPH-0009", "a minute whose quotes never came (live only) keeps the stretch of the minute before and is no reading for the price check",
      miss["b"][60] == miss["b"][59] == miss["b"][61] and miss["b"][200] == miss["b"][199] and np.isnan(miss["p"][hole]).all()
      and np.isfinite(got["p"][hole]).all() and same(miss["c"], got["c"]) and same(miss["g"][:60], got["g"][:60]))
none = C.chain_lines(np.array([]), np.empty((0, 2, 375)), np.empty((0, 2, 375)), np.empty((0, 2, 375)), ix, 480.0, step)
no_oi = C.chain_lines(K, cl, vol, np.zeros_like(oi), ix, 480.0, step)
check("TC-SPH-0010", "no strikes at all: no lines; no open interest (Sensex before April 2024): only that line is missing",
      all(np.isnan(none[k]).all() for k in "cghp") and np.isnan(no_oi["c"]).all() and same(no_oi["g"], C.chain_lines(K, cl, vol, oi, ix, 480.0, step)["g"]))


def lines_like(seed, scale=1.0):
    g = np.random.default_rng(seed)
    z = {k: g.normal(0, 0.1 * scale, 375) for k in "cgh"}
    for k in z:
        z[k][g.random(375) < 0.02] = np.nan
    return {**z, "p": g.normal(0, 1e-3, 375)}


def slow_gauge(today, past):
    X = np.full(375, np.nan)
    clip = lambda v: max(-2.5, min(2.5, v))             # noqa: E731
    for m in range(375):
        cs, gs, hs = [], [], []
        for ix_ in "SNB":
            t, pp = today.get(ix_), past.get(ix_) or []
            if t is None:
                continue
            pc, pg, ph = ([float(q[k][m]) for q in pp if np.isfinite(q[k][m])] for k in "cgh")
            if len(pc) >= 8 and np.isfinite(t["c"][m]):
                cs.append(t["c"][m] / (sum(abs(v) for v in pc) / len(pc)))
            if len(pg) >= 8 and np.isfinite(t["g"][m]):
                gs.append(t["g"][m] / (sum(abs(v) for v in pg) / len(pg)))
            if len(ph) >= 8 and np.isfinite(t["h"][m]):
                mu = sum(ph) / len(ph)
                hs.append((t["h"][m] - mu) / math.sqrt(sum((v - mu) ** 2 for v in ph) / len(ph)))
        if cs:
            mean = lambda v: sum(v) / len(v) if v else 0.0            # noqa: E731
            X[m] = clip(mean(cs)) - mean([clip(v) for v in gs]) - clip(mean(hs))
    return X


past = {ix_: [lines_like(100 * i + ord(ix_)) for i in range(n)] for ix_, n in (("S", 20), ("N", 12), ("B", 8))}
today = {ix_: lines_like(9000 + ord(ix_), 1.4) for ix_ in "SNB"}
X = C.gauge(today, past)
two = C.gauge({**today, "B": None}, past)
few = C.gauge(today, {ix_: v[:7] for ix_, v in past.items()})
check("TC-SPH-0011", f"the gauge equals a plain count of its words: each line against the same minute of the sessions before (8 or more), the three indexes averaged, held within ±2.5 ({int((np.abs(X) >= 1.25).sum())} of 375 minutes reach 1.25)",
      same(X, slow_gauge(today, past)) and same(two, slow_gauge({**today, "B": None}, past)) and 20 < (np.abs(X) >= 1.25).sum() < 300)
check("TC-SPH-0012", "with fewer than 8 sessions before today, or no chain at all, there is no reading and no break trade",
      np.isnan(few).all() and np.isnan(C.gauge({}, past)).all() and not C.gauge_agrees(float("nan"), 0, CFG)
      and C.gauge_agrees(1.25, 0, CFG) and not C.gauge_agrees(1.2499, 0, CFG) and C.gauge_agrees(-1.25, 1, CFG) and not C.gauge_agrees(1.9, 1, CFG))


print("── the range break ──")
A = flat_day(100)
A[:20, 1], A[:20, 2] = 101, 99                          # the first 20 minutes: 99 to 101
A[25] = (100, 102, 100, 101.5)                          # 09:40 closes over both ranges
A[26] = (101.5, 103, 101, 102.5)                        # still over it: nothing new
A[40] = (100, 100, 98, 98.5)                            # under both
A[100] = (100, 101.4, 100, 101.2)                       # over the opening range and over the last 40 minutes
A[300] = (100, 120, 100, 119)                           # after 13:30
ev = C.break_events(A, CFG)
B = flat_day(100)
B[:20, 1], B[:20, 2] = 110, 90
B[30:70, 1] = 101
B[70] = (100, 104, 100, 103)                            # only over the last 40 minutes, not over the opening range
B[20] = (100, 112, 100, 111)                            # 09:35 itself may break
check("TC-SPH-0013", "a break is the first minute whose close leaves the opening range or the range of the 40 minutes before it, 09:35 to 13:30; both at once are one signal",
      ev == [(25, 0), (40, 1), (100, 0)] and C.break_events(B, CFG) == [(20, 0), (70, 0)] and C.break_events(A, CFG, upto=30) == [(25, 0)]
      and C.break_events(A, CFG, upto=19) == [], (ev, C.break_events(B, CFG)))
Xb = np.full(375, np.nan)
Xb[25], Xb[40], Xb[100] = 1.3, -1.2, 0.4
check("TC-SPH-0014", "it is taken only when the gauge says so in that same minute: +1.25 or more for a call, −1.25 or less for a put",
      C.break_signals(A, Xb, CFG) == [(25, 0)] and C.break_signals(A, np.full(375, -2.0), CFG) == [(40, 1)] and C.break_signals(A, np.full(375, np.nan), CFG) == [])


print("── the evening trade ──")
E = flat_day(100)
E[0, 0], E[359, 3] = 90, 96
side = lambda *v: C.evening_side(v, CFG)[0]              # noqa: E731
check("TC-SPH-0015", "the move is 15:14's close less the day's open, in usual ranges; all three on one side and 0.25 or more on average, a missing index left out",
      near(C.evening_move(E, 12.0, CFG), 0.5) and C.evening_move(E, None, CFG) is None and C.evening_move(None, 12.0, CFG) is None
      and side(0.3, 0.2, 0.25) == 0 and side(-0.3, -0.2, -0.26) == 1 and side(0.9, 0.9, -0.01) is None and side(0.24, 0.2, 0.3) is None
      and side(0.3, None, 0.3) == 0 and side(None, None, None) is None)
p = np.full(375, np.nan)
p[330:360] = np.arange(30.0)
p[360:375] = 100.0
before = [(3, 9.0), (2, 1.0), (2, None), (2, 2.0), (1, 7.0), (2, 3.0), (2, 4.0), (2, 5.0)]
check("TC-SPH-0016", "the price check: today's mean over 14:45–15:14 against the mean of the last four sessions with as many days left (two are enough), a call no higher, a put no lower, no reading = allowed",
      near(C.price_now(p), 14.5) and near(C.price_late(p), (sum(range(14, 30)) + 1500) / 31) and C.price_late(None) is None
      and near(C.price_usual(before, 2), 3.5) and C.price_usual(before, 1) is None and near(C.price_usual([(5, 1.0), (5, 2.0)], 5), 1.5)
      and C.price_usual([(2, 1.0), (2, 1.0)] + [(1, 0.0)] * 58, 2) is None
      and C.price_ok(0, 1.0, 1.0) and not C.price_ok(0, 1.1, 1.0) and C.price_ok(1, 1.1, 1.0) and not C.price_ok(1, 0.9, 1.0) and C.price_ok(0, None, 1.0) and C.price_ok(1, 1.0, None))


print("── the option ──")
quotes = {79000: (1100.0, 5000), 79100: (1010.0, 5000), 79200: (699.0, 199), 79300: (701.0, 5000), 79400: (650.0, 5000), 79500: (600.0, 9000)}
got = C.pick_strike(80010.0, 0, 700.0, lambda k: quotes.get(k), CFG)
puts = C.pick_strike(80010.0, 1, 700.0, lambda k: {81000: (700.0, 200), 80900: (650.0, 900)}.get(k), CFG)
check("TC-SPH-0017", "from ten strikes in the money outwards, the first that traded 200 units in the signal minute and costs no more than the limit",
      got == (79400, -6) and puts == (81000, -10) and C.pick_strike(80010.0, 0, 700.0, lambda k: None, CFG) is None
      and C.pick_strike(80010.0, 0, 700.0, lambda k: (1.0, 500) if k == 81100 else None, CFG) is None
      and C.pick_strike(80010.0, 0, 700.0, lambda k: (1.0, 500) if k == 81000 else None, CFG) == (81000, 10), (got, puts))
px = {(80000, 0, 50): 520.0, (80000, 1, 50): 400.0, (80100, 0, 50): 470.0, (80100, 1, 50): 440.0, (79900, 0, 50): 590.0,
      (79900, 1, 50): 380.0, (80200, 0, 50): 400.0}
P_ = lambda k, s, m: px.get((int(k), s, m))             # noqa: E731
ks = [79800.0, 79900.0, 80000.0, 80100.0, 80200.0]
ixs = np.full(375, 80020.0)
ixs[52] = 80060.0
fw = sorted([80000 + 520 - 400, 80100 + 470 - 440, 79900 + 590 - 380])[1]
check("TC-SPH-0018", "a strike without a candle is worth its distance to the implied future (the middle of the three strikes nearest the index, up to five minutes back, moved along with the index); out of the money: half the nearest traded strike",
      near(C.forward(ks, P_, ixs, 50), fw) and near(C.forward(ks, P_, ixs, 52), fw + 40) and C.forward(ks, P_, ixs, 57) == 80020.0
      and near(C.worked_price(ks, P_, ixs, 50, 78500.0, 0), fw - 78500) and near(C.worked_price(ks, P_, ixs, 50, 81500.0, 1), 81500 - fw)
      and near(C.worked_price(ks, P_, ixs, 50, 80900.0, 0), 200.0) and C.worked_price(ks, P_, ixs, 57, 80900.0, 0) == 0.05)
R = C.leg_rules(CFG)
off = C.leg_rules({**CFG, "break_on": False, "morning_target_pct": 0})
check("TC-SPH-0019", "the fixed rules: weekend 0.6 % limit, no stop, sold 09:20; evening 0.5 % limit, no stop, sold 09:16; morning 0.875 %, stop 12 %, target 100 %, out 15:01; break 0.875 %, stop 25 %, no target, out 15:11",
      R == {"weekend": {"on": True, "cap": 0.006, "stop": None, "target": None, "out": 5},
            "evening": {"on": True, "cap": 0.005, "stop": None, "target": None, "out": 1},
            "morning": {"on": True, "cap": 0.00875, "stop": 0.12, "target": 1.0, "out": 346},
            "break": {"on": True, "cap": 0.00875, "stop": 0.25, "target": None, "out": 356}} and not off["break"]["on"] and off["morning"]["target"] is None, R)


print("── the days before, kept in a file ──")
F = TMP / "deep" / "er" / "sphinx_lines.db"
st = L.LinesStore(F)
a, b = lines_like(1), lines_like(2)
D0 = date(2026, 12, 1)
st.put("S", D0, {**a, "b": np.zeros(375)}, expiry="2026-12-03", src="history", sig="x1")
g = st.get("S", D0)
check("TC-SPH-0020", "a day comes back exactly as it was kept, gaps included, with its expiry; the folder is made when it is not there; an unknown day is None",
      all(np.array_equal(g[k], a[k], equal_nan=True) for k in "cghp") and g["expiry"] == "2026-12-03" and g["src"] == "history" and set(g) == {"c", "g", "h", "p", "expiry", "src"}
      and st.get("N", D0) is None and st.get("S", D0 + timedelta(days=1)) is None and st.signature("S", D0) == "x1" and st.days("S") == [D0] and st.days("B") == [])
kept = st.put("S", D0, b, expiry="2026-12-03", src="live")
D1 = D0 + timedelta(days=1)
one = st.put("S", D1, a, expiry="2026-12-03", src="live")
two_ = st.put("S", D1, b, expiry="2026-12-03", src="live")
mid = st.get("S", D1)
hist_ = st.put("S", D1, a, expiry="2026-12-03", src="history", sig="y")
end = st.get("S", D1)
check("TC-SPH-0021", "what the running app saw never takes the place of a history day; a history day takes the place of a live one; a later live reading that of an earlier one",
      not kept and np.array_equal(st.get("S", D0)["g"], a["g"], equal_nan=True) and one and two_ and np.array_equal(mid["g"], b["g"], equal_nan=True) and mid["src"] == "live"
      and hist_ and end["src"] == "history" and np.array_equal(end["g"], a["g"], equal_nan=True))

ses = [D0 + timedelta(days=i) for i in range(80)]
for i, dd in enumerate(ses):
    if i != 70:
        st.put("S", dd, {**a, "p": np.full(375, float(i))}, expiry=(dd + timedelta(days=i % 5)).isoformat(), src="history")
    if i >= 75:
        st.put("N", dd, b, expiry="2026-12-29", src="live")
rec = L.recent(st, ses)
late = L.late_prices(st, ses, lambda dd, e: (date.fromisoformat(e) - dd).days)
check("TC-SPH-0022", "the gauge's past = the lines an index has among the last 20 sessions; the price check gets one entry for each of the last 59 sessions, a session that is not kept included",
      len(rec["S"]) == 19 and len(rec["N"]) == 5 and rec["B"] == [] and rec["S"][-1]["p"][0] == 79.0 and len(L.recent(st, ses, 5)["S"]) == 5
      and len(late) == 59 and late[-1] == (79 % 5, 79.0) and late[49] == (-1, None) and late[0] == (21 % 5, 21.0) and near(C.price_usual(late, 0), np.mean([60, 65, 75, 55])), (len(late), late[49], C.price_usual(late, 0)))

code = ("import sys, os; os.environ['HOME'] = sys.argv[3]; sys.path.insert(0, sys.argv[1]); import numpy as np; from datetime import date, timedelta; "
        "from app.engine.snx_v1 import sphinx_lines as L; s = L.LinesStore(sys.argv[2]); "
        "[s.put('B', date(2025, 1, 1) + timedelta(days=i), {k: np.full(375, float(i)) for k in 'cghp'}, expiry='2025-01-30', src='history') for i in range(120)]")
procs = [subprocess.Popen([sys.executable, "-c", code, str(REPO / "backend"), str(F), str(TMP / "home")], stderr=subprocess.PIPE) for _ in range(2)]
errs = []


def writer(k):
    try:
        for i in range(120):
            st.put("N", date(2025, 1, 1) + timedelta(days=i), {q: np.full(375, float(k)) for q in "cghp"}, expiry="2025-01-30", src="history")
            st.get("B", date(2025, 1, 1) + timedelta(days=i))
    except Exception as e:                              # pragma: no cover - what the test looks for
        errs.append(repr(e))


ts = [threading.Thread(target=writer, args=(k,)) for k in range(4)]
[t.start() for t in ts], [t.join() for t in ts]
out = [(q.wait(60), q.stderr.read().decode()[-200:]) for q in procs]
check("TC-SPH-0023", "four threads and two more processes writing into the file at once: no error and every day is there",
      not errs and all(c == 0 for c, _ in out) and len(st.days("B")) == 120 and st.get("B", date(2025, 1, 1) + timedelta(days=77))["c"][3] == 77.0, (errs, out))
st.close()
F2 = TMP / "broken" / "sphinx_lines.db"
F2.parent.mkdir()
F2.write_bytes(b"this is not a database at all" * 400)
s2 = L.LinesStore(F2)
s2.put("S", D0, a, expiry="2026-12-03", src="history")
mem = L.LinesStore(":memory:")
mem.put("S", D0, a, expiry="2026-12-03", src="history")
check("TC-SPH-0024", "a damaged file is put aside and a new one started; the file is beside the backtest store (or the app's own); kept in memory it leaves nothing on the disk",
      s2.days("S") == [D0] and (F2.parent / "sphinx_lines.db.damaged").exists() and L.path_for("/a/b/backtest.db") == Path("/a/b/sphinx_lines.db")
      and str(L.path_for()).startswith(str(TMP / "home")) and L.path_for().parts[-2:] == ("backtest", "sphinx_lines.db")
      and mem.days("S") == [D0] and not Path(":memory:").exists())
s2.close(), mem.close()

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
