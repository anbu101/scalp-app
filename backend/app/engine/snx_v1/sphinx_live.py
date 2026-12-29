# backend/app/engine/snx_v1/sphinx_live.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": one live session, decided minute by minute.
"""SNX_V1 "Sphinx" - one live session (pure: no broker, no clock, no app).

Chain    one index's option chain of today as it comes in: what one Kite answer said at the end of every minute, and
         finished candles for the minutes nobody asked (09:15 to 09:20, everything before a restart, a minute whose answer
         never came). lines() gives it to sphinx_core.chain_lines in the form the backtest uses.
LiveDay  the index minutes of today and the rules: step(m) is called when minute m has completed (at the start of minute
         m + 1) and says what to do now. Every rule is a function of sphinx_core; nothing is decided a second way here.

Timing against the backtest (it buys at the open of minute m + 1, LIVE_FILL_20261229; its older way at that minute's close): the engine buys at the price of the moment a
few seconds after minute m closed, and sells a timed exit when the minute before it has closed."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from app.engine.snx_v1 import sphinx_core as core
from app.engine.snx_v1.sphinx_core import BASE_M, INDEXES, NB, STEP, mm

EACH, REACH = 14, 12               # strikes kept each side of the index; more are added when fewer than 12 are left on a side.
                                   # The rules read ten: a new strike has two minutes' room to be read before it counts
MIN_OI = 15                        # an index counts as "with open interest" from so many calls and so many puts on
SAY_LEG = {"weekend": "Weekend trade", "evening": "Evening trade", "morning": "Morning breakout", "break": "Range break"}
SAY_SIDE = ("call", "put")


def carried_out(leg: str, rules: Dict[str, dict]) -> int:
    """── SNX_WEEKEND_20261229 ── The minute an option of an earlier session is sold at: the weekend option 09:20, the evening
    option 09:16, and at 09:16 too a morning or break option, which should not be there any more."""
    return rules[leg if leg in core.NIGHTS else "evening"]["out"]


def due(leg: str, carried: bool, m: int, rules: Dict[str, dict]) -> Optional[str]:
    """The timed sale of an option, when the session clock stands in minute m (the minute before has closed): "TIME",
    "NEXT_MORNING", or None. carried = bought in an earlier session. rules = sphinx_core.leg_rules."""
    if carried:
        return None if m < carried_out(leg, rules) else ("NEXT_MORNING" if leg in core.NIGHTS else "TIME")
    return "TIME" if leg not in core.NIGHTS and m >= rules[leg]["out"] else None


class Chain:
    def __init__(self, ix: str, expiry, listed: Dict[Tuple[float, int], dict]):
        self.ix, self.step, self.expiry, self.listed = ix, STEP[ix], expiry, listed
        self.K: List[float] = []
        self.close = np.full((0, 2, NB), np.nan)
        self.vol = np.full((0, 2, NB), np.nan)       # units of the minute, NaN = not known
        self.exact = np.zeros((0, 2, NB), bool)      # vol is this minute's own (not two minutes together)
        self.oi = np.full((0, 2, NB), np.nan)
        self.ixc = np.full(NB, np.nan)               # the index at the end of the minute, out of the same answer
        self.snap = np.zeros(NB, bool)               # minutes an answer came for
        self.cov = np.zeros(NB, bool)                # minutes read from finished candles
        self.oi_seen = (0, 0)                        # calls, puts with open interest in the last answer
        self.day_vol: Dict[Tuple[float, int], Tuple[int, int]] = {}     # (minute, day volume) of the answer before
        self.filled: Dict[Tuple[float, int], int] = {}                  # last minute read from candles (-1 = none came)
        self.got = 0                                 # contracts whose candles came
        self.loaded = False                          # the first reading of candles is done

    # ---------------------------------------------------------------- which strikes
    def around(self, px: float) -> List[Tuple[float, int]]:
        """Keep EACH strikes each side of px; when fewer than REACH are left on a side, EACH again. -> the new (strike, side)."""
        a, s = core.nearest(px, self.step), self.step
        if self.K and self.K[0] <= a - REACH * s and self.K[-1] >= a + REACH * s:
            return []
        lo, hi = a - EACH * s, a + EACH * s
        if self.K:
            lo, hi = min(lo, self.K[0]), max(hi, self.K[-1])
        have = set(self.K)
        want = sorted({k for k, _ in self.listed if lo <= k <= hi} - have)
        if not want:
            return []
        K = sorted(have | set(want))
        old = [self.K.index(k) if k in have else None for k in K]
        for name, blank in (("close", np.nan), ("vol", np.nan), ("oi", np.nan), ("exact", False)):
            A = getattr(self, name)
            B = np.full((len(K), 2, NB), blank, dtype=A.dtype)
            for i, j in enumerate(old):
                if j is not None:
                    B[i] = A[j]
            setattr(self, name, B)
        self.K = K
        return [(k, s_) for k in want for s_ in (0, 1) if (k, s_) in self.listed]

    def contracts(self) -> List[Tuple[Tuple[float, int], dict]]:
        return [((k, s), self.listed[(k, s)]) for k in self.K for s in (0, 1) if (k, s) in self.listed]

    # ---------------------------------------------------------------- what came in
    def take(self, m: int, said: Dict[Tuple[float, int], Tuple[Optional[float], Optional[int], Optional[float]]],
             index_px: float) -> Tuple[int, int, int]:
        """One Kite answer read at the end of minute m: {(strike, side): (last price or None, day volume or None, open
        interest or None)} and the index out of the same answer. -> contracts with a price, with units, with open interest."""
        n = [0, 0, 0]
        oi_side = [0, 0]
        at = {k: i for i, k in enumerate(self.K)}
        for (k, s), (px, dv, oi) in said.items():
            i = at.get(k)
            if i is None:
                continue
            if px is not None and px > 0:
                self.close[i, s, m] = px
                n[0] += 1
            if dv is not None:
                b = self.day_vol.get((k, s))
                if b is not None and b[0] < m:
                    self.vol[i, s, m] = max(0, dv - b[1])
                    self.exact[i, s, m] = b[0] == m - 1
                    n[1] += 1
                self.day_vol[(k, s)] = (m, dv)
            if oi is not None and oi > 0 and px is not None:
                self.oi[i, s, m] = oi
                oi_side[s] += 1
                n[2] += 1
        self.ixc[m] = float(index_px)
        self.snap[m] = True
        self.oi_seen = (oi_side[0], oi_side[1])
        return n[0], n[1], n[2]

    def candles(self, key: Tuple[float, int], rows: Dict[int, tuple], upto: int) -> None:
        """The finished candles of one contract, minutes 0..upto (o, h, l, c, volume, open interest). An answer's price
        stays (it belongs to its index price); units come from the candle, which is the minute's own number."""
        if key[0] not in self.K:
            return
        i, s = self.K.index(key[0]), key[1]
        for m in range(0, upto + 1):
            r = rows.get(m)
            if r is None:
                if not self.exact[i, s, m]:
                    self.vol[i, s, m], self.exact[i, s, m] = 0.0, True
                continue
            if not self.snap[m] or not np.isfinite(self.close[i, s, m]):
                self.close[i, s, m] = r[3]
            self.vol[i, s, m], self.exact[i, s, m] = float(r[4]), True
            if r[5] and r[5] > 0 and not np.isfinite(self.oi[i, s, m]):
                self.oi[i, s, m] = float(r[5])
        self.filled[key] = max(upto, self.filled.get(key, -1))
        if rows:
            self.got += 1

    def index_minutes(self, closes: Dict[int, float]) -> None:
        for m, c in closes.items():
            if not self.snap[m]:
                self.ixc[m] = float(c)

    def covered(self, upto: int) -> None:
        """Every contract's candles up to `upto` were asked for: minutes without an answer are known now, when candles came
        for most contracts and for the index."""
        n = len(self.contracts())
        ok = sum(1 for v in self.filled.values() if v >= upto) * 2 >= n > 0
        if ok:
            self.cov[:upto + 1] |= np.isfinite(self.ixc[:upto + 1])
        self.loaded = True

    def known(self) -> np.ndarray:
        return self.snap | self.cov

    def missed(self, upto: int) -> List[int]:
        k = self.known()
        return [m for m in range(0, upto + 1) if not k[m]]

    def has_oi(self) -> bool:
        """Open interest counts only while it really comes: 15 calls and 15 puts in the last answer (or in the candles while
        there is no answer yet). A chain that stopped sending it would read as "nobody added anything"."""
        if self.snap.any():
            return min(self.oi_seen) >= MIN_OI
        seen = np.isfinite(self.oi).any(-1)
        return bool(len(self.K)) and int(seen[:, 0].sum()) >= MIN_OI and int(seen[:, 1].sum()) >= MIN_OI

    # ---------------------------------------------------------------- what the rules read
    def quote(self, strike: float, side: int, m: int) -> Optional[Tuple[float, float]]:
        """(price, units) of minute m, None when either is not known."""
        if strike not in self.K:
            return None
        i = self.K.index(strike)
        px, v = self.close[i, side, m], self.vol[i, side, m]
        return (float(px), float(v)) if np.isfinite(px) and np.isfinite(v) and self.exact[i, side, m] else None

    def lines(self, upto: int, ur: Optional[float]) -> Optional[dict]:
        """sphinx_core.chain_lines of today up to and including minute `upto`; None while the chain cannot be read."""
        kn = self.known() & np.isfinite(self.ixc)
        kn[upto + 1:] = False
        if not self.K or not ur or not kn.any() or not self.loaded:
            return None
        close, oi, ix = self.close, self.oi, core.carry(np.where(kn, self.ixc, np.nan))
        first = int(np.flatnonzero(kn)[0])
        if first > 0:
            # nothing is known before `first`: those minutes stand flat at it, so that they never count as "no stretch"
            close = close.copy()
            close[:, :, :first] = close[:, :, first:first + 1]
            ix[:first] = ix[first]
        base = np.isfinite(core.carry(np.where(oi[:, :, :BASE_M + 1] > 0, oi[:, :, :BASE_M + 1], np.nan))[:, :, -1])
        if min(int(base[:, 0].sum()), int(base[:, 1].sum())) < MIN_OI or not self.has_oi():
            oi = np.full_like(oi, np.nan)                     # no 09:20 to count from, or none now: no reading of c, never "nothing added"
        missed = [m for m in range(first, upto + 1) if not kn[m]]
        return core.chain_lines(np.array(self.K), close, self.vol, oi, ix, ur, self.step, upto=upto, missed=missed)


class LiveDay:
    """cfg = the flat settings (sphinx_core.FLAT_DEFAULTS). prior = {"S" | "N" | "B": the index days before today, oldest
    first} as core.index_day gives them (usual ranges, yesterday, warm-up). evening_day = (may an option be held to the next
    session, else why not); gap_days = calendar days to the next session."""

    def __init__(self, cfg: dict, prior: Dict[str, Sequence[np.ndarray]], *, evening_day: Tuple[bool, str] = (True, ""),
                 gap_days: Optional[int] = 1):
        self.cfg = dict(core.FLAT_DEFAULTS, **(cfg or {}))
        self.prior = {ix: list(prior.get(ix) or []) for ix in INDEXES}
        self.ur = {ix: core.usual_range(self.prior[ix]) for ix in INDEXES}
        self.lv = core.day_levels(self.prior["S"][-1]) if self.prior["S"] else None
        self.legs = core.leg_rules(self.cfg)
        self.rows: Dict[str, Dict[int, tuple]] = {ix: {} for ix in INDEXES}
        self.X = np.full(NB, np.nan)                 # the gauge as it was read when each minute was decided
        self.shaky: Set[int] = set()                 # minutes whose option prices never came: no range break then or in the next two
        self.hold: Optional[dict] = None
        self.losing = {leg: 0 for leg in core.LEGS}
        self.sold_m = -1                             # the minute of the last sale: a signal of that minute is gone
        self.last = -1
        self.signals: List[dict] = []
        self.seen: List[Tuple[int, str]] = []
        self.ahead(gap_days, evening_day)
        # ── SNX_WEEKEND_20261229 ── the side no morning or break trade takes today
        c = [float(d[NB - 1, 3]) for d in self.prior["S"][-2:]]
        self.moved = core.yesterday_move(c[1], c[0], self.ur["S"]) if len(c) == 2 else None
        self.no_side = core.blocked_side(self.moved, self.cfg)

    def ahead(self, gap_days: Optional[int], evening_day: Tuple[bool, str]) -> None:
        """── SNX_WEEKEND_20261229 ── The next session as it is known now: is today the last one before a break?"""
        self.evening_day, self.evening_why = evening_day
        self.night = core.weekend_night(gap_days, self.cfg)
        self.evening: Dict[str, object] = {"moves": None, "mean": None, "now": None, "usual": None, "said": None,
                                           "why": None if evening_day[0] else evening_day[1]}
        self.weekend: Dict[str, object] = {"night": self.night, "days": gap_days, "trend": None, "said": None,
                                           "why": evening_day[1] if self.night and not evening_day[0] else None}

    # ---------------------------------------------------------------- input
    def add(self, ix: str, m: int, ohlc) -> None:
        if 0 <= m < NB and ohlc is not None:
            self.rows[ix][int(m)] = tuple(float(v) for v in ohlc[:4])

    def day(self, ix: str, upto: int) -> Optional[np.ndarray]:
        return core.index_day(self.rows[ix], upto)

    def switches(self, flat: dict) -> None:
        """The four switches of Settings, read again every minute."""
        for k in ("weekend_on", "evening_on", "morning_on", "break_on"):
            if k in flat:
                self.cfg[k] = bool(flat[k])
        self.legs = core.leg_rules(self.cfg)

    # ---------------------------------------------------------------- fills
    def bought(self, leg: str, side: int, sig: int, price: float, minute: int, carried: bool = False) -> dict:
        r, px = self.legs[leg], float(price)
        self.hold = {"leg": leg, "side": side, "sig": int(sig), "entry": px, "minute": int(minute), "carried": bool(carried),
                     "stop": px * (1 - r["stop"]) if r["stop"] else None,
                     "target": px * (1 + r["target"]) if r["target"] else None, "out": r["out"]}
        return self.hold

    def sold(self, net: Optional[float], m: int) -> None:
        h, self.hold = self.hold, None
        self.sold_m = max(self.sold_m, int(m))
        if h is not None and net is not None and float(net) < 0 and not h["carried"]:
            self.losing[h["leg"]] = self.losing.get(h["leg"], 0) + 1

    # ---------------------------------------------------------------- the decision
    def marks(self, m: int) -> Tuple[Set[int], Set[int]]:
        d = self.day("S", m)
        if d is None or self.lv is None:
            return set(), set()
        return core.morning_marks(self.prior["S"] + [d], [None] * len(self.prior["S"]) + [self.lv], self.cfg)[-1]

    def step(self, m: int, x: float = float("nan"), late_p: Optional[np.ndarray] = None,
             before: Sequence[Tuple[int, Optional[float]]] = (), left: int = -1) -> List[dict]:
        """Minute m has completed (its Sensex candle is in; at 15:14 also those of NIFTY and BankNifty). x = the gauge at m.
        For the weekend and the evening trade: late_p = today's price line (chain_lines "p") of the Sensex chain, before = what
        core.price_usual wants, left = sessions left to the expiry. -> what to do now, sales first:
          {"do": "sell", "why": "MAKE_ROOM"}
          {"do": "buy", "leg", "side", "sig", "spot", "cap"}   try them in order, stop at the first that is bought."""
        self.last = m
        self.X[m] = x
        d = self.day("S", m)
        if d is None or self.lv is None:
            return []
        cand: List[Tuple[str, int]] = []
        if m == mm(self.cfg["evening_read"]):
            side = self._evening(m, late_p, before, left)
            if self.night and self.legs["weekend"]["on"]:            # ── SNX_WEEKEND_20261229 ── the weekend trade in its place
                side = self._weekend(m, d, side)
                if side is not None:
                    cand.append(("weekend", side))
            elif side is not None:
                cand.append(("evening", side))
        if self.legs["morning"]["on"] and m <= mm(self.cfg["morning_until"]):
            up, dn = self.marks(m)
            cand += [("morning", s) for q, s in core.morning_signals(up, dn, self.lv, self.ur["S"], self.cfg) if q == m]
        if self.legs["break"]["on"] and mm(self.cfg["break_from"]) <= m <= mm(self.cfg["break_until"]):
            for q, s in core.break_events(d, self.cfg, upto=m):
                if q != m:
                    continue
                if any(z in self.shaky for z in (m, m - 1, m - 2)):
                    self._see(m, f"Range break {'up' if s == 0 else 'down'}: the option prices of the last minutes are "
                                 "incomplete - not taken")
                elif core.gauge_agrees(x, s, self.cfg):
                    cand.append(("break", s))
                else:
                    self._see(m, f"Range break {'up' if s == 0 else 'down'}: the gauge is "
                                 f"{f'at {x:+.2f}' if np.isfinite(x) else 'not known'}, the options do not agree")
        return self._orders(m, float(d[m, 3]), cand)

    def _orders(self, m: int, spot: float, cand: List[Tuple[str, int]]) -> List[dict]:
        acts: List[dict] = []
        room = self.hold is None
        for leg, side in cand:
            say, night = f"{SAY_LEG[leg]}, {SAY_SIDE[side]}", leg in core.NIGHTS
            self.signals.append({"leg": leg, "side": side, "m": m, "done": False})
            if not night and side == self.no_side:                   # ── SNX_WEEKEND_20261229 ── the yesterday rule
                self._see(m, f"{say}: signal - not taken, Sensex closed {abs(self.moved):.1f} usual day ranges "
                             f"{'up' if self.moved > 0 else 'down'} yesterday")
                continue
            if not room:
                if night and self.hold is not None and not self.hold["carried"] and self.hold["leg"] not in core.NIGHTS:
                    acts.append({"do": "sell", "why": "MAKE_ROOM"})
                    self._see(m, f"{say}: signal; the {SAY_LEG[self.hold['leg']].lower()} is sold first")
                    room = True
                else:
                    self._see(m, f"{say}: signal while a trade is open - one trade at a time")
                    continue
            elif m <= self.sold_m and not night:
                self._see(m, f"{say}: signal in the minute of a sale - not taken")
                continue
            if not night and 0 < int(self.cfg["max_losing"]) <= self.losing.get(leg, 0):
                self._see(m, f"{say}: signal after {self.losing[leg]} losing trades of this kind today - no more of them")
                continue
            acts.append({"do": "buy", "leg": leg, "side": side, "sig": m, "spot": spot, "cap": self.legs[leg]["cap"] * spot})
            self._see(m, f"{say}: signal")
        return acts

    def moves(self, m: int) -> Dict[str, Optional[float]]:
        """None for an index whose candles stopped more than 3 minutes ago: its price of 09:24 is not today's move."""
        return {ix: core.evening_move(self.day(ix, m), self.ur[ix], self.cfg) if max(self.rows[ix], default=-9) >= m - 3 else None
                for ix in INDEXES}

    def _weekend(self, m: int, d: np.ndarray, evening: Optional[int]) -> Optional[int]:
        """── SNX_WEEKEND_20261229 ── evening = the side the evening rule asks for tonight (see _evening)."""
        w, trend = self.weekend, core.hourly_trend(self.prior["S"] + [core.seen_until(d, m)], self.cfg)
        w["trend"], w["said"] = {1: "call", -1: "put"}.get(trend), "no"
        side, w["why"] = (None, self.evening_why) if not self.evening_day else core.weekend_side(trend, evening)
        if side is None:
            self._see(m, f"Weekend trade: no - {w['why']}")
        else:
            w["said"] = SAY_SIDE[side]
        return side

    def _evening(self, m, late_p, before, left) -> Optional[int]:
        """The side the evening rule asks for, None = none. On a weekend night the weekend trade asks for it too, also while the
        evening trade itself is switched off, and the evening trade is not bought; an index that is not known is then left out,
        as in the backtest: without it the rule could not object at all."""
        weekend = self.night and self.legs["weekend"]["on"]
        e, mv = self.evening, self.moves(m)
        e.update({"moves": {k: (None if v is None else round(v, 3)) for k, v in mv.items()}, "said": "no"})
        side, av = core.evening_side(list(mv.values()), self.cfg)
        e["mean"] = round(av, 3)
        now, usual = core.price_now(late_p), core.price_usual(before, left)
        e["now"], e["usual"] = now, usual
        kn = [v for v in mv.values() if v is not None]
        gone = "the move of " + " and ".join({"S": "Sensex", "N": "NIFTY", "B": "BankNifty"}[k] for k, v in mv.items() if v is None) + " is not known"
        if len(kn) < len(mv) and weekend:
            self._see(m, f"Weekend trade: {gone}, the evening rule goes by the others")
        if not kn or (len(kn) < len(mv) and not weekend):
            e["why"] = gone
        elif side is None:
            e["why"] = "the three indexes did not move the same way" if not (min(kn) > 0 or max(kn) < 0) \
                else "the move of the day is too small"
        elif bool(self.cfg["evening_price_check"]) and not core.price_ok(side, now, usual):
            e["why"] = "the options are already priced for more of it than usual"
        elif weekend:
            e["why"] = f"it says {SAY_SIDE[side]}; before a break the evening trade is not taken" if self.evening_day else self.evening_why
            return side
        elif not self.legs["evening"]["on"]:
            e["why"] = "switched off in Settings"
        elif not self.evening_day:
            e["why"] = self.evening_why
        else:
            e["said"], e["why"] = SAY_SIDE[side], None if now is not None and usual is not None else \
                "no comparison of the option prices, so both sides may be bought"
            return side
        if not weekend:
            self._see(m, f"Evening trade: no - {e['why']}")
        return None

    def _see(self, m: int, text: str) -> None:
        self.seen.append((m, text))
        del self.seen[:-40]
