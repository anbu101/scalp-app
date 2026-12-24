# backend/app/api/local_access_routes.py — ── LOCAL_API_GUARD_20261224 ── (DEF-252)
#
# Connections → "Allow control from other devices on my Wi-Fi" (the rule itself: app/utils/local_api_guard.py).
#   GET  /api/local-access/status   {"allow_wifi", "can_change", "caller", "applies"}
#   POST /api/local-access/wifi     {"allow": bool}   only from the computer that runs the app
# "applies" is False on a VPS: its firewall lets only Tailscale in, so there is no Wi-Fi to allow.
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.event_bus.audit_logger import write_audit_log
from app.utils import local_api_guard as guard

router = APIRouter()

MSG_HERE_ONLY = "This can be changed only on the computer that runs Scalp."


@router.get("/api/local-access/status")
def local_access_status(request: Request):
    who = guard.caller(request.scope)
    return {"allow_wifi": guard.wifi_allowed(), "can_change": who == guard.HERE, "caller": who,
            "applies": os.getenv("SCALP_SUPERVISED", "").strip().lower() != "systemd"}


@router.post("/api/local-access/wifi")
async def local_access_wifi(request: Request):
    if guard.caller(request.scope) != guard.HERE:
        return JSONResponse({"ok": False, "code": "control_refused", "reason": "here_only",
                             "detail": MSG_HERE_ONLY, "error": MSG_HERE_ONLY}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("allow"), bool):
        return JSONResponse({"ok": False, "error": 'send {"allow": true|false}'}, status_code=400)
    guard.set_wifi_allowed(body["allow"])
    write_audit_log(f"[API_GUARD] control from other devices on the Wi-Fi turned {'ON' if body['allow'] else 'OFF'} by the user")
    return {"ok": True, "allow_wifi": guard.wifi_allowed()}
