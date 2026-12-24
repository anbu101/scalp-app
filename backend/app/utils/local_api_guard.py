# backend/app/utils/local_api_guard.py
# ── LOCAL_API_GUARD_20261224 ── (DEF-252)
"""
Who may change something through the app's own API.

The API has no login, and the app listens on every network address of the
computer (the phone needs that). The rule, for every request that changes
something (trade modes, lots, KILL, credentials, settings):

  this computer, Tailscale (phone, car, VPS)   allowed, as before
  another device on the local network          may look (GET), may not change,
                                                unless the user turned on "Allow
                                                control from other devices on my
                                                Wi-Fi" on this computer (OFF by default)
  any other address                             refused
  a web page that is not the app (Origin)       refused, wherever it is open
  a name the app is not opened by (Host)        refused (DNS rebinding)

Reads stay as they were, except those under GUARDED_READS: they hand out a secret
or do something, so they follow the same rule.

Uvicorn already replaces the caller's address by X-Forwarded-For when the
request comes from this computer; here that header can only make the answer
stricter, and it is ignored from anywhere else. Tailscale's own proxy (serve /
Funnel) never gets this far: funnel_guard.py lets only the Kite callback in.

Pure functions plus a small ASGI class; reads cost one comparison.
"""
import ipaddress
import json
import os
import socket
import tempfile
import time
from urllib.parse import urlsplit

from app.utils.app_paths import STATE_DIR

FENCE = "LOCAL_API_GUARD_20261224"

# Where a caller is, from most to least trusted.
HERE, TAILSCALE, WIFI, OTHER = "this_computer", "tailscale", "wifi", "other"
_RANK = (HERE, TAILSCALE, WIFI, OTHER)

READS = ("GET", "HEAD", "OPTIONS")
# Reads that follow the same rule as a change: the Telegram settings hold the bot token (bot-info and chat-info can
# carry it in an error text), and debug/run-* sends a message. Only the Connections page asks for them.
GUARDED_READS = "/api/telegram/"
# A read that happens to be a POST: the comparison page asks for it by itself.
READ_POSTS = frozenset({"/api/backtest/margin-estimate"})

# The app's own window: macOS / Linux, then Windows.
WINDOW_ORIGINS = ("tauri://localhost", "http://tauri.localhost", "https://tauri.localhost")
# Pages allowed to READ the answers from another origin (CORS): the window, pages served by this computer
# (the dev server), and the dev server opened from a phone (address, Tailscale name or short name). The app's own page
# is same-origin and needs none.
CORS_ORIGIN_REGEX = (
    r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"
    r"|http://(10\.\d+|192\.168|172\.(1[6-9]|2\d|3[01])|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d+\.\d+:3000"
    r"|http://[a-z0-9-]+(\.[a-z0-9-]+\.ts\.net)?:3000"
)

_TAILSCALE_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
_WIFI_NETS = tuple(ipaddress.ip_network(n) for n in
                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10"))
# Endings nobody can register on the internet, plus Tailscale's own.
_KNOWN_ENDINGS = (".ts.net", ".localhost", ".local", ".lan", ".home", ".home.arpa", ".internal", ".localdomain")

SETTING_LABEL = "Allow control from other devices on my Wi-Fi"
_HOW = (f"To allow it, open Connections on the computer that runs Scalp and turn on \"{SETTING_LABEL}\", "
        "or open Scalp at its Tailscale address.")
MSG_WIFI = "This device can look, but it cannot change anything. " + _HOW
MSG_WIFI_READ = "This is not shown on this device. " + _HOW
MSG_OTHER = "Changes are accepted only from the computer that runs Scalp, or over Tailscale."
MSG_PAGE = "Refused: this came from another web page, not from Scalp."
MSG_NAME = "Refused: Scalp does not know the address it was opened by. Open it by its IP address or its Tailscale name."


# ── where a caller is ────────────────────────────────────────────────
def _ip(text):
    text = str(text).strip().strip("[]")
    try:
        ip = ipaddress.ip_address(text.split("%")[0] if ":" in text else text)   # fe80::1%en0
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def _place(ip):
    if ip is None:
        return OTHER
    if ip.is_loopback:
        return HERE
    if any(ip in n for n in _TAILSCALE_NETS):
        return TAILSCALE
    return WIFI if any(ip in n for n in _WIFI_NETS) else OTHER


def _headers(scope, name):
    return [v.decode("latin-1").strip() for k, v in scope.get("headers") or [] if k.lower() == name]


def caller(scope):
    """HERE, TAILSCALE, WIFI or OTHER. Not known = OTHER."""
    client = scope.get("client")
    if not client:
        return OTHER
    hops = [h.strip() for v in _headers(scope, b"x-forwarded-for") for h in v.split(",") if h.strip()]
    if client[0] is None:
        # Uvicorn's answer when this computer sent the request and every forwarded address is this computer too.
        place = HERE if hops else OTHER
    else:
        ip = _ip(client[0])
        server = scope.get("server")
        same = ip is not None and server is not None and _ip(server[0]) == ip and not ip.is_unspecified
        place = HERE if same else _place(ip)   # this computer, opened by its own Wi-Fi address
    if place == HERE:
        place = max([place] + [_place(_ip(h)) for h in hops], key=_RANK.index)
    return place


# ── which page sent it, and by which name ────────────────────────────
def _hostname(netloc):
    try:
        return (urlsplit("//" + netloc).hostname or "").rstrip(".")
    except ValueError:
        return ""


def name_ok(host):
    """Is this a name the app is opened by? An IP address, a name without a dot (localhost, the short Tailscale
    name), *.ts.net, a local-network name, or this computer's own name."""
    name = _hostname(host)
    if not name:
        return False
    return bool(_ip(name)) or "." not in name or name.endswith(_KNOWN_ENDINGS) or name == socket.gethostname().lower()


def page_ok(origin, host):
    """Is this page the app itself: its window, a page served by this computer, or a page on the same machine as `host`?"""
    if origin.lower() in WINDOW_ORIGINS:
        return True
    scheme, _, netloc = origin.partition("://")
    name = _hostname(netloc)
    if scheme.lower() not in ("http", "https") or not name:   # "null", a file, an extension
        return False
    return name in ("localhost", "127.0.0.1", "::1") or name == _hostname(host)


def refusal(scope, wifi_allowed):
    """None = go on; else (reason, sentence for the user). `wifi_allowed` is a callable, asked only when it matters."""
    method, path = str(scope.get("method") or "").upper(), scope.get("path") or ""
    if method in READS and not path.startswith(GUARDED_READS):
        return None
    host = (_headers(scope, b"host") or [""])[0]
    if host and not name_ok(host):
        return "name", MSG_NAME
    origins = _headers(scope, b"origin")
    if not all(page_ok(o, host) for o in origins):
        return "page", MSG_PAGE
    if not origins and "cross-site" in _headers(scope, b"sec-fetch-site"):   # a link or picture: no Origin, but the browser says so
        return "page", MSG_PAGE
    if path in READ_POSTS:
        return None
    place = caller(scope)
    if place in (HERE, TAILSCALE) or (place == WIFI and wifi_allowed()):
        return None
    return place, MSG_OTHER if place == OTHER else MSG_WIFI_READ if method in READS else MSG_WIFI


# ── the setting ──────────────────────────────────────────────────────
SETTING_FILE = STATE_DIR / "local_access.json"


def wifi_allowed():
    """OFF unless the file says exactly true: missing, damaged or old = OFF."""
    try:
        v = json.loads(SETTING_FILE.read_text(encoding="utf-8"))
        return isinstance(v, dict) and v.get("allow_wifi") is True
    except Exception:
        return False


def set_wifi_allowed(on):
    SETTING_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(SETTING_FILE.parent), prefix=".local_access.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"allow_wifi": bool(on)}, f)
        os.replace(tmp, SETTING_FILE)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _audit(msg):
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass


# ── the middleware ───────────────────────────────────────────────────
_LOG_EVERY_SEC = 10.0


class LocalApiGuard:
    """ASGI middleware. Add it BEFORE CORSMiddleware (so it runs inside it and a refusal keeps its CORS headers)."""

    def __init__(self, app):
        self.app = app
        self._last_log = 0.0
        self._suppressed = 0

    def _log(self, scope, reason):
        now = time.monotonic()
        if self._last_log and now - self._last_log < _LOG_EVERY_SEC:
            self._suppressed += 1
            return
        extra = f" (+{self._suppressed} more)" if self._suppressed else ""
        who = (scope.get("client") or ("?",))[0]
        what = ascii(f"{scope.get('method')} {scope.get('path')}")[:200]   # the caller chose these words: one short line, always
        _audit(f"[API_GUARD] refused {what} from {who}: {reason}{extra}")
        self._last_log, self._suppressed = now, 0

    async def __call__(self, scope, receive, send):
        no = refusal(scope, wifi_allowed) if scope.get("type") == "http" else None
        if no is None:
            await self.app(scope, receive, send)
            return
        reason, sentence = no
        self._log(scope, reason)
        body = json.dumps({"ok": False, "code": "control_refused", "reason": reason, "detail": sentence, "error": sentence}).encode()
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
