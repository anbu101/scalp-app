# backend/app/engine/emc/ember_lines.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember", Edition F: what the option chains of the sessions before today said.
"""Ember reads today's option prices against the last 30 sessions. Working one session out of the stored candles takes a moment,
so each is worked out once and kept: the seven lines of 375 minutes of ember_core.day_lines, for NIFTY ("N") and Sensex ("S").
Both are needed on every session, also the one that is not traded that day.

The file is ember_lines.db beside the backtest stores (~/.scalp-app/backtest/ember_lines.db). It may be deleted at any time: what
it holds can be worked out again. The file itself behaves like Sphinx's (sphinx_lines.LinesStore, whose table it uses):
  history   worked out from the stored candles (ensure_history, or a backtest)
  live      what the running app saw itself; a history day takes its place, never the other way round
A history day carries a signature (the rules' number, the contract, how many candles the store has of it, the index day), so a
store that was filled or repaired since is read again."""
from __future__ import annotations

import time
import zlib
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Sequence

import numpy as np

from app.engine.emc import ember_core as core
from app.engine.snx_v1 import sphinx_lines as _sl
from app.engine.snx_v1.sphinx_lines import HISTORY, LIVE, THIN  # noqa: F401

FILE_NAME = "ember_lines.db"
RULES = 1                                # one more whenever day_lines or the reading of the stores changes: every session is read again
_SHAPE = (len(core.LINES), core.NB)
_BYTES = 8 * _SHAPE[0] * _SHAPE[1]


def path_for(db_path=None) -> Path:
    """Where the file is: beside db_path (a backtest store), or the app's own place."""
    return _sl.path_for(db_path).with_name(FILE_NAME)


class LinesStore(_sl.LinesStore):
    """One SQLite file, safe from several threads and processes; a damaged one is put aside and started new."""

    def __init__(self, path=None):
        super().__init__(path or path_for())

    def put(self, ix: str, day, lines: np.ndarray, *, expiry: str, src: str, sig: str = "") -> bool:
        """Keep one session (7, 375). src "history" always takes the place, "live" only where there is no history day. -> kept?"""
        a = np.asarray(lines, dtype="<f8")
        if ix not in core.INDEXES or src not in (HISTORY, LIVE) or a.shape != _SHAPE:
            raise ValueError(f"put({ix!r}, src={src!r}, shape={a.shape})")
        keep = "" if src == HISTORY else f" WHERE sphinx_lines.src<>'{HISTORY}'"
        with self._lock:
            self._q("INSERT INTO sphinx_lines (ix, day, expiry, src, sig, lines, saved_at) VALUES (?,?,?,?,?,?,?) "
                    "ON CONFLICT (ix, day) DO UPDATE SET expiry=excluded.expiry, src=excluded.src, sig=excluded.sig, "
                    "lines=excluded.lines, saved_at=excluded.saved_at" + keep,
                    (ix, _sl._iso(day), str(expiry)[:10], src, sig, a.tobytes(), int(time.time())))
            return bool(self._q("SELECT changes()")[0][0])

    def get(self, ix: str, day) -> Optional[dict]:
        """{"lines": (7, 375), "expiry", "src"} of one session, None when it is not kept."""
        r = self._q("SELECT lines, expiry, src FROM sphinx_lines WHERE ix=? AND day=?", (ix, _sl._iso(day)))
        if not r or len(r[0][0]) != _BYTES:
            return None
        return {"lines": np.frombuffer(r[0][0], dtype="<f8").reshape(_SHAPE).astype(float), "expiry": r[0][1], "src": r[0][2]}


def past(store: LinesStore, ix: str, sessions: Sequence[date], n: int = core.BACK) -> List[Optional[core.Session]]:
    """The last n sessions, oldest first, as ember_core.Usual wants them; None for one without lines."""
    return [core.Session(x["lines"]) if x is not None else None for x in (store.get(ix, d) for d in list(sessions)[-n:])]


# ---------------------------------------------------------------- working sessions out of the stores
def signature_of(expiry: str, candles: str, ix_day: np.ndarray) -> str:
    return f"{RULES}|{expiry}|{candles}|{zlib.crc32(np.asarray(ix_day, '<f8').tobytes()):08x}"


def build_day(store: LinesStore, src, ix: str, day: date) -> str:
    """One session of one index, worked out only where it is missing or its store has changed. src = ember_data.Stores.
    -> "kept", "built", or in words why there is nothing. A day of which too little of the chain is stored (Sphinx's marks) is no
    history day."""
    how, A = src.chain_of(ix, day), src.index_day(ix, day)
    if isinstance(how, str) or A is None:
        if store.signature(ix, day) is not None:          # a history day whose candles are gone (or were another contract)
            store.drop(ix, day)
        return how if isinstance(how, str) else "no index candles"
    expiry, n = how
    sig = signature_of(expiry, f"{n}|{src.mark(ix, day, expiry)}", A)
    if store.signature(ix, day) == sig:
        return "kept"
    K, close, vol, oi = src.chain(ix, day, expiry)
    I, step = A[:, 3], core.STEP[ix]
    if _sl.held_share(K, close, I, step) < _sl.ENOUGH or _sl.filled_minutes(K, close, I, step) < _sl.MINUTES:
        if store.signature(ix, day) is not None:
            store.drop(ix, day)
        return THIN
    store.put(ix, day, core.day_lines(K, close, vol, oi, I, step), expiry=expiry, src=HISTORY, sig=sig)
    return "built"


def ensure_history(store: LinesStore, db_path, upto, sessions: int = core.BACK + 5, progress: Optional[Callable[[int, int], None]] = None,
                   cancelled: Optional[Callable[[], bool]] = None) -> dict:
    """Work out what is missing for the last so many sessions of each index up to and including `upto`, from the backtest stores
    beside db_path. Never raises: {"built", "kept": sessions x indexes, "sessions": {index: looked at}, "last": {index: the last session the stores have},
    "missing": {index: [sessions without lines]}, "thin": {index: [those with too little of the chain stored]}, "why": words or None}."""
    ixs = core.INDEXES
    out = {"built": 0, "kept": 0, "sessions": {ix: 0 for ix in ixs}, "last": {ix: None for ix in ixs}, "missing": {ix: [] for ix in ixs}, "thin": {ix: [] for ix in ixs}, "why": None}
    src = None
    try:
        from app.backtest.emc import ember_data
        upto = date.fromisoformat(upto[:10]) if isinstance(upto, str) else upto
        src = ember_data.open_stores(db_path)
        if src is None:
            out["why"] = "no NIFTY or Sensex history on this machine"
            return out
        src.load_back(upto, int(sessions))
        todo = [(ix, d) for ix in ixs for d in [x for x in src.days[ix] if x <= upto][-int(sessions):]]
        if not todo:
            out["why"] = f"the stored history has no session up to {upto.isoformat()}"
            return out
        for i, (ix, d) in enumerate(todo):
            if cancelled and cancelled():
                out["why"] = "stopped"
                break
            how = build_day(store, src, ix, d)
            out["sessions"][ix] += 1
            out["last"][ix] = d.isoformat()
            if how in ("built", "kept"):
                out[how] += 1
            else:
                out["missing"][ix].append(d.isoformat())
                if how == THIN:
                    out["thin"][ix].append(d.isoformat())
            if progress:
                progress(i + 1, len(todo))
    except Exception as e:                                # a reading that cannot be had is no reason to stop anybody
        out["why"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            if src is not None:
                src.close()
        except Exception:
            pass
    return out
