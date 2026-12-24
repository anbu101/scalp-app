# backend/app/recorder/rec_jobs.py
#
# ── DATA_RECORDER_20261029 ── the recorder's schedule, run by ONE driver job
# (APScheduler cron, every minute, every day). The driver only decides; the
# work runs on a single worker thread, so a 70-second pull never blocks the
# scheduler and never overlaps itself. Every step is idempotent and keyed on
# state stored in the recorder DB, so a restart, a late wake-up or a closed
# app simply resumes (the next driver tick sees what is missing).
#
#   09:14+   snapshot every licensed strategy's config + mode (session_config),
#            once per trading day
#   09:00–15:45  keep the Mac awake (macOS caffeinate -i; a closed MacBook lid
#            still sleeps)
#   09:13–09:18  never call Kite (the fleet's 09:15/09:16 burst)
#   09:45+   incremental pull every 30 min while the session runs
#   15:40    final pull + quality gate (15:32 on an expiry day — that week's
#            contracts leave Kite at expiry); retried until clean or 3 tries
#   outside 09:00–15:45  catch-up: up to 3 past sessions (last 14 days, never
#            before the 2026-09-01 cutover) that have no final pull yet
#   after the final pull  one consistent backup copy of NIFTY.db per day
#
# Admin licence only (fail-closed while the licence loads). Never raises.

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Optional, Tuple

from app.recorder import rec_db as RD
from app.recorder import rec_pull as RP

FENCE = RD.FENCE
CONFIG_MIN = 9 * 60 + 14
AWAKE_FROM, AWAKE_UNTIL = 9 * 60, 15 * 60 + 45
BURST_FROM, BURST_UNTIL = 9 * 60 + 13, 9 * 60 + 18
INCR_FROM = 9 * 60 + 45
INCR_EVERY_S = 30 * 60
FINAL_MIN, FINAL_MIN_EXPIRY = 15 * 60 + 40, 15 * 60 + 32
CATCHUP_DAYS, CATCHUP_PER_PASS = 14, 3
BACKUP_KEEP_DEFAULT = 3
KITE_BACKOFF_S = 10 * 60


class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.worker: Optional[threading.Thread] = None
        self.awake: Optional[subprocess.Popen] = None
        self.last_error: Optional[str] = None
        self.last_pass: Optional[dict] = None
        self.kite_backoff_until = 0          # after a failed pass: no Kite calls for KITE_BACKOFF_S


STATE = _State()


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[RECORDER] {msg}")
    except Exception:
        pass


def is_admin() -> bool:
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


_OFF_SAID = [False]


def enabled() -> bool:
    """── RECORDER_OFF_VPS_20261215 ── The recorder records on the admin Mac. On a systemd-supervised install (a VPS)
    it is OFF unless the recorder settings say "enabled": true; SCALP_RECORDER=on|off wins over both."""
    env = os.environ.get("SCALP_RECORDER", "").strip().lower()
    if env in ("0", "off", "false", "no"):
        return False
    if env in ("1", "on", "true", "yes"):
        return True
    s = load_settings().get("enabled")
    if isinstance(s, bool):
        return s
    return os.environ.get("SCALP_SUPERVISED", "").strip().lower() != "systemd"


def active() -> bool:
    """May record here: an admin licence AND the recorder switched on (said once in the audit log when it is not)."""
    if not is_admin():
        return False
    if not enabled():
        if not _OFF_SAID[0]:
            _OFF_SAID[0] = True
            _audit('off on this install (a systemd service — recording is the admin Mac\'s job): no pulls, no snapshots; '
                   'recorder settings {"enabled": true} or SCALP_RECORDER=on turns it on')
        return False
    return True


def is_trading_day(d: date) -> bool:
    try:
        from app.utils.market_hours import is_trading_day as _itd
        return bool(_itd(d))
    except Exception:
        return d.weekday() < 5


# ─────────────────────────────────────────────────────────────────────
# settings (recorder/settings.json)
# ─────────────────────────────────────────────────────────────────────
def settings_path() -> Path:
    return RD.db_path().parent / "settings.json"


def load_settings() -> dict:
    try:
        s = json.loads(settings_path().read_text())
        return s if isinstance(s, dict) else {}
    except Exception:
        return {}


def save_settings(new: dict) -> dict:
    s = load_settings()
    s.update({k: v for k, v in new.items() if v is not None})
    settings_path().parent.mkdir(parents=True, exist_ok=True)
    tmp = settings_path().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(settings_path())
    return s


def backup_dir() -> Tuple[Path, bool]:
    """(folder, off_machine). Default: recorder/backups on this Mac."""
    s = load_settings()
    if s.get("backup_dir"):
        return Path(os.path.expanduser(str(s["backup_dir"]))), True
    return RD.db_path().parent / "backups", False


# ─────────────────────────────────────────────────────────────────────
# steps
# ─────────────────────────────────────────────────────────────────────
def capture_session_config(conn, d: date, now: int) -> int:
    from app.strategy.strategy_registry import STRATEGIES
    from app.license import license_state
    from app.config.strategy_loader import load_strategy_config_ex
    from app.risk.execution_modes import normalize
    try:
        from app.license.version_check import _read_current_version
        ver = _read_current_version()
    except Exception:
        ver = None
    # ── PARITY_CAPTURE_20261029 ── read every config BEFORE writing: a load can
    # seed a missing file (save → config-change hook → its own recorder write),
    # which must never wait on a transaction this pass is holding.
    rows = []
    for sid in STRATEGIES:
        try:
            if not license_state.license_allows_strategy(sid):
                continue
            cfg, degraded = load_strategy_config_ex(sid)
            cfg = cfg or {}
            blob, h = _cfg_blob(cfg)
            rows.append((d.isoformat(), sid, normalize(cfg.get("trade_execution_mode")), 1 if degraded else 0,
                         blob, h, ver, now))
        except Exception as e:
            _audit(f"session_config {sid} skipped: {type(e).__name__}: {e}")
    wait_for_config_logs()
    conn.executemany("INSERT OR REPLACE INTO session_config (day, strategy_id, mode, degraded, config_json, "
                     "config_hash, app_version, captured_at) VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    return len(rows)


def _cfg_blob(cfg) -> tuple:
    import hashlib
    blob = json.dumps(cfg or {}, sort_keys=True, default=str)
    return blob, hashlib.sha256(blob.encode()).hexdigest()[:16]


def record_config_change(strategy_id: str, cfg: dict, source: str = "save", now: Optional[int] = None) -> bool:
    """── PARITY_CAPTURE_20261029 ── called by save_strategy_config after every
    successful save. Logs (ts, strategy, mode, config) when the config differs
    from the last one logged — or, for the first change of the day, from that
    day's 09:14 snapshot. Admin licence only. Never raises."""
    try:
        if not active():
            return False
        from app.risk.execution_modes import normalize
        now = RP.now_ts() if now is None else int(now)
        blob, h = _cfg_blob(cfg)
        conn = RD.connect()
        try:
            last = conn.execute("SELECT config_hash FROM config_changes WHERE strategy_id=? ORDER BY ts DESC, id DESC "
                                "LIMIT 1", (strategy_id,)).fetchone()
            if last is None:
                last = conn.execute("SELECT config_hash FROM session_config WHERE strategy_id=? ORDER BY day DESC LIMIT 1",
                                    (strategy_id,)).fetchone()
            if last and last[0] == h:
                return False
            try:
                from app.license.version_check import _read_current_version
                ver = _read_current_version()
            except Exception:
                ver = None
            conn.execute("INSERT INTO config_changes (ts, strategy_id, mode, config_json, config_hash, app_version, source) "
                         "VALUES (?,?,?,?,?,?,?)", (now, strategy_id, normalize((cfg or {}).get("trade_execution_mode")),
                                                    blob, h, ver, source))
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception as e:
        _audit(f"config change for {strategy_id} not logged: {type(e).__name__}: {e}")
        return False


_CFG_THREADS: list = []


def record_config_change_async(strategy_id: str, cfg: dict) -> None:
    """The Settings-save hook: log on a short-lived thread so a save never waits
    on a recorder lock (a pull may be writing). Copies the config first."""
    try:
        snap = json.loads(json.dumps(cfg or {}, default=str))
        t = threading.Thread(target=record_config_change, args=(strategy_id, snap), kwargs={"now": RP.now_ts()},
                             daemon=True, name="recorder-config-log")
        _CFG_THREADS[:] = [x for x in _CFG_THREADS if x.is_alive()] + [t]
        t.start()
    except Exception:
        pass


def wait_for_config_logs(timeout: float = 10.0) -> None:
    for t in list(_CFG_THREADS):
        t.join(timeout)


def ensure_awake(now: int, until_min: int = AWAKE_UNTIL) -> bool:
    """macOS only: keep one `caffeinate -i` alive until 15:45 IST today."""
    if sys.platform != "darwin":
        return False
    p = STATE.awake
    if p is not None and p.poll() is None:
        return True
    secs = (RP.day_start(RP.ist_date(now)) + until_min * 60) - now
    if secs <= 0:
        return False
    try:
        STATE.awake = subprocess.Popen(["caffeinate", "-i", "-t", str(int(secs))],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _audit(f"keeping the Mac awake for {int(secs) // 60} min (caffeinate -i)")
        return True
    except Exception as e:
        _audit(f"caffeinate unavailable: {e!r}")
        return False


def expiry_today(conn, d: date) -> bool:
    key = d.isoformat()
    if conn.execute("SELECT 1 FROM band WHERE day=? AND expiry=? LIMIT 1", (key, key)).fetchone():
        return True
    try:
        return any(r["expiry"] == key for r in RP.load_current_instruments())
    except Exception:
        return False


def _finished_since(conn, last: dict) -> bool:
    """── OUTAGE_CATCHUP_20261224 ── (DEF-263) a day was completed after the last
    backup, which therefore holds it incomplete."""
    return bool(last.get("at")) and conn.execute(
        "SELECT 1 FROM day_status WHERE final_at > ? LIMIT 1", (int(last["at"]),)).fetchone() is not None


def backup(conn, d: date, at: Optional[int] = None) -> Optional[dict]:
    folder, off = backup_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        dst_path = folder / f"{RD.UNDERLYING}_{d.isoformat()}.db"
        tmp = folder / f".{dst_path.name}.tmp"
        if tmp.exists():
            tmp.unlink()
        dst = sqlite3.connect(str(tmp))
        try:
            conn.backup(dst)
        finally:
            dst.close()
        os.replace(tmp, dst_path)
        keep = int(load_settings().get("keep") or BACKUP_KEEP_DEFAULT)
        olds = sorted(folder.glob(f"{RD.UNDERLYING}_????-??-??.db"))
        for old in olds[:-max(1, keep)]:
            try:
                old.unlink()
            except Exception:
                pass
        rec = {"day": d.isoformat(), "path": str(dst_path), "off_machine": off,
               "bytes": dst_path.stat().st_size, "at": int(at or RP.now_ts())}   # ── OUTAGE_CATCHUP_20261224 ──
        RD.set_meta(conn, "last_backup", json.dumps(rec))
        _audit(f"backup → {dst_path} ({rec['bytes'] // 1_000_000} MB){'' if off else ' — on this Mac; set backup_dir'}")
        return rec
    except Exception as e:
        _audit(f"backup failed: {type(e).__name__}: {e}")
        return None


def special_days(conn, today: date, now: int) -> list:      # ── VET_FEED_PARITY_20261109 ──
    """Non-trading days in the catch-up window not probed for a special
    session yet (today only once its evening is over)."""
    out = []
    d = today
    stop = max(RD.CUTOVER, today - timedelta(days=CATCHUP_DAYS))
    while d >= stop:
        if not is_trading_day(d) and (d < today or RP.mod_of(now) >= 21 * 60) and not RP.special_probed(conn, d):
            out.append(d)
        d -= timedelta(days=1)
    return out


def catchup_days(conn, today: date) -> list:
    out = []
    d = today - timedelta(days=1)
    stop = max(RD.CUTOVER, today - timedelta(days=CATCHUP_DAYS))
    while d >= stop:
        if is_trading_day(d):
            st = RP.day_status(conn, d)
            if not st.get("final_at"):
                out.append(d)
        d -= timedelta(days=1)
    return out


# ─────────────────────────────────────────────────────────────────────
# the pass (worker thread)
# ─────────────────────────────────────────────────────────────────────
def run_pass(now: Optional[int] = None, *, kite_factory=None, force_day: Optional[date] = None) -> dict:
    now = RP.now_ts() if now is None else int(now)
    today = RP.ist_date(now)
    mod = RP.mod_of(now)
    trading = is_trading_day(today)
    done: dict = {"at": now, "steps": []}
    conn = RD.connect()
    kite = None
    offline = False                                  # ── OUTAGE_CATCHUP_20261224 ── (DEF-263)

    def _k():
        nonlocal kite
        if kite is None:
            kite = (kite_factory or RP.resolve_kite)()
            if kite is None:
                raise RuntimeError("no Kite session (log in to Zerodha)")
        return kite

    try:
        if force_day is not None and not is_trading_day(force_day):   # ── VET_FEED_PARITY_20261109 ── a special session
            done["steps"].append(("special", force_day.isoformat(),
                                  RP.pull_special_spot(conn, _k(), force_day, now=now)))
            STATE.last_pass = {"at": now, "steps": ["special"], "error": None}
            return done
        if force_day is not None:
            final = force_day < today or mod >= FINAL_MIN
            done["steps"].append(("pull", force_day.isoformat(),
                                  RP.pull_day(conn, _k(), force_day, final=final, reason="manual", now=now)))
            STATE.last_pass = {"at": now, "steps": ["pull"], "error": None}
            return done
        if trading and mod >= CONFIG_MIN and not conn.execute(
                "SELECT 1 FROM session_config WHERE day=? LIMIT 1", (today.isoformat(),)).fetchone():
            done["steps"].append(("session_config", capture_session_config(conn, today, now)))
        if trading and AWAKE_FROM <= mod < AWAKE_UNTIL:
            ensure_awake(now)
        if BURST_FROM <= mod < BURST_UNTIL:
            return done
        if now < STATE.kite_backoff_until:
            done["steps"].append(("backoff", STATE.kite_backoff_until))
            return done
        st = RP.day_status(conn, today) if trading else {}
        in_session = trading and RP.OPEN_MIN <= mod < RP.CLOSE_MIN
        if in_session and mod >= INCR_FROM and (not st.get("last_pull_at") or now - int(st["last_pull_at"]) >= INCR_EVERY_S):
            done["steps"].append(("incremental", RP.pull_day(conn, _k(), today, final=False, reason="open", now=now)))
            st = RP.day_status(conn, today)
            offline = bool(done["steps"][-1][1].get("offline"))   # ── OUTAGE_CATCHUP_20261224 ──
        if trading and not st.get("final_at") and not offline:
            fmin = FINAL_MIN_EXPIRY if expiry_today(conn, today) else FINAL_MIN
            if mod >= fmin:
                done["steps"].append(("final", RP.pull_day(conn, _k(), today, final=True, reason="open", now=now)))
                st = RP.day_status(conn, today)
                offline = bool(done["steps"][-1][1].get("offline"))   # ── OUTAGE_CATCHUP_20261224 ──
        outside = (not trading) or mod < AWAKE_FROM or mod >= AWAKE_UNTIL
        if outside:
            for d in catchup_days(conn, today)[:CATCHUP_PER_PASS]:
                if offline:                          # ── OUTAGE_CATCHUP_20261224 ──
                    break
                done["steps"].append(("catchup", d.isoformat(),
                                      RP.pull_day(conn, _k(), d, final=True, reason="catchup", now=now)))
                offline = bool(done["steps"][-1][2].get("offline"))
            for d in ([] if offline else special_days(conn, today, now)[:CATCHUP_PER_PASS]):   # ── VET_FEED_PARITY_20261109 ──
                r_ = RP.pull_special_spot(conn, _k(), d, now=now)
                done["steps"].append(("special", d.isoformat(), r_))
                if r_.get("special"):
                    _audit(f"special session {d.isoformat()}: {r_['special']} NIFTY spot minutes recorded")
            last = json.loads(RD.get_meta(conn, "last_backup") or "{}")
            day_closed = (not trading) or bool(st.get("final_at")) or mod >= AWAKE_UNTIL + 60
            if day_closed and (last.get("day") != today.isoformat()
                               or (_finished_since(conn, last) and not catchup_days(conn, today))) and conn.execute(
                    "SELECT 1 FROM day_status LIMIT 1").fetchone():
                done["steps"].append(("backup", backup(conn, today, at=now)))
        STATE.last_error = None
        if offline:                                  # ── OUTAGE_CATCHUP_20261224 ──
            STATE.last_error = "Kite could not be reached; the day stays open and is pulled again"
            STATE.kite_backoff_until = now + KITE_BACKOFF_S
            _audit(f"{STATE.last_error} (retry in {KITE_BACKOFF_S // 60} min)")
    except Exception as e:
        STATE.last_error = f"{type(e).__name__}: {e}"[:300]
        STATE.kite_backoff_until = now + KITE_BACKOFF_S
        _audit(f"pass stopped (retry in {KITE_BACKOFF_S // 60} min): {STATE.last_error}")
        done["error"] = STATE.last_error
    finally:
        try:
            conn.close()
        except Exception:
            pass
    STATE.last_pass = {"at": now, "steps": [s[0] for s in done["steps"]], "error": done.get("error")}
    return done


def _spawn(target, *args, **kw) -> bool:
    with STATE.lock:
        if STATE.worker is not None and STATE.worker.is_alive():
            return False
        STATE.worker = threading.Thread(target=target, args=args, kwargs=kw, daemon=True, name="data-recorder")
        STATE.worker.start()
        return True


def recorder_driver_job() -> None:
    """APScheduler entry (every minute). Decides nothing itself beyond the
    gates; never raises."""
    try:
        if not active():
            return
        _spawn(run_pass)
    except Exception as e:                       # pragma: no cover
        _audit(f"driver error: {e!r}")


def busy() -> bool:
    w = STATE.worker
    return bool(w is not None and w.is_alive())
