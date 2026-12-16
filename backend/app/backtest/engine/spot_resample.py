# backend/app/backtest/engine/spot_resample.py
# ── STRAT_PRUNE_20261216 ── spot candle resampling shared by VET_V1 (backtest
# runner, live signal engine), the trade-replay overlays and parity. Moved
# verbatim out of the removed GC_V1 engine (gc_v1_engine.py) when GC, CBO and
# FVG left the app; no behaviour change.

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class TFCandle:
    """One resampled spot candle. `last1m_ts` = the ts of the LAST 1m bar
    that formed this candle — the minute whose option close the runner uses
    for any fill decided at this candle's close (D5)."""
    ts: int          # bucket start, epoch seconds (IST grid)
    open: float
    high: float
    low: float
    close: float
    last1m_ts: int


def resample_spot(candles_1m: List[dict], tf_min: int,
                  session_start_epoch: int) -> List[TFCandle]:
    """Session-anchored resample: buckets start at session_start + k*tf.
    1m bars BEFORE the session start (there are none on NSE, but the corpus
    has carried odd prints before) are dropped rather than folded into a
    phantom pre-session bucket. tf_min == 1 passes bars through 1:1 on the
    same dataclass so every consumer sees one shape."""
    tf_s = int(tf_min) * 60
    out: List[TFCandle] = []
    cur: Optional[TFCandle] = None
    cur_bucket = None
    for r in candles_1m:
        ts = int(r["ts"])
        if ts < session_start_epoch:
            continue
        bucket = session_start_epoch + ((ts - session_start_epoch) // tf_s) * tf_s
        if bucket != cur_bucket:
            if cur is not None:
                out.append(cur)
            cur_bucket = bucket
            cur = TFCandle(ts=bucket, open=float(r["open"]),
                           high=float(r["high"]), low=float(r["low"]),
                           close=float(r["close"]), last1m_ts=ts)
        else:
            cur.high = max(cur.high, float(r["high"]))
            cur.low = min(cur.low, float(r["low"]))
            cur.close = float(r["close"])
            cur.last1m_ts = ts
    if cur is not None:
        out.append(cur)
    return out
