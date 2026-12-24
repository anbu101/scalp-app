# backend/app/api/backup_routes.py — ── BACKUPS_20261224 ── (TD-344) /api/backup/*
#
# Connections → Backup: when the last good backup of this computer was made, "Back up now", and the second folder.
# Every licensed user, on their own computer (the backup holds their own trades). A VPS makes its own backups:
# status says so and the page shows nothing. The rules are in app/services/data_backup.py.
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.services import data_backup as B

router = APIRouter(prefix="/api/backup", tags=["backup"])


def _desktop() -> None:
    if B.on_vps():
        raise HTTPException(404, "This server makes its own backups")


@router.get("/status")
def status():
    return B.snapshot()


@router.post("/run")
def run_now():
    _desktop()
    try:
        B.start()
    except B.NotNow as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@router.get("/places")
def places():
    """Cloud folders on this computer; asked for only when the user opens the choice."""
    _desktop()
    return {"places": B.places()}


@router.post("/settings")
def settings(body: dict):
    """{"second_dir": "<folder>"}; "" switches the second copy off."""
    _desktop()
    if not isinstance(body.get("second_dir"), str):
        raise HTTPException(400, "second_dir is missing")
    try:
        B.set_second_dir(body["second_dir"])
    except B.BackupError as e:
        raise HTTPException(400, str(e))
    return B.snapshot()
