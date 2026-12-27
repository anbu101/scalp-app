# backend/app/backtest/util/sensex_expiry.py
#
# ── SENSEX_BACKFILL_20261227 ── SENSEX weekly option expiry dates since BSE
# started them again (15 May 2023), and the Zerodha-style name of each
# contract (TD-375). Dhan's rolling expired-options data gives the strike and
# the index on every candle but NOT the expiry date, so the download has to
# name the contract itself. Backtest data only: nothing here is read by live
# trading.
#
# The rules (BSE notices):
#   WEEKLY   Friday from the first one, 19 May 2023, to 3 Jan 2025.
#            Tuesday from 7 Jan 2025 to 26 Aug 2025 (notice 20241128-70:
#            "contracts expiring after January 3, 2025").
#            Thursday from 4 Sep 2025 (notice 20250623-59: the contract of
#            Tue 2 Sep 2025 became Thu 4 Sep 2025, so that week has no
#            Tuesday expiry).
#   MONTHLY  the last such weekday of the month: Friday to Dec 2024, Tuesday
#            Jan - Aug 2025, Thursday from Sep 2025. In its own week the
#            monthly IS that week's contract and is named like a monthly.
#   HOLIDAY  an expiry on a market holiday moves to the trading day before.
#            This module returns the day by the rule; the download moves it
#            with banknifty_expiry.shift_to_trading_day(), from the days it
#            has index candles for.

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from app.backtest.util.banknifty_expiry import _MCODE, _MON3, _last_weekday_of_month

_TUE, _THU, _FRI = 1, 3, 4                      # date.weekday()
FIRST_WEEKLY_DAY = date(2023, 5, 15)            # the day the weekly contracts started trading
LAST_FRIDAY_EXPIRY = date(2025, 1, 3)
THURSDAY_FROM = date(2025, 9, 1)
_MONTHLY_TUE_FIRST = date(2025, 1, 1)


def _weekday_of(expiry: date) -> int:
    """The weekday an expiry on or about this date falls on."""
    if expiry <= LAST_FRIDAY_EXPIRY:
        return _FRI
    return _TUE if expiry < THURSDAY_FROM else _THU


def monthly_expiry_of(year: int, month: int) -> date:
    """The monthly expiry of that month, by the rule (no holiday move)."""
    first = date(year, month, 1)
    wd = _FRI if first < _MONTHLY_TUE_FIRST else (_TUE if first < THURSDAY_FROM else _THU)
    return _last_weekday_of_month(year, month, wd)


def is_monthly_expiry(expiry: date) -> bool:
    return expiry == monthly_expiry_of(expiry.year, expiry.month)


def weekly_expiry_for_day(day: date) -> Optional[date]:
    """The front weekly expiry on `day` (the monthly, in its own week), or
    None before the weekly contracts existed."""
    if day < FIRST_WEEKLY_DAY:
        return None
    for i in range(14):                         # 27 Aug - 4 Sep 2025 is nine days
        c = day + timedelta(days=i)
        if c.weekday() == _weekday_of(c):
            return c
    return None                                 # pragma: no cover


def build_sensex_option_symbol(expiry: date, strike, opt_type: str, monthly: bool) -> str:
    """Zerodha style: SENSEX26DEC85000CE for a monthly, SENSEX2461477000CE for
    a weekly (year, month code, day). `monthly` is asked for, not worked out
    here, because a holiday may have moved the date off the rule's day."""
    t = opt_type.upper()
    if t not in ("CE", "PE"):
        raise ValueError("opt_type must be CE or PE")
    yy = expiry.year % 100
    k = int(round(float(strike)))
    if monthly:
        return f"SENSEX{yy:02d}{_MON3[expiry.month]}{k}{t}"
    return f"SENSEX{yy:02d}{_MCODE[expiry.month]}{expiry.day:02d}{k}{t}"
