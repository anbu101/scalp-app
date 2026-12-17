# backend/app/trust/trust_mirror.py
#
# ── TRUST_MIRROR_20261217 ── (TD-276, phase P2 of the backtest-trust design TD-273)
# The admin Mac's read-only copy of what a LIVE VPS traded.
#
# The VPS uploads a slim backup to the licence droplet every night. With its
# owner's consent (recorded on the droplet), an admin licence may read a filtered
# copy of the latest one: GET /mirror/list and GET /mirror/latest?id=… (HTTPS
# only, this licence's key + the machine it is bound to, 6 pulls a day).
# pull() downloads it when it is newer than the copy held and unpacks it under
#   ~/.scalp-app/trust/mirror/<id>/tree/.scalp-app/…   (data/, slippage/, exports/,
#   recon/, trade_intents/, VERSION — the allow-list is checked again here)
# Admin licence only. Nothing is sent but the two headers; nothing on the VPS or
# in this Mac's own trading data is touched.

from __future__ import annotations

import json
import os
import shutil
import tarfile
import time
from pathlib import Path
from typing import Optional

FENCE = "TRUST_MIRROR_20261217"
ALLOW_DIRS = {"data", "slippage", "exports", "recon", "trade_intents"}
ALLOW_FILES = {"VERSION"}
MAX_BYTES = 900 * 1024 * 1024
MAX_UNPACKED = 4 * 1024 ** 3
MAX_FILES = 20000


class MirrorError(Exception):
    pass


def is_admin() -> bool:
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


def root() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "trust" / "mirror"


def settings_path() -> Path:
    return root().parent / "settings.json"


def load_settings() -> dict:
    try:
        d = json.loads(settings_path().read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[TRUST] {msg}")
    except Exception:
        pass


def _creds() -> dict:
    from app.license import license_client as LC
    from app.license.machine_id import device_ids
    key = (LC._read_text(LC.KEY_FILE) or "").strip()
    mid = (device_ids().get("machine_id") or "").strip()
    if not key or not mid:
        raise MirrorError("no licence key or machine id on this machine")
    return {"X-Scalp-Key": key, "X-Scalp-Machine": mid, "User-Agent": "scalp-trust-mirror"}


def _base() -> str:
    from app.license import license_client as LC
    url = str(LC.LICENSE_SERVER_URL or "").rstrip("/")
    if not url.startswith("https://"):
        raise MirrorError("the licence server must be HTTPS for a mirror pull")      # never the plain fallback
    return url


def _why(r) -> str:
    try:
        b = r.json()
        return str(b.get("error") or b.get("message") or b.get("detail") or "")[:200]
    except Exception:
        return ""


def http_list() -> list:
    """The mirrored backups this licence may read (test seam)."""
    import httpx
    r = httpx.get(_base() + "/mirror/list", headers=_creds(), timeout=30)
    if r.status_code != 200:
        raise MirrorError(f"HTTP {r.status_code}: {_why(r) or 'list refused'}")
    return list(r.json().get("sources") or [])


def http_fetch(source: str, dest: Path) -> int:
    """Stream the filtered backup into dest (test seam). Returns bytes written."""
    import httpx
    n = 0
    with httpx.stream("GET", _base() + "/mirror/latest", params={"id": source}, headers=_creds(), timeout=600) as r:
        if r.status_code != 200:
            r.read()
            raise MirrorError(f"HTTP {r.status_code}: {_why(r) or 'pull refused'}")
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes():
                n += len(chunk)
                if n > MAX_BYTES:
                    raise MirrorError("the mirror is larger than expected")
                f.write(chunk)
    return n


def allowed(name: str) -> bool:
    parts = Path(name).parts
    if len(parts) < 2 or parts[0] != ".scalp-app" or name.startswith("/") or ".." in parts:
        return False
    return parts[1] in ALLOW_DIRS or (len(parts) == 2 and parts[1] in ALLOW_FILES)


def unpack(archive: Path, dest: Path) -> int:
    """Plain files and folders on the allow-list only, each written inside dest. Anything else in the archive
    refuses the whole archive: the droplet never sends it."""
    n = total = 0
    base = os.path.realpath(dest)
    try:
        with tarfile.open(archive, "r:gz") as t:
            for m in t:
                if not (m.isfile() or m.isdir()) or not allowed(m.name):
                    raise MirrorError(f"unexpected member in the mirror: {m.name[:120]}")
                out = os.path.realpath(os.path.join(base, m.name))
                if not out.startswith(base + os.sep):
                    raise MirrorError(f"unexpected path in the mirror: {m.name[:120]}")
                if m.isdir():
                    os.makedirs(out, exist_ok=True)
                    continue
                n += 1
                total += m.size
                if n > MAX_FILES or total > MAX_UNPACKED:
                    raise MirrorError("the mirror is larger than expected")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                src = t.extractfile(m)
                with open(out, "wb") as f:
                    shutil.copyfileobj(src, f)
                os.chmod(out, 0o600)
    except MirrorError:
        raise
    except Exception as e:
        raise MirrorError(f"the mirror is not a readable .tar.gz ({type(e).__name__})")
    if n == 0:
        raise MirrorError("the mirror is empty")
    return n


def read_meta(source: str) -> dict:
    try:
        return json.loads((root() / source / "meta.json").read_text())
    except Exception:
        return {}


def tree(source: str) -> Optional[Path]:
    """The unpacked copy's .scalp-app folder, or None."""
    p = root() / source / "tree" / ".scalp-app"
    return p if p.is_dir() else None


def choose(sources: list, want: Optional[str] = None) -> dict:
    want = want or load_settings().get("mirror_source")
    if want:
        for s in sources:
            if s.get("id") == want:
                return s
        raise MirrorError(f"backup {want} is not offered to this licence (its owner's consent is recorded on the droplet)")
    if len(sources) == 1:
        return sources[0]
    if not sources:
        raise MirrorError("no backup is offered to this licence yet (its owner's consent is recorded on the droplet)")
    raise MirrorError("several backups are offered; set mirror_source in trust/settings.json to one of: "
                      + ", ".join(f"{s.get('id')} ({s.get('label')})" for s in sources))


def pull(source: Optional[str] = None, now: Optional[float] = None) -> dict:
    """Bring the local copy up to the droplet's latest. Never raises: {"state": "pulled" | "current" | "off" |
    "failed", …}. A failed pull leaves the copy already held as it was."""
    now = time.time() if now is None else now
    if not is_admin():
        return {"state": "off", "message": "admin licence only"}
    work = None
    try:
        src = choose(http_list(), source)
        sid = str(src.get("id") or "")
        if not sid or not all(c in "0123456789abcdef" for c in sid) or len(sid) != 16:
            raise MirrorError("unexpected backup id")
        home = root() / sid
        meta = read_meta(sid)
        if meta.get("latest_at") == src.get("latest_at") and tree(sid) is not None:
            return {"state": "current", "id": sid, "label": src.get("label"), "latest_at": src.get("latest_at")}
        home.mkdir(parents=True, exist_ok=True)
        os.chmod(root().parent, 0o700)
        work = home / ".incoming"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        size = http_fetch(sid, work / "latest.tar.gz")
        files = unpack(work / "latest.tar.gz", work / "tree")
        old = home / ".tree.old"
        shutil.rmtree(old, ignore_errors=True)
        had = (home / "tree").exists()
        if had:
            os.replace(home / "tree", old)
        try:
            os.replace(work / "tree", home / "tree")
        except Exception:
            if had:
                os.replace(old, home / "tree")          # the copy already held comes back
            raise
        shutil.rmtree(old, ignore_errors=True)
        meta = {"fence": FENCE, "id": sid, "label": src.get("label"), "latest_at": src.get("latest_at"),
                "pulled_at": int(now), "bytes": size, "files": files}
        tmp = home / "meta.json.tmp"
        tmp.write_text(json.dumps(meta, indent=1))
        os.replace(tmp, home / "meta.json")
        _audit(f"mirror pulled: {src.get('label') or sid}, {size >> 10} KB, {files} files")
        return {"state": "pulled", **meta}
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"[:300]
        _audit(f"mirror pull failed: {msg}")
        return {"state": "failed", "message": msg}
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
