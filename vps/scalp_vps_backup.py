#!/usr/bin/env python3
# vps/scalp_vps_backup.py — ── VPS_PIN_BACKUP_20261208 ── (TD-174)
#                           ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) slim copy uploaded to the licence droplet
#                           ── VPS_LOG_UPLOAD_20261215 ── (TD-234) day logs sent to the licence droplet
#                           ── BACKUPS_20261224 ── (DEF-255) the slim copy leaves login files out at any depth
"""
Nightly backup of the app's data on a VPS (scalp-backup.timer, 16:30 IST, after
the market closes; a missed run catches up at boot).

Copies ROOT/.scalp-app (trades, positions, strategy settings, licence, Kite
login, logs) without backtest/ (market-data recordings: hundreds of MB, not
needed to trade) into ROOT/backups/scalp-data-<YYYYmmdd-HHMMSS>.tar.gz. SQLite
databases go through SQLite's own online backup, so a copy taken while the app
runs is consistent, and each copy is checked (quick_check). Keeps the newest
KEEP archives. Runs as the `scalp` user with the system python3 (stdlib only).
ROOT = /home/scalp (SCALP_VPS_ROOT overrides).

Off-server copy (VPS_OFFSITE_BACKUP_20261208): after each run a SLIM copy goes
to the licence droplet (POST /backup/upload, HTTPS, the licence key and this
machine's id). Slim = an allow-list (OFFSITE_DIRS / OFFSITE_FILES): trades,
positions, strategy and app settings, the licence. Never broker credentials
(zerodha/, angelone/, relay_config.json, telegram_config.json, and the login
files inside allowed folders: SECRET-LIST below), logs, captures or instrument
history. The droplet keeps the latest and a weekly copy per
licence. An upload that fails leaves the local backup in place and is recorded
in backup-status.json ("offsite"); the droplet alerts the admin after 36 h
without one. SCALP_BACKUP_OFFSITE=0 turns it off.

Day logs (VPS_LOG_UPLOAD_20261215, TD-234): after the copy, the app's day logs
(logs/YYYY-MM-DD.log, PAPER activity included) of the last 3 days that changed
since they were last sent go to the droplet (POST /logs/upload, gzip), token-shaped
values replaced by <hidden> first. The droplet keeps 14 days. Recorded as "logs"
in backup-status.json; SCALP_LOG_UPLOAD=0 turns it off.

  scalp-backup run      make one now (and upload the slim copy)
  scalp-backup upload   upload the slim copy of the newest local backup again
  scalp-backup logs     send the day logs that changed since they were last sent
  scalp-backup list     the archives, newest first
  scalp-backup status   the last run (also in ROOT/.scalp-app/vps/backup-status.json)

Restore (docs/VPS_MODE.md, "Backups"): stop the app, move .scalp-app aside,
`tar -xzf <archive> -C /home/scalp` (the archive holds .scalp-app/), move
backtest/ back, start the app.
"""
from __future__ import annotations

import argparse
import fcntl
import gzip   # VPS_LOG_UPLOAD_20261215
import hashlib
import json
import os
import re   # VPS_LOG_UPLOAD_20261215
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

FENCE = "VPS_PIN_BACKUP_20261208"
KEEP = int(os.environ.get("SCALP_BACKUP_KEEP", "14"))
# recordings; rebuilt from the market. ── BACKUPS_20261224 ── and a desktop's own backups, when its folder was moved here
EXCLUDE_TOP = {"backtest", "backups", "server_backups"}
SKIP_SUFFIXES = ("-wal", "-shm", "-journal")     # covered by SQLite's backup
SQLITE_MAGIC = b"SQLite format 3\x00"
PREFIX = "scalp-data-"
MIN_FREE = 500 * 1024 * 1024
# ── VPS_OFFSITE_BACKUP_20261208 ── what the droplet copy may hold (allow-list)
OFFSITE_URL = os.environ.get("SCALP_BACKUP_SERVER", "https://139-59-8-202.sslip.io:8443").rstrip("/")
OFFSITE_DIRS = {"data", "state", "strategies", "config", "recon", "slippage", "license", "trade_intents", "exports"}
OFFSITE_FILES = {"app_settings.json", "global_config.json", "strategy_config.json", "VERSION"}
NEVER_OFFSITE = {"zerodha", "angelone", "relay_config.json", "telegram_config.json"}
# ── BACKUPS_20261224 ── (DEF-255) login files at any depth. The one list is backend/app/utils/secret_files.py; this
# script runs without the app, so it carries a copy (held to it by app/utils/test_secret_files.py).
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
OFFSITE_TRIES = 3
OFFSITE_RETRY_S = float(os.environ.get("SCALP_BACKUP_RETRY_S", "60"))


class BackupError(RuntimeError):
    pass


def root_dir() -> Path:
    return Path(os.environ.get("SCALP_VPS_ROOT") or Path.home()).resolve()


def app_dir() -> Path:
    return root_dir() / ".scalp-app"


def backups_dir() -> Path:
    return root_dir() / "backups"


def vps_dir() -> Path:
    return app_dir() / "vps"


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        vps_dir().mkdir(parents=True, exist_ok=True)
        with open(vps_dir() / "backup.log", "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def write_status(obj: dict) -> None:
    vps_dir().mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="backup-status.", dir=str(vps_dir()))
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, vps_dir() / "backup-status.json")


def is_sqlite(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(16) == SQLITE_MAGIC
    except OSError:
        return False


def copy_sqlite(src: Path, dst: Path) -> None:
    s = sqlite3.connect(str(src), timeout=30)
    try:
        d = sqlite3.connect(str(dst))
        try:
            s.backup(d)
            ok = d.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            d.close()
    finally:
        s.close()
    if ok != "ok":
        raise BackupError(f"{src.name}: the copy fails SQLite's check ({ok})")


def _tree_size(src: Path) -> int:
    n = 0
    for dp, dns, fns in os.walk(src):
        if Path(dp) == src:
            dns[:] = [d for d in dns if d not in EXCLUDE_TOP]
        for fn in fns:
            try:
                n += (Path(dp) / fn).lstat().st_size
            except OSError:
                pass
    return n


def archives() -> list[Path]:
    d = backups_dir()
    if not d.is_dir():
        return []
    return sorted((p for p in d.glob(PREFIX + "*.tar.gz") if p.is_file()), key=_order, reverse=True)


def _order(p: Path):
    """scalp-data-<date>-<time>[-n].tar.gz → (date, time, n): -2 comes after the first of that second."""
    parts = p.name[len(PREFIX):-len(".tar.gz")].split("-")
    n = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
    return (parts[0], parts[1] if len(parts) > 1 else "", n)


def prune(keep: int = KEEP) -> list[str]:
    gone = []
    for p in archives()[keep:]:
        p.unlink()
        gone.append(p.name)
    for p in list(backups_dir().glob(".tmp-*")) + list(backups_dir().glob(".stage-*")):
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink()
    return gone


def run_backup(now: float | None = None) -> Path:
    src = app_dir()
    if not src.is_dir():
        raise BackupError(f"no app data at {src}")
    dest = backups_dir()
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)
    need = max(MIN_FREE, 3 * _tree_size(src))
    free = shutil.disk_usage(dest).free
    if free < need:
        raise BackupError(f"not enough free disk ({free >> 20} MB free, {need >> 20} MB needed)")
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(now))
    name, n = f"{PREFIX}{stamp}.tar.gz", 1
    while (dest / name).exists():                    # two runs in one second: keep both
        n += 1
        name = f"{PREFIX}{stamp}-{n}.tar.gz"
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=str(dest)))
    n_files = n_db = 0
    try:
        top = stage / ".scalp-app"
        for dp, dns, fns in os.walk(src):
            here = Path(dp)
            rel = here.relative_to(src)
            if here == src:
                dns[:] = [d for d in dns if d not in EXCLUDE_TOP]
            dns[:] = [d for d in dns if not (here / d).is_symlink()]
            (top / rel).mkdir(parents=True, exist_ok=True)
            for fn in fns:
                p = here / fn
                if fn.endswith(SKIP_SUFFIXES) or p.is_symlink() or not p.is_file():
                    continue
                if rel == Path("vps") and fn.startswith("backup-status."):
                    continue
                try:
                    if is_sqlite(p):
                        copy_sqlite(p, top / rel / fn)
                        n_db += 1
                    else:
                        shutil.copy2(p, top / rel / fn)
                except FileNotFoundError:
                    continue                        # removed while we walked
                n_files += 1
        tmp = dest / f".tmp-{name}"
        with tarfile.open(tmp, "w:gz") as t:
            t.add(top, arcname=".scalp-app")
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest / name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    final = dest / name
    gone = prune()
    size = final.stat().st_size
    write_status({"state": "ok", "file": str(final), "size_bytes": size, "files": n_files,
                  "databases": n_db, "kept": len(archives()), "removed": gone,
                  "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    log(f"backup ok: {final.name} ({size >> 10} KB, {n_files} files, {n_db} databases); "
        f"{len(archives())} kept" + (f", removed {', '.join(gone)}" if gone else ""))
    return final


# ── VPS_OFFSITE_BACKUP_20261208: the slim copy for the licence droplet ──
def keep_offsite(name: str) -> bool:
    parts = Path(name).parts
    if not parts or parts[0] != ".scalp-app" or ".." in parts:
        return False
    if len(parts) == 1:
        return True
    top, leaf = parts[1], parts[-1]
    if top in NEVER_OFFSITE:
        return False
    if secret_part("/".join(parts[1:])) or leaf.endswith(".tmp"):   # ── BACKUPS_20261224 ── (DEF-255) .tmp: half-written
        return False
    if ".bak" in leaf or leaf.endswith(".backup"):
        return False
    if top in OFFSITE_DIRS:
        return not (top == "state" and len(parts) > 2 and parts[2] == "instruments_history")
    return len(parts) == 2 and (top in OFFSITE_FILES or top.endswith(".db"))


def make_slim(local: Path, out: Path) -> int:
    """Copy the allowed members of a local backup into `out`. Returns the file count."""
    n = 0
    with tarfile.open(local, "r:gz") as src, tarfile.open(out, "w:gz") as dst:
        for m in src:
            if not keep_offsite(m.name) or not (m.isfile() or m.isdir()):
                continue
            if m.isfile():
                dst.addfile(m, src.extractfile(m))
                n += 1
            else:
                dst.addfile(m)
    os.chmod(out, 0o600)
    return n


def machine_id() -> str:
    """The id the licence is bound to on this machine (app.license.machine_id.hardware_id)."""
    try:
        u = Path(os.environ.get("SCALP_MACHINE_ID_FILE", "/etc/machine-id")).read_text().strip().lower()
        if len(u) >= 16:
            import platform
            return hashlib.sha256(f"scalp-mid-v2|{platform.system()}|{u}".encode("utf-8")).hexdigest()
    except OSError:
        pass
    try:
        return (app_dir() / "license" / "hardware_id.txt").read_text().strip()
    except OSError:
        return ""


def _post(url: str, path: Path, headers: dict) -> dict:
    size = path.stat().st_size
    with open(path, "rb") as f:
        req = urllib.request.Request(url, data=f, method="POST", headers={
            **headers, "Content-Type": "application/gzip", "Content-Length": str(size),
            "User-Agent": "scalp-vps-backup"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read(1 << 16) or b"{}")
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read(1 << 16) or b"{}")
            except Exception:
                body = {}
            raise BackupError(f"HTTP {e.code}: {body.get('error') or body.get('message') or e.reason}")


post = _post                                        # test seam


def upload_offsite(local: Path) -> dict:
    """Upload the slim copy of `local`. Returns the 'offsite' status; never raises."""
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if os.environ.get("SCALP_BACKUP_OFFSITE", "1") == "0":
        return {"state": "off", "at": at}
    try:
        key = (app_dir() / "license" / "license_key.txt").read_text().strip()
    except OSError:
        key = ""
    mid = machine_id()
    if not key or not mid:
        log("off-server copy skipped: no licence key or machine id on this server")
        return {"state": "skipped", "message": "no licence key or machine id", "at": at}
    if not OFFSITE_URL.startswith("https://"):
        return {"state": "failed", "message": "the backup server must be HTTPS", "at": at}
    slim = backups_dir() / f".tmp-offsite-{local.name}"
    err = ""
    try:
        files = make_slim(local, slim)
        size = slim.stat().st_size
        for i in range(OFFSITE_TRIES):
            try:
                out = post(OFFSITE_URL + "/backup/upload", slim,
                           {"X-Scalp-Key": key, "X-Scalp-Machine": mid})
                log(f"off-server copy ok: {size >> 10} KB, {files} files")
                return {"state": "ok", "size_bytes": size, "files": files, "at": at,
                        "weekly_at": out.get("weekly_at")}
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:300]
                log(f"off-server copy try {i + 1}/{OFFSITE_TRIES} failed: {err}")
                if isinstance(e, BackupError) and str(e).startswith(("HTTP 400", "HTTP 403", "HTTP 413")):
                    break                                   # refused: trying again will not help
                if i + 1 < OFFSITE_TRIES:
                    time.sleep(OFFSITE_RETRY_S * (i + 1))
    except Exception as e:
        err = f"{type(e).__name__}: {e}"[:300]
        log(f"off-server copy failed: {err}")
    finally:
        slim.unlink(missing_ok=True)
    return {"state": "failed", "message": err, "at": at}


def _record_offsite(off: dict) -> None:
    try:
        st = json.loads((vps_dir() / "backup-status.json").read_text())
    except Exception:
        st = {}
    st["offsite"] = off
    write_status(st)


# ── VPS_LOG_UPLOAD_20261215: the day logs for the droplet (TD-234) ──
# Each run sends the app's day logs (logs/YYYY-MM-DD.log, PAPER activity included)
# of the last LOG_LOOKBACK days whose size changed since they were last sent: the
# 16:30 run sends today so far, the next run the rest of it. Token-shaped strings
# are replaced by <hidden> first. The droplet keeps 14 days per licence.
LOG_LOOKBACK = 3
LOG_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.log$")
_HIDE = [
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<hidden>"),                    # Telegram bot token (also inside .../bot<token>/)
    (re.compile(r"\bSCLP(?:-[A-Z0-9]{4}){3,}\b"), "<licence>"),                          # licence key
    (re.compile(r"(?i)\b(authorization|x-scalp-key|x-admin-secret)(\"?\s*[:=]\s*\"?)[^\"\r\n,}]+"), r"\1\2<hidden>"),
    (re.compile(r"(?i)\b(access_token|request_token|refresh_token|public_token|enctoken|api_secret|api_key|"
                r"bot_token|password|passwd|totp|secret|license_key)(\"?'?\s*[:=]\s*[\"']?)[^\s\"',&}\]]{4,}"),
     r"\1\2<hidden>"),
]


def scrub(line: str) -> tuple[str, int]:
    n = 0
    for rx, rep in _HIDE:
        line, k = rx.subn(rep, line)
        n += k
    return line, n


def _log_sent_path() -> Path:
    return vps_dir() / "log-upload.json"


def upload_logs(now: float | None = None) -> dict:
    """Send the changed day logs to the droplet. Returns the 'logs' status; never raises."""
    now = time.time() if now is None else now
    at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if os.environ.get("SCALP_LOG_UPLOAD", "1") == "0" or os.environ.get("SCALP_BACKUP_OFFSITE", "1") == "0":
        return {"state": "off", "at": at}
    try:
        key = (app_dir() / "license" / "license_key.txt").read_text().strip()
    except OSError:
        key = ""
    mid = machine_id()
    if not key or not mid:
        return {"state": "skipped", "message": "no licence key or machine id", "at": at}
    if not OFFSITE_URL.startswith("https://"):
        return {"state": "failed", "message": "the server must be HTTPS", "at": at}
    try:
        sent_before = json.loads(_log_sent_path().read_text())
    except Exception:
        sent_before = {}
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    oldest = time.strftime("%Y-%m-%d", time.localtime(now - (LOG_LOOKBACK - 1) * 86400))
    todo = []
    for p in sorted((app_dir() / "logs").glob("*.log")):
        m = LOG_DAY_RE.match(p.name)
        if m and oldest <= m.group(1) <= today and p.is_file():
            size = p.stat().st_size
            if size and sent_before.get(m.group(1)) != size:
                todo.append((m.group(1), p, size))
    sent, failed, hidden = [], {}, 0
    for day, p, size in todo:
        tmp = backups_dir() / f".tmp-log-{day}.gz"
        try:
            backups_dir().mkdir(parents=True, exist_ok=True)
            n_hidden = 0
            with open(p, "r", encoding="utf-8", errors="replace") as src, \
                    gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as dst:
                read = 0
                for line in src:
                    read += len(line.encode("utf-8", "replace"))
                    line, k = scrub(line)
                    n_hidden += k
                    dst.write(line)
                    if read >= size:
                        break                          # the app may still be writing: stop at the size seen
            os.chmod(tmp, 0o600)
            err = ""
            for i in range(2):
                try:
                    post(OFFSITE_URL + "/logs/upload", tmp,
                         {"X-Scalp-Key": key, "X-Scalp-Machine": mid, "X-Scalp-Day": day})
                    err = ""
                    break
                except Exception as e:
                    err = f"{type(e).__name__}: {e}"[:200]
                    if isinstance(e, BackupError) and str(e).startswith(("HTTP 400", "HTTP 403", "HTTP 413")):
                        break
                    if i == 0:
                        time.sleep(OFFSITE_RETRY_S)
            if err:
                failed[day] = err
                log(f"day log {day} not sent: {err}")
            else:
                sent.append(day)
                sent_before[day] = size
                hidden += n_hidden
        except Exception as e:
            failed[day] = f"{type(e).__name__}: {e}"[:200]
            log(f"day log {day} not sent: {failed[day]}")
        finally:
            tmp.unlink(missing_ok=True)
    try:
        vps_dir().mkdir(parents=True, exist_ok=True)
        keep = {d: s for d, s in sent_before.items() if d >= oldest}
        _log_sent_path().write_text(json.dumps(keep, indent=1, sort_keys=True))
    except OSError:
        pass
    if sent:
        log(f"day logs sent: {', '.join(sent)}" + (f" ({hidden} secret-looking values hidden)" if hidden else ""))
    state = "failed" if failed and not sent else ("partial" if failed else "ok")
    out = {"state": state, "sent": sent, "at": at}
    if failed:
        out["failed"] = failed
    if hidden:
        out["hidden"] = hidden
    return out


def _record_logs(res: dict) -> None:
    try:
        st = json.loads((vps_dir() / "backup-status.json").read_text())
    except Exception:
        st = {}
    st["logs"] = res
    write_status(st)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scalp-backup", description="Scalp Terminal VPS data backup")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("run")
    sub.add_parser("upload")
    sub.add_parser("logs")       # VPS_LOG_UPLOAD_20261215
    sub.add_parser("list")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        try:
            backups_dir().mkdir(parents=True, exist_ok=True)
            with open(backups_dir() / ".lock", "w") as lk:
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    raise BackupError("another backup is already running")
                final = run_backup()
                _record_offsite(upload_offsite(final))   # VPS_OFFSITE_BACKUP_20261208
                _record_logs(upload_logs())              # VPS_LOG_UPLOAD_20261215
            return 0
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:400]
            try:
                write_status({"state": "failed", "message": msg, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            except OSError:
                pass
            log(f"backup FAILED: {msg}")
            return 1
    if a.cmd == "upload":
        arcs = archives()
        if not arcs:
            print("no local backup yet: scalp-backup run")
            return 1
        off = upload_offsite(arcs[0])
        _record_offsite(off)
        print(json.dumps(off))
        return 0 if off["state"] in ("ok", "off") else 1
    if a.cmd == "logs":                                   # VPS_LOG_UPLOAD_20261215
        res = upload_logs()
        _record_logs(res)
        print(json.dumps(res))
        return 0 if res["state"] in ("ok", "off") else 1
    if a.cmd == "list":
        for p in archives():
            st = p.stat()
            print(f"{p.name}  {st.st_size >> 10:>8} KB  {time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")
        return 0
    if a.cmd == "status":
        try:
            print((vps_dir() / "backup-status.json").read_text())
        except OSError:
            print("{}")
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
