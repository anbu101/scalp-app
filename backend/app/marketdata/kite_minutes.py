# backend/app/marketdata/kite_minutes.py
#
# ── OUTAGE_CATCHUP_20261224 ── one contract's 1-minute candles from Kite, as plain dicts.
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

IST = timezone(timedelta(hours=5, minutes=30))


def _epoch(d) -> int:
    if isinstance(d, str):
        d = datetime.fromisoformat(d)
    return int((d if d.tzinfo else d.replace(tzinfo=IST)).timestamp())


def minute_candles(kite, token, lo_ts: int, hi_ts: int) -> List[dict]:
    """[{ts, open, high, low, close}] oldest first, for the minutes that START in
    lo_ts..hi_ts. Raises when Kite cannot be asked; [] = Kite has none."""
    if kite is None or not token:
        raise RuntimeError("no Kite session or no contract token")

    def s(t):
        return datetime.fromtimestamp(int(t), IST).strftime("%Y-%m-%d %H:%M:%S")
    out = [{"ts": _epoch(r["date"]), "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"])}
           for r in kite.historical_data(int(token), s(lo_ts), s(hi_ts + 59), "minute") or []]
    return sorted((c for c in out if lo_ts <= c["ts"] <= hi_ts), key=lambda c: c["ts"])
