# backend/app/backtest/dhan/banknifty_backfill.py
#
# ── BNF_BACKFILL_20261225 ── BANKNIFTY spot 1m + expired option 1m candles from
# Dhan → ~/.scalp-app/backtest/corpus/BANKNIFTY.db (TD-354). DATA-ONLY, like
# everything in dhan/: no order code, live trading stays where it is.
#
# What was learnt on 25 Dec 2026 (probe on Anbu's account):
#   * The rolling expired-options endpoint serves BANKNIFTY when asked with the
#     INDEX id 25. The old note "returns empty for BANKNIFTY" came from asking
#     with 26009, the underlying number of Dhan's contract list.
#   * MONTH works for all five years, WEEK up to the last weekly (Nov 2024).
#   * ATM+10 has candles, ATM+11 has none: ten strikes each side is the limit.
#
# How it stores (same table as every corpus db, so the inventory and the candle
# source read it without change):
#   SPOT     /v2/charts/intraday, index id 25 → BANKNIFTYSPOT, bar-start stamps
#            (the stamp probe of dhan_spot_backfill, run on this index).
#   OPTIONS  front MONTH and front WEEK series, ATM-N..ATM+N, CE and PE. Dhan
#            gives no expiry date, so each day's contract is named by
#            util/banknifty_expiry.py and a holiday expiry is moved to the
#            trading day before, taken from the spot days in this db.
#   CHECK    after a run, every expired contract is looked at on its last day:
#            at the money, call + put should be worth almost only their
#            intrinsic value. One that is not was named wrongly, and is listed.
#
# A run can be stopped, or die with the 24-hour token, and be started again:
# finished pieces are remembered in bnf_backfill_done and skipped.

from __future__ import annotations

import shutil
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests

try:
    from app.event_bus.audit_logger import write_audit_log
except ImportError:                                        # outside the app
    def write_audit_log(msg: str) -> None:                 # type: ignore
        print(msg)

from app.backtest.dhan.dhan_client import DhanDataClient
from app.backtest.util.banknifty_expiry import (
    LAST_WEEKLY_EXPIRY, build_banknifty_option_symbol, is_monthly_expiry,
    monthly_expiry_for_day, shift_to_trading_day, weekly_expiry_for_day,
)
from app.backtest.util import compact_store as _cs   # ── COMPACT_CANDLES_20261225 ──

IST = timezone(timedelta(hours=5, minutes=30))
UNDERLYING = "BANKNIFTY"
BANKNIFTY_INDEX_SECURITY_ID = 25            # Dhan index id (probe 25 Dec 2026)
SPOT_TOKEN = 260105                         # Kite's NIFTY BANK index token
SPOT_SYMBOL = "BANKNIFTYSPOT"
MAX_ATM_WINDOW = 10                         # ATM+11 comes back empty
MIN_FREE_GB = 1.5                           # never fill the disk
GB_PER_MILLION_ROWS = 0.07                  # the smaller format, measured on 27.7M NIFTY candles (the usual one: 0.20)
_INTRADAY_URL = "https://api.dhan.co/v2/charts/intraday"
_SESSION_FROM_HM = "09:15:00"
_SESSION_TO_HM = "15:45:00"
_SPOT_CHUNK_DAYS = 14
_OPT_CHUNK_DAYS = 25
_GRID_ANCHOR = date(2020, 1, 1)             # fixed grid, so a second run asks for the same pieces
_SURROGATE_BASE = 9_000_000_000
_DEAD_CODES = ("806", "807", "808", "809", "810", "DH-901", "DH-902")
_MAX_ERRORS_IN_A_ROW = 10
LABEL_CHECK_MAX_PCT = 0.25                  # time value at the last minute, % of spot

_DDL = """
CREATE TABLE IF NOT EXISTS backtest_candles_1m (
    instrument_token  INTEGER NOT NULL,
    ts                INTEGER NOT NULL,
    underlying        TEXT    NOT NULL,
    tradingsymbol     TEXT    NOT NULL,
    instrument_type   TEXT    NOT NULL,
    strike            REAL    NOT NULL,
    expiry            TEXT    NOT NULL,
    open              REAL    NOT NULL,
    high              REAL    NOT NULL,
    low               REAL    NOT NULL,
    close             REAL    NOT NULL,
    volume            INTEGER NOT NULL DEFAULT 0,
    oi                INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (instrument_token, ts)
);
CREATE INDEX IF NOT EXISTS idx_bt1m_sym_ts
    ON backtest_candles_1m (tradingsymbol, ts);
CREATE INDEX IF NOT EXISTS idx_bt1m_under_exp_ts
    ON backtest_candles_1m (underlying, expiry, ts);
CREATE INDEX IF NOT EXISTS idx_bt1m_under_type_ts
    ON backtest_candles_1m (underlying, instrument_type, ts);
CREATE TABLE IF NOT EXISTS bnf_backfill_done (
    flag TEXT NOT NULL, d_from TEXT NOT NULL, d_to TEXT NOT NULL,
    strike TEXT NOT NULL, side TEXT NOT NULL, atm_rows INTEGER NOT NULL,
    PRIMARY KEY (flag, d_from, d_to, strike, side)
);
"""

_UPSERT = """
    INSERT INTO backtest_candles_1m
      (instrument_token, ts, underlying, tradingsymbol, instrument_type,
       strike, expiry, open, high, low, close, volume, oi)
    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(instrument_token, ts) DO UPDATE SET
       open=excluded.open, high=excluded.high, low=excluded.low,
       close=excluded.close, volume=excluded.volume, oi=excluded.oi,
       tradingsymbol=excluded.tradingsymbol, strike=excluded.strike,
       expiry=excluded.expiry, instrument_type=excluded.instrument_type
"""


class BankNiftyBackfillError(Exception):
    """A reason the run cannot go on, in words for the person."""


def _surrogate_token(key: str) -> int:
    h = 0
    for ch in key:
        h = (h * 131 + ord(ch)) & 0x7FFFFFFF
    return _SURROGATE_BASE + h


def _ist_day(epoch: int) -> date:
    return datetime.fromtimestamp(int(epoch), IST).date()


def free_gb(path: str) -> float:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(str(p)).free / 1e9


def _open(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    if not _cs.has_candles(conn):          # ── COMPACT_CANDLES_20261225 ── a new file starts in the smaller format
        _cs.create_compact(conn)
    _cs.ensure_schema(conn, _DDL)
    conn.commit()
    return conn


def _offsets(n: int) -> List[str]:
    out = ["ATM"]
    for i in range(1, n + 1):
        out += [f"ATM+{i}", f"ATM-{i}"]
    return out


def _opt_chunks(d0: date, d1: date) -> List[Tuple[date, date]]:
    """25-day pieces on a fixed grid, cut to d0..d1, newest first (the monthly
    era of today is the part people want first)."""
    k = (d0 - _GRID_ANCHOR).days // _OPT_CHUNK_DAYS
    out = []
    while True:
        start = _GRID_ANCHOR + timedelta(days=k * _OPT_CHUNK_DAYS)
        if start > d1:
            break
        out.append((max(start, d0), min(start + timedelta(days=_OPT_CHUNK_DAYS - 1), d1)))
        k += 1
    return out[::-1]


def plan(date_from: date, date_to: date, *, do_spot: bool = True,
         do_monthly: bool = True, do_weekly: bool = True,
         atm_window: int = MAX_ATM_WINDOW) -> Dict:
    """What a fresh run of this range asks for and about how much disk it
    takes. The size is an estimate from the stock corpus (rows x 0.22 GB per
    million), not a measurement."""
    n = max(0, min(int(atm_window), MAX_ATM_WINDOW))
    series = (2 * n + 1) * 2
    requests_n = 0
    rows = 0.0
    def _tdays(a: date, b: date) -> float:
        return max(0, (b - a).days + 1) * 5 / 7 * 0.97
    if do_spot:
        requests_n += -(-((date_to - date_from).days + 1) // _SPOT_CHUNK_DAYS)
        rows += _tdays(date_from, date_to) * 375
    if do_monthly:
        requests_n += len(_opt_chunks(date_from, date_to)) * series
        rows += _tdays(date_from, date_to) * 375 * series
    wk_to = min(date_to, LAST_WEEKLY_EXPIRY)
    if do_weekly and wk_to >= date_from:
        requests_n += len(_opt_chunks(date_from, wk_to)) * series
        rows += _tdays(date_from, wk_to) * 375 * series * 0.78   # a monthly week is the same contract
    return {"requests": int(requests_n), "rows": int(rows),
            "est_gb": round(rows / 1e6 * GB_PER_MILLION_ROWS, 1)}


# ── SPOT ────────────────────────────────────────────────────────────────────

def _fetch_index(client_id: str, token: str, dfrom: str, dto: str) -> dict:
    payload = {"securityId": str(BANKNIFTY_INDEX_SECURITY_ID),
               "exchangeSegment": "IDX_I", "instrument": "INDEX",
               "interval": "1", "oi": False, "fromDate": dfrom, "toDate": dto}
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "access-token": token, "client-id": client_id}
    last_err = "unknown"
    for attempt in range(3):
        try:
            r = requests.post(_INTRADAY_URL, json=payload, headers=headers, timeout=90)
            if r.status_code == 200:
                return r.json() or {}
            body = (r.text or "")[:200]
            for code in _DEAD_CODES:
                if code in body:
                    raise BankNiftyBackfillError(_dead_text(code))
            if "DH-907" in body:                     # "no data present"
                return {}
            last_err = f"HTTP {r.status_code}: {body}"
            if r.status_code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(3.0 * (attempt + 1))
                continue
            raise BankNiftyBackfillError(f"Dhan refused the spot request: {last_err}")
        except BankNiftyBackfillError:
            raise
        except Exception as e:
            last_err = str(e)
            if attempt < 2:
                time.sleep(3.0 * (attempt + 1))
                continue
    raise BankNiftyBackfillError(f"Could not reach Dhan: {last_err}")


def _dead_text(code: str) -> str:
    if code in ("806", "DH-902"):
        return (f"Dhan says the Data API is not active on this account ({code}). "
                "Subscribe to it on web.dhan.co, then press Backfill again.")
    return (f"Dhan says the access token is invalid or has expired ({code}). "
            "Paste a new one on the Connections page and press Backfill again: "
            "it goes on where it stopped.")


def detect_stamp_offset(client_id: str, token: str, today: Optional[date] = None) -> int:
    """0 when Dhan stamps a 1m bar at its start (09:15), -60 when at its close
    (09:16). Anything else: refuse rather than guess."""
    d = (today or date.today()) - timedelta(days=1)
    for _ in range(10):
        data = _fetch_index(client_id, token, f"{d} {_SESSION_FROM_HM}",
                            f"{d} {_SESSION_TO_HM}")
        ts = data.get("timestamp") or []
        if ts:
            first = datetime.fromtimestamp(int(ts[0]), IST)
            hm = first.hour * 60 + first.minute
            if hm == 9 * 60 + 15:
                return 0
            if hm == 9 * 60 + 16:
                return -60
            raise BankNiftyBackfillError(
                f"Dhan's first spot candle of {d} is stamped {first:%H:%M}, not "
                "09:15 or 09:16; not guessing how to place it.")
        d -= timedelta(days=1)
    raise BankNiftyBackfillError("Dhan returned no BANKNIFTY spot candles for the last ten days.")


def backfill_spot(*, db_path: str, client_id: str, access_token: str,
                  date_from: date, date_to: date,
                  progress_cb: Optional[Callable[[dict], None]] = None,
                  cancel_cb: Optional[Callable[[], bool]] = None,
                  today: Optional[date] = None, pause_s: float = 0.4) -> Dict:
    offset = detect_stamp_offset(client_id, access_token, today)
    chunks: List[Tuple[date, date]] = []
    cs = date_from
    while cs <= date_to:
        ce = min(cs + timedelta(days=_SPOT_CHUNK_DAYS - 1), date_to)
        chunks.append((cs, ce))
        cs = ce + timedelta(days=1)
    conn = _open(db_path)
    rows = calls = dupes = 0
    cancelled = False
    try:
        for i, (cfrom, cto) in enumerate(chunks, start=1):
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            data = _fetch_index(client_id, access_token,
                                f"{cfrom} {_SESSION_FROM_HM}", f"{cto} {_SESSION_TO_HM}")
            calls += 1
            ts = data.get("timestamp") or []
            o, h, lo, c = (data.get(k) or [] for k in ("open", "high", "low", "close"))
            v = data.get("volume") or [0] * len(ts)
            batch: Dict[int, tuple] = {}
            for j in range(len(ts)):                 # the last copy of a doubled stamp wins
                t = int(ts[j]) + offset
                batch[t] = (SPOT_TOKEN, t, UNDERLYING, SPOT_SYMBOL, "SPOT", 0, "",
                            float(o[j]), float(h[j]), float(lo[j]), float(c[j]),
                            int(v[j] or 0), 0)
            dupes += len(ts) - len(batch)
            if batch:
                _cs.upsert(conn, _UPSERT, list(batch.values()), on_conflict="replace")
                conn.commit()
            rows += len(batch)
            if progress_cb:
                progress_cb({"phase": "spot", "done": i, "planned": len(chunks),
                             "rows": rows, "chunk": f"{cfrom}..{cto}"})
            if pause_s:
                time.sleep(pause_s)
    finally:
        conn.close()
    return {"requests": calls, "rows_upserted": rows, "dupes_collapsed": dupes,
            "stamp_offset": offset, "cancelled": cancelled or None}


# ── OPTIONS ─────────────────────────────────────────────────────────────────

def _trading_days(conn: sqlite3.Connection) -> Tuple[frozenset, Optional[date]]:
    days = [r[0] for r in conn.execute(
        "SELECT DISTINCT date(ts,'unixepoch','+330 minutes') FROM backtest_candles_1m "
        "WHERE underlying=? AND instrument_type='SPOT'", (UNDERLYING,)) if r[0]]
    return frozenset(days), (date.fromisoformat(max(days)) if days else None)


class _Labeller:
    """day → (expiry, is_monthly) for one series kind, remembered per day."""

    def __init__(self, flag: str, trading_days: frozenset, last_known: Optional[date]):
        self._flag, self._days, self._last = flag, trading_days, last_known
        self._memo: Dict[date, Optional[Tuple[date, bool]]] = {}

    def of(self, day: date) -> Optional[Tuple[date, bool]]:
        if day not in self._memo:
            nominal = (monthly_expiry_for_day(day) if self._flag == "MONTH"
                       else weekly_expiry_for_day(day))
            if nominal is None:
                self._memo[day] = None
            else:
                monthly = True if self._flag == "MONTH" else is_monthly_expiry(nominal)
                self._memo[day] = (shift_to_trading_day(nominal, day, self._days, self._last),
                                   monthly)
        return self._memo[day]


def _series_rows(series, type_code: str, lab: _Labeller, days_seen: set,
                 expiries_seen: set) -> List[tuple]:
    out: Dict[Tuple[int, int], tuple] = {}
    n_close, n_strike = len(series.close), len(series.strike)
    for i in range(len(series)):
        if i >= n_close or i >= n_strike:
            continue
        strike = series.strike[i]
        if not strike:
            continue
        ts = int(series.timestamp[i])
        d = _ist_day(ts)
        got = lab.of(d)
        if got is None:
            continue
        expiry, monthly = got
        symbol = build_banknifty_option_symbol(expiry, strike, type_code, monthly)
        token = _surrogate_token(symbol)
        c = float(series.close[i])
        o = float(series.open[i]) if i < len(series.open) else c
        h = float(series.high[i]) if i < len(series.high) else c
        lo = float(series.low[i]) if i < len(series.low) else c
        vol = int(series.volume[i]) if i < len(series.volume) and series.volume[i] else 0
        oi = int(series.oi[i]) if i < len(series.oi) and series.oi[i] else 0
        out[(token, ts)] = (token, ts, UNDERLYING, symbol, type_code, float(strike),
                            expiry.isoformat(), o, h, lo, c, vol, oi)
        days_seen.add(d.isoformat())
        expiries_seen.add(expiry.isoformat())
    return list(out.values())


def backfill_options(*, db_path: str, client: DhanDataClient, date_from: date,
                     date_to: date, do_monthly: bool = True, do_weekly: bool = True,
                     atm_window: int = MAX_ATM_WINDOW,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None,
                     today: Optional[date] = None) -> Dict:
    today = today or datetime.now(IST).date()
    offs = _offsets(max(0, min(int(atm_window), MAX_ATM_WINDOW)))
    sides = [("CALL", "CE"), ("PUT", "PE")]
    jobs: List[Tuple[str, date, date]] = []
    if do_monthly:
        jobs += [("MONTH", a, b) for a, b in _opt_chunks(date_from, date_to)]
    wk_to = min(date_to, LAST_WEEKLY_EXPIRY)
    if do_weekly and wk_to >= date_from:
        jobs += [("WEEK", a, b) for a, b in _opt_chunks(date_from, wk_to)]
    planned = len(jobs) * len(offs) * len(sides)

    conn = _open(db_path)
    trading_days, last_known = _trading_days(conn)
    labellers = {f: _Labeller(f, trading_days, last_known) for f in ("MONTH", "WEEK")}
    done = calls = rows = skipped = empty = 0
    errors: List[str] = []
    in_a_row = 0
    days_seen: set = set()
    expiries_seen: set = set()
    report = lambda **extra: {"requests": calls, "rows_upserted": rows,
                              "pieces_skipped_done": skipped, "empty_pieces": empty,
                              "days_covered": len(days_seen),
                              "expiries": sorted(expiries_seen), "errors": errors,
                              "holiday_shift": "on" if trading_days else "off (no spot days)",
                              **extra}
    try:
        for flag, cfrom, cto in jobs:
            if free_gb(db_path) < MIN_FREE_GB:
                raise BankNiftyBackfillError(
                    f"Stopped: the disk is down to {free_gb(db_path):.1f} GB free. What was "
                    "downloaded is kept. Free some space and press Backfill again: it goes "
                    "on where it stopped.")
            window_shut = False
            for off in offs:                          # ATM first
                for dhan_side, type_code in sides:
                    if cancel_cb and cancel_cb():
                        conn.commit()
                        return report(cancelled=True)
                    done += 1
                    if progress_cb and (done % 5 == 0 or done == planned):
                        progress_cb({"phase": "options", "done": done, "planned": planned,
                                     "rows": rows, "chunk": f"{cfrom}..{cto}",
                                     "series": "monthly" if flag == "MONTH" else "weekly"})
                    if window_shut:
                        continue
                    key = (flag, cfrom.isoformat(), cto.isoformat(), off, type_code)
                    had = conn.execute(
                        "SELECT atm_rows FROM bnf_backfill_done WHERE flag=? AND d_from=? "
                        "AND d_to=? AND strike=? AND side=?", key).fetchone()
                    if had is not None:
                        skipped += 1
                        if off == "ATM" and type_code == "CE" and had[0] == 0:
                            window_shut = True
                        continue
                    try:
                        series = client.fetch_rolling_option(
                            expiry_flag=flag, expiry_code=1, strike=off,
                            option_type=dhan_side, from_date=cfrom.isoformat(),
                            to_date=cto.isoformat(),
                            security_id=BANKNIFTY_INDEX_SECURITY_ID, instrument="OPTIDX")
                        calls += 1
                        in_a_row = 0
                    except Exception as e:
                        text = str(e)
                        dead = next((c for c in _DEAD_CODES if f"error {c}" in text), None)
                        if dead:
                            raise BankNiftyBackfillError(_dead_text(dead))
                        if "DH-907" in text:           # "no data present"
                            series = None
                            calls += 1
                        else:
                            errors.append(f"{flag} {cfrom}..{cto} {off} {type_code}: {text[:160]}")
                            in_a_row += 1
                            if in_a_row >= _MAX_ERRORS_IN_A_ROW:
                                raise BankNiftyBackfillError(
                                    f"Stopped after {in_a_row} failed requests in a row. "
                                    f"Last: {text[:200]}")
                            continue
                    batch = _series_rows(series, type_code, labellers[flag], days_seen,
                                         expiries_seen) if series else []
                    if batch:
                        _cs.upsert(conn, _UPSERT, batch, on_conflict="replace")
                        rows += len(batch)
                    else:
                        empty += 1
                        if off == "ATM" and type_code == "CE":
                            window_shut = True        # market shut, or nothing listed then
                    if cto < today:                   # a piece that can still grow is asked again
                        conn.execute("INSERT OR REPLACE INTO bnf_backfill_done VALUES (?,?,?,?,?,?)",
                                     key + (len(batch),))
            conn.commit()
        return report()
    finally:
        conn.commit()
        conn.close()


# ── CHECK ───────────────────────────────────────────────────────────────────

def expiry_label_check(db_path: str) -> Dict:
    """Every contract that has expired should, in the last minutes of its last
    day, be worth about its intrinsic value at the money. `suspect` lists the
    ones that are not, or whose candles end before the day they are named for."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        top = conn.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? "
                           "AND instrument_type='SPOT'", (UNDERLYING,)).fetchone()[0]
        exps = [r[0] for r in conn.execute(
            "SELECT DISTINCT expiry FROM backtest_candles_1m WHERE underlying=? "
            "AND expiry<>'' ORDER BY expiry", (UNDERLYING,))]
        last_day = _ist_day(top) if top else None
        checked, suspect = 0, []
        for exp in exps:
            if last_day is None or date.fromisoformat(exp) >= last_day:
                continue                              # still trading, or no spot to judge by
            t1 = conn.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? "
                              "AND expiry=?", (UNDERLYING, exp)).fetchone()[0]
            if t1 is None:
                continue
            checked += 1
            if _ist_day(t1).isoformat() != exp:
                suspect.append({"expiry": exp, "why": f"candles end on {_ist_day(t1)}"})
                continue
            sp = conn.execute(
                "SELECT close FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                "AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (UNDERLYING, t1, t1 - 900)).fetchone()
            if not sp or not sp[0]:
                continue
            last: Dict[Tuple[float, str], float] = {}
            for strike, typ, close in conn.execute(
                    "SELECT strike, instrument_type, close FROM backtest_candles_1m "
                    "WHERE underlying=? AND expiry=? AND ts>? AND ts<=? ORDER BY ts",
                    (UNDERLYING, exp, t1 - 300, t1)):
                last[(strike, typ)] = close
            both = sorted((abs(k - sp[0]), k) for (k, t) in last if t == "CE" and (k, "PE") in last)
            if not both:
                continue
            k = both[0][1]
            pct = 100.0 * (last[(k, "CE")] + last[(k, "PE")] - abs(sp[0] - k)) / sp[0]
            if pct > LABEL_CHECK_MAX_PCT:
                suspect.append({"expiry": exp, "why": f"still {pct:.2f}% of spot in time value "
                                                      "at its last minute"})
        return {"expiries": len(exps), "checked": checked, "suspect": suspect}
    finally:
        conn.close()


# ── THE WHOLE RUN ───────────────────────────────────────────────────────────

def run_banknifty_backfill(*, db_path: str, client_id: str, access_token: str,
                           date_from: date, date_to: date, do_spot: bool = True,
                           do_monthly: bool = True, do_weekly: bool = True,
                           atm_window: int = MAX_ATM_WINDOW,
                           progress_cb: Optional[Callable[[dict], None]] = None,
                           cancel_cb: Optional[Callable[[], bool]] = None,
                           client: Optional[DhanDataClient] = None,
                           today: Optional[date] = None) -> Dict:
    if free_gb(db_path) < MIN_FREE_GB:
        raise BankNiftyBackfillError(
            f"Only {free_gb(db_path):.1f} GB is free on the disk; this needs at least "
            f"{MIN_FREE_GB} GB free to start.")
    report: Dict = {"underlying": UNDERLYING, "db": db_path}
    if do_spot:
        report["spot"] = backfill_spot(
            db_path=db_path, client_id=client_id, access_token=access_token,
            date_from=date_from, date_to=date_to, progress_cb=progress_cb,
            cancel_cb=cancel_cb, today=today)
        if report["spot"].get("cancelled"):
            report["cancelled"] = True
            return report
    if do_monthly or do_weekly:
        client = client or DhanDataClient(client_id, access_token, throttle_s=0.25)
        report["options"] = backfill_options(
            db_path=db_path, client=client, date_from=date_from, date_to=date_to,
            do_monthly=do_monthly, do_weekly=do_weekly, atm_window=atm_window,
            progress_cb=progress_cb, cancel_cb=cancel_cb, today=today)
        if report["options"].get("cancelled"):
            report["cancelled"] = True
            return report
        if progress_cb:
            progress_cb({"phase": "check"})
        report["label_check"] = expiry_label_check(db_path)
    o = report.get("options") or {}
    write_audit_log(
        f"[BACKTEST][BNF_BACKFILL] {date_from}→{date_to}: spot "
        f"{(report.get('spot') or {}).get('rows_upserted', 0)} rows, options "
        f"{o.get('rows_upserted', 0)} rows / {o.get('requests', 0)} requests / "
        f"{len(o.get('errors') or [])} errors, "
        f"{len((report.get('label_check') or {}).get('suspect') or [])} suspect expiries")
    return report
