# backend/app/api/vps_update_routes.py
# ── VPS_UPDATER_20261208 ── (TD-171) "Update & Restart" for an app running on a
# Linux VPS under systemd (installed by vps/install-scalp-vps.sh, which sets
# SCALP_SUPERVISED=systemd).
#
# The backend never installs anything itself. It asks for an update by writing
# ~/.scalp-app/vps/update-request.json; systemd (scalp-updater.path) starts
# scalp-updater.service, which runs vps/scalp_vps_update.py: download, check the
# signature, install beside the running version, switch, restart, health-check,
# and roll back if the new version does not come up. Progress lands in
# ~/.scalp-app/vps/update-status.json, which GET /api/vps/update returns.
#
#   GET  /api/vps/update           {supervised, current_version, latest_version,
#                                   update_available, status, requested}
#   POST /api/vps/update/install   {"confirm": "UPDATE", "version"?: "12.0.51"}
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.event_bus.audit_logger import write_audit_log

router = APIRouter()

# ── UPDATE_PIN_20261208 ── (TD-173) the offered version is the licence server's answer for
# Min App Ver (GET /update/linux/x86_64/<current>), no longer GitHub's "latest": publishing a
# release changes nothing here until Min App Ver names it. 204 / an old server = no update.
UPDATE_PATH = "/update/linux/x86_64/{current}"
CONFIRM_WORD = "UPDATE"
LATEST_TTL_S = 15 * 60
RUNNING_STATES = {"starting", "downloading", "verifying", "installing", "switching", "restarting"}
STALE_RUNNING_S = 60 * 60          # a "running" status older than this is a dead run

_lock = threading.Lock()
_latest = {"at": 0.0, "version": None, "error": None}

# Seams the test replaces.
_fetch_manifest = None             # callable() -> dict


def supervised() -> bool:
    return os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd"


def vps_dir() -> Path:
    return Path.home() / ".scalp-app" / "vps"


def _vtuple(v: Optional[str]):
    v = (v or "").strip().lstrip("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", v):
        return None
    return tuple(int(x) for x in v.split("."))


def current_version() -> Optional[str]:
    try:
        from app.license import version_check
        return version_check._read_current_version()
    except Exception:
        return None


def _default_fetch_manifest() -> dict:
    """{"version": ...} offered by the licence server, or {} for no update."""
    from app.license.license_client import license_request
    cur = current_version()
    if _vtuple(cur) is None:
        return {}
    r = license_request("GET", UPDATE_PATH.format(current=cur), timeout=10)
    if r.status_code in (204, 404):          # no update / a licence server from before the pin
        return {}
    if r.status_code >= 400:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) the licence server's own reason
        try:
            why = str((r.json() or {}).get("error") or "")
        except Exception:
            why = ""
        raise RuntimeError(why or f"licence server answered HTTP {r.status_code}")
    return r.json()


def latest_version(force: bool = False, strict: bool = False) -> Optional[str]:
    """The version Min App Ver offers. Cached 15 min; a failed read keeps the last good one (the banner).
    ── MIN_VER_GUARD_20261219 ── (DEF-224) strict = asked to INSTALL: always read afresh, and a failed read raises,
    never handing back an earlier answer (19 Dec: Min App Ver "12.100" could not be read, and an update installed the
    12.0.97 seen hours before)."""
    now = time.time()
    if not force and not strict and now - _latest["at"] < LATEST_TTL_S:
        return _latest["version"]
    fetch = _fetch_manifest or _default_fetch_manifest
    try:
        v = str(fetch().get("version") or "").lstrip("v") or None
        _latest.update(at=now, version=v if _vtuple(v) else None, error=None)
    except Exception as e:
        _latest.update(at=now, error=str(e)[:200])     # keep the last good version
        if strict:
            raise RuntimeError(f"the licence server could not say which version to install ({str(e)[:200]})") from e
    return _latest["version"]


def read_status() -> dict:
    try:
        st = json.loads((vps_dir() / "update-status.json").read_text())
    except Exception:
        return {}
    if st.get("state") in RUNNING_STATES:
        try:
            age = time.time() - (vps_dir() / "update-status.json").stat().st_mtime
        except OSError:
            age = 0
        if age > STALE_RUNNING_S:
            st = dict(st, state="failed", message="The last update stopped without finishing.")
    return st


def snapshot() -> dict:
    if not supervised():
        return {"supervised": False}
    cur, lat = current_version(), latest_version()
    ct, lt = _vtuple(cur), _vtuple(lat)
    return {
        "supervised": True,
        "current_version": cur,
        "latest_version": lat,
        "update_available": bool(ct and lt and lt > ct),
        "status": read_status(),
        "requested": (vps_dir() / "update-request.json").exists(),
    }


def request_install(payload: Optional[dict]):
    """Pure handler: returns (http_status, body)."""
    if not supervised():
        return 404, {"success": False, "error": "not a VPS install (no systemd supervisor)"}
    if not isinstance(payload, dict) or payload.get("confirm") != CONFIRM_WORD:
        return 400, {"success": False, "error": f'send {{"confirm": "{CONFIRM_WORD}"}} to update'}
    version = payload.get("version")
    if version is not None and _vtuple(str(version)) is None:
        return 400, {"success": False, "error": f"not a version: {version!r}"}
    # ── UPDATE_PIN_20261208 ── no version named: the offered (Min App Ver) one, never "latest"
    if version is None:
        try:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) read afresh; never install an earlier answer
            version = latest_version(strict=True)
        except Exception as e:
            return 503, {"success": False, "error": str(e)[:300]}
        if version is None:
            return 409, {"success": False, "error": "no update is offered (Min App Ver)"}
    with _lock:
        req = vps_dir() / "update-request.json"
        if req.exists() or read_status().get("state") in RUNNING_STATES:
            return 409, {"success": False, "error": "an update is already in progress"}
        body = {"version": str(version).lstrip("v") if version else None,
                "requested_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "from_version": current_version()}
        vps_dir().mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".update-request.", dir=str(vps_dir()))
        with os.fdopen(fd, "w") as f:
            json.dump(body, f)
        os.replace(tmp, req)
    write_audit_log(f"[SYSTEM][VPS_UPDATE] update to {body['version'] or 'latest'} requested "
                    f"from the UI (running {body['from_version']})")
    return 202, {"success": True, "requested": True, **body}


@router.get("/api/vps/update")
def vps_update_status():
    return snapshot()


@router.post("/api/vps/update/install")
async def vps_update_install(request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = None
    status, body = request_install(payload)
    return JSONResponse(body, status_code=status)
