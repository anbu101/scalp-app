#!/usr/bin/env python3
# vps/scalp_vps_backup.py — ── VPS_PIN_BACKUP_20261208 ── (TD-174)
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

  scalp-backup run      make one now
  scalp-backup list     the archives, newest first
  scalp-backup status   the last run (also in ROOT/.scalp-app/vps/backup-status.json)

Restore (docs/VPS_MODE.md, "Backups"): stop the app, move .scalp-app aside,
`tar -xzf <archive> -C /home/scalp` (the archive holds .scalp-app/), move
backtest/ back, start the app.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
from pathlib import Path

FENCE = "VPS_PIN_BACKUP_20261208"
KEEP = int(os.environ.get("SCALP_BACKUP_KEEP", "14"))
EXCLUDE_TOP = {"backtest"}                       # recordings; rebuilt from the market
SKIP_SUFFIXES = ("-wal", "-shm", "-journal")     # covered by SQLite's backup
SQLITE_MAGIC = b"SQLite format 3\x00"
PREFIX = "scalp-data-"
MIN_FREE = 500 * 1024 * 1024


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
    return sorted((p for p in d.glob(PREFIX + "*.tar.gz") if p.is_file()), key=lambda p: p.name, reverse=True)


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
    name = f"{PREFIX}{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}.tar.gz"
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="scalp-backup", description="Scalp Terminal VPS data backup")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("run")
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
                run_backup()
            return 0
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"[:400]
            try:
                write_status({"state": "failed", "message": msg, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
            except OSError:
                pass
            log(f"backup FAILED: {msg}")
            return 1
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
