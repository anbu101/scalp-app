# backend/app/brokers/page_read.py — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)
#
# A broker read that only a page needs (Angel One's balance and positions), so that a broker that does not answer cannot hold the page up.
# On 29 Dec 2026 the Mac's network did not find Angel One's address: each read hung for more than 45 seconds, a new one started every 5, and the
# window's six connections were all taken, so the Dashboard stayed on "loading".
#   One read at a time, in a thread of its own; a page waits WAIT_S for it. No answer, or a failed one: the last good answer while it is younger
#   than KEEP_S, else none, and the caller says that it is missing. An answer that comes later counts for the next page.
# For pages only. Whatever decides about orders asks the broker itself (broker_truth, kill_check).
import threading
import time
from typing import Any, Callable, Optional, Tuple

WAIT_S = 2.5
KEEP_S = 60.0                      # as the pages keep their own last answer (positionsRead.js)
AGAIN_S = 60.0                     # a read that is out so long is given up: the next page starts a new one


class _Out:
    def __init__(self, at: float):
        self.at, self.end, self.error = at, threading.Event(), None


class PageRead:
    def __init__(self, name: str, *, wait_s: float = WAIT_S, keep_s: float = KEEP_S, again_s: float = AGAIN_S,
                 clock: Callable[[], float] = time.time):      # time.time: a Mac's monotonic clock stops while it sleeps
        self.name, self.wait_s, self.keep_s, self.again_s, self._clock = name, wait_s, keep_s, again_s, clock
        self._lock = threading.Lock()
        self._who: Any = None      # whose account the answer is of
        self._out: Optional[_Out] = None
        self._good: Optional[Tuple[float, Any]] = None

    def get(self, fn: Callable[[], Any], who: Any = None) -> Tuple[Any, Optional[str]]:
        """(answer, None), or (None, why) when there is none young enough. `who`: another account starts afresh."""
        with self._lock:
            if who != self._who:
                self._who, self._out, self._good = who, None, None
            out, now = self._out, self._clock()
            if out is None or not 0 <= now - out.at <= self.again_s:
                out = self._out = _Out(now)
                threading.Thread(target=self._read, args=(fn, out), name=f"page-read-{self.name}", daemon=True).start()
        ended = out.end.wait(self.wait_s)
        with self._lock:
            if self._who == who and self._good is not None and 0 <= self._clock() - self._good[0] <= self.keep_s:
                return self._good[1], None
        return None, (out.error or "no answer") if ended else f"no answer in {self.wait_s:g} seconds"

    def _read(self, fn: Callable[[], Any], out: _Out) -> None:
        value = None
        try:
            value = fn()
        except Exception as e:
            out.error = str(e) or type(e).__name__
        with self._lock:
            if self._out is out:   # not given up, and still this account
                self._out = None
                if out.error is None:
                    self._good = (self._clock(), value)
        out.end.set()
