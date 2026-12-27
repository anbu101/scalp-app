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
#
# ── BNF_TWO_DAY_20261226 ── what the first real run (25 Dec 2026) showed:
#   * OPTIONS  Dhan answers at most TWO days of expired-option candles a
#     request (its page says one). A longer range is refused with DH-905, so
#     the 25-day pieces never stored a candle (DEF-309). Pieces are two days
#     now; if Dhan refuses two, the run goes on day by day.
#   * SPOT     Dhan stamps a 1m candle at its START, but leaves out the candle
#     that starts at the from-time. Asked from 09:15:00, the first day of an
#     answer began at 09:16, the stamp test read that as "stamped at the
#     close" and every candle was stored a minute early (DEF-310); the first
#     day of each piece also lost its 09:15 candle (DEF-311). Spot is asked
#     from before the open now, each piece starts a few days early, and the
#     stamp test reads a day that is not the first day of the answer.
#   * HOW FAR BACK  Asked on 25 Dec 2026, Dhan had BankNifty option candles
#     from 4 Aug 2021 on and none before (ten dates back to Jan 2020 came back
#     empty). The index before 21 Sep 2021 has holes: most days start at 09:59.
#
# ── SENSEX_BACKFILL_20261227 ── the same download for another index (TD-375).
# What differs between one index and the next is held in an IndexSpec; every
# function takes one and stands on BANKNIFTY when none is given, so nothing
# changes for BankNifty. SENSEX is in sensex_backfill.py.

from __future__ import annotations

import shutil
import sqlite3
import time
from dataclasses import dataclass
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
_SESSION_FROM_HM = "09:00:00"                # BNF_TWO_DAY_20261226: before the open, Dhan leaves out the candle AT the from-time
_SESSION_TO_HM = "15:45:00"
_SESSION_OPEN_MIN = 9 * 60 + 15             # nothing before 09:15 is a spot candle
_SPOT_CHUNK_DAYS = 14
_SPOT_LEAD_DAYS = 5                         # a spot piece is asked from a few days early: its own first day is then never the answer's first
_OPT_CHUNK_DAYS = 2                         # BNF_TWO_DAY_20261226: Dhan answers two days of expired options a request, no more (DEF-309)
_SECONDS_PER_REQUEST = 0.65                 # measured on the first real run, 25 Dec 2026
_GRID_ANCHOR = date(2020, 1, 1)             # fixed grid, so a second run asks for the same pieces
_SURROGATE_BASE = 9_000_000_000
_DEAD_CODES = ("806", "807", "808", "809", "810", "DH-901", "DH-902")
_MAX_ERRORS_IN_A_ROW = 10
# ── BACKFILL_OUTAGE_20261227 ── (TD-381) a few minutes without internet no longer end a run of hours
OUTAGE_WAIT_S = 30 * 60                     # how long a run waits for Dhan to answer again before it stops
_OUTAGE_STEP_CAP_S = 120.0                  # one step counts at most this: a machine that slept has not waited
_sleep, _now = time.sleep, time.monotonic   # the tests put their own clock here
LABEL_CHECK_MAX_PCT = 0.25                  # time value at the last minute, % of spot
_SETTLE_WINDOW_S = 30 * 60                  # EXPIRY_CHECK_SETTLE_20261227: the half hour whose average an expiring option was priced on until July 2026


@dataclass(frozen=True)
class IndexSpec:
    """SENSEX_BACKFILL_20261227: what differs between one index and the next."""
    underlying: str
    index_id: int                               # Dhan's id of the index
    spot_token: int
    spot_symbol: str
    fno_segment: str                            # Dhan's name of the exchange its options trade on
    weekly_for_day: Callable[[date], Optional[date]]
    is_monthly: Callable[[date], bool]
    symbol: Callable[..., str]
    monthly_for_day: Optional[Callable[[date], date]] = None   # None: no monthly series is downloaded
    weekly_from: Optional[date] = None          # weekly candles are asked for from this day ...
    weekly_to: Optional[date] = None            # ... to this day
    spot_close_min: Optional[int] = None        # index candles from this minute of the day on are left out
    audit_tag: str = "BNF_BACKFILL"


BANKNIFTY = IndexSpec(
    underlying=UNDERLYING, index_id=BANKNIFTY_INDEX_SECURITY_ID, spot_token=SPOT_TOKEN,
    spot_symbol=SPOT_SYMBOL, fno_segment="NSE_FNO", weekly_for_day=weekly_expiry_for_day,
    is_monthly=is_monthly_expiry, symbol=build_banknifty_option_symbol,
    monthly_for_day=monthly_expiry_for_day, weekly_to=LAST_WEEKLY_EXPIRY)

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


def _weekdays(a: date, b: date) -> List[date]:
    return [a + timedelta(days=n) for n in range((b - a).days + 1)
            if (a + timedelta(days=n)).weekday() < 5]


def _opt_chunks(d0: date, d1: date) -> List[Tuple[date, date]]:
    """Two-day pieces on a fixed grid, cut to d0..d1, newest first (the monthly
    era of today is the part people want first). A piece that is all weekend
    is left out: there is nothing to ask for."""
    k = (d0 - _GRID_ANCHOR).days // _OPT_CHUNK_DAYS
    out = []
    while True:
        start = _GRID_ANCHOR + timedelta(days=k * _OPT_CHUNK_DAYS)
        if start > d1:
            break
        a, b = max(start, d0), min(start + timedelta(days=_OPT_CHUNK_DAYS - 1), d1)
        if _weekdays(a, b):
            out.append((a, b))
        k += 1
    return out[::-1]


def _weekly_range(spec: IndexSpec, date_from: date, date_to: date) -> Tuple[date, date]:
    """The part of the range in which the index had weekly contracts."""
    return (max(date_from, spec.weekly_from) if spec.weekly_from else date_from,
            min(date_to, spec.weekly_to) if spec.weekly_to else date_to)


def plan(date_from: date, date_to: date, *, do_spot: bool = True,
         do_monthly: bool = True, do_weekly: bool = True,
         atm_window: int = MAX_ATM_WINDOW, spec: IndexSpec = BANKNIFTY) -> Dict:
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
    if do_monthly and spec.monthly_for_day:
        requests_n += len(_opt_chunks(date_from, date_to)) * series
        rows += _tdays(date_from, date_to) * 375 * series
    wk_from, wk_to = _weekly_range(spec, date_from, date_to)
    if do_weekly and wk_to >= wk_from:
        shared = 0.78 if spec.monthly_for_day else 1.0           # a monthly week is the same contract
        requests_n += len(_opt_chunks(wk_from, wk_to)) * series
        rows += _tdays(wk_from, wk_to) * 375 * series * shared
    return {"requests": int(requests_n), "rows": int(rows),
            "est_gb": round(rows / 1e6 * GB_PER_MILLION_ROWS, 1),
            "est_hours": round(requests_n * _SECONDS_PER_REQUEST / 3600.0, 1)}


# ── BACKFILL_OUTAGE_20261227 BEGIN ── waiting for Dhan to be reachable again (TD-381)
class _Unreachable(BankNiftyBackfillError):
    """The request got no answer at all: no internet, no name lookup, a timeout."""


class _WaitCancelled(Exception):
    """Cancel was pressed while the run was waiting."""


def _unreachable(e: Exception) -> bool:
    return isinstance(e, _Unreachable) or "network error" in str(e)   # dhan_client's words for "no answer"


class _Outage:
    """Asks Dhan again while it cannot be reached: after 5, 10 and 20 seconds, then
    every 30, for OUTAGE_WAIT_S in all. Nothing is skipped meanwhile, so the run
    goes on at the same piece. `waited_s` is every wait of the run together,
    `waiting_s` the one going on now (None while Dhan answers)."""

    def __init__(self, spec: "IndexSpec", cancel_cb: Optional[Callable[[], bool]] = None,
                 tell: Optional[Callable[[], None]] = None):
        self.spec, self.cancel_cb, self.tell = spec, cancel_cb, tell
        self.waited_s = 0.0
        self.waiting_s: Optional[float] = None

    def ride(self, call, *args):
        tries = 0
        while True:
            mark = _now()
            try:
                got = call(*args)
            except Exception as e:
                if not _unreachable(e):
                    self.waiting_s = None
                    raise
                if tries == 0:
                    self.waiting_s = 0.0
                    write_audit_log(f"[BACKTEST][{self.spec.audit_tag}] Dhan cannot be reached; asking again "
                                    f"for up to {OUTAGE_WAIT_S // 60} min: {str(e)[:160]}")
                self._count(mark)
                if self.waiting_s >= OUTAGE_WAIT_S:
                    self.waiting_s = None
                    raise BankNiftyBackfillError(
                        f"Stopped: Dhan could not be reached for {OUTAGE_WAIT_S // 60} minutes "
                        "(is the internet down?). What was downloaded is kept. Press Backfill "
                        f"again when it is back: it goes on where it stopped. Last: {str(e)[:200]}")
                self._pause(min(30.0, 5.0 * 2 ** min(tries, 3)))
                tries += 1
                continue
            if tries:
                write_audit_log(f"[BACKTEST][{self.spec.audit_tag}] Dhan answers again after "
                                f"{int(self.waiting_s or 0)} s; going on at the same piece")
                self.waiting_s = None
                if self.tell:
                    self.tell()
            return got

    def _count(self, mark: float) -> None:
        step = min(max(0.0, _now() - mark), _OUTAGE_STEP_CAP_S)
        self.waited_s += step
        self.waiting_s = (self.waiting_s or 0.0) + step

    def _pause(self, seconds: float) -> None:
        left = seconds
        while left > 0:
            if self.cancel_cb and self.cancel_cb():
                self.waiting_s = None
                raise _WaitCancelled()
            if self.tell:
                self.tell()
            mark = _now()
            _sleep(min(1.0, left))
            self._count(mark)
            left -= 1.0

    def progress(self) -> dict:
        """What a progress line adds about the waits."""
        out = {"waited_s": int(self.waited_s)}
        if self.waiting_s is not None:
            out.update(waiting_s=int(self.waiting_s), wait_max_s=OUTAGE_WAIT_S)
        return out
# ── BACKFILL_OUTAGE_20261227 END ──


# ── SPOT ────────────────────────────────────────────────────────────────────

def _fetch_index(client_id: str, token: str, dfrom: str, dto: str,
                 spec: IndexSpec = BANKNIFTY) -> dict:
    payload = {"securityId": str(spec.index_id),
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
                _sleep(3.0 * (attempt + 1))
                continue
            raise BankNiftyBackfillError(f"Dhan refused the spot request: {last_err}")
        except BankNiftyBackfillError:
            raise
        except Exception as e:
            last_err = str(e)
            if attempt < 2:
                _sleep(3.0 * (attempt + 1))
                continue
    raise _Unreachable(f"Could not reach Dhan: {last_err}")   # BACKFILL_OUTAGE_20261227: a running download waits for it


def _dead_text(code: str) -> str:
    if code in ("806", "DH-902"):
        return (f"Dhan says the Data API is not active on this account ({code}). "
                "Subscribe to it on web.dhan.co, then press Backfill again.")
    return (f"Dhan says the access token is invalid or has expired ({code}). "
            "Paste a new one on the Connections page and press Backfill again: "
            "it goes on where it stopped.")


def detect_stamp_offset(client_id: str, token: str, today: Optional[date] = None,
                        spec: IndexSpec = BANKNIFTY) -> int:
    """0 when Dhan stamps a 1m bar at its start (09:15), -60 when at its close
    (09:16). Anything else: refuse rather than guess.

    BNF_TWO_DAY_20261226 (DEF-310): the first day of an answer says nothing,
    because Dhan leaves out the candle that starts at the from-time. So the
    test asks for ten days and reads the days AFTER the first one."""
    end = (today or date.today()) - timedelta(days=1)
    for _ in range(4):
        start = end - timedelta(days=9)
        data = _fetch_index(client_id, token, f"{start} {_SESSION_FROM_HM}",
                            f"{end} {_SESSION_TO_HM}", spec)
        first_of: Dict[date, int] = {}
        for t in data.get("timestamp") or []:
            at = datetime.fromtimestamp(int(t), IST)
            hm = at.hour * 60 + at.minute
            if hm >= _SESSION_OPEN_MIN and hm < first_of.get(at.date(), 24 * 60):
                first_of[at.date()] = hm
        later = [first_of[d] for d in sorted(first_of)[1:]]
        if later:
            hm = max(set(later), key=later.count)          # the usual first minute of a day
            if hm == _SESSION_OPEN_MIN:
                return 0
            if hm == _SESSION_OPEN_MIN + 1:
                return -60
            raise BankNiftyBackfillError(
                f"Dhan's first spot candle of a day is stamped {hm // 60:02d}:{hm % 60:02d}, not "
                "09:15 or 09:16; not guessing how to place it.")
        end = start - timedelta(days=1)
    raise BankNiftyBackfillError(f"Dhan returned no {spec.underlying} spot candles for the last forty days.")


def backfill_spot(*, db_path: str, client_id: str, access_token: str,
                  date_from: date, date_to: date,
                  progress_cb: Optional[Callable[[dict], None]] = None,
                  cancel_cb: Optional[Callable[[], bool]] = None,
                  today: Optional[date] = None, pause_s: float = 0.4,
                  spec: IndexSpec = BANKNIFTY) -> Dict:
    offset = detect_stamp_offset(client_id, access_token, today, spec)
    chunks: List[Tuple[date, date]] = []
    cs = date_from
    while cs <= date_to:
        ce = min(cs + timedelta(days=_SPOT_CHUNK_DAYS - 1), date_to)
        chunks.append((cs, ce))
        cs = ce + timedelta(days=1)
    conn = _open(db_path)
    rows = calls = dupes = early = late = 0
    cancelled = False
    pos = {"i": 0, "chunk": ""}

    def _say() -> None:                              # BACKFILL_OUTAGE_20261227: also sent while waiting
        if progress_cb:
            progress_cb({"phase": "spot", "done": pos["i"], "planned": len(chunks),
                         "rows": rows, "chunk": pos["chunk"], **outage.progress()})

    outage = _Outage(spec, cancel_cb, _say)
    try:
        for i, (cfrom, cto) in enumerate(chunks, start=1):
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            # BNF_TWO_DAY_20261226 (DEF-311): asked from a few days early and from before the
            # open, so the 09:15 candle of the piece's own first day is in the answer.
            lead = cfrom - timedelta(days=_SPOT_LEAD_DAYS)
            pos["chunk"] = f"{cfrom}..{cto}"
            try:
                data = outage.ride(_fetch_index, client_id, access_token,
                                   f"{lead} {_SESSION_FROM_HM}", f"{cto} {_SESSION_TO_HM}", spec)
            except _WaitCancelled:
                cancelled = True
                break
            calls += 1
            ts = data.get("timestamp") or []
            o, h, lo, c = (data.get(k) or [] for k in ("open", "high", "low", "close"))
            v = data.get("volume") or [0] * len(ts)
            batch: Dict[int, tuple] = {}
            seen = 0
            for j in range(len(ts)):                 # the last copy of a doubled stamp wins
                t = int(ts[j]) + offset
                at = datetime.fromtimestamp(t, IST)
                if at.date() < cfrom or at.hour * 60 + at.minute < _SESSION_OPEN_MIN:
                    continue                         # the lead days, and anything before the open
                if spec.spot_close_min is not None and at.hour * 60 + at.minute >= spec.spot_close_min:
                    late += 1                        # SENSEX_BACKFILL_20261227: Dhan's 2021 SENSEX days run on to 17:54
                    continue
                seen += 1
                batch[t] = (spec.spot_token, t, spec.underlying, spec.spot_symbol, "SPOT", 0, "",
                            float(o[j]), float(h[j]), float(lo[j]), float(c[j]),
                            int(v[j] or 0), 0)
            dupes += seen - len(batch)
            if batch:
                _cs.upsert(conn, _UPSERT, list(batch.values()), on_conflict="replace")
                # A file written before this fix holds each day a minute early: 09:14 … 15:28.
                # The candles just stored are right from 09:15 on; the stray one before goes.
                days = sorted({_ist_day(t) for t in batch})
                lo_ts = int(datetime(days[0].year, days[0].month, days[0].day, tzinfo=IST).timestamp())
                hi_ts = int(datetime(days[-1].year, days[-1].month, days[-1].day, tzinfo=IST).timestamp()) + 86400
                where = ("FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                         "AND ts>=? AND ts<? AND ((ts + 19800) % 86400) < ?")
                args = (spec.underlying, lo_ts, hi_ts, _SESSION_OPEN_MIN * 60)
                n_early = conn.execute("SELECT COUNT(*) " + where, args).fetchone()[0]
                if n_early:
                    conn.execute("DELETE " + where, args)
                    early += n_early
                conn.commit()
            rows += len(batch)
            pos["i"] = i
            _say()
            if pause_s:
                time.sleep(pause_s)
    finally:
        conn.close()
    return {"requests": calls, "rows_upserted": rows, "dupes_collapsed": dupes,
            "stamp_offset": offset, "early_candles_removed": early,
            "after_close_left_out": late, "cancelled": cancelled or None,
            "waited_s": int(outage.waited_s)}


# ── OPTIONS ─────────────────────────────────────────────────────────────────

def _trading_days(conn: sqlite3.Connection,
                  spec: IndexSpec = BANKNIFTY) -> Tuple[frozenset, Optional[date]]:
    days = [r[0] for r in conn.execute(
        "SELECT DISTINCT date(ts,'unixepoch','+330 minutes') FROM backtest_candles_1m "
        "WHERE underlying=? AND instrument_type='SPOT'", (spec.underlying,)) if r[0]]
    return frozenset(days), (date.fromisoformat(max(days)) if days else None)


class _Labeller:
    """day → (expiry, is_monthly) for one series kind, remembered per day."""

    def __init__(self, flag: str, trading_days: frozenset, last_known: Optional[date],
                 spec: IndexSpec = BANKNIFTY):
        self._flag, self._days, self._last, self.spec = flag, trading_days, last_known, spec
        self._memo: Dict[date, Optional[Tuple[date, bool]]] = {}

    def of(self, day: date) -> Optional[Tuple[date, bool]]:
        if day not in self._memo:
            nominal = (self.spec.monthly_for_day(day) if self._flag == "MONTH"
                       else self.spec.weekly_for_day(day))
            if nominal is None:
                self._memo[day] = None
            else:
                monthly = True if self._flag == "MONTH" else self.spec.is_monthly(nominal)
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
        symbol = lab.spec.symbol(expiry, strike, type_code, monthly)
        token = _surrogate_token(symbol)
        c = float(series.close[i])
        o = float(series.open[i]) if i < len(series.open) else c
        h = float(series.high[i]) if i < len(series.high) else c
        lo = float(series.low[i]) if i < len(series.low) else c
        vol = int(series.volume[i]) if i < len(series.volume) and series.volume[i] else 0
        oi = int(series.oi[i]) if i < len(series.oi) and series.oi[i] else 0
        out[(token, ts)] = (token, ts, lab.spec.underlying, symbol, type_code, float(strike),
                            expiry.isoformat(), o, h, lo, c, vol, oi)
        days_seen.add(d.isoformat())
        expiries_seen.add(expiry.isoformat())
    return list(out.values())


def _still_to_fetch(conn: sqlite3.Connection, flag: str, cfrom: date, cto: date,
                    off: str, type_code: str) -> List[date]:
    """The weekdays of the piece no earlier run has stored. BNF_TWO_DAY_20261226:
    a day counts as stored when it lies inside ANY remembered piece of this
    strike and side, so pieces cut another way by an earlier run are not
    downloaded twice."""
    missing: List[date] = []
    for d in _weekdays(cfrom, cto):
        iso = d.isoformat()
        row = conn.execute(
            "SELECT 1 FROM bnf_backfill_done WHERE flag=? AND strike=? AND side=? "
            "AND d_from<=? AND d_to>=? LIMIT 1", (flag, off, type_code, iso, iso)).fetchone()
        if row is None:
            missing.append(d)
    return missing


def _shut_days(conn: sqlite3.Connection, flag: str, cfrom: date, cto: date) -> set:
    """The weekdays of the piece on which an earlier run found no candle at the
    money (a holiday, or nothing listed then): no strike is asked for those."""
    out = set()
    for d in _weekdays(cfrom, cto):
        iso = d.isoformat()
        row = conn.execute(
            "SELECT 1 FROM bnf_backfill_done WHERE flag=? AND strike='ATM' AND side='CE' "
            "AND d_from<=? AND d_to>=? AND atm_rows=0 LIMIT 1", (flag, iso, iso)).fetchone()
        if row is not None:
            out.add(d)
    return out


def _fetch_piece(client: DhanDataClient, state: dict, flag: str, off: str, dhan_side: str,
                 rfrom: date, rto: date, spec: IndexSpec = BANKNIFTY) -> Tuple[list, int]:
    """The candles of rfrom..rto as a list of answers, and how many requests it
    took. One request for the two days; when Dhan refuses that with DH-905 the
    days are asked one by one, and so is the rest of the run."""
    def ask(a: date, b: date):
        where = {} if spec.fno_segment == "NSE_FNO" else {"exchange_segment": spec.fno_segment}
        try:
            return client.fetch_rolling_option(
                expiry_flag=flag, expiry_code=1, strike=off, option_type=dhan_side,
                from_date=a.isoformat(), to_date=b.isoformat(),
                security_id=spec.index_id, instrument="OPTIDX", **where)
        except Exception as e:
            if "DH-907" in str(e):                    # "no data present"
                return None
            raise
    if rfrom != rto and not state.get("one_day"):
        try:
            return [ask(rfrom, rto)], 1
        except Exception as e:
            if "DH-905" not in str(e):
                raise
        got = [ask(d, d) for d in _weekdays(rfrom, rto)]   # refused again: the error goes up
        state["one_day"] = True
        return got, 1 + len(got)
    got = [ask(d, d) for d in _weekdays(rfrom, rto)]
    return got, len(got)


def backfill_options(*, db_path: str, client: DhanDataClient, date_from: date,
                     date_to: date, do_monthly: bool = True, do_weekly: bool = True,
                     atm_window: int = MAX_ATM_WINDOW,
                     progress_cb: Optional[Callable[[dict], None]] = None,
                     cancel_cb: Optional[Callable[[], bool]] = None,
                     today: Optional[date] = None, spec: IndexSpec = BANKNIFTY) -> Dict:
    today = today or datetime.now(IST).date()
    offs = _offsets(max(0, min(int(atm_window), MAX_ATM_WINDOW)))
    sides = [("CALL", "CE"), ("PUT", "PE")]
    jobs: List[Tuple[str, date, date]] = []
    if do_monthly and spec.monthly_for_day:
        jobs += [("MONTH", a, b) for a, b in _opt_chunks(date_from, date_to)]
    wk_from, wk_to = _weekly_range(spec, date_from, date_to)
    if do_weekly and wk_to >= wk_from:
        jobs += [("WEEK", a, b) for a, b in _opt_chunks(wk_from, wk_to)]
    planned = len(jobs) * len(offs) * len(sides)

    conn = _open(db_path)
    trading_days, last_known = _trading_days(conn, spec)
    labellers = {f: _Labeller(f, trading_days, last_known, spec) for f in ("MONTH", "WEEK")}
    done = calls = rows = skipped = empty = 0
    asked = 0                                 # BACKFILL_OUTAGE_20261227 (DEF-333): the pieces this run put to Dhan; the time left is worked out from these
    at = {"flag": "", "chunk": ""}

    def _say() -> None:                       # also sent while waiting for Dhan
        if progress_cb:
            progress_cb({"phase": "options", "done": done, "planned": planned,
                         "rows": rows, "chunk": at["chunk"],
                         "series": "monthly" if at["flag"] == "MONTH" else "weekly",
                         "asked": asked, **outage.progress()})

    outage = _Outage(spec, cancel_cb, _say)
    errors: List[str] = []
    in_a_row = 0
    fetch_state: dict = {}                    # BNF_TWO_DAY_20261226: "one_day" once Dhan has refused two days
    days_seen: set = set()
    expiries_seen: set = set()
    report = lambda **extra: {"requests": calls, "rows_upserted": rows,
                              "pieces_skipped_done": skipped, "empty_pieces": empty,
                              "days_covered": len(days_seen),
                              "expiries": sorted(expiries_seen), "errors": errors,
                              "holiday_shift": "on" if trading_days else "off (no spot days)",
                              "waited_s": int(outage.waited_s), **extra}
    try:
        for flag, cfrom, cto in jobs:
            if free_gb(db_path) < MIN_FREE_GB:
                raise BankNiftyBackfillError(
                    f"Stopped: the disk is down to {free_gb(db_path):.1f} GB free. What was "
                    "downloaded is kept. Free some space and press Backfill again: it goes "
                    "on where it stopped.")
            shut = _shut_days(conn, flag, cfrom, cto)
            for off in offs:                          # ATM first
                for dhan_side, type_code in sides:
                    if cancel_cb and cancel_cb():
                        conn.commit()
                        return report(cancelled=True)
                    done += 1
                    at.update(flag=flag, chunk=f"{cfrom}..{cto}")
                    if done % 5 == 0 or done == planned:
                        _say()
                    # BNF_TWO_DAY_20261226: only the days no earlier run has stored are asked
                    # for, and none of the days that were empty at the money
                    missing = [d for d in _still_to_fetch(conn, flag, cfrom, cto, off, type_code)
                               if d not in shut]
                    if not missing:
                        whole_piece_shut = all(d in shut for d in _weekdays(cfrom, cto))
                        if not whole_piece_shut or (off == "ATM" and type_code == "CE"):
                            skipped += 1              # a piece with no candles counts once
                        continue
                    rfrom, rto = missing[0], missing[-1]
                    key = (flag, rfrom.isoformat(), rto.isoformat(), off, type_code)
                    try:
                        # BACKFILL_OUTAGE_20261227: while Dhan cannot be reached this piece is asked
                        # again; it is not counted as a failed request and not passed over
                        answers, n_asked = outage.ride(_fetch_piece, client, fetch_state, flag, off,
                                                       dhan_side, rfrom, rto, spec)
                        calls += n_asked
                        asked += 1
                        in_a_row = 0
                    except _WaitCancelled:
                        conn.commit()
                        return report(cancelled=True)
                    except BankNiftyBackfillError:
                        raise                         # the wait ran out: stop, do not go on to the next piece
                    except Exception as e:
                        asked += 1
                        text = str(e)
                        dead = next((c for c in _DEAD_CODES if f"error {c}" in text), None)
                        if dead:
                            raise BankNiftyBackfillError(_dead_text(dead))
                        errors.append(f"{flag} {rfrom}..{rto} {off} {type_code}: {text[:160]}")
                        in_a_row += 1
                        if in_a_row >= _MAX_ERRORS_IN_A_ROW:
                            raise BankNiftyBackfillError(
                                f"Stopped after {in_a_row} failed requests in a row. "
                                f"Last: {text[:200]}")
                        continue
                    batch: List[tuple] = []
                    for series in answers:
                        if series:
                            batch += _series_rows(series, type_code, labellers[flag], days_seen,
                                                  expiries_seen)
                    if batch:
                        _cs.upsert(conn, _UPSERT, batch, on_conflict="replace")
                        rows += len(batch)
                    else:
                        empty += 1
                        if off == "ATM" and type_code == "CE":
                            shut.update(_weekdays(rfrom, rto))   # market shut, or nothing listed then
                    if rto < today:                   # a piece that can still grow is asked again
                        conn.execute("INSERT OR REPLACE INTO bnf_backfill_done VALUES (?,?,?,?,?,?)",
                                     key + (len(batch),))
            conn.commit()
        return report()
    finally:
        conn.commit()
        conn.close()


# ── CHECK ───────────────────────────────────────────────────────────────────

def expiry_label_check(db_path: str, spec: IndexSpec = BANKNIFTY) -> Dict:
    """Every contract that has expired should, in the last minutes of its last
    day, be worth about its intrinsic value at the money. `suspect` lists the
    ones that are not, or whose candles end before the day they are named for.

    EXPIRY_CHECK_SETTLE_20261227 (DEF-334): the value is measured twice, against
    the last index price and against the average of the index over the last
    half hour of that day, and the smaller of the two counts. In the stored
    SENSEX and BANKNIFTY history the last-minute prices of an expiry day fit
    the half hour's average up to July 2026 and the last price from August
    2026 on. Measured against the last price alone, a rightly named contract
    looked as if it had time value left whenever the index moved a few hundred
    points in the last minutes (SENSEX 25 Mar 2025 and 19 Mar 2026 on the
    first full run); against the average alone, four days of Aug to Oct 2026
    would. A contract named for the wrong day has days of time value left and
    fails both."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        top = conn.execute("SELECT MAX(ts) FROM backtest_candles_1m WHERE underlying=? "
                           "AND instrument_type='SPOT'", (spec.underlying,)).fetchone()[0]
        exps = _cs.expiries(conn, spec.underlying)                # ── COMPACT_EDGES_20261225 ──
        last_day = _ist_day(top) if top else None
        checked, suspect = 0, []
        for exp in exps:
            if last_day is None or date.fromisoformat(exp) >= last_day:
                continue                              # still trading, or no spot to judge by
            t1 = _cs.edge_ts(conn, "MAX", spec.underlying, expiry=exp)
            if t1 is None:
                continue
            checked += 1
            if _ist_day(t1).isoformat() != exp:
                suspect.append({"expiry": exp, "why": f"candles end on {_ist_day(t1)}"})
                continue
            sp = conn.execute(
                "SELECT close FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                "AND ts<=? AND ts>? ORDER BY ts DESC LIMIT 1", (spec.underlying, t1, t1 - 900)).fetchone()
            if not sp or not sp[0]:
                continue
            avg = conn.execute(
                "SELECT AVG(close) FROM backtest_candles_1m WHERE underlying=? AND instrument_type='SPOT' "
                "AND ts<=? AND ts>?", (spec.underlying, t1, t1 - _SETTLE_WINDOW_S)).fetchone()[0]
            last: Dict[Tuple[float, str], float] = {}
            for strike, typ, close in conn.execute(
                    "SELECT strike, instrument_type, close FROM backtest_candles_1m "
                    "WHERE underlying=? AND expiry=? AND ts>? AND ts<=? ORDER BY ts",
                    (spec.underlying, exp, t1 - 300, t1)):
                last[(strike, typ)] = close
            pairs = [k for (k, t) in last if t == "CE" and (k, "PE") in last]
            if not pairs:
                continue
            left = []                                 # time value left at the strike nearest each price, % of spot
            for ref in (sp[0], avg or sp[0]):
                k = min(pairs, key=lambda x: abs(x - ref))
                left.append(100.0 * (last[(k, "CE")] + last[(k, "PE")] - abs(ref - k)) / sp[0])
            pct = min(left)
            if pct > LABEL_CHECK_MAX_PCT:
                suspect.append({"expiry": exp, "why": f"still {pct:.2f}% of spot in time value "
                                                      "at its last minute"})
        return {"expiries": len(exps), "checked": checked, "suspect": suspect}
    finally:
        conn.close()


# ── THE WHOLE RUN ───────────────────────────────────────────────────────────

def run_index_backfill(*, db_path: str, client_id: str, access_token: str,
                       date_from: date, date_to: date, do_spot: bool = True,
                       do_monthly: bool = True, do_weekly: bool = True,
                       atm_window: int = MAX_ATM_WINDOW,
                       progress_cb: Optional[Callable[[dict], None]] = None,
                       cancel_cb: Optional[Callable[[], bool]] = None,
                       client: Optional[DhanDataClient] = None,
                       today: Optional[date] = None, spec: IndexSpec = BANKNIFTY) -> Dict:
    if free_gb(db_path) < MIN_FREE_GB:
        raise BankNiftyBackfillError(
            f"Only {free_gb(db_path):.1f} GB is free on the disk; this needs at least "
            f"{MIN_FREE_GB} GB free to start.")
    report: Dict = {"underlying": spec.underlying, "db": db_path}
    if do_spot:
        report["spot"] = backfill_spot(
            db_path=db_path, client_id=client_id, access_token=access_token,
            date_from=date_from, date_to=date_to, progress_cb=progress_cb,
            cancel_cb=cancel_cb, today=today, spec=spec)
        if report["spot"].get("cancelled"):
            report["cancelled"] = True
            return report
    if (do_monthly and spec.monthly_for_day) or do_weekly:
        client = client or DhanDataClient(client_id, access_token, throttle_s=0.25)
        report["options"] = backfill_options(
            db_path=db_path, client=client, date_from=date_from, date_to=date_to,
            do_monthly=do_monthly, do_weekly=do_weekly, atm_window=atm_window,
            progress_cb=progress_cb, cancel_cb=cancel_cb, today=today, spec=spec)
        if report["options"].get("cancelled"):
            report["cancelled"] = True
            return report
        if progress_cb:
            progress_cb({"phase": "check"})
        report["label_check"] = expiry_label_check(db_path, spec)
    o = report.get("options") or {}
    write_audit_log(
        f"[BACKTEST][{spec.audit_tag}] {date_from}→{date_to}: spot "
        f"{(report.get('spot') or {}).get('rows_upserted', 0)} rows, options "
        f"{o.get('rows_upserted', 0)} rows / {o.get('requests', 0)} requests / "
        f"{len(o.get('errors') or [])} errors, "
        f"{len((report.get('label_check') or {}).get('suspect') or [])} suspect expiries")
    return report


run_banknifty_backfill = run_index_backfill      # the name the BankNifty card's route starts
