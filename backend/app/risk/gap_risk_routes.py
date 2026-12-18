# backend/app/risk/gap_risk_routes.py — ── GAP_RISK_20261218 ── (TD-289) /api/gap-risk/*
#
# Analytics → Gap risk. Admin only and fail-closed twice: api_server.py mounts the router behind the admin gate,
# and every route checks the licence itself (403 unless it is an admin licence). Reads only, except the admin's
# own settings (~/.scalp-app/risk/gap_risk.json) and a "send now".
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.risk import gap_risk as GR

router = APIRouter(prefix="/api/gap-risk", tags=["gap-risk"])


def _admin() -> None:
    try:
        ok = GR.is_admin()
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(403, "admin only")


@router.get("/now")
def now(book: str = "LIVE"):
    """What a gap does to the legs open right now (LIVE, or PAPER to look at the paper book)."""
    _admin()
    return {"ok": True, "result": GR.collect(book), "settings": GR.load_settings(), "last": GR.last_sent(),
            "job_time": "%02d:%02d" % GR.JOB_TIME}


@router.post("/settings")
def settings(body: dict):
    _admin()
    return {"ok": True, "settings": GR.save_settings(body if isinstance(body, dict) else {})}


@router.post("/send")
def send():
    """Send tonight's line now (LIVE book), also when today's has gone."""
    _admin()
    r = GR.send(force=True)
    return {"ok": True, "sent": r.get("sent"), "why": r.get("why"), "text": r.get("text")}
