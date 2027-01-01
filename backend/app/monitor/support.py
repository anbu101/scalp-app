# backend/app/monitor/support.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
#
# The support door: a portal admin on Fleet Monitor (or Claude through the
# scalp-support command) asks this machine for its logs, settings or health,
# changes an allow-listed setting, or restarts the app. The machine does the
# work; the portal only asks.
#
# TRANSPORT. Nothing inbound. The Fleet Monitor shipper already POSTs to the
# droplet (every 5 s in market hours, every 30 s otherwise); the droplet's
# reply carries the waiting requests ("support": [...]) and the app answers
# them in its next POST ("support_results": [...]). Works for a VPS and a
# laptop behind any router alike; Tailscale is not needed.
#
# A REQUEST  {"id", "kind", "args", "by", "exp", "sig"}; sig = HMAC-SHA256 with
# this install's licence key over "id\nkind\nexp\ncanonical-json(args)". The
# droplet knows the licence key (it is the device key); nobody else does. A
# request older than 10 minutes, with a bad signature, or seen before is
# refused. Each id is remembered (outbox.db) so a re-sent request is never run
# twice — above all a restart.
#
# KINDS
#   logs      the last lines of a day's log (default today), filtered by a
#             pattern, errors only, or a time window; or the list of log days
#   settings  version, licence level, global switch, app settings and every
#             strategy config — never broker credentials, the Telegram token or
#             the relay config (those files are not even opened; and any key
#             that looks like a secret is hidden on top)
#   health    version, uptime, memory (# ── HEALTH_MEM_20261216 ──), disk, load, Kite session, open legs, outbox,
#             last backup, last error lines
#   set       ONE allow-listed setting: a strategy's lots (clamped to the
#             licence cap like every save), its trade_execution_mode (LIVE and
#             PAPER_LIVE need the live_trading entitlement AND "confirm": true),
#             or the global trade switch. A .bak copy is kept, the change is
#             audited, the user sees a banner (and admin users a Telegram note).
#   restart   the app restarts itself (systemd on a VPS, the relauncher on a
#             laptop). Refused while a LIVE leg is open unless "confirm": true.
#   update    # ── REMOTE_UPDATE_20261216 ── (TD-255) VPS only: install the version
#             the licence server offers (Min App Ver) and restart, through
#             scalp-updater. Refused in market hours (Mon–Fri 09:00–15:50 IST)
#             or with a LIVE leg open unless "confirm": true. A desktop app
#             refuses: it updates from its own banner.
#   rollback  VPS only: back to the version installed before; same guards.
#
# THE USER'S SWITCH. ~/.scalp-app/state/support.json {"enabled": bool}; on by
# default. Off: every request is answered with an error saying so (the portal
# shows the switch state too).
#
# Never raises into the shipper: handle() always returns a result dict.
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.event_bus.audit_logger import write_audit_log
from app.monitor import outbox
from app.utils.market_hours import FNO_CLOSE   # ── MARKET_CLOCK_20261224 ──

KINDS = ("logs", "settings", "health", "set", "restart", "kill",   # ── TG_COMMANDS_20261215 ── kill = /exitall
         "update", "rollback")                                  # ── REMOTE_UPDATE_20261216 ── VPS only
MAX_AGE_S = 600                 # a request expires 10 min after the portal made it
CLOCK_SLACK_S = 120             # a machine clock up to 2 min off is tolerated
MAX_RESULT_BYTES = 900_000      # one answer (the droplet takes 4 MB a POST)
LOG_TAIL_DEFAULT = 400
LOG_TAIL_MAX = 5000
ERROR_RE = re.compile(r"ERROR|CRITICAL|Traceback|Exception|\[ERR", re.I)
SECRET_KEY_RE = re.compile(r"token|secret|password|passwd|api_key|apikey|access_key|auth|credential|totp|private", re.I)
NEVER_READ = ("zerodha", "angelone", "relay_config.json", "telegram_config.json", "license")
MODE_KEY = "trade_execution_mode"
MODE_VALUES = ("OFF", "PAPER", "LIVE", "PAPER_LIVE")
LIVE_MODES = ("LIVE", "PAPER_LIVE")
RESTART_DELAY_S = 8.0           # the answer ships before the process exits
NOTICES_MAX = 20
_IST = timezone(timedelta(hours=5, minutes=30))
_lock = threading.Lock()


# ── paths ────────────────────────────────────────────────────────────
def _home() -> Path:
    return Path.home() / ".scalp-app"


def _state_file() -> Path:
    return _home() / "state" / "support.json"


def _notices_file() -> Path:
    return _home() / "state" / "support_notices.json"


def _log_dir() -> Path:
    return _home() / "logs"


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, p)


# ── the user's switch and the banner ─────────────────────────────────
def enabled() -> bool:
    st = _read_json(_state_file(), {})
    return bool(st.get("enabled", True)) if isinstance(st, dict) else True


def set_enabled(on: bool, by: str = "user") -> bool:
    with _lock:
        st = _read_json(_state_file(), {})
        st = st if isinstance(st, dict) else {}
        st.update(enabled=bool(on), changed_at=time.time(), changed_by=str(by)[:40])
        _write_json(_state_file(), st)
    write_audit_log(f"[SUPPORT] remote support switched {'ON' if on else 'OFF'} by {by}")
    return bool(on)


def notices() -> List[Dict[str, Any]]:
    n = _read_json(_notices_file(), [])
    return [x for x in n if isinstance(x, dict)] if isinstance(n, list) else []


def add_notice(text: str, by: str) -> None:
    with _lock:
        n = notices()
        n.append({"ts": time.time(), "by": str(by)[:40], "text": str(text)[:300]})
        _write_json(_notices_file(), n[-NOTICES_MAX:])


def dismiss_notices() -> None:
    with _lock:
        _write_json(_notices_file(), [])


# ── the signature ────────────────────────────────────────────────────
def canonical_args(args: Any) -> str:
    return json.dumps(args if isinstance(args, dict) else {}, sort_keys=True, separators=(",", ":"), default=str)


def sign(key: str, req_id: str, kind: str, exp: float, args: Any) -> str:
    msg = f"{req_id}\n{kind}\n{int(exp)}\n{canonical_args(args)}".encode()
    return hmac.new(str(key).strip().upper().encode(), msg, hashlib.sha256).hexdigest()


def verify(req: Any, key: str, now: Optional[float] = None) -> Optional[str]:
    """None when the request is good, else why it is refused."""
    now = time.time() if now is None else now
    if not isinstance(req, dict):
        return "not a request"
    rid, kind = str(req.get("id") or ""), str(req.get("kind") or "")
    if not re.match(r"^[A-Za-z0-9_-]{8,64}$", rid):
        return "bad request id"
    if kind not in KINDS:
        return f"unknown kind {kind[:20]!r}"
    try:
        exp = float(req.get("exp"))
    except Exception:
        return "no expiry"
    if exp < now - CLOCK_SLACK_S:
        return "request expired"
    if exp > now + MAX_AGE_S + CLOCK_SLACK_S:
        return "expiry too far ahead"
    if not key or not hmac.compare_digest(str(req.get("sig") or ""), sign(key, rid, kind, exp, req.get("args"))):
        return "bad signature"
    return None


# ── helpers ──────────────────────────────────────────────────────────
def _redact(x: Any, depth: int = 0) -> Any:
    if depth > 12:
        return "…"
    if isinstance(x, dict):
        return {k: ("<hidden>" if SECRET_KEY_RE.search(str(k)) else _redact(v, depth + 1)) for k, v in x.items()}
    if isinstance(x, list):
        return [_redact(v, depth + 1) for v in x[:500]]
    return x


def _cap(data: Dict[str, Any], key: str) -> Dict[str, Any]:
    """Drop the oldest lines of data[key] until the answer fits MAX_RESULT_BYTES."""
    lines = data.get(key)
    if not isinstance(lines, list):
        return data
    while lines and len(json.dumps(data, default=str)) > MAX_RESULT_BYTES:
        cut = max(1, len(lines) // 10)
        del lines[:cut]
        data["truncated"] = True
    return data


def _today() -> str:
    return datetime.now(_IST).strftime("%Y-%m-%d")


def _version() -> Optional[str]:
    try:
        from app.license.version_check import _read_current_version
        return _read_current_version()
    except Exception:
        return None


def _path_get(obj: Any, dotted: str):
    cur = obj
    for seg in dotted.split("."):
        if isinstance(cur, list) and seg.isdigit():
            i = int(seg)
            if i >= len(cur):
                return None
            cur = cur[i]
        elif isinstance(cur, dict):
            cur = cur.get(seg)
        else:
            return None
        if cur is None:
            return None
    return cur


def _path_set(obj: Any, dotted: str, value: Any) -> None:
    segs = dotted.split(".")
    cur = obj
    for seg in segs[:-1]:
        if isinstance(cur, list) and seg.isdigit():
            cur = cur[int(seg)]
        else:
            if not isinstance(cur.get(seg), (dict, list)):
                cur[seg] = {}
            cur = cur[seg]
    last = segs[-1]
    if isinstance(cur, list) and last.isdigit():
        cur[int(last)] = value
    else:
        cur[last] = value


def _lots_paths(strategy: str) -> List[str]:
    try:
        from app.config.lots_whitelist import LOTS_PATHS, PAPER_LOTS_KEY
        paths = list(LOTS_PATHS.get(strategy) or [])
        return paths + [f"{PAPER_LOTS_KEY}.{p.replace('.', '/')}" for p in paths]
    except Exception:
        return []


def _clamp_lots(v: Any):
    """The same ceiling as every Settings save (config_routes._clamp_lots)."""
    try:
        from app.routes.config_routes import _clamp_lots as _c
        return _c(v)
    except Exception:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) < 0:
            return None
        return int(v)


def _entitlements() -> Dict[str, Any]:
    try:
        from app.license import license_state
        return dict(license_state.ENTITLEMENTS or {})
    except Exception:
        return {}


def _ui_level() -> str:
    try:
        from app.license import license_state
        return license_state.ui_level()
    except Exception:
        return "standard"


def _backup(path: Path) -> Optional[str]:
    try:
        if path.exists():
            bak = path.with_name(path.name + ".bak-support-" + datetime.now(_IST).strftime("%Y%m%d-%H%M%S"))
            shutil.copy2(path, bak)
            return str(bak)
    except Exception:
        pass
    return None


# ── kinds ────────────────────────────────────────────────────────────
def do_logs(args: Dict[str, Any]) -> Dict[str, Any]:
    d = _log_dir()
    if args.get("list"):
        files = sorted(d.glob("*.log"), reverse=True)[:60]
        return {"days": [{"file": f.name, "size_bytes": f.stat().st_size} for f in files]}
    which = str(args.get("file") or args.get("day") or _today())
    if which == "backend":
        f = d / "backend.log"
    elif re.match(r"^\d{4}-\d{2}-\d{2}$", which):
        f = d / f"{which}.log"
    else:
        raise ValueError("day must be YYYY-MM-DD, or file 'backend'")
    if not f.exists():
        return {"file": f.name, "total_lines": 0, "matched": 0, "lines": [], "missing": True}
    pat = None
    g = str(args.get("grep") or "").strip()
    if g:
        try:
            pat = re.compile(g, re.I)
        except re.error:
            pat = re.compile(re.escape(g), re.I)
    errors = bool(args.get("errors"))
    t_from, t_to = str(args.get("from") or "")[:5], str(args.get("to") or "")[:5]
    tail = args.get("tail")
    try:
        tail = min(LOG_TAIL_MAX, max(1, int(tail))) if tail is not None else LOG_TAIL_DEFAULT
    except Exception:
        tail = LOG_TAIL_DEFAULT
    total = matched = 0
    keep: List[str] = []
    with f.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            total += 1
            line = line.rstrip("\n")
            if errors and not ERROR_RE.search(line):
                continue
            if pat and not pat.search(line):
                continue
            if t_from or t_to:
                hhmm = line[1:6] if line[:1] == "[" else ""
                if (t_from and hhmm and hhmm < t_from) or (t_to and hhmm and hhmm > t_to):
                    continue
            matched += 1
            keep.append(line[:2000])
            if len(keep) > tail:
                del keep[0]
    out = {"file": f.name, "size_bytes": f.stat().st_size, "total_lines": total, "matched": matched,
           "tail": tail, "lines": keep, "truncated": matched > len(keep)}
    return _cap(out, "lines")


def do_settings(args: Dict[str, Any]) -> Dict[str, Any]:
    home = _home()
    only = str(args.get("strategy") or "").strip().upper()
    strategies: Dict[str, Any] = {}
    sdir = home / "strategies"
    if sdir.is_dir():
        for f in sorted(sdir.glob("*.json")):
            sid = f.stem
            if only and sid.upper() != only:
                continue
            strategies[sid] = _redact(_read_json(f, {"unreadable": True}))
            if sid == "EMC_V1" and "unreadable" not in strategies[sid]:   # ── EMBER_F_20270101 ── a file from before the new edition: what the app runs
                from app.config.strategy_loader import ember_settings
                strategies[sid] = ember_settings(strategies[sid])
    try:
        from app.config.lots_whitelist import LOTS_PATHS
        lots_paths = {k: v for k, v in LOTS_PATHS.items() if not only or k.upper() == only}
    except Exception:
        lots_paths = {}
    return {"version": _version(), "ui_level": _ui_level(), "entitlements": _redact(_entitlements()),
            "support_on": enabled(),
            "global_config": _redact(_read_json(home / "global_config.json", {})),
            "app_settings": _redact(_read_json(home / "app_settings.json", {})) if not only else None,
            "strategies": strategies, "lots_paths": lots_paths, "mode_key": MODE_KEY, "mode_values": list(MODE_VALUES),
            "never_read": list(NEVER_READ)}


def _open_live_legs() -> Optional[int]:
    """How many LIVE legs are open now (the shipper's own snapshot); None when unknown."""
    try:
        from app.monitor import snapshot
        s = snapshot.build()
        if not isinstance(s, dict) or s.get("error"):
            return None
        return int((s.get("totals") or {}).get("open_legs") or 0)
    except Exception:
        return None


def _memory() -> Dict[str, Any]:
    """# ── HEALTH_MEM_20261216 ── (TD-249) the app process's memory now and its peak, in MB, for the nightly
    health report (a slow leak shows as rss_mb climbing night after night). Linux reads /proc;
    a Mac falls back to getrusage (peak) and ps (now); anything unreadable is left out."""
    out: Dict[str, Any] = {}
    try:
        txt = Path("/proc/self/status").read_text()
        for key, name in (("VmRSS", "rss_mb"), ("VmHWM", "peak_mb")):
            m = re.search(r"^" + key + r":\s+(\d+)\s+kB", txt, re.M)
            if m:
                out[name] = round(int(m.group(1)) / 1024, 1)
    except Exception:
        pass
    if "peak_mb" not in out:
        try:
            import resource
            import sys
            mx = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss       # bytes on a Mac, kB on Linux
            out["peak_mb"] = round(mx / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)
        except Exception:
            pass
    if "rss_mb" not in out:
        try:
            import subprocess
            r = subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, timeout=5)
            out["rss_mb"] = round(int(r.stdout.strip()) / 1024, 1)
        except Exception:
            pass
    return out


def do_health(args: Dict[str, Any]) -> Dict[str, Any]:
    import platform
    import sys
    now = time.time()
    out: Dict[str, Any] = {"now_ist": datetime.now(_IST).strftime("%Y-%m-%d %H:%M:%S"), "version": _version(),
                           "ui_level": _ui_level(), "support_on": enabled(),
                           "python": sys.version.split()[0], "os": platform.platform(),
                           "supervised": os.environ.get("SCALP_SUPERVISED") or "desktop", "pid": os.getpid()}
    try:
        from app.api import system_restart_routes as SR
        out["boot_id"], out["uptime_s"] = SR.BOOT_ID, round(now - SR.STARTED_AT)
    except Exception:
        pass
    out["memory"] = _memory()   # ── HEALTH_MEM_20261216 ──
    try:   # ── REMOTE_UPDATE_20261216 ── a VPS: the last update / roll-back and whether one can go back
        from app.api import vps_update_routes as VU
        if VU.supervised():
            st = VU.read_status()
            prev = (_read_json(VU.vps_dir() / "update-state.json", {}) or {}).get("previous")
            out["vps_update"] = {"state": st.get("state"), "message": str(st.get("message") or "")[:200],
                                 "to_version": st.get("to_version"), "previous": prev}
    except Exception:
        pass
    try:
        u = shutil.disk_usage(str(_home()))
        out["disk"] = {"free_gb": round(u.free / 1e9, 2), "total_gb": round(u.total / 1e9, 2),
                       "used_pct": round(100 * (u.total - u.free) / u.total, 1)}
    except Exception:
        pass
    try:
        out["load_avg"] = [round(x, 2) for x in os.getloadavg()]
    except Exception:
        pass
    try:
        from app.monitor import snapshot
        out["kite"] = snapshot.broker_status(now)
        s = snapshot.build()
        if isinstance(s, dict) and not s.get("error"):
            t = s.get("totals") or {}
            out["live"] = {"market_open": bool(s.get("market_open")), "open_legs": t.get("open_legs"),
                           "net": t.get("net"), "realised": t.get("realised"), "unrealised": t.get("unrealised"),
                           "strategies": [{"id": r.get("id"), "codename": r.get("codename"), "mode": r.get("mode"),
                                           "state": r.get("state"), "open_legs": r.get("open_legs")}
                                          for r in (s.get("rows") or [])]}
        elif isinstance(s, dict):
            out["live"] = {"error": s.get("error")}
    except Exception as e:
        out["live"] = {"error": repr(e)[:200]}
    try:
        out["outbox_unsent"] = outbox.unsent_count()
    except Exception:
        pass
    try:
        from app.license import license_state
        out["license"] = {"expires_at": license_state.LICENSE_EXPIRES_AT, "grace_days_left": license_state.grace_days_left(),
                          "max_lots": (license_state.ENTITLEMENTS or {}).get("max_lots"),
                          "live_trading": (license_state.ENTITLEMENTS or {}).get("live_trading")}
    except Exception:
        pass
    bs = _home() / "vps" / "backup-status.json"
    if bs.exists():
        out["last_backup"] = _redact(_read_json(bs, {}))
    try:
        lg = do_logs({"errors": True, "tail": 20})
        out["last_errors"] = lg.get("lines", [])
        out["log"] = {"file": lg.get("file"), "lines": lg.get("total_lines"), "size_bytes": lg.get("size_bytes")}
    except Exception:
        pass
    return out


def do_set(args: Dict[str, Any], by: str) -> Dict[str, Any]:
    path = str(args.get("path") or "").strip()
    strategy = str(args.get("strategy") or "").strip().upper()
    value = args.get("value")
    confirm = args.get("confirm") is True
    if path == "global.trade_on" or (not strategy and path == "trade_on"):
        if not isinstance(value, bool):
            raise ValueError("trade_on must be true or false")
        from app.config.global_loader import GLOBAL_CONFIG_PATH, load_global_config, save_global_config
        cfg = load_global_config()
        before = cfg.get("trade_on")
        bak = _backup(GLOBAL_CONFIG_PATH)
        cfg["trade_on"] = value
        save_global_config(cfg)
        text = f"global trade switch {'ON' if value else 'OFF'} (was {'ON' if before else 'OFF'})"
        note = ""                       # ── ACCOUNT_GUARD_20261224 ── /resume does not lift "no new trades today"
        if value:
            from app.risk import account_guard as _ag
            if _ag.no_new_trades():
                note = "\"No new trades today\" is still set on this machine; lift it on its Dashboard"
                text += f". {note}"
        _announce(text, by)
        return {"setting": "global.trade_on", "before": before, "after": value, "backup": bak, "note": note}
    if not re.match(r"^[A-Z0-9_]{2,20}$", strategy):
        raise ValueError("strategy is required (e.g. VET_V1)")
    from app.config.strategy_loader import _get_strategy_path, load_strategy_config_ex, save_strategy_config
    cfg, unreadable = load_strategy_config_ex(strategy)
    if unreadable:   # ── AUDIT_FIXES_20261224 ── (DEF-256) these are the defaults: never store them over the file
        raise ValueError(f"the settings of {strategy} could not be loaded. Nothing has been changed.")
    if not isinstance(cfg, dict) or not cfg:
        raise ValueError(f"no config for {strategy}")
    clamped = False
    if path == MODE_KEY:
        v = str(value or "").strip().upper()
        if v not in MODE_VALUES:
            raise ValueError(f"mode must be one of {', '.join(MODE_VALUES)}")
        if v in LIVE_MODES:
            if not _entitlements().get("live_trading", False):
                raise ValueError("this licence has no live trading; the mode stays as it is")
            if not confirm:
                raise ValueError("switching to LIVE needs confirm: true")
        new_value: Any = v
    elif path in _lots_paths(strategy):
        try:
            n = int(value)
        except Exception:
            raise ValueError("lots must be a whole number")
        v2 = _clamp_lots(n)
        if v2 is None:
            raise ValueError("lots must be 0 or more")
        clamped = v2 != n
        new_value = v2
    else:
        # ── SUPPORT_MIRROR_20261215 ── any other setting of the strategy file, typed as the file has it (the
        # portal's Settings tab mirrors the app's page); a key the file does not have needs vtype to be created.
        if SECRET_KEY_RE.search(path):
            raise ValueError(f"{path!r} is not a setting support may change")
        cur = _path_get(cfg, path)
        vt = str(args.get("vtype") or "")
        if cur is None and vt not in VTYPES:
            raise ValueError(f"{path!r} is not a setting of {strategy} (its file has no such key); the allow-listed quick paths "
                             f"are {MODE_KEY}, {', '.join(_lots_paths(strategy)) or '(no lots paths)'} and global.trade_on")
        new_value = _coerce_setting(cur, vt, value)
    before = _path_get(cfg, path)
    bak = _backup(_get_strategy_path(strategy))
    _path_set(cfg, path, new_value)
    if strategy == "VET_V1" and path == "hedge_max_premium":   # the app's page keeps the wing flag in step with the price
        cfg["hedge_enabled"] = bool(float(new_value or 0) > 0)
    save_strategy_config(strategy, cfg)
    text = f"{strategy} {path}: {before!r} → {new_value!r}" + (" (clamped to the licence cap)" if clamped else "")
    _announce(text, by)
    return {"setting": f"{strategy}.{path}", "before": before, "after": new_value, "clamped": clamped, "backup": bak}


VTYPES = ("bool", "int", "float", "str", "json")


def _coerce_setting(cur: Any, vt: str, value: Any) -> Any:
    """── SUPPORT_MIRROR_20261215 ── the value a support change carries, typed as the file has the key (or as vtype
    says for a new key); ValueError says what is wrong. A whole number stays int; a fraction on an int key is kept
    as a number, as the app's own Settings page would save it."""
    kind = vt or ("bool" if isinstance(cur, bool) else "int" if isinstance(cur, int) else "float" if isinstance(cur, float)
                  else "json" if isinstance(cur, (dict, list)) else "str")
    if kind == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("true", "on", "1", "yes"):
            return True
        if s in ("false", "off", "0", "no"):
            return False
        raise ValueError(f"{'must be true or false'}")
    if kind in ("int", "float"):
        if isinstance(value, bool):
            raise ValueError("must be a number")
        try:
            f = float(value)
        except (TypeError, ValueError):
            raise ValueError("must be a number")
        return int(f) if f == int(f) else f
    if kind == "json":
        v = value
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                raise ValueError("must be JSON")
        if not isinstance(v, (dict, list)):
            raise ValueError("must be a list or an object")
        if isinstance(cur, (dict, list)) and type(v) is not type(cur):
            raise ValueError(f"must stay a {type(cur).__name__}")
        return v
    return str(value if value is not None else "")[:400]


def _announce(text: str, by: str) -> None:
    """Audit line, in-app banner, bell, and (admin users) a Telegram note."""
    write_audit_log(f"[SUPPORT] setting changed by support ({by}): {text}")
    try:
        add_notice(text, by)
    except Exception:
        pass
    try:
        from app.event_bus.inapp_events import record_alert
        record_alert("SUPPORT_CHANGE", f"Changed by support ({by}): {text}", severity="info", mode="live")
    except Exception:
        pass
    if _ui_level() == "admin":
        try:
            from app.api.telegram_api import notify_system_alert
            notify_system_alert({"title": "Settings changed by support", "message": f"{text}\nby {by}", "severity": "info"})
        except Exception:
            pass


def do_restart(args: Dict[str, Any], by: str) -> Dict[str, Any]:
    confirm = args.get("confirm") is True
    n = _open_live_legs()
    if n and not confirm:
        raise ValueError(f"refused: {n} LIVE leg(s) open on this machine; send confirm: true to restart anyway")
    from app.api import system_restart_routes as SR
    old = SR.EXIT_DELAY_S
    SR.EXIT_DELAY_S = RESTART_DELAY_S          # the answer below ships before the process exits
    try:
        status, body = SR.request_restart({"confirm": SR.CONFIRM_WORD})
    finally:
        SR.EXIT_DELAY_S = old
    if status != 200:
        raise ValueError(str(body.get("error") or f"restart refused (HTTP {status})"))
    write_audit_log(f"[SUPPORT] restart requested by support ({by}); open LIVE legs: {n}")
    try:
        add_notice("The app was restarted by support" + (f" with {n} LIVE leg(s) open" if n else ""), by)
    except Exception:
        pass
    return {"restarting": True, "boot_id": body.get("boot_id"), "exits_in_s": RESTART_DELAY_S, "open_live_legs": n,
            "supervised": "systemd" if body.get("launcher_pid") is None else "relauncher"}


# ── REMOTE_UPDATE_20261216 ── (TD-255) update / roll back a VPS from the portal or Telegram
MARKET_OPEN_IST = (9, 0)
# ── MARKET_CLOCK_20261224 ── (DEF-251) 5 min after the options close, 15:50 (was 15:35, from the 15:30 close)
MARKET_CLOSE_IST = divmod(FNO_CLOSE.hour * 60 + FNO_CLOSE.minute + 5, 60)


def _market_hours(now: Optional[float] = None) -> bool:
    t = datetime.fromtimestamp(time.time() if now is None else now, _IST)
    return t.weekday() < 5 and MARKET_OPEN_IST <= (t.hour, t.minute) < MARKET_CLOSE_IST


def _update_guard(args: Dict[str, Any], what: str) -> Optional[int]:
    """Refuses (ValueError) off a VPS, while an update runs, in market hours or with LIVE legs open unless
    confirmed; returns the open LIVE legs."""
    from app.api import vps_update_routes as VU
    if not VU.supervised():
        raise ValueError(f"refused: only a VPS install can {what} remotely; a desktop app updates from its own banner")
    if (VU.vps_dir() / "update-request.json").exists() or VU.read_status().get("state") in VU.RUNNING_STATES:
        raise ValueError("refused: an update is already in progress on this server")
    confirm = args.get("confirm") is True
    n = _open_live_legs()
    if not confirm and _market_hours():
        raise ValueError(f"refused: market hours (09:00–{MARKET_CLOSE_IST[0]:02d}:{MARKET_CLOSE_IST[1]:02d} IST) — "   # ── MARKET_CLOCK_20261224 ──
                         f"{what} restarts the app and its strategies; "
                         "send confirm: true to do it anyway")
    if n and not confirm:
        raise ValueError(f"refused: {n} LIVE leg(s) open on this machine; send confirm: true to {what} anyway")
    return n


def _write_request_later(body: Dict[str, Any], by: str, what: str) -> None:
    """The request file starts scalp-updater at once (it restarts the app): write it a few seconds on, so this
    answer ships first."""
    from app.api import vps_update_routes as VU

    def go() -> None:
        try:
            d = VU.vps_dir()
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f".update-request.{os.getpid()}"
            tmp.write_text(json.dumps(body))
            os.replace(tmp, d / "update-request.json")
            write_audit_log(f"[SUPPORT][VPS_UPDATE] {what} requested by support ({by}): {json.dumps(body)}"[:400])
        except Exception as e:
            write_audit_log(f"[SUPPORT][VPS_UPDATE] {what} request could not be written: {e!r}"[:300])

    t = threading.Timer(UPDATE_DELAY_S, go)
    t.daemon = True
    t.start()


UPDATE_DELAY_S = RESTART_DELAY_S


def do_update(args: Dict[str, Any], by: str) -> Dict[str, Any]:
    """Install the version the licence server offers (Min App Ver), or the one named."""
    from app.api import vps_update_routes as VU
    n = _update_guard(args, "update")
    cur = VU.current_version()
    want = str(args.get("version") or "").strip().lstrip("vV")
    if not want:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) asked afresh; a failed read refuses, never an earlier answer
        try:
            want = VU.latest_version(force=True, strict=True)
        except Exception as e:
            raise ValueError(f"refused: {e}")
    if not want:
        raise ValueError(f"refused: no update is offered — Min App Ver (License Admin) is not above v{cur}")
    if VU._vtuple(want) is None:
        raise ValueError(f"not a version: {want!r}")
    if want == cur:
        raise ValueError(f"refused: already running v{cur}")
    _write_request_later({"version": want, "requested_at": datetime.now(_IST).strftime("%Y-%m-%dT%H:%M:%S%z"),
                          "from_version": cur, "by": by}, by, f"update to v{want}")
    try:
        add_notice(f"Updating to v{want}: the app restarts in a few minutes (asked by support)", by)
    except Exception:
        pass
    return {"requested": True, "action": "update", "from_version": cur, "to_version": want,
            "starts_in_s": UPDATE_DELAY_S, "open_live_legs": n}


def do_rollback(args: Dict[str, Any], by: str) -> Dict[str, Any]:
    """Back to the version installed before this one (scalp-update rollback)."""
    from app.api import vps_update_routes as VU
    n = _update_guard(args, "roll back")
    cur = VU.current_version()
    st = _read_json(VU.vps_dir() / "update-state.json", {}) or {}
    prev = str(st.get("previous") or "")
    if not prev or prev == cur:
        raise ValueError("refused: there is no previous version on this server")
    _write_request_later({"action": "rollback", "requested_at": datetime.now(_IST).strftime("%Y-%m-%dT%H:%M:%S%z"),
                          "from_version": cur, "to_version": prev, "by": by}, by, f"roll back to v{prev}")
    try:
        add_notice(f"Going back to v{prev}: the app restarts in a minute (asked by support)", by)
    except Exception:
        pass
    return {"requested": True, "action": "rollback", "from_version": cur, "to_version": prev,
            "starts_in_s": UPDATE_DELAY_S, "open_live_legs": n}


# ── TG_COMMANDS_20261215 ── (TD-236) /exitall from the admins' Telegram group: the app's own KILL on every LIVE strategy
def do_kill(args: Dict[str, Any], by: str) -> Dict[str, Any]:
    """Start the KILL (close all, cancel GTTs, verify flat, then PAPER) for every eligible strategy, or the one named,
    in the background; answer at once with what was started (the droplet then watches the report for flat)."""
    if args.get("confirm") is not True:
        raise ValueError("refused: exit all needs confirm: true")
    from app.execution import kill_switch
    elig = kill_switch.eligibility()
    want = str(args.get("strategy") or "").strip().upper()
    if want and want not in elig:
        raise ValueError(f"unknown strategy {want}")
    sids = [s for s, e in elig.items() if e.get("eligible") and not e.get("in_flight") and (not want or s == want)]
    busy = [s for s, e in elig.items() if e.get("eligible") and e.get("in_flight") and (not want or s == want)]
    n = _open_live_legs()

    def one(sid: str) -> None:
        try:
            r = kill_switch.kill(sid)
            write_audit_log(f"[SUPPORT] KILL {sid} (exit all by {by}): ok={r.get('ok')} "
                            f"{str(r.get('error') or r.get('left') or r.get('detail') or '')[:300]}")
        except Exception as e:
            write_audit_log(f"[SUPPORT] KILL {sid} (exit all by {by}) failed: {e!r}"[:300])

    def run() -> None:      # ── ACCOUNT_GUARD_20261224 ── side by side, like "Close everything": one that has to wait does not hold up the others
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="exit-all") as pool:
            list(pool.map(one, sids))

    if sids:
        threading.Thread(target=run, name="support-exit-all", daemon=True).start()
        write_audit_log(f"[SUPPORT] exit all requested by support ({by}): KILL {', '.join(sids)}; open LIVE legs: {n}")
        try:
            add_notice(f"Exit all (KILL) started by support for {', '.join(sids)}", by)
        except Exception:
            pass
    return {"started": sids, "already_running": busy, "open_live_legs": n,
            "note": "" if sids or busy else "no strategy is LIVE on this machine"}


# ── the door ─────────────────────────────────────────────────────────
def handle(req: Any, key: str, now: Optional[float] = None) -> Dict[str, Any]:
    """One request → one result {"id", "ok", "data"|"error", "ts", "by"}. Never raises."""
    now = time.time() if now is None else now
    rid = str(req.get("id") or "")[:64] if isinstance(req, dict) else ""
    by = str(req.get("by") or "?")[:40] if isinstance(req, dict) else "?"
    kind = str(req.get("kind") or "")[:20] if isinstance(req, dict) else ""
    res: Dict[str, Any] = {"id": rid, "ts": now, "by": by, "kind": kind}
    why = verify(req, key, now)
    if why:
        res.update(ok=False, error=why)
        write_audit_log(f"[SUPPORT] refused {kind or '?'} request {rid[:12]} from {by}: {why}")
        return res
    if outbox.remembered(rid):
        res.update(ok=False, error="this request was handled before (the answer was lost, e.g. in a restart) — ask again")
        return res
    outbox.remember(rid)
    if not enabled():
        res.update(ok=False, error="remote support is switched off on this machine (Connections → Remote support)")
        write_audit_log(f"[SUPPORT] {kind} request from {by} refused: remote support is off")
        return res
    args = req.get("args") if isinstance(req.get("args"), dict) else {}
    try:
        if kind == "logs":
            data = do_logs(args)
        elif kind == "settings":
            data = do_settings(args)
        elif kind == "health":
            data = do_health(args)
        elif kind == "set":
            data = do_set(args, by)
        elif kind == "restart":
            data = do_restart(args, by)
        elif kind == "kill":   # ── TG_COMMANDS_20261215 ──
            data = do_kill(args, by)
        elif kind == "update":   # ── REMOTE_UPDATE_20261216 ──
            data = do_update(args, by)
        elif kind == "rollback":   # ── REMOTE_UPDATE_20261216 ──
            data = do_rollback(args, by)
        else:
            raise ValueError("unknown kind")
        res.update(ok=True, data=data)
        if kind in ("logs", "settings", "health"):
            write_audit_log(f"[SUPPORT] {kind} read by support ({by}) {canonical_args(args)[:200]}")
    except Exception as e:
        res.update(ok=False, error=str(e)[:500] or repr(e)[:500])
        write_audit_log(f"[SUPPORT] {kind} request from {by} failed: {str(e)[:200]}")
    try:
        if len(json.dumps(res, default=str)) > MAX_RESULT_BYTES + 100_000:
            res = {**res, "ok": False, "error": "answer too large; narrow the request", "data": None}
    except Exception:
        res = {**res, "ok": False, "error": "answer not serialisable", "data": None}
    return res


def handle_all(reqs: Any, key: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    if not isinstance(reqs, list):
        return []
    return [handle(r, key, now) for r in reqs[:20]]
