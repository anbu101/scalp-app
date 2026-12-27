# backend/app/backtest/dhan/sensex_backfill.py
#
# ── SENSEX_BACKFILL_20261227 ── SENSEX index 1m + expired weekly option 1m
# candles from Dhan → ~/.scalp-app/backtest/corpus/SENSEX.db (TD-375).
# DATA-ONLY, like everything in dhan/: no order code, no strategy.
#
# The download itself is banknifty_backfill.py, run with the SENSEX IndexSpec
# below: same two-day pieces, same going on after a stop, same check of the
# expiry dates afterwards.
#
# What was seen on Anbu's account on 27 Dec 2026 (two probes, nothing stored):
#   * INDEX    /v2/charts/intraday, IDX_I, id 51. Candles from 4 Aug 2021;
#     nothing on 16 Jun 2021. The 2021 days asked (4 Aug, 22 Sep, 29 Dec) run
#     from 09:00 or 10:00 to about 17:00-17:54; 15 Jun 2022 and later are
#     09:15-15:29. So only 09:15-15:29 is stored.
#   * OPTIONS  the rolling request with BSE_FNO, id 51, WEEK. Nothing in June
#     2022; 6 of 736 minutes traded on 17 May 2023, 599 of 746 on 14 Jun 2023,
#     every minute in 2024 and 2025. ATM+10 has candles, ATM+11 has none.
#   * MONTHLY  thin (160 of 697 minutes traded on 2 Dec 2026), so the MONTH
#     series is not downloaded. The WEEK series holds the monthly contract in
#     its own last week.
#
# Not seen yet: a whole run on real Dhan. The first one will show whether an
# expiry is named wrongly; the check at the end lists those.

from __future__ import annotations

from datetime import date
from typing import Dict

from app.backtest.dhan import banknifty_backfill as _B
from app.backtest.dhan.banknifty_backfill import (   # noqa: F401  (the route and the tests read these here)
    MAX_ATM_WINDOW, MIN_FREE_GB, BankNiftyBackfillError as SensexBackfillError, free_gb,
)
from app.backtest.util.sensex_expiry import (   # noqa: F401
    FIRST_WEEKLY_DAY, build_sensex_option_symbol, is_monthly_expiry, weekly_expiry_for_day,
)

SENSEX_INDEX_SECURITY_ID = 51               # Dhan index id (probe 27 Dec 2026)
SPOT_TOKEN = 265                            # Kite's SENSEX index token
SPOT_SYMBOL = "SENSEXSPOT"

SENSEX = _B.IndexSpec(
    underlying="SENSEX", index_id=SENSEX_INDEX_SECURITY_ID, spot_token=SPOT_TOKEN,
    spot_symbol=SPOT_SYMBOL, fno_segment="BSE_FNO", weekly_for_day=weekly_expiry_for_day,
    is_monthly=is_monthly_expiry, symbol=build_sensex_option_symbol,
    weekly_from=FIRST_WEEKLY_DAY, spot_close_min=15 * 60 + 30, audit_tag="SENSEX_BACKFILL")


def plan(date_from: date, date_to: date, *, do_spot: bool = True, do_weekly: bool = True,
         atm_window: int = MAX_ATM_WINDOW) -> Dict:
    """Requests, disk and hours a fresh run of this range needs (an estimate)."""
    return _B.plan(date_from, date_to, do_spot=do_spot, do_monthly=False, do_weekly=do_weekly,
                   atm_window=atm_window, spec=SENSEX)


def expiry_label_check(db_path: str) -> Dict:
    return _B.expiry_label_check(db_path, SENSEX)


def run_sensex_backfill(**kw) -> Dict:
    """banknifty_backfill.run_index_backfill for SENSEX: index + front weekly."""
    return _B.run_index_backfill(spec=SENSEX, do_monthly=False, **kw)
