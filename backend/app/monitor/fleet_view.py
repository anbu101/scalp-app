# backend/app/monitor/fleet_view.py — ── FLEET_IN_APP_20261216 ── (TD-260)
#
# The Fleet page inside the app (admin licences only: api_server mounts the routes behind _require_admin_ui, and every
# call below checks ui_level again). The admin signs in with the Fleet Monitor website's own three fields: username,
# password and the 6-digit authenticator code. This backend sends them once to the portal (POST /api/v1/app/login),
# keeps only the session token it gets back, and reads the dashboard with it (GET /api/v1/app/fleet).
#
#   password / code   never stored, never logged; they go to the portal once, in the POST body
#   session token     STATE_DIR/fleet_view_session.json, owner-only (0600); the portal ends it after 12 h idle or
#                     7 days, on sign-out, or when the account is reset / disabled → then the page asks again
#   transport         the shipper's: HTTPS to the droplet's IP with the sslip.io name as SNI + Host, verified against
#                     the public CA bundle (no DNS needed); SCALP_MONITOR_URL / _SNI / _CA are for tests only
#   cache             one answer is kept FRESH_S, so a phone and the desktop window open together ask the portal once
#
# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's Machine, Alerts, Trades and Timeline pages:
#   view(name, params)  GET /api/v1/app/<machine/KEY | alerts | trades | timeline> with only the filters the website
#                       takes; the same token, the same "ended" / "cannot be reached" answers as fleet(); no cache
#   ack(id, note)       POST /api/v1/app/alerts/<id>/ack: the website's Acknowledge, recorded under the portal account
# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) view("day" | "health"): the Day summary (its analytics tabs wait up to
#   CSV_TIMEOUT_S) and Health
# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support:
#   view("support")         the Support menu (no key) or a machine's Support page (key, tab, s, opened)
#   support_post(act, …)    POST /api/v1/app/support/<key>/<ask | save>: only the website's own form fields; a change
#                           carries a fresh 6-digit code the user types each time — passed on once, never stored,
#                           never logged. The portal's refusal (a wrong code, a wrong value) comes back as its words
# ── FLEET_SOUNDS_20261217 ── (TD-265) view("sounds", after=, t=): what the Fleet page's sounds play since a cursor
#   (GET /api/v1/app/sounds); this machine's own events are taken out, since the app already beeps for its own trades
#   and alerts (NotificationProvider)
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.monitor.shipper import MONITOR_HOST, MONITOR_IP

PORTAL_WEB = f"https://{MONITOR_HOST}"
TIMEOUT_S = 10.0
FRESH_S = 4.0
UNREACHABLE = "The Fleet Monitor cannot be reached right now. The page tries again on its own."
ENDED = "Your Fleet Monitor sign-in has ended (12 hours idle, 7 days at most, or the account was reset). Sign in again."

_lock = threading.Lock()
_cache: Dict[str, Any] = {"at": 0.0, "token": None, "answer": None}


def _session_file() -> Path:
    from app.utils.app_paths import STATE_DIR
    return Path(STATE_DIR) / "fleet_view_session.json"


SESSION_FILE: Optional[Path] = None   # tests point this at a temp file


def _path() -> Path:
    return SESSION_FILE or _session_file()


def is_admin() -> bool:
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


# ── the session token on disk ───────────────────────────────────────────────────────────────────────────────────
def _read() -> Optional[Dict[str, Any]]:
    try:
        j = json.loads(_path().read_text(encoding="utf-8"))
        return j if isinstance(j, dict) and j.get("token") else None
    except Exception:
        return None


def _write(sess: Dict[str, Any]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(sess, f)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)


def _forget() -> None:
    with _lock:
        _cache.update(at=0.0, token=None, answer=None)
    try:
        _path().unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


# ── the portal ──────────────────────────────────────────────────────────────────────────────────────────────────
def _endpoint() -> Tuple[str, str, Any]:
    base = (os.environ.get("SCALP_MONITOR_URL") or f"https://{MONITOR_IP}").rstrip("/")
    host = os.environ.get("SCALP_MONITOR_SNI") or MONITOR_HOST
    verify: Any = os.environ.get("SCALP_MONITOR_CA") or True
    return base, host, verify


def _call(method: str, path: str, body: Optional[Dict[str, Any]] = None, token: Optional[str] = None,
          params: Optional[Dict[str, Any]] = None, timeout: float = TIMEOUT_S):   # ── FLEET_APP_VIEWS_20261216 ── params
    """(status code, json or {}); (0, {}) when the portal cannot be reached."""
    import ssl

    import httpx
    base, host, ca = _endpoint()
    verify: Any = ssl.create_default_context(cafile=ca) if isinstance(ca, str) else True
    headers = {"Host": host, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with httpx.Client(verify=verify, timeout=timeout) as c:
            r = c.request(method, base + path, json=body, params=params or None, headers=headers,
                          extensions={"sni_hostname": host})
        try:
            j = r.json()
        except Exception:
            j = {}
        return r.status_code, (j if isinstance(j, dict) else {})
    except Exception:
        return 0, {}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[FLEET_VIEW] {msg}")
    except Exception:
        pass


# ── what the routes call ────────────────────────────────────────────────────────────────────────────────────────
def status() -> Dict[str, Any]:
    s = _read()
    return {"signed_in": bool(s), "username": (s or {}).get("username"), "role": (s or {}).get("role"),
            "portal": PORTAL_WEB}


def login(username: str, password: str, code: str) -> Dict[str, Any]:
    username = (username or "").strip()[:64]
    code = "".join(ch for ch in str(code or "") if ch.isdigit())[:6]
    if not username or not password or len(code) != 6:
        return {"ok": False, "error": "Fill in all three: username, password and the 6-digit code."}
    st, j = _call("POST", "/api/v1/app/login", {"username": username, "password": str(password)[:200], "code": code})
    if st == 0:
        return {"ok": False, "error": UNREACHABLE}
    if st != 200 or not j.get("ok") or not j.get("token"):
        _audit(f"sign-in refused for {username!r} (HTTP {st})")
        return {"ok": False, "error": str(j.get("error") or "Sign-in failed.")[:300]}
    sess = {"token": str(j["token"]), "username": str(j.get("username") or username), "role": j.get("role"),
            "signed_in_at": time.time()}
    _write(sess)
    with _lock:
        _cache.update(at=0.0, token=None, answer=None)
    _audit(f"signed in as {sess['username']!r}")
    return {"ok": True, **status()}


def fleet(now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    s = _read()
    if not s:
        return {"ok": False, "signed_in": False, "portal": PORTAL_WEB}
    with _lock:
        if _cache["token"] == s["token"] and _cache["answer"] is not None and now - _cache["at"] < FRESH_S:
            return _cache["answer"]
    st, j = _call("GET", "/api/v1/app/fleet", token=s["token"])
    if st == 401:
        _forget()
        _audit(f"session for {s.get('username')!r} ended on the portal")
        return {"ok": False, "signed_in": False, "ended": True, "error": ENDED, "portal": PORTAL_WEB}
    if st != 200 or not j.get("ok"):
        return {"ok": False, "signed_in": True, "username": s.get("username"), "error": UNREACHABLE,
                "portal": PORTAL_WEB}
    ans = {"ok": True, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB, "fetched_at": now,
           "data": j}
    with _lock:
        _cache.update(at=now, token=s["token"], answer=ans)
    return ans


def logout() -> Dict[str, Any]:
    s = _read()
    if s:
        _call("POST", "/api/v1/app/logout", token=s["token"])   # best effort: the token is forgotten here either way
        _audit(f"signed out {s.get('username')!r}")
    _forget()
    return {"ok": True, **status()}


# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) ─────────────────────────────────────────────────────────────────────
NOT_YET = "The Fleet Monitor does not have this page yet: it needs its update (monitor_server/deploy-monitor.command)."
# name → (portal path, the filters it takes; a list one may repeat). Anything else the page sends is dropped.
VIEWS = {
    "alerts": ("/api/v1/app/alerts", {"device": str, "unacked": str, "days": str, "strategy": str}),
    "trades": ("/api/v1/app/trades", {"device": list, "strategy": str, "from": str, "to": str, "csv": str}),
    "timeline": ("/api/v1/app/timeline", {"day": str, "device": str}),
    # ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary (a day, or a period with ?view= an analytics tab) and Health
    "day": ("/api/v1/app/day", {"day": str, "from": str, "to": str, "device": list, "view": str}),
    "health": ("/api/v1/app/health", {}),
    "screener": ("/api/v1/app/screener", {"day": str, "any": str}),   # ── STOCK_SCREENER_20261231 ── (TD-434)
    "sounds": ("/api/v1/app/sounds", {"after": str, "t": str}),   # ── FLEET_SOUNDS_20261217 ── (TD-265)
}
CSV_TIMEOUT_S = 60.0   # the Trades CSV, and (FLEET_APP_DAY_20261216) an analytics tab, which reads up to a year of trade legs


def _clean(spec: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, kind in spec.items():
        v = params.get(k)
        if v is None:
            continue
        if kind is list:
            vals = v if isinstance(v, (list, tuple)) else [v]
            vals = [str(x)[:64] for x in vals if str(x or "").strip()][:50]
            if vals:
                out[k] = vals
        else:
            v = v[-1] if isinstance(v, (list, tuple)) and v else v
            if str(v or "").strip():
                out[k] = str(v)[:64]
    return out


def _answer(s: Dict[str, Any], st: int, j: Dict[str, Any], now: float) -> Dict[str, Any]:
    if st == 401:
        _forget()
        _audit(f"session for {s.get('username')!r} ended on the portal")
        return {"ok": False, "signed_in": False, "ended": True, "error": ENDED, "portal": PORTAL_WEB}
    base = {"signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB}
    if st == 200 and j.get("ok"):
        return {"ok": True, **base, "fetched_at": now, "data": j}
    if st == 404:
        return {"ok": False, **base, "not_found": True, "error": str(j.get("error") or NOT_YET)[:300]}
    return {"ok": False, **base, "error": UNREACHABLE}


def view(name: str, params: Optional[Dict[str, Any]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """One of the website's reading pages as data, for the signed-in account; never cached (each is asked for)."""
    import urllib.parse
    now = time.time() if now is None else now
    s = _read()
    if not s:
        return {"ok": False, "signed_in": False, "portal": PORTAL_WEB}
    params = params or {}
    if name == "support":   # ── FLEET_APP_SUPPORT_20261216 ── the menu, or one machine's Support page
        key = str(params.get("key") or "")[:64]
        path = "/api/v1/app/support" + ("/" + urllib.parse.quote(key, safe="") if key else "")
        q = _clean(SUPPORT_VIEW, params) if key else {}
    elif name == "machine":
        key = str(params.get("key") or "")[:64]
        if not key:
            return {"ok": False, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB,
                    "not_found": True, "error": "No such machine in the fleet."}
        path, q = "/api/v1/app/machine/" + urllib.parse.quote(key, safe=""), {}
    elif name in VIEWS:
        path, spec = VIEWS[name]
        q = _clean(spec, params)
    else:
        return {"ok": False, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB,
                "error": "unknown page"}
    slow = q.get("csv") == "1" or (name == "day" and q.get("view", "summary") != "summary")   # ── FLEET_APP_DAY_20261216 ──
    st, j = _call("GET", path, token=s["token"], params=q, timeout=CSV_TIMEOUT_S if slow else TIMEOUT_S)
    out = _answer(s, st, j, now)
    if name == "sounds" and out.get("ok"):   # ── FLEET_SOUNDS_20261217 ── not this machine's own (it beeps for them already)
        own = _own_key()
        items = (out.get("data") or {}).get("sounds")
        if own and isinstance(items, list):
            out["data"]["sounds"] = [x for x in items if not (isinstance(x, dict) and str(x.get("key") or "").upper() == own)]
    return out


def _own_key() -> str:
    """── FLEET_SOUNDS_20261217 ── this app's licence key, as the Fleet Monitor knows the machine ("" when there is none)."""
    try:
        from app.license.license_client import KEY_FILE, _read_text
        return (_read_text(KEY_FILE) or "").strip().upper()
    except Exception:
        return ""


def ack(event_id: Any, note: str = "") -> Dict[str, Any]:
    """The website's Acknowledge for one alert, under the signed-in portal account."""
    s = _read()
    if not s:
        return {"ok": False, "signed_in": False, "portal": PORTAL_WEB}
    try:
        eid = int(event_id)
        assert eid > 0
    except Exception:
        return {"ok": False, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB,
                "error": "No such alert."}
    st, j = _call("POST", f"/api/v1/app/alerts/{eid}/ack", {"note": str(note or "")[:300]}, token=s["token"])
    out = _answer(s, st, j, time.time())
    if out.get("ok"):
        _audit(f"{s.get('username')!r} acknowledged alert #{eid}")
    return out


# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support ───────────────────────────────────────────────────────────
SUPPORT_VIEW = {"tab": str, "s": str, "opened": str}
ASK_FIELDS = ("kind", "day", "show", "grep", "from", "to", "tail", "list", "errors", "strategy", "path", "value", "confirm")


def _post_answer(s: Dict[str, Any], st: int, j: Dict[str, Any], now: float) -> Dict[str, Any]:
    """_answer for a request: the portal's own reason when it refuses one (400 / 403 / 404), and whether the code
    was the reason; a portal without the route says it needs its update."""
    if st in (401, 0) or (st == 200 and j.get("ok")):
        return _answer(s, st, j, now)
    base = {"ok": False, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB}
    if st in (400, 403, 404, 405) and j.get("error"):
        return {**base, "error": str(j["error"])[:600], "code_failed": bool(j.get("code_failed"))}
    if st in (404, 405):
        return {**base, "error": NOT_YET}
    return {**base, "error": UNREACHABLE}


def support_post(action: str, key: Any, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A Support request (ask) or a strategy's Save (save) for one machine, under the signed-in portal account."""
    s = _read()
    if not s:
        return {"ok": False, "signed_in": False, "portal": PORTAL_WEB}
    body = body if isinstance(body, dict) else {}
    key = str(key or "").strip()[:64]
    base = {"ok": False, "signed_in": True, "username": s.get("username"), "portal": PORTAL_WEB}
    if action not in ("ask", "save") or not key:
        return {**base, "error": "unknown request"}
    code = "".join(ch for ch in str(body.get("code") or "") if ch.isdigit())[:6]
    if action == "ask":
        out: Dict[str, Any] = {k: str(body[k])[:200] for k in ASK_FIELDS if body.get(k) not in (None, "", False)}
        what = f"{out.get('kind', '?')}"
    else:
        fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
        out = {"strategy": str(body.get("strategy") or "")[:20],
               "fields": {str(p)[:80]: [str(v[0])[:4000], str(v[1])[:8]] for p, v in list(fields.items())[:400]
                          if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] is not None}}
        if body.get("confirm") in (True, 1, "1", "on", "true"):
            out["confirm"] = "1"
        what = f"save {out['strategy']} ({len(out['fields'])} field{'s' if len(out['fields']) != 1 else ''})"
    if code:
        out["code"] = code
    import urllib.parse
    st, j = _call("POST", f"/api/v1/app/support/{urllib.parse.quote(key, safe='')}/{action}", out, token=s["token"])
    ans = _post_answer(s, st, j, time.time())
    _audit(f"{s.get('username')!r} support {what} on {key}: " + ("sent" if ans.get("ok") else f"refused ({st})"))
    return ans
