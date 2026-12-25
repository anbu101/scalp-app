"""
APP SETTINGS + IN-APP EVENTS API
Path: app/api/app_settings_api.py

Two concerns, one self-contained module:

  1. App Settings — JSON-backed config for in-app notification prefs:
       notify_toast : bool                      (global toast on/off)
       notify_audio : bool                      (MASTER sound on/off)
       audio_rules  : { strategy: {PAPER, LIVE} } (per-strategy / per-mode sound)
     Stored in its OWN file (~/.scalp-app/app_settings.json) — does NOT touch
     telegram_config.json or any existing global config.

  2. In-app event feed — GET /api/app/events?after=<id> returns recent trade
     events from the in-memory ring buffer (app/event_bus/inapp_events.py).

WIRING (same pattern as the telegram router):

    from app.api.app_settings_api import router as app_settings_router
    app.include_router(app_settings_router)
    Test with the app running:
    
    curl -X 'POST' \
  'http://127.0.0.1:47321/api/app/debug/fire-test-alerts' \
  -H 'accept: application/json' \
  -d ''

"""

import json
from pathlib import Path
from typing import Dict, Optional
from fastapi import APIRouter
from pydantic import BaseModel

from app.event_bus import alert_words   # ── UI_SAY_IT_20261225 ── (TD-356)
from app.event_bus.inapp_events import get_events_after, record_alert   # ── MTM_GUARD_UNREAL_20260821 ── was called by /debug/fire-test-alerts but never imported

router = APIRouter(prefix="/api/app", tags=["app_settings"])

# ═══════════════════════════════════════════════════════════
#  STORAGE  (own file — nothing existing touched)
# ═══════════════════════════════════════════════════════════

SETTINGS_FILE = Path.home() / ".scalp-app" / "app_settings.json"

# Known strategies for the audio matrix. New strategies not listed here still
# default to ON (fail-open) via the resolver below.
STRATEGIES = ["SCALP_V1", "BB_V1", "BB_V2", "HA_V1", "SCALP_V3", "SCALP_V5"]

def _default_audio_rules() -> dict:
    return {sid: {"PAPER": True, "LIVE": True} for sid in STRATEGIES}


# ── THEME_PHASE1_20260831 ── UI colour theme. Validated against THEMES; anything else
# (typo, future removed theme, older file) falls back to "dark" so the app
# can never boot into an undefined palette.
THEMES = ("dark", "light", "terminal", "kolam", "arcade", "thalapathy")   # ── THEME_KOLAM_20260906 ── ── THEME_ARCADE_20260906 ── ── THEME_THALAPATHY_20260906 ──
THEME_DEFAULT = "dark"

# ── DASH_MODERN_20260925 ── Dashboard layout: "modern" (fleet MTM chart + blotter)
# or "legacy" (the previous rail + Today's Performance page). Anything else
# (typo, older file) falls back to modern.
DASHBOARD_LAYOUTS = ("modern", "classic", "legacy")   # ── DASH_CALM_20261117 ── "modern" now renders the
# redesigned Dashboard (hero + strategy cards); "classic" keeps the previous Modern
# page (book summary + Fleet MTM chart + Traded-today table) one click away.
DASHBOARD_LAYOUT_DEFAULT = "modern"


# ── PAGE_VISIBILITY_20261117 ── optional pages, OFF by default for every user
# (admin included). Only an explicit true turns a page on; unknown keys dropped.
OPTIONAL_PAGES = ("backtest", "crypto_lab", "fleet")   # ── STRAT_PRUNE_20261216 ── tv_alerts gone with the TV Alerts page
# ── FLEET_IN_APP_20261216 ── "fleet": App Settings → Pages → Show Fleet (admin licences; TD-260)


def _norm_pages(v) -> dict:
    v = v if isinstance(v, dict) else {}
    return {k: v.get(k) is True for k in OPTIONAL_PAGES}


def _norm_layout(v) -> str:
    return v if isinstance(v, str) and v in DASHBOARD_LAYOUTS else DASHBOARD_LAYOUT_DEFAULT


def _norm_theme(v) -> str:
    return v if isinstance(v, str) and v in THEMES else THEME_DEFAULT


_DEFAULTS = {
    "notify_toast": True,
    "notify_audio": True,                  # master sound switch
    "audio_rules":  _default_audio_rules(),  # per-strategy / per-mode
    "show_account_balance": True,          # show Zerodha balance in header
    "theme": THEME_DEFAULT,                # ── THEME_PHASE1_20260831 ──
    "dashboard_layout": DASHBOARD_LAYOUT_DEFAULT,   # ── DASH_MODERN_20260925 ──
    "pages": _norm_pages({}),              # ── PAGE_VISIBILITY_20261117 ── all off
}


def _merge_defaults(data: dict) -> dict:
    """Merge stored data over defaults so missing keys are filled in, and the
    audio_rules map always has an entry per known strategy/mode."""
    out = {
        "notify_toast": data.get("notify_toast", True) is not False,
        "notify_audio": data.get("notify_audio", True) is not False,
        "show_account_balance": data.get("show_account_balance", True) is not False,
        "theme": _norm_theme(data.get("theme")),   # ── THEME_PHASE1_20260831 ──
        "dashboard_layout": _norm_layout(data.get("dashboard_layout")),   # ── DASH_MODERN_20260925 ──
        "pages": _norm_pages(data.get("pages")),   # ── PAGE_VISIBILITY_20261117 ──
    }
    rules_in = data.get("audio_rules", {}) or {}
    rules_out = _default_audio_rules()
    for sid, modes in rules_in.items():
        if not isinstance(modes, dict):
            continue
        if sid not in rules_out:
            rules_out[sid] = {"PAPER": True, "LIVE": True}
        for mode in ("PAPER", "LIVE"):
            if mode in modes:
                rules_out[sid][mode] = modes[mode] is not False
    out["audio_rules"] = rules_out
    return out


def _load() -> dict:
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r") as f:
                data = json.load(f)
            return _merge_defaults(data or {})
        except Exception as e:
            print(f"[APP_SETTINGS] Failed to load: {e}")
    return _merge_defaults({})


def _save(data: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(SETTINGS_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"[APP_SETTINGS] Failed to save: {e}")


# ═══════════════════════════════════════════════════════════
#  MODELS
# ═══════════════════════════════════════════════════════════

class ModeRule(BaseModel):
    PAPER: bool = True
    LIVE: bool = True


class AppSettings(BaseModel):
    notify_toast: bool = True
    notify_audio: bool = True
    show_account_balance: bool = True
    theme: str = THEME_DEFAULT   # ── THEME_PHASE1_20260831 ──
    dashboard_layout: str = DASHBOARD_LAYOUT_DEFAULT   # ── DASH_MODERN_20260925 ──
    # ── PAGE_VISIBILITY_20261117 ── None = the client did not send it (an older
    # frontend): keep the stored value instead of switching the pages off.
    pages: Optional[Dict[str, bool]] = None
    # audio_rules is a free-form { strategy: {PAPER, LIVE} } map
    audio_rules: Dict[str, ModeRule] = {}


# ═══════════════════════════════════════════════════════════
#  SETTINGS ENDPOINTS
# ═══════════════════════════════════════════════════════════

@router.get("/settings")
async def get_app_settings():
    return _load()


@router.post("/settings")
async def save_app_settings(settings: AppSettings):
    # Normalise audio_rules to plain dicts and merge over defaults so the saved
    # file is always complete and well-formed.
    raw = {
        "notify_toast": settings.notify_toast,
        "notify_audio": settings.notify_audio,
        "show_account_balance": settings.show_account_balance,
        "theme": settings.theme,   # ── THEME_PHASE1_20260831 ── normalised in _merge_defaults
        "dashboard_layout": settings.dashboard_layout,   # ── DASH_MODERN_20260925 ── normalised in _merge_defaults
        "audio_rules": {sid: rule.dict() for sid, rule in settings.audio_rules.items()},
        "pages": settings.pages if settings.pages is not None else _load().get("pages"),   # ── PAGE_VISIBILITY_20261117 ──
    }
    merged = _merge_defaults(raw)
    _save(merged)
    return {"success": True, **merged}


# ═══════════════════════════════════════════════════════════
#  IN-APP EVENT FEED
# ═══════════════════════════════════════════════════════════

@router.get("/events")
async def get_events(after: int = -1):
    """
    Returns events newer than `after`. The client passes the last latest_id it
    saw.

    First call MUST send after=-1 (or omit it) — that returns no new events,
    just the current cursor and today's alerts in `earlier`, so old events
    aren't replayed on page load.
    A cursor of 0 is now a REAL cursor (buffer-empty start), not a "first
    poll" sentinel — see inapp_events.get_events_after for the full rationale.
    """
    # ── UI_SAY_IT_20261225 ── (TD-356) the words are made here, by the licence of this app
    return alert_words.answer(get_events_after(after), admin=alert_words.is_admin())

# ═══════════════════════════════════════════════════════════
#  Test Alerts
# ═══════════════════════════════════════════════════════════

@router.post("/debug/fire-test-alerts")
async def fire_test_alerts():
    record_alert(
        "DEAD_ENTRY",
        "TEST: NIFTY24000PE sell rejected — no position opened.",
        severity="error", strategy_id="SCALP_V1",
        symbol="NIFTY24000PE", mode="live",
    )
    record_alert(
        "ENTRY_TIMEOUT",
        "TEST: NIFTY24000CE not filled within 50s — cancelled.",
        severity="warning", strategy_id="SCALP_V1",
        symbol="NIFTY24000CE", mode="live",
    )
    record_alert(
        "RECONCILE_NEEDED",
        "TEST: BANKNIFTY52000PE entry will be corrected on reconcile.",
        severity="info", strategy_id="BB_V1",
        symbol="BANKNIFTY52000PE", mode="live",
    )
    return {"success": True, "message": "Fired 3 test alerts (error/warning/info)."}