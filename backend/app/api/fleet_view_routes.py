# backend/app/api/fleet_view_routes.py — ── FLEET_IN_APP_20261216 ── (TD-260)
#
# The Fleet page inside the app (frontend/src/pages/Fleet.jsx), admin licences only:
#   GET  /api/fleet-view/status    {"signed_in", "username", "role", "portal"}
#   POST /api/fleet-view/login     {"username", "password", "code"} → the portal's own sign-in (app/monitor/fleet_view.py)
#   GET  /api/fleet-view/data      the Fleet dashboard, or {"signed_in": false} when the page must ask again
#   POST /api/fleet-view/logout    ends the portal session and forgets the token
#   GET  /api/fleet-view/view/{machine|alerts|trades|timeline}?…   ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the
#        website's Machine (key=), Alerts, Trades (device may repeat; csv=1 → the website's CSV) and Timeline
#   POST /api/fleet-view/ack      {"id", "note"} → the website's Acknowledge, under the portal account
# api_server mounts this router behind _require_admin_ui; each route checks again (the licence decides, never the
# address the app is reached on). Sync routes: the portal call runs in the threadpool, not on the event loop.
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.monitor import fleet_view

router = APIRouter()


def _refused():
    return JSONResponse({"ok": False, "error": "admin license required"}, status_code=403)


@router.get("/api/fleet-view/status")
def fleet_view_status():
    if not fleet_view.is_admin():
        return _refused()
    return fleet_view.status()


@router.post("/api/fleet-view/login")
async def fleet_view_login(request: Request):
    if not fleet_view.is_admin():
        return _refused()
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": 'send {"username", "password", "code"}'}, status_code=400)
    from starlette.concurrency import run_in_threadpool
    out = await run_in_threadpool(fleet_view.login, str(body.get("username") or ""), str(body.get("password") or ""),
                                  str(body.get("code") or ""))
    if out.get("ok"):
        return out
    return JSONResponse(out, status_code=502 if out.get("error") == fleet_view.UNREACHABLE else 401)


@router.get("/api/fleet-view/data")
def fleet_view_data():
    if not fleet_view.is_admin():
        return _refused()
    return fleet_view.fleet()


@router.post("/api/fleet-view/logout")
def fleet_view_logout():
    if not fleet_view.is_admin():
        return _refused()
    return fleet_view.logout()


# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) ─────────────────────────────────────────────────────────────────────
@router.get("/api/fleet-view/view/{name}")
def fleet_view_page(name: str, request: Request):
    if not fleet_view.is_admin():
        return _refused()
    params: dict = {}
    for k, v in request.query_params.multi_items():
        params.setdefault(k, []).append(v)
    return fleet_view.view(name, {k: (v if len(v) > 1 or k == "device" else v[0]) for k, v in params.items()})


@router.post("/api/fleet-view/ack")
async def fleet_view_ack(request: Request):
    if not fleet_view.is_admin():
        return _refused()
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not body.get("id"):
        return JSONResponse({"ok": False, "error": 'send {"id", "note"}'}, status_code=400)
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(fleet_view.ack, body.get("id"), str(body.get("note") or ""))
