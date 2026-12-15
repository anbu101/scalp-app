# license_server/vps_logs.py
#
# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) each VPS's day logs, kept 14 days on this droplet.
# ============================================================================
# After its nightly backup (vps/scalp_vps_backup.py, 16:30 IST) a VPS sends the
# app's day logs (~/.scalp-app/logs/YYYY-MM-DD.log, PAPER activity included;
# decided by Anbu on 15 Dec 2026, and the welcome sheet tells the user) here:
# POST /logs/upload over HTTPS, gzip body, with its licence key, the machine the
# licence is bound to, and the day (X-Scalp-Day). A day is sent again while it
# keeps growing (the app writes to it until midnight), so the copy here is
# replaced. The VPS strips token-shaped strings before sending.
#
# Kept per licence: <day>.log.gz for the last KEEP_DAYS days (older ones are
# removed on every upload). A busy market day is ~11 MB of log, ~0.7 MB gzipped:
# 10 users x 14 days is about 100 MB. These feed the log-watching agent (TD-235).
#
# Layout: DATA_DIR/vps_logs/<sha256(key)[:16]>/<YYYY-MM-DD>.log.gz + meta.json
# (the same id as vps_backups.py, so a machine's backups and logs line up).
# ============================================================================

from __future__ import annotations

import datetime as _dt
import gzip
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from vps_backups import Refused, slot_of, SLOT_RE

DATA_DIR = Path(os.environ.get("LICSRV_DATA_DIR", Path(__file__).resolve().parent / "data"))
STORE = DATA_DIR / "vps_logs"
MAX_BYTES = 24 * 1024 * 1024           # gzipped; Caddy allows 32 MB on /logs/upload
MAX_RAW = 400 * 1024 * 1024            # unpacked: a gzip bomb stops here
RESERVE = 3 * 1024 ** 3                # free disk left after an upload (shared with the backups)
KEEP_DAYS = 14
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))

_lock = threading.Lock()


def _today(now: float) -> _dt.date:
    return _dt.datetime.fromtimestamp(now, IST).date()


def check_day(day: str, now: float | None = None) -> str:
    """The day a log is for: YYYY-MM-DD, a real date, within the kept window, not in the future."""
    now = time.time() if now is None else now
    day = (day or "").strip()
    if not DAY_RE.match(day):
        raise Refused(400, "X-Scalp-Day must be YYYY-MM-DD")
    try:
        d = _dt.date.fromisoformat(day)
    except ValueError:
        raise Refused(400, "X-Scalp-Day is not a date")
    t = _today(now)
    if d > t + _dt.timedelta(days=1):
        raise Refused(400, "that day is in the future")
    if d < t - _dt.timedelta(days=KEEP_DAYS - 1):
        raise Refused(400, f"only the last {KEEP_DAYS} days are kept")
    return day


def free_bytes() -> int:
    STORE.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(STORE).free


def precheck(content_length: int) -> None:
    if content_length <= 0:
        raise Refused(411, "Content-Length required")
    if content_length > MAX_BYTES:
        raise Refused(413, f"log larger than {MAX_BYTES >> 20} MB gzipped")
    if free_bytes() - content_length < RESERVE:
        raise Refused(507, "the server is low on disk space")


def incoming_file():
    d = STORE / ".incoming"
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="up-", suffix=".log.gz", dir=str(d))
    return Path(tmp), os.fdopen(fd, "wb")


def validate(path: Path) -> int:
    """A readable gzip whose content is text and not larger than MAX_RAW. Returns the unpacked size."""
    raw = 0
    try:
        with gzip.open(path, "rb") as g:
            first = True
            while True:
                b = g.read(1 << 20)
                if not b:
                    break
                if first and b"\x00" in b[:4096]:
                    raise Refused(400, "not a text log")
                first = False
                raw += len(b)
                if raw > MAX_RAW:
                    raise Refused(413, f"log larger than {MAX_RAW >> 20} MB unpacked")
    except Refused:
        raise
    except Exception as e:
        raise Refused(400, f"not a readable .gz ({type(e).__name__})")
    if raw == 0:
        raise Refused(400, "empty log")
    return raw


def _meta_path(slot: str) -> Path:
    return STORE / slot / "meta.json"


def read_meta(slot: str) -> dict:
    try:
        return json.loads(_meta_path(slot).read_text())
    except Exception:
        return {}


def _write_meta(slot: str, meta: dict) -> None:
    p = _meta_path(slot)
    fd, tmp = tempfile.mkstemp(prefix="meta.", dir=str(p.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(meta, f, indent=2)
    os.replace(tmp, p)


def prune(now: float | None = None) -> list[str]:
    """Remove day logs older than KEEP_DAYS on every machine. Returns '<id>/<day>' removed."""
    now = time.time() if now is None else now
    oldest = (_today(now) - _dt.timedelta(days=KEEP_DAYS - 1)).isoformat()
    gone = []
    if not STORE.is_dir():
        return gone
    for d in STORE.iterdir():
        if not SLOT_RE.match(d.name):
            continue
        for f in d.glob("*.log.gz"):
            day = f.name[:-len(".log.gz")]
            if DAY_RE.match(day) and day < oldest:
                f.unlink(missing_ok=True)
                gone.append(f"{d.name}/{day}")
        m = read_meta(d.name)
        if m.get("days"):
            m["days"] = {k: v for k, v in m["days"].items() if k >= oldest}
            _write_meta(d.name, m)
    for p in (STORE / ".incoming").glob("up-*") if (STORE / ".incoming").is_dir() else []:
        if now - p.stat().st_mtime > 6 * 3600:          # an upload that never finished
            p.unlink(missing_ok=True)
    return gone


def store(key: str, machine_id: str, label: str, day: str, upload: Path, now: float | None = None) -> dict:
    """Validate `upload` and keep it as that licence's log for `day`. Removes `upload` on refusal."""
    now = time.time() if now is None else now
    try:
        day = check_day(day, now)
        raw = validate(upload)
    except Refused:
        upload.unlink(missing_ok=True)
        raise
    slot = slot_of(key)
    d = STORE / slot
    with _lock:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        os.chmod(upload, 0o600)
        dest = d / f"{day}.log.gz"
        os.replace(upload, dest)
        size = dest.stat().st_size
        meta = read_meta(slot)
        days = meta.get("days") or {}
        days[day] = {"size": size, "raw": raw, "at": now}
        meta.update(label=label or meta.get("label") or "", machine_id=machine_id, last_at=now, days=days)
        _write_meta(slot, meta)
        prune(now)
    return {"ok": True, "day": day, "stored": size, "raw": raw, "keep_days": KEEP_DAYS}


def snapshot(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    rows = []
    if STORE.is_dir():
        for d in sorted(STORE.iterdir()):
            if not SLOT_RE.match(d.name):
                continue
            m = read_meta(d.name)
            days = sorted(f.name[:-len(".log.gz")] for f in d.glob("*.log.gz"))
            if not days:
                continue
            rows.append({"id": d.name, "label": m.get("label", ""), "machine": (m.get("machine_id") or "")[:10],
                         "days": days, "last_at": m.get("last_at"),
                         "bytes": sum(f.stat().st_size for f in d.glob("*.log.gz"))})
    used = sum(f.stat().st_size for f in STORE.rglob("*.log.gz")) if STORE.is_dir() else 0
    return {"machines": rows, "keep_days": KEEP_DAYS, "used_bytes": used, "free_bytes": free_bytes()}


def file_for(slot: str, day: str) -> Path | None:
    if not SLOT_RE.match(slot or "") or not DAY_RE.match(day or ""):
        return None
    p = STORE / slot / f"{day}.log.gz"
    return p if p.is_file() else None
