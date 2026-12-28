#!/usr/bin/env python3
# backend/app/engine/snx_v1/test_sphinx_live.py — ── SNX_V1_20261228 ── TC-SPH-0100…0132 (0121 on: ── SNX_WEEKEND_20261229 ──)
#
# SNX_V1 "Sphinx", one live session without a clock and without a broker: Chain (what one Kite answer a minute and a few
# candles make of an option chain) and LiveDay (what to do in each minute), against sphinx_core on the same minutes.
# Here is also the made-up market the engine's suite trades on (Market): Sensex, NIFTY and BankNifty with their option chains,
# 30 quiet sessions and three sessions with something to do. Nothing is written, no network, no broker.
#
#   python3 backend/app/engine/snx_v1/test_sphinx_live.py
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

if __name__ == "__main__":
    TMP = Path(tempfile.mkdtemp(prefix="snx_live_test_"))
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
    (TMP / "home").mkdir()
    for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
        os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                                               # noqa: E402

from app.engine.snx_v1 import sphinx_core as core                                # noqa: E402
from app.engine.snx_v1.sphinx_core import INDEXES, NB, STEP, mm                  # noqa: E402
from app.engine.snx_v1.sphinx_live import EACH, Chain, LiveDay, due              # noqa: E402

FAILS = []
CFG = dict(core.FLAT_DEFAULTS)


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:900]}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


# ───────────────────────────── the made-up market ─────────────────────────────
HOLIDAY = date(2026, 12, 25)
LEVEL = {"S": 85000.0, "N": 26000.0, "B": 59000.0}
RANGE = {"S": 600.0, "N": 180.0, "B": 450.0}
ATM = {"S": 450.0, "N": 130.0, "B": 700.0}
LOT = {"S": 20, "N": 65, "B": 30}
WIDE = 30                                                      # strikes listed each side of the level
# (minute, usual ranges above the last close): the three days with something to do
SHAPE = {
    0: [(0, .30), (2, .55), (5, .50), (13, .20), (30, .28), (46, .22), (52, .62), (120, 1.00), (300, .85), (359, .95), (374, .95)],
    1: [(0, .00), (6, .08), (12, -.06), (19, .04), (26, .20), (50, -.32), (80, .28), (110, -.34), (150, .40), (230, -.10), (300, -.02), (374, .02)],
    2: [(0, -.10), (8, -.16), (15, -.05), (30, -.12), (45, -.45), (150, -.70), (240, -.66), (359, -.80), (374, -.80)],
}
LEAN = {0: 1.0, 1: 1.0, 2: -1.0}                               # who adds open interest that day: puts (+) or calls (-)
AHEAD = {0: 1.0006, 1: 1.0008, 2: 1.0010}                      # what the options are priced on, against the index (else 1.0008)


def weekdays(a, b):
    out = []
    while a <= b:
        if a.weekday() < 5 and a != HOLIDAY:
            out.append(a)
        a += timedelta(days=1)
    return out


class Market:
    """.days = 33 sessions, the last three are for trading. .ix[(index, day)] = (375, 4); .chain[(index, day)] = (K, open,
    high, low, close, units, open interest), each (strikes, 2, 375), units 0 = no trade in that minute."""

    def __init__(self, seed: int = 7):
        self.days = weekdays(date(2026, 11, 13), date(2026, 12, 30))
        self.live = self.days[-3:]
        self.seed, self.ix, self._ch = seed, {}, {}
        last = dict(LEVEL)
        for n, d in enumerate(self.days):
            k = n - (len(self.days) - 3)
            for ix in INDEXES:
                self.ix[(ix, d)] = self._index(ix, n, k, last[ix])
                last[ix] = float(self.ix[(ix, d)][-1, 3])
        self.ur = {(ix, d): core.usual_range([self.ix[(ix, x)] for x in self.days[:n]])
                   for n, d in enumerate(self.days) for ix in INDEXES}

    def _rng(self, *k):
        return np.random.default_rng([self.seed, *[sum(ord(c) * 131 ** i for i, c in enumerate(str(x))) % 2 ** 31 for x in k]])

    def _index(self, ix, n, k, last):
        r, R = self._rng("index", ix, n), RANGE[ix]
        if k >= 0:
            pts = SHAPE[k]
        elif k == -1:                                          # the session before closes at its high: R1 is near
            pts = [(0, .0), (60, -.10), (200, .15), (330, .30), (374, .48)]
        else:
            a = r.uniform(-.45, .45, 5)
            pts = [(0, float(a[0]) * .3)] + [(75 * (i + 1) - 1, float(v)) for i, v in enumerate(a)]
        base = np.interp(np.arange(NB), *zip(*pts)) * R + last
        # every index a little noise of its own; Sensex and the others move together on the trading days
        noise = np.convolve(r.normal(0, .012 * R, NB + 8), np.ones(5) / 5, "same")[4:NB + 4]
        c = np.round(base + noise, 2)
        o = np.r_[c[0] - r.normal(0, .004) * R, c[:-1]]
        if k >= 0:
            o[0] = round(last + pts[0][1] * R, 2)
        up = np.abs(r.normal(0, .006 * R, NB))
        dn = np.abs(r.normal(0, .006 * R, NB))
        return np.round(np.c_[o, np.maximum(o, c) + up, np.minimum(o, c) - dn, c], 2)

    def expiry(self, ix, d):
        if ix == "B":
            return date(2026, 12, 29) if d <= date(2026, 12, 29) else date(2027, 1, 26)
        want = 3 if ix == "S" else 1                           # Thursday, Tuesday
        while d.weekday() != want:
            d += timedelta(days=1)
        return d

    def strikes(self, ix):
        a = core.nearest(LEVEL[ix], STEP[ix])
        return np.array([a + k * STEP[ix] for k in range(-WIDE, WIDE + 1)], float)

    def chain(self, ix, d):
        if (ix, d) not in self._ch:
            r, K, S = self._rng("chain", ix, d.toordinal()), self.strikes(ix), self.ix[(ix, d)][:, 3]
            n = len(K)
            left = max(1, len(weekdays(d, self.expiry(ix, d))))
            k = self.live.index(d) if d in self.live else None
            F = S * AHEAD.get(k, 1.0008) + r.normal(0, .02 * RANGE[ix], NB)
            tv = ATM[ix] * (min(left, 5) / 4) ** .5 * np.exp(-np.abs(K[:, None] - F) / (1.15 * RANGE[ix]))
            C = np.stack([np.maximum(F - K[:, None], 0) + tv, np.maximum(K[:, None] - F, 0) + tv], 1)
            C = np.maximum(.05, np.round(C / .05) * .05)
            O = np.concatenate([np.round(C[:, :, :1] * 1.001 / .05) * .05, C[:, :, :-1]], 2)
            H = np.round(np.maximum(O, C) * (1 + np.abs(r.normal(0, .002, C.shape))) / .05) * .05
            L = np.maximum(.05, np.round(np.minimum(O, C) * (1 - np.abs(r.normal(0, .002, C.shape))) / .05) * .05)
            off = np.stack([(S - K[:, None]) / STEP[ix], (K[:, None] - S) / STEP[ix]], 1)       # strikes in the money
            V = np.round(r.uniform(3000, 6000, C.shape) * np.exp(-np.abs(off) / 9)) * LOT[ix] // LOT[ix]
            V = np.where(off > 8, np.round(r.uniform(20, 180, C.shape)), V)                     # deep in the money: hardly any
            V = np.where(np.abs(off) > 14, V * (r.random(C.shape) < .2), V)                     # far away: many empty minutes
            lean = LEAN[k] * 3 if k is not None else r.choice([-1, 1]) * r.uniform(.5, 1.5)
            base = r.uniform(80_000, 120_000, (n, 2))[:, :, None]
            t = np.arange(NB)[None, None, :]
            add = np.stack([np.full(n, 40 - 14 * lean), np.full(n, 40 + 14 * lean)], 1)[:, :, None] * r.uniform(.9, 1.1, (n, 2))[:, :, None]
            OI = np.round(base + add * t + r.normal(0, 30, C.shape))
            self._ch[(ix, d)] = K, O, H, L, C, V, OI
        return self._ch[(ix, d)]

    def traded(self, ix, d):
        """(K, close, units, open interest) as the stores and Kite give them: no trade in a minute = nothing."""
        K, _, _, _, C, V, OI = self.chain(ix, d)
        real = V > 0
        return K, np.where(real, C, np.nan), V, np.where(real, OI, np.nan)

    def lines(self, ix, d, upto=NB - 1, missed=()):
        K, C, V, OI = self.traded(ix, d)
        return core.chain_lines(K, C, V, OI, self.ix[(ix, d)][:, 3], self.ur[(ix, d)], STEP[ix], upto=upto, missed=missed)

    def past(self, d):
        n = self.days.index(d)
        return {ix: [self.lines(ix, x) for x in self.days[max(core.RANGE_DAYS, n - core.GAUGE_DAYS):n]] for ix in INDEXES}

    def prior(self, d):
        n = self.days.index(d)
        return {ix: [self.ix[(ix, x)] for x in self.days[:n]] for ix in INDEXES}

    def left(self, d, e):
        e = date.fromisoformat(e) if isinstance(e, str) else e
        return len(weekdays(d + timedelta(days=1), e))

    def before(self, d):
        n = self.days.index(d)
        return [(self.left(x, self.expiry("S", x)), core.price_late(self.lines("S", x)["p"])) for x in self.days[core.RANGE_DAYS:n]]

    def sym(self, ix, d, K, side):
        return f"{ {'S': 'SENSEX', 'N': 'NIFTY', 'B': 'BANKNIFTY'}[ix]}{self.expiry(ix, d):%y%b%d}{K:.0f}{core.SIDES[side]}".upper()


def feed_chain(M, ix, d, upto, answers=range(5, NB), candles_to=None):
    """A Chain as the engine would have it after minute `upto`: answers for the minutes in `answers`, candles before."""
    K, O, H, L, C, V, OI = M.chain(ix, d)
    listed = {(float(k), s): {"sym": M.sym(ix, d, k, s), "token": i * 2 + s, "lot": LOT[ix]} for i, k in enumerate(K) for s in (0, 1)}
    c = Chain(ix, M.expiry(ix, d), listed)
    at = {float(k): i for i, k in enumerate(K)}
    ixc = M.ix[(ix, d)][:, 3]
    first = min((m for m in answers if m <= upto), default=upto)
    for px in (ixc[:first + 1].min(), ixc[:first + 1].max(), ixc[first]):
        c.around(float(px))
    cum = np.cumsum(V, -1)
    filled = first if candles_to is None else candles_to

    def candles(key, to):
        i, s = at[key[0]], key[1]
        c.candles(key, {m: (O[i, s, m], H[i, s, m], L[i, s, m], C[i, s, m], V[i, s, m], OI[i, s, m]) for m in range(to + 1) if V[i, s, m] > 0}, to)
    for m in range(upto + 1):
        if m in answers:
            said = {}
            for key, _ in c.contracts():
                i, s = at[key[0]], key[1]
                real = np.flatnonzero(V[i, s, :m + 1] > 0)
                said[key] = (float(C[i, s, real[-1]]), int(cum[i, s, m]), float(OI[i, s, real[-1]])) if len(real) else (None, 0, None)
            c.take(m, said, float(ixc[m]))
            c.around(float(ixc[m]))
        if m == max(filled, first):
            for key, _ in c.contracts():
                candles(key, filled)
            c.index_minutes({q: float(ixc[q]) for q in range(filled + 1)})
            c.covered(filled)
        elif c.loaded:
            for key, _ in c.contracts():
                if key not in c.filled and key in c.day_vol:       # as the engine: after its first answer
                    candles(key, m)
    return c


def same(a, b, keys=("c", "g", "h", "p", "b"), upto=NB - 1, tol=1e-9):
    bad = []
    for k in keys:
        x, y = np.asarray(a[k])[:upto + 1], np.asarray(b[k])[:upto + 1]
        ok = (np.isnan(x) & np.isnan(y)) | (np.abs(x - y) <= tol)
        if not ok.all():
            bad.append((k, int((~ok).sum()), int(np.flatnonzero(~ok)[0])))
    return bad


# ───────────────────────────── the checks ─────────────────────────────
def main():
    M = Market()
    d1, d2, d3 = M.live
    n = M.days.index(d1)

    print("the chain")
    K, O, H, L, C, V, OI = M.chain("S", d1)
    listed = {(float(k), s): {"sym": "x", "token": 1, "lot": 20} for k in K for s in (0, 1)}
    c = Chain("S", M.expiry("S", d1), listed)
    new = c.around(85049.0)
    check("TC-SPH-0100", "14 strikes are kept each side of the index, calls and puts", len(c.K) == 2 * EACH + 1 and len(new) == 2 * len(c.K)
          and c.K[0] == 83600 and c.K[-1] == 86400, (c.K[0], c.K[-1], len(new)))
    c.close[:, :, 7] = 5.0
    none = c.around(85250.0)
    more = c.around(85400.0)
    check("TC-SPH-0101", "nothing is added while 12 are left on each side; then 14 again, and what was read stays",
          none == [] and c.K[-1] == 86800 and c.K[0] == 83600 and len(more) == 8 and c.close[0, 0, 7] == 5.0 and np.isnan(c.close[-1, 0, 7]),
          (none, len(more), c.K[0], c.K[-1]))

    c = Chain("S", M.expiry("S", d1), listed)
    c.around(85000.0)
    k0 = (85000.0, 0)
    got1 = c.take(5, {k0: (400.0, 1000, 5000.0), (85000.0, 1): (None, 0, None)}, 85000.0)
    q5 = c.quote(85000.0, 0, 5)
    got2 = c.take(6, {k0: (410.0, 1600, 5100.0)}, 85010.0)
    c.take(8, {k0: (420.0, 2600, 5100.0)}, 85020.0)
    check("TC-SPH-0102", "units of a minute = the day's units less the answer before; unknown on the first answer, not one minute's own after a "
          "missed one", got1 == (1, 0, 1) and q5 is None and got2[1] == 1 and c.quote(85000.0, 0, 6) == (410.0, 600.0)
          and c.vol[c.K.index(85000.0), 0, 8] == 1000 and c.quote(85000.0, 0, 8) is None, (got1, q5, got2, c.quote(85000.0, 0, 6)))
    c.candles(k0, {5: (1, 1, 1, 399.0, 777, 0), 7: (1, 1, 1, 415.0, 300, 0)}, 8)
    i0 = c.K.index(85000.0)
    check("TC-SPH-0103", "a candle gives the units, and the price only where no answer came",
          c.quote(85000.0, 0, 5) == (400.0, 777.0) and c.quote(85000.0, 0, 7) == (415.0, 300.0) and c.vol[i0, 0, 8] == 0 and c.close[i0, 0, 8] == 420.0,
          (c.quote(85000.0, 0, 5), c.quote(85000.0, 0, 7), c.vol[i0, 0, 8]))

    print("the lines of a running day are the backtest's")
    bad = []
    for ix in INDEXES:
        full = M.lines(ix, d1)
        ch = feed_chain(M, ix, d1, 374)
        for u in (20, 52, 200, 374):
            x = ch.lines(u, M.ur[(ix, d1)])
            w = M.lines(ix, d1, upto=u)
            bad += [(ix, u, z) for z in same(x, w)] + [(ix, u, "after", k) for k in "cghp" if np.isfinite(x[k][u + 1:]).any()]
        bad += [(ix, "full", z) for z in same(ch.lines(374, M.ur[(ix, d1)]), full)]
    check("TC-SPH-0104", "one answer a minute from 09:21 and the candles before give the lines of the whole day's candles, on three chains", not bad, bad)

    late = feed_chain(M, "S", d1, 200, answers=range(150, 201), candles_to=150)
    check("TC-SPH-0105", "a start at 11:46: the candles of the morning give the same lines", not same(late.lines(200, M.ur[("S", d1)]), M.lines("S", d1, upto=200)),
          same(late.lines(200, M.ur[("S", d1)]), M.lines("S", d1, upto=200)))

    ans = [m for m in range(5, NB) if m not in (60, 61, 62)]
    hole = feed_chain(M, "S", d1, 70, answers=ans)
    x, w = hole.lines(70, M.ur[("S", d1)]), M.lines("S", d1, upto=70)
    check("TC-SPH-0106", "three missed minutes: known as missed, the stretch stays where it was, the units of the hour are all there",
          hole.missed(70) == [60, 61, 62] and x["b"][61] == x["b"][59] and np.isnan(x["p"][61]) and abs(x["h"][64] - w["h"][64]) < .02
          and np.isfinite(x["c"][62]) and x["c"][70] == w["c"][70], (hole.missed(70), x["b"][59:63], x["h"][64], w["h"][64]))

    no = feed_chain(M, "S", d1, 40)
    no.oi_seen = (3, 40)
    x = no.lines(40, M.ur[("S", d1)])
    blank = feed_chain(M, "S", d1, 40)
    blank.oi[:, :, :6] = np.nan
    y = blank.lines(40, M.ur[("S", d1)])
    check("TC-SPH-0107", "open interest that stops coming, or was not there at 09:20, gives no reading of it - never \"nothing added\"",
          not np.isfinite(x["c"]).any() and np.isfinite(x["g"][40]) and not np.isfinite(y["c"]).any(), (x["c"][40], y["c"][40]))
    empty = Chain("S", M.expiry("S", d1), listed)
    empty.around(85000.0)
    empty.take(5, {k0: (400.0, 1000, 5000.0)}, 85000.0)
    check("TC-SPH-0108", "before the first candles are read there is no line at all", empty.lines(5, 600.0) is None and hole.lines(70, None) is None)

    print("the timed sales")
    R = core.leg_rules(CFG)
    t = {(leg, car, h): due(leg, car, mm(h), R) for leg in core.LEGS for car in (False, True) for h in ("09:15", "09:16", "15:00", "15:01", "15:10", "15:11", "15:29")}
    want = {k: None for k in t}
    want.update({("weekend", True, h): "NEXT_MORNING" for h in ("15:00", "15:01", "15:10", "15:11", "15:29")})
    want.update({("evening", True, h): "NEXT_MORNING" for h in ("09:16", "15:00", "15:01", "15:10", "15:11", "15:29")})
    want.update({("morning", False, h): "TIME" for h in ("15:01", "15:10", "15:11", "15:29")})
    want.update({("break", False, h): "TIME" for h in ("15:11", "15:29")})
    want.update({(leg, True, h): "TIME" for leg in ("morning", "break") for h in ("09:16", "15:00", "15:01", "15:10", "15:11", "15:29")})
    check("TC-SPH-0109", "morning 15:01, break 15:11, evening 09:16 and weekend 09:20 of the next session; neither of the two is sold on its own day",
          t == want and [due("weekend", True, mm(h), R) for h in ("09:16", "09:19", "09:20")] == [None, None, "NEXT_MORNING"],
          {k: (t[k], want[k]) for k in t if t[k] != want[k]})

    print("the day, minute by minute")
    for tc, d in (("TC-SPH-0110", d1), ("TC-SPH-0111", d2), ("TC-SPH-0112", d3)):
        X = core.gauge({ix: M.lines(ix, d) for ix in INDEXES}, M.past(d))
        pr = M.prior(d)
        lv, ur = core.day_levels(pr["S"][-1]), M.ur[("S", d)]
        A = M.ix[("S", d)]
        up, dn = core.morning_marks(pr["S"] + [A], [None] * len(pr["S"]) + [lv], CFG)[-1]
        o = {leg: n for n, leg in enumerate(core.LEGS)}
        no = core.blocked_side(core.yesterday_move(pr["S"][-1][374, 3], pr["S"][-2][374, 3], ur), CFG)
        whole = [(m, o["morning"], "morning", s) for m, s in core.morning_signals(up, dn, lv, ur, CFG) if s != no] + \
                [(m, o["break"], "break", s) for m, s in core.break_signals(A, X, CFG) if s != no]
        left, before = M.left(d, M.expiry("S", d)), M.before(d)
        p = M.lines("S", d, upto=mm("15:14"))["p"]
        side, av = core.evening_side([core.evening_move(M.ix[(ix, d)], M.ur[(ix, d)], CFG) for ix in INDEXES], CFG)
        if side is not None and core.price_ok(side, core.price_now(p), core.price_usual(before, left)):
            whole.append((mm("15:14"), o["evening"], "evening", side))
        live = LiveDay(CFG, pr)
        got = []
        for m in range(NB):
            for ix in INDEXES:
                live.add(ix, m, M.ix[(ix, d)][m])
            live.hold = None                                    # what it would do if nothing were ever held
            live.sold_m, live.losing = -1, {leg: 0 for leg in core.LEGS}
            for a in live.step(m, float(X[m]), p, before, left):
                got.append((m, core.LEGS.index(a["leg"]), a["leg"], a["side"]))
        check(tc, f"{d:%d %b}: every signal of the whole day comes in its minute and no other: {len(whole)}", got == sorted(whole) and whole,
              (got, sorted(whole)))

    print("one at a time")
    pr = M.prior(d1)

    def day(**kw):
        x = LiveDay(dict(CFG, **kw), pr)
        for ix in INDEXES:
            for m in range(NB):
                x.add(ix, m, M.ix[(ix, d1)][m])
        return x
    acts = lambda L, m, cand: [(a["do"], a.get("leg") or a.get("why")) for a in L._orders(m, 85000.0, cand)]
    L = day()
    a1 = acts(L, 30, [("morning", 0), ("break", 0)])
    L.bought("morning", 0, 30, 100.0, 31)
    a2 = acts(L, 40, [("break", 0)])
    h = dict(L.hold)
    L.sold(-5.0, 41)
    a3 = acts(L, 41, [("break", 0)])
    a4 = acts(L, 42, [("break", 0)])
    check("TC-SPH-0113", "the first of a minute's signals that can be bought; none while one is held, none in the minute of a sale, again after it",
          a1 == [("buy", "morning"), ("buy", "break")] and a2 == [] and a3 == [] and a4 == [("buy", "break")], (a1, a2, a3, a4))
    check("TC-SPH-0114", "stop and target from the price paid: morning 12 % and 100 %, break 25 % and none, evening and weekend neither",
          abs(h["stop"] - 88.0) < 1e-9 and abs(h["target"] - 200.0) < 1e-9 and abs(L.bought("break", 1, 50, 100.0, 51)["stop"] - 75.0) < 1e-9
          and L.hold["target"] is None and all(L.bought(x, 1, 359, 100.0, 360)["stop"] is None and L.hold["target"] is None for x in core.NIGHTS), h)
    L = day()
    L.losing.update({"morning": 2, "break": 1})
    b1 = acts(L, 50, [("morning", 0), ("break", 0)])
    check("TC-SPH-0115", "after two losing morning trades no more of them that day; the other kinds go on", b1 == [("buy", "break")], b1)
    L = day()
    L.bought("break", 0, 100, 100.0, 101)
    r1 = acts(L, 359, [("evening", 0)])
    L.bought("evening", 0, 359, 100.0, 360, carried=True)
    r2 = acts(L, 359, [("evening", 0)])
    check("TC-SPH-0116", "the evening trade sells a held day option first, never an evening option of the day before",
          r1 == [("sell", "MAKE_ROOM"), ("buy", "evening")] and r2 == [], (r1, r2))
    L = day()
    L.losing.update({"morning": 0})
    L.bought("morning", 0, 10, 100.0, 11)
    L.sold(-1.0, 12)
    L.bought("evening", 0, 359, 100.0, 360, carried=True)
    L.sold(-1.0, 1)
    check("TC-SPH-0117", "a losing trade counts for its own kind; an evening option of the day before does not count today",
          L.losing == {"weekend": 0, "evening": 0, "morning": 1, "break": 0}, L.losing)

    print("the evening reading")
    left, before = M.left(d1, M.expiry("S", d1)), M.before(d1)
    p = M.lines("S", d1, upto=359)["p"]
    said = {}
    for name, kw, args, ed in (("yes", {}, (p, before, left), (True, "")), ("off", {"evening_on": False}, (p, before, left), (True, "")),
                               ("expiry", {}, (p, before, left), (False, "the contract ends before the next session")),
                               ("dear", {}, (p + .01, before, left), (True, "")), ("small", {"evening_move": 5.0}, (p, before, left), (True, "")),
                               ("no history", {}, (p, [], left), (True, ""))):
        x = LiveDay(dict(CFG, **kw), pr, evening_day=ed)
        for ix in INDEXES:
            for m in range(360):
                x.add(ix, m, M.ix[(ix, d1)][m])
        a = [b for b in x.step(359, float("nan"), *args) if b["do"] == "buy"]
        said[name] = (bool(a), x.evening["said"], x.evening["why"])
    x = LiveDay(CFG, pr)
    for m in range(360):
        x.add("S", m, M.ix[("S", d1)][m])
        x.add("N", m, M.ix[("N", d1)][m])
    a = x.step(359, float("nan"), p, before, left)
    said["blind"] = (bool(a), x.evening["said"], x.evening["why"])
    check("TC-SPH-0118", "a call after a day up; otherwise no, and in words why", said["yes"] == (True, "call", None) and said["no history"][:2] == (True, "call")
          and [said[k][:2] for k in ("off", "expiry", "dear", "small", "blind")] == [(False, "no")] * 5 and "BankNifty" in said["blind"][2]
          and "Settings" in said["off"][2] and "contract" in said["expiry"][2] and "priced" in said["dear"][2] and "small" in said["small"][2], said)
    got = {}
    for name, n in (("stopped at 09:24", 10), ("two minutes late", 358)):
        x = LiveDay(CFG, pr)
        for ix in INDEXES:
            for m in range(n if ix == "B" else 360):
                x.add(ix, m, M.ix[(ix, d1)][m])
        a = [b for b in x.step(359, float("nan"), p, before, left) if b["do"] == "buy"]
        got[name] = (bool(a), x.evening["moves"]["B"] is None, x.evening["why"])
    check("TC-SPH-0120", "an index whose candles stopped hours ago has no move: no evening trade on its old price, and it says so; a candle two minutes late is no reason",
          got["stopped at 09:24"][:2] == (False, True) and "BankNifty" in got["stopped at 09:24"][2] and got["two minutes late"][:2] == (True, False), got)

    # ── SNX_WEEKEND_20261229 ── BEGIN
    print("the weekend trade and the yesterday rule")

    def night(gap=3, ed=(True, ""), shift=0.0, d=d1, until=360, dear=0.0, gone=(), last=None, **kw):
        """The reading of 15:14 with a break of gap days ahead; shift = the days before lie so many points higher; dear = the options
        cost so much more; gone = indexes whose candles stopped at 10:55; last = Sensex's close of 15:14."""
        old = M.prior(d)
        old = {**old, "S": [z + shift for z in old["S"]]}
        x = LiveDay(dict(CFG, **kw), old, evening_day=ed, gap_days=gap)
        for ix in INDEXES:
            for m in range(100 if ix in gone else until):
                x.add(ix, m, M.ix[(ix, d)][m])
        if last is not None:
            x.add("S", 359, (*M.ix[("S", d)][359, :3], last))
        lf, bf = M.left(d, M.expiry("S", d)), M.before(d)
        a = x.step(359, float("nan"), M.lines("S", d, upto=359)["p"] + dear, bf, lf)
        return [(z["do"], z.get("leg"), z.get("side"), round(z["cap"] / z["spot"], 6)) for z in a], x
    yes, x1 = night()
    plain, x0 = night(gap=1)
    check("TC-SPH-0121", "before a break of two days or more the weekend trade is bought in the evening trade's place, at most 0.6 % of the index; on any other night the evening trade as before",
          yes == [("buy", "weekend", 0, .006)] and plain == [("buy", "evening", 0, .005)] and night(gap=2)[0] == yes and x1.night and not x0.night and x0.weekend["said"] is None
          and (x1.weekend["trend"], x1.weekend["said"], x1.weekend["why"], x1.weekend["days"]) == ("call", "call", None, 3) and x1.evening["said"] == "no" and "before a break the evening trade is not taken" in x1.evening["why"], (yes, plain, x1.weekend, x1.evening))
    A = [z[[59, 119, 179, 239, 299, 359], 3] for z in M.prior(d1)["S"]] + [M.ix[("S", d1)][[59, 119, 179, 239, 299, 359], 3]]
    e = None
    for v in np.concatenate(A):
        e = v if e is None else e + (v - e) * 2 / 51
    gone, x2 = night(shift=3000.0)
    alone, x3 = night(shift=3000.0, evening_on=False)
    dn, x4 = night(shift=3000.0, evening_move=9.0)
    check("TC-SPH-0122", "the side is that of 15:14's hourly close against the 50-candle average; when the evening rule asks for the other side nothing is bought, also while the evening trade is off; without its word a put",
          (M.ix[("S", d1)][359, 3] > e) and gone == [] and alone == [] and x2.weekend["trend"] == x3.weekend["trend"] == "put" and x2.weekend["said"] == "no" and "other side" in x2.weekend["why"]
          and "other side" in x3.weekend["why"] and dn == [("buy", "weekend", 1, .006)], (gone, alone, dn, x2.weekend, x3.weekend))
    lone, x5 = night(evening_on=False)
    off, x6 = night(weekend_on=False)
    end, x7 = night(ed=(False, "the contract ends before the next session"))
    none, x8 = night(evening_on=False, weekend_on=False)
    check("TC-SPH-0123", "the four switches: without the evening trade the weekend trade goes on, without the weekend trade the evening trade is taken before a break too; on the contract's last day neither",
          lone == [("buy", "weekend", 0, .006)] and off == [("buy", "evening", 0, .005)] and end == [] and "contract" in x7.weekend["why"] and none == [] and x8.weekend["said"] is None, (lone, off, end, x7.weekend))
    late_, x9 = night(until=359)
    check("TC-SPH-0124", "nothing after 15:14 is read: the same side while the rest of the day is not there yet, and 15:15 on changes nothing",
          core.hourly_trend(M.prior(d1)["S"] + [core.seen_until(M.ix[("S", d1)], 359)], CFG) == core.hourly_trend(M.prior(d1)["S"] + [np.where(np.arange(375)[:, None] <= 359, M.ix[("S", d1)], np.nan)], CFG) == 1
          and x1.day("S", 359)[360:].size and np.isnan(x1.day("S", 359)[360:]).all())
    L = day()
    L.bought("break", 0, 100, 100.0, 101)
    r1 = acts(L, 359, [("weekend", 0)])
    L.bought("evening", 0, 359, 100.0, 360, carried=True)
    r2 = acts(L, 359, [("weekend", 0)])
    L.bought("weekend", 0, 359, 100.0, 360)
    r3 = acts(L, 359, [("evening", 0)])
    L = day()
    L.losing.update({"weekend": 5, "evening": 5})
    L.sold_m = 359
    check("TC-SPH-0125", "the weekend trade makes room like the evening trade, never in place of a held weekend or evening option; it knows no count of losing trades and no minute of a sale",
          r1 == [("sell", "MAKE_ROOM"), ("buy", "weekend")] and r2 == [] and r3 == [] and acts(L, 359, [("weekend", 1)]) == [("buy", "weekend")], (r1, r2, r3))
    pr3 = {ix: [z.copy() for z in v] for ix, v in M.prior(d1).items()}
    got = {}
    for name, k in (("up", 1.3), ("down", -1.3), ("little", 1.1)):
        q = {**pr3, "S": [z.copy() for z in pr3["S"]]}
        q["S"][-1][NB - 1, 3] = q["S"][-2][NB - 1, 3] + k * core.usual_range(q["S"])
        x = LiveDay(CFG, q)
        x.ready = True
        got[name] = (x.no_side, [acts(x, 60, [(leg, s)]) != [] for leg in ("morning", "break") for s in (0, 1)], [acts(x, 359, [(leg, s)]) != [] for leg in core.NIGHTS for s in (0, 1)],
                     any("usual day ranges" in t and "yesterday" in t for _, t in x.seen))
    check("TC-SPH-0126", "after a session that closed 1.3 usual ranges up no morning or break put, after one down no call, after 1.1 both; the weekend and the evening trade are not asked; it says why",
          got == {"up": (1, [True, False, True, False], [True] * 4, True), "down": (0, [False, True, False, True], [True] * 4, True), "little": (None, [True] * 4, [True] * 4, False)}, got)
    x = LiveDay(dict(CFG, yesterday_max=0), {**pr3, "S": [*pr3["S"][:-1], pr3["S"][-1] + 5000.0]})
    y = LiveDay(CFG, {ix: [] for ix in INDEXES}, gap_days=None)
    check("TC-SPH-0127", "0 switches the yesterday rule off; a day without any history or without a known next session has no side barred and is no weekend night",
          x.no_side is None and x.moved > 5 and (y.no_side, y.moved, y.night) == (None, None, False), (x.no_side, x.moved, y.no_side, y.moved, y.night))
    x = LiveDay(CFG, pr, gap_days=3)
    x.switches({"weekend_on": False, "evening_on": True})
    check("TC-SPH-0128", "the switch of the weekend trade is read again every minute like the three others", not x.legs["weekend"]["on"] and x.legs["evening"]["on"] and (x.switches({"weekend_on": True}) or x.legs["weekend"]["on"]))
    got = {g: night(shift=3000.0, gone=g) for g in (("B",), ("N",), ("N", "B"))}
    calm, x10 = night(gone=("B",))
    check("TC-SPH-0129", "before a break an index that is not known is left out, as in the backtest: the others alone can still ask for the other side, and it is said; the same side is bought; on an ordinary night no evening trade",
          all(a == [] and "other side" in y.weekend["why"] and any("is not known, the evening rule goes by the others" in t for _, t in y.seen) for a, y in got.values()) and calm == yes
          and night(gap=1, gone=("B",))[0] == [] and not any("not known" in t for _, t in x1.seen), ({g: (a, y.weekend, y.evening) for g, (a, y) in got.items()}, calm, x10.weekend))
    dear, x11 = night(shift=3000.0, dear=.01)
    check("TC-SPH-0130", "the evening rule's price check counts here too: when the options are already priced for the move it asks for nothing, and the weekend trade is taken",
          dear == [("buy", "weekend", 1, .006)] and "priced" in x11.evening["why"], (dear, x11.weekend, x11.evening))
    low, x12 = night(evening_move=99.0, last=e - 400)
    check("TC-SPH-0131", "the close of 15:14 itself is the last hourly close: with that one minute under the average it is a put", low == [("buy", "weekend", 1, .006)] and x12.weekend["trend"] == "put"
          and night(evening_move=99.0)[0] == yes, (low, x12.weekend))
    x = LiveDay(CFG, pr, evening_day=(False, "the contract ends before the next session"), gap_days=1)
    was = (x.night, x.evening_day, x.evening["why"], x.weekend["days"])
    x.ahead(3, (True, ""))
    check("TC-SPH-0132", "the next session can change during the day: the kind of the night, the days and the reasons are those of now", was == (False, False, "the contract ends before the next session", 1)
          and (x.night, x.evening_day, x.evening["why"], x.weekend["night"], x.weekend["days"], x.weekend["why"]) == (True, True, None, True, 3, None), (was, x.weekend, x.evening))
    # ── SNX_WEEKEND_20261229 ── END

    X = core.gauge({ix: M.lines(ix, d1) for ix in INDEXES}, M.past(d1))
    ev = [m for m, s in core.break_signals(M.ix[("S", d1)], X, CFG)]
    got = {}
    for sh in (0, 1, 2, 3):
        y = LiveDay(dict(CFG, morning_on=False, evening_on=False), pr)
        for m in range(ev[0] + 1):
            y.add("S", m, M.ix[("S", d1)][m])
        y.shaky = {ev[0] - sh} if sh < 3 else set()
        got[sh] = [z["leg"] for z in y.step(ev[0], float(X[ev[0]]))]
    check("TC-SPH-0119", "no range break in a minute without option prices, nor in the two after it", got == {0: [], 1: [], 2: [], 3: ["break"]}, (ev, got))

    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
