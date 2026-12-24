#!/usr/bin/env python3
# vps/scalp_vps_update.py — ── VPS_UPDATER_20261208 ── (TD-171)
#                            ── VPS_PIN_BACKUP_20261208 ── (TD-174) no --version = the Min App Ver release
"""
Install and update Scalp Terminal on a Linux VPS, with a check of the
release's signature and an automatic roll-back if the new version does not
come up healthy.

Runs as the `scalp` user with the system python3 (stdlib + python3-cryptography).
It never needs root: it switches a symlink and stops the app's main process,
and systemd (scalp.service, Restart=always) starts the new version.

Layout (ROOT = /home/scalp; SCALP_VPS_ROOT overrides):
  ROOT/releases/<version>/         backend/  frontend/build/  vps/  RELEASE.json
  ROOT/releases/<version>/venv  -> ../../venvs/<requirements hash>
  ROOT/venvs/<hash>/               one Python 3.10 venv per backend/requirements.txt
  ROOT/current                  -> releases/<version>    (what systemd runs)
  ROOT/.scalp-app/vps/             update-request.json, update-status.json,
                                   update-state.json, update.log

Commands:
  check                     current version, Min App Ver and the newest published one
  install [--version V]     download, verify, install, switch, restart, health-check;
                            roll back to the previous version if it fails. Without
                            --version: the Min App Ver release (licence server), never
                            simply the newest published one; nothing when already at
                            or above it
  install --tarball F --sig F [--pubkey F]   install a local file (testing)
  rollback                  back to the previous version
  serve-request             what scalp-updater.service runs when the app asks
  status                    the last update's status
  wait-healthy [--version V]
Options: --no-restart (install/switch only), --force (reinstall the same version)
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

FENCE = "VPS_UPDATER_20261208"
RELEASES_REPO = "https://github.com/anbu101/scalp-releases/releases"
MANIFEST_NAME = "latest-linux-x86_64.json"
PLATFORM = "linux-x86_64"
# The updater key of every Scalp release (desktop/src-tauri/tauri.conf.json).
PUBKEY_B64 = ("dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IDgzRUUxQURDRUIxMzUxOTMK"
              "UldTVFVSUHIzQnJ1Z3hGODB6R2pYempSaDRMWUVFakRaM1A3YVN4M2VWMFBleGs1QkFRTnFscFgK")
SERVICE = "scalp"
PORT = int(os.environ.get("SCALP_PORT", "47321"))
HEALTH_TIMEOUT_S = float(os.environ.get("SCALP_VPS_HEALTH_TIMEOUT", "240"))
# ── AUDIT_FIXES_20261224 ── (DEF-250) after the boot steps, watch this long for a strategy that crashes at once
BOOT_SETTLE_S = float(os.environ.get("SCALP_VPS_BOOT_SETTLE", "15"))
KEEP_RELEASES = 2                        # current + previous
MAX_DOWNLOAD = 600 * 1024 * 1024
# ── VPS_PIN_BACKUP_20261208 ── where Min App Ver is read (as the app: HTTPS, then the plain port)
LICENSE_URLS = (os.environ["SCALP_LICENSE_SERVER"].split() if os.environ.get("SCALP_LICENSE_SERVER")
                else ["https://139-59-8-202.sslip.io:8443", "http://139.59.8.202:9100"])


class UpdateError(RuntimeError):
    pass


class SignatureError(UpdateError):
    pass


# ── paths ─────────────────────────────────────────────────────────────
def root_dir() -> Path:
    return Path(os.environ.get("SCALP_VPS_ROOT") or Path.home()).resolve()


def data_dir() -> Path:
    return root_dir() / ".scalp-app" / "vps"


def releases_dir() -> Path:
    return root_dir() / "releases"


def venvs_dir() -> Path:
    return root_dir() / "venvs"


def current_link() -> Path:
    return root_dir() / "current"


# ── small helpers ─────────────────────────────────────────────────────
def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        with open(data_dir() / "update.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


_STATUS: dict = {}


def status(state: str, message: str = "", **kw) -> None:
    """update-status.json — what the app's banner shows."""
    _STATUS.update(kw)
    _STATUS.update(state=state, message=message, updated_at=now_iso())
    if state in ("done", "failed", "rolled_back"):
        _STATUS["finished_at"] = now_iso()
    write_json_atomic(data_dir() / "update-status.json", _STATUS)
    log(f"{state}: {message}" if message else state)


def parse_version(v: str):
    v = (v or "").strip().lstrip("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", v):
        raise UpdateError(f"not a version: {v!r}")
    return tuple(int(x) for x in v.split("."))


def is_newer(a: str, b: str) -> bool:
    """a newer than b; unknown b → True."""
    try:
        return parse_version(a) > parse_version(b)
    except UpdateError:
        return True


# ── minisign / Tauri signature check ─────────────────────────────────
def _b64_text(s: str) -> str:
    """Tauri stores .sig / pubkey as base64 of the minisign text; accept both."""
    s = s.strip()
    if s.startswith("untrusted comment:"):
        return s
    try:
        out = base64.b64decode(s, validate=False).decode("utf-8")
    except Exception as e:
        raise SignatureError(f"unreadable signature/key text: {e}")
    if not out.startswith("untrusted comment:"):
        raise SignatureError("not a minisign signature/key")
    return out


def parse_pubkey(text: str):
    lines = [ln for ln in _b64_text(text).splitlines() if ln.strip()]
    raw = base64.b64decode(lines[1])
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise SignatureError("bad public key")
    return raw[2:10], raw[10:]                    # key id, ed25519 key


def verify_file(path: Path, sig_text: str, pubkey_text: str = PUBKEY_B64) -> str:
    """Raises SignatureError unless `path` carries a valid signature by the key.
    Returns the trusted comment."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key_id, pk = parse_pubkey(pubkey_text)
    lines = [ln for ln in _b64_text(sig_text).splitlines() if ln.strip()]
    if len(lines) < 4 or not lines[2].startswith("trusted comment: "):
        raise SignatureError("malformed signature")
    raw = base64.b64decode(lines[1])
    if len(raw) != 74:
        raise SignatureError("malformed signature")
    alg, sig_key_id, sig = raw[:2], raw[2:10], raw[10:]
    if sig_key_id != key_id:
        raise SignatureError("signed with a different key")
    if alg == b"ED":                                   # prehashed (Tauri 2)
        h = hashlib.blake2b(digest_size=64)
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        msg = h.digest()
    elif alg == b"Ed":
        msg = Path(path).read_bytes()
    else:
        raise SignatureError("unknown signature algorithm")
    trusted = lines[2][len("trusted comment: "):]
    key = Ed25519PublicKey.from_public_bytes(pk)
    try:
        key.verify(sig, msg)
        key.verify(base64.b64decode(lines[3]), sig + trusted.encode("utf-8"))
    except InvalidSignature:
        raise SignatureError("signature does not match the file")
    return trusted


# ── download ──────────────────────────────────────────────────────────
def _urlopen(url: str, timeout: float = 60):
    req = urllib.request.Request(url, headers={"User-Agent": "scalp-vps-updater"})
    return urllib.request.urlopen(req, timeout=timeout)


def manifest_url(version=None) -> str:
    if version:
        return f"{RELEASES_REPO}/download/v{str(version).lstrip('v')}/{MANIFEST_NAME}"
    return f"{RELEASES_REPO}/latest/download/{MANIFEST_NAME}"


def fetch_manifest(version=None) -> dict:
    with _urlopen(manifest_url(version), timeout=30) as r:
        m = json.loads(r.read(1 << 20))
    p = (m.get("platforms") or {}).get(PLATFORM) or {}
    if not m.get("version") or not p.get("url") or not p.get("signature"):
        raise UpdateError("release manifest is incomplete")
    if not p["url"].startswith(RELEASES_REPO + "/download/"):
        raise UpdateError(f"release URL outside {RELEASES_REPO}: {p['url']}")
    parse_version(m["version"])
    return {"version": m["version"].lstrip("v"), "url": p["url"], "signature": p["signature"]}


def fetch_min_version() -> str:
    """Min App Ver from the licence server. Raises UpdateError when it cannot be
    read or is not set: an install without --version then does nothing rather
    than fall back to the newest published release."""
    errs = []
    for base in LICENSE_URLS:
        try:
            with _urlopen(base.rstrip("/") + "/min_version", timeout=15) as r:
                mv = str(json.loads(r.read(1 << 16)).get("min_version") or "").strip().lstrip("v")
        except Exception as e:
            errs.append(f"{base}: {type(e).__name__}")
            continue
        if not mv:
            raise UpdateError("Min App Ver is not set on the licence server; pass --version V")
        parse_version(mv)
        return mv
    raise UpdateError("cannot read Min App Ver from the licence server (" + "; ".join(errs)
                      + "); try again, or pass --version V")


def download(url: str, dest: Path) -> None:
    done = 0
    with _urlopen(url, timeout=120) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        last = 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            done += len(chunk)
            if done > MAX_DOWNLOAD:
                raise UpdateError("download larger than expected")
            f.write(chunk)
            if total and time.time() - last > 2:
                last = time.time()
                status("downloading", f"Downloading… {done * 100 // total}%")


# ── unpack ────────────────────────────────────────────────────────────
def safe_extract(tar_path: Path, dest: Path) -> Path:
    """Extract a release tarball; refuse anything that would land outside dest.
    Returns the single top-level folder."""
    dest = dest.resolve()
    with tarfile.open(tar_path, "r:gz") as t:
        members = t.getmembers()
        tops = set()
        for m in members:
            name = m.name
            if name.startswith("/") or ".." in Path(name).parts:
                raise UpdateError(f"unsafe path in release: {name}")
            if m.issym() or m.islnk():
                raise UpdateError(f"links are not allowed in a release: {name}")
            if not (m.isfile() or m.isdir()):
                raise UpdateError(f"unexpected entry in release: {name}")
            tops.add(Path(name).parts[0])
        if len(tops) != 1:
            raise UpdateError("release must hold one top-level folder")
        for m in members:
            m.mode = (m.mode | 0o600) & 0o755 if m.isfile() else 0o755
            if hasattr(tarfile, "data_filter"):
                t.extract(m, dest, filter="data")
            else:
                t.extract(m, dest)
    return dest / tops.pop()


def release_version(rel: Path) -> str:
    meta = read_json(rel / "RELEASE.json", {}) or {}
    v = meta.get("version")
    stamp = rel / "backend" / "app" / "version_stamp.txt"
    if not v and stamp.exists():
        v = stamp.read_text().strip()
    parse_version(v or "")
    for need in ("backend/main.py", "backend/requirements.txt", "frontend/build/index.html"):
        if not (rel / need).exists():
            raise UpdateError(f"release is missing {need}")
    return v.lstrip("v")


# ── venv ──────────────────────────────────────────────────────────────
def find_python() -> str:
    p = os.environ.get("SCALP_VPS_PYTHON") or shutil.which("python3.10")
    if not p:
        raise UpdateError("python3.10 is not installed (run the installer again)")
    return p


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        tail = "\n".join(((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-15:])
        raise UpdateError(f"{' '.join(map(str, cmd[:4]))} failed:\n{tail}")
    return r


SMOKE_IMPORTS = os.environ.get("SCALP_VPS_SMOKE_IMPORTS",
                               "fastapi,uvicorn,pandas,kiteconnect,cryptography,httpx")


def ensure_venv(rel: Path) -> Path:
    """The venv for this release's requirements.txt — reused when unchanged."""
    py = find_python()
    req = (rel / "backend" / "requirements.txt").read_bytes()
    pyver = run([py, "-c", "import sys;print(sys.version.split()[0])"]).stdout.strip()
    key = hashlib.sha256(req + pyver.encode()).hexdigest()[:12]
    venv = venvs_dir() / key
    if (venv / ".complete").exists():
        log(f"venv {key} reused (requirements unchanged)")
        return venv
    if venv.exists():
        shutil.rmtree(venv)
    venvs_dir().mkdir(parents=True, exist_ok=True)
    status("installing", "Installing Python packages (a few minutes)…")
    run([py, "-m", "venv", str(venv)], timeout=300)
    vpy = str(venv / "bin" / "python")
    run([vpy, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-q",
         "-r", str(rel / "backend" / "requirements.txt")], timeout=1800)
    mods = [m for m in SMOKE_IMPORTS.split(",") if m.strip()]
    if mods:
        run([vpy, "-c", "import " + ",".join(mods)], timeout=300)
    (venv / ".complete").write_text(now_iso() + "\n")
    log(f"venv {key} built")
    return venv


# ── switch / restart / health ────────────────────────────────────────
def current_version():
    try:
        return current_link().resolve(strict=True).name
    except (OSError, RuntimeError):
        return None


def switch_to(version: str) -> None:
    target = releases_dir() / version
    if not target.is_dir():
        raise UpdateError(f"no release {version} on this server")
    tmp = root_dir() / ".current.tmp"
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    os.symlink(os.path.join("releases", version), tmp)
    os.replace(tmp, current_link())
    log(f"current -> releases/{version}")


def _systemctl(*args):
    return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=30)


def restart_app() -> None:
    """Stop the app's main process; systemd (Restart=always) starts current/.
    As root, a plain `systemctl restart` (the installer)."""
    hook = os.environ.get("SCALP_VPS_RESTART_CMD")      # tests
    if hook:
        subprocess.run(hook, shell=True, check=True)
        return
    if os.geteuid() == 0:
        r = _systemctl("restart", SERVICE)
        if r.returncode != 0:
            raise UpdateError(f"systemctl restart {SERVICE} failed: {r.stderr.strip()}")
        return
    r = _systemctl("show", "-p", "MainPID", "--value", SERVICE)
    pid = int((r.stdout or "0").strip() or 0)
    if pid <= 0:
        raise UpdateError(f"{SERVICE}.service is not running; start it with: sudo systemctl start {SERVICE}")
    os.kill(pid, signal.SIGTERM)
    log(f"stopped pid {pid}; systemd starts the new version")


def _get_json(url: str, timeout: float = 5):
    with _urlopen(url, timeout=timeout) as r:
        return json.loads(r.read(1 << 20))


def app_health(version: str) -> bool:
    base = f"http://127.0.0.1:{PORT}"
    try:
        h = _get_json(base + "/health")
        v = _get_json(base + "/system/version")
    except Exception:
        return False
    return h.get("status") == "ok" and (v.get("current_version") or "").lstrip("v") == version


# ── AUDIT_FIXES_20261224 BEGIN ── (DEF-250) /health says "ok" as soon as the app answers, also when a
# strategy or the scheduler did not start. The app lists those parts in /boot-status. A part that is OFF, not
# licensed or waiting for the broker login is not in that list, so on a healthy server it is empty.
# A failure counts against a new version only if the old one did not have it just before the update, and only
# if it is not the broker, the network, the disk or a busy database speaking.
OUTSIDE_RE = re.compile(r"^\w*(Connect|Disconnect|BrokenPipe|Timeout|TimedOut|Network|Token|SSL|Proxy|Protocol|MaxRetry|HTTPError|HTTPStatus"
                        r"|URLError|RequestE|NameResolution|gaierror|herror|IncompleteRead|ChunkedEncoding|BadStatusLine|WebSocket|JSONDecode)"
                        r"|^(Data|General|Permission|Order|Kite)Exception|^(Read|Write|OS|Permission|BlockingIO)Error\b"
                        r"|^(Operational|Database)Error: .*(locked|disk|unable to open)", re.S)


def boot_status():
    """The app's /boot-status, or None: an app without that page, or no answer."""
    if os.environ.get("SCALP_VPS_HEALTH_CMD"):           # tests: never ask the app's port
        return None
    try:
        b = _get_json(f"http://127.0.0.1:{PORT}/boot-status")
        return b if isinstance(b.get("failures"), list) else None
    except Exception:
        return None


def boot_failed(b) -> dict:
    """{part: error} from a /boot-status answer."""
    return {str(f.get("phase")): str(f.get("error")) for f in b["failures"] if isinstance(f, dict)}


def boot_baseline():
    """The parts that failed under the version running now, or None when that is not known (no list,
    still starting, not answering): then the new version is judged by /health alone, as before."""
    b = boot_status()
    return set(boot_failed(b)) if b and b.get("startup_complete") else None


def boot_faults(b, known) -> dict:
    """The failures that speak against the new version."""
    return {p: e for p, e in boot_failed(b).items() if p not in known and not OUTSIDE_RE.search(e)}
# ── AUDIT_FIXES_20261224 END ──


def wait_healthy(version: str, timeout=None, known=None) -> bool:
    check = os.environ.get("SCALP_VPS_HEALTH_CMD")      # tests
    timeout = HEALTH_TIMEOUT_S if timeout is None else timeout
    deadline = time.time() + timeout
    up, since, b = False, None, None                     # ── AUDIT_FIXES_20261224 ──
    time.sleep(min(3.0, timeout / 4))                    # the old process is still stopping
    while time.time() < deadline:
        if check:
            if subprocess.run(check, shell=True).returncode == 0:
                return True
        elif app_health(version):
            # ── AUDIT_FIXES_20261224 BEGIN ── (DEF-250) `known` = boot_baseline() of the old version
            if known is None:
                return True
            up, now = True, boot_status()
            since = None if now and not b else since     # the first list starts the watch
            b = now or b                                 # no answer this time: the last list stands and is asked for again
            faults = boot_faults(b, known) if b else {}
            if faults:
                log(f"v{version} answers, but did not start fully: "
                    + "; ".join(f"{p} ({e[:160]})" for p, e in faults.items()))
                return False
            if b is None or b.get("startup_complete"):
                since = since or time.time()
                if time.time() - since >= BOOT_SETTLE_S and (now or not b):
                    break
            # ── AUDIT_FIXES_20261224 END ──
        time.sleep(min(3.0, max(0.2, timeout / 10)))
    if up and b and b["failures"]:                       # ── AUDIT_FIXES_20261224 ──
        log(f"not counted against v{version} (the old version had it too, or the cause is outside the app): "
            + "; ".join(f"{p} ({e[:160]})" for p, e in boot_failed(b).items()))
    return up


# ── state (previous version) and pruning ─────────────────────────────
def state_path() -> Path:
    return data_dir() / "update-state.json"


def prune() -> None:
    st = read_json(state_path(), {}) or {}
    keep = {current_version(), st.get("previous")} - {None}
    rels = sorted((p for p in releases_dir().iterdir() if p.is_dir() and not p.name.startswith(".")),
                  key=lambda p: p.stat().st_mtime, reverse=True) if releases_dir().exists() else []
    for p in rels:
        if p.name in keep or len(keep) < KEEP_RELEASES:
            keep.add(p.name)
            continue
        shutil.rmtree(p, ignore_errors=True)
        log(f"removed old release {p.name}")
    used = set()
    for name in keep:
        v = releases_dir() / name / "venv"
        if v.is_symlink():
            used.add(Path(os.readlink(v)).name)
    if venvs_dir().exists():
        for v in venvs_dir().iterdir():
            if v.name not in used:
                shutil.rmtree(v, ignore_errors=True)
                log(f"removed unused venv {v.name}")
    if releases_dir().exists():
        for p in list(releases_dir().glob(".staging-*")) + list(releases_dir().glob(".replaced-*")):
            shutil.rmtree(p, ignore_errors=True)


# ── the install ──────────────────────────────────────────────────────
class Lock:
    def __enter__(self):
        root_dir().mkdir(parents=True, exist_ok=True)
        self.f = open(root_dir() / ".update.lock", "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise UpdateError("another update is already running")
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def install(version=None, tarball=None, sig=None, pubkey=None, restart=True, force=False) -> str:
    """Returns the version now running. Raises UpdateError on failure (after a roll-back)."""
    pubkey = pubkey or PUBKEY_B64
    before = current_version()
    _STATUS.clear()
    status("starting", "Checking for the release…", from_version=before, to_version=version,
           started_at=now_iso())
    work = Path(tempfile.mkdtemp(prefix="scalp-update-"))
    try:
        if tarball:
            tar = Path(tarball)
            sig_text = Path(sig).read_text()
        else:
            pinned = not version
            if pinned:                       # VPS_PIN_BACKUP_20261208: the Min App Ver release
                mv = fetch_min_version()
                if before and not is_newer(mv, before):
                    status("done", f"v{before} is at or above Min App Ver (v{mv}); nothing to install.",
                           to_version=before)
                    return before
                version = mv
                log(f"Min App Ver: v{mv}")
            m = fetch_manifest(version)
            if pinned and before and not is_newer(m["version"], before):
                status("done", f"the Min App Ver release carries v{m['version']} for this server; "
                               f"v{before} stays.", to_version=before)
                return before
            version = m["version"]
            if before == version and not force:
                status("done", f"Already on v{version}.", to_version=version)
                return version
            status("downloading", f"Downloading v{version}…", to_version=version)
            tar = work / Path(m["url"]).name
            download(m["url"], tar)
            sig_text = m["signature"]
        status("verifying", "Checking the signature…")
        verify_file(tar, sig_text, pubkey)
        status("installing", "Unpacking…")
        releases_dir().mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=str(releases_dir())))
        top = safe_extract(tar, staging)
        new = release_version(top)
        _STATUS["to_version"] = new
        if version and new != str(version).lstrip("v"):
            raise UpdateError(f"the file holds v{new}, not v{version}")
        if before == new and not force:
            shutil.rmtree(staging, ignore_errors=True)
            status("done", f"Already on v{new}.")
            return new
        final = releases_dir() / new
        if final.exists():
            if before == new:                       # --force on the running version
                old = releases_dir() / f".replaced-{new}-{int(time.time())}"
                os.rename(final, old)
            else:
                shutil.rmtree(final)
        os.rename(top, final)
        shutil.rmtree(staging, ignore_errors=True)
        venv = ensure_venv(final)
        link = final / "venv"
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(os.path.relpath(venv, final), link)
        st = read_json(state_path(), {}) or {}
        prev_before = st.get("previous")
        if before and before != new:
            st["previous"] = before
        st["current"] = new
        # ── AUDIT_FIXES_20261224 ── (DEF-250) what already fails on the running version, asked before it stops
        known = boot_baseline() if restart and before and before != new else None
        status("switching", f"Switching to v{new}…")
        switch_to(new)
        write_json_atomic(state_path(), st)
        if not restart:
            status("done", f"v{new} installed (not restarted).")
            prune()
            return new
        status("restarting", f"Restarting the app on v{new}…")
        restart_app()
        if wait_healthy(new, known=known):               # ── AUDIT_FIXES_20261224 ── known
            status("done", f"Now running v{new}.")
            prune()
            return new
        # ── roll back ──
        if before and (releases_dir() / before).is_dir() and before != new:
            log(f"v{new} did not come up healthy — rolling back to v{before}")
            switch_to(before)
            st.update(current=before, previous=prev_before)   # the broken one is not a roll-back target
            write_json_atomic(state_path(), st)
            restart_app()
            ok = wait_healthy(before)
            status("rolled_back",
                   f"v{new} did not start properly, so the app went back to v{before}"
                   + ("" if ok else " (which is not answering either — check the server)") + ".")
            raise UpdateError(f"v{new} unhealthy; rolled back to v{before}")
        status("failed", f"v{new} did not start properly and there is no previous version to go back to.")
        raise UpdateError(f"v{new} unhealthy")
    except UpdateError as e:
        if _STATUS.get("state") not in ("rolled_back", "failed"):
            status("failed", str(e).splitlines()[0][:300] + " Nothing was changed.")
        raise
    except Exception as e:
        status("failed", f"Unexpected error: {e!r}. Nothing was changed.")
        raise UpdateError(repr(e))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def rollback(restart=True) -> str:
    st = read_json(state_path(), {}) or {}
    prev, cur = st.get("previous"), current_version()
    if not prev or not (releases_dir() / prev).is_dir():
        raise UpdateError("there is no previous version on this server")
    _STATUS.clear()
    status("switching", f"Going back to v{prev}…", from_version=cur, to_version=prev, started_at=now_iso())
    switch_to(prev)
    st.update(current=prev, previous=cur)
    write_json_atomic(state_path(), st)
    if restart:
        restart_app()
        if not wait_healthy(prev):
            status("failed", f"v{prev} is not answering after the roll-back — check the server.")
            raise UpdateError("unhealthy after rollback")
    status("done", f"Now running v{prev}.")
    return prev


def serve_request() -> int:
    """scalp-updater.service: one request from the app (update-request.json)."""
    req_path = data_dir() / "update-request.json"
    req = read_json(req_path, None)
    try:
        req_path.unlink()
    except FileNotFoundError:
        pass
    if req is None:
        log("serve-request: no request file")
        return 0
    # ── REMOTE_UPDATE_20261216 ── (TD-255) {"action": "rollback"} from the Fleet portal / Telegram
    if str(req.get("action") or "update") == "rollback":
        log(f"roll-back requested by {req.get('by') or 'the app'} (at {req.get('requested_at')})")
        try:
            rollback(restart=True)
            return 0
        except UpdateError as e:
            status("failed", f"Roll-back failed: {e}")
            log(f"roll-back failed: {e}")
            return 1
    v = req.get("version") or None
    log(f"update requested from the app: {v or 'Min App Ver'} (at {req.get('requested_at')})")
    try:
        install(version=v)
        return 0
    except UpdateError as e:
        log(f"update failed: {e}")
        return 1


# ── CLI ──────────────────────────────────────────────────────────────
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scalp-update", description="Scalp Terminal VPS updater")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("check")
    sub.add_parser("status")
    sub.add_parser("serve-request")
    i = sub.add_parser("install")
    i.add_argument("--version")
    i.add_argument("--tarball")
    i.add_argument("--sig")
    i.add_argument("--pubkey", help="public key file (testing a self-signed build)")
    i.add_argument("--no-restart", action="store_true")
    i.add_argument("--force", action="store_true")
    r = sub.add_parser("rollback")
    r.add_argument("--no-restart", action="store_true")
    w = sub.add_parser("wait-healthy")
    w.add_argument("--version")
    w.add_argument("--timeout", type=float, default=None)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            cur = current_version()
            mv = fetch_min_version()
            try:
                newest = fetch_manifest()["version"]
            except Exception:
                newest = None
            print(json.dumps({"current": cur, "min_app_ver": mv, "newest_published": newest,
                              "update_available": is_newer(mv, cur or "")}))
            return 0
        if a.cmd == "status":
            print(json.dumps(read_json(data_dir() / "update-status.json", {}), indent=2))
            return 0
        if a.cmd == "serve-request":
            with Lock():
                return serve_request()
        if a.cmd == "install":
            if bool(a.tarball) != bool(a.sig):
                ap.error("--tarball and --sig go together")
            pub = Path(a.pubkey).read_text() if a.pubkey else None
            with Lock():
                v = install(version=a.version, tarball=a.tarball, sig=a.sig, pubkey=pub,
                            restart=not a.no_restart, force=a.force)
            print(f"running v{v}" if not a.no_restart else f"installed v{v}")
            return 0
        if a.cmd == "rollback":
            with Lock():
                print(f"running v{rollback(restart=not a.no_restart)}")
            return 0
        if a.cmd == "wait-healthy":
            v = (a.version or current_version() or "").lstrip("v")
            ok = wait_healthy(v, timeout=a.timeout)
            print("healthy" if ok else "NOT healthy")
            return 0 if ok else 1
        ap.print_help()
        return 2
    except UpdateError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
