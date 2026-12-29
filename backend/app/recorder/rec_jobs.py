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
#   15:50    Sensex and BankNifty into files of their own (INDEX_RECORDER_20261229, rec_index.py); the Mac is kept
#            awake until 16:10 for it, and until 17:25 when a try failed; a day that stays incomplete is told on Telegram
#   when no recording is due  (REC_COMPACT_20261227) a file in the usual format is changed,
#            once, to the smaller one (rec_compact.py)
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
AWAKE_FOR_INDEX = 16 * 60 + 10          # ── INDEX_RECORDER_20261229 ── awake until the Sensex and BankNifty pull of 15:50 is through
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
            ensure_awake(now, AWAKE_FOR_INDEX)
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
    try:                                         # ── REC_COMPACT_20261227 ── the file is being changed to the smaller
        from app.recorder import rec_compact as RC   # format (the card's button): no pass beside it, the next minute will do
        if RC.STATE["running"]:
            return False
    except Exception:
        pass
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
        _spawn(_driver_pass)                     # ── REC_SWITCH_20261226 ── the pass, then the look for missed days
    except Exception as e:                       # pragma: no cover
        _audit(f"driver error: {e!r}")


def busy() -> bool:
    w = STATE.worker
    return bool(w is not None and w.is_alive())


# ─────────────────────────────────────────────────────────────────────
# ── REC_SWITCH_20261226 ── (TD-369) Backtest → Backfill, admins only: is it recording, the ON / OFF switch,
# and a Telegram message to the owner for a trading day that was not recorded whole.
#   health()        what the card shows: on or off, who decides, what it is doing now, the days missed
#   set_enabled()   the switch (recorder settings "enabled"); SCALP_RECORDER set by the install wins and is said
#   watch_missed()  after every driver pass, only while switched on: one message per missed day to the owner's own
#                   Telegram chat (personal alerts), one early warning per day when nothing is stored in the session,
#                   and one line when a day that was reported is recorded whole after all
# A day is missed when it is a trading day of the last CATCHUP_DAYS days (the days the catch-up still tries), not
# before this computer's first recorded day or the day recording was last switched on, and its final grade is not
# 'clean': graded partial or lost, or still open after ALERT_MIN while the last try failed.
# ─────────────────────────────────────────────────────────────────────
ALERT_MIN = 16 * 60 + 15                 # today is judged from 16:15 (final pull 15:40, retried up to three times)
WARN_FROM_MIN = INCR_FROM + 45           # 10:30: the early "nothing is stored today" warning
STALE_PULL_S = 50 * 60                   # in the session the candles are stored every 30 min
ALERT_RETRY_S = 60 * 60                  # a message that reached no chat is tried again after an hour
ALERTED_KEY = "missed_alerted"
_ENV_ON, _ENV_OFF = ("1", "on", "true", "yes"), ("0", "off", "false", "no")


def switch_source() -> str:
    """Who decides ON / OFF: 'install' (SCALP_RECORDER is set), 'setting' (the switch) or 'default'."""
    if os.environ.get("SCALP_RECORDER", "").strip().lower() in _ENV_ON + _ENV_OFF:
        return "install"
    return "setting" if isinstance(load_settings().get("enabled"), bool) else "default"


def set_enabled(on: bool) -> dict:
    """The switch. Raises ValueError when the install decides (SCALP_RECORDER), so the page can say so."""
    if switch_source() == "install":
        raise ValueError("this install sets recording itself (SCALP_RECORDER), so the switch cannot change it")
    new = {"enabled": bool(on)}
    if on and not enabled():
        new["on_since"] = RP.ist_date(RP.now_ts()).isoformat()   # days before the switch-on are not "missed"
    s = save_settings(new)
    _OFF_SAID[0] = False
    STATE.last_error = None
    STATE.kite_backoff_until = 0
    if not on:
        p, STATE.awake = STATE.awake, None           # the keep-awake helper belongs to the recorder: stop it with it
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
    _audit("switched ON on Backtest → Backfill" if on else "switched OFF on Backtest → Backfill: no pulls, no alerts")
    return s


def why_not(err: Optional[str]) -> str:
    """The reason code of a failed try: login | offline | other."""
    e = (err or "").lower()
    if "no kite session" in e:
        return "login"
    if "could not be reached" in e:
        return "offline"
    return "other"


def _window(today: date) -> list:
    """The trading days the catch-up still tries, oldest first, today included."""
    out, d, stop = [], today, max(RD.CUTOVER, today - timedelta(days=CATCHUP_DAYS))
    while d >= stop:
        if is_trading_day(d):
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def _watch_from(conn, today: date) -> date:
    """The first day that can be 'missed': not before this computer first recorded a day (a new recorder owes
    nothing for the days before it), and not before the day recording was last switched on."""
    first = conn.execute("SELECT MIN(day) FROM day_status").fetchone()[0]
    start = today
    try:
        start = min(today, date.fromisoformat(first)) if first else today
        since = load_settings().get("on_since")
        if since:
            start = max(start, date.fromisoformat(str(since)))
    except Exception:
        pass
    return start


def missed_days(conn, today: date, now: int) -> list:
    """[{day, why}] of the window: why = open (no final grade yet) | partial | lost. Today counts from ALERT_MIN."""
    mod, out, start = RP.mod_of(now), [], _watch_from(conn, today)
    for d in _window(today):
        if d < start or (d == today and mod < ALERT_MIN):
            continue
        st = RP.day_status(conn, d)
        why = "open" if not st.get("final_at") else (None if st.get("quality") == "clean" else str(st.get("quality") or "partial"))
        if why:
            out.append({"day": d.isoformat(), "why": why})
    return out


def _alerted(conn) -> dict:
    try:
        v = json.loads(RD.get_meta(conn, ALERTED_KEY) or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def health(now: Optional[int] = None) -> dict:
    """What the card says. No Kite call, no write: it only reads the recorder's own state."""
    now = RP.now_ts() if now is None else int(now)
    today, mod = RP.ist_date(now), RP.mod_of(now)
    out = {"on": enabled(), "admin": is_admin(), "switch": switch_source(), "state": "off", "code": "off", "day": None,
           "at": None, "why": None, "note": None, "missed": [], "alert": None, "days_back": CATCHUP_DAYS, "supervised":
           os.environ.get("SCALP_SUPERVISED", "").strip().lower() == "systemd"}
    if not out["on"]:
        return out
    if not out["admin"]:
        return dict(out, code="no_licence")
    if not RD.db_path().exists():
        return dict(out, state="wait", code="first")
    err = STATE.last_error
    conn = RD.connect()
    try:
        out["missed"] = missed_days(conn, today, now)
        seen = _alerted(conn)
        told = [seen[m["day"]] for m in out["missed"] if isinstance(seen.get(m["day"]), dict)]
        if told:
            last = max(told, key=lambda a: int(a.get("at") or 0))
            out["alert"] = {"at": int(last.get("at") or 0), "sent": bool(last.get("sent"))}
        trading = is_trading_day(today)
        st = RP.day_status(conn, today) if trading else {}
        out["note"] = why_not(err) if err else None          # a failed try matters only while a day is open
        if trading and RP.OPEN_MIN <= mod < AWAKE_UNTIL and not st.get("final_at"):
            lp = st.get("last_pull_at")
            if lp and now - int(lp) <= STALE_PULL_S:
                return dict(out, state="ok", code="live", at=int(lp), day=today.isoformat())
            if err:
                return dict(out, state="trouble", code="error", why=out["note"], at=int(lp) if lp else None, day=today.isoformat())
            if lp:
                return dict(out, state="trouble", code="live_stale", at=int(lp), day=today.isoformat())
            if mod < INCR_FROM + 10:
                return dict(out, state="wait", code="before_first", day=today.isoformat())
            return dict(out, state="trouble", code="nothing_today", day=today.isoformat())
        days = [d for d in _window(today) if d < today or (trading and mod >= RP.OPEN_MIN)]
        if not days:
            return dict(out, state="wait", code="first")
        d = days[-1]
        s2 = st if d == today else RP.day_status(conn, d)
        if not s2.get("final_at"):
            if err:
                return dict(out, state="trouble", code="day_open", why=out["note"], day=d.isoformat())
            closing = d == today and mod < ALERT_MIN
            return dict(out, state="wait", code="closing" if closing else "catching_up", day=d.isoformat())
        if s2.get("quality") == "clean":
            return dict(out, state="ok", code="day_whole", day=d.isoformat(), at=int(s2.get("final_at") or 0))
        return dict(out, state="trouble", code="day_part", day=d.isoformat(), why=str(s2.get("quality") or "partial"))
    finally:
        conn.close()


def _day_words(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"   # ui-ok: a Telegram line, written as the app writes a day (Mon 16 Nov)


_WHY_DAY = {"open": "not recorded", "lost": "not recorded", "partial": "recorded only in part"}
_WHY_TRY = {"login": "there is no Zerodha login", "offline": "Zerodha could not be reached", "other": "the last try failed"}


def missed_text(due: list, err: Optional[str]) -> str:
    days = ", ".join(f"{_day_words(m['day'])} ({_WHY_DAY.get(m['why'], 'recorded only in part')})" for m in due)
    lines = [("This day was" if len(due) == 1 else "These days were") + f" not recorded whole on this computer: {days}."]
    if err:
        lines.append(f"Why: {_WHY_TRY[why_not(err)]}.")
    if any(m["why"] == "open" for m in due):
        lines.append(f"The app keeps trying for {CATCHUP_DAYS} days while it is open and logged in to Zerodha. "
                     "Contracts that have expired by then cannot be fetched any more.")
    lines.append("A backtest leaves such a day out unless it is downloaded from Dhan. "
                 "Backtest, Backfill shows each day; recording can be switched off there.")
    return "\n".join(lines)


def _tell_owner(title: str, text: str) -> bool:
    """One message to the owner's own Telegram chat(s) (personal alerts). True when it reached at least one."""
    try:
        from app.api import telegram_api as T
        T.notify_system_alert({"title": title, "emoji": "⚠️", "severity": "warning", "message": text, "personal": True})
        return bool(T.last_alert_sent())
    except Exception as e:
        _audit(f"missed-day message not sent: {e!r}")
        return False


def watch_missed(now: Optional[int] = None, *, notify=None) -> dict:
    """After a driver pass. Only while switched on with an admin licence. Never raises."""
    done = {"told": [], "warned": None, "back": []}
    try:
        if not active() or not RD.db_path().exists():
            return done
        now = RP.now_ts() if now is None else int(now)
        today, mod = RP.ist_date(now), RP.mod_of(now)
        tell, err = notify or _tell_owner, STATE.last_error
        conn = RD.connect()
        try:
            seen, changed = _alerted(conn), False

            def due_again(key):
                a = seen.get(key)
                return not isinstance(a, dict) or (not a.get("sent") and now - int(a.get("at") or 0) >= ALERT_RETRY_S)

            miss = missed_days(conn, today, now)
            open_now = {m["day"] for m in miss}
            # a day that was reported and is recorded whole after all
            back = [k for k, a in seen.items() if "#" not in k and isinstance(a, dict) and a.get("sent") and k not in open_now
                    and RP.day_status(conn, date.fromisoformat(k)).get("quality") == "clean"]
            if back:
                tell("MARKET DATA RECORDED", ("This day is" if len(back) == 1 else "These days are") + " recorded whole after all: "
                     + ", ".join(_day_words(k) for k in sorted(back)) + ".")
                for k in back:
                    seen.pop(k, None)
                done["back"], changed = sorted(back), True
            # the wait for the pull or the catch-up ends only when a try has failed
            due = [m for m in miss if due_again(m["day"]) and (m["why"] != "open" or err)]
            if due:
                sent = bool(tell("MARKET DATA NOT RECORDED", missed_text(due, err)))
                for m in due:
                    seen[m["day"]] = {"at": now, "why": m["why"], "sent": sent}
                done["told"], changed = [m["day"] for m in due], True
                _audit(f"missed days told on Telegram ({'sent' if sent else 'no chat took it'}): {', '.join(done['told'])}")
            # early warning, once a day: the session runs and nothing is stored
            key = today.isoformat() + "#now"
            if err and is_trading_day(today) and WARN_FROM_MIN <= mod < RP.CLOSE_MIN and due_again(key):
                lp = RP.day_status(conn, today).get("last_pull_at")
                if not lp or now - int(lp) > STALE_PULL_S:
                    sent = bool(tell("MARKET DATA IS NOT BEING RECORDED",
                                     f"Nothing is stored for today ({_day_words(today.isoformat())}): {_WHY_TRY[why_not(err)]}.\n"
                                     "Once Zerodha is logged in the app stores the day by itself. On an expiry day the "
                                     "expiring contracts cannot be fetched after 15:30.\n"
                                     "Recording can be switched off on Backtest, Backfill."))
                    seen[key] = {"at": now, "why": why_not(err), "sent": sent}
                    done["warned"], changed = today.isoformat(), True
                    _audit(f"not recording today, told on Telegram ({'sent' if sent else 'no chat took it'})")
            keep = (today - timedelta(days=2 * CATCHUP_DAYS)).isoformat()
            for k in [k for k in seen if k[:10] < keep]:
                seen.pop(k, None)
                changed = True
            if changed:
                RD.set_meta(conn, ALERTED_KEY, json.dumps(seen, sort_keys=True))
                conn.commit()
        finally:
            conn.close()
    except Exception as e:
        _audit(f"missed-day check failed: {e!r}")
    return done


def _driver_pass() -> None:
    # ── REC_COMPACT_20261227 ── (TD-378) the last step runs on this same worker, so never beside a pass: an
    # older file is changed to the smaller format once, when no recording is due (rec_compact.py). Needs no Kite.
    run_pass()
    watch_missed()
    from app.recorder import rec_index as RX          # ── INDEX_RECORDER_20261229 ── Sensex and BankNifty, evenings only, on this same worker
    RX.run()
    RX.watch()
    from app.recorder import rec_compact as RC
    RC.auto()
