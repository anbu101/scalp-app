# backend/app/trust/trust_routes.py — ── TRUST_VIEW_20261217 ── (TD-279) /api/trust/*
#
# Analytics → Trust. Admin only and fail-closed twice: api_server.py mounts the router behind the admin gate,
# and every route checks the licence itself (403 unless it is an admin licence). Reads come from trust.db; the
# only writes are the admin's own notes (marks.csv, calendar.csv in ~/.scalp-app/trust/) and a run request.
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path
from typing import List

from fastapi import APIRouter, HTTPException

from app.trust import trust_job as TJ, trust_live as TL, trust_store as TS

router = APIRouter(prefix="/api/trust", tags=["trust"])

MARK_COLS = ("day", "strategy", "symbol", "which", "cls", "cause")
CAL_COLS = ("day", "strategy", "live_status", "lots", "flags", "defect_ids", "clean", "note")
_SYM = re.compile(r"^[A-Z0-9]{6,32}$")


def _admin() -> None:
    try:
        ok = TJ.is_admin()
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(403, "admin only")


def _dir() -> Path:
    return TJ._trust_dir()


def _read(path: Path, cols) -> List[dict]:
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{c: (r.get(c) or "") for c in cols} for r in csv.DictReader(f)]


def _write(path: Path, cols, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cols))
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def _text(v, n=120) -> str:
    s = re.sub(r"[\r\n\t]+", " ", str(v or "")).strip()[:n]
    return ("'" + s) if s[:1] in ("=", "+", "-", "@") else s          # never a spreadsheet formula


def _day(v) -> str:
    try:
        return date.fromisoformat(str(v)).isoformat()
    except Exception:
        raise HTTPException(400, "day must be YYYY-MM-DD")


def _sid(v) -> str:
    if v not in TL.SIDS:
        raise HTTPException(400, "strategy must be one of " + ", ".join(TL.SIDS))
    return v


@router.get("/summary")
def summary():
    """Every source's latest good run (the VPS mirror, the Mac month): its summary and notes."""
    _admin()
    return {"ok": True, "sources": TS.sources(), "running": TJ.is_running(),
            "last_failed": TS.last_run(status="failed")}


@router.get("/days")
def days(source: str):
    _admin()
    return {"ok": True, "days": TS.day_rows(str(source))}


@router.post("/run")
def run_now():
    """Pull the copy and work it out again now (in the background)."""
    _admin()
    return {"ok": True, "started": TJ.run_async(force=True)}


@router.post("/import_kit")
def import_kit(body: dict):
    """── TRUST_WIDEN_20261217 ── a machine's rescue kit (scripts/trust_export_machine.command, unpacked on this
    computer) becomes its own source. Body: folder, d_from, d_to, label. Read-only on the kit."""
    _admin()
    folder = Path(str(body.get("folder") or "").strip()).expanduser()
    d_from, d_to = _day(body.get("d_from")), _day(body.get("d_to"))
    label = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 ._-]+", " ", str(body.get("label") or ""))).strip()[:40]
    if not label or d_from > d_to:
        raise HTTPException(400, "a name and a from / to day (from ≤ to) are needed")
    if not folder.is_absolute() or not (folder / "db" / "app.db").is_file():
        raise HTTPException(400, "not a rescue kit folder: it has no db/app.db")
    source = "kit-" + re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return {"ok": True, "source": source, "started": TJ.import_async(folder, d_from, d_to, source, label)}


@router.get("/marks")
def marks():
    _admin()
    return {"ok": True, "marks": _read(_dir() / "marks.csv", MARK_COLS),
            "calendar": _read(_dir() / "calendar.csv", CAL_COLS)}


@router.post("/marks")
def add_mark(body: dict):
    """One leg side whose booked reason hides a hand close (HUMAN) or an operational event (OPS)."""
    _admin()
    row = {"day": _day(body.get("day")), "strategy": _sid(body.get("strategy")),
           "symbol": str(body.get("symbol") or "").strip().upper(), "which": str(body.get("which") or "").lower(),
           "cls": str(body.get("cls") or "").upper(), "cause": _text(body.get("cause"))}
    if not _SYM.match(row["symbol"]) or row["which"] not in ("entry", "exit") or row["cls"] not in ("HUMAN", "OPS"):
        raise HTTPException(400, "symbol, which (entry / exit) and cls (HUMAN / OPS) are needed")
    key = lambda r: (r["day"], r["strategy"], r["symbol"], r["which"])   # noqa: E731
    rows = [r for r in _read(_dir() / "marks.csv", MARK_COLS) if key(r) != key(row)] + [row]
    _write(_dir() / "marks.csv", MARK_COLS, sorted(rows, key=key))
    return {"ok": True, "marks": len(rows)}


@router.post("/marks/delete")
def delete_mark(body: dict):
    _admin()
    k = (str(body.get("day")), str(body.get("strategy")), str(body.get("symbol") or "").upper(), str(body.get("which")))
    rows = _read(_dir() / "marks.csv", MARK_COLS)
    keep = [r for r in rows if (r["day"], r["strategy"], r["symbol"], r["which"]) != k]
    if len(keep) != len(rows):
        _write(_dir() / "marks.csv", MARK_COLS, keep)
    return {"ok": True, "removed": len(rows) - len(keep)}


@router.post("/calendar")
def set_day(body: dict):
    """The admin's note on one strategy-day: clean Y / N (a defect day, a hand intervention), flags, a note.
    An empty `clean` removes the note."""
    _admin()
    day, sid = _day(body.get("day")), _sid(body.get("strategy"))
    clean = str(body.get("clean") or "").upper()
    if clean not in ("", "Y", "N"):
        raise HTTPException(400, "clean is Y, N or empty")
    rows = [r for r in _read(_dir() / "calendar.csv", CAL_COLS) if (r["day"], r["strategy"]) != (day, sid)]
    if clean:
        rows.append({"day": day, "strategy": sid, "live_status": "", "lots": "", "flags": _text(body.get("flags"), 60),
                     "defect_ids": _text(body.get("defect_ids"), 60), "clean": clean, "note": _text(body.get("note"))})
    _write(_dir() / "calendar.csv", CAL_COLS, sorted(rows, key=lambda r: (r["day"], r["strategy"])))
    return {"ok": True, "rows": len(rows)}
