# backend/app/backtest/snx/sphinx_data.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": reads the stored candles of Sensex, NIFTY and BankNifty (read-only).
"""What the backtest and the gauge's history (engine/snx_v1/sphinx_lines.py) are made of.

  S  Sensex index and weekly options          corpus/SENSEX.db
  N  NIFTY index and weekly options           backtest.db; its gaps from recorder/NIFTY.db (options from 1 Sep 2026)
  B  BankNifty index and monthly options      corpus/BANKNIFTY.db

and, for a Sensex or BankNifty day the download does not have, the candles this computer recorded itself (recorder/SENSEX.db,
recorder/BANKNIFTY.db; ── INDEX_RECORDER_20261229 ──): the options of days recorded whole only, one source a day, the download
goes first. All beside db_path. A file may be in the usual or in the smaller format (compact_store.py). In the smaller one a price that
is a whole number is paise, any other is rupees; both occur inside one day.

Repairs, part of the rules because results depend on them (study TD-386):
  * the NIFTY index is stamped a minute early on NIFTY_EARLY_DAYS: what stands at 09:15 there is the candle of 09:16 (its
    close is in the list). A day is moved a minute later only while that candle still stands at 09:15, so a store that was
    put right (TD-389) is never moved twice. (A missing 15:29 candle does not tell: on 34 of these 77 days the 15:30 print
    stands at 15:29.)
  * the BankNifty contracts stored under NOT_MONTHLY are not the monthly ones: those days are left out of the gauge.
  * a Sensex option candle above 20 rupees whose low is under 40 % of its body gets 90 % of the body's lower end as its
    low; a high over 2.5 times the body gets 110 % of its upper end.
Days, minutes and sides are those of sphinx_core: minute 0 = 09:15, side 0 = call, 1 = put."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union

import numpy as np

from app.backtest.util import compact_store as _cs
from app.backtest.util import index_days as _id
from app.backtest.util.day_source import dhan_chain_whole, open_ro
from app.engine.snx_v1 import sphinx_core as core

IST = timezone(timedelta(hours=5, minutes=30))
NAMES = {"S": "SENSEX", "N": "NIFTY", "B": "BANKNIFTY"}
WORDS = {"S": "Sensex", "N": "NIFTY", "B": "BankNifty"}
FIRST_DAY = date(2023, 8, 1)               # Sensex weekly options are whole from here on; no chain before it is read
RECORDER_FROM = date(2026, 9, 1)           # NIFTY options: gaps of the download come from the recorder
NOT_MONTHLY = frozenset(("2024-01-25", "2024-04-24"))
NOT_A_GAP = ("before 1 Aug 2023", "not the monthly contract")      # ── INDEX_RECORDER_20261229 ── chain_of: no download changes these
SIDES = ("CE", "PE")
BIG = 20.0                                 # rupees: smaller option candles are left as they are
WHOLE = core.mm("15:20")                   # a stored day that stops before this (a download in market hours) is not read yet

NIFTY_EARLY_DAYS: Dict[str, float] = {
    "2023-05-19": 18160.25, "2023-06-02": 18558.25, "2023-06-16": 18746.0, "2023-06-30": 19070.75, "2023-07-14": 19506.95,
    "2023-07-28": 19629.05, "2023-08-11": 19497.75, "2023-08-25": 19270.45, "2023-09-08": 19754.15, "2023-09-22": 19748.75,
    "2023-10-06": 19611.55, "2023-10-20": 19543.85, "2023-11-03": 19241.05, "2023-11-17": 19734.3, "2023-12-01": 20208.55,
    "2023-12-15": 21276.6, "2023-12-29": 21721.95, "2024-01-12": 21742.55, "2024-02-09": 21699.8, "2024-02-23": 22250.0,
    "2024-03-22": 21962.85, "2024-04-05": 22470.4, "2024-04-19": 21820.0, "2024-05-03": 22771.2, "2024-05-17": 22383.95,
    "2024-05-31": 22574.0, "2024-06-14": 23422.7, "2024-06-28": 24114.05, "2024-07-12": 24387.05, "2024-07-26": 24456.95,
    "2024-08-09": 24353.65, "2024-08-23": 24802.25, "2024-09-06": 25103.15, "2024-09-20": 25513.9, "2024-10-04": 25190.4,
    "2024-10-18": 24633.3, "2024-11-29": 23979.55, "2024-12-13": 24492.75, "2024-12-27": 23822.05, "2025-01-10": 23573.55,
    "2025-01-24": 23255.6, "2025-02-07": 23604.45, "2025-02-21": 22891.3, "2025-03-07": 22534.0, "2025-03-21": 23169.25,
    "2025-04-04": 23118.85, "2025-05-02": 24425.65, "2025-05-16": 25038.75, "2025-05-30": 24798.3, "2025-06-13": 24556.3,
    "2025-06-27": 25599.95, "2025-07-11": 25283.65, "2025-07-25": 24939.65, "2025-08-08": 24555.95, "2025-08-22": 25044.8,
    "2025-09-05": 24801.6, "2025-09-19": 25392.0, "2025-10-03": 24778.8, "2025-10-17": 25561.25, "2025-10-31": 25844.0,
    "2025-11-14": 25784.45, "2025-11-28": 26203.05, "2025-12-12": 25989.05, "2025-12-26": 26116.7, "2026-01-01": 26194.3,
    "2026-01-29": 25281.95, "2026-02-12": 25862.3, "2026-02-26": 25540.7, "2026-03-12": 23575.45, "2026-04-09": 23881.8,
    "2026-04-23": 24195.75, "2026-05-07": 24365.55, "2026-05-21": 23816.85, "2026-06-04": 23327.7, "2026-06-18": 24063.15,
    "2026-07-29": 24176.05, "2026-08-18": 24238.0}


def epoch(d: date, minute: int = 0) -> int:
    """Epoch seconds of a minute of the session (minute 0 = 09:15 IST)."""
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp()) + (core.OPEN_MIN + int(minute)) * 60


def minute_early(d: date, rows: Dict[int, tuple]) -> bool:
    """Is this NIFTY index day still stored a minute early? (its 09:16 candle stands at 09:15)"""
    v = NIFTY_EARLY_DAYS.get(d.isoformat())
    return v is not None and 0 in rows and abs(float(rows[0][3]) - v) < 0.011


class _File:
    """The candles of one underlying in one file, in either format."""

    def __init__(self, path: Path, underlying: str):
        self.path, self.und = Path(path), underlying
        self.conn = open_ro(path)
        self.compact = _cs.is_compact(self.conn)
        self.groups: Dict[str, Dict[str, int]] = {}
        self.spot: Optional[int] = None
        if self.compact:
            for gid, exp, typ in self.conn.execute("SELECT grp_id, expiry, instrument_type FROM bt_groups WHERE underlying=?", (underlying,)):
                if typ in SIDES:
                    self.groups.setdefault(str(exp)[:10], {})[typ] = int(gid)
                elif typ == "SPOT":
                    self.spot = int(gid)
            self.expiries = sorted(e for e, g in self.groups.items() if "CE" in g)
        else:
            self.expiries, last = [], ""
            while True:                                   # one index step each, however long the history is
                r = self.conn.execute("SELECT MIN(expiry) FROM backtest_candles_1m WHERE underlying=? AND expiry>?", (underlying, last)).fetchone()
                if r is None or not r[0]:
                    break
                last = r[0]
                self.expiries.append(str(last)[:10])
        self._names: Dict[int, Tuple[np.ndarray, np.ndarray, Dict[float, str]]] = {}

    def close(self) -> None:
        self.conn.close()

    def index_rows(self, d0: date, d1: date) -> Dict[date, Dict[int, tuple]]:
        """{day: {minute: (o, h, l, c)}}: every stored minute of those days, also before 09:15; of two rows in one minute
        the first counts."""
        if self.compact:
            if self.spot is None:
                return {}
            sql, a = "SELECT ts, " + ", ".join(_rupees(x) for x in "ohlc") + " FROM bt_c1m WHERE grp_id=? AND ts>=? AND ts<? ORDER BY ts", (self.spot,)
        else:
            sql, a = ("SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                      "AND ts>=? AND ts<? ORDER BY ts"), (self.und,)
        out: Dict[date, Dict[int, tuple]] = {}
        d, t0, by = None, 0, {}
        for ts, o, h, l, c in self.conn.execute(sql, (*a, epoch(d0) - 9 * 3600, epoch(d1) + 14 * 3600)):
            if d is None or not (0 <= ts - t0 < 86400):
                d = datetime.fromtimestamp(ts, IST).date()
                t0 = epoch(d) - core.OPEN_MIN * 60
                by = out.setdefault(d, {})
            m = (ts - t0) // 60 - core.OPEN_MIN
            if m not in by:
                by[m] = (o, h, l, c)
        return out

    def _group(self, gid: int) -> Tuple[np.ndarray, np.ndarray, Dict[float, str]]:
        """(contract numbers sorted, their strikes, {strike: trading symbol}) of one expiry and side."""
        if not self._names:
            by: Dict[int, list] = {}
            for g, cid, k, sym in self.conn.execute("SELECT grp_id, contract_id, strike, tradingsymbol FROM bt_contracts ORDER BY contract_id"):
                by.setdefault(int(g), []).append((cid, float(k), sym))
            self._names = {g: (np.array([x[0] for x in v]), np.array([x[1] for x in v]), {x[1]: x[2] for x in v}) for g, v in by.items()}
        return self._names[gid]

    def count(self, expiry: str, d: date) -> int:
        """How many option candles of this expiry the day has (index steps only)."""
        lo, hi = epoch(d), epoch(d, core.NB)
        if self.compact:
            return sum(self.conn.execute("SELECT COUNT(*) FROM bt_c1m WHERE grp_id=? AND ts>=? AND ts<?", (g, lo, hi)).fetchone()[0]
                       for g in (self.groups.get(expiry) or {}).values())
        return self.conn.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<?",
                                 (self.und, expiry, lo, hi)).fetchone()[0]

    def day_rows(self, expiry: str, d: date) -> np.ndarray:
        """All option candles of this expiry on a day: rows (strike, side, minute, close, volume, open interest)."""
        lo, hi, out = epoch(d), epoch(d, core.NB), []
        if self.compact:
            for side, typ in enumerate(SIDES):
                g = (self.groups.get(expiry) or {}).get(typ)
                r = self.conn.execute(f"SELECT contract_id, ts, {_rupees('c')}, volume, oi FROM bt_c1m WHERE grp_id=? AND ts>=? AND ts<? ORDER BY ts",
                                      (g, lo, hi)).fetchall() if g is not None else []
                if r:
                    a = np.array(r, dtype=float)
                    ids, ks, _ = self._group(g)
                    out.append(np.column_stack([ks[np.searchsorted(ids, a[:, 0])], np.full(len(a), float(side)), (a[:, 1] - lo) // 60, a[:, 2:]]))
        else:
            r = self.conn.execute("SELECT strike, instrument_type='PE', (ts - ?) / 60, close, volume, oi FROM backtest_candles_1m WHERE underlying=? AND expiry=? "
                                  "AND ts>=? AND ts<? AND instrument_type IN ('CE','PE') ORDER BY ts", (lo, self.und, expiry, lo, hi)).fetchall()
            if r:
                out.append(np.array(r, dtype=float))
        a = np.concatenate(out) if out else np.empty((0, 6))
        a[:, 4:] = np.nan_to_num(a[:, 4:])                # no volume, no open interest = 0
        return a

    def minute_rows(self, expiry: str, side: int, d: date, m: int) -> Dict[float, tuple]:
        """{strike: (close, volume, open)} of one side in one minute."""
        if self.compact:
            g = (self.groups.get(expiry) or {}).get(SIDES[side])
            return {float(k): (c, v or 0, o) for k, c, v, o in self.conn.execute(
                f"SELECT k.strike, {_rupees('x.c')}, x.volume, {_rupees('x.o')} FROM bt_c1m x JOIN bt_contracts k ON k.contract_id = x.contract_id WHERE x.grp_id=? AND x.ts=? ORDER BY x.rowid",
                (g, epoch(d, m)))} if g is not None else {}
        return {float(k): (c, v or 0, o) for k, c, v, o in self.conn.execute(
            "SELECT strike, close, volume, open FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts=? AND instrument_type=? ORDER BY rowid",
            (self.und, expiry, epoch(d, m), SIDES[side]))}

    def strike_rows(self, expiry: str, side: int, strike: float, d: date) -> Tuple[list, str]:
        """([(minute, o, h, l, c, volume)] of one option on one day, its trading symbol)."""
        lo, hi = epoch(d), epoch(d, core.NB)
        if self.compact:
            g = (self.groups.get(expiry) or {}).get(SIDES[side])
            ids, ks, sym = self._group(g) if g is not None else ([], np.array([]), {})
            want, out = ", ".join(_rupees(x) for x in "ohlc"), []
            for i in np.flatnonzero(ks == float(strike)):
                out += self.conn.execute(f"SELECT (ts - ?) / 60, {want}, volume FROM bt_c1m WHERE contract_id=? AND ts>=? AND ts<?", (lo, int(ids[i]), lo, hi)).fetchall()
            return out, sym.get(float(strike), "")
        r = self.conn.execute("SELECT (ts - ?) / 60, open, high, low, close, volume, tradingsymbol FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<? "
                              "AND strike=? AND instrument_type=?", (lo, self.und, expiry, lo, hi, float(strike), SIDES[side])).fetchall()
        return [x[:-1] for x in r], (r[0][-1] if r else "")

    def day_strikes(self, expiry: str, d: date) -> List[float]:
        """The strikes that have a candle on that day, on either side."""
        lo, hi = epoch(d), epoch(d, core.NB)
        if not self.compact:
            return sorted(float(r[0]) for r in self.conn.execute("SELECT DISTINCT strike FROM backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<? "
                                                                 "AND instrument_type IN ('CE','PE')", (self.und, expiry, lo, hi)))
        out = set()
        for g in (self.groups.get(expiry) or {}).values():
            ids, ks, _ = self._group(g)
            out |= {float(k) for i, k in zip(ids, ks) if float(k) not in out
                    and self.conn.execute("SELECT 1 FROM bt_c1m WHERE contract_id=? AND ts>=? AND ts<? LIMIT 1", (int(i), lo, hi)).fetchone()}
        return sorted(out)


def _rupees(col: str) -> str:
    return f"CASE typeof({col}) WHEN 'integer' THEN {col}/100.0 ELSE {col} END"


class Option:
    """One option on one day: arrays (375,) of its candles, repaired; real = it traded in that minute."""

    def __init__(self, rows: list, symbol: str):
        X = np.full((core.NB, 5), np.nan)
        for m, *v in rows:
            X[m] = v
        self.symbol = symbol
        self.o, self.h, self.l, self.c, self.v = X.T
        lo, hi = np.fmin(self.o, self.c), np.fmax(self.o, self.c)
        with np.errstate(invalid="ignore"):
            low, high = (lo > BIG) & (self.l < 0.4 * lo), (lo > BIG) & (self.h > 2.5 * hi)
            self.real = np.isfinite(self.c) & (self.v > 0)
        self.l[low], self.h[high] = 0.9 * lo[low], 1.1 * hi[high]


class Options:
    """The Sensex weekly options of one day, for buying and selling. A trade needs one minute of a side and one option's
    day, so only that is read (a whole day is 17,000 candles)."""

    def __init__(self, file: _File, d: date, expiry: str):
        self.file, self.date, self.expiry = file, d, expiry
        self._minute: Dict[Tuple[int, int], Dict[float, tuple]] = {}
        self._opens: Dict[Tuple[int, int], Dict[float, float]] = {}
        self._day: Dict[Tuple[float, int], Option] = {}
        self._strikes: Optional[List[float]] = None

    @property
    def strikes(self) -> List[float]:
        if self._strikes is None:
            self._strikes = self.file.day_strikes(self.expiry, self.date)
        return self._strikes

    def option(self, strike: float, side: int) -> Option:
        k = (float(strike), side)
        if k not in self._day:
            rows, sym = self.file.strike_rows(self.expiry, side, strike, self.date)
            self._day[k] = Option(rows, sym or f"SENSEX {self.expiry} {int(strike)}{SIDES[side]}")
        return self._day[k]

    def quote(self, side: int, m: int) -> Callable[[float], Optional[Tuple[float, float]]]:
        """strike -> (close, units) of minute m when the option traded in it: what sphinx_core.pick_strike asks."""
        if (side, m) not in self._minute:
            rows = self.file.minute_rows(self.expiry, side, self.date, m)
            self._minute[(side, m)] = {k: (float(c), float(v)) for k, (c, v, _) in rows.items() if c is not None and v > 0}
            self._opens[(side, m)] = {k: float(o) for k, (_, v, o) in rows.items() if o is not None and v > 0}
        return self._minute[(side, m)].get

    def px(self, strike: float, side: int, m: int) -> Optional[float]:
        """The close of a minute the option traded in (sphinx_core.Price)."""
        q = self.quote(side, m)(float(strike))
        return q[0] if q else None

    def open_px(self, strike: float, side: int, m: int) -> Optional[float]:
        """── LIVE_FILL_20261229 ── the open of a minute the option traded in (sphinx_core.Price, for a sale at the start of a minute)."""
        self.quote(side, m)
        return self._opens[(side, m)].get(float(strike))


class Stores:
    """The three histories beside one db_path. load() or load_last() first; then day by day."""

    def __init__(self, files: Dict[str, _File], recorder: Optional[_File], own: Optional[Dict[str, _File]] = None):
        self.files, self.recorder = files, recorder
        self.own = own or {}                              # ── INDEX_RECORDER_20261229 ── Sensex and BankNifty as recorded here
        self.recorded: Dict[str, set] = {ix: set() for ix in self.own}       # the days read from there, options and index
        self.sessions: List[date] = []
        self.moved = 0                                    # NIFTY days that were a minute early
        self._ix: Dict[str, Dict[date, np.ndarray]] = {ix: {} for ix in core.INDEXES}
        self._n: Dict[str, Dict[date, int]] = {ix: {} for ix in core.INDEXES}
        self._last: Dict[str, Dict[date, int]] = {ix: {} for ix in core.INDEXES}      # the last minute with an index candle
        self._pos: Dict[date, int] = {}
        self._usual: Dict[Tuple[str, date], Optional[float]] = {}
        self.expiries = {ix: list(f.expiries) for ix, f in files.items()}
        if recorder is not None:
            self.expiries["N"] = sorted({*self.expiries.get("N", []), *recorder.expiries})

    def close(self) -> None:
        for f in (*self.files.values(), self.recorder, *self.own.values()):
            if f is not None:
                f.close()

    # ---- the index
    def load(self, d0: date, d1: date) -> List[date]:
        """Read the index candles of all days from d0 to d1. -> the sessions: days with 200 or more Sensex candles."""
        for ix in core.INDEXES:
            f = self.files.get(ix)
            raw = f.index_rows(d0, d1) if f else {}
            early = {d for d in raw if ix == "N" and minute_early(d, raw[d])}
            self.moved += len(early)
            if ix == "N" and self.recorder is not None:
                for d, by in self.recorder.index_rows(d0, d1).items():
                    if d not in early:
                        raw[d] = {**by, **raw.get(d, {})}
            if f is not None and ix in self.own:
                self._take_recorded(ix, d0, d1, raw)
            for d, by in raw.items():
                k = 1 if d in early else 0
                A = core.index_day({m + k: r for m, r in by.items()})
                if A is not None:
                    there = [m + k for m in by if 0 <= m + k < core.NB]
                    self._ix[ix][d], self._n[ix][d], self._last[ix][d] = A, len(there), max(there)
        lead = next((ix for ix in core.INDEXES if self._ix[ix]), None)      # Sensex, unless this machine has none
        self.sessions = sorted(d for d, n in self._n[lead].items() if n >= core.MIN_CANDLES) if lead else []
        self._pos = {d: i for i, d in enumerate(self.sessions)}
        self._usual.clear()
        return self.sessions

    def _take_recorded(self, ix: str, d0: date, d1: date, raw: Dict[date, Dict[int, tuple]]) -> None:
        """── INDEX_RECORDER_20261229 ── A day the download does not have whole (a download that was cut off: too few strikes) is read
        from what this computer recorded, when that is whole. The index alone is also taken from a day recorded in part: there is
        no other. Whole is judged as the recorder judges it (rec_index.corpus_has)."""
        f, whole = self.own[ix], _id.whole_days(self.own[ix].path)
        self.recorded[ix] = set()
        until = lambda by: max((m for m in by if 0 <= m < core.NB), default=-1)      # noqa: E731
        for d, by in f.index_rows(d0, d1).items():
            if until(by) < WHOLE:
                continue
            there = until(raw.get(d, {})) >= WHOLE
            if there and dhan_chain_whole(self.files[ix].conn, d, NAMES[ix]):
                continue
            if d.isoformat() in whole:
                raw[d] = by
                self.recorded[ix].add(d)
            elif not there:
                raw[d] = by

    def _of(self, ix: str, d: date) -> _File:
        """The file the options of that day are read from."""
        return self.own[ix] if d in self.recorded.get(ix, ()) else self.files[ix]

    def load_last(self, upto: date, n: int) -> List[date]:
        """The last n sessions up to and including `upto`, ready for chain_of / chain."""
        back = int((n + core.RANGE_DAYS + 1) * 1.55) + 20
        return [d for d in self.load(upto - timedelta(days=back), upto) if d <= upto][-n:]

    def index_day(self, ix: str, d: date) -> Optional[np.ndarray]:
        return self._ix[ix].get(d)

    def usual(self, ix: str, d: date) -> Optional[float]:
        """The usual day range before day d (sphinx_core.usual_range over the 14 sessions before it)."""
        k = (ix, d)
        if k not in self._usual:
            i = self._pos.get(d)
            w = [self._ix[ix].get(x) for x in self.sessions[max(0, i - core.RANGE_DAYS):i]] if i is not None else []
            self._usual[k] = core.usual_range(w) if w and all(x is not None for x in w) else None
        return self._usual[k]

    # ---- the chains
    def expiry(self, ix: str, d: date) -> Optional[str]:
        """The nearest expiry on or after the day."""
        s = d.isoformat()
        mine = self.own[ix].expiries if ix in self.own else []                 # ── INDEX_RECORDER_20261229 ──
        known = mine if d in self.recorded.get(ix, ()) else self.expiries.get(ix, [])
        return next((e for e in known if e >= s), None) or next((e for e in mine if e >= s), None)

    def chain_of(self, ix: str, d: date) -> Union[Tuple[str, str], str]:
        """(expiry, how many candles that day has) or, in words, why there is nothing to read."""
        if ix not in self.files:
            return f"no {WORDS[ix]} history"
        if d < FIRST_DAY:
            return "before 1 Aug 2023"
        if self._last[ix].get(d, WHOLE) < WHOLE:
            return f"the stored day ends at {core.hm(self._last[ix][d])}"
        e = self.expiry(ix, d)
        if e is None:
            return "no contract stored"
        if ix == "B" and e in NOT_MONTHLY:
            return "not the monthly contract"
        n, r = self._of(ix, d).count(e, d), 0
        if d in self.recorded.get(ix, ()):                # ── INDEX_RECORDER_20261229 ── (another number once the day is downloaded: it is read again)
            n, r = 0, n
        if ix == "N" and self.recorder is not None and d >= RECORDER_FROM:
            r = self.recorder.count(e, d)
        return (e, f"{n}+{r}") if n + r else "no option candles"

    def chain(self, ix: str, d: date, expiry: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """(strikes, close, volume, open interest) of one day, each (strikes, 2, 375): what sphinx_core.chain_lines reads."""
        a = self._of(ix, d).day_rows(expiry, d)
        if ix == "N" and self.recorder is not None and d >= RECORDER_FROM:
            r = self.recorder.day_rows(expiry, d)
            if len(r):
                key = lambda x: (x[:, 0] * 2 + x[:, 1]) * 1000 + x[:, 2]      # noqa: E731  strike, side and minute in one number
                _, first = np.unique(key(r), return_index=True)
                r = r[np.sort(first)]
                a = np.concatenate([a, r[~np.isin(key(r), key(a))]])
        K = np.unique(a[:, 0])
        X = np.full((len(K), 2, core.NB, 3), np.nan)
        X[np.searchsorted(K, a[:, 0]), a[:, 1].astype(int), a[:, 2].astype(int)] = a[:, 3:]
        return K, X[..., 0], X[..., 1], X[..., 2]

    def options(self, d: date) -> Optional[Options]:
        """The Sensex weekly options of a day, for trading; None when the store has none."""
        how = self.chain_of("S", d)
        return None if isinstance(how, str) else Options(self._of("S", d), d, how[0])


def _file(p: Path, underlying: str) -> Optional[_File]:
    """The file when it is there and holds candles of this underlying."""
    try:
        if not p.is_file():
            return None
        f = _File(p, underlying) if _has(p) else None
    except sqlite3.Error:
        return None
    if f is not None and not f.expiries and f.spot is None and f.compact:
        f.close()
        return None
    return f


def _has(p: Path) -> bool:
    c = open_ro(p)
    try:
        return _cs.has_candles(c)
    finally:
        c.close()


def open_stores(db_path) -> Optional[Stores]:
    """What this machine has beside db_path (the app passes backtest/backtest.db); None when it has none of the three."""
    main = Path(str(db_path))
    home = main.parent
    found = {"S": _file(home / "corpus" / "SENSEX.db", NAMES["S"]), "N": _file(main, NAMES["N"]), "B": _file(home / "corpus" / "BANKNIFTY.db", NAMES["B"])}
    rec = _file(home / "recorder" / "NIFTY.db", NAMES["N"])
    files = {ix: f for ix, f in found.items() if f is not None}
    if "N" not in files and rec is not None:             # a machine that only records
        files["N"], rec = rec, None
    own = {ix: _file(_id.recorded_path(main, NAMES[ix]), NAMES[ix]) for ix in ("S", "B") if ix in files}     # ── INDEX_RECORDER_20261229 ──
    return Stores(files, rec, {ix: f for ix, f in own.items() if f is not None}) if files else None
