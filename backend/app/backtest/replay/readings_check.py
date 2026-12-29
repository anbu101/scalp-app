# backend/app/backtest/replay/readings_check.py
#
# ── READINESS_BB3_SNX_20261229 ── (TD-417) what test_readings_beacon.py and test_readings_sphinx.py share. Tests only.
"""Helpers of the two suites that hold engine_readings.py against the real engines on their made-up markets."""
import sys
import threading
import time

from app.backtest.replay import engine_readings as ER
from app.backtest.replay import waiting as WT


def leg_of(pos) -> dict:
    """The open row as live_replay hands it to the explainers."""
    return {"id": 1, "tradingsymbol": pos.symbol.replace(" ", "").upper(), "direction": "LONG", "strike": 0, "instrument_type": pos.side,
            "entry_price": pos.entry_px, "entry_ts": pos.entry_ts, "exit_ts": None, "sl": pos.sl or None, "tp": pos.tp or None}


def read(sid, eng, mgr, now, legs=None) -> dict:
    ER._engine = lambda s: (eng, mgr)
    pos = mgr.pos if mgr is not None else None
    if legs or pos is not None:
        return WT.explain_hold(sid, None, legs or [leg_of(pos)], int(now), None)
    return WT.explain(sid, None, int(now), None)


def is_exit(w) -> bool:
    """What the card calls exit pressure: "hold" while it is calm, "exit" from 45 % on."""
    return w["meter"]["side"] in ("hold", "exit") and w["meter"]["score"] is not None


def is_dark(w) -> bool:
    m = w["meter"]
    return bool(m.get("unknown")) and m["score"] is None and w["status"] == "unknown" and "not known: " in m["reason"]


def digest(x, deep=0, seen=None) -> str:
    """Everything an engine holds, as text; locks, threads and functions by their kind only."""
    seen = seen if seen is not None else set()
    if x is None or isinstance(x, (int, float, str, bool, bytes)):
        return repr(x)
    if id(x) in seen or deep > 12:
        return "…"
    seen = seen | {id(x)}
    if type(x).__module__ == "numpy":
        return f"{getattr(x, 'shape', '')}{hash(x.tobytes())}"
    if isinstance(x, dict):
        return "{" + ",".join(f"{digest(k, deep + 1, seen)}:{digest(v, deep + 1, seen)}" for k, v in x.items()) + "}"
    if isinstance(x, (list, tuple)):
        return "[" + ",".join(digest(v, deep + 1, seen) for v in x) + "]"
    if isinstance(x, (set, frozenset)):
        return "s" + repr(sorted(map(repr, x)))
    if type(x).__module__.startswith("app.engine") and not callable(x):
        return type(x).__name__ + digest(vars(x) if hasattr(x, "__dict__") else {k: getattr(x, k, None) for k in x.__slots__}, deep + 1, seen)
    return repr(x) if type(x).__module__ == "datetime" else type(x).__name__


class Hammer:
    """A second thread that reads without a pause while the engine works, between the times a and b of the simulated clock."""

    def __init__(self, sid, eng, mgr, clock, a, b):
        self.a, self.b = a, b
        self.args, self.stop, self.n, self.bad, self.dark = (sid, eng, mgr, clock), False, 0, [], 0
        self.t = threading.Thread(target=self._go, daemon=True)

    def _go(self):
        sid, eng, mgr, clock = self.args
        while not self.stop:
            if not self.a <= clock() < self.b:
                time.sleep(0.01)
                continue
            try:
                w = read(sid, eng, mgr, clock())
                self.n += 1
                s = w["meter"]["score"]
                self.dark += bool(w.get("fault"))
                if not (is_dark(w) or (s is not None and 0 <= s <= 100)):
                    self.bad.append(w)
            except Exception as e:
                self.bad.append(repr(e))
            time.sleep(0.0005)

    def __enter__(self):
        self.keep = sys.getswitchinterval()
        sys.setswitchinterval(1e-4)                        # the two threads change over far more often than in the app
        self.t.start()
        return self

    def __exit__(self, *a):
        self.stop = True
        self.t.join(10)
        sys.setswitchinterval(self.keep)
