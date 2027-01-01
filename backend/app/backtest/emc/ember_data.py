# backend/app/backtest/emc/ember_data.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: reads the stored candles of NIFTY and Sensex (read-only).
"""What the backtest and the history of the crowd readings (engine/emc/ember_lines.py) are made of: the same files, in the same
way, as Sphinx's (backtest/snx/sphinx_data.py: which file a day comes from, days this computer recorded itself, repairs of
broken candles). What Ember needs beyond that:
  * NIFTY options from 3 Aug 2020 on (Sphinx starts with Sensex's, 1 Aug 2023);
  * each index has its own list of sessions: days with 200 or more stored index minutes;
  * trading in the options of either index, NIFTY's gaps from the recorder included.
The NIFTY index history has to be put right first (corpus_sanitizer.ensure_corpus_sane, which the runner calls): days of
2020 to 2023 stood a minute early."""
from __future__ import annotations

import zlib
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple, Union

import numpy as np

from app.backtest.snx import sphinx_data as SD
from app.backtest.snx.sphinx_data import SIDES, WHOLE, epoch  # noqa: F401
from app.backtest.util import index_days as idd
from app.engine.emc import ember_core as core

NAMES = {"N": "NIFTY", "S": "SENSEX"}
WORDS = {"N": "NIFTY", "S": "Sensex"}
FIRST_DAY = {"N": date(2020, 8, 3), "S": SD.FIRST_DAY}      # weekly options are stored from here on
SEEN = 5000.0                              # units given to the candles of a day whose whole chain has none stored: a candle there means it traded


MARK_AT = (60, 240)                        # 10:15 and 13:15: where Stores.mark looks


def _minute_marks(f, expiry: str, ts: int) -> list:
    """The option candles of one minute in one file, whatever their order: [(close, units, open interest)] of calls and of puts."""
    if f.compact:
        g = f.groups.get(expiry) or {}
        return [sorted(f.conn.execute(f"SELECT COALESCE({SD._rupees('c')}, -1), COALESCE(volume, -1), COALESCE(oi, -1) FROM bt_c1m WHERE grp_id=? AND ts=?", (g[s], ts)).fetchall())
                if s in g else [] for s in SIDES]
    return [sorted(f.conn.execute("SELECT COALESCE(close, -1), COALESCE(volume, -1), COALESCE(oi, -1) FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts=? AND instrument_type=?",
                                  (f.und, expiry, ts, s)).fetchall()) for s in SIDES]


class Stores(SD.Stores):
    """The two histories beside one db_path. load() or load_back() first; then day by day."""

    def __init__(self, files, recorder, own=None):
        super().__init__(files, recorder, own)
        self.days: Dict[str, List[date]] = {ix: [] for ix in core.INDEXES}          # each index's own sessions, oldest first
        self.at: Dict[str, Dict[date, int]] = {ix: {} for ix in core.INDEXES}       # {session: its place in that list}

    def load(self, d0: date, d1: date) -> List[date]:
        """Read the index candles of all days from d0 to d1. -> every session of either index."""
        super().load(d0, d1)
        for ix in core.INDEXES:
            self.days[ix] = sorted(d for d, n in self._n[ix].items() if n >= core.MIN_CANDLES)
            self.at[ix] = {d: i for i, d in enumerate(self.days[ix])}
        return sorted({*self.days["N"], *self.days["S"]})

    def _take_recorded(self, ix: str, d0: date, d1: date, raw: dict) -> None:
        if self.own[ix] is not self.files[ix]:
            super()._take_recorded(ix, d0, d1, raw)
            return
        whole = idd.whole_days(self.own[ix].path)             # this computer has nothing but what it recorded itself
        self.recorded[ix] = {d for d in raw if d.isoformat() in whole}

    def load_back(self, upto: date, n: int) -> None:
        """At least the last n sessions of each index up to and including `upto`."""
        self.load(upto - timedelta(days=int((n + 1) * 1.55) + 20), upto)

    def chain_of(self, ix: str, d: date) -> Union[Tuple[str, str], str]:
        """(expiry, how many candles that day has) or, in words, why there is nothing to read."""
        if ix not in self.files:
            return f"no {WORDS[ix]} history"
        if d < FIRST_DAY[ix]:
            return f"before {FIRST_DAY[ix].day} {FIRST_DAY[ix]:%b %Y}"
        if self._last[ix].get(d, WHOLE) < WHOLE:
            return f"the stored day ends at {core.hm(self._last[ix][d])}"
        e = self.expiry(ix, d)
        if e is None:
            return "no contract stored"
        n, r = self._of(ix, d).count(e, d), 0
        if d in self.recorded.get(ix, ()):
            n, r = 0, n
        for f in self._more(ix, d):
            r = f.count(e, d)
        return (e, f"{n}+{r}") if n + r else "no option candles"

    def _more(self, ix: str, d: date) -> list:
        """The recorder's file, for the minutes the download does not have."""
        return [self.recorder] if ix == "N" and self.recorder is not None and d >= SD.RECORDER_FROM else []

    def mark(self, ix: str, d: date, expiry: str) -> str:
        """A short mark of what a day's chain holds: the prices, units and open interest of two minutes. A day that was stored again
        with other numbers has another one, also when it has as many candles as before."""
        got = [_minute_marks(f, expiry, epoch(d, m)) for f in (self._of(ix, d), *self._more(ix, d)) for m in MARK_AT]
        return f"{zlib.crc32(repr(got).encode()):08x}"

    def trade(self, ix: str, d: date, expiry: str, blind: bool) -> "Options":
        """The options of a day, for buying and selling. blind = its whole chain has no units stored."""
        more = self._more(ix, d)
        # Sensex's download holds candles beyond ten strikes on 356 days, many under a wrong strike: those do not count
        return Options([self._of(ix, d), *more], ix, d, expiry, self.index_day(ix, d)[:, 3], blind,
                       cut=ix == "S" and d not in self.recorded.get("S", ()))


class Options:
    """The weekly options of one index on one day. A trade needs one minute of a side and one option's day, so only that is read.
    Several files: of a minute that two of them have, the first counts."""

    def __init__(self, files: list, ix: str, d: date, expiry: str, spot: np.ndarray, blind: bool, cut: bool):
        self.files, self.ix, self.date, self.expiry, self.blind, self.cut = files, ix, d, expiry, blind, cut
        self.mid = core.STEP[ix] * np.rint(np.asarray(spot, float) / core.STEP[ix])      # the strike nearest to the index, minute by minute
        self._minute: Dict[Tuple[int, int], Dict[float, tuple]] = {}
        self._day: Dict[Tuple[float, int], SD.Option] = {}

    def _near(self, strike: float, m=slice(None)):
        return np.abs(strike - self.mid[m]) <= core.WINDOW * core.STEP[self.ix] + core.EPS

    def option(self, strike: float, side: int) -> SD.Option:
        """One option's day: arrays (375,) o h l c v, repaired; real = it traded in that minute."""
        k = (float(strike), side)
        if k not in self._day:
            by, name = {}, ""
            for f in self.files:
                rows, sym = f.strike_rows(self.expiry, side, strike, self.date)
                name = name or sym
                for m, *v in rows:
                    by.setdefault(int(m), v[:4] + [SEEN if self.blind else v[4]])
            x = SD.Option([(m, *v) for m, v in by.items()], name or f"{NAMES[self.ix]} {self.expiry} {int(strike)}{SIDES[side]}")
            if self.cut:
                x.real &= self._near(float(strike))
            self._day[k] = x
        return self._day[k]

    def quote(self, side: int, m: int) -> Callable[[float], Optional[Tuple[float, float]]]:
        """strike -> (close, units) of minute m when the option traded in it: what ember_core.pick_strike asks."""
        if (side, m) not in self._minute:
            by: Dict[float, tuple] = {}
            for f in self.files:
                for k, (c, v, _) in f.minute_rows(self.expiry, side, self.date, m).items():
                    if c is not None and (v > 0 or self.blind) and self._near(k, m):
                        by.setdefault(k, (float(c), SEEN if self.blind else float(v)))
            self._minute[(side, m)] = by
        return self._minute[(side, m)].get

    def nearest_close(self, strike: float, side: int, m: int) -> Optional[float]:
        """The close of the option nearest to this strike that traded in minute m (ember_core.worked_price)."""
        self.quote(side, m)
        by = self._minute[(side, m)]
        return by[min(by, key=lambda k: (abs(k - strike), k))][0] if by else None


def open_stores(db_path) -> Optional[Stores]:
    """What this machine has beside db_path (the app passes backtest/backtest.db); None when it has neither index."""
    s = SD.open_stores(db_path)
    if s is None:
        return None
    b = s.files.pop("B", None), s.own.pop("B", None)          # BankNifty is not read here
    for f in b:
        if f is not None:
            f.close()
    if "S" not in s.files:                                    # a computer without the Sensex download that records Sensex itself
        f = SD._file(idd.recorded_path(db_path, NAMES["S"]), NAMES["S"])
        if f is not None:
            s.files["S"] = s.own["S"] = f
    if not s.files:
        s.close()
        return None
    return Stores(s.files, s.recorder, s.own)
