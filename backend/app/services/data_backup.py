# backend/app/services/data_backup.py
#
# ── BACKUPS_20261224 ── (TD-344) this computer's own daily backup of the trade history and the settings.
# ============================================================================
# A desktop install (Mac, Windows) had no backup at all: a lost disk or a damaged ~/.scalp-app/data/app.db took
# every trade with it. A VPS makes its own (vps/scalp_vps_backup.py), so this module does nothing there.
#
# WHEN   once a day, the first chance after 16:00 IST; when the app was closed then, at the next start. Never between
#        09:00 and 16:00 on a trading day, "Back up now" included. The app's scheduler looks every 10 minutes; the
#        work runs on its own thread and takes seconds.
# WHAT   KEEP_DIRS / KEEP_FILES: the trade tables (data/app.db), positions and strategy state, strategy and app
#        settings, slippage, reconciliation, exports. Every database goes through SQLite's own backup, so the copy is
#        whole while the app writes. The candle tables are emptied in the copy: the app keeps only a few days of them
#        and fetches them again (a 266 MB database gives a 1.5 MB backup).
# NEVER  a login, token or API key (app/utils/secret_files.py), the licence, the backtest database, recordings,
#        captures, logs, the daily contract lists.
# WHERE  ~/.scalp-app/backups/scalp-backup-YYYY-MM-DD.tar.gz, one a day, the newest 14 kept. Written under a temp
#        name, read back and checked (SQLite integrity_check, row counts), and only then renamed and an old one
#        removed. A second copy in a folder the user picks (iCloud Drive, Google Drive, a USB disk) is off until
#        switched on (Connections page). Nothing is sent to any server.
# DISK   a backup that would leave less than RESERVE free is not made, and the user is told.
# ALERT  bell and Telegram: no good backup for 3 days, a full disk, a backups folder that cannot be written, a database
#        that fails its check.
#
# Restore: docs/BACKUPS.md, scripts/restore_backup.py (restore() below).
#
# The thread keeps its normal priority on purpose: a low-priority thread that holds Python's lock would make the
# trading threads wait for it. The heavy steps (SQLite, gzip, disk) run without that lock, and it pauses between files.
# ============================================================================
from __future__ import annotations

import hashlib
import html
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import tarfile
import tempfile
import threading
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from app.utils import app_paths, market_hours
from app.utils.secret_files import secret_part

FENCE = "BACKUPS_20261224"
KEEP = 14
RESERVE = 3 * 1024 ** 3                 # free disk left after a backup
MAX_FILE = 100 * 1024 ** 2              # a bigger file that is not a database is left out (and named)
OVERDUE_S = 3 * 86400
RETRY_S = 3600                          # after a failed try
QUIET_FROM, QUIET_TO = dtime(9, 0), dtime(16, 0)
CHECK_EVERY_MIN, FIRST_LOOK_S = 10, 120   # the scheduler's look; the first one 2 minutes after the app starts
SECOND_WAIT_S = 120                     # the second folder may be on a disk that never answers

KEEP_DIRS = ("data", "state", "strategies", "config", "recon", "slippage", "trade_intents", "exports", "risk")
KEEP_FILES = ("app_settings.json", "global_config.json", "strategy_config.json", "VERSION")
# instance_id is this machine's own order tag; monitor_outbox.db holds messages the Fleet Monitor already has
SKIP_NAMES = (".ds_store", "instance_id", "instruments.csv", "monitor_outbox.db", "backtest.db", "crypto_backtest.db")
SKIP_UNDER = ("state/instruments_history/", "state/logs/")
WAL_SUFFIXES = ("-wal", "-shm", "-journal")
CANDLE_TABLES = ("market_timeline", "ha_candles", "futures_candles")     # housekeeping.py keeps a few days of these
MAIN_DB = "data/app.db"
INFO = "backup-info.json"
SQLITE_MAGIC = b"SQLite format 3\x00"
NAME_RE = re.compile(r"^scalp-backup-(\d{4}-\d{2}-\d{2})\.tar\.gz$")
SECOND_NAME = "Scalp Terminal backups"
APP_PORT = 47321


class BackupError(RuntimeError):
    def __init__(self, msg: str, kind: str = ""):
        super().__init__(msg)
        self.kind = kind                # "disk" | "corrupt" are told at once; anything else after 3 days


class NotNow(BackupError):
    """Market hours, or a backup is already running."""


_LOCK = threading.Lock()                # one backup at a time
_STATE_LOCK = threading.Lock()
_UNSAVED: dict = {}                     # the state, while its file cannot be written (full disk, no access)
_SECOND: Dict[str, threading.Thread] = {}   # second folder -> the last copy into it


# ── places and clock (tests replace these) ───────────────────────────
def app_home() -> Path:
    return app_paths.APP_HOME


def folder() -> Path:
    return app_home() / "backups"


def _now() -> datetime:
    return market_hours._now_ist()


def on_vps() -> bool:
    return os.getenv("SCALP_SUPERVISED", "").strip().lower() == "systemd"


def _free(p: Path) -> int:
    return shutil.disk_usage(p).free


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[BACKUP] {msg}")
    except Exception:
        print(f"[BACKUP] {msg}")


def _tell(message: str) -> None:
    """Bell + Telegram (the critical-alerts channel), as the disk watchdog does. Never raises."""
    try:
        from app.event_bus.inapp_events import record_alert
        record_alert("BACKUP_PROBLEM", message, severity="warning")
    except Exception as e:
        _audit(f"bell alert not shown: {e!r}")
    try:
        from app.api.telegram_api import notify_system_alert
        notify_system_alert({"severity": "warning", "title": "BACKUP", "message": html.escape(message, quote=False)})
    except Exception as e:
        _audit(f"Telegram alert not sent: {e!r}")


# ── what goes in ─────────────────────────────────────────────────────
def keep(rel: str) -> bool:
    """True when a file (path under ~/.scalp-app) belongs in a backup."""
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    top, leaf = parts[0], parts[-1].lower()
    if secret_part(rel):
        return False
    if leaf in SKIP_NAMES or ".bak" in leaf or leaf.endswith(WAL_SUFFIXES + (".backup", ".tmp", ".tsv")):
        return False
    if rel.startswith(SKIP_UNDER):
        return False
    if len(parts) == 1:
        return top in KEEP_FILES or leaf.endswith(".db")
    return top in KEEP_DIRS


def _files(home: Path, wal: bool = False) -> List[str]:
    """The files a backup takes, as paths under `home`. wal=True adds the -wal / -shm beside a database (restore)."""
    out = []
    for dp, dns, fns in os.walk(home):
        here = Path(dp)
        if here == home:
            dns[:] = [d for d in dns if d in KEEP_DIRS]
        dns[:] = sorted(d for d in dns if not (here / d).is_symlink())
        for fn in sorted(fns):
            p = here / fn
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(home).as_posix()
            base = next((rel[:-len(s)] for s in WAL_SUFFIXES if rel.endswith(s)), None) if wal else None
            if keep(base if base is not None else rel):
                out.append(rel)
    return out


def _is_sqlite(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(16) == SQLITE_MAGIC
    except OSError:
        return False


# ── databases ────────────────────────────────────────────────────────
def _tables(c: sqlite3.Connection) -> List[str]:
    return [r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def row_counts(db: Path) -> Dict[str, int]:
    c = sqlite3.connect(str(db), timeout=30)
    try:
        return {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in _tables(c)}
    finally:
        c.close()


def _checked_counts(db: Path) -> Dict[str, int]:
    c = sqlite3.connect(str(db))
    try:
        ok = c.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise sqlite3.DatabaseError(str(ok)[:120])
        return {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in _tables(c)}
    finally:
        c.close()


def copy_db(src: Path, dst: Path) -> None:
    """A whole copy of a database in use (SQLite's backup), without the candle tables' rows.

    A live .db is only ever opened through SQLite. A plain open()+close() of it in this process would drop every lock
    the app's own connections hold on the file (POSIX), and another program could then remove its -wal."""
    s = sqlite3.connect(src.resolve().as_uri() + "?mode=rw", uri=True, timeout=30)   # rw: never creates a missing file
    try:
        s.execute("PRAGMA query_only=ON")
        d = sqlite3.connect(str(dst), isolation_level=None)
        try:
            s.backup(d)                                  # one step: a reader, so the app's writes are not held up
            d.execute("PRAGMA journal_mode=DELETE")      # one file, no -wal beside it
            drop = [t for t in _tables(d) if t in CANDLE_TABLES]
            for t in drop:
                d.execute(f'DELETE FROM "{t}"')
            if drop:
                d.execute("VACUUM")
        finally:
            d.close()
    finally:
        s.close()


# ── the archives ─────────────────────────────────────────────────────
def archives(where: Optional[Path] = None) -> List[Path]:
    """Finished backups, newest first. A file has this name only after it was checked."""
    d = where or folder()
    try:
        return sorted((p for p in d.iterdir() if NAME_RE.match(p.name)), key=lambda p: p.name, reverse=True)
    except OSError:
        return []


def last_good() -> Optional[dict]:
    soon = _now().timestamp() + 86400
    for p in archives():
        try:
            st = p.stat()
        except OSError:
            continue
        if st.st_mtime < soon:                           # a later one was made while the clock was wrong: not today's
            return {"at": st.st_mtime, "size": st.st_size, "file": p.name}
    return None


def _prune(where: Path) -> List[str]:
    gone = []
    for p in archives(where)[KEEP:]:
        try:
            p.unlink()
            gone.append(p.name)
        except OSError:
            pass
    return gone


def _sweep() -> None:
    """What a run that was cut off left behind."""
    for p in folder().glob(".stage-*"):
        shutil.rmtree(p, ignore_errors=True)


def _member(m: tarfile.TarInfo) -> str:
    """The path under .scalp-app/ of an archive member; refuses anything that would land elsewhere."""
    parts = m.name.split("/")
    if parts[0] != ".scalp-app" or ".." in parts or "\\" in m.name or not (m.isfile() or m.isdir()):
        raise BackupError(f"not a Scalp Terminal backup: {m.name[:80]}")
    return "/".join(p for p in parts[1:] if p)


def unpack_checked(archive: Path, into: Path) -> dict:
    """Unpack a backup into an empty folder and check it: every database passes integrity_check and has the row
    counts written down when it was made. Raises BackupError otherwise. Also reads a VPS backup (no row counts).
    A database that is not written down (app.db.old, somebody's own copy) went along as an ordinary file."""
    info: dict = {}
    found: Dict[str, Dict[str, int]] = {}
    n, sqlite_files = 0, []
    try:
        with tarfile.open(archive, "r:gz") as t:
            for m in t:
                rel = _member(m)
                if not m.isfile():
                    continue
                if rel == INFO:
                    info = json.loads(t.extractfile(m).read())
                    continue
                if not keep(rel):                        # a VPS backup also holds logins, logs, the licence
                    continue
                out = into / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "wb") as f:
                    shutil.copyfileobj(t.extractfile(m), f, 1 << 20)
                n += 1
                if _is_sqlite(out):
                    sqlite_files.append(rel)
        want = info.get("databases")                     # read last: the note is the last file in the backup
        for rel in sqlite_files:
            if want is None or rel in want:
                try:
                    found[rel] = _checked_counts(into / rel)
                except sqlite3.DatabaseError as e:
                    raise BackupError(f"{rel} fails SQLite's check ({str(e)[:80]})", "corrupt")
    except (BackupError, sqlite3.Error):
        raise
    except Exception as e:
        raise BackupError(f"the backup file cannot be read ({type(e).__name__})", "corrupt")
    if MAIN_DB not in found or (want is not None and want != found):
        raise BackupError("the backup is not complete: the trade tables do not match what was written down", "corrupt")
    return {"info": info, "databases": found, "files": n}


def make_backup() -> dict:
    """Make, check and keep one backup. Raises BackupError; the earlier backups are untouched then."""
    home, dest = app_home(), folder()
    dest.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(dest, 0o700)
    except OSError:
        pass
    _sweep()
    rels = _files(home)
    if MAIN_DB not in rels:
        raise BackupError("the trade database is reached through a link, which a backup does not follow" if (home / MAIN_DB).exists()
                          else "there is no trade database yet")
    sizes = {}
    for r in rels:
        try:
            sizes[r] = (home / r).stat().st_size
            wal = home / (r + "-wal")
            sizes[r] += wal.stat().st_size if wal.exists() else 0
        except OSError:
            sizes[r] = 0
    free = _free(dest)
    if free - sum(sizes.values()) - max(sizes.values()) < RESERVE:
        raise BackupError(f"the disk has {free / 1e9:.1f} GB free, and a backup must leave at least "
                          f"{RESERVE >> 30} GB. Free some space", "disk")
    now = _now()
    final = dest / f"scalp-backup-{now.date().isoformat()}.tar.gz"
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=str(dest)))
    dbs: Dict[str, Dict[str, int]] = {}
    left_out: List[str] = []
    n = 0
    try:
        tmp, one = stage / "backup.tar.gz", stage / "one"

        def plain(ti: tarfile.TarInfo) -> tarfile.TarInfo:   # no user names in the file
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            ti.mode = 0o600
            return ti

        with tarfile.open(tmp, "w:gz", compresslevel=6) as t:
            for rel in rels:
                if in_quiet_hours(_now()):
                    raise BackupError("stopped: market hours began")
                one.unlink(missing_ok=True)
                try:
                    if rel.endswith(".db") and sizes[rel] == 0:
                        one.write_bytes(b"")
                        t.add(one, arcname=f".scalp-app/{rel}", filter=plain)
                    elif rel.endswith(".db"):                # by name: open() here would drop the app's own locks, see copy_db
                        copy_db(home / rel, one)
                        counts = row_counts(one) if rel == MAIN_DB else _checked_counts(one)   # a damaged one: left out, below
                        t.add(one, arcname=f".scalp-app/{rel}", filter=plain)
                        dbs[rel] = counts
                    elif sizes[rel] > MAX_FILE:
                        left_out.append(rel)
                        continue
                    else:
                        shutil.copyfile(home / rel, one)     # copied first: a file may grow while it is read
                        shutil.copystat(home / rel, one)
                        t.add(one, arcname=f".scalp-app/{rel}", filter=plain)
                    n += 1
                except FileNotFoundError:
                    if rel == MAIN_DB:
                        raise
                    continue                                 # gone since the list was made
                except sqlite3.DatabaseError as e:
                    if rel == MAIN_DB:               # OperationalError: busy, no access; only the rest is damage
                        raise BackupError(f"the trade database cannot be copied ({str(e)[:80]})",
                                          "" if isinstance(e, sqlite3.OperationalError) else "corrupt")
                    left_out.append(rel)
                except OSError as e:                 # this one file cannot be read (no access, held by another program)
                    if rel == MAIN_DB or str(e.filename) != str(home / rel):
                        raise                        # anything else is the disk
                    left_out.append(rel)
                time.sleep(0.005)
            body = json.dumps({"fence": FENCE, "made_at": now.isoformat(timespec="seconds"), "app": _version(),
                               "computer": _host(), "databases": dbs, "left_out": left_out,
                               "emptied": list(CANDLE_TABLES)}, indent=1)
            one.write_text(body, encoding="utf-8")
            t.add(one, arcname=f".scalp-app/{INFO}", filter=plain)
        one.unlink(missing_ok=True)
        unpack_checked(tmp, stage / "check")
        os.chmod(tmp, 0o600)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.utime(tmp, (now.timestamp(), now.timestamp()))
        os.replace(tmp, final)
    except OSError as e:
        raise BackupError(f"could not write the backup ({e.strerror or type(e).__name__})")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    gone = _prune(dest)
    rows = sum(v for k, v in dbs[MAIN_DB].items())
    _audit(f"ok: {final.name} {final.stat().st_size >> 10} KB, {n} files, {len(dbs)} databases, {rows} rows in "
           f"{MAIN_DB}" + (f", left out {', '.join(left_out)}" if left_out else "") + (f", removed {', '.join(gone)}" if gone else ""))
    return {"file": final.name, "size": final.stat().st_size, "files": n, "databases": len(dbs), "left_out": left_out}


def _version() -> str:
    try:
        from app.license.version_check import _read_current_version
        return str(_read_current_version() or "")
    except Exception:
        return ""


def _host() -> str:
    h = re.sub(r"\.(local|lan|home)$", "", platform.node() or "", flags=re.I)
    return re.sub(r"[^A-Za-z0-9-]+", "-", h).strip("-")[:40] or "computer"


# ── settings and the small state file ────────────────────────────────
def _read(name: str) -> dict:
    try:
        v = json.loads((folder() / name).read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _write(name: str, data: dict) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=str(folder()))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, folder() / name)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _state() -> dict:
    return dict(_UNSAVED) or _read("state.json")


def _ts(v) -> float:
    """A time from the state file; 0 when there is none or it is not a number."""
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _update(**changes) -> dict:
    with _STATE_LOCK:
        st = _state()
        st.update(changes)
        try:
            _write("state.json", st)
            _UNSAVED.clear()
        except OSError as e:                             # kept in memory: a full disk is when the alerts below matter
            _UNSAVED.update(st)
            _audit(f"state not saved: {e!r}")
        return st


def second_dir() -> str:
    v = _read("settings.json").get("second_dir")
    return v if isinstance(v, str) else ""


def _second_folder(base: str) -> Path:
    """One folder per computer: two may share a cloud folder. The name is noted when the folder is chosen, because a
    Mac renames itself (-2, -3) on some networks."""
    noted = _read("settings.json").get("computer")
    ok = isinstance(noted, str) and re.fullmatch(r"[A-Za-z0-9-]{1,40}", noted)
    return Path(base) / SECOND_NAME / (noted if ok else _host())


def _whole(p) -> bool:
    """A whole folder path. The root of a Mac is none; the root of a Windows disk is (a USB disk is E:\\)."""
    return p.is_absolute() and p.as_posix().strip("/") != ""


def set_second_dir(value) -> str:
    """'' = off. Otherwise a folder that exists and can be written to, outside the app's own. Raises BackupError."""
    v = str(value or "").strip()
    if not v:
        _write("settings.json", {"second_dir": ""})
        _update(second={})
        return ""
    if len(v) > 1000 or "\x00" in v:
        raise BackupError("That is not a folder path")
    p = Path(os.path.expanduser(v))
    if not _whole(p):
        raise BackupError("Write the whole path of a folder, for example "
                          + ("D:\\Backups" if os.name == "nt" else "~/Library/Mobile Documents/com~apple~CloudDocs"))
    try:
        if not p.is_dir():
            raise BackupError("There is no such folder on this computer")
        real, own = p.resolve(), app_home().resolve()
        if real == own or own in real.parents:
            raise BackupError("Choose a folder outside Scalp Terminal's own data")
        f = _second_folder(str(p))
        f.mkdir(parents=True, exist_ok=True)
        probe = f / ".scalp-backup-test"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise BackupError(f"Scalp Terminal cannot write there ({e.strerror or type(e).__name__}). On a Mac, allow it in "
                          "System Settings, Privacy & Security, Files and Folders")
    _write("settings.json", {"second_dir": str(p), "computer": f.name})
    _update(second={"since": _now().timestamp()})
    return str(p)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def copy_second() -> Optional[dict]:
    """Put the newest backup into the second folder. Never raises; the result goes into the state file."""
    base, good = second_dir(), last_good()
    if not base or not good:
        return None
    src = folder() / good["file"]
    was = _state().get("second")
    was = was if isinstance(was, dict) else {}
    out = {"since": _ts(was.get("since")) or _now().timestamp(), "ok_at": was.get("ok_at"), "tried_at": _now().timestamp(),
           "message": "the copy did not finish. Is the disk connected, or the cloud app running?"}
    _update(second=out)                                  # stands while it copies, and for good if the folder never answers
    out = dict(out, message="")
    tmp = None
    try:
        if not Path(base).is_dir():
            raise BackupError("the folder is not there. Is the disk connected, or the cloud app running?")
        f = _second_folder(base)
        f.mkdir(parents=True, exist_ok=True)
        if _free(f) - src.stat().st_size < RESERVE:
            raise BackupError(f"that disk has less than {RESERVE >> 30} GB free")
        tmp = f / f".{src.name}.tmp"
        shutil.copyfile(src, tmp)
        if _sha(tmp) != _sha(src):
            raise BackupError("the copy does not match the backup")
        os.replace(tmp, f / src.name)
        _prune(f)
        out["ok_at"] = _now().timestamp()
    except (BackupError, OSError) as e:
        out["message"] = (str(e) if isinstance(e, BackupError) else (e.strerror or type(e).__name__))[:200]
        _audit(f"second copy failed: {out['message']}")
        try:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if second_dir() == base:                             # not when another folder was chosen meanwhile
        _update(second=out)
    return out


def _second_in_time() -> None:
    """copy_second() on a thread of its own, waited for SECOND_WAIT_S at most. A network disk or a cloud folder that stopped
    answering can hold a copy for ever, and inside run() that would hold every later backup too. One copy per folder."""
    base = second_dir()
    if not base or (base in _SECOND and _SECOND[base].is_alive()):
        return
    t = _SECOND[base] = threading.Thread(target=copy_second, name="data-backup-second", daemon=True)
    t.start()
    t.join(SECOND_WAIT_S)


def places() -> List[dict]:
    """Cloud folders found on this computer. Asked for only when the user chooses a folder (a Mac may ask for access)."""
    home, out = Path.home(), []
    cand = [("iCloud Drive", home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"), ("iCloud Drive", home / "iCloudDrive"),
            ("Dropbox", home / "Dropbox"), ("OneDrive", home / "OneDrive"), ("Google Drive", home / "Google Drive"),
            ("Google Drive", Path("G:/My Drive"))]
    if os.environ.get("OneDrive"):
        cand.insert(3, ("OneDrive", Path(os.environ["OneDrive"])))
    try:
        for d in sorted((home / "Library" / "CloudStorage").iterdir()):
            for start, label in (("GoogleDrive", "Google Drive"), ("OneDrive", "OneDrive"), ("Dropbox", "Dropbox")):
                if d.name.startswith(start):
                    cand.append((label, d / "My Drive" if label == "Google Drive" else d))
    except OSError:
        pass
    seen = set()
    for label, p in cand:
        try:
            if p.is_dir() and str(p.resolve()) not in seen:
                seen.add(str(p.resolve()))
                out.append({"label": label, "path": str(p)})
        except OSError:
            continue
    return out


# ── when ─────────────────────────────────────────────────────────────
def in_quiet_hours(now: datetime) -> bool:
    return market_hours.is_trading_day(now.date()) and QUIET_FROM <= now.time() < QUIET_TO


def last_slot(now: datetime) -> datetime:
    """The last 16:00 that has passed."""
    s = now.replace(hour=QUIET_TO.hour, minute=QUIET_TO.minute, second=0, microsecond=0)
    return s if s <= now else s - timedelta(days=1)


def due(now: datetime, good: Optional[dict]) -> bool:
    return good is None or good["at"] < last_slot(now).timestamp()


def _alert(kind: str, message: str, now_ts: float) -> None:
    """One message per kind every 3 days while it lasts; a good backup clears them (not the second folder's)."""
    al = _state().get("alerted")
    al = dict(al) if isinstance(al, dict) else {}
    if 0 <= now_ts - _ts(al.get(kind)) < OVERDUE_S:
        return
    al[kind] = now_ts
    _update(alerted=al)
    _audit(f"alert ({kind}): {message}")
    _tell(message)


def _say(ts: float) -> str:
    d = datetime.fromtimestamp(ts, market_hours.IST)
    return f"{d.day} {d:%b}, {d.hour % 12 or 12}:{d:%M %p}"


def _check_overdue(now: datetime) -> None:
    """3 days without a good backup, and the app had its chance: a try failed, or it was open on 3 different days."""
    st, good, ts = _state(), last_good(), now.timestamp()
    since = good["at"] if good else _ts(st.get("first_seen")) or ts
    last_try = st.get("try") if isinstance(st.get("try"), dict) else {}
    failed = last_try.get("ok") is False and _ts(last_try.get("at")) > since
    if ts - since > OVERDUE_S and (failed or len(st.get("days") or []) >= 3):
        why = (f"The last try said: {last_try.get('message')}." if failed else
               "It is made after 4 PM, and Scalp Terminal was not open then.")
        _alert("overdue", f"No good backup of your trade history for {int((ts - since) // 86400)} days"
               + (f" (last one {_say(good['at'])})" if good else "") + f". {why} Open Connections and press Back up now "
               "outside market hours.", ts)
    sec = st.get("second") if isinstance(st.get("second"), dict) else {}
    if second_dir() and sec.get("message") and ts - (_ts(sec.get("ok_at")) or _ts(sec.get("since")) or ts) > OVERDUE_S:
        _alert("second", "The second copy of your backup has not worked for 3 days. The backup on this computer is not affected. "
               f"The last try said: {sec['message']}", ts)


def run() -> dict:
    """One backup, now (outside market hours). Records the result, copies it to the second folder, tells the user."""
    if in_quiet_hours(_now()):
        raise NotNow("Backups wait until 4:00 PM on a trading day")
    if not _LOCK.acquire(blocking=False):
        raise NotNow("A backup is already running")
    try:
        at = _now().timestamp()
        try:
            res = make_backup()
            al = _state().get("alerted")                     # the second folder keeps its own 3 days
            _update(**{"try": {"ok": True, "at": at, "message": ""}, "last": res, "days": [],
                       "alerted": {"second": al["second"]} if isinstance(al, dict) and al.get("second") else {}})
        except Exception as e:
            kind = getattr(e, "kind", "")
            msg = str(e) if isinstance(e, BackupError) else (f"could not write the backup ({e.strerror})" if isinstance(e, OSError)
                                                             and e.strerror else f"{type(e).__name__}: {e}"[:200])
            _audit(f"failed: {msg}")
            _update(**{"try": {"ok": False, "at": at, "message": msg}})
            if kind == "disk":
                _alert(kind, f"No backup was made: {msg}. It is tried again every hour.", at)
            elif kind == "corrupt":
                _alert(kind, f"No backup was made: {msg}. The earlier backups are kept. Please tell support today.", at)
            _check_overdue(_now())
            return {"ok": False, "message": msg}
        _second_in_time()
        _check_overdue(_now())
        return {"ok": True, **res}
    finally:
        _LOCK.release()


def busy() -> bool:
    return _LOCK.locked()


def start() -> None:
    """run() on its own thread. Raises NotNow when it may not start."""
    if in_quiet_hours(_now()):
        raise NotNow("Backups wait until 4:00 PM on a trading day")
    if busy():
        raise NotNow("A backup is already running")

    def work():
        try:
            run()
        except NotNow:
            pass
        except Exception as e:
            _audit(f"stopped: {e!r}")
    threading.Thread(target=work, name="data-backup", daemon=True).start()


def backup_job() -> str:
    """The scheduler's look every 10 minutes. Decides only; the work has its own thread. Never raises."""
    try:
        if on_vps():
            return "vps"
        now, good, st = _now(), last_good(), _state()
        ts, today = now.timestamp(), now.date().isoformat()
        made = datetime.fromtimestamp(good["at"], market_hours.IST).date().isoformat() if good else ""
        days = [d for d in (st["days"] if isinstance(st.get("days"), list) else []) if isinstance(d, str) and d > made]
        if today > made and today not in days:
            days = (days + [today])[-10:]
        first, unsaved = _ts(st.get("first_seen")), bool(_UNSAVED)
        first = first if 0 < first <= ts else ts             # none, not a number, or from a clock that was ahead
        if unsaved or days != st.get("days") or first != st.get("first_seen"):
            st = _update(days=days, first_seen=first)
        if unsaved and _UNSAVED and due(now, good):          # twice in a row: 3 days cannot be counted without the file
            _alert("folder", f"No backup can be made: Scalp Terminal cannot write in its backups folder, {_tilde(folder())}. "
                   "Check the free space on the disk, and that you may write in that folder.", ts)
        if busy():
            return "running"
        tried = st.get("try") if isinstance(st.get("try"), dict) else {}
        cooling = tried.get("ok") is False and 0 <= ts - _ts(tried.get("at")) < RETRY_S
        if due(now, good) and not in_quiet_hours(now) and not cooling:
            start()
            return "started"
        _check_overdue(now)
        return "waiting"
    except Exception as e:
        _audit(f"look failed: {e!r}")
        return "error"


# ── for the page ─────────────────────────────────────────────────────
def _tilde(p) -> str:
    s, h = str(p), str(Path.home())
    return "~" + s[len(h):] if s == h or s.startswith(h + os.sep) else s


def snapshot() -> dict:
    if on_vps():
        return {"supported": False}
    now, st, good, running = _now(), _state(), last_good(), busy()
    since = good["at"] if good else _ts(st.get("first_seen")) or now.timestamp()
    tried = st.get("try") if isinstance(st.get("try"), dict) else {}
    last = st.get("last") if isinstance(st.get("last"), dict) else {}
    sec = st.get("second") if isinstance(st.get("second"), dict) else {}
    base = second_dir()
    failed = tried.get("ok") is False and _ts(tried.get("at")) > (good["at"] if good else 0)
    left_out = last.get("left_out") if good and last.get("file") == good["file"] else []
    return {
        "supported": True, "running": running, "allowed_now": not in_quiet_hours(now),
        "last": dict(good, left_out=left_out if isinstance(left_out, list) else []) if good else None,
        "kept": len(archives()), "keep": KEEP, "overdue": now.timestamp() - since > OVERDUE_S,
        "error": {"at": _ts(tried.get("at")), "message": str(tried.get("message") or "")} if failed else None,
        "folder": _tilde(folder()),
        "second": {"dir": base, "shown": _tilde(_second_folder(base)), "ok_at": _ts(sec.get("ok_at")) or None,
                   "message": "" if running else str(sec.get("message") or "")} if base else None,
    }


# ── restore (docs/BACKUPS.md; scripts/restore_backup.py) ─────────────
def app_is_running(port: int = APP_PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def restore(archive, home=None, port: int = APP_PORT) -> dict:
    """Put a backup back into ~/.scalp-app. The app must be closed. The backup is unpacked and checked first; the
    files it replaces are moved to ~/.scalp-app/before-restore-<time>/, not deleted, and come back if a step fails.
    Logins, the licence, recordings and logs on this computer are not touched."""
    home = Path(home) if home else app_home()
    if app_is_running(port):
        raise BackupError("Scalp Terminal is running on this computer. Quit it first, then try again")
    home.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    aside = home / f"before-restore-{stamp}"
    work = Path(tempfile.mkdtemp(prefix=".restore-", dir=str(home)))
    moved: List[str] = []
    placed: List[str] = []

    def move(src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)

    try:
        got = unpack_checked(Path(archive), work)
        there = home.resolve()
        for rel in _files(work):                         # through a link the files there would be overwritten, not put aside
            if (home / rel).parent.resolve() != (there / rel).parent:
                raise BackupError(f"the folder {rel.split('/')[0]} on this computer is a link to another place, which a restore does "
                                  "not follow. Put the folder itself there, then try again")
        try:
            for rel in _files(home, wal=True):
                move(home / rel, aside / rel)
                moved.append(rel)
            for rel in _files(work):
                move(work / rel, home / rel)
                placed.append(rel)
            now_there = {rel: row_counts(home / rel) for rel in got["databases"]}
            if now_there != got["databases"]:
                raise BackupError("the restored trade tables do not match the backup")
        except BaseException:                           # Ctrl-C too
            for rel in placed:
                (home / rel).unlink(missing_ok=True)
            for rel in moved:
                move(aside / rel, home / rel)
            for dp, _dns, _fns in os.walk(aside, topdown=False):   # its folders are empty again (rmdir refuses otherwise)
                os.rmdir(dp)
            raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"files": len(placed), "databases": got["databases"], "made_at": got["info"].get("made_at"),
            "moved_to": str(aside) if moved else ""}
