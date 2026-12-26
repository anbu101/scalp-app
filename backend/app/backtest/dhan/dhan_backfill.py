# backend/app/backtest/dhan/dhan_backfill.py
#
# Backfill backtest.db's backtest_candles_1m table from Dhan's rolling expired-
# options data. Dhan is DATA-ONLY (never an order path). This fills the corpus
# with the REAL per-day front-week contracts live would have traded — closing
# the gap where Zerodha can't return expired-weekly history.
#
# MODEL (confirmed live):
#   For each strike offset in ATM-N..ATM+N and each side (CALL/PUT), we fetch a
#   ROLLING series over a <=30-day window. Dhan returns, per 1-min candle, the
#   absolute strike + spot for the front (expiryCode=1) weekly AS OF that day.
#   The series rolls identity at each Tuesday expiry. We therefore:
#     1) split candles by IST trading day,
#     2) compute each day's true expiry = expected_expiry_for_day(day)
#        (front Tuesday; monthly if last Tue of month),
#     3) synthesize the Zerodha tradingsymbol via build_nifty_symbol,
#     4) upsert each candle into backtest_candles_1m.
#
# Idempotent AND overlap-safe: each candle is written delete-then-insert keyed
# on (tradingsymbol, ts), so Dhan is authoritative for any minute it writes and
# can never double-count against an existing Zerodha row for the same
# contract-minute. Dhan rows still carry a STABLE surrogate token (reserved high
# range, no Kite collision) so the PK holds and re-runs don't duplicate.

from __future__ import annotations

import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from app.event_bus.audit_logger import write_audit_log
from app.backtest.dhan.dhan_client import DhanDataClient, RollingSeries
from app.backtest.engine.expiry_calendar import expected_expiry_for_day
from app.backtest.util.nifty_symbol import build_nifty_symbol, is_monthly_expiry
from app.backtest.util import compact_store as _cs   # ── COMPACT_CANDLES_20261225 ──

IST = timezone(timedelta(hours=5, minutes=30))

# Surrogate instrument_token space for Dhan-sourced rows. Real Zerodha NFO
# tokens are well below this; 9_000_000_000+ cannot collide.
_SURROGATE_BASE = 9_000_000_000


def _surrogate_token(tradingsymbol: str) -> int:
    """Stable per-symbol surrogate token (deterministic hash in reserved range)."""
    h = 0
    for ch in tradingsymbol:
        h = (h * 131 + ord(ch)) & 0x7FFFFFFF
    return _SURROGATE_BASE + h


def _ist_day(epoch: int) -> date:
    return datetime.fromtimestamp(epoch, IST).date()


def _offsets(n: int) -> List[str]:
    out = ["ATM"]
    for i in range(1, n + 1):
        out.append(f"ATM+{i}")
        out.append(f"ATM-{i}")
    return out


# ── DAY_SOURCE_20261226 ── what the BankNifty download on real Dhan showed (25–26 Dec
# 2026, DEF-309): the expired-options request answers at most TWO days (from and to one
# day apart, both included; from = to gives one day) and refuses a longer range with
# DH-905. The 25-day windows this download used until now therefore store nothing today. It now:
#   * asks only for the weekdays that are still missing: a day whose chain is already
#     whole in the history is not asked again (so a stopped run simply goes on), and a
#     day in `skip_days` (recorded on this machine) is never asked for;
#   * asks two neighbouring days in one request, a lone day alone; if Dhan refuses two
#     days it goes on day by day;
#   * asks the at-the-money call first: no candles means the market was shut, and the
#     other 41 requests of the piece are not made;
#   * writes a piece only when every strike and side of it has arrived, in one step, so
#     a failed or cancelled piece leaves no thin day behind (util/day_source.py counts
#     on that when it decides whether a day can be used);
#   * tries a request three times before it gives the piece up, stops after three
#     failed pieces in a row, and stops at once when Dhan refuses the login.
_RETRIES = 3
_RETRY_WAIT_S = (2.0, 6.0)
_MAX_FAILED_IN_A_ROW = 3
_AUTH_ERRORS = ("Dhan error 806", "Dhan error 807", "Dhan error 808", "Dhan error 809", "Dhan error 810")
_sleep = time.sleep


def _weekdays(d0: date, d1: date) -> List[date]:
    return [d0 + timedelta(days=n) for n in range((d1 - d0).days + 1)
            if (d0 + timedelta(days=n)).weekday() < 5]


def _pieces(days: List[date]) -> List[Tuple[date, date]]:
    """Two neighbouring calendar days go together; any other day alone."""
    out, i = [], 0
    while i < len(days):
        if i + 1 < len(days) and (days[i + 1] - days[i]).days == 1:
            out.append((days[i], days[i + 1]))
            i += 2
        else:
            out.append((days[i], days[i]))
            i += 1
    return out


def _ask(client, off: str, dhan_side: str, a: date, b: date):
    """One request, tried up to three times. None when Dhan has no candles for it."""
    last = None
    for n in range(_RETRIES):
        try:
            return client.fetch_rolling_option(
                expiry_flag="WEEK", expiry_code=1, strike=off, option_type=dhan_side,
                from_date=a.isoformat(), to_date=b.isoformat())
        except Exception as e:
            text = str(e)
            if "DH-907" in text:                       # "no data present"
                return None
            if "DH-905" in text or any(x in text for x in _AUTH_ERRORS):
                raise                                  # asking again will not help
            last = e
            if n + 1 < _RETRIES:
                _sleep(_RETRY_WAIT_S[min(n, len(_RETRY_WAIT_S) - 1)])
    raise last


def _fetch_piece(client, state: dict, off: str, dhan_side: str, a: date, b: date) -> Tuple[list, int]:
    """The answers for a..b (a list, one per request) and how many requests it took."""
    if a != b and not state.get("one_day"):
        try:
            return [_ask(client, off, dhan_side, a, b)], 1
        except Exception as e:
            if "DH-905" not in str(e):
                raise
        got = [_ask(client, off, dhan_side, d, d) for d in (a, b)]     # refused again: the error goes up
        state["one_day"] = True
        return got, 3
    days = [a] if a == b else [a, b]
    return [_ask(client, off, dhan_side, d, d) for d in days], len(days)


def backfill_nifty_dhan(
    *,
    db_path: str,
    client: DhanDataClient,
    date_from: date,
    date_to: date,
    atm_window: int = 10,           # ATM±10 (Dhan's max for index near expiry)
    progress_cb: Optional[Callable[[dict], None]] = None,
    cancel_cb: Optional[Callable[[], bool]] = None,
    skip_days: Optional[Iterable[str]] = None,   # ISO days never asked for (recorded on this machine)
    refetch: bool = False,                       # True: also ask for days whose chain is already whole
) -> Dict:
    """Backfill NIFTY weekly option candles from Dhan into backtest_candles_1m.

    Returns a report: {requests, rows_upserted, days_covered, expiries, errors} and, since
    DAY_SOURCE_20261226, days_asked / days_already / days_recorded / days_closed /
    days_failed / stopped.
    """
    from app.backtest.util import day_source as _DS
    offsets = _offsets(atm_window)
    sides = [("CALL", "CE"), ("PUT", "PE")]
    order = [(off, ds, tc) for off in offsets for (ds, tc) in sides]       # the at-the-money call is first
    total_calls = 0
    rows_upserted = 0
    errors: List[str] = []
    expiries_seen: set = set()
    days_seen: set = set()
    days_closed: List[str] = []
    days_failed: List[str] = []
    stopped: Optional[str] = None
    cancelled = False

    conn = sqlite3.connect(db_path, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        cur = conn.cursor()
        skip = {str(x)[:10] for x in (skip_days or ())}
        wanted = _weekdays(date_from, date_to)
        recorded = [d for d in wanted if d.isoformat() in skip]
        rest = [d for d in wanted if d.isoformat() not in skip]
        already = [] if refetch else [d for d in rest if _DS.dhan_chain_whole(conn, d.isoformat())]
        have = set(already)
        todo = [d for d in rest if d not in have]
        pieces = _pieces(todo)
        planned = len(pieces) * len(order)
        done = 0
        state: dict = {}
        failed_in_a_row = 0

        for n_piece, (a, b) in enumerate(pieces, start=1):
            label = a.isoformat() if a == b else f"{a}..{b}"
            piece_days = [a.isoformat()] if a == b else [a.isoformat(), b.isoformat()]
            got: List[Tuple[str, RollingSeries]] = []
            closed = False
            why = None
            for n_req, (off, dhan_side, type_code) in enumerate(order):
                if cancel_cb and cancel_cb():
                    cancelled = True
                    break
                done += 1
                if progress_cb and (done % 5 == 0 or done == planned):
                    progress_cb({"done": done, "planned": planned, "chunk": label, "offset": off,
                                 "side": type_code, "rows": rows_upserted,
                                 "piece": n_piece, "pieces": len(pieces)})
                try:
                    answers, n = _fetch_piece(client, state, off, dhan_side, a, b)
                    total_calls += n
                except Exception as e:
                    text = str(e)
                    if any(x in text for x in _AUTH_ERRORS):
                        raise
                    if "DH-905" in text:
                        text = ("Dhan refused the request for one day (DH-905). Dhan may have changed what it "
                                "accepts; nothing was stored for this piece. " + text)
                    why = f"{label} {off} {type_code}: {text}"
                    break
                answers = [s_ for s_ in answers if s_]
                if n_req == 0 and not answers:
                    closed = True                       # no at-the-money call: the market was shut
                    break
                got.extend((type_code, s_) for s_ in answers)
            if cancelled:
                break                                   # nothing of this piece was written
            done = n_piece * len(order)
            if why:
                errors.append(why)
                days_failed.extend(piece_days)
                failed_in_a_row += 1
                if failed_in_a_row >= _MAX_FAILED_IN_A_ROW:
                    stopped = (f"stopped after {_MAX_FAILED_IN_A_ROW} pieces in a row failed; the days before are "
                               "stored, run it again later for the rest")
                    break
                continue
            failed_in_a_row = 0
            if closed:
                days_closed.extend(piece_days)
                continue
            for type_code, series in got:               # the whole piece, one commit
                rows_upserted += _write_series(cur, series, type_code, days_seen, expiries_seen)
            conn.commit()
            days_closed.extend(d for d in piece_days if d not in days_seen)
    finally:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()

    report = {
        "requests": total_calls,
        "rows_upserted": rows_upserted,
        "days_covered": len(days_seen),
        "expiries": sorted(expiries_seen),
        "errors": errors,
        "days_asked": len(todo),
        "days_already": len(already),
        "days_recorded": len(recorded),
        "days_closed": sorted(set(days_closed)),
        "days_failed": sorted(set(days_failed)),
        "stopped": stopped,
    }
    if cancelled:
        report["cancelled"] = True
        return report
    write_audit_log(
        f"[DHAN_BACKFILL] done: {total_calls} calls, {rows_upserted} rows, "
        f"{len(days_seen)} days, {len(expiries_seen)} expiries, {len(errors)} errors, "
        f"{len(already)} days already stored, {len(recorded)} recorded days left alone"
        + (f" — {stopped}" if stopped else "")
    )
    return report


def _write_series(cur, series: RollingSeries, type_code: str,
                  days_seen: set, expiries_seen: set) -> int:
    """Split a rolling series by day, assign each day its front-week expiry,
    synthesize the symbol, and upsert. Returns rows written."""
    n = len(series)
    written = 0
    for i in range(n):
        ts = series.timestamp[i]
        # Skip incomplete rows defensively.
        if i >= len(series.strike) or i >= len(series.close):
            continue
        strike = series.strike[i]
        if not strike:
            continue
        d = _ist_day(ts)
        expiry = expected_expiry_for_day(d)   # front-week Tuesday for that day
        symbol = build_nifty_symbol(expiry, strike, type_code)
        token = _surrogate_token(symbol)

        o = series.open[i] if i < len(series.open) else series.close[i]
        h = series.high[i] if i < len(series.high) else series.close[i]
        lo = series.low[i] if i < len(series.low) else series.close[i]
        c = series.close[i]
        vol = int(series.volume[i]) if i < len(series.volume) and series.volume[i] else 0
        oi = int(series.oi[i]) if i < len(series.oi) and series.oi[i] else 0

        # OVERLAP-SAFE WRITE (delete-then-insert by symbol+ts):
        # The corpus PK is (instrument_token, ts). Zerodha rows carry real Kite
        # tokens; Dhan rows carry surrogate tokens — DIFFERENT PKs for the SAME
        # contract-minute. Without this delete, a Dhan backfill over dates the
        # Kite backfill already covers would leave TWO rows for the same
        # (tradingsymbol, ts), and the candle source (which keys on symbol/ts,
        # not token) would DOUBLE-COUNT that minute in replay.
        #
        # So we delete ANY existing row for this (tradingsymbol, ts) first —
        # Zerodha's or a prior Dhan run's — making Dhan authoritative for every
        # minute it writes. Re-runs stay idempotent (delete is a no-op the second
        # time except it removes the prior identical Dhan row, then re-inserts).
        cur.execute(
            "DELETE FROM backtest_candles_1m WHERE tradingsymbol = ? AND ts = ?",
            (symbol, ts),
        )
        _cs.upsert(cur.connection, """
            INSERT INTO backtest_candles_1m
              (instrument_token, ts, underlying, tradingsymbol, instrument_type,
               strike, expiry, open, high, low, close, volume, oi)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(instrument_token, ts) DO UPDATE SET
               open=excluded.open, high=excluded.high, low=excluded.low,
               close=excluded.close, volume=excluded.volume, oi=excluded.oi,
               tradingsymbol=excluded.tradingsymbol, strike=excluded.strike,
               expiry=excluded.expiry, instrument_type=excluded.instrument_type
            """,
            [(token, ts, "NIFTY", symbol, type_code, float(strike),
             expiry.isoformat(), float(o), float(h), float(lo), float(c), vol, oi)], on_conflict="replace")
        written += 1
        days_seen.add(d.isoformat())
        expiries_seen.add(expiry.isoformat())
    return written