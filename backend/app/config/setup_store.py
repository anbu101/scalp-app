# backend/app/config/setup_store.py — ── SETUP_SCREEN_20261215 ── (TD-232)
#
# The first-run Setup screen's own small state, and the Kite account name seen at the last login.
#   ~/.scalp-app/setup_state.json      {"completed_at", "auto", "kite_app_ack", "telegram_skipped"}
#   ~/.scalp-app/zerodha/profile.json  {"user_id", "user_name", "at"}   (written by the Kite login)
# Deliberately imports nothing heavy (no FastAPI, no kiteconnect), so the login callback can use it.
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app.utils.app_paths import APP_HOME

STATE_FILE = APP_HOME / "setup_state.json"
PROFILE_FILE = APP_HOME / "zerodha" / "profile.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(p: Path):
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, dict) else None
    except Exception:
        return None


def _write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def state_exists() -> bool:
    return STATE_FILE.exists()


def load_state() -> dict:
    return _read(STATE_FILE) or {}


def update_state(**changes) -> dict:
    st = load_state()
    st.update(changes)
    _write(STATE_FILE, st)
    return st


def mark_completed(auto: bool = False) -> dict:
    return update_state(completed_at=_now(), auto=bool(auto))


def save_profile(user_id, user_name) -> None:
    """Never raises: the login must not fail because this small file could not be written."""
    try:
        _write(PROFILE_FILE, {"user_id": str(user_id or ""), "user_name": str(user_name or ""), "at": _now()})
    except Exception as e:
        print(f"[SETUP] could not save the Kite profile: {e}")


def load_profile() -> dict:
    return _read(PROFILE_FILE) or {}
