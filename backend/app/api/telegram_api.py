"""
TELEGRAM NOTIFICATION API (FastAPI) — MULTI-CHANNEL
app/api/telegram_api.py

WHAT CHANGED (vs single-config version)
---------------------------------------
The old config was a single flat object: one bot_token, one chat_id, one
strategy_filter, one mode_filter, one set of notification_levels. It now
supports a SHARED bot_token and a LIST of channels, each with its OWN
chat_id, strategy filter (MULTI-SELECT), mode filter, notification toggles,
and a schedule window. Every notification fans out to every channel that
"wants" it.

NEW CONFIG SHAPE
----------------
{
  "bot_token": "<shared>",
  "channels": [
    {
      "id": "channel_1", "name": "Primary", "chat_id": "...",
      "enabled": true,
      "strategy_filter": ["SCALP_V3"],        # [] or ["all"] = all strategies
      "mode_filter": "all",                    # all | live | paper
      "notifications": {                       # the FOUR collapsed types
        "tradeActivity":   true,   # entries + TP + SL + manual exits
        "positionUpdates": false,
        "dailySummary":    true,
        "criticalAlerts":  true    # system alerts + order rejections
      },
      "schedule": { "enabled": false, "start": "09:15", "end": "15:50" }
    },
    { ... channel_2 ... }
  ]
}

NOTIFICATION-TYPE COLLAPSE (7 -> 4)
-----------------------------------
  tradeActivity    <= tradeEntries, tpExits, slExits, manualExits
  positionUpdates  <= positionUpdates
  dailySummary     <= dailySummary
  criticalAlerts   <= systemAlerts, criticalAlerts, ORDER REJECTIONS

SEND RULE (per channel, single source of truth = _iter_active_channels)
-----------------------------------------------------------------------
A channel receives an alert iff ALL hold:
  - channel.enabled
  - schedule passes:  start <= now < end   (STRICT < end; or schedule disabled)
  - the alert's notification type is toggled on for that channel
  - mode matches:     all | live | paper
  - strategy matches:
       * filter is ["all"] / []                 -> always
       * else if alert HAS a strategy_id        -> membership test
       * else (system-wide critical, no sid)    -> bypass strategy check

SCHEDULE
--------
Strict cutoff: start <= now < end. NOTHING bypasses the window (per product
decision) — the daily summary fires at 15:45 (CAS_DEC2026_20261204; 15:40 from
Aug 2026, 15:30 before), so a channel that wants it must set its window end
AFTER 15:45 (the 15:50 default works). The UI hints this.

HEARTBEAT
---------
Removed. (notify_system_alert remains — used by the relay monitor etc. — but
the scheduler no longer emits a periodic heartbeat.)

BACK-COMPAT
-----------
load_telegram_config_from_file() transparently migrates an OLD flat config into
channels[0] ("Primary"), leaving channels[1] empty/disabled. Fail-safe: a bad
file yields an empty (no-channel) config, never a crash.
"""

import html
import re
import requests
import threading   # ── STILL_WORKING_20261224 ──
import time   # ── TG_SENDER_LABEL_20261111 ──
from datetime import datetime, date
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Dict, List, Optional

# In-app event bus — recorded BEFORE any channel filtering so the in-app
# audio/toast feed is fully independent of the Telegram channel toggles.
# record_event() never raises (best-effort).
# ── UI_MASK ── Telegram is CODENAME-ONLY (see strategy_display.py policy note).
from app.config.strategy_display import codename, mask_text

from app.event_bus.audit_logger import write_audit_log   # ── CRITICAL_ALERT_ROUTING_20260909 ──
from app.event_bus.inapp_events import (
    record_event,
    EVENT_ENTER,
    EVENT_TP,
    EVENT_SL,
    EVENT_EXIT,
)

router = APIRouter(prefix="/api/telegram", tags=["telegram"])

# ═══════════════════════════════════════════════════════════
#  CONSTANTS
# ═══════════════════════════════════════════════════════════

# The four collapsed notification keys.
NOTIF_TRADE_ACTIVITY   = "tradeActivity"
NOTIF_POSITION_UPDATES = "positionUpdates"
NOTIF_DAILY_SUMMARY    = "dailySummary"
NOTIF_CRITICAL_ALERTS  = "criticalAlerts"
NOTIF_PERSONAL_ALERTS  = "personalAlerts"    # ── TG_PERSONAL_ALERTS_20261027 ──

_ALL_STRATEGY_IDS = {
    "SCALP_V1", "SCALP_V2", "SCALP_V3", "SCALP_V5", "BB_V1", "BB_V2", "HA_V1",
    # ── TMA_V1 BEGIN ── (also backfills PST/IC, absent since their launches:
    # notifications flowed — _strategy_matches is literal membership against
    # the saved filter — but they couldn't be toggled per-strategy)
    "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "TSG_V1", "TSG_V2",   # ── TSG_V2_20261216 ── ── IC4_ICEFIELD_20261211 ── ── PST_REMOVAL_20260909 ── PST ids dropped
    "VET_V1",   # ← VET_V1 (2026-08-29): per-strategy notification toggle
    "ORB_V1",   # ← ORB_V1 (2026-09-03): per-strategy notification toggle
    "EMC_V1",   # ← EMC_V1 (2026-10-11): per-strategy notification toggle ── EMC_V1_LIVE_20261011 ──
    "BB_V3",    # ── BB3_PAPER_20261226 ── per-strategy notification toggle
    "SNX_V1",   # ── SNX_V1_20261228 ── per-strategy notification toggle
    "BRK_V1",   # ← BRK_V1 (2026-09-02): per-strategy notification toggle

    "IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2",
    # ── TMA_V1 END ──
}

# Legacy single-select family values that may exist in an OLD config; mapped so
# a migrated channel still matches the right strategies.
_LEGACY_FAMILIES = {
    "BB":    {"BB_V1", "BB_V2"},
    "SCALP": {"SCALP_V1", "SCALP_V2", "SCALP_V3"},
}

_DEFAULT_NOTIFICATIONS = {
    NOTIF_TRADE_ACTIVITY:   True,
    NOTIF_POSITION_UPDATES: False,
    NOTIF_DAILY_SUMMARY:    True,
    NOTIF_CRITICAL_ALERTS:  True,
    NOTIF_PERSONAL_ALERTS:  False,           # ── TG_PERSONAL_ALERTS_20261027 ── (derived from chat_id on migrate)
}

_DEFAULT_SCHEDULE = {"enabled": False, "start": "09:15", "end": "15:50"}   # CAS_DEC2026_20261204: after the 15:45 summary


# ═══════════════════════════════════════════════════════════
#  MODELS
# ═══════════════════════════════════════════════════════════

class ChannelNotifications(BaseModel):
    tradeActivity:   bool = True
    positionUpdates: bool = False
    dailySummary:    bool = True
    criticalAlerts:  bool = True
    personalAlerts:  Optional[bool] = None   # ── TG_PERSONAL_ALERTS_20261027 ── None → derived from chat_id


class ChannelSchedule(BaseModel):
    enabled: bool = False
    start:   str  = "09:15"   # "HH:MM" 24h
    end:     str  = "15:50"   # "HH:MM" 24h, STRICT < end (CAS_DEC2026_20261204: was 15:45)


class TelegramChannel(BaseModel):
    id:              str = "channel_1"
    name:            str = "Primary"
    chat_id:         str = ""
    enabled:         bool = False
    strategy_filter: List[str] = []          # [] or ["all"] => all
    mode_filter:     str = "all"             # all | live | paper
    notifications:   ChannelNotifications = ChannelNotifications()
    schedule:        ChannelSchedule = ChannelSchedule()


class TelegramConfigModel(BaseModel):
    bot_token: str = ""
    channels:  List[TelegramChannel] = []


class TelegramTestRequest(BaseModel):
    bot_token: str
    chat_id: str


# ═══════════════════════════════════════════════════════════
#  STORAGE  (+ transparent migration)
# ═══════════════════════════════════════════════════════════

import json
from pathlib import Path

CONFIG_FILE = Path.home() / ".scalp-app" / "telegram_config.json"


def _empty_channel(idx: int) -> dict:
    return {
        "id":              f"channel_{idx}",
        "name":            "Primary" if idx == 1 else "Secondary",
        "chat_id":         "",
        "enabled":         False,
        "strategy_filter": [],
        "mode_filter":     "all",
        "notifications":   dict(_DEFAULT_NOTIFICATIONS),
        "schedule":        dict(_DEFAULT_SCHEDULE),
    }


def _migrate_old_notification_levels(levels: dict) -> dict:
    """
    Collapse the OLD 7-key notification_levels into the new 4 keys.
      tradeActivity   = any of tradeEntries/tpExits/slExits/manualExits ON
      positionUpdates = positionUpdates
      dailySummary    = dailySummary
      criticalAlerts  = systemAlerts OR criticalAlerts
    Missing keys default to the old defaults (mostly ON).
    """
    levels = levels or {}
    trade_activity = any([
        levels.get("tradeEntries", True),
        levels.get("tpExits", True),
        levels.get("slExits", True),
        levels.get("manualExits", True),
    ])
    return {
        NOTIF_TRADE_ACTIVITY:   bool(trade_activity),
        NOTIF_POSITION_UPDATES: bool(levels.get("positionUpdates", False)),
        NOTIF_DAILY_SUMMARY:    bool(levels.get("dailySummary", True)),
        NOTIF_CRITICAL_ALERTS:  bool(levels.get("systemAlerts", True)
                                     or levels.get("criticalAlerts", True)),
    }


def _migrate_old_strategy_filter(val) -> list:
    """
    OLD strategy_filter was a single string: "all" | strategy id | legacy
    family ("bb"/"scalp"). Convert to the new LIST form.
      "all"            -> []           (means all)
      "BB_V1"          -> ["BB_V1"]
      "bb"/"scalp"     -> expanded family list
    """
    if val is None:
        return []
    if isinstance(val, list):
        return val
    s = str(val).strip()
    if not s or s.lower() == "all":
        return []
    up = s.upper()
    if up in _LEGACY_FAMILIES:
        return sorted(_LEGACY_FAMILIES[up])
    return [up]


def _looks_like_old_flat_config(raw: dict) -> bool:
    """An old config has top-level chat_id / notification_levels and NO
    'channels' key."""
    if not isinstance(raw, dict):
        return False
    if "channels" in raw:
        return False
    return ("chat_id" in raw) or ("notification_levels" in raw) or ("strategy_filter" in raw)


def _migrate_flat_to_channels(raw: dict) -> dict:
    """Wrap an old flat config into the new {bot_token, channels[2]} shape."""
    ch1 = _empty_channel(1)
    ch1["chat_id"]         = raw.get("chat_id", "") or ""
    ch1["enabled"]         = bool(ch1["chat_id"])  # enable if it had a chat id
    ch1["strategy_filter"] = _migrate_old_strategy_filter(raw.get("strategy_filter"))
    ch1["mode_filter"]     = raw.get("mode_filter", "all") or "all"
    ch1["notifications"]   = _migrate_old_notification_levels(raw.get("notification_levels"))
    # schedule did not exist before -> default disabled (no behavioural change)
    ch1["schedule"]        = dict(_DEFAULT_SCHEDULE)

    migrated = {
        "bot_token": raw.get("bot_token", "") or "",
        "channels":  [ch1, _empty_channel(2)],
    }
    return migrated


# ── TG_PERSONAL_ALERTS_20261027 ──
# "Personal" alerts (Kite login, laptop liveness) are for the operator only.
# A Telegram private chat has a POSITIVE numeric id; groups and channels are
# negative (-100…) or @usernames. An existing channel with no explicit
# setting therefore defaults to ON only when it is a private chat.
def _is_private_chat(chat_id) -> bool:
    s = str(chat_id or "").strip()
    return s.isdigit() and int(s) > 0


def _personal_flag(val, chat_id) -> bool:
    if val is None:
        return _is_private_chat(chat_id)
    return bool(val)


def _normalize_config(raw: dict) -> dict:
    """
    Ensure the in-memory config is always the new shape with exactly 2 channels,
    each carrying all expected keys. Tolerant of partial/hand-edited files.
    """
    if not isinstance(raw, dict):
        return {"bot_token": "", "channels": [_empty_channel(1), _empty_channel(2)]}

    if _looks_like_old_flat_config(raw):
        raw = _migrate_flat_to_channels(raw)

    bot_token = raw.get("bot_token", "") or ""
    channels  = raw.get("channels") or []

    norm_channels = []
    for idx in (1, 2):
        src = channels[idx - 1] if len(channels) >= idx and isinstance(channels[idx - 1], dict) else {}
        base = _empty_channel(idx)
        base["id"]      = src.get("id", base["id"]) or base["id"]
        base["name"]    = src.get("name", base["name"]) or base["name"]
        base["chat_id"] = src.get("chat_id", "") or ""
        base["enabled"] = bool(src.get("enabled", False))
        base["strategy_filter"] = _migrate_old_strategy_filter(src.get("strategy_filter", []))
        base["mode_filter"]     = src.get("mode_filter", "all") or "all"

        notif = src.get("notifications") or {}
        base["notifications"] = {
            NOTIF_TRADE_ACTIVITY:   bool(notif.get(NOTIF_TRADE_ACTIVITY,   _DEFAULT_NOTIFICATIONS[NOTIF_TRADE_ACTIVITY])),
            NOTIF_POSITION_UPDATES: bool(notif.get(NOTIF_POSITION_UPDATES, _DEFAULT_NOTIFICATIONS[NOTIF_POSITION_UPDATES])),
            NOTIF_DAILY_SUMMARY:    bool(notif.get(NOTIF_DAILY_SUMMARY,    _DEFAULT_NOTIFICATIONS[NOTIF_DAILY_SUMMARY])),
            NOTIF_CRITICAL_ALERTS:  bool(notif.get(NOTIF_CRITICAL_ALERTS,  _DEFAULT_NOTIFICATIONS[NOTIF_CRITICAL_ALERTS])),
            NOTIF_PERSONAL_ALERTS:  _personal_flag(notif.get(NOTIF_PERSONAL_ALERTS), base["chat_id"]),   # ── TG_PERSONAL_ALERTS_20261027 ──
        }

        sched = src.get("schedule") or {}
        base["schedule"] = {
            "enabled": bool(sched.get("enabled", False)),
            "start":   str(sched.get("start", _DEFAULT_SCHEDULE["start"]) or _DEFAULT_SCHEDULE["start"]),
            "end":     str(sched.get("end",   _DEFAULT_SCHEDULE["end"])   or _DEFAULT_SCHEDULE["end"]),
        }
        norm_channels.append(base)

    return {"bot_token": bot_token, "channels": norm_channels}


def load_telegram_config_from_file():
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r") as f:
                raw = json.load(f)
            return _normalize_config(raw)
        except Exception as e:
            print(f"[TELEGRAM] Failed to load config: {e}")
            return {"bot_token": "", "channels": [_empty_channel(1), _empty_channel(2)]}
    return {"bot_token": "", "channels": [_empty_channel(1), _empty_channel(2)]}


def save_telegram_config_to_file(config_dict):
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_dict, f, indent=2)
        print(f"[TELEGRAM] Config saved to {CONFIG_FILE}")
    except Exception as e:
        print(f"[TELEGRAM] Failed to save config: {e}")


# In-memory config (always normalized to the new shape).
TELEGRAM_CONFIG = load_telegram_config_from_file()
print(f"[TELEGRAM] Config loaded from {CONFIG_FILE}")


# ═══════════════════════════════════════════════════════════
#  CHANNEL RESOLUTION  (single source of truth for "who gets this")
# ═══════════════════════════════════════════════════════════

def _bot_token() -> str:
    return (TELEGRAM_CONFIG or {}).get("bot_token", "") or ""


def _channels() -> List[dict]:
    return (TELEGRAM_CONFIG or {}).get("channels", []) or []


def _parse_hhmm(s: str) -> Optional[int]:
    """'HH:MM' -> minutes since midnight, or None if unparseable."""
    try:
        hh, mm = str(s).split(":")
        return int(hh) * 60 + int(mm)
    except Exception:
        return None


def _schedule_passes(schedule: dict, now: datetime) -> bool:
    """STRICT window: start <= now < end. Disabled schedule always passes."""
    if not schedule or not schedule.get("enabled"):
        return True
    start = _parse_hhmm(schedule.get("start", ""))
    end   = _parse_hhmm(schedule.get("end", ""))
    if start is None or end is None:
        return True  # fail-open on a malformed window
    cur = now.hour * 60 + now.minute
    return start <= cur < end


def _strategy_matches(channel: dict, strategy_id: Optional[str]) -> bool:
    """
    Strategy filter rule:
      - filter ["all"] / [] / contains "all"  -> always True
      - alert HAS a strategy_id               -> membership test
      - alert has NO strategy_id (system-wide)-> True (bypass)
    """
    flt = channel.get("strategy_filter", []) or []
    # Normalize: any "all" sentinel or empty list means "all strategies".
    if not flt or any(str(x).lower() == "all" for x in flt):
        return True
    if not strategy_id:
        return True  # system-wide alert bypasses the strategy filter
    sid = str(strategy_id).upper()
    allowed = {str(x).upper() for x in flt}
    # Expand any legacy family tokens that survived.
    expanded = set()
    for a in allowed:
        if a in _LEGACY_FAMILIES:
            expanded |= _LEGACY_FAMILIES[a]
        else:
            expanded.add(a)
    return sid in expanded


def _mode_matches(channel: dict, mode: Optional[str]) -> bool:
    mf = (channel.get("mode_filter", "all") or "all").lower()
    if mf == "all":
        return True
    return mf == (mode or "live").lower()


def _iter_active_channels(notif_key: str,
                          *,
                          mode: Optional[str] = None,
                          strategy_id: Optional[str] = None,
                          now: Optional[datetime] = None):
    """
    Yield (bot_token, chat_id, channel) for every channel that should receive
    an alert of type `notif_key`. This is the ONE place the full send rule
    lives; every notify_* fans out through it.
    """
    token = _bot_token()
    if not token:
        return
    if now is None:
        now = datetime.now()

    for ch in _channels():
        if not ch.get("enabled"):
            continue
        chat_id = ch.get("chat_id", "") or ""
        if not chat_id:
            continue
        if not (ch.get("notifications", {}) or {}).get(notif_key, False):
            continue
        if not _schedule_passes(ch.get("schedule", {}) or {}, now):
            continue
        # ── TG_SUMMARY_ALL_MODES_20261028 ── the daily summary (and the expiry
        # card / text fallback on the same toggle) is a whole-day digest: it
        # goes to every channel with Daily Summary ticked, whatever its
        # Paper / Live / All mode filter. Every other type keeps the filter.
        if notif_key != NOTIF_DAILY_SUMMARY and not _mode_matches(ch, mode):
            continue
        if not _strategy_matches(ch, strategy_id):
            continue
        yield token, chat_id, ch


def _fanout(notif_key: str, message: str, *,
            mode: Optional[str] = None,
            strategy_id: Optional[str] = None,
            reply_markup: Optional[dict] = None):
    """Send `message` to every channel that wants a `notif_key` alert."""
    sent = 0
    # ── KITE_LOGIN_NUDGE_20261027 ── kwarg only when there is a keyboard
    _kw = {"reply_markup": reply_markup} if reply_markup else {}
    for token, chat_id, _ch in _iter_active_channels(
        notif_key, mode=mode, strategy_id=strategy_id
    ):
        if send_telegram_message(token, chat_id, message, **_kw):
            sent += 1
    _LAST_FANOUT.sent = sent                   # ── STILL_WORKING_20261224 ──
    return sent


# ── STILL_WORKING_20261224 ── (TD-343) services/still_working.py keeps a second message about the same
# outage off the phone, but only when the first one got there
_LAST_FANOUT = threading.local()


def last_alert_sent() -> bool:
    """Did this thread's latest alert reach at least one Telegram channel?"""
    return bool(getattr(_LAST_FANOUT, "sent", 0))


# ═══════════════════════════════════════════════════════════
#  MARKET HOURS HELPER  (unchanged)
# ═══════════════════════════════════════════════════════════

def _is_market_hours() -> bool:
    # ── CAS_2026 ── NFO closes 15:40 from 2026-08-03 (CAS rollout), so 930
    # would suppress every alert for the last 10 live minutes of the session.
    # This gate is OPTION-LTP-driven (trade notifications), so it takes the
    # FNO clock — unlike the PST/TMA spot-staleness watchdogs, which stay on
    # the spot clock. See app/utils/market_hours.py.
    now = datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.hour * 60 + now.minute
    return 555 <= t < 945   # 09:15 → 15:45  (CAS_DEC2026_20261204: NFO close, was 15:40)


# ═══════════════════════════════════════════════════════════
#  DB HELPERS  (unchanged — self-contained summary queries)
# ═══════════════════════════════════════════════════════════

def _today_midnight_ts() -> int:
    today = date.today()
    return int(datetime(today.year, today.month, today.day, 0, 0, 0).timestamp())


def _query_today_live_summary() -> dict:
    try:
        from app.db.sqlite import get_conn
        conn = get_conn()
        midnight = _today_midnight_ts()
        rows = conn.execute(
            """
            SELECT strategy_id, entry_price, exit_price, qty
            FROM trades
            WHERE state = 'CLOSED'
              AND exit_time  IS NOT NULL
              AND exit_price IS NOT NULL
              AND entry_time >= ?
            """,
            (midnight,),
        ).fetchall()

        # ── paper-table LIVE union (BRK_V1 fence) ──
        try:
            prow = conn.execute(
                """
                SELECT strategy_name, entry_price, exit_price, qty
                FROM paper_trades
                WHERE trade_mode = 'LIVE'
                  AND state = 'CLOSED'
                  AND exit_time  IS NOT NULL
                  AND exit_price IS NOT NULL
                  AND entry_time >= ?
                """,
                (midnight,),
            ).fetchall()
            rows = list(rows) + [tuple(r) for r in prow]
        except Exception as e:
            print(f"[TELEGRAM] paper-table LIVE union failed: {e}")

        by_strategy: dict = {}
        total_pnl = 0.0
        wins = losses = 0
        for row in rows:
            strategy_id, entry_price, exit_price, qty = row
            pnl = (float(exit_price) - float(entry_price)) * int(qty)
            total_pnl += pnl
            if pnl > 0: wins += 1
            else:       losses += 1
            s = by_strategy.setdefault(strategy_id, {"pnl": 0.0, "count": 0})
            s["pnl"] += pnl
            s["count"] += 1

        v3_count = 0
        try:
            from app.db.scalp_v3_repo import get_closed_live_v3_trades_today
            for r in get_closed_live_v3_trades_today():
                pnl = float(r.get("realized_pnl") or 0)
                total_pnl += pnl
                if pnl > 0: wins += 1
                else:       losses += 1
                v3_count += 1
                s = by_strategy.setdefault("SCALP_V3", {"pnl": 0.0, "count": 0})
                s["pnl"] += pnl
                s["count"] += 1
        except Exception as e:
            print(f"[TELEGRAM] V3 live summary union failed: {e}")

        return {
            "total_pnl":   round(total_pnl, 2),
            "trade_count": len(rows) + v3_count,
            "wins":        wins,
            "losses":      losses,
            "by_strategy": by_strategy,
        }
    except Exception as e:
        print(f"[TELEGRAM] Live summary DB error: {e}")
        return {"total_pnl": 0.0, "trade_count": 0, "wins": 0, "losses": 0, "by_strategy": {}}


def _query_today_paper_summary() -> dict:
    try:
        from app.db.sqlite import get_conn
        conn = get_conn()
        midnight = _today_midnight_ts()
        rows = conn.execute(
            """
            SELECT strategy_name, pnl_value
            FROM paper_trades
            WHERE state = 'CLOSED'
              AND COALESCE(trade_mode, 'PAPER') = 'PAPER'  -- ── BRK_V1 fence ──
              AND exit_time  IS NOT NULL
              AND exit_price IS NOT NULL
              AND entry_time >= ?
            """,
            (midnight,),
        ).fetchall()

        by_strategy: dict = {}
        total_pnl = 0.0
        wins = losses = 0
        for row in rows:
            strategy_name, pnl_value = row
            pnl = float(pnl_value) if pnl_value is not None else 0.0
            total_pnl += pnl
            if pnl > 0: wins += 1
            else:       losses += 1
            s = by_strategy.setdefault(strategy_name, {"pnl": 0.0, "count": 0})
            s["pnl"] += pnl
            s["count"] += 1

        return {
            "total_pnl":   round(total_pnl, 2),
            "trade_count": len(rows),
            "wins":        wins,
            "losses":      losses,
            "by_strategy": by_strategy,
        }
    except Exception as e:
        print(f"[TELEGRAM] Paper summary DB error: {e}")
        return {"total_pnl": 0.0, "trade_count": 0, "wins": 0, "losses": 0, "by_strategy": {}}


def _query_open_live_positions() -> list:
    try:
        from app.db.sqlite import get_conn
        conn = get_conn()
        midnight = _today_midnight_ts()
        rows = conn.execute(
            """
            SELECT symbol, strategy_id, entry_price, qty, state,
                   COALESCE(trade_direction, 'LONG')
            FROM trades
            WHERE state != 'CLOSED'
              AND entry_time >= ?
            """,
            (midnight,),
        ).fetchall()
        return [
            {"symbol": r[0], "strategy_id": r[1], "entry_price": float(r[2]),
             "qty": int(r[3]), "state": r[4],
             "direction": (r[5] or "LONG")}      # ── TG_UNREAL_SIGN ──
            for r in rows
        ]
    except Exception as e:
        print(f"[TELEGRAM] Open positions DB error: {e}")
        return []


def _query_open_live_paper_table() -> list:
    """── BRK_V1 fence ── OPEN LIVE rows stored in the GENERIC paper_trades
    table (trade_mode='LIVE'): BRK_V1 today, TSG_V1's live legs equally —
    the base query above only reads `trades`, so these were invisible to
    the periodic summary (day-1 scar 2026-09-03). Generic by design so the
    NEXT paper_trades-LIVE strategy needs no edit here."""
    try:
        from app.db.sqlite import get_conn
        conn = get_conn()
        midnight = _today_midnight_ts()
        rows = conn.execute(
            """
            SELECT symbol, strategy_name, entry_price, qty, state,
                   COALESCE(trade_direction, 'LONG')
            FROM paper_trades
            WHERE trade_mode = 'LIVE'
              AND state != 'CLOSED'
              AND entry_time >= ?
            """,
            (midnight,),
        ).fetchall()
        return [
            {"symbol": r[0], "strategy_id": r[1], "entry_price": float(r[2]),
             "qty": int(r[3]), "state": r[4],
             "direction": (r[5] or "LONG")}
            for r in rows
        ]
    except Exception as e:
        print(f"[TELEGRAM] Open paper-table LIVE positions DB error: {e}")
        return []


def _query_open_paper_positions() -> list:
    try:
        from app.db.sqlite import get_conn
        conn = get_conn()
        midnight = _today_midnight_ts()
        rows = conn.execute(
            """
            SELECT symbol, strategy_name, entry_price, qty,
                   COALESCE(trade_direction, 'LONG')
            FROM paper_trades
            WHERE state = 'OPEN'
              AND entry_time >= ?
            """,
            (midnight,),
        ).fetchall()
        return [
            {"symbol": r[0], "strategy_name": r[1], "entry_price": float(r[2]),
             "qty": int(r[3]),
             "direction": (r[4] or "LONG")}      # ── TG_UNREAL_SIGN ──
            for r in rows
        ]
    except Exception as e:
        print(f"[TELEGRAM] Open paper positions DB error: {e}")
        return []


# ═══════════════════════════════════════════════════════════
#  API ENDPOINTS
# ═══════════════════════════════════════════════════════════

@router.get("/config")
async def get_telegram_config():
    """Return the normalized multi-channel config."""
    cfg = _normalize_config(TELEGRAM_CONFIG)
    return cfg


@router.post("/config")
async def save_telegram_config(config: TelegramConfigModel):
    """
    Persist the multi-channel config. Always normalized to exactly 2 channels
    so the UI and backend agree on shape.
    """
    global TELEGRAM_CONFIG
    incoming = config.dict()
    TELEGRAM_CONFIG = _normalize_config(incoming)
    save_telegram_config_to_file(TELEGRAM_CONFIG)
    for _ch in TELEGRAM_CONFIG.get("channels", []):        # ── TG_CHAT_NAMES_20261111 ──
        if str(_ch.get("chat_id") or "").strip():
            try:
                _chat_history_touch(_ch["chat_id"])
            except Exception:
                pass
    return {"success": True, "config": TELEGRAM_CONFIG}


@router.post("/test")
async def test_telegram_connection(request: TelegramTestRequest):
    message = "✅ Scalp Terminal Connected!\n\nThis is a test message."
    success = send_telegram_message(request.bot_token, request.chat_id, message)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to send test message.")
    _chat_history_touch(request.chat_id)   # ── TG_CHAT_NAMES_20261111 ──
    return {"success": True}


# ── TG_CHAT_NAMES_20261111 BEGIN ── names for chat ids, and the chats this
# install has used or seen, so a forgotten id can be picked from a list.
# Read-only Telegram calls with the saved bot token: getMe, getChat,
# getChatMember, and getUpdates WITHOUT an offset (it never confirms or
# deletes updates; a bot with a webhook just returns 409 → skipped).
CHAT_HISTORY_FILE = CONFIG_FILE.parent / "telegram_chat_history.json"
_CHAT_INFO_CACHE: Dict[tuple, tuple] = {}      # (token, chat_id) -> (info, ts)
_CHAT_INFO_TTL_S = 600
_CHAT_HISTORY_MAX = 30


def _tg_get(token: str, method: str, params: Optional[dict] = None, timeout: float = 6):
    """(ok, result_or_description). Never raises."""
    try:
        r = requests.get(f"https://api.telegram.org/bot{token}/{method}",
                         params=params or {}, timeout=timeout)
        js = r.json() if r.content else {}
        if js.get("ok"):
            return True, js.get("result")
        return False, str(js.get("description") or f"HTTP {r.status_code}")
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def _chat_title(chat: dict) -> str:
    if not isinstance(chat, dict):
        return ""
    t = chat.get("title")
    if t:
        return str(t)
    name = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
    return name or (("@" + chat["username"]) if chat.get("username") else "")


def _load_chat_history() -> Dict[str, dict]:
    try:
        raw = json.loads(CHAT_HISTORY_FILE.read_text())
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_chat_history(hist: Dict[str, dict]) -> None:
    try:
        keep = dict(sorted(hist.items(), key=lambda kv: kv[1].get("last_used") or 0,
                           reverse=True)[:_CHAT_HISTORY_MAX])
        CHAT_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CHAT_HISTORY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(keep, indent=2))
        tmp.replace(CHAT_HISTORY_FILE)
    except Exception as e:
        print(f"[TELEGRAM] chat history save failed: {e}")


def _chat_history_touch(chat_id, title: str = "", ctype: str = "") -> None:
    cid = str(chat_id or "").strip()
    if not cid:
        return
    hist = _load_chat_history()
    row = hist.get(cid) or {}
    row["last_used"] = int(time.time())
    if title:
        row["title"] = title
    if ctype:
        row["type"] = ctype
    hist[cid] = row
    _save_chat_history(hist)


def lookup_chat(token: str, chat_id: str, *, use_cache: bool = True) -> dict:
    """{ok, chat_id, title, type, username, bot_status, can_post, error}"""
    cid = str(chat_id or "").strip()
    out = {"ok": False, "chat_id": cid, "title": "", "type": "", "username": "",
           "bot_status": "", "can_post": None, "error": ""}
    if not token:
        out["error"] = "Set the bot token first."
        return out
    if not cid:
        out["error"] = "Enter a chat ID."
        return out
    key = (token, cid)
    hit = _CHAT_INFO_CACHE.get(key)
    if use_cache and hit and time.time() - hit[1] < _CHAT_INFO_TTL_S:
        return dict(hit[0])
    ok, chat = _tg_get(token, "getChat", {"chat_id": cid})
    if not ok:
        low = str(chat).lower()
        if "not found" in low:
            out["error"] = ("This bot can't see that chat. Add the bot to the group or "
                            "channel (as an admin for a channel), or open a chat with the "
                            "bot and press Start.")
        elif "unauthorized" in low:
            out["error"] = "The saved bot token was rejected by Telegram."
        else:
            out["error"] = f"Telegram: {chat}"
        return out
    out.update(ok=True, title=_chat_title(chat), type=str(chat.get("type") or ""),
               username=str(chat.get("username") or ""))
    me_ok, me = _tg_get(token, "getMe")
    if me_ok and out["type"] != "private":
        m_ok, member = _tg_get(token, "getChatMember", {"chat_id": cid, "user_id": me.get("id")})
        if m_ok:
            st = str(member.get("status") or "")
            out["bot_status"] = st
            if out["type"] == "channel":
                out["can_post"] = st == "creator" or (st == "administrator"
                                                     and bool(member.get("can_post_messages", True)))
            else:
                out["can_post"] = st in ("creator", "administrator", "member") or (
                    st == "restricted" and bool(member.get("can_send_messages")))
    elif out["type"] == "private":
        out["can_post"] = True
    _CHAT_INFO_CACHE[key] = (dict(out), time.time())
    hist = _load_chat_history()
    if cid in hist:                     # refresh the stored name, keep its last_used
        hist[cid]["title"], hist[cid]["type"] = out["title"], out["type"]
        _save_chat_history(hist)
    return out


@router.get("/bot-info")
def telegram_bot_info():
    token = _bot_token()
    if not token:
        return {"ok": False, "error": "No bot token saved."}
    ok, me = _tg_get(token, "getMe")
    if not ok:
        return {"ok": False, "error": f"Telegram: {me}"}
    return {"ok": True, "name": str(me.get("first_name") or ""),
            "username": str(me.get("username") or ""), "id": me.get("id")}


@router.get("/chat-info")
def telegram_chat_info(chat_id: str = "", refresh: bool = False):
    return lookup_chat(_bot_token(), chat_id, use_cache=not refresh)


@router.get("/known-chats")
def telegram_known_chats():
    """Chats this install has used (history) plus chats the bot has seen in
    Telegram's last ~24 h of updates. Newest first."""
    token = _bot_token()
    rows: Dict[str, dict] = {}
    for cid, h in _load_chat_history().items():
        rows[cid] = {"chat_id": cid, "title": h.get("title", ""), "type": h.get("type", ""),
                     "source": "used", "last_seen": int(h.get("last_used") or 0)}
    for ch in _channels():                      # current settings count as used
        cid = str(ch.get("chat_id") or "").strip()
        if cid and cid not in rows:
            rows[cid] = {"chat_id": cid, "title": "", "type": "", "source": "used",
                         "last_seen": 0}
    seen_note = ""
    if token:
        ok, updates = _tg_get(token, "getUpdates", {"timeout": 0, "limit": 100})
        if ok and isinstance(updates, list):
            for u in updates:
                for k in ("message", "edited_message", "channel_post", "edited_channel_post",
                          "my_chat_member", "chat_member", "chat_join_request"):
                    chat = (u.get(k) or {}).get("chat") if isinstance(u.get(k), dict) else None
                    if not chat or chat.get("id") is None:
                        continue
                    cid = str(chat["id"])
                    ts = int((u.get(k) or {}).get("date") or 0)
                    r = rows.get(cid) or {"chat_id": cid, "title": "", "type": "",
                                          "source": "seen", "last_seen": 0}
                    r["title"] = r["title"] or _chat_title(chat)
                    r["type"] = r["type"] or str(chat.get("type") or "")
                    r["last_seen"] = max(r["last_seen"], ts)
                    rows[cid] = r
        elif not ok and "webhook" in str(updates).lower():
            seen_note = "This bot uses a webhook, so only chats used in this app are listed."
    for cid, r in rows.items():                 # fill missing names (cached lookups)
        if not r["title"] and token:
            info = lookup_chat(token, cid)
            if info.get("ok"):
                r["title"], r["type"] = info["title"], info["type"]
    out = sorted(rows.values(), key=lambda r: r["last_seen"], reverse=True)
    return {"ok": True, "chats": out[:_CHAT_HISTORY_MAX], "note": seen_note}
# ── TG_CHAT_NAMES_20261111 END ──


# 🔥 DEBUG — fire a REAL critical alert end-to-end so delivery can be confirmed.
@router.post("/debug/send-critical")
async def debug_send_critical():
    notify_critical({
        "severity": "error",
        "message": "🧪 TEST CRITICAL ALERT — if you see this, critical delivery works.",
    })
    return {"success": True, "message": "Critical alert dispatched to all eligible channels."}


# ── KITE_LOGIN_NUDGE_20261027 ── send the morning Kite-login nudge NOW (any
# day, any time) so the Telegram button → phone login → callback flow can be
# rehearsed outside market hours.
@router.post("/debug/send-kite-login")
async def debug_send_kite_login():
    from app.jobs.broker_session_watch import send_login_nudge
    ok, detail = send_login_nudge()
    return {"success": ok, "message": detail}


# 🔥 DEBUG — simulate an order rejection end-to-end (no real order involved).
@router.post("/debug/send-rejection")
async def debug_send_rejection():
    notify_order_rejection({
        "strategy_id": None,   # system-wide (no order_id to resolve)
        "symbol": "NIFTY24FEB22000CE",
        "status_message": "Insufficient funds (simulated)",
        "order_id": "TEST-0000",
    })
    return {"success": True, "message": "Rejection alert dispatched to all eligible channels."}


# 🔥 DEBUG — fire all trade-activity event types (tone test for in-app feed).
@router.post("/debug/send-all-event-types")
async def send_all_event_types():
    import asyncio
    base = {
        "strategy_id": "SCALP_V1", "mode": "paper",
        "symbol": "NIFTY24FEB22000CE", "side": "CE", "entry_price": 45.50,
    }
    try:
        notify_trade_entry({**base, "quantity": 50, "sl": 40.00, "tp": 55.00})
        await asyncio.sleep(2.5)
        notify_tp_exit({**base, "exit_price": 55.00, "pnl": 475})
        await asyncio.sleep(2.5)
        notify_sl_exit({**base, "exit_price": 40.00, "pnl": -275})
        await asyncio.sleep(2.5)
        notify_manual_exit({**base, "exit_price": 52.00, "pnl": 325, "exit_reason": "SuperTrend"})
        await asyncio.sleep(2.5)
        notify_manual_exit({**base, "exit_price": 41.00, "pnl": -225, "exit_reason": "SuperTrend"})
        return {"success": True, "message": "Fired ENTER, TP, SL, EXIT(+), EXIT(-)."}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ═══════════════════════════════════════════════════════════
#  CORE SEND FUNCTION  (unchanged)
# ═══════════════════════════════════════════════════════════

# ── TG_SENDER_LABEL_20261111 BEGIN ── who sent it, in shared chats.
# A post in a Telegram CHANNEL always appears under the channel's name, not
# the bot's: two installs (two bots) posting to one channel were
# indistinguishable. In channels and groups (negative chat ids) every
# message and card caption now opens with the sending bot's own display
# name, read once from Telegram (getMe) and cached. Private chats are
# unchanged — the bot's name already shows there. Fail-open: no name, no
# prefix; nothing ever blocks a send.
_BOT_NAME_CACHE: Dict[str, tuple] = {}     # token -> (name, fetched_at)
_BOT_NAME_RETRY_S = 300


def _bot_display_name(bot_token: str) -> str:
    if not bot_token:
        return ""
    hit = _BOT_NAME_CACHE.get(bot_token)
    now = time.time()
    if hit and (hit[0] or now - hit[1] < _BOT_NAME_RETRY_S):
        return hit[0]
    name = ""
    try:
        r = requests.get(f"https://api.telegram.org/bot{bot_token}/getMe", timeout=4)
        if r.status_code == 200:
            name = str(((r.json() or {}).get("result") or {}).get("first_name") or "").strip()
    except Exception as e:
        print(f"[TELEGRAM] getMe failed: {e}")
    _BOT_NAME_CACHE[bot_token] = (name, now)
    return name


def sender_prefix(bot_token: str, chat_id, html: bool = True) -> str:
    """'🤖 <b>Bot name</b>\n' for channels/groups; '' for private chats."""
    try:
        s = str(chat_id or "").strip()
        if not s.startswith("-"):
            return ""
        name = _bot_display_name(bot_token)
        if not name:
            return ""
        return f"🤖 <b>{_esc(name)}</b>\n" if html else f"🤖 {name}\n"
    except Exception:
        return ""
# ── TG_SENDER_LABEL_20261111 END ──


def send_telegram_message(bot_token: str, chat_id: str, message: str, parse_mode: str = "HTML",
                          reply_markup: Optional[dict] = None) -> bool:
    # ── TEST_ALERT_GUARD_20261015 ── a test process never reaches Telegram
    try:
        from app.utils.test_guard import outbound_blocked
        if outbound_blocked():
            print("[TELEGRAM][TEST_GUARD] suppressed — test process")
            return False
    except Exception:
        pass
    # ── UI_MASK ── LAST line of defence: structured fields are masked at their
    # call sites, but alert prose embeds raw ids too ("TSG_V1 max-loss guard
    # active"). Every outgoing string gets one scrub pass here so no future
    # caller can leak a real name by forgetting to mask.
    message = mask_text(message)
    message = sender_prefix(bot_token, chat_id,
                            html=str(parse_mode or "").upper() == "HTML") + message   # ── TG_SENDER_LABEL_20261111 ──
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {"chat_id": chat_id, "text": message, "parse_mode": parse_mode}
    # ── KITE_LOGIN_NUDGE_20261027 ── optional inline keyboard (URL buttons)
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code == 400 and str(parse_mode or "").upper() == "HTML":
            # ── SNX_LIVE_SAFE_20261228 ── (DEF-372) a "<" that opens no tag, as in the text of an error: Telegram refuses the whole message. Sent as plain text
            payload.pop("parse_mode")
            payload["text"] = html.unescape(re.sub(r"</?(?:b|strong|i|em|u|s|code|pre|a)(?:\s[^<>]*)?>", "", message))
            response = requests.post(url, json=payload, timeout=10)
        return response.status_code == 200
    except Exception as e:
        print(f"[TELEGRAM] Send failed: {e}")
        return False


# ═══════════════════════════════════════════════════════════
#  NOTIFICATIONS
#
#  Each trade notification records an in-app event FIRST (independent of
#  Telegram channel toggles), then fans out to channels via the type
#  tradeActivity, carrying mode + strategy_id so per-channel mode/strategy
#  filters apply.
# ═══════════════════════════════════════════════════════════


def _p2(v):
    """Price for display — 2dp, tolerant of None/str (kills float dust like
    244.46000000000004 from level arithmetic)."""
    try:
        return f"{float(v):,.2f}"
    except Exception:
        return v


def notify_trade_entry(trade_data: dict):
    record_event(
        EVENT_ENTER,
        strategy_id=trade_data.get("strategy_id", ""),
        symbol=trade_data.get("symbol", ""),
        side=trade_data.get("side"),
        mode=trade_data.get("mode", "live"),
        entry_price=trade_data.get("entry_price"),
    )
    _monitor_tap("trade", "TRADE_ENTRY", trade_data)   # ── FLEET_MONITOR_20261127 ──

    mode = trade_data.get("mode", "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"
    sl_val = trade_data.get("sl"); tp_val = trade_data.get("tp")
    sl_str = f"₹{_p2(sl_val)}" if sl_val else "—"
    tp_str = f"₹{_p2(tp_val)}" if tp_val else "—"
    note = trade_data.get("note", "")
    note_line = f"\n⚠️ {note}" if note else ""

    message = f"""
🎯 <b>TRADE ENTRY</b> {mode_badge}

Strategy: {codename(trade_data.get('strategy_id')) or 'Unknown'}
Symbol: <code>{trade_data.get('symbol')}</code>
Side: {trade_data.get('side')}
Entry: ₹{_p2(trade_data.get('entry_price'))}
Quantity: {trade_data.get('quantity')}

SL: {sl_str} | TP: {tp_str}
Time: {datetime.now().strftime('%H:%M:%S')}{note_line}
""".strip()

    _fanout(NOTIF_TRADE_ACTIVITY, message,
            mode=mode, strategy_id=trade_data.get("strategy_id"))


# ── GROUP_ENTRY BEGIN ──────────────────────────────────────────────────────
# Multi-leg strategies (TSG_V1, IC_V1, IC_V2) open an entire basket in ONE
# action. Fanning notify_trade_entry per leg produced N near-identical
# messages with no basket context — no net credit, no group SL, no expiry,
# and no way to tell a 4-leg condor from four unrelated scalps. This emits
# ONE composite message plus ONE in-app event for the whole basket.
#
# CONTRACT (strategy_id + legs required; everything else optional):
#   strategy_id     "TSG_V1"
#   strategy_label  "Time Strangle"          — pretty name for the header
#   mode            "live" | "paper"
#   expiry          "2026-08-11" (ISO)       — rendered as "exp 11 Aug",
#                                              also used to shorten symbols
#   lots, lot_size  ints                     — rendered as "1 lot x 65"
#   note            str                      — appended as a ⚠️ line
#   risk            [[label, value], ...]    — pre-formatted key/value lines
#   legs            [{leg_id, action, opt_type, symbol, strike, qty,
#                     entry_price}, ...]     — strike optional (see _leg_label)
#
# Net credit/debit and per-unit points are derived HERE so every group
# strategy reports them identically and no caller re-implements the sign.
#
# In-app: exactly ONE EVENT_ENTER for the basket (not N), so a 4-leg entry
# produces one tone and one toast instead of four stacked ones.

_ZERODHA_MONTH_CODE = {
    1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6",
    7: "7", 8: "8", 9: "9", 10: "O", 11: "N", 12: "D",
}
_MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _esc(s) -> str:
    """Minimal HTML escape — no new imports, safe inside <pre>."""
    return (str(s).replace("&", "&amp;")
                  .replace("<", "&lt;")
                  .replace(">", "&gt;"))


def _expiry_label(expiry_iso: str) -> str:
    """'2026-08-11' -> '11 Aug'. Anything unparseable -> ''."""
    try:
        y, m, d = str(expiry_iso).split("-")
        return f"{int(d)} {_MONTH_ABBR[int(m) - 1]}"
    except Exception:
        return ""


def _strip_expiry_token(rest: str, expiry_iso: str) -> str:
    """
    Strip the Zerodha expiry token off a symbol tail so '2681124750CE'
    becomes '24750CE'. Handles the weekly (YY<M>DD, e.g. 26811) and monthly
    (YYMMM, e.g. 26AUG) forms. Returns `rest` unchanged if nothing matches —
    the caller then falls back to the full symbol, so a bad guess can never
    invent a wrong strike.
    """
    try:
        y, m, d = str(expiry_iso).split("-")
        yy = y[2:]
        weekly = f"{yy}{_ZERODHA_MONTH_CODE[int(m)]}{int(d):02d}"
        monthly = f"{yy}{_MONTH_ABBR[int(m) - 1].upper()}"
    except Exception:
        return rest
    for token in (weekly, monthly):
        if rest.startswith(token):
            return rest[len(token):]
    return rest


def _leg_label(leg: dict, underlying: str, expiry_iso: str) -> str:
    """
    '24750 CE' — the readable identity of a leg.

    1. Explicit `strike` wins (TSG passes it).
    2. Else derive from the symbol by stripping underlying + expiry token
       (IC's LegCore carries no strike; this avoids touching its core).
    3. Else fall back to the raw symbol. Never guesses.
    """
    opt = str(leg.get("opt_type") or "").upper()
    strike = leg.get("strike")
    try:
        if strike and float(strike) > 0:
            return f"{float(strike):g} {opt}".strip()
    except Exception:
        pass

    sym = str(leg.get("symbol") or "")
    up = sym.upper()
    if underlying and up.startswith(underlying) and (
        up.endswith("CE") or up.endswith("PE")
    ):
        opt = opt or up[-2:]
        rest = _strip_expiry_token(up[len(underlying):-2], expiry_iso)
        if rest and rest.isdigit():
            return f"{rest} {opt}"
    return sym or "?"


def _infer_underlying(symbol: str) -> str:
    up = str(symbol or "").upper()
    for u in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY", "SENSEX"):
        if up.startswith(u):
            return u
    return ""


def notify_group_entry(group_data: dict):
    legs = [l for l in (group_data.get("legs") or []) if l]
    if not legs:
        return
    _monitor_tap("group", "GROUP_ENTRY", group_data)   # ── FLEET_MONITOR_20261127 ──

    strategy_id = group_data.get("strategy_id") or ""
    # ── UI_MASK ── label is ALWAYS the codename; callers no longer pass one.
    label = codename(strategy_id) or "Basket"
    mode = (group_data.get("mode") or "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"
    expiry_iso = str(group_data.get("expiry") or "")
    underlying = _infer_underlying(legs[0].get("symbol"))

    # ── economics: signed net premium (credit positive) ──
    net_value = 0.0
    net_unit = 0.0
    qtys = set()
    for l in legs:
        try:
            px = float(l.get("entry_price") or 0.0)
            qty = int(l.get("qty") or 0)
        except Exception:
            px, qty = 0.0, 0
        sign = 1.0 if str(l.get("action", "")).upper() == "SELL" else -1.0
        net_value += sign * px * qty
        net_unit += sign * px
        qtys.add(qty)

    # ── leg table (aligned; kept under ~30 cols so it never wraps on a phone) ──
    rows = []
    for l in legs:
        tag = "S" if str(l.get("action", "")).upper() == "SELL" else "B"
        name = _leg_label(l, underlying, expiry_iso)
        try:
            px = f"{float(l.get('entry_price') or 0):,.2f}"
        except Exception:
            px = "—"
        rows.append(
            f"{_esc(l.get('leg_id', '?')):<4}{tag}  {_esc(name):<11}"
            f"{_esc(l.get('qty', 0)):>4} @ {px:>8}"
        )

    # ── header context line ── (no raw strategy_id: the label carries identity)
    bits = []
    if underlying:
        bits.append(underlying)
    exp_lbl = _expiry_label(expiry_iso)
    if exp_lbl:
        bits.append(f"exp {exp_lbl}")
    lots = group_data.get("lots")
    lot_size = group_data.get("lot_size")
    if lots:
        bits.append(f"{lots} lot{'s' if int(lots) != 1 else ''}"
                    + (f" x {lot_size}" if lot_size else ""))
    context = " · ".join(str(b) for b in bits if b)

    # ── net line ──
    kind = "Net credit" if net_value >= 0 else "Net debit"
    unit_str = f"  ({abs(net_unit):,.2f} pts)" if len(qtys) == 1 else ""
    net_line = f"{kind}: <b>₹{abs(net_value):,.0f}</b>{unit_str}"

    risk_lines = []
    for pair in (group_data.get("risk") or []):
        try:
            risk_lines.append(f"{_esc(pair[0])}: {_esc(pair[1])}")
        except Exception:
            continue

    note = group_data.get("note", "")
    note_line = f"\n⚠️ {_esc(note)}" if note else ""

    message = (
        f"🎯 <b>BASKET ENTRY</b> · {_esc(label)}\n"
        f"{mode_badge} · {_esc(context)}\n\n"
        f"<pre>" + "\n".join(rows) + "</pre>\n"
        f"{net_line}\n"
        + ("\n".join(risk_lines) + "\n" if risk_lines else "")
        + f"Time: {datetime.now().strftime('%H:%M:%S')}{note_line}"
    )

    # ONE in-app event for the basket (before any channel filtering).
    shorts = [_leg_label(l, underlying, expiry_iso) for l in legs
              if str(l.get("action", "")).upper() == "SELL"]
    basket_symbol = (
        f"{underlying} {' / '.join(shorts)}".strip() if shorts
        else str(legs[0].get("symbol") or "")
    )
    record_event(
        EVENT_ENTER,
        strategy_id=strategy_id,
        symbol=basket_symbol,
        side=f"{len(legs)}-LEG",
        mode=mode,
        entry_price=round(net_unit, 2),
    )

    _fanout(NOTIF_TRADE_ACTIVITY, message, mode=mode, strategy_id=strategy_id)
# ── GROUP_ENTRY END ────────────────────────────────────────────────────────

# ── GROUP_EXIT BEGIN ───────────────────────────────────────────────────────
# The mirror of notify_group_entry: ONE message when a multi-leg basket (or a
# subset of it) is closed, with per-leg realized P&L, the batch total, and the
# day's running realized. Reuses the same leg-label / escaping helpers, so an
# entry and its exit line up column-for-column in the chat.
#
# CONTRACT (strategy_id + legs required):
#   strategy_id, mode, expiry      — as notify_group_entry
#   reason        "MTM_SL" | "MTM_TARGET" | "IV_SL" | "EOD" | "KILL" | ...
#   legs          [{leg_id, action, opt_type, symbol, strike, qty,
#                   entry_price, exit_price, pnl?}]   pnl optional; derived
#                                                     from action if absent
#   totals        [[label, value], ...]  — e.g. day realized
#   note          str                    — e.g. "2 of 4 legs closed"
#   footer        str                    — e.g. "gross, before charges"
#
# In-app: ONE event, typed by reason so the audio tone still means something
# (SL-ish -> EVENT_SL, target -> EVENT_TP, everything else -> EVENT_EXIT).

_SL_REASONS = {"SL", "MTM_SL", "IV_SL", "IV_SL_HEDGE", "MTC_COST",
               "MTC_MARKET_OUT"}
_TP_REASONS = {"TP", "MTM_TARGET", "TARGET"}


def _leg_pnl(leg: dict) -> Optional[float]:
    """Realized P&L for one leg. Uses the caller's value when supplied
    (the strategy core is authoritative); otherwise derives it from the
    action so the sign is never guessed at the call site."""
    if leg.get("pnl") is not None:
        try:
            return float(leg["pnl"])
        except Exception:
            return None
    try:
        entry = float(leg.get("entry_price"))
        exit_ = float(leg.get("exit_price"))
        qty = int(leg.get("qty") or 0)
    except Exception:
        return None
    if str(leg.get("action", "")).upper() == "SELL":
        return (entry - exit_) * qty
    return (exit_ - entry) * qty


def notify_group_exit(group_data: dict):
    legs = [l for l in (group_data.get("legs") or []) if l]
    if not legs:
        return

    strategy_id = group_data.get("strategy_id") or ""
    label = codename(strategy_id) or "Basket"      # ── UI_MASK ──
    mode = (group_data.get("mode") or "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"
    expiry_iso = str(group_data.get("expiry") or "")
    reason = str(group_data.get("reason") or "EXIT").upper()
    underlying = _infer_underlying(legs[0].get("symbol"))

    rows = []
    batch_pnl = 0.0
    have_pnl = False
    for l in legs:
        tag = "S" if str(l.get("action", "")).upper() == "SELL" else "B"
        name = _leg_label(l, underlying, expiry_iso).replace(" ", "")
        pnl = _leg_pnl(l)
        if pnl is not None:
            batch_pnl += pnl
            have_pnl = True
            pnl_s = f"{pnl:+,.0f}"
        else:
            pnl_s = "—"
        try:
            e = f"{float(l.get('entry_price') or 0):,.2f}"
        except Exception:
            e = "—"
        try:
            x = f"{float(l.get('exit_price') or 0):,.2f}"
        except Exception:
            x = "—"
        rows.append(
            f"{_esc(l.get('leg_id', '?')):<3}{tag} {_esc(name):<9}"
            f"{e:>7}→{x:>7} {pnl_s:>7}"
        )

    bits = []
    if underlying:
        bits.append(underlying)
    exp_lbl = _expiry_label(expiry_iso)
    if exp_lbl:
        bits.append(f"exp {exp_lbl}")
    context = " · ".join(bits)

    head_emoji = "🔴" if (have_pnl and batch_pnl < 0) else "🟢"
    sign = "-" if batch_pnl < 0 else "+"
    total_line = (f"Batch P&L: <b>{sign}₹{abs(batch_pnl):,.0f}</b>" if have_pnl
                  else "Batch P&L: —")

    extra = []
    for pair in (group_data.get("totals") or []):
        try:
            extra.append(f"{_esc(pair[0])}: {_esc(pair[1])}")
        except Exception:
            continue

    note = group_data.get("note", "")
    footer = group_data.get("footer", "")

    message = (
        f"{head_emoji} <b>BASKET EXIT</b> · {_esc(label)} · {_esc(reason)}\n"
        f"{mode_badge}" + (f" · {_esc(context)}" if context else "") + "\n\n"
        f"<pre>" + "\n".join(rows) + "</pre>\n"
        f"{total_line}\n"
        + ("\n".join(extra) + "\n" if extra else "")
        + f"Time: {datetime.now().strftime('%H:%M:%S')}"
        + (f"\n⚠️ {_esc(note)}" if note else "")
        + (f"\n<i>{_esc(footer)}</i>" if footer else "")
    )

    event_type = (EVENT_SL if reason in _SL_REASONS else
                  EVENT_TP if reason in _TP_REASONS else EVENT_EXIT)
    shorts = [_leg_label(l, underlying, expiry_iso) for l in legs
              if str(l.get("action", "")).upper() == "SELL"]
    basket_symbol = (f"{underlying} {' / '.join(shorts)}".strip() if shorts
                     else str(legs[0].get("symbol") or ""))
    record_event(
        event_type,
        strategy_id=strategy_id,
        symbol=basket_symbol,
        side=f"{len(legs)}-LEG",
        mode=mode,
        pnl=round(batch_pnl, 2) if have_pnl else None,
    )
    _monitor_tap("group", "GROUP_EXIT", group_data,   # ── FLEET_MONITOR_20261127 ──
                 pnl=round(batch_pnl, 2) if have_pnl else None)

    _fanout(NOTIF_TRADE_ACTIVITY, message, mode=mode, strategy_id=strategy_id)
# ── GROUP_EXIT END ─────────────────────────────────────────────────────────


def notify_tp_exit(trade_data: dict):
    record_event(
        EVENT_TP,
        strategy_id=trade_data.get("strategy_id", ""),
        symbol=trade_data.get("symbol", ""),
        side=trade_data.get("side"),
        mode=trade_data.get("mode", "live"),
        entry_price=trade_data.get("entry_price"),
        exit_price=trade_data.get("exit_price"),
        pnl=trade_data.get("pnl"),
    )
    _monitor_tap("trade", "TRADE_EXIT", {**trade_data, "exit_reason": trade_data.get("exit_reason") or "TP"})   # ── FLEET_MONITOR_20261127 ──

    pnl = trade_data.get("pnl") or 0
    pnl_emoji = "🟢" if pnl >= 0 else "🔴"
    mode = trade_data.get("mode", "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"

    message = f"""
{pnl_emoji} <b>TARGET HIT</b> {mode_badge}

Strategy: {codename(trade_data.get('strategy_id'))}
Symbol: <code>{trade_data.get('symbol')}</code>
Entry: ₹{_p2(trade_data.get('entry_price'))}
Exit: ₹{_p2(trade_data.get('exit_price'))}

P&L: <b>₹{pnl:,.0f}</b>
Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(NOTIF_TRADE_ACTIVITY, message,
            mode=mode, strategy_id=trade_data.get("strategy_id"))


def notify_sl_exit(trade_data: dict):
    record_event(
        EVENT_SL,
        strategy_id=trade_data.get("strategy_id", ""),
        symbol=trade_data.get("symbol", ""),
        side=trade_data.get("side"),
        mode=trade_data.get("mode", "live"),
        entry_price=trade_data.get("entry_price"),
        exit_price=trade_data.get("exit_price"),
        pnl=trade_data.get("pnl"),
    )
    _monitor_tap("trade", "TRADE_EXIT", {**trade_data, "exit_reason": trade_data.get("exit_reason") or "SL"})   # ── FLEET_MONITOR_20261127 ──

    pnl = trade_data.get("pnl") or 0
    mode = trade_data.get("mode", "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"

    message = f"""
🛑 <b>STOP-LOSS HIT</b> {mode_badge}

Strategy: {codename(trade_data.get('strategy_id'))}
Symbol: <code>{trade_data.get('symbol')}</code>
Entry: ₹{_p2(trade_data.get('entry_price'))}
Exit: ₹{_p2(trade_data.get('exit_price'))}

Loss: <b>₹{pnl:,.0f}</b>
Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(NOTIF_TRADE_ACTIVITY, message,
            mode=mode, strategy_id=trade_data.get("strategy_id"))


def notify_manual_exit(trade_data: dict):
    record_event(
        EVENT_EXIT,
        strategy_id=trade_data.get("strategy_id", ""),
        symbol=trade_data.get("symbol", ""),
        side=trade_data.get("side"),
        mode=trade_data.get("mode", "live"),
        entry_price=trade_data.get("entry_price"),
        exit_price=trade_data.get("exit_price"),
        pnl=trade_data.get("pnl"),
    )

    pnl = trade_data.get("pnl") or 0
    pnl_emoji = "🟢" if pnl >= 0 else "🔴"
    mode = trade_data.get("mode", "live").lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"

    # ── CLOSE_MSG_FIX_20261029 ── the reason was read ONLY from
    # "exit_reason" and defaulted to "Manual": IC passes "reason", TMA_V2
    # passes it inside "note", so every non-SL/TP exit of those strategies
    # (EOD, time exit, signal, expiry…) was announced as "Manual".
    reason = str(trade_data.get("exit_reason") or trade_data.get("reason") or "").strip()
    note = str(trade_data.get("note") or "").strip()
    if not reason:
        reason, note = (note, "") if note else ("Manual", "")
    note_line = f"\nNote: {note}" if note and note not in reason else ""
    _monitor_tap("trade", "TRADE_EXIT", {**trade_data, "exit_reason": reason})   # ── FLEET_MONITOR_20261127 ──

    message = f"""
{pnl_emoji} <b>POSITION CLOSED</b> {mode_badge}

Strategy: {codename(trade_data.get('strategy_id'))}
Symbol: <code>{trade_data.get('symbol')}</code>
Reason: {reason}{note_line}

P&L: <b>₹{pnl:,.0f}</b>
Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(NOTIF_TRADE_ACTIVITY, message,
            mode=mode, strategy_id=trade_data.get("strategy_id"))


def notify_overnight_carry(trade_data: dict):
    """── CLOSE_MSG_FIX_20261029 ── a position kept open overnight. Icarus used
    to announce its carry commit through notify_manual_exit ("POSITION CLOSED
    · Reason: Manual · P&L ₹0") while the legs stayed open — in LIVE that
    would read as a closed book. This says what actually happened and records
    no EXIT event (the caller already records its own IC_CARRY alert)."""
    mode = str(trade_data.get("mode", "live")).lower()
    mode_badge = "🟢 LIVE" if mode == "live" else "📄 PAPER"
    legs = [s for s in str(trade_data.get("symbol") or "").split(", ") if s]
    leg_lines = "\n".join(f"<code>{s}</code>" for s in legs) or "—"
    qty = trade_data.get("quantity")
    message = f"""
🌙 <b>CARRYING OVERNIGHT</b> {mode_badge}

Strategy: {codename(trade_data.get('strategy_id'))}
Legs ({len(legs)}{f' · qty {qty}' if qty else ''}):
{leg_lines}

Still OPEN — closes in the next session's open window.
Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(NOTIF_TRADE_ACTIVITY, message,
            mode=mode, strategy_id=trade_data.get("strategy_id"))


def notify_position_update(update_data: dict = None):
    """
    Position updates — only during market hours. Built PER CHANNEL so each
    channel's mode_filter decides which sections (LIVE / PAPER) it sees. A
    Live-only channel with no live open positions receives nothing.
    """
    if not _is_market_hours():
        return

    live_open  = (_query_open_live_positions() + _query_open_live_paper_table())
    paper_open = _query_open_paper_positions()
    if not live_open and not paper_open:
        print("[TELEGRAM] Position update skipped — no open positions in DB")
        return

    try:
        from app.marketdata.ltp_store import LTPStore
    except Exception:
        LTPStore = None
    import time as _time

    def _section(title, badge, positions):
        if not positions:
            return None
        # ── TG_UNREAL_SIGN ── (2026-08-12) unrealized P&L was computed as
        # (ltp − entry) × qty for EVERY leg, ignoring direction — correct
        # for longs, sign-FLIPPED for shorts. In short-premium baskets
        # (TSG, IC, IC_V2, PST_SELL) the shorts dominate, so the whole
        # number flipped: +₹300 MTM notified as −₹300. Same formula as
        # risk_mtm_guard._pos_pnl now: SHORT → (entry − ltp) × qty.
        # Legs with no fresh LTP (>300s or absent) used to be skipped
        # SILENTLY, making a partial sum look authoritative — they are
        # now counted and disclosed in the message.
        unreal = 0.0
        unpriced = 0
        for p in positions:
            result = LTPStore.get_with_timestamp(p["symbol"]) if LTPStore else None
            if result is not None:
                ltp, ts = result
                if (_time.time() - ts) <= 300 and p["entry_price"]:
                    sign = -1.0 if (p.get("direction") or "LONG").upper() == "SHORT" else 1.0
                    unreal += sign * (ltp - p["entry_price"]) * p["qty"]
                    continue
            unpriced += 1
        arrow = "▲" if unreal >= 0 else "▼"
        note = (f"\n  <i>({unpriced} leg{'s' if unpriced != 1 else ''} "
                f"without fresh LTP — excluded)</i>") if unpriced else ""
        return (f"{badge} <b>{title}</b>\n"
                f"  Open: {len(positions)}\n"
                f"  Unrealized P&L: <b>{arrow} ₹{unreal:+,.0f}</b>{note}")

    # Build once per channel, honoring that channel's mode filter.
    for token, chat_id, ch in _iter_active_channels(NOTIF_POSITION_UPDATES):
        mode = (ch.get("mode_filter", "all") or "all").lower()
        sections = []
        if mode in ("all", "live"):
            s = _section("LIVE", "🟢", live_open)
            if s: sections.append(s)
        if mode in ("all", "paper"):
            s = _section("PAPER", "📄", paper_open)
            if s: sections.append(s)

        if not sections:
            continue  # nothing this channel cares about → silent

        body = "\n\n".join(sections)
        message = (f"📊 <b>POSITION UPDATE</b>\n\n{body}\n\n"
                   f"Time: {datetime.now().strftime('%H:%M:%S')}")
        send_telegram_message(token, chat_id, message)


# ── FLEET_MONITOR_20261127 ── (TD-110) LIVE trade events + criticals → local outbox → Fleet Monitor.
# One call per notify_*; never raises, never blocks (one SQLite insert).
def _monitor_tap(name, *args, **kw):
    try:
        from app.monitor import tap as _mt
        getattr(_mt, name)(*args, **kw)
    except Exception:
        pass


# ── TG_PERSONAL_ALERTS_20261027 ── alert_data["personal"] → only your own chat(s)
def _route_key(alert_data) -> str:
    return (NOTIF_PERSONAL_ALERTS if (alert_data or {}).get("personal")
            else NOTIF_CRITICAL_ALERTS)


# ── KITE_LOGIN_NUDGE_20261027 ──
def _buttons_markup(alert_data) -> Optional[dict]:
    """alert_data["buttons"] = [{"text": .., "url": "https://.."}] -> one URL
    button per row, or None. Non-https / empty entries are dropped."""
    try:
        rows = []
        for b in (alert_data or {}).get("buttons") or []:
            text = str((b or {}).get("text") or "").strip()
            url = str((b or {}).get("url") or "").strip()
            if text and url.startswith("https://"):
                rows.append([{"text": text, "url": url}])
        return {"inline_keyboard": rows} if rows else None
    except Exception:
        return None


def notify_critical(alert_data: dict):
    """
    Critical / fatal alerts — GTT failures, DB failures, unprotected positions,
    relay down, etc. Collapsed under the channel 'criticalAlerts' toggle.

    SIGNATURE PRESERVED: existing callers pass {"severity","message"} and
    OPTIONALLY a "strategy_id". If strategy_id is present, the alert respects
    each channel's strategy filter; if absent, it is SYSTEM-WIDE (bypasses the
    strategy filter) so relay/DB emergencies reach every criticalAlerts-on
    channel regardless of filter.
    """
    severity = alert_data.get("severity", "error")
    emoji = {"error": "🚨", "warning": "⚠️", "info": "ℹ️"}.get(severity, "🚨")
    strategy_id = alert_data.get("strategy_id")  # may be None

    # ── CRITICAL_ALERT_ROUTING_20260909 BEGIN ─────────────────────────
    # (1) resolve mode: caller override → strategy config → LIVE on any
    #     read failure (an alert path must fail LOUD, never silent).
    #     No strategy_id = system-wide = always LIVE.
    _mode = str(alert_data.get("mode") or "").upper()
    if not _mode:
        if strategy_id:
            try:
                from app.config.strategy_loader import load_strategy_config
                _mode = str((load_strategy_config(strategy_id) or {})
                            .get("trade_execution_mode") or "LIVE").upper()
            except Exception as _me:
                write_audit_log(f"[TELEGRAM][CRITICAL] mode read failed for "
                                f"{strategy_id} ({_me!r}) — treating as LIVE")
                _mode = "LIVE"
        else:
            _mode = "LIVE"
    _monitor_tap("alert", "CRITICAL", alert_data, mode=_mode)   # ── FLEET_MONITOR_20261127 ── PAPER stays home
    # (2) in-app mirror — every critical alert reaches the bell, paper or
    #     live, Telegram configured or not. Skipped only when the caller
    #     just recorded its own in-app alert (paired sites: IC/TMA/TSG…).
    try:
        from app.event_bus.inapp_events import record_alert, recent_alert_within
        if not recent_alert_within(strategy_id or "", 3.0):
            record_alert("CRITICAL", str(alert_data.get("message", "")),
                         severity=severity if severity in ("error", "warning", "info") else "error",
                         strategy_id=strategy_id or "", mode=_mode.lower())
    except Exception as _ie:
        write_audit_log(f"[TELEGRAM][CRITICAL][INAPP_FAIL] {_ie!r}")
    # (3) PAPER never pages the phone.
    if _mode == "PAPER":
        _LAST_FANOUT.sent = 0                  # ── STILL_WORKING_20261224 ── this one did not reach the phone
        write_audit_log(f"[TELEGRAM][CRITICAL] {strategy_id} is PAPER — in-app "
                        f"only, Telegram suppressed")
        return
    # ── CRITICAL_ALERT_ROUTING_20260909 END ───────────────────────────

    strat_line = f"\nStrategy: {codename(strategy_id)}" if strategy_id else ""
    message = f"""
{emoji} <b>CRITICAL ALERT</b>{strat_line}

{alert_data.get('message', '')}

Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(_route_key(alert_data), message, strategy_id=strategy_id,   # ── TG_PERSONAL_ALERTS_20261027 ──
            reply_markup=_buttons_markup(alert_data))   # ── KITE_LOGIN_NUDGE_20261027 ──


# ── SLIP_REPORT_20261229 ── (TD-407) a report for ONE channel, found by its name
def _channel_named(name: str) -> Optional[str]:
    """The chat id of the switched-on channel or group with this name, in Settings or on Telegram itself. Never a private chat."""
    want = " ".join(str(name or "").split()).casefold()
    token = _bot_token()
    if not want or not token:
        return None
    rows = [ch for ch in _channels() if ch.get("enabled") and str(ch.get("chat_id") or "").strip()[:1] in ("-", "@")]
    for title_of in (lambda ch: ch.get("name"), lambda ch: lookup_chat(token, str(ch["chat_id"]).strip()).get("title")):
        for ch in rows:
            if " ".join(str(title_of(ch) or "").split()).casefold() == want:
                return str(ch["chat_id"]).strip()
    return None


def notify_channel_report(text: str, channel: str) -> bool:
    """Send `text` as it is (its first line bold) to the channel called `channel`, and put it in the bell. The channel's ticks and hours are
    for alerts and do not count here. When it cannot be sent there, the user's own chat gets it with the reason; other
    channels never do. -> did the channel get it?"""
    try:
        from app.event_bus.inapp_events import record_alert
        record_alert("CRITICAL", text, severity="info", strategy_id="", mode="live")
    except Exception as e:
        write_audit_log(f"[TELEGRAM][REPORT][INAPP_FAIL] {e!r}")
    first, _, rest = html.escape(text, quote=False).partition("\n")
    body = f"<b>{first}</b>\n{rest}"
    chat = _channel_named(channel)
    if chat and send_telegram_message(_bot_token(), chat, body):
        return True
    why = "Telegram did not take it" if chat else "no switched-on channel with that name is in Connections"
    write_audit_log(f"[TELEGRAM][REPORT] not sent to the channel {channel!r}: {why}")
    _fanout(NOTIF_PERSONAL_ALERTS, f"This report was not sent to {html.escape(channel, quote=False)}: {why}.\n\n{body}")
    return False


def notify_order_rejection(alert_data: dict):
    """
    Order-rejection alert (Zerodha REJECTED postback). Routed under the
    'criticalAlerts' channel toggle. strategy_id (resolved by the listener via
    order_id lookup) may be None -> system-wide.

    Expected keys: strategy_id (opt), symbol, status_message, order_id.
    """
    strategy_id = alert_data.get("strategy_id")
    symbol = alert_data.get("symbol", "—")
    reason = alert_data.get("status_message", "") or "Order rejected by broker"
    _monitor_tap("alert", "ORDER_REJECTED", alert_data, mode="LIVE")   # ── FLEET_MONITOR_20261127 ──
    order_id = alert_data.get("order_id", "")

    strat_line = f"\nStrategy: {codename(strategy_id)}" if strategy_id else ""
    oid_line   = f"\nOrder ID: <code>{order_id}</code>" if order_id else ""

    message = f"""
🚫 <b>ORDER REJECTED</b>{strat_line}

Symbol: <code>{symbol}</code>
Reason: {reason}{oid_line}

Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(NOTIF_CRITICAL_ALERTS, message, strategy_id=strategy_id)


def notify_system_alert(alert_data: dict):
    """
    System alert — collapsed under 'criticalAlerts' (the old separate
    systemAlerts toggle no longer exists). Always system-wide (no strategy_id).
    Retained because the relay monitor and other infra call it directly.
    """
    severity = alert_data.get("severity", "info")
    emoji = {"error": "🚨", "warning": "⚠️", "info": "ℹ️"}.get(severity, "ℹ️")
    _monitor_tap("alert", "SYSTEM_ALERT", alert_data)   # ── FLEET_MONITOR_20261127 ──

    # ── KITE_LOGIN_NUDGE_20261027 ── optional title / emoji / URL buttons
    emoji = alert_data.get("emoji") or emoji
    title = alert_data.get("title") or "SYSTEM ALERT"
    message = f"""
{emoji} <b>{title}</b>

{alert_data.get('message')}

Time: {datetime.now().strftime('%H:%M:%S')}
""".strip()

    _fanout(_route_key(alert_data), message,   # ── TG_PERSONAL_ALERTS_20261027 ──
            reply_markup=_buttons_markup(alert_data))


def notify_daily_summary(summary_data: dict = None):
    """
    TEXT daily summary (fail-open fallback for the card path). Queries LIVE
    (`trades`) and PAPER (`paper_trades`) directly and fans out to channels
    with dailySummary ON. Not strategy-tagged; not mode-filtered (it's a
    combined report).

    NOTE: the card path (telegram_summary_send.send_daily_summary_card) is the
    normal EOD path and is fanned out per-channel by the scheduler. This text
    version is only reached on card failure, and likewise fans out here.
    """
    live  = _query_today_live_summary()
    paper = _query_today_paper_summary()
    combined_pnl   = live["total_pnl"] + paper["total_pnl"]
    combined_emoji = "🟢" if combined_pnl >= 0 else "🔴"

    live_lines = []
    if live["trade_count"] > 0:
        live_lines.append(f"🟢 <b>LIVE</b> — {live['trade_count']} trades · {live['wins']}W/{live['losses']}L")
        for strat, data in live["by_strategy"].items():
            live_lines.append(f"  {codename(strat)}: ₹{data['pnl']:+,.0f} ({data['count']} trades)")
        live_lines.append(f"  <b>Subtotal: ₹{live['total_pnl']:+,.0f}</b>")
    else:
        live_lines.append("🟢 <b>LIVE</b> — No trades today")

    paper_lines = []
    if paper["trade_count"] > 0:
        paper_lines.append(f"📄 <b>PAPER</b> — {paper['trade_count']} trades · {paper['wins']}W/{paper['losses']}L")
        for strat, data in paper["by_strategy"].items():
            paper_lines.append(f"  {codename(strat)}: ₹{data['pnl']:+,.0f} ({data['count']} trades)")
        paper_lines.append(f"  <b>Subtotal: ₹{paper['total_pnl']:+,.0f}</b>")
    else:
        paper_lines.append("📄 <b>PAPER</b> — No trades today")

    message = f"""
📊 <b>DAILY SUMMARY</b>

{chr(10).join(live_lines)}

{chr(10).join(paper_lines)}

──────────────────
Combined P&L: {combined_emoji} <b>₹{combined_pnl:+,.0f}</b>
Date: {datetime.now().strftime('%d %b %Y')}
""".strip()

    _fanout(NOTIF_DAILY_SUMMARY, message)


# ==========================================================
# DEBUG - MANUAL DAILY SUMMARY
# ==========================================================

@router.get("/debug/run-daily-summary")
async def debug_run_daily_summary(request: Request):
    scheduler = request.app.state.telegram_scheduler
    scheduler.run_daily_summary_now()
    return {"success": True, "message": "Manual daily summary triggered."}


# ── EXPIRY_CARD_20260929 ── manual trigger for the week + month expiry card
@router.get("/debug/run-expiry-summary")
async def debug_run_expiry_summary(request: Request):
    scheduler = request.app.state.telegram_scheduler
    scheduler.run_expiry_summary_now()
    return {"success": True, "message": "Manual expiry summary triggered."}