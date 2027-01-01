#!/usr/bin/env python3
# backend/app/engine/emc/test_ember_live.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0180…0199
#
# EMC_V1 "Ember", Edition F, one live session without a clock and without a broker: what a chain of one answer a minute says against the
# stored candles of the same day, which minutes count, and EmberDay (what may be bought, why an option is sold) against ember_core.
# Here is also the made-up market the engine's suites trade on: Sphinx's (test_sphinx_live.Market) with three days of Ember's kind.
# Nothing is written, no network, no broker.
#
#   python3 backend/app/engine/emc/test_ember_live.py
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

if __name__ == "__main__":
    TMP = Path(tempfile.mkdtemp(prefix="ember_live_test_"))
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
    (TMP / "home").mkdir()
    for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
        os.environ.pop(_v, None)
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "backend"))

import numpy as np                                                               # noqa: E402

from app.engine.emc import ember_core as core                                    # noqa: E402
from app.engine.emc import ember_live as EV                                      # noqa: E402
from app.engine.emc.ember_core import NB, STEP, hm                               # noqa: E402
from app.engine.snx_v1 import test_sphinx_live as TL                             # noqa: E402
from app.engine.snx_v1.sphinx_live import Chain                                  # noqa: E402

FAILS = []
IXS = core.INDEXES


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1100]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


# ───────────────────────────── the made-up market ─────────────────────────────
# (minute, usual ranges above the last close): NIFTY's expiry day, Sensex's expiry day, the Friday two sessions before NIFTY's next one
TL.SHAPE.update({
    0: [(0, -.12), (20, .10), (60, .16), (110, -.40), (150, -.62), (190, -.30), (230, .20), (300, .10), (374, .15)],
    1: [(0, .05), (30, -.10), (80, .20), (120, .45), (170, .05), (225, -.35), (300, -.30), (374, -.20)],
    2: [(0, .25), (12, .40), (40, .05), (90, -.30), (140, .15), (200, .50), (260, .20), (374, .30)],
})


class EmberMarket(TL.Market):
    """35 sessions, 13 Nov 2026 to 1 Jan 2027. .live = Tue 29 Dec (NIFTY's contract ends), Thu 31 Dec (Sensex's ends), Fri 1 Jan (two sessions
    before NIFTY's next one ends)."""

    def __init__(self, seed: int = 7):
        self.days = TL.weekdays(date(2026, 11, 13), date(2027, 1, 1))
        self.live = [date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 1)]
        self.seed, self.ix, self._ch, self._ln = seed, {}, {}, {}
        last = dict(TL.LEVEL)
        for n, d in enumerate(self.days):
            for ix in IXS:
                self.ix[(ix, d)] = self._index(ix, n, self.live.index(d) if d in self.live else -9, last[ix])
                last[ix] = float(self.ix[(ix, d)][-1, 3])

    def lines(self, ix, d):
        """ember_core.day_lines of the stored candles of a day."""
        if (ix, d) not in self._ln:
            K, C, V, OI = self.traded(ix, d)
            self._ln[(ix, d)] = core.day_lines(K, C, V, OI, self.ix[(ix, d)][:, 3], STEP[ix])
        return self._ln[(ix, d)]

    def sessions(self, d):
        return self.days[:self.days.index(d)]

    def left(self, d, e):
        return core.sessions_left(d, e, self.sessions(d), lambda x: x.weekday() < 5 and x != TL.HOLIDAY)

    def past(self, ix, d):
        return [core.Session(self.lines(ix, x)) for x in self.sessions(d)[-core.BACK:]]

    def prior(self, ix, d):
        return [self.ix[(ix, x)] for x in self.sessions(d)]


def whole_day(M, ix, d, cfg, upto=NB - 1):
    """What ember_core says of the whole day at once, out of the stored candles. -> (Day, quiet, loud, share, signals)"""
    avg = core.Averages()
    for x in M.prior(ix, d):
        avg.close(x[:, 3])
    day = core.Day(M.ix[(ix, d)], M.prior(ix, d), M.left(d, M.expiry(ix, d)), avg)
    t, u = core.Session(M.lines(ix, d)), core.Usual(M.past(ix, d))
    q, l = u.quiet(t), u.loud(t)
    return day, q, l, t.share, core.signals(day, q, l, t.share, cfg, core.parts_of(ix, cfg), upto)


def answers(M, ix, d, minutes, c=None, first_base=True):
    """A Chain fed with one answer at the end of each of these minutes, as the engine feeds it."""
    K, O, H, L, C, V, OI = M.chain(ix, d)
    listed = {(float(k), s): {"sym": M.sym(ix, d, k, s), "token": i * 2 + s, "lot": TL.LOT[ix]} for i, k in enumerate(K) for s in (0, 1)}
    c = c or Chain(ix, M.expiry(ix, d), listed)
    at, ixc, cum = {float(k): i for i, k in enumerate(K)}, M.ix[(ix, d)][:, 3], np.cumsum(V, -1)
    for m in minutes:
        if not c.K:
            for px in (ixc[:m + 1].min(), ixc[:m + 1].max(), ixc[m]):
                c.around(float(px))
        if m < 3 and first_base:
            for key, _ in c.contracts():
                c.day_vol.setdefault(key, (-1, 0))
        said = {}
        for key, _ in c.contracts():
            i, s = at[key[0]], key[1]
            real = np.flatnonzero(V[i, s, :m + 1] > 0)
            said[key] = (float(C[i, s, real[-1]]), int(cum[i, s, m]), float(OI[i, s, real[-1]])) if len(real) else (None, 0, None)
        c.take(m, said, float(ixc[m]))
        c.around(float(ixc[m]))
    return c


def candles(M, ix, d, c, upto):
    """The finished candles of every contract of the chain, as the engine reads them after a gap."""
    K, O, H, L, C, V, OI = M.chain(ix, d)
    at = {float(k): i for i, k in enumerate(K)}
    for key, _ in c.contracts():
        i, s = at[key[0]], key[1]
        c.candles(key, {m: (O[i, s, m], H[i, s, m], L[i, s, m], C[i, s, m], V[i, s, m], OI[i, s, m]) for m in range(upto + 1) if V[i, s, m] > 0}, upto)
    c.index_minutes({m: float(M.ix[(ix, d)][m, 3]) for m in range(upto + 1)})
    c.covered(upto)


def off(a, b, tol=1e-9):
    """The minutes at which two readings are not the same."""
    x, y = np.asarray(a), np.asarray(b)
    same = (np.isnan(x) & np.isnan(y)) | (np.abs(x - y) <= tol)
    return [hm(m) for m in np.flatnonzero(~same.reshape(-1, NB).all(0))]


def main():
    M = EmberMarket()
    D1, D2, D3 = M.live
    cfg = dict(core.FLAT_DEFAULTS)
    check("TC-EMF-0180", "the made-up market has Ember's three kinds of days: NIFTY's expiry day, Sensex's expiry day, two sessions before NIFTY's",
          [(M.left(d, M.expiry("N", d)), M.left(d, M.expiry("S", d))) for d in M.live] == [(0, 2), (3, 0), (2, 4)], [(M.left(d, M.expiry("N", d)), M.left(d, M.expiry("S", d))) for d in M.live])

    print("what a chain says against the stored candles")
    bad = {}
    for ix, d in (("N", D1), ("S", D2), ("N", D3), ("S", D1)):
        c = answers(M, ix, d, range(NB))
        bad[(ix, str(d))] = off(EV.chain_lines(c, NB - 1), M.lines(ix, d))
        cut = EV.chain_lines(c, 200)
        bad[(ix, str(d), "cut")] = off(cut[:, :201], M.lines(ix, d)[:, :201]) if cut.shape[1] == 201 else off(np.c_[cut[:, :201], np.zeros((7, NB - 201))], np.c_[M.lines(ix, d)[:, :201], np.zeros((7, NB - 201))])
        bad[(ix, str(d), "after")] = np.isfinite(cut[:, 201:]).any() or None
    check("TC-EMF-0181", "one answer a minute with 14 strikes on each side gives the seven lines of the stored candles, minute by minute, for NIFTY and Sensex; nothing is known after the minute asked for",
          not any(bad.values()), {k: v for k, v in bad.items() if v})
    c = answers(M, "N", D1, range(120, 160), first_base=False)
    before = EV.whole(c, 159)
    candles(M, "N", D1, c, 159)
    lines = EV.chain_lines(c, 159, first=float(M.ix[("N", D1)][0, 3]))
    check("TC-EMF-0182", "the app was started at 11:15: no reading counts, although answers come; once the candles of the morning are read every minute counts and says what the stored candles say",
          not before.any() and EV.whole(c, 159)[:160].all() and not EV.whole(c, 159)[160:].any() and off(np.c_[lines[:, :160], np.zeros((7, NB - 160))], np.c_[M.lines("N", D1)[:, :160], np.zeros((7, NB - 160))]) == [],
          (int(before.sum()), off(np.c_[lines[:, :160], np.zeros((7, NB - 160))], np.c_[M.lines("N", D1)[:, :160], np.zeros((7, NB - 160))])[:8]))
    two = EV.whole(answers(M, "N", D1, [m for m in range(120) if m not in (60, 70)]), 119)
    three = EV.whole(answers(M, "N", D1, [m for m in range(140) if m not in (60, 70, 71)]), 139)
    check("TC-EMF-0183", "two minutes without an answer: only they have no reading. A third one within 45 minutes: no reading counts until the first of them is 45 minutes old",
          [m for m in range(120) if not two[m]] == [60, 70] and [m for m in range(140) if not three[m]] == [60, 70] + list(range(71, 105)), ([m for m in range(120) if not two[m]], [m for m in range(140) if not three[m]]))
    gap = answers(M, "N", D1, [m for m in range(140) if m not in range(60, 66)])
    candles(M, "N", D1, gap, 139)
    x = EV.chain_lines(gap, 139)
    check("TC-EMF-0184", "six minutes without an answer, read from the candles afterwards: the lines are those of the stored candles again", EV.whole(gap, 139)[:140].all()
          and off(np.c_[x[:, :140], np.zeros((7, NB - 140))], np.c_[M.lines("N", D1)[:, :140], np.zeros((7, NB - 140))]) == [], off(np.c_[x[:, :140], np.zeros((7, NB - 140))], np.c_[M.lines("N", D1)[:, :140], np.zeros((7, NB - 140))])[:8])

    print("the day, minute by minute")
    miss, found = {}, {}
    for ix, d in (("N", D1), ("S", D2), ("N", D3)):
        day = EV.EmberDay(ix, cfg, M.prior(ix, d), M.left(d, M.expiry(ix, d)))
        day.history(M.past(ix, d))
        c, want = answers(M, ix, d, []), whole_day(M, ix, d, cfg)
        q, l, got = np.full(NB, np.nan), np.full(NB, np.nan), {}
        for m in range(NB):
            answers(M, ix, d, [m], c)
            day.add(ix, m, M.ix[(ix, d)][m])
            sig = day.read(m, EV.chain_lines(c, m), EV.whole(c, m))
            q[m], l[m] = day.quiet[m], day.loud[m]
            if sig:
                got[m] = sig
        found[(ix, str(d))] = {hm(m): v for m, v in got.items()}
        miss[(ix, str(d))] = (off(q, want[1]), off(l, want[2]), {hm(m): (got.get(m), want[4].get(m)) for m in set(got) | set(want[4]) if got.get(m) != want[4].get(m)})
    check("TC-EMF-0185", f"both readings and every signal are ember_core's own of the whole day, asked minute by minute: {({k: len(v) for k, v in found.items()})}",
          all(v == ([], [], {}) for v in miss.values()) and sum(len(v) for v in found.values()) > 3, miss)

    day = EV.EmberDay("N", cfg, M.prior("N", D1), 0)
    past = M.past("N", D1)
    got = []
    for n in (8, 9):
        day.history([None] * (len(past) - n) + past[-n:])
        got.append((day.known, day.enough))
    day.history(past)
    check("TC-EMF-0186", "with lines of 8 of the last 14 sessions nothing may be bought, with 9 it may", got == [(8, False), (9, True)] and day.enough and day.known == 14, (got, day.known))

    print("what may be bought, and what is written down")
    day.add("N", 0, M.ix[("N", D1)][0])
    pause, trend, trap = ("pause", 0), ("trend", 1), ("trap", 1)
    a = [day.wants(m, [pause]) for m in (50, 51, 52)]
    day.bought("pause", 0, 52, 100.0, 53)
    b = [day.wants(m, [pause, trend]) for m in (53, 54)]
    day.sold(-10.0, 60)
    e = [day.wants(m, [pause, trend]) for m in (60, 61)]
    day.bought("trend", 1, 61, 100.0, 62)
    day.sold(-1.0, 70)
    f = day.wants(71, [trap])
    texts = [t for _, t in day.seen]
    check("TC-EMF-0187", "one trade at a time; the pause once a day on each side; nothing in the minute of a sale; two losing trades end the day; every signal that is not bought says why, once",
          a == [[pause]] * 3 and b == [[], []] and e == [[], [trend]] and f == [] and day.book.done
          and [t for t in texts if t.startswith("Pause, a call: signal while a trade is open")] == texts[:1] and sum("minute of a sale" in t for t in texts) == 2
          and sum("had its trade of the day" in t for t in texts) == 1 and texts[-1] == "Trap, a put: signal after two losing trades, nothing more today", (a, b, e, f, day.seen))
    check("TC-EMF-0188", "a signal that stands for some minutes is one signal, and says whether and when it was bought", [(s["leg"], s["side"], s["m"], s["done"]) for s in day.signals]
          == [("pause", 0, 52, True), ("trend", 1, 53, False), ("pause", 0, 60, False), ("trend", 1, 61, True), ("trap", 1, 71, False)], day.signals)
    said = {}
    for part, side in (("turn", 0), ("morning", 1), ("trend", 1), ("trap", 1)):
        day = EV.EmberDay("N", cfg, M.prior("N", D1), 0)
        for m in range(4, 4 + 8 * 3, 8):                       # its signal comes again after each sale, as when a reading that came in late moves it
            if day.wants(m, [(part, side)]):
                day.bought(part, side, m, 100.0, m + 1)
                day.sold(10.0, m + 3)
        said[part] = (sum(day.book.count.values()), [t for _, t in day.seen])
    check("TC-EMF-0194", "a signal that comes again after its trade was sold: turn and morning put are bought once a day, a trap twice, a trend three times; the words say so",
          said == {"turn": (1, ["Turn, a call: signal again, it had its trade of the day"] * 2), "morning": (1, ["Morning put: signal again, it had its trade of the day"] * 2),
                   "trend": (3, []), "trap": (2, ["Trap, a put: signal again, it had its trades of the day"])}, said)

    print("the way out")
    got = {}
    for part, side, move, minutes in (("pause", 0, -.31, 5), ("trend", 1, .31, 5), ("trap", 1, .21, 5), ("trap", 1, -.41, 5), ("trap", 1, 0., 90), ("turn", 0, -.6, 5), ("turn", 0, 0., 295)):
        day = EV.EmberDay("N", cfg, M.prior("N", D1), 0)
        for m in range(NB):
            v = 26000.0 + (move * day.u if m > 50 else 0.0)
            day.add("N", m, (v, v, v, v))
        day.bought(part, side, 50, 100.0, 51)
        why = None
        for m in range(50, NB):
            day.read(m, None, None)
            why = day.leaves(m)
            if why:
                break
        got[(part, move, minutes)] = (why, m - 50)
    check("TC-EMF-0189", "sold because the index went 0.3 usual day ranges against a pause or a trend, 0.2 against a trap, 0.4 with a trap, after 90 minutes, and at 15:01; the turn does not look at the index",
          got == {("pause", -.31, 5): ("INDEX_SL", 1), ("trend", .31, 5): ("INDEX_SL", 1), ("trap", .21, 5): ("INDEX_SL", 1), ("trap", -.41, 5): ("INDEX_TP", 1), ("trap", 0., 90): ("TIME", 91),
                  ("turn", -.6, 5): ("EOD", 295), ("turn", 0., 295): ("EOD", 295)}, got)
    day = EV.EmberDay("N", cfg, M.prior("N", D1), 0)
    for m in range(80):
        day.add("N", m, (26000.0, 26010.0, 25990.0, 26000.0 + m))
    day.read(79, None, None)
    lv = {}
    for part, side in (("pause", 0), ("trend", 1), ("trap", 1), ("turn", 0), ("morning", 1)):
        day.hold = None
        day.bought(part, side, 60, 100.0, 61)
        lv[part] = {k: None if v is None else round(v, 2) for k, v in day.levels().items()}, day.out_by()
        day.sold(1.0, 62)
    want = {"pause": ({"index_in": 26060.0, "index_now": 26079.0, "index_stop": round(26060 - .3 * day.u, 2), "index_target": None}, 346), "trend": ({"index_in": 26060.0, "index_now": 26079.0, "index_stop": round(26060 + .3 * day.u, 2), "index_target": None}, 346),
            "trap": ({"index_in": 26060.0, "index_now": 26079.0, "index_stop": round(26060 + .2 * day.u, 2), "index_target": round(26060 - .4 * day.u, 2)}, 152),
            **{k: ({"index_in": 26060.0, "index_now": 26079.0, "index_stop": None, "index_target": None}, 346) for k in ("turn", "morning")}}
    check("TC-EMF-0190", "the panel's levels of the index are the rules' own: 0.3 usual day ranges against a pause or a trend, 0.2 against and 0.4 with a trap, none for turn and morning; a trap is sold after 90 minutes, everything else by 15:01", lv == want, (lv, want))

    day.cfg = dict(cfg, index_stop=0)
    lv = []
    for part in ("pause", "trend", "trap"):
        day.bought(part, 1, 60, 100.0, 61)
        lv.append(day.levels()["index_stop"])
        day.sold(1.0, 62)
    check("TC-EMF-0292", "an index stop of 0 is none, for the panel too; a trap keeps its own", lv == [None, None, 26060 + .2 * day.u], lv)

    print("after a restart")
    day = EV.EmberDay("N", cfg, M.prior("N", D1), 0)
    day.restore([("pause", 0, -500.0, 60), ("trend", 1, 900.0, 90), ("trap", 1, None, None)], 95)
    w = {x["key"]: (x["taken"], x["full"]) for x in EV.ways(day.cfg, day.ix, day.book)}
    check("TC-EMF-0191", "the day's book comes back from the trade book: what each way in has taken, one losing trade, the last sale at 10:50",
          day.book.count == {("pause", 0): 1, ("trend", 1): 1, ("trap", 1): 1} and day.book.losing == {"pause": 1} and day.book.sold_m == 95 and not day.book.open
          and w["pause"] == ({"CE": 1, "PE": 0}, False) and w["trap"] == ({"CE": 0, "PE": 1}, False), (day.book.__dict__, w))
    day.restore([("pause", 0, -500.0, 60), ("pause", 1, -9.0, 80), ("trap", 1, 10.0, 90), ("trap", 1, 10.0, 99), ("morning", 1, 5.0, 100)], -1)
    w = {x["key"]: (x["on"], x["today"], x["full"]) for x in EV.ways(day.cfg, day.ix, day.book)}
    s = {x["key"]: (x["on"], x["today"]) for x in EV.ways(dict(cfg, trend_on=False), "S")}
    check("TC-EMF-0192", "a way in that had its trades of the day says so; on Sensex turn and trap do not exist; one that is off in Settings is off", day.book.done and w == {"pause": (True, True, True), "trend": (True, True, False),
          "turn": (True, True, False), "trap": (True, True, True), "morning": (True, True, True)} and s == {"pause": (True, True), "trend": (False, True), "turn": (True, False), "trap": (True, False), "morning": (True, True)}, (w, s))
    day = EV.EmberDay("S", cfg, M.prior("S", D2), 0)
    day.bought("trend", 0, -900, 100.0, -899, carried=True)
    x = day.wants(5, [("pause", 0)])
    day.sold(-700.0, 1)
    check("TC-EMF-0193", "an option of an earlier session is held: nothing is bought beside it, and its sale counts for nothing today", x == [] and day.book.count == {} and day.book.losing == {} and day.book.sold_m == 1 and day.wants(5, [("pause", 0)]) == [("pause", 0)],
          (x, day.book.__dict__))

    print("\n" + ("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
