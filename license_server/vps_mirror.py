# license_server/vps_mirror.py
#
# ── TRUST_MIRROR_20261217 ── (TD-276, phase P2 of the backtest-trust design TD-273)
# A read-only mirror of a VPS's nightly backup, for an ADMIN licence.
# ============================================================================
# Backtest trust is computed on the admin Mac from what a LIVE VPS traded. The
# VPS already uploads a slim backup here every night (vps_backups.py). This
# module lets an admin licence, from the machine it is bound to, read a FILTERED
# copy of the latest one:
#   GET /mirror/list            the backups whose owner agreed to be mirrored
#   GET /mirror/latest?id=<id>  that backup, allow-listed members only
# Rules:
#   * consent per licence: a backup is mirrored only after the admin switched it
#     on (POST /admin/vps_backups/<id>/mirror {"allow": true}); off by default.
#   * allow-list: data/ (the trade tables), slippage/ (order stamps + the broker
#     day book), exports/ (trust_config.json), recon/, trade_intents/, VERSION.
#     Never license/, config/, strategies/, state/ or any settings file.
#   * PULLS_PER_DAY file pulls per calling licence per IST day (429 after).
#   * every list and pull, allowed or refused, is one line in the audit log
#     (GET /admin/mirror_audit).
# Nothing here writes to a backup. Layout: DATA_DIR/vps_backups/.mirror/
# ============================================================================

from __future__ import annotations

import json
import os
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import vps_backups as VB

FENCE = "TRUST_MIRROR_20261217"
ALLOW_DIRS = {"data", "slippage", "exports", "recon", "trade_intents"}
ALLOW_FILES = {"VERSION"}
PULLS_PER_DAY = 6
AUDIT_MAX_BYTES = 2 * 1024 * 1024
IST = timezone(timedelta(hours=5, minutes=30))
Refused = VB.Refused
_lock = threading.Lock()


def _dir() -> Path:
    d = VB.STORE / ".mirror"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def allowed(name: str) -> bool:
    parts = Path(name).parts
    if len(parts) < 2 or parts[0] != ".scalp-app" or name.startswith("/") or ".." in parts:
        return False
    if VB.secret_part(name):                       # ── BACKUPS_20261224 ── (DEF-255) also in copies stored before the fix
        return False
    return parts[1] in ALLOW_DIRS or (len(parts) == 2 and parts[1] in ALLOW_FILES)


def set_allowed(slot: str, allow: bool, now: float | None = None) -> dict:
    """The owner's consent, recorded by the admin. Refused for an unknown backup."""
    if not VB.SLOT_RE.match(slot or ""):
        raise Refused(404, "no such backup")
    with VB._lock:
        meta = VB.read_meta(slot)
        if not meta:
            raise Refused(404, "no such backup")
        meta["mirror"] = bool(allow)
        meta["mirror_set_at"] = time.time() if now is None else now
        VB._write_meta(slot, meta)
    if not allow:
        _drop_built(slot)
    return {"ok": True, "id": slot, "mirror": bool(allow)}


def is_allowed(slot: str) -> bool:
    return bool(VB.SLOT_RE.match(slot or "") and VB.read_meta(slot).get("mirror") is True)


def sources() -> list[dict]:
    rows = []
    if VB.STORE.is_dir():
        for d in sorted(VB.STORE.iterdir()):
            if VB.SLOT_RE.match(d.name) and is_allowed(d.name) and (d / "latest.tar.gz").is_file():
                m = VB.read_meta(d.name)
                rows.append({"id": d.name, "label": m.get("label", ""), "latest_at": m.get("latest_at"),
                             "latest_size": m.get("latest_size")})
    return rows


def _day(now: float) -> str:
    return datetime.fromtimestamp(now, IST).date().isoformat()


def take_pull(caller: str, now: float | None = None) -> int:
    """Count one file pull for the calling licence today; Refused(429) past the limit. Returns pulls left."""
    now = time.time() if now is None else now
    p = _dir() / "pulls.json"
    with _lock:
        try:
            d = json.loads(p.read_text())
        except Exception:
            d = {}
        day = _day(now)
        d = {day: d.get(day) if isinstance(d.get(day), dict) else {}}          # yesterday's counts go
        n = int(d[day].get(caller) or 0)
        if n >= PULLS_PER_DAY:
            raise Refused(429, f"{PULLS_PER_DAY} mirror pulls a day; try again tomorrow")
        d[day][caller] = n + 1
        fd, tmp = tempfile.mkstemp(prefix="pulls.", dir=str(p.parent))
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.replace(tmp, p)
        return PULLS_PER_DAY - n - 1


def _drop_built(slot: str, keep: Path | None = None) -> None:
    for p in _dir().glob(f"{slot}-*.tar.gz"):
        if p != keep:
            p.unlink(missing_ok=True)


def build(slot: str) -> tuple[Path, dict]:
    """The filtered copy of a mirrored backup's latest archive (built once per upload). Returns (file, info)."""
    if not is_allowed(slot):
        raise Refused(404, "no such backup")
    src = VB.STORE / slot / "latest.tar.gz"
    with VB._lock:                                  # a consistent (archive, meta) pair
        meta = VB.read_meta(slot)
        try:
            fd = os.open(src, os.O_RDONLY)          # keeps reading this upload if the next one replaces it
        except OSError:
            raise Refused(404, "no such backup")
    out = _dir() / f"{slot}-{int(float(meta.get('latest_at') or 0))}.tar.gz"
    info = {"latest_at": meta.get("latest_at"), "label": meta.get("label", "")}
    with os.fdopen(fd, "rb") as f:
        if out.is_file():
            return out, info
        tfd, tmp = tempfile.mkstemp(prefix="build-", suffix=".tar.gz", dir=str(_dir()))
        n = 0
        try:
            with os.fdopen(tfd, "wb") as o, tarfile.open(fileobj=f, mode="r:gz") as t, \
                    tarfile.open(fileobj=o, mode="w:gz") as w:
                for m in t:
                    if not allowed(m.name) or not (m.isfile() or m.isdir()):
                        continue
                    ti = tarfile.TarInfo(m.name)
                    ti.mtime, ti.mode = m.mtime, (0o700 if m.isdir() else 0o600)
                    if m.isdir():
                        ti.type = tarfile.DIRTYPE
                        w.addfile(ti)
                    else:
                        ti.size = m.size
                        w.addfile(ti, t.extractfile(m))
                        n += 1
            if n == 0:
                raise Refused(404, "that backup holds nothing the mirror may carry")
            os.chmod(tmp, 0o600)
            os.replace(tmp, out)
        except Refused:
            Path(tmp).unlink(missing_ok=True)
            raise
        except Exception as e:
            Path(tmp).unlink(missing_ok=True)
            raise Refused(500, f"the backup could not be read ({type(e).__name__})")
    _drop_built(slot, keep=out)
    return out, info


def audit(action: str, caller: str, label: str, target: str, result: str, size: int = 0,
          now: float | None = None) -> None:
    """One JSON line per list / pull, allowed or refused. Never raises. caller is the licence's backup id
    (sha256 of its key, 16 hex), never the key."""
    try:
        p = _dir() / "audit.log"
        with _lock:
            if p.exists() and p.stat().st_size > AUDIT_MAX_BYTES:
                os.replace(p, p.with_suffix(".log.1"))
            with open(p, "a") as f:
                f.write(json.dumps({"at": int(time.time() if now is None else now), "action": action,
                                    "caller": caller, "label": (label or "")[:64], "target": target,
                                    "result": result, "bytes": int(size)}) + "\n")
            os.chmod(p, 0o600)
    except Exception as e:
        print(f"[VPS_MIRROR] audit not written: {e!r}")


def audit_tail(n: int = 200) -> list[dict]:
    try:
        lines = (_dir() / "audit.log").read_text().splitlines()[-max(1, min(int(n), 1000)):]
    except Exception:
        return []
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out
