# backend/app/backtest/util/index_days.py
#
# ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) which recorded Sensex / BankNifty days a backtest may read, and the words
# a run says about days whose candles are not stored. Used by the Sphinx and the Beacon runner.
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Set

from app.backtest.util.day_source import open_ro

IST = timezone(timedelta(hours=5, minutes=30))
CALENDAR_FROM = date(2026, 1, 1)          # the app's list of holidays starts here: before it a weekday without candles proves nothing
NAMED = 10                                # so many days are named one by one


def recorded_path(db_path, underlying: str) -> Path:
    """recorder/<UNDERLYING>.db beside the db_path of a run."""
    return Path(str(db_path)).parent / "recorder" / f"{underlying}.db"


def whole_days(path) -> Set[str]:
    """The days (ISO) a recorder file holds whole; empty without the file. Never raises."""
    try:
        if not Path(path).is_file():
            return set()
        c = open_ro(path)
        try:
            return {str(r[0]) for r in c.execute("SELECT day FROM day_status WHERE quality='clean'")}
        finally:
            c.close()
    except Exception:
        return set()


def finished_sessions(d0: date, d1: date, now: Optional[datetime] = None) -> List[date]:
    """The exchange's trading days from d0 to d1 that are over (today from 15:30 on), as far back as the calendar goes."""
    from app.utils.market_hours import is_trading_day
    now = now or datetime.now(IST)
    last = min(d1, now.date() if now.hour * 60 + now.minute >= 930 else now.date() - timedelta(days=1))
    d, out = max(d0, CALENDAR_FROM), []
    while d <= last:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def and_list(words: List[str]) -> str:
    return " and ".join([", ".join(words[:-1])] * (len(words) > 1) + words[-1:])


def days_words(days: Iterable[date]) -> str:
    """"28 and 29 Dec 2026", "31 Dec 2026 and 1 Jan 2027"; of many days the first ones, how many more, and the last."""
    ds = sorted(set(days))
    more, last = len(ds) - NAMED, ds[-1] if ds else None
    if more > 1:
        ds = ds[:NAMED]
    out = []
    for i, d in enumerate(ds):
        nxt = ds[i + 1] if i + 1 < len(ds) else None
        same_year = nxt is not None and nxt.year == d.year
        out.append(str(d.day) + ("" if same_year and nxt.month == d.month else d.strftime(" %b")) + ("" if same_year else d.strftime(" %Y")))   # ui-ok: the run's own words, also in the CSV
    s = and_list(out)
    return s if more <= 1 else ", ".join(out) + f" and {more} more days up to {last.day} {last.strftime('%b %Y')}"   # ui-ok: the same


GET_THEM = "Download them on Backtest, Backfill."


def these(days: Iterable[date]) -> str:
    return "this day" if len(set(days)) == 1 else "these days"
