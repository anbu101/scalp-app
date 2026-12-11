# =====================================================================
# ic_rsi.py — NIFTY RSI for Icefield's (IC_V4) RSI hold  (IC4_ICEFIELD_20261211)
#
# ONE definition, shared by the backtest runner and the live engine, so a
# held / not-held decision is the same number in both:
#   * 1-minute NIFTY closes, oldest first;
#   * Wilder smoothing; the FIRST change seeds both averages (no 14-bar SMA
#     warm-up), every later change: avg = (avg*(p-1) + x) / p;
#   * seeded with the last SEED_MINUTES closes of earlier sessions, then today.
# rsi = 100 when the average loss is 0. The first close has no value (None).
# The decision at candle ts reads the RSI of the candle that CLOSED before
# it (ts-60): no look-ahead in the backtest, and live has exactly that much.
# =====================================================================
from typing import Iterable, List, Optional

SEED_MINUTES = 120


def wilder_rsi_series(closes: Iterable[float], period: int = 14) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    prev = None
    ag = al = None
    p = max(1, int(period))
    for c in closes:
        c = float(c)
        if prev is not None:
            g, l = max(c - prev, 0.0), max(prev - c, 0.0)
            if ag is None:
                ag, al = g, l
            else:
                ag, al = (ag * (p - 1) + g) / p, (al * (p - 1) + l) / p
        prev = c
        out.append(None if ag is None else (100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)))
    return out


def stretched(rsi: Optional[float], opt_type: str, level: float) -> bool:
    """True when NIFTY's RSI runs AGAINST a short of this type: a call is
    threatened by a rally (RSI >= level), a put by a fall (RSI <= 100-level).
    No reading → False (the stop works as normal)."""
    if rsi is None:
        return False
    return rsi >= level if str(opt_type).upper() == "CE" else rsi <= 100.0 - level


# ── LIVE ──────────────────────────────────────────────────────────────
import time as _time
from datetime import date as _date


def minute_start(ts: float) -> int:
    return int(ts) // 60 * 60


class LiveRSI:
    """NIFTY RSI for the live engine, built from Kite's 1-minute history: the
    previous session's last SEED_MINUTES closes, then today's closed minutes.
    rsi_for_candle(ts) → the RSI after the candle that STARTS at ts closed,
    or None (no data). Never raises.

    Fetch budget: the previous session once a day; today's minutes at most
    once per REFRESH_S, and only when a lookup needs a candle not yet seen.
    A candle that closed a moment ago and is not in Kite's history yet is
    stood in for by NIFTY's last price (the close it is about to get)."""

    REFRESH_S = 15

    def __init__(self, kite_getter, *, period: int = 14, clock=_time.time,
                 fetch_prev=None, fetch_today=None, spot_ltp=None, log=None):
        self._kite = kite_getter
        self.period = int(period)
        self._clock = clock
        self._fetch_prev = fetch_prev or self._default_prev
        self._fetch_today = fetch_today or self._default_today
        self._spot_ltp = spot_ltp or self._default_ltp
        self._log = log or (lambda m: None)
        self._day = None
        self._seed: List[float] = []
        self._today: List[tuple] = []          # [(ts, close)] closed minutes
        self._series = {}                      # ts -> rsi
        self._last_fetch = 0.0

    # ── data sources (Kite) ──────────────────────────────────────────
    def _default_prev(self):
        from app.engine.pst.pst_live_warmup import fetch_prev_session_spot
        r = fetch_prev_session_spot(self._kite()) or {}
        return [float(c["close"]) for c in (r.get("spot_1m") or [])]

    def _default_today(self):
        from app.engine.pst.pst_live_warmup import fetch_today_spot
        return [(int(c["ts"]), float(c["close"])) for c in (fetch_today_spot(self._kite()) or [])]

    def _default_ltp(self):
        q = self._kite().ltp(["NSE:NIFTY 50"]) or {}
        return float((q.get("NSE:NIFTY 50") or {}).get("last_price") or 0) or None

    # ── internals ────────────────────────────────────────────────────
    def _roll_day(self, now: float) -> None:
        d = _date.fromtimestamp(now)
        if d == self._day:
            return
        self._day, self._today, self._series, self._last_fetch = d, [], {}, 0.0
        try:
            self._seed = list(self._fetch_prev() or [])[-SEED_MINUTES:]
        except Exception as e:
            self._seed = []
            self._log(f"[IC][RSI] previous-session fetch failed {e!r}")
        if not self._seed:
            self._log("[IC][RSI] no previous-session closes — RSI starts from today's open")

    def _recompute(self) -> None:
        vals = wilder_rsi_series(self._seed + [c for _t, c in self._today], self.period)
        self._series = {t: v for (t, _c), v in zip(self._today, vals[len(self._seed):]) if v is not None}

    def _refresh(self, now: float) -> None:
        if now - self._last_fetch < self.REFRESH_S:
            return
        self._last_fetch = now
        try:
            rows = self._fetch_today() or []
        except Exception as e:
            self._log(f"[IC][RSI] today's minutes fetch failed {e!r}")
            return
        closed = sorted({t: c for t, c in rows if t + 60 <= now}.items())
        if closed and closed != self._today:
            self._today = closed
            self._recompute()

    def rsi_for_candle(self, ts: int) -> Optional[float]:
        try:
            now = self._clock()
            ts = minute_start(ts)
            if ts + 60 > now:
                return None                    # that candle has not closed
            self._roll_day(now)
            if ts not in self._series:
                self._refresh(now)
            if ts in self._series:
                return self._series[ts]
            # just closed, not in Kite's history yet: its close ≈ NIFTY now
            if self._today and self._today[-1][0] == ts - 60 and now - ts < 120:
                ltp = self._spot_ltp()
                if ltp:
                    vals = wilder_rsi_series(self._seed + [c for _t, c in self._today] + [ltp], self.period)
                    return vals[-1]
            return None
        except Exception as e:
            self._log(f"[IC][RSI] lookup failed {e!r}")
            return None
