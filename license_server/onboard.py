# license_server/onboard.py
# ── VPS_ONBOARD_20261215 ── (TD-231, onboarding piece 2 of 9) "+ New user" on the License Admin page.
# The droplet sets a new user's VPS up from the admin page, step by step, and writes the welcome sheet:
#   license     the licence row (made by server.py before the job starts; shown here as the first tick)
#   ts_key      a one-use Tailscale auth key for Anbu's tailnet (Tailscale API key kept in the secrets folder)
#   install     ssh root@<ip>: the published installer with --ts-authkey / --hostname / --license-key (TD-230)
#   fleet       waits until the new app reports to the Fleet Monitor, then adds it to the fleet (remote support
#               is on by default in the app)
#   strategies  the starting mode (OFF / PAPER / LIVE) and lots per chosen strategy, as support "set" requests
#               through the Fleet Monitor (the same door the portal's Settings page uses), then one restart so
#               the strategies launch
#   ts_settings key expiry off for the server; a device share invite to the user's email
#   checks      the app answers; the Kite callback answers from the internet and 47321 does not; backup timer
#               on; a first backup is run and reaches this droplet; the version
#   welcome     the one-page welcome sheet (WhatsApp text + a printable page)
# State lives in licenses.db (table onboard_jobs); a failed step stops the run with its reason, "Retry step"
# resumes there (done steps are not repeated). The auth key is never stored: a retry makes a new one.
# Later, per licence: check (the checks again), reinvite (a new share invite), remove_vps (delete the invite,
# take the machine out of the fleet).
# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) Edit can correct the user's name (rename) and the share email (set_share_email: the old
# invite is withdrawn, a new one goes out). The server name stays: it is part of the user's Kite redirect URL.
# Test hooks: LICSRV_SSH_BIN, LICSRV_TS_API, LICSRV_INSTALLER_URL and the
# module-level _tcp_open / _http_status / _sleep.
from __future__ import annotations

import html
import json
import os
import re
import secrets
import shlex
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import db
import portal_users

SECRETS_DIR = Path(os.environ.get("LICSRV_SECRETS_DIR", Path(__file__).resolve().parent / "secrets"))
SSH_KEY = SECRETS_DIR / "onboard_ssh_key"
KNOWN_HOSTS = SECRETS_DIR / "onboard_known_hosts"
TS_KEY_FILE = SECRETS_DIR / "tailscale_api_key.txt"
TS_API = os.environ.get("LICSRV_TS_API", "https://api.tailscale.com/api/v2").rstrip("/")
TS_TAILNET = os.environ.get("LICSRV_TS_TAILNET", "-")
SSH_BIN = os.environ.get("LICSRV_SSH_BIN", "ssh")
INSTALLER_URL = os.environ.get("LICSRV_INSTALLER_URL",
                               "https://github.com/anbu101/scalp-releases/releases/latest/download/install-scalp-vps.sh")
APP_PORT = 47321
INSTALL_TIMEOUT_S = int(os.environ.get("LICSRV_ONBOARD_INSTALL_TIMEOUT", "1800"))
REPORT_WAIT_S = int(os.environ.get("LICSRV_ONBOARD_REPORT_WAIT", "360"))
SET_WAIT_S = int(os.environ.get("LICSRV_ONBOARD_SET_WAIT", "180"))

STEPS = ["license", "ts_key", "install", "fleet", "strategies", "ts_settings", "checks", "welcome"]
TITLES = {"license": "Licence", "ts_key": "Tailscale key", "install": "Install", "fleet": "Fleet Monitor",
          "strategies": "Starting strategies", "ts_settings": "Tailscale settings", "checks": "Checks",
          "welcome": "Welcome sheet"}
NO_VPS_STEPS = ("license", "welcome")
MODES = ("OFF", "PAPER", "LIVE")
LIVE_MODES = ("LIVE", "PAPER_LIVE")
# The lots fields "lots" sets at onboarding: the app's own lots allow-list (backend/app/config/lots_whitelist.py;
# test_onboard.py keeps the two equal). A strategy not listed gets its mode only; its lots stay at the default.
LOTS_PATHS: Dict[str, List[str]] = {
    "SCALP_V1": ["quantity.lots"], "SCALP_V3": ["quantity.lots"], "SCALP_V5": ["quantity.lots"],
    "HA_V1": ["quantity.lots"], "BB_V1": ["lots"], "BB_V2": ["ce_lots", "pe_lots"], "TSG_V1": ["lots", "expiry_lots"],
    "TSG_V2": ["lots", "expiry_lots"],   # ── LICENSE_TSG_V2_20261216 ── Tigris 2 (DEF-184)
    "TMA_V1": ["c1.sell.lots", "c1.buy.lots"], "TMA_V2": ["s1.main.lots", "s1.hedge.lots"], "VET_V1": ["quantity.lots"],
    "ORB_V1": ["lots"], "EMC_V1": ["lots"], "BB_V3": ["lots"], "SNX_V1": ["lots"], "BRK_V1": ["quantity.lots"],
    "IC_V1": ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots"],
    "IC_V2": ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots", "adjust.L1.lots", "adjust.L2.lots"],
    "IC_V4": ["legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots", "adjust.L1.lots", "adjust.L2.lots"],
}
IP_RE = re.compile(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$")
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_threads: Dict[str, threading.Thread] = {}
_lock = threading.Lock()
_sleep: Callable[[float], None] = time.sleep


# ── small helpers (replaceable in tests) ─────────────────────────────
def _tcp_open(ip: str, port: int, timeout: float = 4.0) -> bool:
    import socket
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except Exception:
        return False


def _http_status(url: str, timeout: float = 8.0) -> Optional[int]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def _now() -> float:
    return time.time()


# ── validation ────────────────────────────────────────────────────────
def hostname_for(label: str, taken: Any = ()) -> str:
    """scalp-<first word of the label>, lowercase, letters/digits/hyphens. ── ONBOARD_NAMES_20261215 ── (Anbu 15 Dec: scalp-<first name>)
    when that name is taken: + the next word's initial (scalp-ravi-k), then a number (scalp-ravi-2, -3 …)."""
    words = [re.sub(r"[^a-z0-9]+", "", w.lower()) for w in re.split(r"[\s,\-–/|(]+", (label or "").strip())]
    words = [w for w in words if w]
    if not words:
        return ""
    base = f"scalp-{words[0][:20]}"
    taken = {str(t).lower() for t in (taken or ())}
    tries = [base] + ([f"{base}-{words[1][0]}"] if len(words) > 1 else []) + [f"{base}-{n}" for n in range(2, 100)]
    return next((h for h in tries if h not in taken), base)


def ts_device_names() -> set:
    """── ONBOARD_NAMES_20261215 ── every machine name on the tailnet (raises RuntimeError when Tailscale can't be read)."""
    out = _ts("GET", f"/tailnet/{TS_TAILNET}/devices")
    names = set()
    for d in ((out or {}).get("devices") if isinstance(out, dict) else None) or []:
        for n in (str(d.get("hostname") or ""), str(d.get("name") or "").split(".")[0]):
            if n:
                names.add(n.lower())
    return names


def taken_hostnames(tailnet: bool = True) -> set:
    """── ONBOARD_NAMES_20261215 ── names a new server can't take: every setup not removed, and (tailnet=True) every machine on the tailnet —
    Tailscale would quietly call a second scalp-ravi scalp-ravi-1, and the run would then find the OLD machine."""
    out = {str((st.get("vps") or {}).get("hostname") or "").lower() for st in db.onboard_list()
           if st.get("vps") and not st.get("removed")} - {""}
    return out | ts_device_names() if tailnet else out


def check_name_free(hostname: str, label: str) -> None:
    """── ONBOARD_NAMES_20261215 ── refuse a server name already in use, with a free one to use instead."""
    try:
        taken = taken_hostnames()
    except RuntimeError as e:
        raise ValueError(f"could not read the tailnet's machines to check the server name ({e}) — try again")
    if hostname in taken:
        alt = hostname_for(label, taken) or hostname_for(hostname.replace("scalp-", "", 1), taken)
        raise ValueError(f"the server name {hostname} is already used (a machine on the tailnet or another user's setup) "
                         f"— use {alt}")


def clean_vps(vps: Any, strategies: List[str], max_lots: Optional[int] = None) -> Dict[str, Any]:
    """The VPS box of the New user form, checked. Raises ValueError with a sentence for the form."""
    if not isinstance(vps, dict):
        raise ValueError("vps must be an object")
    ip = str(vps.get("ip") or "").strip()
    m = IP_RE.match(ip)
    if not m or any(int(g) > 255 for g in m.groups()):
        raise ValueError("the server's public IP must be four numbers, like 203.0.113.10")
    host = str(vps.get("hostname") or "").strip().lower()
    if not HOST_RE.match(host):
        raise ValueError("the server name must be lowercase letters, digits and hyphens, like scalp-ravi")
    email = str(vps.get("share_email") or "").strip()
    if email and not EMAIL_RE.match(email):
        raise ValueError("the share email does not look like an email address")
    raw = vps.get("strategies") if isinstance(vps.get("strategies"), dict) else {}
    out: Dict[str, Dict[str, Any]] = {}
    chosen = [s for s in strategies if s != "*"] or sorted(LOTS_PATHS)   # ALL ★ = every strategy with a lots map
    for sid in chosen:
        row = raw.get(sid) if isinstance(raw.get(sid), dict) else {}
        mode = str(row.get("mode") or "OFF").upper()
        if mode not in MODES:
            raise ValueError(f"{sid}: mode must be OFF, PAPER or LIVE")
        lots = row.get("lots")
        if lots in (None, "", 0, "0"):
            lots = None
        else:
            try:
                lots = int(lots)
            except (TypeError, ValueError):
                raise ValueError(f"{sid}: lots must be a whole number")
            if lots < 1 or lots > 999:
                raise ValueError(f"{sid}: lots must be between 1 and 999")
            if max_lots and lots > max_lots:
                raise ValueError(f"{sid}: {lots} lots is above this licence's max lots ({max_lots})")
            if sid not in LOTS_PATHS:
                lots = None   # no known lots field: the app's default stays
        out[sid] = {"mode": mode, "lots": lots}
    live = [sid for sid, r in out.items() if r["mode"] in LIVE_MODES]
    if live and vps.get("confirm_live") is not True:
        raise ValueError(f"starting {', '.join(live)} in LIVE needs the confirmation box ticked")
    return {"ip": ip, "hostname": host, "share_email": email, "strategies": out}


# ── secrets: the droplet's SSH key and the Tailscale API key ─────────
def ensure_ssh_key() -> str:
    """The droplet's own key pair for logging in to new servers (made once). Returns the public key line."""
    pub = SSH_KEY.with_suffix(".pub")
    if not SSH_KEY.exists():
        SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "scalp-onboard@droplet", "-f", str(SSH_KEY)],
                       check=True, capture_output=True, timeout=30)
        SSH_KEY.chmod(0o600)
    return pub.read_text().strip() if pub.exists() else ""


def ts_api_key() -> str:
    try:
        return TS_KEY_FILE.read_text().strip()
    except FileNotFoundError:
        return ""


def set_ts_api_key(key: str) -> None:
    key = (key or "").strip()
    if not re.match(r"^tskey-[A-Za-z0-9_-]{10,200}$", key):
        raise ValueError("that does not look like a Tailscale access token (tskey-api-…)")
    SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TS_KEY_FILE.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")
    os.replace(tmp, TS_KEY_FILE)


def setup_info() -> Dict[str, Any]:
    try:
        pub = ensure_ssh_key()
    except Exception as e:   # ssh-keygen missing or refused
        pub = f"(could not make the key: {e})"
    return {"ssh_public_key": pub, "tailscale_key_present": bool(ts_api_key()), "tailnet": TS_TAILNET,
            "support_contact": str(db.get_setting("onboard_support_contact", "") or ""),
            "taken_hostnames": _taken_for_page(),   # ── ONBOARD_NAMES_20261215 ──
            "lots_paths": LOTS_PATHS, "installer_url": INSTALLER_URL}


def _taken_for_page() -> List[str]:
    try:
        return sorted(taken_hostnames(tailnet=bool(ts_api_key())))
    except RuntimeError:
        return sorted(taken_hostnames(tailnet=False))


# ── ssh ──────────────────────────────────────────────────────────────
def _ssh(ip: str, command: str, timeout: float) -> subprocess.CompletedProcess:
    ensure_ssh_key()
    args = [SSH_BIN, "-i", str(SSH_KEY), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", f"UserKnownHostsFile={KNOWN_HOSTS}", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=20",
            f"root@{ip}", command]
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def test_connection(ip: str) -> Dict[str, Any]:
    """The 'Test connection' button: one login, the server's facts back."""
    if not IP_RE.match(ip or ""):
        return {"ok": False, "error": "the server's public IP must be four numbers, like 203.0.113.10"}
    try:
        r = _ssh(ip, "echo SCALP_OK; uname -m; . /etc/os-release && echo \"$ID $VERSION_ID\"; "
                     "command -v tailscale >/dev/null 2>&1 && echo tailscale:yes || echo tailscale:no; "
                     "test -L /home/scalp/current && echo scalp:installed || echo scalp:none", timeout=40)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "no answer from the server in 40 s (is the IP right, is SSH open?)"}
    if r.returncode != 0 or "SCALP_OK" not in r.stdout:
        err = (r.stderr or r.stdout).strip().splitlines()
        return {"ok": False, "error": "could not log in: " + (err[-1] if err else f"ssh exit {r.returncode}")
                + ". Was the droplet's public key added at purchase?"}
    lines = r.stdout.strip().splitlines()
    facts = {"arch": lines[1] if len(lines) > 1 else "?", "os": lines[2] if len(lines) > 2 else "?",
             "tailscale": "tailscale:yes" in r.stdout, "scalp_installed": "scalp:installed" in r.stdout}
    note = f"{facts['os']} · {facts['arch']}" + (" · Tailscale present" if facts["tailscale"] else "") \
        + (" · Scalp already installed (the run keeps it)" if facts["scalp_installed"] else "")
    return {"ok": True, "note": note, **facts}


# ── Tailscale API ───────────────────────────────────────────────────
def _ts(method: str, path: str, body: Any = None) -> Any:
    key = ts_api_key()
    if not key:
        raise RuntimeError("no Tailscale API key on the droplet: put one in secrets/tailscale_api_key.txt "
                           "(admin console → Settings → Keys → Generate access token)")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(TS_API + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"Tailscale API {method} {path}: HTTP {e.code} {detail}")
    except Exception as e:
        raise RuntimeError(f"Tailscale API not reachable ({type(e).__name__})")
    return json.loads(raw or b"null")


def ts_make_authkey(hostname: str) -> str:
    out = _ts("POST", f"/tailnet/{TS_TAILNET}/keys",
              {"capabilities": {"devices": {"create": {"reusable": False, "ephemeral": False, "preauthorized": True,
                                                       "tags": []}}},
               "expirySeconds": 3600, "description": f"scalp onboarding {hostname}"})
    k = (out or {}).get("key") if isinstance(out, dict) else None
    if not k:
        raise RuntimeError("Tailscale did not return an auth key")
    return str(k)


def ts_find_device(hostname: str) -> Optional[Dict[str, Any]]:
    out = _ts("GET", f"/tailnet/{TS_TAILNET}/devices")
    devs = (out or {}).get("devices") if isinstance(out, dict) else None
    for d in devs or []:
        name = str(d.get("name") or "")
        if str(d.get("hostname") or "").lower() == hostname or name.lower().split(".")[0] == hostname:
            return d
    return None


def ts_disable_expiry(device_id: str) -> None:
    _ts("POST", f"/device/{device_id}/key", {"keyExpiryDisabled": True})


def ts_invite(device_id: str, email: str) -> Dict[str, Any]:
    out = _ts("POST", f"/device/{device_id}/device-invites",
              [{"multiUse": False, "allowExitNode": False, "email": email}])
    inv = out[0] if isinstance(out, list) and out else (out if isinstance(out, dict) else {})
    return {"id": str(inv.get("id") or ""), "url": str(inv.get("inviteUrl") or inv.get("url") or ""),
            "email": email, "at": _now()}


def ts_delete_invite(invite_id: str) -> None:
    _ts("DELETE", f"/device-invites/{invite_id}")


# ── Fleet Monitor (through portal_users.forward: the monitor's internal API on this droplet) ───
def _mon(method: str, path: str, body: Any = None) -> Dict[str, Any]:
    status, out = portal_users.forward(method, path, body)
    if status >= 400 or not out.get("ok"):
        raise RuntimeError(str(out.get("error") or f"Fleet Monitor HTTP {status}"))
    return out


# ── job state ─────────────────────────────────────────────────────────
def _new_state(lic: Dict[str, Any], vps: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    steps = {s: {"status": "pending", "note": "", "at": None} for s in STEPS}
    if vps is None:
        for s in STEPS:
            if s not in NO_VPS_STEPS:
                steps[s] = {"status": "skipped", "note": "no VPS for this user", "at": _now()}
    return {"key": lic["key"], "label": lic.get("label") or "", "vps": vps, "status": "running", "step": None,
            "steps": steps, "facts": {}, "welcome": None, "created": _now(), "updated": _now(), "removed": False}


def _reconcile(st: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A run saved as running with no thread here was cut off (the licence server restarted): it becomes failed
    at the step it was on, so Retry step resumes it."""
    if not st or st.get("status") != "running":
        return st
    with _lock:
        alive = st["key"] in _threads
    if alive:
        return st
    for s in STEPS:
        if st["steps"][s]["status"] in ("running", "pending"):
            st["steps"][s] = {"status": "failed", "note": "interrupted (the licence server restarted) — press Retry step",
                              "at": _now()}
            st["step"] = s
            break
    st["status"] = "failed"
    _save(st)
    return st


def job(key: str) -> Optional[Dict[str, Any]]:
    return _reconcile(db.onboard_get(key))


def jobs() -> Dict[str, Dict[str, Any]]:
    out = {}
    for st in db.onboard_list():
        st = _reconcile(st)
        out[st["key"]] = {"status": st.get("status"), "step": st.get("step"), "vps": bool(st.get("vps")),
                          "hostname": (st.get("vps") or {}).get("hostname") if st.get("vps") else None,
                          "ip": (st.get("vps") or {}).get("ip") if st.get("vps") else None,
                          "removed": bool(st.get("removed")), "updated": st.get("updated"),
                          "share_email": (st.get("vps") or {}).get("share_email") or "",   # ── LICENSE_EDIT_USER_20261226 ──
                          "invite": bool((st.get("facts") or {}).get("invite"))}
    return out


def _save(st: Dict[str, Any]) -> None:
    st["updated"] = _now()
    db.onboard_put(st["key"], st)


def _mark(st: Dict[str, Any], step: str, status: str, note: str = "") -> None:
    st["steps"][step] = {"status": status, "note": str(note)[:1200], "at": _now()}
    st["step"] = step if status in ("running", "failed") else st.get("step")
    _save(st)


# ── the steps ─────────────────────────────────────────────────────────
class _Ctx:
    def __init__(self) -> None:
        self.authkey: str = ""


def _step_ts_key(st: Dict[str, Any], ctx: _Ctx) -> str:
    ctx.authkey = ts_make_authkey(st["vps"]["hostname"])
    st["facts"]["ts_key_made"] = _now()
    return "one-use key made (valid 1 hour; not stored)"


def _step_install(st: Dict[str, Any], ctx: _Ctx) -> str:
    v = st["vps"]
    if not ctx.authkey:
        ctx.authkey = ts_make_authkey(v["hostname"])
        st["facts"]["ts_key_made"] = _now()
    flags = f"--ts-authkey {shlex.quote(ctx.authkey)} --hostname {shlex.quote(v['hostname'])} --license-key {shlex.quote(st['key'])}"
    cmd = f"curl -fsSL {shlex.quote(INSTALLER_URL)} -o /root/install-scalp-vps.sh && bash /root/install-scalp-vps.sh {flags}"
    try:
        r = _ssh(v["ip"], cmd, timeout=INSTALL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the installer did not finish in {INSTALL_TIMEOUT_S // 60} minutes")
    out = (r.stdout or "") + ("\n" + r.stderr if r.stderr else "")
    tail = "\n".join(out.strip().splitlines()[-40:])
    st["facts"]["install_tail"] = tail
    m = re.search(r"on the tailnet as (\S+)", out)
    if m:
        st["facts"]["ts_dns"] = m.group(1).rstrip(".")
    m = re.search(r"healthy (?:and licensed )?on v(\S+)", out)
    if m:
        st["facts"]["version"] = m.group(1)
    if r.returncode != 0:
        last = [ln for ln in out.strip().splitlines() if ln.strip()]
        raise RuntimeError("installer failed: " + (last[-1].strip()[:300] if last else f"exit {r.returncode}"))
    if "licence NOT activated" in out:
        raise RuntimeError("the installer finished but the licence was not activated: "
                           + (re.search(r"licence NOT activated \(([^)]*)\)", out).group(1) if re.search(r"licence NOT activated \(([^)]*)\)", out) else "see the install log"))
    note = f"v{st['facts'].get('version', '?')} installed and licensed"
    if st["facts"].get("ts_dns"):
        note += f"; on the tailnet as {st['facts']['ts_dns']}"
    return note


def _step_fleet(st: Dict[str, Any], ctx: _Ctx) -> str:
    key = st["key"]
    deadline = _now() + REPORT_WAIT_S
    f = None
    while True:
        fleet = _mon("GET", "/internal/fleet").get("fleet") or {}
        f = fleet.get(key)
        if f and f.get("last_seen"):
            break
        if _now() >= deadline:
            raise RuntimeError(f"the app has not reported to the Fleet Monitor in {REPORT_WAIT_S // 60} minutes "
                               "(is it running and licensed? journalctl -u scalp on the server)")
        _sleep(5)
    if f.get("membership") != "in":
        _mon("POST", f"/internal/fleet/{key}", {"membership": "in"})
    return "reported and in the fleet" + ("" if f.get("support_on", 1) else "; remote support is OFF on the machine")


def _set_and_wait(key: str, args: Dict[str, Any]) -> Dict[str, Any]:
    row = _mon("POST", f"/internal/support/{key}", {"kind": args.pop("_kind", "set"), "args": args, "by": "onboarding"}).get("request") or {}
    rid = row.get("id")
    deadline = _now() + SET_WAIT_S
    while True:
        cur = (_mon("GET", f"/internal/support/{key}/{rid}").get("request") or {})
        if cur.get("status") in ("done", "failed", "expired"):
            if cur.get("status") != "done" or not (cur.get("result") or {}).get("ok", True):
                err = (cur.get("result") or {}).get("error") or cur.get("status")
                raise RuntimeError(f"{row.get('summary') or args}: {err}")
            return cur
        if _now() >= deadline:
            raise RuntimeError(f"{row.get('summary') or args}: no answer from the app in {SET_WAIT_S} s")
        _sleep(3)


def _step_strategies(st: Dict[str, Any], ctx: _Ctx) -> str:
    key, done, any_on = st["key"], [], False
    for sid, row in (st["vps"].get("strategies") or {}).items():
        mode = row.get("mode") or "OFF"
        _set_and_wait(key, {"strategy": sid, "path": "trade_execution_mode", "value": mode, "vtype": "str",
                            "confirm": mode in LIVE_MODES})
        if row.get("lots") and sid in LOTS_PATHS:
            for p in LOTS_PATHS[sid]:
                _set_and_wait(key, {"strategy": sid, "path": p, "value": int(row["lots"]), "vtype": "int", "confirm": False})
        done.append(f"{sid} {mode}" + (f" × {row['lots']}" if row.get("lots") and sid in LOTS_PATHS else ""))
        any_on = any_on or mode != "OFF"
    if any_on:
        _set_and_wait(key, {"_kind": "restart", "confirm": False})
        st["facts"]["restarted"] = _now()
    return ", ".join(done) + ("; app restarted so they launch" if any_on else "") if done else "no strategies chosen"


def _step_ts_settings(st: Dict[str, Any], ctx: _Ctx) -> str:
    v = st["vps"]
    d = ts_find_device(v["hostname"])
    if not d:
        raise RuntimeError(f"no device named {v['hostname']} on the tailnet yet (did the install sign it in?)")
    dev_id = str(d.get("nodeId") or d.get("id"))
    st["facts"]["device_id"] = dev_id
    if d.get("name"):
        st["facts"]["ts_dns"] = str(d["name"]).rstrip(".")
    ts_disable_expiry(dev_id)
    note = "key expiry off"
    if v.get("share_email"):
        st["facts"]["invite"] = ts_invite(dev_id, v["share_email"])
        note += f"; shared with {v['share_email']} (invite emailed)"
    else:
        note += "; no share email given — share the machine by hand"
    return note


def _step_checks(st: Dict[str, Any], ctx: _Ctx) -> str:
    v, key = st["vps"], st["key"]
    script = ("printf 'svc=%s\\n' \"$(systemctl is-active scalp 2>/dev/null)\"; "
              "printf 'timer=%s\\n' \"$(systemctl is-active scalp-backup.timer 2>/dev/null)\"; "
              f"printf 'health=%s\\n' \"$(curl -fsS --max-time 8 http://127.0.0.1:{APP_PORT}/health 2>/dev/null | tr -d '\\n' | cut -c1-200)\"; "
              f"printf 'version=%s\\n' \"$(curl -fsS --max-time 8 http://127.0.0.1:{APP_PORT}/system/version 2>/dev/null | tr -d '\\n' | cut -c1-300)\"; "
              f"printf 'ufw=%s\\n' \"$(ufw status 2>/dev/null | grep -c '{APP_PORT}.*tailscale0')\"; "
              "printf 'dns=%s\\n' \"$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin)[\"Self\"][\"DNSName\"].rstrip(\".\"))' 2>/dev/null)\"; "
              "systemctl start scalp-backup.service >/dev/null 2>&1 && printf 'backup=started\\n' || printf 'backup=failed\\n'")
    try:
        r = _ssh(v["ip"], script, timeout=240)
    except subprocess.TimeoutExpired:
        raise RuntimeError("the checks did not finish in 4 minutes")
    kv = dict(ln.split("=", 1) for ln in (r.stdout or "").splitlines() if "=" in ln)
    if kv.get("dns"):
        st["facts"]["ts_dns"] = kv["dns"]
    ver = ""
    try:
        ver = str(json.loads(kv.get("version") or "{}").get("current_version") or "")
    except Exception:
        pass
    if ver:
        st["facts"]["version"] = ver
    checks = [{"name": "app running", "ok": kv.get("svc") == "active", "note": kv.get("svc", "?")},
              {"name": "app answers /health", "ok": bool(kv.get("health")), "note": (kv.get("health") or "no answer")[:80]},
              {"name": "version", "ok": bool(ver), "note": ver or "?"},
              {"name": "port 47321 only over Tailscale (ufw)", "ok": (kv.get("ufw") or "0") != "0", "note": "rule present" if (kv.get("ufw") or "0") != "0" else "no ufw rule"},
              {"name": "backup timer on", "ok": kv.get("timer") == "active", "note": kv.get("timer", "?")}]
    pub = _tcp_open(v["ip"], APP_PORT)
    checks.append({"name": "47321 closed from the internet", "ok": not pub, "note": "OPEN — stop and fix the firewall" if pub else "closed"})
    dns = st["facts"].get("ts_dns")
    if dns:
        code = _http_status(f"https://{dns}/zerodha/callback")
        checks.append({"name": "Kite callback answers from the internet", "ok": code is not None, "note": f"HTTP {code}" if code else "no answer (Funnel)"})
    else:
        checks.append({"name": "Kite callback answers from the internet", "ok": False, "note": "tailnet name unknown"})
    backup_ok, backup_note = False, kv.get("backup", "?")
    started = _now()
    try:
        import vps_backups
        for _ in range(24):
            meta = vps_backups.read_meta(vps_backups.slot_of(key))
            if float(meta.get("latest_at") or 0) >= started - 300:
                backup_ok, backup_note = True, "first backup reached this droplet"
                break
            _sleep(5)
        else:
            backup_note = "backup started on the server; not seen on this droplet yet (nightly at 16:30 IST)"
    except Exception as e:
        backup_note = f"could not read the backup store ({type(e).__name__})"
    checks.append({"name": "first backup reaches the droplet", "ok": backup_ok, "note": backup_note})
    st["facts"]["checks"] = checks
    st["facts"]["checked_at"] = _now()
    hard = [c for c in checks if not c["ok"] and c["name"] in ("app running", "app answers /health", "47321 closed from the internet")]
    if hard:
        raise RuntimeError("; ".join(f"{c['name']}: {c['note']}" for c in hard))
    soft = [c["name"] for c in checks if not c["ok"]]
    return f"{sum(c['ok'] for c in checks)}/{len(checks)} passed" + (f"; still to settle: {', '.join(soft)}" if soft else "")


def welcome_sheet(st: Dict[str, Any], lic: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """The one-page welcome sheet: a WhatsApp/Telegram text and a printable HTML page."""
    lic = lic or db.get_license(st["key"]) or {}
    v = st.get("vps") or {}
    f = st.get("facts") or {}
    contact = str(db.get_setting("onboard_support_contact", "") or "").strip() or "Anbu"
    name = (st.get("label") or lic.get("label") or "there").split(" - ")[0].split(",")[0].strip()
    host, dns, ip = v.get("hostname"), f.get("ts_dns"), v.get("ip")
    inv = f.get("invite") or {}
    strategies = [(sid, r) for sid, r in (v.get("strategies") or {}).items()] if v else \
        [(s, {}) for s in (lic.get("entitlements") or {}).get("strategies") or []]
    lines = [f"Hi {name}, welcome to Scalp Terminal.", ""]
    if v:
        lines += ["YOUR SERVER",
                  f"- App: http://{dns or host}:{APP_PORT}",   # ── LICENSE_EDIT_USER_20261226 ── (DEF-325) a shared machine opens only by its full name
                  "- Install Tailscale on your phone and laptop (tailscale.com/download), sign in with the same email as below,",
                  ("  and accept the share invite sent to " + (inv.get("email") or v.get("share_email") or "your email")
                   + (f" ({inv['url']})" if inv.get("url") else "")),
                  "- Your server has a static IP; the app on it trades from there, not from your laptop.",
                  # ── VPS_LOG_UPLOAD_20261215 ── (TD-234) the user is told their day log leaves the server
                  "- Each night your server sends that day's app log (PAPER trades included) to the Scalp Terminal",
                  "  support server, where it is kept 14 days, so a problem can be spotted early.", ""]
        lines += ["KITE (developers.kite.trade, your own account)",
                  f"- Redirect URL: https://{dns or host + '.<tailnet>.ts.net'}/zerodha/callback",
                  f"- IP whitelist: {ip}",
                  "- Then in the app: Connections → Kite → enter the API key and secret → Login to Kite.", ""]
    else:
        lines += ["YOUR LICENCE", f"- Key: {st['key']}  (the app asks for it on its first screen)", ""]
    if strategies and v:
        lines += ["STRATEGIES AS SET"] + [f"- {sid}: {r.get('mode', '—')}" + (f", {r['lots']} lot(s)" if r.get("lots") else "")
                                           for sid, r in strategies] + [""]
    elif strategies:
        lines += ["STRATEGIES ON YOUR LICENCE"] + [f"- {'all strategies' if sid == '*' else sid}" for sid, _ in strategies] + [""]
    lines += [f"Support: {contact}"]
    text = "\n".join(lines)
    esc = html.escape
    rows = "".join(f"<tr><td>{esc(sid)}</td><td>{esc(str(r.get('mode', '—')))}</td><td>{esc(str(r.get('lots') or 'default'))}</td></tr>"
                   for sid, r in strategies)
    body = f"<h1>Welcome to Scalp Terminal</h1><p class=sub>for {esc(st.get('label') or lic.get('label') or '')} · {esc(time.strftime('%d %b %Y'))}</p>"
    if v:
        body += (f"<h2>Your server</h2><table><tr><th>App</th><td><code>http://{esc(dns or host)}:{APP_PORT}</code></td></tr>"
                 f"<tr><th>Tailscale</th><td>Install it on your phone and laptop (tailscale.com/download), sign in, and accept the share invite sent to "
                 f"<b>{esc(inv.get('email') or v.get('share_email') or 'your email')}</b>"
                 + (f"<br><small><a href=\"{esc(inv['url'])}\">{esc(inv['url'])}</a></small>" if inv.get("url") else "") + "</td></tr>"
                 f"<tr><th>Static IP</th><td><code>{esc(ip)}</code> — the app trades from the server, not from your laptop</td></tr>"
                 # ── VPS_LOG_UPLOAD_20261215 ──
                 "<tr><th>Daily log</th><td>Each night your server sends that day's app log (PAPER trades included) to the "
                 "Scalp Terminal support server, where it is kept 14 days, so a problem can be spotted early</td></tr></table>"
                 f"<h2>Kite (developers.kite.trade, your own account)</h2><table>"
                 f"<tr><th>Redirect URL</th><td><code>https://{esc(dns or host + '.&lt;tailnet&gt;.ts.net')}/zerodha/callback</code></td></tr>"
                 f"<tr><th>IP whitelist</th><td><code>{esc(ip)}</code></td></tr>"
                 f"<tr><th>Then</th><td>In the app: Connections → Kite → API key and secret → Login to Kite</td></tr></table>")
    else:
        body += f"<h2>Your licence</h2><p>Key <code>{esc(st['key'])}</code> — the app asks for it on its first screen.</p>"
    if strategies and v:
        body += f"<h2>Strategies as set</h2><table><tr><th>Strategy</th><th>Mode</th><th>Lots</th></tr>{rows}</table>"
    elif strategies:
        body += "<h2>Strategies on your licence</h2><p>" + ", ".join(esc("all strategies" if s == "*" else s) for s, _ in strategies) + "</p>"
    body += f"<h2>Support</h2><p>{esc(contact)}</p>"
    page = ("<!doctype html><html><head><meta charset=utf-8><title>Welcome to Scalp Terminal</title><style>"
            "body{font-family:system-ui,sans-serif;max-width:720px;margin:32px auto;color:#111;line-height:1.45}"
            "h1{font-size:24px;margin:0} .sub{color:#666;margin:4px 0 20px} h2{font-size:15px;margin:22px 0 6px;text-transform:uppercase;letter-spacing:.04em;color:#444}"
            "table{border-collapse:collapse;width:100%} th,td{border:1px solid #ddd;padding:7px 9px;text-align:left;vertical-align:top;font-size:14px} th{width:160px;background:#f6f6f6}"
            "code{background:#f2f2f2;padding:1px 5px;border-radius:4px} @media print{body{margin:0}}</style></head><body>"
            + body + "</body></html>")
    return {"text": text, "html": page}


def _step_welcome(st: Dict[str, Any], ctx: _Ctx) -> str:
    st["welcome"] = welcome_sheet(st)
    return "written — Copy message / Download PDF"


_STEP_FN = {"ts_key": _step_ts_key, "install": _step_install, "fleet": _step_fleet, "strategies": _step_strategies,
            "ts_settings": _step_ts_settings, "checks": _step_checks, "welcome": _step_welcome}


def _run(st: Dict[str, Any], ctx: _Ctx) -> None:
    try:
        for s in STEPS:
            cur = st["steps"][s]["status"]
            if cur in ("done", "skipped"):
                continue
            _mark(st, s, "running")
            try:
                note = _STEP_FN[s](st, ctx)
            except Exception as e:
                st["status"] = "failed"
                _mark(st, s, "failed", str(e)[:1200] or repr(e))
                return
            _mark(st, s, "done", note)
        st["status"] = "done"
        st["step"] = None
        _save(st)
    finally:
        with _lock:
            _threads.pop(st["key"], None)


def _launch(st: Dict[str, Any]) -> None:
    with _lock:
        if st["key"] in _threads:
            raise ValueError("this setup is already running")
        t = threading.Thread(target=_run, args=(st, _Ctx()), daemon=True, name=f"onboard-{st['key']}")
        _threads[st["key"]] = t   # registered first: _reconcile counts a run as alive while it is listed here
    st["status"] = "running"
    _save(st)
    t.start()


def start(lic: Dict[str, Any], vps: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """lic = the licence row just created; vps = clean_vps(...) or None (no VPS: licence + welcome sheet)."""
    st = _new_state(lic, vps)
    _mark(st, "license", "done", f"{lic['key']} · {lic.get('tier')} · expires {lic.get('expires_at')}")
    _launch(st)
    return st


def retry(key: str) -> Dict[str, Any]:
    st = job(key)
    if not st:
        raise ValueError("no setup for this licence")
    if st.get("removed"):
        raise ValueError("this VPS was removed")
    failed = [s for s, v in st["steps"].items() if v["status"] in ("failed", "running")]
    for s in failed:
        st["steps"][s] = {"status": "pending", "note": "", "at": None}
    _launch(st)
    return st


# ── LICENSE_EDIT_USER_20261226 BEGIN ── (DEF-324) corrections after the setup
def check_idle(key: str) -> None:
    """A running setup holds the job in memory and would write the old values back: wait for it."""
    with _lock:
        if key in _threads:
            raise ValueError("a setup run is in progress — wait for it")


def rename(key: str, label: str) -> None:
    """The user's new name on the setup and its welcome sheet (the licence row is the caller's)."""
    st = job(key)
    if not st or st.get("label") == label:
        return
    st["label"] = label
    if st.get("welcome"):
        st["welcome"] = welcome_sheet(st)
    _save(st)


def set_share_email(key: str, email: str) -> Dict[str, Any]:
    """Share the server with another address. Tailscale takes access away when an invite is withdrawn, accepted or
    not, so the old one goes first; if that fails nothing changes and the page says so. Before the setup has
    reached Tailscale settings the address is only stored: that step sends the invite."""
    email = (email or "").strip()
    if not EMAIL_RE.match(email):
        raise ValueError("the share email does not look like an email address")
    check_idle(key)
    st = job(key)
    if not st:
        raise ValueError("no setup for this licence")
    if not st.get("vps"):
        raise ValueError("this user has no VPS")
    if st.get("removed"):
        raise ValueError("this VPS was removed")
    sent = st["steps"]["ts_settings"]["status"] != "done" or (st["facts"].get("invite") or {}).get("id")
    if sent and email.lower() == str(st["vps"].get("share_email") or "").lower():
        return st
    old = (st["facts"].get("invite") or {}).get("id")
    if old:
        try:
            ts_delete_invite(old)
        except RuntimeError as e:
            if "HTTP 404" not in str(e):   # 404 = already withdrawn in the Tailscale console
                raise RuntimeError(f"the old invite could not be withdrawn, so nothing was changed ({e})")
        st["facts"].pop("invite", None)
    st["vps"]["share_email"] = email
    failed = None
    if st["steps"]["ts_settings"]["status"] == "done":
        try:
            st["facts"]["invite"] = ts_invite(st["facts"]["device_id"], email)
            st["steps"]["ts_settings"]["note"] = f"key expiry off; shared with {email} (invite emailed)"
        except RuntimeError as e:
            failed = str(e)
            st["steps"]["ts_settings"]["note"] = f"key expiry off; NOT shared with {email} yet — press Re-send invite"
    if st.get("welcome"):
        st["welcome"] = welcome_sheet(st)
    _save(st)
    if failed:
        raise RuntimeError(f"the email is saved but the new invite was not sent — press Re-send invite ({failed})")
    return st
# ── LICENSE_EDIT_USER_20261226 END ──


def action(key: str, what: str) -> Dict[str, Any]:
    st = job(key)
    if not st:
        raise ValueError("no setup for this licence")
    if not st.get("vps"):
        raise ValueError("this user has no VPS")
    with _lock:
        if key in _threads:
            raise ValueError("a setup run is in progress — wait for it")
    if what == "check":
        for s in ("checks", "welcome"):
            st["steps"][s] = {"status": "pending", "note": "", "at": None}
        _launch(st)
        return st
    if what == "reinvite":
        if not st["vps"].get("share_email"):
            raise ValueError("no share email on this user — set one first (Edit)")
        dev_id = st["facts"].get("device_id")
        if not dev_id:
            d = ts_find_device(st["vps"]["hostname"])
            if not d:
                raise ValueError(f"no device named {st['vps']['hostname']} on the tailnet")
            dev_id = str(d.get("nodeId") or d.get("id"))
            st["facts"]["device_id"] = dev_id
        old = (st["facts"].get("invite") or {}).get("id")
        if old:
            try:
                ts_delete_invite(old)
            except Exception:
                pass
        st["facts"]["invite"] = ts_invite(dev_id, st["vps"]["share_email"])
        st["welcome"] = welcome_sheet(st)
        _save(st)
        return st
    if what == "remove_vps":
        notes = []
        old = (st["facts"].get("invite") or {}).get("id")
        if old:
            try:
                ts_delete_invite(old)
                notes.append("share invite deleted")
            except Exception as e:
                notes.append(f"invite not deleted ({e})")
        try:
            _mon("POST", f"/internal/fleet/{key}", {"membership": "out"})
            notes.append("out of the fleet")
        except Exception as e:
            notes.append(f"fleet: {e}")
        st["removed"] = True
        st["status"] = "removed"
        st["facts"]["removed_note"] = "; ".join(notes) + ". Cancel the server at Hostinger by hand; the licence stays (Revoke it separately)."
        _save(st)
        return st
    raise ValueError("unknown action")
