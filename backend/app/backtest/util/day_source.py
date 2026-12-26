# backend/app/backtest/util/day_source.py
#
# ── DAY_SOURCE_20261226 ── where a NIFTY day's option candles come from.
#
# Until 31 Aug 2026 every day comes from the downloaded history (backtest.db, Dhan).
# From 1 Sep 2026 (the recorder's first day) a day has ONE source, picked by what is there:
#
#   recorded    the recorder graded the day clean            → the recorder's candles
#   downloaded  not clean (or never graded), and backtest.db
#               holds a whole downloaded chain for the day    → those candles alone
#   none        neither                                       → the day is left out of a run
#
# Until this change a day the recorder had not graded clean was left out whatever
# backtest.db held, so a download could not bring a partial day back, and a day after
# the recorder stops (no Kite subscription) could not be used at all.
#
# "Whole" = 15 or more calls and 15 or more puts with a downloaded token. A downloaded
# day holds 22 to 31 a side (ten strikes each side of the money, more as the market
# moves; measured on Jul–Aug 2026, Mar–Apr 2023 and Aug–Sep 2020); a stray contract
# left by an old fill is 1 or 2. The download writes a piece only when every strike of
# it has arrived, so a stopped download leaves whole days, not thin ones.
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Set
from urllib.parse import quote

from app.backtest.util import compact_store as _cs

FENCE = "DAY_SOURCE_20261226"
IST = timezone(timedelta(hours=5, minutes=30))
DHAN_TOKEN_FLOOR = 9_000_000_000        # = rec_db.DHAN_TOKEN_FLOOR = dhan_backfill._SURROGATE_BASE
WHOLE_SIDE = 15
SPOT_WHOLE = 360                        # of a session's 375 minutes


def day_start(day_iso) -> int:
    y, m, d = (int(x) for x in str(day_iso)[:10].split("-"))
    return int(datetime(y, m, d, tzinfo=IST).timestamp())


def open_ro(path) -> sqlite3.Connection:
    return sqlite3.connect("file:" + quote(str(path)) + "?mode=ro", uri=True, timeout=30)


def dhan_chain(conn, day_iso, underlying: str = "NIFTY") -> dict:
    lo = day_start(day_iso)
    return _cs.day_contracts(conn, underlying, lo, lo + 86400, DHAN_TOKEN_FLOOR)


def dhan_chain_whole(conn, day_iso, underlying: str = "NIFTY") -> bool:
    n = dhan_chain(conn, day_iso, underlying)
    return n["CE"] >= WHOLE_SIDE and n["PE"] >= WHOLE_SIDE


def dhan_whole_days(conn, days: Iterable, underlying: str = "NIFTY") -> List[str]:
    """The days of `days` (ISO) for which this history holds a whole downloaded chain."""
    return [str(d)[:10] for d in days if dhan_chain_whole(conn, d, underlying)]


def recorded_clean_days() -> Set[str]:
    """The days the recorder on this machine graded clean; empty without a recorder."""
    try:
        from app.recorder import rec_db as RD
        p = RD.db_path()
        if not p.exists():
            return set()
        c = open_ro(p)
        try:
            return {str(r[0]) for r in c.execute("SELECT day FROM day_status WHERE quality='clean'")}
        finally:
            c.close()
    except Exception:
        return set()


def spot_days_held(paths: Iterable, d_from, d_to, underlying: str = "NIFTY") -> Set[str]:
    """The days in [d_from, d_to] for which one of the files already holds a whole day of
    spot candles (360 or more of the 375 minutes)."""
    lo, hi = day_start(d_from), day_start(d_to) + 86400
    held: Set[str] = set()
    for p in paths:
        try:
            c = open_ro(p)
        except Exception:
            continue
        try:
            for n_day, n in c.execute(
                    "SELECT (ts + 19800) / 86400, COUNT(*) FROM backtest_candles_1m WHERE underlying=? "
                    "AND instrument_type='SPOT' AND ts>=? AND ts<? GROUP BY 1", (underlying, lo, hi)):
                if int(n or 0) >= SPOT_WHOLE:
                    held.add(datetime.fromtimestamp(int(n_day) * 86400, timezone.utc).date().isoformat())
        except Exception:
            pass
        finally:
            c.close()
    return held
