#backend/app/fetcher/zerodha_instruments.py

from pathlib import Path
from typing import Optional
from datetime import date
from datetime import datetime, timedelta, timezone
from kiteconnect import KiteConnect
from app.event_bus.audit_logger import write_audit_log

import pandas as pd
import os
import threading

_DUMP_LOCK = threading.Lock()   # ── OFF_REST_20261228 ── strategies start side by side now: one writes the file, the others wait for it




# =================================================
# 🔑 SINGLE SOURCE OF TRUTH (NEW ARCHITECTURE)
# =================================================

STATE_DIR = Path.home() / ".scalp-app" / "state"
INSTRUMENTS_PATH = STATE_DIR / "instruments.csv"
# ── CONTRACT_LIST_20261229 BEGIN ── (TD-416, DEF-402)
# WAS: the list counted as fresh for 24 hours from its last download, and whoever asked for it after that downloaded it on the
# spot. A list from 09:16 was still "fresh" at the 09:05 check of the next day and ran out just before the entries, so the
# download (4 to 12 seconds) ran inside an entry or between a stop and its adjustment buy, with real money: on eight days of
# December 2026 on the VPS.
# NOW three rules:
#   1. Whoever reads the list for a trade NEVER waits for a download while a usable list is on the disk. Contracts keep their
#      token for life and are listed weeks ahead, so a list some days old has every contract that trades.
#   2. One job fetches the day's list before the market opens (contract_list_job: every minute from 08:31 until it is there).
#      A morning without a login gets it later, away from the opening entries and from the turn of the minute.
#   3. The file is swapped in whole. A reader never sees half a list, and a bad download never replaces a good list.
IST = timezone(timedelta(hours=5, minutes=30))
LIST_OUT_HM = (8, 30)                          # from here on the list of the day is wanted (Zerodha makes one a day)
MAX_USABLE_DAYS = 7                            # an older list may lack contracts: then, and only then, a reader waits for a download
OPENING = (9 * 60 + 14, 9 * 60 + 20)           # no download by the job in these minutes: the opening exits and entries
CLOSE_MIN = 15 * 60 + 45                       # options trade until 15:45


def _now() -> datetime:
    return datetime.now(IST)


def _written_at() -> Optional[datetime]:
    """When the list on the disk was written, None = there is none (or it is empty)."""
    try:
        st = INSTRUMENTS_PATH.stat()
    except OSError:
        return None
    return datetime.fromtimestamp(st.st_mtime, IST) if st.st_size > 0 else None


def list_is_todays(now: Optional[datetime] = None) -> bool:
    """Written after the last 08:30?"""
    now, at = now or _now(), _written_at()
    out = now.replace(hour=LIST_OUT_HM[0], minute=LIST_OUT_HM[1], second=0, microsecond=0)
    return at is not None and at >= (out if now >= out else out - timedelta(days=1))


def list_is_usable(now: Optional[datetime] = None) -> bool:
    at = _written_at()
    return at is not None and (now or _now()) - at < timedelta(days=MAX_USABLE_DAYS)


def _trading_day(now: datetime) -> bool:
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day(now.date()))
    except Exception:
        return now.weekday() < 5


def _download(api_key, access_token, needed) -> bool:
    """Fetch the list and swap it in. One at a time: who waited here asks needed() again. True = a new list is on the disk."""
    if not api_key or not access_token:
        write_audit_log("[INDEX][WARN] instruments.csv stale/missing but Zerodha creds not available")
        return False
    with _DUMP_LOCK:
        if not needed():
            return False
        tmp = INSTRUMENTS_PATH.with_name(f"{INSTRUMENTS_PATH.name}.{os.getpid()}.tmp")
        try:
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            write_audit_log("[INDEX] Generating instruments.csv from Zerodha")
            kite = KiteConnect(api_key=api_key)
            kite.set_access_token(access_token)
            df = pd.DataFrame(kite.instruments())
            have = set(df["exchange"].unique()) if "exchange" in df.columns else set()
            if not {"NFO", "BFO"} <= have or "segment" not in df.columns or not df["segment"].isin(["INDICES", "BSE-INDICES"]).any():
                raise RuntimeError(f"not a full list ({len(df)} rows, exchanges {sorted(map(str, have))}), the old one stays")
            df.to_csv(tmp, index=False)
            os.replace(tmp, INSTRUMENTS_PATH)
            write_audit_log("[INDEX] instruments.csv generated successfully")
        except Exception as e:
            write_audit_log(f"[INDEX][ERROR] Instrument generation failed: {e}")
            try:
                tmp.unlink()
            except OSError:
                pass
            return False
    try:                                       # a strike listed today: its first order must not download the list again
        from app.execution.zerodha_executor import refresh_lot_sizes_from_csv
        refresh_lot_sizes_from_csv()
    except Exception as e:
        write_audit_log(f"[INDEX][WARN] lot sizes not refreshed: {e!r}")
    return True


def ensure_instruments_dump(api_key=None, access_token=None):
    """At the start of the app: the day's list, waited for. During the market with a usable list on the disk nothing waits:
    open trades are taken up first, and contract_list_job fetches the list. Never fatal."""
    now = _now()
    if list_is_todays(now):
        return
    if list_is_usable(now) and _trading_day(now) and OPENING[0] <= now.hour * 60 + now.minute < CLOSE_MIN:
        write_audit_log("[INDEX][INFO] instruments.csv is not from today: in use for now, the day's list follows")
        return
    _download(api_key, access_token, lambda: not list_is_todays())


_TOLD: dict = {}


def contract_list_job(manager, now: Optional[datetime] = None) -> bool:
    """Every minute at :30 on weekdays. Fetches the day's list when it is not there yet: 08:31 to 09:13, and after a late
    login from 09:20 on every five minutes. At :30, because entries and exits come at the turn of the minute."""
    now = now or _now()
    m = now.hour * 60 + now.minute
    if m <= LIST_OUT_HM[0] * 60 + LIST_OUT_HM[1] or m >= CLOSE_MIN or OPENING[0] <= m < OPENING[1]:
        return False
    if m >= OPENING[1] and m % 5:
        return False
    if list_is_todays(now) or not _trading_day(now):
        return False
    try:
        kite = manager.get_data_kite() or manager.get_trade_kite()
    except Exception:
        kite = None
    if kite is None:
        return False                           # not logged in: said elsewhere
    ok = _download(getattr(kite, "api_key", None), getattr(kite, "access_token", None), lambda: not list_is_todays())
    if not ok and m >= OPENING[0] - 2 and not list_is_todays(now) and _TOLD.get("day") != now.date():
        _TOLD["day"] = now.date()
        at = _written_at()
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("CONTRACT_LIST_OLD", "Zerodha's contract list of today could not be fetched. The app trades with "
                         + (f"the list of {at:%d %b %H:%M}" if at else "no list")
                         + " and goes on trying. A strike that is listed only since today is not known to it.", severity="warning")
        except Exception:
            pass
    return ok
# ── CONTRACT_LIST_20261229 END ──



# =================================================
# Instrument dump handling
# =================================================

def load_instruments_df(
    api_key: Optional[str] = None,
    access_token: Optional[str] = None,
) -> pd.DataFrame:

    """
    Load normalized Zerodha instruments dataframe.

    - Missing or over a week old → try to generate it if creds exist (contract_list_job keeps it current)
    - Still NON-FATAL
    """

    # ── CONTRACT_LIST_20261229 ── (DEF-402) a usable list is read as it is: no caller waits for a download, an entry least of all
    if not list_is_usable():
        _download(api_key, access_token, lambda: not list_is_usable())

    if not INSTRUMENTS_PATH.exists():
        write_audit_log(
            f"[INDEX][WARN] Instrument dump missing at {INSTRUMENTS_PATH}"
        )
        return pd.DataFrame()

    df = pd.read_csv(INSTRUMENTS_PATH)

    if df.empty:
        write_audit_log("[INDEX][WARN] Instrument dump is empty")
        return df

    # Normalize
    if "expiry" in df.columns:
        exp = pd.to_datetime(df["expiry"], errors="coerce")
        live = exp.isna() | (exp >= pd.Timestamp(_now().date()))     # ── CONTRACT_LIST_20261229 ── yesterday's list still names what expired yesterday
        df, exp = df[live].reset_index(drop=True), exp[live].reset_index(drop=True)
        df["expiry"] = exp.dt.date

    if "strike" in df.columns:
        df["strike"] = (
            pd.to_numeric(df["strike"], errors="coerce")
            .fillna(0.0)
        )

    # Validate index presence (only if data exists)
    if "segment" in df.columns:
        if not df["segment"].isin(["INDICES", "BSE-INDICES"]).any():
            raise RuntimeError(
                "NSE index instruments missing in instrument dump"
            )

    return df


# =================================================
# Selection helpers
# =================================================

def load_nifty_weekly_options(api_key: str, access_token: str):
    df = load_instruments_df(api_key, access_token)
    if df.empty:
        return []

    return df[
        (df["exchange"] == "NFO")
        & (df["name"] == "NIFTY")
        & (df["instrument_type"].isin(["CE", "PE"]))
    ].to_dict("records")


def load_nifty_weekly_universe(
    api_key: str,
    access_token: str,
    atm_range: int,
    strike_step: int,
):
    df = load_instruments_df(api_key, access_token)
    if df.empty:
        return []

    # 1️⃣ Load all NIFTY options (future-safe)
    opts = df[
        (df["exchange"] == "NFO")
        & (df["name"] == "NIFTY")
        & (df["instrument_type"].isin(["CE", "PE"]))
        & (df["expiry"] >= date.today())
    ]

    if opts.empty:
        write_audit_log("[UNIVERSE][WARN] No NIFTY options found")
        return []

    # 2️⃣ Weekly expiries only
    expiries = sorted(opts["expiry"].unique())
    weekly_expiries = expiries[:2]
    opts = opts[opts["expiry"].isin(weekly_expiries)]

    # 3️⃣ Fetch live NIFTY spot
    spot = get_nifty_spot(api_key, access_token)

    # 4️⃣ Compute ATM (rounded to strike_step)
    atm = round(spot / strike_step) * strike_step

    low = atm - atm_range
    high = atm + atm_range

    # 5️⃣ FILTER BY ATM RANGE (🔥 MISSING PIECE)
    universe = opts[
        (opts["strike"] >= low)
        & (opts["strike"] <= high)
    ]

    write_audit_log(
        f"[UNIVERSE] Weekly universe loaded: {len(universe)} contracts | "
        f"ATM={atm} range=[{low}, {high}] expiries={weekly_expiries}"
    )

    return universe.to_dict("records")



# =================================================
# Spot helper
# =================================================

def get_nifty_spot(api_key: str, access_token: str) -> float:
    kite = KiteConnect(api_key=api_key)
    kite.set_access_token(access_token)

    data = kite.ltp(["NSE:NIFTY 50"])
    return float(data["NSE:NIFTY 50"]["last_price"])
