# backend/app/backtest/tools/relabel_expiry_era.py
#
# ── EXPIRY_ERA relabel (one-time corpus repair, 2026-07-16) ─────────────
#
# WHY: dhan_backfill synthesizes each option row's expiry + tradingsymbol at
# write time via expected_expiry_for_day(). That function used to hardcode
# TUESDAY for the whole corpus window, so every NIFTY option row for trading
# days BEFORE 2025-09-01 carries a Tuesday expiry label that never existed —
# the real contracts expired THURSDAYS. The candle DATA is correct (Dhan's
# front-weekly series is the true contract); only the labels are wrong.
#
# WHAT THIS DOES: for every affected trading day it recomputes the correct
# era-aware expiry and rewrites `expiry` and `tradingsymbol` in place
# (backtest_candles_1m, and backtest_candles_1s when populated). Idempotent —
# rerunning finds nothing to fix. NIFTY only; refuses other underlyings
# (BANKNIFTY's Thu→Wed→monthly-only history is NOT modeled — see handoff).
#
# USAGE (from backend/, app importable):
#   python3 -m app.backtest.tools.relabel_expiry_era \
#       --db ~/.scalp-app/backtest/backtest.db            # DRY RUN (default)
#   python3 -m app.backtest.tools.relabel_expiry_era \
#       --db ~/.scalp-app/backtest/backtest.db --apply    # writes
#
# SAFETY: dry-run by default; --apply runs inside one transaction; BACK UP
# THE DB FIRST (cp backtest.db backtest.db.bak — ~25M rows, the file is
# large; ensure disk space). Expect the relabel to touch every pre-Sep-2025
# option row, so --apply can take a few minutes.

from __future__ import annotations

import argparse
import sqlite3
from datetime import date, datetime, timedelta, timezone

from app.backtest.engine.expiry_calendar import (
    LAST_THURSDAY_EXPIRY, expected_expiry_for_day,
)
from app.backtest.util.nifty_symbol import build_nifty_symbol

IST = timezone(timedelta(hours=5, minutes=30))


def _ist_day(ts: int) -> date:
    return datetime.fromtimestamp(ts, tz=IST).date()


def _day_bounds_utc(d: date) -> tuple[int, int]:
    start = int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())
    return start, start + 86400


def relabel(db_path: str, apply: bool) -> None:
    conn = sqlite3.connect(db_path, timeout=60)
    cur = conn.cursor()

    tables = []
    for t in ("backtest_candles_1m", "backtest_candles_1s"):
        try:
            n = cur.execute(
                f"SELECT COUNT(*) FROM {t} WHERE instrument_type IN ('CE','PE')"
            ).fetchone()[0]
        except sqlite3.OperationalError:
            continue
        if n:
            tables.append(t)
    if not tables:
        print("no option rows found — nothing to do")
        conn.close()
        return

    cutoff_day = LAST_THURSDAY_EXPIRY + timedelta(days=5)  # relabel window end
    total_rows = total_groups = 0
    plan: list[tuple[str, str, str, str, int, int]] = []

    for t in tables:
        # distinct (day, symbol, strike, side, stored expiry) groups, pre-era
        rows = cur.execute(f"""
            SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') AS day,
                   tradingsymbol, strike, instrument_type, expiry
            FROM {t}
            WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE')
              AND ts < ?
            ORDER BY day
        """, (int(datetime(cutoff_day.year, cutoff_day.month, cutoff_day.day,
                           tzinfo=IST).timestamp()),)).fetchall()
        for day_s, sym, strike, side, stored_exp in rows:
            d = date.fromisoformat(day_s)
            want = expected_expiry_for_day(d)
            if stored_exp == want.isoformat():
                continue  # already correct (idempotency)
            new_sym = build_nifty_symbol(want, strike, side)
            lo, hi = _day_bounds_utc(d)
            n = cur.execute(
                f"SELECT COUNT(*) FROM {t} WHERE tradingsymbol=? AND ts>=? AND ts<?",
                (sym, lo, hi)).fetchone()[0]
            plan.append((t, day_s, f"{sym} exp {stored_exp}",
                         f"{new_sym} exp {want.isoformat()}", lo, n))
            total_rows += n
            total_groups += 1
            if apply:
                cur.execute(
                    f"""UPDATE {t} SET expiry=?, tradingsymbol=?
                        WHERE tradingsymbol=? AND ts>=? AND ts<?""",
                    (want.isoformat(), new_sym, sym, lo, hi))

    if not plan:
        print("corpus labels already era-correct — nothing to do")
        conn.close()
        return

    # compact report: first/last few groups + totals
    print(f"{'APPLYING' if apply else 'DRY RUN'}: {total_groups} "
          f"(day × contract) groups, {total_rows} rows across {tables}")
    for row in plan[:5]:
        print(f"  {row[0]} {row[1]}: {row[2]}  →  {row[3]}  ({row[5]} rows)")
    if len(plan) > 10:
        print(f"  ... {len(plan) - 10} more groups ...")
    for row in plan[-5:]:
        print(f"  {row[0]} {row[1]}: {row[2]}  →  {row[3]}  ({row[5]} rows)")

    if apply:
        conn.commit()
        print("COMMITTED. Verify with the era-audit query in the handoff.")
    else:
        conn.rollback()
        print("No changes written (dry run). Re-run with --apply after backup.")
    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Era-aware expiry relabel (NIFTY)")
    ap.add_argument("--db", required=True, help="path to backtest.db")
    ap.add_argument("--apply", action="store_true",
                    help="write changes (default: dry run)")
    a = ap.parse_args()
    import os
    relabel(os.path.expanduser(a.db), a.apply)