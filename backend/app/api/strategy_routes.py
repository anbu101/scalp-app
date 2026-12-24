# backend/app/api/strategy_routes.py
# ── LOCAL_API_GUARD_20261224 ── (DEF-254) The first settings route, retired. It saved whatever it was sent: no lots
# limit, no LIVE check, and it showed a limited licence every setting. Nothing in the app calls it; settings are read
# and saved through /api/config and /api/save_config (app/routes/config_routes.py).
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/strategies", tags=["Strategy"])

RETIRED = "This address is retired and changes nothing. Change a strategy on the app's Settings page."


@router.api_route("/{strategy_id}/config", methods=["GET", "POST"], include_in_schema=False)
def retired(strategy_id: str):
    return JSONResponse({"detail": RETIRED}, status_code=410)
