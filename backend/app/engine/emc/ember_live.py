# backend/app/engine/emc/ember_live.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: one live session, decided minute by minute.
"""EMC_V1 "Ember" - one live session (pure: no broker, no clock, no app).

chain_lines   what an option chain of today says so far (sphinx_live.Chain, one Kite answer a minute), in the seven lines of ember_core.day_lines,
              which the backtest makes of the stored candles
whole         which minutes may be read: a reading looks back 45 minutes, so with more than two of them missing it is none
EmberDay      the index minutes of today and the rules: read(m) is called when minute m has completed and says which signals it gives,
              wants(m) which of them may be bought, leaves(m) why the open option has to go. Every rule is a function of ember_core;
              nothing is decided a second way here.

Timing against the backtest (it buys at the open of minute m + 1): the engine buys at the price of the moment a few seconds after minute m
closed, and sells what the rules sell a few seconds after the minute that says so."""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.engine.emc import ember_core as core
from app.engine.emc.ember_core import NB, SIDES
from app.engine.snx_v1.sphinx_live import Chain

SPAN, GAPS = 45, 2                 # the longest mean of a reading, and how many of its minutes may be missing
ENOUGH, OF_LAST = 9, 14            # so many of the last 14 sessions need their lines, else nothing is bought (a reading asks for 60 % of them)
SAY_WAY = {"pause": "Pause", "trend": "Trend", "turn": "Turn", "trap": "Trap", "morning": "Morning put"}
SAY_SIDE = ("call", "put")


def way(part: str, side: int) -> str:
    """"Trend, a put"; "Morning put" says it already."""
    return SAY_WAY[part] if part == "morning" else f"{SAY_WAY.get(part, part)}, a {SAY_SIDE[side]}"


def chain_lines(c: Chain, upto: int, first: Optional[float] = None) -> np.ndarray:
    """ember_core.day_lines of today up to and including minute `upto`. An answer has the last price of every option in every minute; one
    that did not trade in it is left out, as the stored candles have nothing there. first = the day's first index close, for a chain
    whose first minutes are not known."""
    still = c.exact & (c.vol == 0)
    ix = np.where(c.known(), c.ixc, np.nan)
    ix[upto + 1:] = np.nan
    return core.day_lines(np.array(c.K), np.where(still, np.nan, c.close), c.vol, np.where(still, np.nan, c.oi), ix, c.step, first=first)


def whole(c: Chain, upto: int) -> np.ndarray:
    """(375,) which minutes may be read: known themselves, and at most two of the 45 minutes up to them missing. After a start in the
    middle of the day that is none, until the candles of the minutes before are read."""
    there = c.known() & np.isfinite(c.ixc)
    ok = there & (core.window_sum((~there).astype(float), SPAN) <= GAPS)
    ok[upto + 1:] = False
    return ok


def ways(cfg: dict, ix: Optional[str], book: Optional[core.Book] = None) -> List[dict]:
    """The five ways in as the panel shows them. today = there is this way in on today's index; full = it had its trades of the day."""
    n = book.count if book is not None else {}
    out = []
    for p in core.PARTS:
        sides = (1,) if p in ("trap", "morning") else (0, 1)
        full = book is not None and all(book.full(p, s) for s in sides)
        out.append({"key": p, "name": SAY_WAY[p], "on": bool(cfg.get(f"{p}_on", True)), "today": ix != "S" or p in core.SENSEX_PARTS,
                    "taken": {SIDES[s]: n.get((p, s), 0) for s in (0, 1)}, "full": bool(full)})
    return out


class EmberDay:
    """ix = the index traded today. cfg = the flat settings (ember_core.FLAT_DEFAULTS). prior = its days before today, oldest first
    (ember_core.index_day). left = sessions left to the expiry of its contract."""

    def __init__(self, ix: str, cfg: dict, prior: Sequence[np.ndarray], left: int):
        self.ix, self.cfg = ix, dict(core.FLAT_DEFAULTS, **(cfg or {}))
        self.prior, self.left, self.parts = list(prior), int(left), core.parts_of(ix, self.cfg)
        self.averages = core.Averages()
        for x in self.prior:
            self.averages.close(x[:, 3])
        self.usual, self.known = core.Usual([]), 0
        self.rows: Dict[str, Dict[int, tuple]] = {i: {} for i in core.INDEXES}       # today's index minutes, of both
        self.d = core.Day(np.full((NB, 4), np.nan), self.prior, self.left, self.averages)
        self.quiet, self.loud, self.share = (np.full(NB, np.nan) for _ in range(3))
        self.book = core.Book(self.cfg)
        self.hold: Optional[dict] = None
        self.signals: List[dict] = []
        self.seen: List[Tuple[int, str]] = []
        self._said: Dict[str, int] = {}

    @property
    def u(self) -> float:
        """The usual day range in points."""
        return self.d.u

    @property
    def enough(self) -> bool:
        return self.known >= ENOUGH

    # ---------------------------------------------------------------- input
    def add(self, ix: str, m: int, ohlc) -> None:
        if 0 <= m < NB and ohlc is not None:
            self.rows[ix][int(m)] = tuple(float(v) for v in ohlc[:4])

    def history(self, past: Sequence[Optional[core.Session]]) -> None:
        """What the sessions before today said (ember_lines.past)."""
        self.usual = core.Usual(past)
        self.known = sum(p is not None for p in list(past)[-OF_LAST:])

    # ---------------------------------------------------------------- a minute has completed
    def read(self, m: int, lines: Optional[np.ndarray], ok: Optional[np.ndarray]) -> List[Tuple[str, int]]:
        """Minute m has completed: its index candle is in. lines = chain_lines up to it, ok = whole (both None: the chain is not read).
        -> the signals of minute m. All of the day is worked out again every time, so a minute that was filled in later counts."""
        X = core.index_day(self.rows[self.ix], m)
        if X is None:
            return []
        self.d = core.Day(X, self.prior, self.left, self.averages)
        if lines is None:
            self.quiet, self.loud, self.share = (np.full(NB, np.nan) for _ in range(3))
        else:
            t = core.Session(lines)
            self.quiet, self.loud, self.share = (np.where(ok, x, np.nan) for x in (self.usual.quiet(t), self.usual.loud(t), t.share))
        return core.signals(self.d, self.quiet, self.loud, self.share, self.cfg, self.parts, upto=m).get(m, [])

    def wants(self, m: int, found: Sequence[Tuple[str, int]]) -> List[Tuple[str, int]]:
        """The signals of minute m, written down. -> those that may be bought now, in the order to try them."""
        may, b = self.book.may(m, found), self.book
        for part, side in found:
            self._signal(part, side, m)
            if (part, side) not in may:
                self.see(m, f"{way(part, side)}: signal " + (
                    "while a trade is open, one trade at a time" if b.open else "after two losing trades, nothing more today" if b.done else
                    "in the minute of a sale, not taken" if m <= b.sold_m else f"again, it had its trade{'s' if part in ('trend', 'trap') else ''} of the day"))
        return may

    def _signal(self, part: str, side: int, m: int) -> None:
        """A signal that stands for some minutes is one signal."""
        s = self.standing(part, side)
        if s is not None and s["last"] == m - 1:
            s["last"] = m
        else:
            self.signals.append({"leg": part, "side": side, "m": m, "last": m, "done": False, "fails": 0})

    def standing(self, part: str, side: int) -> Optional[dict]:
        """The last signal of this way in and side: "m" its first minute, "last" its last one, "done" = it was bought, "fails" = buys that did not go through."""
        return next((s for s in reversed(self.signals) if s["leg"] == part and s["side"] == side), None)

    def see(self, m: int, text: str) -> None:
        """What the panel shows as last seen. The same words minute after minute are said once."""
        text = text[:1].upper() + text[1:]
        if self._said.get(text) != m - 1:
            self.seen.append((m, text))
        self._said[text] = m

    # ---------------------------------------------------------------- fills
    def bought(self, part: str, side: int, sig: int, price: float, minute: int, carried: bool = False) -> None:
        """carried = bought in an earlier session: it takes the place of a trade, and counts for nothing today. Said again of the same signal (the rest
        of a real order came in): the same trade, with its new price."""
        h = self.hold
        self.hold = {"leg": part, "side": side, "sig": int(sig), "entry": float(price), "minute": int(minute), "carried": bool(carried)}
        if h is not None and (h["leg"], h["side"], h["sig"]) == (part, side, sig):
            return
        if carried:
            self.book.open = True
            return
        self.book.bought(part, side)
        s = self.standing(part, side)
        if s is not None and s["m"] <= sig <= s["last"]:
            s["m"], s["done"] = int(sig), True

    def sold(self, net: Optional[float], minute: int) -> None:
        h, self.hold = self.hold, None
        self.book.sold(h["leg"] if h else core.PARTS[0], float(net) if h is not None and not h["carried"] and net is not None else 0.0, int(minute))

    def restore(self, trades: Sequence[Tuple[str, int, Optional[float], Optional[int]]], sold_m: int) -> None:
        """The day's book out of the trade book: (way in, side, what it made after charges, the minute it was sold in; None, None = still open), oldest
        first. sold_m = the minute of the last sale of the day, also of an option of an earlier session."""
        self.book = b = core.Book(self.cfg)
        for part, side, net, minute in trades:
            b.bought(part, side)
            if minute is not None:
                b.sold(part, float(net or 0.0), minute)
        b.open, b.sold_m = self.hold is not None, max(b.sold_m, int(sold_m))

    # ---------------------------------------------------------------- the way out
    def leaves(self, m: int) -> Optional[str]:
        """Why the open option has to go, read at the close of minute m (from the buying minute on); None = it stays. Its own stop and target
        work on touch and are the engine's."""
        h = self.hold
        if h is None or h["carried"] or m < h["minute"]:
            return None
        return core.leaves(h["leg"], h["side"], self.d, self.quiet, h["sig"], h["minute"], m, self.cfg)

    def out_by(self) -> int:
        """The minute by which the open option is sold, whatever the readings say."""
        h = self.hold or {"leg": core.PARTS[0], "minute": 0}
        return core.out_by(h["leg"], h["minute"], self.cfg)

    def levels(self) -> dict:
        """The index levels of the open option for the panel: at the signal, now, where it is sold against it and with it (None = no such level)."""
        out = {"index_in": None, "index_now": None, "index_stop": None, "index_target": None}
        rows, h = self.rows[self.ix], self.hold
        if rows:
            out["index_now"] = rows[max(rows)][3]
        if h is None or h["carried"] or h["sig"] not in rows:
            return out
        at, g, u = rows[h["sig"]][3], 1 - 2 * h["side"], self.u
        out["index_in"] = at
        if h["leg"] in ("pause", "trend"):
            out["index_stop"] = at - g * float(self.cfg["index_stop"]) * u if float(self.cfg["index_stop"]) > 0 else None
        elif h["leg"] == "trap":
            out["index_stop"], out["index_target"] = at - g * core.TRAP_LOSS * u, at + g * core.TRAP_GAIN * u
        return out
