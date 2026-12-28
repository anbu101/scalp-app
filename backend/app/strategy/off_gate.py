# backend/app/strategy/off_gate.py
#
# ── OFF_REST_20261228 ── (TD-404, DEF-391) a strategy that is OFF with nothing open rests.
#
# Until 28 Dec 2026 a licensed strategy was started whatever its mode: contract selection, history fill, indicators and a price
# connection of its own. With every strategy licensed, six connections ran on one Kite key (Kite documents three) and the SCALP
# warm-ups held the whole app for 1 min 40 s on a small server, the live strategies too.
#
#   wait_until_in_use(sid)   the first line of every loop that opens a price connection, or rides the shared one. It returns at
#                            once unless the strategy is OFF with nothing open, in paper or LIVE. Then it waits, looks every few
#                            seconds, and lets the loop start normally when the strategy is switched on. In doubt (settings or
#                            trades cannot be read) the strategy starts, as before.
#   build() / light()        warm-ups and contract selection, off the app's own thread. One at a time each, as they always were:
#                            Kite allows three history requests a second and about one price request.
#   day_file() / history()   contract list and morning history of the day loops (Timberwolf, Velvet, Tomahawk): also off the app's
#                            thread, one after the other, and before the SCALP history fill, which waits for it (history_yield).
#
# A strategy switched OFF during the day keeps what it has until the next start: KILL, the end-of-day close and a position need it.
# Strategies without a connection of their own (Icarus, Tigris, Ember, Outrider, Breaker, Beacon, Sphinx, …) start in no time and
# decide for themselves what they do while OFF; they do not come here.
from __future__ import annotations

import asyncio
import contextvars
import functools
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from app.event_bus.audit_logger import write_audit_log

POLL_S = 5.0            # how soon a switch to PAPER or LIVE is noticed
ROWS_EVERY = 12         # open trades are looked at again every 12th time: nobody opens one while the strategy rests
RETRY_S = 2.0           # a refused history request is asked once more after this
YIELD_MAX_S = 120.0     # the SCALP history fill never waits longer than this for the day loops

_started: set = set()   # strategies whose loop has passed the gate in this run of the app


def reset() -> None:
    """For the suites."""
    _started.clear()


# ───────────────────────────── may it rest? ─────────────────────────────
def _db_path() -> str:
    from app.db.sqlite import DB_PATH
    return str(DB_PATH)


_BOOKS = (              # paper and LIVE; the strategy_executor's list counts LIVE only
    "SELECT COUNT(*) FROM trades WHERE strategy_id=? AND exit_time IS NULL",
    "SELECT COUNT(*) FROM paper_trades WHERE strategy_name=? AND exit_price IS NULL",
    "SELECT COUNT(*) FROM scalp_v3_trades WHERE strategy_name=? AND exit_time IS NULL",
    "SELECT COUNT(*) FROM scalpv5_trades WHERE strategy_name=? AND exit_time IS NULL",
)


def open_trades(sid: str) -> Optional[int]:
    """Open trades of the strategy, paper and LIVE, in every table. None = could not tell."""
    import os
    from app.execution.strategy_executor import _OWN_TABLE
    path = _db_path()
    if not os.path.isfile(path):
        return None
    try:
        conn = sqlite3.connect(path, timeout=5)
    except Exception:
        return None
    try:
        total = 0
        own = _OWN_TABLE.get(sid)
        for q, args in [(q, (sid,)) for q in _BOOKS] + ([(f"SELECT COUNT(*) FROM {own} WHERE status='OPEN'", ())] if own else []):
            try:
                total += int(conn.execute(q, args).fetchone()[0] or 0)
            except sqlite3.OperationalError as e:
                if "no such table" not in str(e):       # a strategy that never ran has no table yet
                    raise
        return total
    except Exception as e:
        write_audit_log(f"[OFF_GATE][{sid}] open trades not readable: {e!r}")
        return None
    finally:
        conn.close()


def _slot_in_trade(sid: str) -> bool:
    from app.trading.trade_state_manager import TradeStateManager
    return any(getattr(s, "in_trade", False) or getattr(s, "active_trade", None)
               for s in list((TradeStateManager._REGISTRY.get(sid) or {}).values()))


def must_run(sid: str, trades: bool = True) -> str:
    """Why the strategy has to run, in words. "" = it is OFF with nothing open and may rest."""
    try:
        from app.risk.execution_modes import OFF, resolve_execution_plan
        mode, degraded = resolve_execution_plan(sid)
        if degraded:
            return "its settings could not be read"
        if mode != OFF:
            return f"it is on {mode}"
        if not trades:
            return ""
        if _slot_in_trade(sid):
            return "OFF, but it still holds a trade"
        n = open_trades(sid)
        if n is None:
            return "OFF, but its open trades could not be read"
        return f"OFF, but {n} trade(s) still open" if n else ""
    except Exception as e:
        return f"could not tell ({e!r})"


def in_use(sid: str) -> bool:
    """Has the strategy started, or is it about to? (the shared connection asks)"""
    return sid in _started or bool(must_run(sid))


# ───────────────────────────── the gate ─────────────────────────────
def _bell(sid: str, msg: str, late: bool = False) -> None:        # its words for the bell: event_bus/alert_words.py
    from app.event_bus.inapp_events import record_alert
    if late:
        record_alert("STRATEGY_ON_NEXT", msg, severity="info", strategy_id=sid)
    else:
        record_alert("STRATEGY_ON", msg, severity="info", strategy_id=sid)


def _forget_contracts(sid: str) -> None:
    from app.utils.selection_persistence import load_selection, save_selection
    if any(load_selection(sid).values()):
        save_selection(sid, [])


def _say_on(sid: str, day_loop: bool) -> None:
    from app.config.strategy_display import codename
    from app.utils import day_cycle as DC
    late = day_loop and not (DC._is_trading_day_safe(DC.ist_today()) and DC.ARM_START_MIN <= DC.ist_now_min() < DC.BOOT_CUTOFF_MIN)
    if late:
        _bell(sid, f"{codename(sid)} is switched on. It starts on the next trading morning at 08:30.", True)
    else:
        _bell(sid, f"{codename(sid)} is switched on. It is starting now and is ready in about a minute.")


async def wait_until_in_use(sid: str, *, day_loop: bool = False, tell: bool = True) -> bool:
    """Returns at once (False) when the strategy has to run; else waits until it does (True). Never raises."""
    n = 0
    while True:
        why = await asyncio.to_thread(must_run, sid, n % ROWS_EVERY == 0)
        if why:
            break
        if n == 0:
            write_audit_log(f"[OFF_GATE][{sid}] OFF with nothing open: no start work, no price connection until it is switched on")
            try:
                await asyncio.to_thread(_forget_contracts, sid)
            except Exception as e:
                write_audit_log(f"[OFF_GATE][{sid}] old contract selection not cleared: {e!r}")
        n += 1
        await asyncio.sleep(POLL_S)
    _started.add(sid)
    if n:
        write_audit_log(f"[OFF_GATE][{sid}] starting: {why}")
        if tell:
            try:
                await asyncio.to_thread(_say_on, sid, day_loop)
            except Exception as e:
                write_audit_log(f"[OFF_GATE][{sid}] bell line failed: {e!r}")
    return n > 0


# ───────────────────────────── off the app's own thread ─────────────────────────────
class _Turn:
    """One job at a time, first come first served, in a thread of its own: asyncio's shared threads are few on a small server
    (6 with 2 CPUs) and the orders of some strategies use them."""

    def __init__(self, name: str):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)

    async def run(self, fn, *a, **k):
        ctx = contextvars.copy_context()
        return await asyncio.get_running_loop().run_in_executor(self.pool, functools.partial(ctx.run, fn, *a, **k))


_build, _light, _history = _Turn("off_gate_build"), _Turn("off_gate_light"), _Turn("off_gate_history")


async def build(fn, *a, **k):
    """An engine with its warm-up (up to a minute)."""
    def job():
        history_yield()
        return fn(*a, **k)
    return await _build.run(job)


async def light(fn, *a, **k):
    """Contract lists and selection (a second or so, every two minutes)."""
    return await _light.run(fn, *a, **k)


# history(): the flag and the time of the last fill request are read by the fill's own thread, hence plain module values
_busy = threading.Event()
_last_fill = 0.0


def history_busy() -> bool:
    return _busy.is_set()


def history_yield() -> None:
    """Before each request of the SCALP history fill: let the day loops finish theirs first."""
    global _last_fill
    end = time.monotonic() + YIELD_MAX_S
    while _busy.is_set() and time.monotonic() < end:
        time.sleep(0.05)
    _last_fill = time.monotonic()


async def day_file(fn, *a, **k):
    """The contract list for a day loop: in the day loops' own line, never behind the SCALP selection."""
    return await _history.run(fn, *a, **k)


async def history(fn, *a, **k):
    """A day loop's history. None (= the request failed) is asked once more after RETRY_S."""
    def job():
        _busy.set()
        try:
            time.sleep(max(0.0, min(1.0, 1.0 - (time.monotonic() - _last_fill))))      # the fill's last request counts too
            out = fn(*a, **k)
            if out is None:
                time.sleep(RETRY_S)
                out = fn(*a, **k)
            return out
        finally:
            _busy.clear()
    return await _history.run(job)
