# backend/app/parity/parity_routes.py — ── PARITY_V1_20261030 ── /api/parity/*
# (admin gate in api_server.py).
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.parity import parity_core as PC
from app.parity import vps_parity as VP                    # ── VPS_PARITY_20261229 ──

router = APIRouter(prefix="/api/parity", tags=["parity"])


@router.get("/days")
def days(limit: int = 20, machine: str = ""):
    from app.recorder import rec_db as RD
    if machine:                                            # ── VPS_PARITY_20261229 ── another computer's sessions, from the copy held here
        return {"ok": True, "strategies": [{"id": k, "name": v} for k, v in PC.SUPPORTED.items()],
                "days": VP.days(machine, max(1, min(int(limit), 120)))}
    out = {"ok": True, "strategies": [{"id": k, "name": v} for k, v in PC.SUPPORTED.items()], "days": []}
    if not RD.db_path().exists():
        return out
    c = RD.connect()
    try:
        out["days"] = [{"day": r[0], "quality": r[1], "configs": r[2]} for r in c.execute(
            "SELECT d.day, d.quality, (SELECT COUNT(*) FROM session_config s WHERE s.day=d.day) "
            "FROM day_status d ORDER BY d.day DESC LIMIT ?", (max(1, min(int(limit), 120)),))]
    finally:
        c.close()
    return out


class RunReq(BaseModel):
    day: str
    strategy_id: str
    book: Optional[str] = "PAPER"
    machine: Optional[str] = None                          # ── VPS_PARITY_20261229 ── None = this computer


@router.post("/run")
def run(req: RunReq):
    try:
        d = date.fromisoformat(req.day)
    except ValueError:
        raise HTTPException(400, "day must be YYYY-MM-DD")
    book = (req.book or "PAPER").upper()
    if book not in ("PAPER", "LIVE"):
        raise HTTPException(400, "book must be PAPER or LIVE")
    if req.machine:                                        # ── VPS_PARITY_20261229 ──
        return VP.run_one(req.machine, req.strategy_id, d, book)
    res = PC.run_day(req.strategy_id, d, book)
    try:                                                   # ── PARITY_DAILY_20261030 ── kept for history
        if res.get("ok") or req.strategy_id in PC.SUPPORTED:
            res.setdefault("strategy_id", req.strategy_id)
            res.setdefault("day", d.isoformat())
            res.setdefault("book", book)
            PC.store(res, "manual")
    except Exception:
        pass
    return res


@router.get("/history")
def history(days: int = 10, machine: str = ""):
    n = max(1, min(int(days), 60))                         # ── VPS_PARITY_20261229 ──
    return {"ok": True, "days": VP.history(machine, n) if machine else PC.history(n), "machines": VP.machines(),
            "strategies": [{"id": k, "name": v} for k, v in PC.SUPPORTED.items()]}


@router.get("/result")
def result(day: str, strategy_id: str, book: str = "PAPER", machine: str = ""):
    r = VP.load(machine, day, strategy_id, book.upper()) if machine else PC.load(day, strategy_id, book.upper())
    if r is None:
        raise HTTPException(404, "no stored result")
    return r
