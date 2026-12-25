# backend/app/backtest/util/banknifty_expiry.py
#
# ── BNF_BACKFILL_20261225 ── BANKNIFTY option expiry dates, 2021 onwards, and
# the Zerodha-style symbol for each. Dhan's rolling expired-options data gives
# the strike and the spot on every candle but NOT the expiry date, so the
# backfill has to name the contract itself. Backtest data only: nothing here is
# read by live trading.
#
# The rules (NSE circulars):
#   WEEKLY   Thursday until 1 Sep 2023, Wednesday from 4 Sep 2023, the last one
#            on 13 Nov 2024 (BANKNIFTY weeklies were stopped after that). In a
#            week that holds the monthly expiry, the monthly IS that week's
#            contract: while the monthly was a Thursday and the weeklies a
#            Wednesday (Sep 2023 - Feb 2024) that week has no Wednesday expiry.
#   MONTHLY  last Thursday until Feb 2024, last Wednesday Mar - Dec 2024,
#            last Thursday Jan - Aug 2025, last Tuesday from Sep 2025.
#   HOLIDAY  an expiry on a market holiday moves to the trading day before.
#            This module returns the day by the rule ("nominal"); the backfill
#            moves it with shift_to_trading_day(), from the days it has data for.

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Optional

_TUE, _WED, _THU = 1, 2, 3                      # date.weekday()
WEEKLY_WEDNESDAY_FROM = date(2023, 9, 4)
LAST_WEEKLY_EXPIRY = date(2024, 11, 13)
_MONTHLY_WED_FIRST = date(2024, 3, 1)
_MONTHLY_WED_LAST = date(2024, 12, 1)
_MONTHLY_TUE_FIRST = date(2025, 9, 1)

_MON3 = {1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MAY", 6: "JUN",
         7: "JUL", 8: "AUG", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC"}
_MCODE = {1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8",
          9: "9", 10: "O", 11: "N", 12: "D"}


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    d = nxt - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def monthly_expiry_of(year: int, month: int) -> date:
    """The monthly expiry of that month, by the rule (no holiday move)."""
    first = date(year, month, 1)
    if first >= _MONTHLY_TUE_FIRST:
        wd = _TUE
    elif _MONTHLY_WED_FIRST <= first <= _MONTHLY_WED_LAST:
        wd = _WED
    else:
        wd = _THU
    return _last_weekday_of_month(year, month, wd)


def monthly_expiry_for_day(day: date) -> date:
    """The front monthly expiry on `day`: this month's, or next month's once
    this month's has passed."""
    exp = monthly_expiry_of(day.year, day.month)
    if exp >= day:
        return exp
    y, m = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return monthly_expiry_of(y, m)


def is_monthly_expiry(expiry: date) -> bool:
    return expiry == monthly_expiry_of(expiry.year, expiry.month)


def _is_weekly_expiry(c: date) -> bool:
    monthly = monthly_expiry_of(c.year, c.month)
    if c == monthly:
        return True
    wd = _THU if c < WEEKLY_WEDNESDAY_FROM else _WED
    if c.weekday() != wd:
        return False
    # the Wednesday right before a Thursday monthly: that week trades the monthly
    return not (wd == _WED and monthly.weekday() == _THU and (monthly - c).days == 1)


def weekly_expiry_for_day(day: date) -> Optional[date]:
    """The front weekly expiry on `day` (the monthly, in its own week), or
    None after the last BANKNIFTY weekly (13 Nov 2024)."""
    if day > LAST_WEEKLY_EXPIRY:
        return None
    for i in range(8):
        c = day + timedelta(days=i)
        if _is_weekly_expiry(c):
            return c
    return None                                              # pragma: no cover


def shift_to_trading_day(expiry: date, day: date, trading_days: Iterable[str],
                         last_known: Optional[date]) -> date:
    """Move an expiry that fell on a market holiday to the trading day before.
    `trading_days` are ISO days known to have traded; `last_known` is the last
    of them. An expiry after `last_known` is left alone (not known yet), and
    the result is never before `day` itself."""
    if last_known is None or expiry > last_known:
        return expiry
    days = trading_days if isinstance(trading_days, (set, frozenset)) else set(trading_days)
    cur = expiry
    for _ in range(5):
        if cur.isoformat() in days:
            return cur if cur >= day else expiry
        cur -= timedelta(days=1)
    return expiry


def build_banknifty_option_symbol(expiry: date, strike, opt_type: str,
                                  monthly: bool) -> str:
    """Zerodha style: BANKNIFTY26DEC64200CE for a monthly, BANKNIFTY2461249800CE
    for a weekly (year, month code, day). `monthly` is asked for, not worked
    out here, because a holiday may have moved the date off the rule's day."""
    t = opt_type.upper()
    if t not in ("CE", "PE"):
        raise ValueError("opt_type must be CE or PE")
    yy = expiry.year % 100
    k = int(round(float(strike)))
    if monthly:
        return f"BANKNIFTY{yy:02d}{_MON3[expiry.month]}{k}{t}"
    return f"BANKNIFTY{yy:02d}{_MCODE[expiry.month]}{expiry.day:02d}{k}{t}"
