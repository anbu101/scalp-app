# backend/app/backtest/repo/volume_unknown.py
#
# ── VOL_UNKNOWN_20261212 ── (DEF-160) option candles whose volume is not known.
#
# The Sep–Oct 2026 option rows imported from the strategies' own chain captures
# (rec_capture_import, CAPTURE_IMPORT_20261212) carry prices only: volume is 0
# because the captures never saved it, not because nothing traded. A runner's
# liquidity gate (VET min_entry_volume) would refuse every one of them, so a
# recorded-data run took no VET entries from 1 Sep to mid-October 2026.
#
# The recorded-data dispatch (queue_worker._dispatch_recorded) sets UNKNOWN to
# the (tradingsymbol, ISO day) pairs the recorder logged as imported from
# captures; a runner's volume gate is not applied to those contract-days and
# the entries it lets through are counted. Default None: every other run is
# unchanged.
import contextvars as _cv
from typing import FrozenSet, Optional, Tuple

UNKNOWN: "_cv.ContextVar[Optional[FrozenSet[Tuple[str, str]]]]" = _cv.ContextVar(
    "volume_unknown_contract_days", default=None)


def is_unknown(tradingsymbol: str, day) -> bool:
    s = UNKNOWN.get()
    if not s:
        return False
    d = day.isoformat() if hasattr(day, "isoformat") else str(day)[:10]
    return (str(tradingsymbol), d) in s
