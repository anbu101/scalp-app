# backend/app/engine/snx_v1/sphinx_lines.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": what the option chains of the days before today looked like.
"""The gauge of the range break reads today against the last 20 sessions, and the evening trade reads the option prices
against the last sessions with as many days left. Working one day out of the stored candles takes a moment, so every
finished day is worked out once and kept here: four lines of 375 minutes (c, g, h, p of sphinx_core.chain_lines) for each
of the three indexes ("S" Sensex, "N" NIFTY, "B" BankNifty).

The file is sphinx_lines.db beside the backtest stores (~/.scalp-app/backtest/sphinx_lines.db). It holds nothing that
cannot be worked out again: it may be deleted at any time.
  history   worked out from the stored candles (ensure_history, or a backtest)
  live      what the running app saw itself, minute by minute; a history day takes its place, never the other way round
── THIN_HISTORY_20261229 ── (TD-422, DEF-409) A stored day that holds under 75 % of the strikes the rules read (a recorder
that keeps only a few), or that has fewer than 338 minutes with option candles (it stopped, or has a hole), is no history
day: it is not kept, takes no live day's place, and one kept by an older version goes. A stored day without open interest
is kept, but does not take the place of a live day that has it.
A history day carries a signature (the rules' number, the contract, how many candles that day has in the store, the index
day it was read against), so a store that was filled or repaired since is read again."""
from __future__ import annotations

import sqlite3
import threading
import time
import zlib
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from app.engine.snx_v1 import sphinx_core as core

FILE_NAME = "sphinx_lines.db"
KEEP = ("c", "g", "h", "p")
RULES = 2                                # one more whenever chain_lines or the reading of the stores changes: all days are read again
ENOUGH = 0.75                            # ── THIN_HISTORY_20261229 ── held_share of a day that counts; the leanest whole day since Aug 2023 has 0.85
MINUTES = 338                            # as the running app: a day with fewer known minutes is not kept; the leanest since Aug 2023 has 350
THIN = "too little of the option chain stored"
HISTORY, LIVE = "history", "live"
_SIZE = core.NB * 8                      # one line, bytes

_TABLE = """CREATE TABLE IF NOT EXISTS sphinx_lines (
    ix TEXT NOT NULL, day TEXT NOT NULL, expiry TEXT NOT NULL, src TEXT NOT NULL, sig TEXT NOT NULL DEFAULT '',
    lines BLOB NOT NULL, saved_at INTEGER NOT NULL, PRIMARY KEY (ix, day))"""


def path_for(db_path=None) -> Path:
    """Where the file is: beside db_path (a backtest store), or the app's own place."""
    if db_path:
        return Path(str(db_path)).parent / FILE_NAME
    from app.utils.app_paths import APP_HOME
    return APP_HOME / "backtest" / FILE_NAME


def _iso(day) -> str:
    return day if isinstance(day, str) else day.isoformat()


class LinesStore:
    """One SQLite file. Safe from several threads (one connection behind a lock) and several processes (WAL, short
    transactions, 30 s of patience). A damaged file is put aside and a new one started: nothing in it is irreplaceable."""

    def __init__(self, path=None):
        self.path = Path(str(path)) if path else path_for()          # ":memory:" = only for as long as it is open
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._open()
        except sqlite3.DatabaseError as e:
            if isinstance(e, sqlite3.OperationalError):       # busy, no room, read-only: not a damaged file
                raise
            self.close()
            for end in ("-wal", "-shm"):
                Path(str(self.path) + end).unlink(missing_ok=True)
            self.path.replace(self.path.with_name(self.path.name + ".damaged"))
            self._open()

    def _open(self) -> None:
        c = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False, isolation_level=None)
        self._conn = c
        c.execute("PRAGMA busy_timeout=30000")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute(_TABLE)

    def _q(self, sql: str, args=()) -> list:
        with self._lock:
            if self._conn is None:
                self._open()
            return self._conn.execute(sql, args).fetchall()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def put(self, ix: str, day, lines: Dict[str, np.ndarray], *, expiry: str, src: str, sig: str = "") -> bool:
        """Keep one day. src "history" always takes the place; "live" only where there is no history day. -> kept?"""
        if ix not in core.INDEXES or src not in (HISTORY, LIVE):
            raise ValueError(f"put({ix!r}, src={src!r})")
        blob = b"".join(np.asarray(lines[k], dtype="<f8").reshape(core.NB).tobytes() for k in KEEP)
        keep = "" if src == HISTORY else f" WHERE sphinx_lines.src<>'{HISTORY}'"
        with self._lock:
            self._q("INSERT INTO sphinx_lines (ix, day, expiry, src, sig, lines, saved_at) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT (ix, day) DO UPDATE SET expiry=excluded.expiry, src=excluded.src, sig=excluded.sig, "
                    "lines=excluded.lines, saved_at=excluded.saved_at" + keep,
                    (ix, _iso(day), str(expiry)[:10], src, sig, blob, int(time.time())))
            return bool(self._q("SELECT changes()")[0][0])

    def get(self, ix: str, day) -> Optional[dict]:
        """{"c", "g", "h", "p", "expiry", "src"} of one day, None when it is not kept."""
        r = self._q("SELECT lines, expiry, src FROM sphinx_lines WHERE ix=? AND day=?", (ix, _iso(day)))
        if not r or len(r[0][0]) != _SIZE * len(KEEP):
            return None
        a = np.frombuffer(r[0][0], dtype="<f8").reshape(len(KEEP), core.NB).astype(float)
        return {**{k: a[i] for i, k in enumerate(KEEP)}, "expiry": r[0][1], "src": r[0][2]}

    def days(self, ix: str) -> List[date]:
        return [date.fromisoformat(r[0]) for r in self._q("SELECT day FROM sphinx_lines WHERE ix=? ORDER BY day", (ix,))]

    def signature(self, ix: str, day) -> Optional[str]:
        """The signature of a kept history day; None when there is none (or only a live one)."""
        r = self._q("SELECT sig FROM sphinx_lines WHERE ix=? AND day=? AND src=?", (ix, _iso(day), HISTORY))
        return r[0][0] if r else None

    def drop(self, ix: str, day) -> None:
        self._q("DELETE FROM sphinx_lines WHERE ix=? AND day=?", (ix, _iso(day)))


def recent(store: LinesStore, sessions: Sequence[date], n: int = core.GAUGE_DAYS) -> Dict[str, List[dict]]:
    """For each index the lines it has among the last n sessions: what core.gauge wants as `past`. sessions = the session
    dates before today, oldest first."""
    last = list(sessions)[-n:]
    return {ix: [x for x in (store.get(ix, d) for d in last) if x is not None] for ix in core.INDEXES}


def late_prices(store: LinesStore, sessions: Sequence[date],
                left_of: Callable[[date, str], int]) -> List[Tuple[int, Optional[float]]]:
    """[(sessions left to the expiry, price_late)] of the Sensex chain, one for every session in the same order (a session
    that is not kept counts as (-1, None), so the 59 sessions core.price_usual looks back over stay 59 sessions).
    left_of(day, expiry) -> sessions after `day` up to and including the expiry day."""
    out: List[Tuple[int, Optional[float]]] = []
    for d in list(sessions)[-core.USUAL_BACK:]:
        x = store.get("S", d)
        out.append((-1, None) if x is None else (int(left_of(d, x["expiry"])), core.price_late(x["p"])))
    return out


# ---------------------------------------------------------------- working days out of the stores
def signature_of(expiry: str, candles: int, ix_day: np.ndarray, ur: float) -> str:
    return f"{RULES}|{expiry}|{candles}|{zlib.crc32(np.asarray(ix_day, '<f8').tobytes()):08x}|{ur:.4f}"


def filled_minutes(K: np.ndarray, close: np.ndarray, ix: np.ndarray, step: int) -> int:
    """── THIN_HISTORY_20261229 ── In how many minutes a quarter or more of the ten strikes each side has a candle of its own: held_share
    counts a price until the end of the day, so it does not see candles that stop at noon."""
    near = np.abs(np.asarray(K, float)[:, None] - step * np.round(ix / step)[None, :]) <= 10 * step + 1e-6
    return int(((np.isfinite(close).sum(1) * near).sum(0) >= 0.25 * 2 * 21).sum())


def held_share(K: np.ndarray, close: np.ndarray, ix: np.ndarray, step: int) -> float:
    """── THIN_HISTORY_20261229 ── How much of what core.chain_lines reads a stored day holds, 0 .. 1: of the strikes within 1 % of
    the index (open interest) and of the ten each side (rupees traded), calls and puts, minute by minute, the part that has had a
    price that day; the smaller of the two."""
    dist = np.abs(np.asarray(K, float)[:, None] - step * np.round(ix / step)[None, :])
    has = np.isfinite(core.carry(close)).sum(1)            # (strikes, 375): 0, 1 or 2 sides
    return min(float((has * (dist <= n * step + 1e-6)).sum()) / (2 * (2 * n + 1) * core.NB)
               for n in (max(1, round(0.01 * float(ix[0]) / step)), 10))


def build_day(store: LinesStore, src, day: date) -> Dict[str, str]:
    """One session of all three indexes, worked out only where it is missing or its store has changed.
    src = app.backtest.snx.sphinx_data.Stores. -> {index: "kept" | "built" | why there is nothing}."""
    out: Dict[str, str] = {}
    for ix in core.INDEXES:
        how = src.chain_of(ix, day)                       # (expiry, candles) or why not
        if isinstance(how, str):
            if store.signature(ix, day) is not None:      # a history day whose candles are gone (or were another contract)
                store.drop(ix, day)
            out[ix] = how
            continue
        expiry, n = how
        A, ur = src.index_day(ix, day), src.usual(ix, day)
        if A is None or ur is None:
            out[ix] = "no index candles" if A is None else "no usual range yet"
            continue
        sig = signature_of(expiry, n, A, ur)
        if store.signature(ix, day) == sig:
            out[ix] = "kept"
            continue
        K, close, vol, oi = src.chain(ix, day, expiry)
        # ── THIN_HISTORY_20261229 ── too little to read: a live day stays as it is, a history day goes
        I, step = A[:, 3], core.STEP[ix]
        if held_share(K, close, I, step) < ENOUGH or filled_minutes(K, close, I, step) < MINUTES:
            if store.signature(ix, day) is not None:
                store.drop(ix, day)
            out[ix] = THIN
            continue
        seen = store.get(ix, day)
        if seen and seen["src"] == LIVE and np.isfinite(seen["c"]).any() and held_share(K, np.where(oi > 0, oi, np.nan), I, step) < ENOUGH:
            out[ix] = THIN                                # the live day has open interest, the stored one does not
            continue
        store.put(ix, day, core.chain_lines(K, close, vol, oi, A[:, 3], ur, core.STEP[ix]), expiry=expiry, src=HISTORY, sig=sig)
        out[ix] = "built"
    return out


def ensure_history(store: LinesStore, db_path, upto, sessions: int = 60, progress: Optional[Callable[[int, int], None]] = None,
                   cancelled: Optional[Callable[[], bool]] = None) -> dict:
    """Work out what is missing for the last so many sessions up to and including `upto`, from the backtest stores beside
    db_path. Never raises: {"built": days x indexes worked out now, "kept": found there already, "sessions": looked at,
    "last": the last session the stores have, "missing": {index: [days without a reading]}, "thin": those of them with too little
    of the option chain stored, "why": words or None}."""
    out = {"built": 0, "kept": 0, "sessions": 0, "last": None, "missing": {ix: [] for ix in core.INDEXES}, "thin": {ix: [] for ix in core.INDEXES}, "why": None}
    src = None
    try:
        from app.backtest.snx import sphinx_data as SD
        upto = date.fromisoformat(upto[:10]) if isinstance(upto, str) else upto
        src = SD.open_stores(db_path)
        if src is None:
            out["why"] = "no Sensex, NIFTY or BankNifty history on this machine"
            return out
        days = src.load_last(upto, int(sessions))
        if not days:
            out["why"] = f"the stored history has no session up to {upto.isoformat()}"
            return out
        out["sessions"], out["last"] = len(days), days[-1].isoformat()
        for i, d in enumerate(days):
            if cancelled and cancelled():
                out["why"] = "stopped"
                break
            for ix, how in build_day(store, src, d).items():
                if how in ("built", "kept"):
                    out[how] += 1
                else:
                    out["missing"][ix].append(d.isoformat())
                    if how == THIN:
                        out["thin"][ix].append(d.isoformat())
            if progress:
                progress(i + 1, len(days))
    except Exception as e:                                # a reading that cannot be had is no reason to stop anybody
        out["why"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            if src is not None:
                src.close()
        except Exception:
            pass
    return out
