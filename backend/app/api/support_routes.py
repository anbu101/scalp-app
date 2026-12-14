# backend/app/api/support_routes.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
#
# The app's own view of the support door (app/monitor/support.py):
#   GET  /api/support/status            {"enabled", "notices": [...]}      the Connections switch + the banner
#   POST /api/support/enabled           {"enabled": bool}                   the user's switch (audited)
#   POST /api/support/notices/dismiss   clears the "changed by support" notices
# Local UI only (same origin as every other /api route); nothing here reaches the droplet.
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.monitor import support

router = APIRouter()


@router.get("/api/support/status")
def support_status():
    return {"enabled": support.enabled(), "notices": support.notices()}


@router.post("/api/support/enabled")
async def support_enabled(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
        return JSONResponse({"ok": False, "error": 'send {"enabled": true|false}'}, status_code=400)
    on = support.set_enabled(body["enabled"], by="user")
    return {"ok": True, "enabled": on}


@router.post("/api/support/notices/dismiss")
def support_dismiss():
    support.dismiss_notices()
    return {"ok": True, "notices": []}
