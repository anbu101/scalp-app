# backend/app/engine/entry_turn.py
#
# ── ENTRY_ON_TIME_20270101 ── (TD-298) LIVE: one basket after the other on one account.
# Tigris and Tigris 2 start their entry at 09:16:00, Icarus and Icefield at 09:18:00: in the same instant, since they no longer look
# up to five seconds apart. With free margin for only one of two baskets, both would buy their wings, both would sell the first short,
# and both would be undone. So the second waits until the first has all its orders through, WAIT_S at most, then it goes ahead as
# before. Paper, and another account, never wait.
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

WAIT_S = 10.0
OLD_S = 60.0                                   # no real or paper basket on prices older than this: the computer slept, or a request hung
_TURNS: dict = {}                              # account → the lock of whoever is opening a basket there
_MINE = threading.local()                      # the turn this thread has


def too_old(read_at, now) -> bool:
    """Were the prices read too long ago? By the clock on the wall, which goes on while a computer sleeps, perhaps until another day."""
    return not 0 <= (now - read_at).total_seconds() <= OLD_S


def orders_through() -> None:
    """The basket is in, or undone: the next one may go. What follows are messages, and Telegram can take ten seconds and more."""
    held, _MINE.held = getattr(_MINE, "held", ()), ()
    for lock in held:
        lock.release()


@contextmanager
def entry_turn(sid: str, mode: str):
    held, end = [], time.monotonic() + WAIT_S
    if str(mode or "").upper() == "LIVE":
        try:
            from app.execution.broker_truth import _accounts
            on = sorted(_accounts(sid))        # two while a change of account waits for the last position to close
        except Exception:
            on = []
        for account in on or ("ANGELONE", "ZERODHA"):      # not known: any of them. Always in this order, so that two never wait for each other
            lock = _TURNS.setdefault(account, threading.Lock())
            if lock.acquire(timeout=max(0.0, end - time.monotonic())):
                held.append(lock)
    _MINE.held = held
    try:
        yield
    finally:
        orders_through()
