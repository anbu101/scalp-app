# license_server/vps_backups.py
#
# ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) an off-server copy of each VPS's
# nightly backup, on this droplet.
# ============================================================================
# After its nightly backup (vps/scalp_vps_backup.py, 16:30 IST) a VPS uploads a
# slim copy here: POST /backup/upload over HTTPS (Caddy :8443 allows 1 GB on
# that path only), with its licence key and the machine the licence is bound
# to. The slim copy holds what is needed to bring a user back: trades,
# positions, strategy settings, app settings, the licence. It never holds broker
# credentials (Zerodha / Angel One keys and tokens, relay config, Telegram bot
# config): the VPS leaves them out, and this side refuses an archive that has them.
#
# ── BACKUPS_20261224 ── (DEF-255) login files INSIDE an allowed folder (state/dhan_creds.json,
# state/fleet_view_session.json, ...; SECRET-LIST below, any depth). A VPS on a version from before this fix still
# sends one when it has it. Refusing the archive would stop that machine's backups, so the login files are taken
# out before anything is stored, the rest is kept, and the admin gets one Telegram message with the file names.
#
# Kept per licence: latest.tar.gz (the newest) and weekly.tar.gz (a copy of the
# latest taken when the weekly one is 7 days old, so it is 7–14 days old; a hard
# link, so it costs no space until the next upload). About 10 users × 2 copies
# × up to 250 MB ≈ 5 GB. An upload that would leave less than RESERVE free is
# refused (507), and the VPS keeps its own 14 nights either way.
#
# A licence that has uploaded before and has not uploaded for OVERDUE_S gets
# one admin Telegram alert, and a recovery note when it uploads again.
#
# Layout: DATA_DIR/vps_backups/<sha256(key)[:16]>/{latest,weekly}.tar.gz + meta.json
# ============================================================================

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("LICSRV_DATA_DIR", Path(__file__).resolve().parent / "data"))
STORE = DATA_DIR / "vps_backups"
MAX_BYTES = 900 * 1024 * 1024          # Caddy allows 1 GB on /backup/upload
RESERVE = 3 * 1024 ** 3                # free disk left after an upload
WEEKLY_S = 7 * 86400
OVERDUE_S = 36 * 3600
SCAN_EVERY_S = 600
# broker credentials and similar: never stored here (top-level names under .scalp-app/)
FORBIDDEN = {"zerodha", "angelone", "relay_config.json", "telegram_config.json"}
# ── BACKUPS_20261224 ── (DEF-255) the one list is backend/app/utils/secret_files.py; the droplet has no copy of the
# app, so this file carries one (held to it by app/utils/test_secret_files.py).
# >>> SECRET-LIST
SECRET_DIRS = ("zerodha", "angelone")
SECRET_STEMS = ("relay_config", "telegram_config", "dhan_creds", "ai_settings", "fleet_view_session", "tvx_v1",
                "zerodha_token", "zerodha_auth", "credentials", "access_token")
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")


def secret_part(name: str) -> str:
    """The part of a path that makes it a secret file ('' when none does). Any depth, any upper / lower case;
    a copy of the file counts too (relay_config.json.bak-1, "telegram_config copy.json", .dhan_creds.json.x1)."""
    parts = [p for p in str(name).replace("\\", "/").split("/") if p not in ("", ".")]
    for p in parts:
        if any(p.lower() == d or p.lower().startswith(d + ".") for d in SECRET_DIRS):
            return p
    leaf = parts[-1].lower().lstrip(".") if parts else ""
    if leaf.startswith(SECRET_STEMS) or leaf.endswith(SECRET_SUFFIXES):
        return parts[-1]
    return ""
# <<< SECRET-LIST
# ── BACKUPS_20261224 END ──
SLOT_RE = re.compile(r"^[0-9a-f]{16}$")

_lock = threading.Lock()


class Refused(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def slot_of(key: str) -> str:
    return hashlib.sha256(key.strip().upper().encode()).hexdigest()[:16]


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


def free_bytes() -> int:
    STORE.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(STORE).free


def precheck(content_length: int) -> None:
    """Before reading the body: a length is required, within the cap, and the
    disk keeps RESERVE free afterwards."""
    if content_length <= 0:
        raise Refused(411, "Content-Length required")
    if content_length > MAX_BYTES:
        raise Refused(413, f"backup larger than {MAX_BYTES >> 20} MB")
    if free_bytes() - content_length < RESERVE:
        raise Refused(507, "the backup server is low on disk space")


def incoming_file():
    """(path, open file) for an upload in progress, on the store's filesystem."""
    d = STORE / ".incoming"
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="up-", suffix=".tar.gz", dir=str(d))
    return Path(tmp), os.fdopen(fd, "wb")


def validate_archive(path: Path, logins: list | None = None) -> int:
    """A gzip tar of .scalp-app/ only: plain files and folders, no links, no
    paths outside, none of the credential files. Returns the file count.
    ── BACKUPS_20261224 ── login files inside allowed folders are added to `logins` (paths under .scalp-app/)."""
    n = 0
    try:
        with tarfile.open(path, "r:gz") as t:
            for m in t:
                parts = Path(m.name).parts
                if not parts or parts[0] != ".scalp-app" or m.name.startswith("/") or ".." in parts:
                    raise Refused(400, f"unexpected path in backup: {m.name[:120]}")
                if not (m.isfile() or m.isdir()):
                    raise Refused(400, f"links or devices are not allowed: {m.name[:120]}")
                if len(parts) > 1 and parts[1] in FORBIDDEN:
                    raise Refused(400, f"broker credentials are not accepted here: {parts[1]}")
                if logins is not None and m.isfile() and secret_part(m.name):   # ── BACKUPS_20261224 ── (DEF-255)
                    logins.append("/".join(parts[1:]))
                n += m.isfile()
    except Refused:
        raise
    except Exception as e:
        raise Refused(400, f"not a readable .tar.gz ({type(e).__name__})")
    if n == 0:
        raise Refused(400, "empty backup")
    return n


# ── BACKUPS_20261224 ── (DEF-255)
def without_login_files(path: Path) -> int:
    """Rewrite an uploaded archive without its login files. Returns the file count that is left."""
    d = path.parent
    fd, tmp = tempfile.mkstemp(prefix="up-", suffix=".tar.gz", dir=str(d))
    n = 0
    try:
        with os.fdopen(fd, "wb") as o, tarfile.open(path, "r:gz") as src, tarfile.open(
                fileobj=o, mode="w:gz", compresslevel=6) as dst:   # 6: five times faster than the default 9, 2% bigger;
            for m in src:                                          # the VPS waits at most 10 minutes for the answer
                if secret_part(m.name):
                    continue
                dst.addfile(m, src.extractfile(m) if m.isfile() else None)
                n += m.isfile()
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return n
# ── BACKUPS_20261224 END ──


def store(key: str, machine_id: str, label: str, upload: Path, now: float | None = None,
          send=None) -> dict:
    """Validate `upload` and keep it as the licence's latest (and weekly when
    due). Removes `upload` on refusal. Returns the summary for the VPS."""
    now = time.time() if now is None else now
    try:
        removed: list = []                                # ── BACKUPS_20261224 ── (DEF-255)
        files = validate_archive(upload, removed)
        if removed:
            files = without_login_files(upload)
            if files == 0:
                raise Refused(400, "the backup held only login files, which are not accepted here")
    except Refused:
        upload.unlink(missing_ok=True)
        raise
    slot = slot_of(key)
    d = STORE / slot
    with _lock:
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        os.chmod(upload, 0o600)
        latest = d / "latest.tar.gz"
        os.replace(upload, latest)
        meta = read_meta(slot)
        size = latest.stat().st_size
        meta.update(label=label or meta.get("label") or "", machine_id=machine_id, latest_at=now,
                    latest_size=size, latest_files=files, uploads=int(meta.get("uploads") or 0) + 1)
        weekly = d / "weekly.tar.gz"
        if not weekly.exists() or now - float(meta.get("weekly_at") or 0) >= WEEKLY_S:
            tmp = d / ".weekly.tmp"
            tmp.unlink(missing_ok=True)
            os.link(latest, tmp)
            os.replace(tmp, weekly)
            meta.update(weekly_at=now, weekly_size=size)
        was_alerted = meta.pop("alerted_at", None)
        tell = bool(removed) and not meta.get("removed")   # ── BACKUPS_20261224 ── once, until a clean backup comes in
        meta["removed"] = removed
        _write_meta(slot, meta)
    if was_alerted and send:
        send(f"✅ <b>VPS backup resumed</b>\n{meta['label'] or slot}: received {size >> 20} MB")
    if tell and send:                                      # ── BACKUPS_20261224 ── (DEF-255)
        send(f"⚠️ <b>Login file in a VPS backup</b>\n{meta['label'] or slot}: tonight's backup came with "
             f"{html.escape(', '.join(removed[:6]))[:400]}{' and more' if len(removed) > 6 else ''}. "
             f"It was taken out before the backup was stored; the rest is kept as usual.\n"
             f"Update that server: newer versions do not send it.")
    out = {"ok": True, "stored": size, "files": files, "weekly_at": meta["weekly_at"]}
    if removed:
        out["removed"] = removed
    return out


def snapshot(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    rows = []
    if STORE.is_dir():
        for d in sorted(STORE.iterdir()):
            if not SLOT_RE.match(d.name):
                continue
            m = read_meta(d.name)
            if not m:
                continue
            age = now - float(m.get("latest_at") or 0)
            rows.append({"id": d.name, "label": m.get("label", ""), "machine": (m.get("machine_id") or "")[:10],
                         "latest_at": m.get("latest_at"), "latest_size": m.get("latest_size"),
                         "weekly_at": m.get("weekly_at"), "weekly_size": m.get("weekly_size"),
                         "hours_since": round(age / 3600, 1), "overdue": age > OVERDUE_S,
                         "removed": m.get("removed") or []})   # ── BACKUPS_20261224 ── login files taken out
    used = sum(f.stat().st_size for f in STORE.rglob("*.tar.gz")) if STORE.is_dir() else 0
    return {"backups": rows, "used_bytes": used, "free_bytes": free_bytes()}


def file_for(slot: str, which: str) -> Path | None:
    if not SLOT_RE.match(slot or "") or which not in ("latest", "weekly"):
        return None
    p = STORE / slot / f"{which}.tar.gz"
    return p if p.is_file() else None


def scan_once(send, now: float | None = None) -> list[str]:
    """One admin alert per licence whose last upload is older than OVERDUE_S."""
    now = time.time() if now is None else now
    alerted = []
    if not STORE.is_dir():
        return alerted
    for d in STORE.iterdir():
        if not SLOT_RE.match(d.name):
            continue
        with _lock:
            m = read_meta(d.name)
            last = float(m.get("latest_at") or 0)
            if not last or now - last <= OVERDUE_S or m.get("alerted_at"):
                continue
            m["alerted_at"] = now
            _write_meta(d.name, m)
        alerted.append(d.name)
        send(f"⚠️ <b>VPS backup overdue</b>\n{m.get('label') or d.name}: last backup "
             f"{(now - last) / 3600:.0f} h ago (expected every night at 16:30)")
    for p in (STORE / ".incoming").glob("up-*") if (STORE / ".incoming").is_dir() else []:
        if now - p.stat().st_mtime > 6 * 3600:          # an upload that never finished
            p.unlink(missing_ok=True)
    return alerted


def start_watcher(send) -> None:
    def loop():
        while True:
            try:
                scan_once(send)
            except Exception as e:
                print(f"[VPS_BACKUPS] scan error: {e!r}")
            time.sleep(SCAN_EVERY_S)
    threading.Thread(target=loop, name="vps-backups-watch", daemon=True).start()
    print("[VPS_BACKUPS] watcher started")
