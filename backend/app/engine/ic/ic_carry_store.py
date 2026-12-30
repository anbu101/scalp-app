# backend/app/engine/ic/ic_carry_store.py
#
# IC (shared) — ONE_NIGHT_MAX carry persistence (DA1, locked 2026-07-26)
# ============================================================================
# The overnight-carried group MUST survive an app restart: the desktop app is
# closed / the Mac sleeps overnight with near-certainty, while the positions
# and their GTTs remain live at the broker. Without this file, the restored
# process has no memory of the carry and the mandatory 09:16 close never
# fires — the single worst silent-loss mode of the IC_V2 amendment.
#
# Same atomic tempfile + fsync + os.replace pattern as the D7 day latch.
# Payload is versioned; an unknown version is treated as unreadable
# (CRITICAL alert path in the caller, never a silent drop).
#
# Lifecycle:
#   save_carry()  — at carry commit (session end, non-expiry entry day).
#   load_carry()  — at boot (ic_runtime) and defensively by the engine.
#   clear_carry() — ONLY after the morning square-off fully closed and
#                   reconciled every carried leg.
# ============================================================================

import json
import os
import tempfile
from pathlib import Path
from typing import Optional

from app.event_bus.audit_logger import write_audit_log

STATE_DIR    = Path.home() / ".scalp-app" / "state"

# ── IC_SPLIT (2026-08-04) ── every function takes strategy_id ("IC_V1" |
# "IC_V2"): paths are per-strategy so two IC instances can never read each
# other's snapshots. Tests patch STATE_DIR only; paths derive from it.


def _carry_path(strategy_id: str) -> Path:
    return STATE_DIR / f"{strategy_id}_carry.json"


# ── IC_RESTART ── mid-session snapshot (2026-07-31): survives a restart
# DURING market hours. Written on every group mutation, cleared when the
# group finalizes or the overnight carry commit supersedes it.
def _session_path(strategy_id: str) -> Path:
    return STATE_DIR / f"{strategy_id}_session.json"


# ── IC_LATE_ALERT_20261230 ── (DEF-417) the last day whose entry time was dealt with (tried, skipped, or said to be missed). The engine
# kept that in memory only, so every start of the app later in the day called the day missed. Read for the bell alone:
# no entry and no exit depends on it, and a file that cannot be read only means that the bell may say it once more.
def _day_path(strategy_id: str) -> Path:
    return STATE_DIR / f"{strategy_id}_entry_day.txt"


def mark_entry_day(strategy_id: str, day: str) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        _day_path(strategy_id).write_text(day, encoding="utf-8")
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][ENGINE] entry day not written: {e!r}")


def entry_day_marked(strategy_id: str, day: str) -> bool:
    try:
        return _day_path(strategy_id).read_text(encoding="utf-8").strip() == day
    except Exception:
        return False


CARRY_VERSION   = 1
SESSION_VERSION = 1


def save_carry(strategy_id: str, payload: dict) -> bool:
    """Atomic write. Returns True on success. The caller alerts on False —
    a failed carry save on a live overnight book is CRITICAL."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        payload = dict(payload)
        payload["version"] = CARRY_VERSION
        blob = json.dumps(payload, indent=1)
        fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR), prefix=f".{strategy_id.lower()}_carry_")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _carry_path(strategy_id))
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            raise
        write_audit_log(f"[IC][{strategy_id}][CARRY] snapshot saved "
                        f"legs={len(payload.get('legs') or [])} "
                        f"entry_date={payload.get('entry_date')}")
        return True
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][CARRY][SAVE_FAIL] {e!r}")
        return False


def load_carry(strategy_id: str) -> Optional[dict]:
    """Returns the carry payload or None (absent OR unreadable — the caller
    distinguishes via carry_exists() and alerts on unreadable)."""
    try:
        cp = _carry_path(strategy_id)
        if not cp.exists():
            return None
        d = json.loads(cp.read_text())
        if int(d.get("version") or 0) != CARRY_VERSION:
            write_audit_log(f"[IC][{strategy_id}][CARRY][VERSION_MISMATCH] "
                            f"{d.get('version')} != {CARRY_VERSION}")
            return None
        return d
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][CARRY][READ_FAIL] {e!r}")
        return None


def carry_exists(strategy_id: str) -> bool:
    try:
        return _carry_path(strategy_id).exists()
    except Exception:
        return False


def clear_carry(strategy_id: str):
    """Delete the snapshot. Called ONLY after full morning reconcile."""
    try:
        cp = _carry_path(strategy_id)
        if cp.exists():
            cp.unlink()
            write_audit_log(f"[IC][{strategy_id}][CARRY] snapshot cleared")
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][CARRY][CLEAR_FAIL] {e!r}")


def archive_stale_carry(strategy_id: str) -> Optional[Path]:
    """── IC_STALE_CARRY_ONCE_20261128 ── (TD-134) a carry snapshot too old to restore (the engine refused it and alerted once) is kept
    for reference as <sid>_carry.stale-<YYYYMMDD-HHMMSS>.json, so the next boot does not raise the same alarm.
    Returns the new path, or None if the rename failed (then the file stays and the alarm repeats — the safe side)."""
    try:
        from datetime import datetime
        cp = _carry_path(strategy_id)
        if not cp.exists():
            return None
        dst = STATE_DIR / f"{strategy_id}_carry.stale-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        os.replace(cp, dst)
        write_audit_log(f"[IC][{strategy_id}][CARRY][STALE_ARCHIVED] refused snapshot kept as {dst.name}")
        return dst
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][CARRY][STALE_ARCHIVE_FAIL] {e!r}")
        return None


# ── IC_RESTART ── session snapshot API (mirrors the carry API; quieter
# logging — this file is written on every mutation).

def save_session(strategy_id: str, payload: dict) -> bool:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        payload = dict(payload)
        payload["version"] = SESSION_VERSION
        blob = json.dumps(payload)
        fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR), prefix=f".{strategy_id.lower()}_sess_")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _session_path(strategy_id))
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            raise
        return True
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][SESSION][SAVE_FAIL] {e!r}")
        return False


def load_session(strategy_id: str):
    try:
        sp = _session_path(strategy_id)
        if not sp.exists():
            return None
        d = json.loads(sp.read_text())
        if int(d.get("version") or 0) != SESSION_VERSION:
            write_audit_log(f"[IC][{strategy_id}][SESSION][VERSION_MISMATCH] "
                            f"{d.get('version')} != {SESSION_VERSION}")
            return None
        return d
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][SESSION][READ_FAIL] {e!r}")
        return None


def session_exists(strategy_id: str) -> bool:
    try:
        return _session_path(strategy_id).exists()
    except Exception:
        return False


def clear_session(strategy_id: str):
    try:
        sp = _session_path(strategy_id)
        if sp.exists():
            sp.unlink()
            write_audit_log(f"[IC][{strategy_id}][SESSION] snapshot cleared")
    except Exception as e:
        write_audit_log(f"[IC][{strategy_id}][SESSION][CLEAR_FAIL] {e!r}")
