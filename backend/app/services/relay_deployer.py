# backend/app/services/relay_deployer.py
"""
Relay Deployer
==============
SSHes into the user's OCI instance and deploys the order relay
service automatically. Called from relay_routes.py when the user
clicks "Deploy Relay" in the Connections UI.

No manual steps needed on the OCI side after this runs.
"""

import errno
import io
import textwrap
import os
import json
import secrets
import time
import threading

import requests
_session = requests.Session()

from pathlib import Path
from typing import Tuple, Optional

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import (
    record_alert,
    record_alert_once,
    clear_alert_once,
    is_alert_active,
)

# --------------------------------------------------
# AUTO RECOVERY STATE
# --------------------------------------------------

_relay_fail_count  = 0
_last_recovery_ts  = 0
_RECOVERY_LOCK     = threading.Lock()

_MAX_FAIL_BEFORE_RECOVERY = 3
# (_RECOVERY_COOLDOWN_S: see RELAY_RECOVERY_SAFE_20261115 below — it is now used)

RELAY_CONFIG_PATH = Path.home() / ".scalp-app" / "relay_config.json"

_relay_states = {}   # host -> True/False
_active_relay = None
_state_lock = threading.Lock()
_last_unreachable_log = {}   # host -> last log timestamp

# Edge-triggered in-app alert key for the aggregate "all relays down" state.
# Used by _run_one_relay_check so the bell gets ONE alert when every relay goes
# down (not one per 30s poll), and ONE recovery alert when a relay comes back.
_RELAY_DOWN_KEY = "relay_down"

# --------------------------------------------------
# RELAY SERVICE SOURCE
# --------------------------------------------------

RELAY_SERVICE_SOURCE = """
#!/usr/bin/env python3
# oci_order_relay.py — Scalp Terminal Order Relay (HARDENED 2026)
# Pure stdlib HTTP server with anti-de-scheduling keepwarm

import http.server
import socketserver
import socket
import io
import collections
import json
import hmac
import os
import sys
import logging
import time
import urllib.parse
import threading as _threading
import hashlib

import requests as _req
_orig = _req.Session.request
def _timed(self, method, url, **kw):
    if kw.get("timeout") is None:
        kw["timeout"] = (3, 8)
    return _orig(self, method, url, **kw)
_req.Session.request = _timed

from kiteconnect import KiteConnect
# ── RELAY_REJECT_PASSTHRU_20260915 ── Kite exception classes, so a
# broker rejection is answered as 422 (not a generic 500 the client
# mistakes for a relay fault and retries elsewhere).
try:
    from kiteconnect.exceptions import (KiteException, InputException,
                                        OrderException, PermissionException,
                                        TokenException)
except Exception:  # very old kiteconnect: still classify by name
    KiteException = InputException = OrderException = None
    PermissionException = TokenException = None
_KITE_DECISION = tuple(c for c in (InputException, OrderException,
                                   PermissionException, TokenException) if c)
_KITE_DECISION_NAMES = ("InputException", "OrderException",
                        "PermissionException", "TokenException")

RELAY_SECRET = os.environ.get("RELAY_SECRET", "")
if not RELAY_SECRET:
    sys.exit("RELAY_SECRET not set")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("relay")

# ── RELAY_SLOTS_20261224 ── (DEF-253) An order slot is for a complete request
# with the right secret, and it is taken right before the broker is called.
#   * a request must be complete within _READ_S and _MAX_BODY;
#   * connections that have not shown the secret are counted apart: over
#     _MAX_WAITING the oldest of them is dropped, a new one always gets in;
#   * no order slot free within _SLOT_WAIT_S: 429.
# All of this happens BEFORE anything is sent to the broker, and is answered
# with a 4xx, which the app reads as "not sent, use the next relay". Once the
# broker is called nothing here cuts the request: a lost answer stays "unclear"
# to the app, which then looks the order up before it sends it again.
RELAY_VERSION   = 2           # in /health; a relay that does not send it is older
_READ_S         = 5.0         # the whole request, from connect to last byte
_WRITE_S        = 10.0
_MAX_BODY       = 64 * 1024   # a real order is under 5 KB
_MAX_WAITING    = 100
_MAX_CONCURRENT = 20          # broker calls at the same time
_SLOT_WAIT_S    = 1.0

_sema = _threading.BoundedSemaphore(_MAX_CONCURRENT)
_waiting = collections.OrderedDict()     # connections that have not shown the secret, oldest first
_waiting_lock = _threading.Lock()


def _enter(sock):
    with _waiting_lock:
        if len(_waiting) >= _MAX_WAITING:
            oldest, _ = _waiting.popitem(last=False)
            try:
                # stops the reading only: its thread sees the end of the request,
                # answers if there was one, and closes
                oldest.shutdown(socket.SHUT_RD)
            except OSError:
                pass
        _waiting[sock] = True


def _leave(sock):
    # shown the secret, or closed: it can no longer be dropped to make room
    with _waiting_lock:
        _waiting.pop(sock, None)


class _RequestReader(io.RawIOBase):
    # Reads the request with one deadline for all of it, not one per byte.
    def __init__(self, sock):
        self._sock = sock
        self._end  = time.monotonic() + _READ_S
        self._left = 2 * _MAX_BODY                   # request line and headers + body

    def readable(self):
        return True

    def readinto(self, buf):
        wait = self._end - time.monotonic()
        if wait <= 0 or self._left <= 0:
            raise socket.timeout("request not complete in time")
        self._sock.settimeout(wait)
        n = self._sock.recv_into(memoryview(buf)[:self._left])
        self._left -= n
        return n


class _TooBig(ValueError):
    pass


def _verify(headers):
    auth = headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return False
    return hmac.compare_digest(auth[7:].strip(), RELAY_SECRET)


def _kite(api_key, access_token):
    k = KiteConnect(api_key=api_key)
    k.set_access_token(access_token)
    return k


class Handler(http.server.BaseHTTPRequestHandler):

    def setup(self):                                 # ── RELAY_SLOTS_20261224 ──
        super().setup()
        self.rfile.close()
        self.rfile = io.BufferedReader(_RequestReader(self.connection))

    def log_message(self, fmt, *args):
        pass

    def _json(self, code, data):
        self.connection.settimeout(_WRITE_S)         # ── RELAY_SLOTS_20261224 ──
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ── RELAY_SLOTS_20261224 BEGIN ──
    def _refuse(self, code, data):
        # Answer, then let the rest of the request run out: closing on unread
        # bytes resets the connection, and the app could lose this answer.
        self._json(code, data)
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while self.rfile.read1(4096):
                pass
        except Exception:
            pass

    def _authenticated(self):
        if not _verify(self.headers):
            self._refuse(403, {"error": "forbidden"})
            return False
        _leave(self.connection)
        return True

    def _take_slot(self):
        if _sema.acquire(timeout=_SLOT_WAIT_S):
            return True
        log.warning("[BUSY] %s refused, nothing was sent", self.path.split("?", 1)[0])
        self._json(429, {"error": "server_busy"})
        return False
    # ── RELAY_SLOTS_20261224 END ──

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > _MAX_BODY:                            # ── RELAY_SLOTS_20261224 ──
            raise _TooBig("body too large")
        return json.loads(self.rfile.read(n)) if n else {}

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {
                "status": "ok",
                "relay": "scalp-terminal",
                "ts": int(time.time()),
                "version": RELAY_VERSION,            # ── RELAY_SLOTS_20261224 ──
            })
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._authenticated():                # ── RELAY_SLOTS_20261224 ──
            return
        try:
            body = self._body()
        except Exception as e:
            code = 408 if isinstance(e, socket.timeout) else 413 if isinstance(e, _TooBig) else 400
            self._refuse(code, {"error": f"bad request: {e}"})
            return

        api_key      = body.get("api_key", "")
        access_token = body.get("access_token", "")
        if not api_key or not access_token:
            self._json(400, {"error": "missing credentials"})
            return

        if not self._take_slot():                    # ── RELAY_SLOTS_20261224 ──
            return
        try:
            self._forward(api_key, access_token, body)
        finally:
            _sema.release()

    def _forward(self, api_key, access_token, body):
        k    = _kite(api_key, access_token)
        path = self.path

        try:
            if path == "/relay/place_order":
                kw = {f: body[f] for f in (
                    "variety", "exchange", "tradingsymbol",
                    "transaction_type", "quantity", "order_type", "product"
                )}
                for opt in ("price", "trigger_price", "tag"):
                    if body.get(opt) is not None:
                        kw[opt] = body[opt]
                oid = k.place_order(**kw)
                log.info("[ORDER] %s %s qty=%s id=%s",
                         body.get("tradingsymbol"), body.get("transaction_type"),
                         body.get("quantity"), oid)
                self._json(200, {"order_id": oid})

            elif path == "/relay/place_gtt":
                res = k.place_gtt(
                    trigger_type=body["trigger_type"],
                    tradingsymbol=body["tradingsymbol"],
                    exchange=body["exchange"],
                    trigger_values=body["trigger_values"],
                    last_price=body["last_price"],
                    orders=body["orders"],
                )
                tid = res.get("trigger_id", res) if isinstance(res, dict) else res
                log.info("[GTT] %s gtt_id=%s", body.get("tradingsymbol"), tid)
                self._json(200, {"trigger_id": tid})

            # ── ACC2_RELAY ── Angel One passthrough. Desktops cannot reach
            # Angel's order API from a residential IP (AG7002); this forwards
            # from the relay's REGISTERED static IP. Target path is WHITELISTED
            # so the relay can never become an open proxy. Angel credentials
            # are per-call and never stored on the relay.
            elif path == "/relay/angel":
                import urllib.request as _u
                ANGEL_BASE = "https://apiconnect.angelone.in"
                ALLOWED = (
                    "/rest/secure/angelbroking/order/v1/placeOrder",
                    "/rest/secure/angelbroking/order/v1/cancelOrder",
                    "/rest/secure/angelbroking/order/v1/modifyOrder",
                    "/rest/secure/angelbroking/gtt/v1/createRule",
                    "/rest/secure/angelbroking/gtt/v1/cancelRule",
                    "/rest/secure/angelbroking/gtt/v1/modifyRule",
                )
                tgt = body.get("angel_path", "")
                if tgt not in ALLOWED:
                    self._json(403, {"error": f"path not allowed: {tgt}"})
                    return
                jwt  = body.get("angel_jwt", "")
                akey = body.get("angel_api_key", "")
                if not jwt or not akey:
                    self._json(400, {"error": "missing angel credentials"})
                    return
                _payload = json.dumps(body.get("angel_payload") or {}).encode()
                _req = _u.Request(ANGEL_BASE + tgt, data=_payload, method="POST")
                for _hk, _hv in (
                    ("Content-Type", "application/json"),
                    ("Accept", "application/json"),
                    ("X-UserType", "USER"), ("X-SourceID", "WEB"),
                    ("X-ClientLocalIP", "127.0.0.1"),
                    ("X-ClientPublicIP", "127.0.0.1"),
                    ("X-MACAddress", "aa:bb:cc:dd:ee:ff"),
                    ("X-PrivateKey", akey),
                    ("Authorization", "Bearer " + jwt),
                ):
                    _req.add_header(_hk, _hv)
                with _u.urlopen(_req, timeout=15) as _r:
                    _out = json.loads(_r.read().decode())
                log.info("[ANGEL] %s ok=%s", tgt, _out.get("status"))
                self._json(200, _out)

            elif path == "/relay/cancel_order":
                k.cancel_order(variety=body["variety"], order_id=body["order_id"])
                self._json(200, {"cancelled": body["order_id"]})

            # ── TSG_ENTRY_REPEG ── D1: order modify. Modification is an
            # order-management action, so it must originate from this
            # static IP just like placement. Whitelisted fields only.
            elif path == "/relay/modify_order":
                kw = {"variety": body["variety"], "order_id": body["order_id"]}
                for opt in ("price", "quantity", "order_type", "trigger_price"):
                    if body.get(opt) is not None:
                        kw[opt] = body[opt]
                oid = k.modify_order(**kw)
                log.info("[MODIFY] order_id=%s price=%s",
                         body.get("order_id"), body.get("price"))
                self._json(200, {"order_id": oid})

            else:
                self._json(404, {"error": "unknown endpoint"})

        except Exception as e:
            # ── RELAY_REJECT_PASSTHRU_20260915 ── the broker answered: say
            # so in a status the client treats as TERMINAL, with Kite's text.
            #   422 — Kite decision (Input/Order/Permission/Token)
            #   502 — Kite spoke but did not accept (Network/General/Data)
            #   500 — relay-internal fault (unchanged; client tries next relay)
            name = type(e).__name__
            if (_KITE_DECISION and isinstance(e, _KITE_DECISION)) or name in _KITE_DECISION_NAMES:
                log.warning("[REJECT] %s: %s: %s", path, name, e)
                self._json(422, {"error": str(e), "kite_exception": name,
                                 "code": getattr(e, "code", None)})
            elif (KiteException and isinstance(e, KiteException)) or name.endswith("Exception") and name.startswith(("Network", "General", "Data")):
                log.warning("[KITE_ERR] %s: %s: %s", path, name, e)
                self._json(502, {"error": str(e), "kite_exception": name,
                                 "code": getattr(e, "code", None)})
            else:
                log.error("[ERROR] %s: %s", path, e)
                self._json(500, {"error": str(e)})

    def do_DELETE(self):
        if not self._authenticated():                # ── RELAY_SLOTS_20261224 ──
            return
        if not self.path.startswith("/relay/gtt/"):
            self._json(404, {"error": "not found"})
            return
        if not self._take_slot():                    # ── RELAY_SLOTS_20261224 ──
            return
        try:
            raw = self.path.split("?", 1)
            tid = int(raw[0].split("/")[-1])
            qs  = urllib.parse.parse_qs(raw[1]) if len(raw) > 1 else {}
            _kite(
                qs.get("api_key", [""])[0],
                qs.get("access_token", [""])[0],
            ).delete_gtt(tid)
            self._json(200, {"cancelled": tid})
        except Exception as e:
            name = type(e).__name__   # ── RELAY_REJECT_PASSTHRU_20260915 ──
            if (_KITE_DECISION and isinstance(e, _KITE_DECISION)) or name in _KITE_DECISION_NAMES:
                self._json(422, {"error": str(e), "kite_exception": name})
            else:
                self._json(500, {"error": str(e)})
        finally:
            _sema.release()                          # ── RELAY_SLOTS_20261224 ──


class ThreadingRelay(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads      = True
    allow_reuse_address = True
    request_queue_size  = 128        # ── RELAY_SLOTS_20261224 ── was 5: room for a burst of orders

    # ── RELAY_SLOTS_20261224 ── every connection starts on the waiting list and
    # leaves it when it shows the secret or closes
    def process_request(self, request, client_address):
        _enter(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        _leave(request)
        super().shutdown_request(request)


def _keepwarm():
    # Pure sleep — keeps the process visible to the OS scheduler so OCI
    # free-tier CPU throttle cannot de-schedule it for minutes at a time.
    # Zero file I/O, zero CPU cost. time.sleep(5) is all that's needed.
    while True:
        time.sleep(5)


if __name__ == "__main__":
    _threading.Thread(target=_keepwarm, daemon=True, name="keepwarm").start()
    server = ThreadingRelay(("0.0.0.0", 8001), Handler)
    log.info("Scalp relay listening on 0.0.0.0:8001 (hardened mode)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
"""


# --------------------------------------------------
# RELAY CONFIG CACHE
# --------------------------------------------------

_relay_cfg: Optional[dict] = None


def _load_relay_config() -> Optional[dict]:
    global _relay_cfg

    if _relay_cfg is not None:
        return _relay_cfg if _relay_cfg else None

    if not RELAY_CONFIG_PATH.exists():
        _relay_cfg = False
        return None

    try:
        cfg = json.loads(RELAY_CONFIG_PATH.read_text())
        if cfg.get("enabled") and cfg.get("relays") and cfg.get("secret"):
            _relay_cfg = cfg
            write_audit_log(f"[RELAY] Order relay ENABLED → {cfg['url']}")
            return _relay_cfg
        else:
            write_audit_log("[RELAY] relay_config.json present but disabled or incomplete")
            _relay_cfg = False
            return None
    except Exception as e:
        write_audit_log(f"[RELAY] Failed to load relay_config.json ERR={e}")
        _relay_cfg = False
        return None



def _invalidate_relay_cache():
    global _relay_cfg
    _relay_cfg = None
    write_audit_log("[RELAY] Config cache invalidated — will reload on next order")


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

_HEALTH_TIMEOUT_S = 5   # generous — survives OCI jitter without false positives


# ── RELAY_CALM_20261226 BEGIN ── (DEF-328, TD-374)
# One slow answer on a busy Wi-Fi raised "Orders cannot reach Zerodha". Now a
# failure counts only when a second check fails too, and two cases are told
# apart from a server that is down:
#   * the computer has just woken up (a Mac wakes for seconds at a time in its
#     sleep, without a network): not judged for _WAKE_QUIET_S;
#   * the computer itself has no network: said after _NO_NET_CHECKS in a row,
#     with its own words (RELAY_NETWORK).
# Orders do not look at any of this: each one tries the relay itself.
_RECHECK_AFTER_S = 5
_WAKE_QUIET_S    = 60
_NO_NET_CHECKS   = 3
_NO_NET_ERRNOS   = frozenset(getattr(errno, n) for n in ("ENETDOWN", "ENETUNREACH", "EADDRNOTAVAIL"))

_no_net_urls  = set()    # relays whose last check failed because this computer has no network
_no_net_count = 0
_net_said     = False    # the alert that is on names this computer's network, not the server
_clock_offset = None     # wall clock minus monotonic clock, which stands still while a Mac or Linux computer sleeps
_woke_at      = None     # monotonic time


def _is_no_network(e) -> bool:
    """True when the error says that this computer has no network. Looks through the wrapped errors."""
    seen, todo = set(), [e]
    while todo:
        x = todo.pop()
        if not isinstance(x, BaseException) or id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, OSError) and x.errno in _NO_NET_ERRNOS:
            return True
        todo += [x.__cause__, x.__context__, getattr(x, "reason", None), *x.args]
    return False


def _just_woke() -> bool:
    """True within _WAKE_QUIET_S of the computer waking up. On Windows both clocks run on in sleep: see _nap."""
    global _clock_offset, _woke_at
    mono = time.monotonic()
    offset = time.time() - mono
    if _clock_offset is not None and offset - _clock_offset > 5:
        _woke_at = mono
    _clock_offset = offset
    return _woke_at is not None and mono - _woke_at < _WAKE_QUIET_S


def _nap(seconds):
    """time.sleep that notices when the computer slept in it, on Windows too."""
    global _woke_at
    t0 = time.monotonic()
    time.sleep(seconds)
    if time.monotonic() - t0 > seconds + 20:
        _woke_at = time.monotonic()


def _check_relay_health_with_retry(url: str) -> bool:
    if _check_relay_health_once(url):
        return True
    if is_alert_active(_RELAY_DOWN_KEY) and not _net_said:
        return False                 # already said: one check at a time, the repair is not held up
    _nap(_RECHECK_AFTER_S)
    if not _check_relay_health_once(url):
        return False
    write_audit_log("[RELAY] Health check: no answer at first, the second check is fine")
    return True


def _check_relay_health_once(url: str) -> bool:
    _no_net_urls.discard(url)
    try:
        resp = _session.get(f"{url}/health", timeout=_HEALTH_TIMEOUT_S)
        if resp.status_code == 200:
            body = resp.json()
            return (
                body.get("relay") == "scalp-terminal"
                or body.get("status") == "ok"
            )
        if resp.status_code == 503:
            write_audit_log("[RELAY] Health check — relay returned 503 (overloaded)")
    except Exception as e:
        if _is_no_network(e):
            _no_net_urls.add(url)
        now = time.time()
        last = _last_unreachable_log.get(url, 0)

        if now - last > 30:
            write_audit_log(f"[RELAY] Health check failed: {e}")
            _last_unreachable_log[url] = now
    return False
# ── RELAY_CALM_20261226 END ──


# --------------------------------------------------
# TELEGRAM HELPERS
# --------------------------------------------------

def _get_telegram_credentials() -> tuple:
    try:
        from app.api.telegram_api import TELEGRAM_CONFIG
        if TELEGRAM_CONFIG:
            t = TELEGRAM_CONFIG.get("bot_token", "").strip()
            c = TELEGRAM_CONFIG.get("chat_id", "").strip()
            if t and c:
                return t, c
    except Exception:
        pass

    try:
        from app.utils.app_paths import APP_HOME
        for p in [APP_HOME / "telegram_config.json",
                   APP_HOME / "config" / "telegram_config.json"]:
            if not p.exists():
                continue
            try:
                cfg = json.loads(p.read_text())
                t = cfg.get("bot_token", "").strip()
                c = cfg.get("chat_id", "").strip()
                if t and c:
                    return t, c
            except Exception:
                continue
    except Exception:
        pass

    return None, None


def _send_relay_telegram(message: str):
    # ── TEST_ALERT_GUARD_20261015 ── a test process never reaches Telegram
    try:
        from app.utils.test_guard import outbound_blocked
        if outbound_blocked():
            print("[TELEGRAM][TEST_GUARD] suppressed — test process")
            return
    except Exception:
        pass
    bot_token, chat_id = _get_telegram_credentials()
    if not bot_token or not chat_id:
        return

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
            timeout=10,
        )
        if resp.ok:
            write_audit_log("[RELAY] Telegram message delivered")
        else:
            write_audit_log(f"[RELAY] Telegram API {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        write_audit_log(f"[RELAY] Telegram send failed: {e}")


def _notify_relay_down(host: str):
    write_audit_log("[RELAY] Sending relay-down Telegram alert...")
    _send_relay_telegram(
        f"🔴 <b>Order Relay Unreachable</b>\n\n"
        f"Host: <code>{host}</code>\n"
        f"Auto-recovery in progress. Direct fallback active — orders NOT dropped.\n\n"
        f"If not recovered in 5 min, check OCI console (instance must be Running)."
    )


def _notify_relay_recovered(host: str):
    write_audit_log("[RELAY] Sending relay-recovered Telegram alert...")
    _send_relay_telegram(
        f"✅ <b>Order Relay Recovered</b>\n\n"
        f"Host: <code>{host}</code>\n"
        f"Relay is healthy again — orders will route normally."
    )


# --------------------------------------------------
# TRANSITION TRACKER
# --------------------------------------------------

def _handle_health_result(is_active: bool, host: str):
    global _relay_states, _active_relay

    previous = _relay_states.get(host)
    _relay_states[host] = is_active

    # Identify primary
    try:
        cfg = json.loads(RELAY_CONFIG_PATH.read_text())
        relays = cfg.get("relays", [])
        primary_host = next((r["host"] for r in relays if r.get("is_primary")), None)
    except:
        primary_host = None

    # INIT
    if previous is None:
        write_audit_log(f"[RELAY_MONITOR] INIT {host} → {'UP' if is_active else 'DOWN'}")

        if is_active and _active_relay is None:
            _active_relay = host
            write_audit_log(f"[RELAY] Initial active relay → {host}")

        return

    # 🔴 DOWN
    if previous is True and not is_active:
        write_audit_log(f"[RELAY_MONITOR] DOWN {host}")

        # PRIMARY DOWN
        if host == primary_host:
            write_audit_log("[RELAY_FAILOVER] PRIMARY DOWN → switching to secondary")

            # find secondary
            for h, state in _relay_states.items():
                if h != primary_host and state:
                    _active_relay = h
                    _send_relay_telegram(
                        f"🔴 <b>Primary Relay Down</b>\n\n"
                        f"Primary: <code>{primary_host}</code>\n"
                        f"Using Secondary: <code>{h}</code>\n\n"
                        f"Orders continue via backup."
                    )
                    return

            # no secondary
            _active_relay = None
            _send_relay_telegram(
                f"🚨 <b>ALL RELAYS DOWN</b>\n\n"
                f"Primary: <code>{primary_host}</code>\n"
                f"No backup available.\n\n"
                f"Orders WILL FAIL. Check immediately."
            )

        return

    # 🟢 UP
    if previous is False and is_active:
        write_audit_log(f"[RELAY_MONITOR] UP {host}")

        # PRIMARY RECOVERY
        if host == primary_host:
            if _active_relay != primary_host:
                _active_relay = primary_host
                _send_relay_telegram(
                    f"✅ <b>Primary Relay Restored</b>\n\n"
                    f"Primary: <code>{primary_host}</code>\n"
                    f"Switched back from secondary.\n\n"
                    f"Normal routing resumed."
                )
            return

        # secondary up → ignore (no noise)
        return


# --------------------------------------------------
# BACKGROUND MONITOR
# --------------------------------------------------

MONITOR_INTERVAL_S = 30  # 30s is plenty — recovery fires after 3 consecutive failures


def start_relay_monitor():
    t = threading.Thread(target=_relay_monitor_loop, daemon=True, name="RelayMonitor")
    t.start()
    write_audit_log("[RELAY_MONITOR] Background monitor started")


def _relay_monitor_loop():
    time.sleep(3)
    while True:
        try:
            _run_one_relay_check()
        except Exception as e:
            write_audit_log(f"[RELAY_MONITOR][ERROR] {e}")
        _nap(MONITOR_INTERVAL_S)     # ── RELAY_CALM_20261226 ──


def _relay_enabled_now() -> bool:       # ── RELAY_CALM_20261226 ──
    try:
        return bool(json.loads(RELAY_CONFIG_PATH.read_text()).get("enabled"))
    except Exception:
        return True                  # unreadable just now: judge as before


def _run_one_relay_check():
    global _relay_fail_count, _last_recovery_ts, _no_net_count, _net_said

    if not RELAY_CONFIG_PATH.exists():
        return

    try:
        cfg = json.loads(RELAY_CONFIG_PATH.read_text())
    except Exception:
        return

    if not cfg.get("enabled"):
        # ── RELAY_CALM_20261226 ── switched off: nothing of the last outage may mute the next one
        clear_alert_once(_RELAY_DOWN_KEY)
        _net_said, _no_net_count, _relay_fail_count = False, 0, 0
        return

    relays = cfg.get("relays", [])
    if not relays:
        return

    any_active = False
    failed = []                      # ── RELAY_CALM_20261226 ──
    _just_woke()                     # a sleep since the last check is noticed before this one

    # 🔥 PRIORITIZE PRIMARY FIRST
    primary = None
    secondary = []

    for r in relays:
        if r.get("is_primary"):
            primary = r
        else:
            secondary.append(r)

    ordered_relays = []
    if primary:
        ordered_relays.append(primary)
    ordered_relays.extend(secondary)

    for relay in ordered_relays:
        url = relay["url"]
        host = relay.get("host", url)

        is_active = _check_relay_health_with_retry(url)
        if not is_active:            # ── RELAY_CALM_20261226 ── judged below
            failed.append((url, host))
            continue
        _handle_health_result(True, host)
        any_active = True
        _last_unreachable_log.pop(host, None)  # reset when recovered

    # ── RELAY_CALM_20261226 BEGIN ──
    if failed and not _relay_enabled_now():
        return                       # switched off while this round was checking
    if failed and _just_woke():
        write_audit_log("[RELAY_MONITOR] no answer right after this computer woke up — not judged yet")
        failed = []
        if not any_active:
            return
    no_net = bool(failed) and not any_active and all(u in _no_net_urls for u, _ in failed)
    _no_net_count = _no_net_count + 1 if no_net else 0
    if no_net and _no_net_count < _NO_NET_CHECKS:
        write_audit_log(f"[RELAY_MONITOR] this computer has no network ({_no_net_count} of {_NO_NET_CHECKS} checks)")
        return
    for url, host in reversed(failed):   # the primary last: it looks whether a backup is still there
        _handle_health_result(False, host)
        now = time.time()
        # 🔥 log only once every 30 seconds
        if now - _last_unreachable_log.get(host, 0) > 30:
            write_audit_log(f"[RELAY_MONITOR] {host} unreachable")
            _last_unreachable_log[host] = now
    # ── RELAY_CALM_20261226 END ──

    if any_active:
        _relay_fail_count = 0
        # If we were previously in the "all relays down" alerted state, this is
        # the recovery edge: fire ONE in-app recovery alert and re-arm the key.
        if is_alert_active(_RELAY_DOWN_KEY):
            record_alert(
                "RELAY_UP",
                "Order relay back online — live orders can route to the broker again.",
                severity="info",
            )
            clear_alert_once(_RELAY_DOWN_KEY)
        _net_said = False            # ── RELAY_CALM_20261226 ──
        return

    # ALL relays failed
    _relay_fail_count += 1
    write_audit_log(f"[RELAY_MONITOR] ALL RELAYS DOWN fail_count={_relay_fail_count}")

    # 🔔 In-app alert — edge-triggered: fires ONCE when all relays first go
    # down, then suppressed (this runs every 30s) until a relay recovers in the
    # any_active branch above, which clears the key and re-arms it.
    if no_net:                       # ── RELAY_CALM_20261226 ──
        # the words "order relays are DOWN" are what the Fleet Monitor knows the cause by
        if record_alert_once(
            _RELAY_DOWN_KEY,
            "RELAY_NETWORK",
            "This computer has no network, so all order relays are DOWN for it — live orders "
            "cannot reach the broker. Verify any open positions.",
            severity="error",
        ):
            _net_said = True
    else:
        if _net_said:                # the network is back, the server is not: say that too
            _net_said = False
            clear_alert_once(_RELAY_DOWN_KEY)
            _send_relay_telegram("🚨 <b>ALL RELAYS DOWN</b>\n\n"
                                 "This computer's network is back, but the relay does not answer.\n\n"
                                 "Orders WILL FAIL. Check immediately.")
        record_alert_once(
            _RELAY_DOWN_KEY,
            "RELAY_DOWN",
            "All order relays are DOWN — live orders cannot reach the broker. "
            "Two checks in a row had no answer. The app keeps checking and tries "
            "to repair the relay if it stays silent. Verify any open positions.",
            severity="error",
        )

    if _relay_fail_count >= _MAX_FAIL_BEFORE_RECOVERY:
        write_audit_log("[RELAY_MONITOR] Triggering recovery for ALL relays")

        for relay in relays:
            outcome = _attempt_relay_recovery(
                host=relay.get("host"),
                ssh_username=relay.get("ssh_username"),
                ssh_private_key_text=relay.get("ssh_key"),
                instance_id=relay.get("instance_id"),
            )
            write_audit_log(f"[RELAY_MONITOR] recovery {relay.get('host')} → {outcome}")

        _relay_fail_count = 0


# --------------------------------------------------
# STATUS CHECK
# --------------------------------------------------

def get_relay_status() -> dict:
    if not RELAY_CONFIG_PATH.exists():
        return {"configured": False, "active": False}

    try:
        cfg = json.loads(RELAY_CONFIG_PATH.read_text())
    except Exception:
        return {"configured": False, "active": False}

    if not cfg.get("enabled"):
        return {"configured": True, "active": False, "host": cfg.get("host")}

    statuses = []

    for relay in cfg.get("relays", []):
        url = relay["url"]
        host = relay.get("host")

        active = False
        try:
            resp = _session.get(f"{url}/health", timeout=_HEALTH_TIMEOUT_S)
            if resp.ok:
                active = True
        except:
            pass

        statuses.append({
            "host": host,
            "active": active
        })

    return {
        "configured": True,
        "active": any(r["active"] for r in statuses),
        "relays": statuses
    }


def disable_relay():
    if not RELAY_CONFIG_PATH.exists():
        return
    cfg = json.loads(RELAY_CONFIG_PATH.read_text())
    cfg["enabled"] = False
    RELAY_CONFIG_PATH.write_text(json.dumps(cfg, indent=2))

    try:
        from app.execution.zerodha_executor import _invalidate_relay_cache
        _invalidate_relay_cache()
    except Exception:
        pass

    # Reset per-relay health state so monitor re-establishes baseline
    with _state_lock:
        _relay_states.clear()
        global _active_relay
        _active_relay = None
    # Clear any active relay-down alert so a re-enable starts clean.
    clear_alert_once(_RELAY_DOWN_KEY)
    global _net_said                 # ── RELAY_CALM_20261226 ──
    _net_said = False


# --------------------------------------------------
# DEPLOY
# --------------------------------------------------

def deploy_relay(
    host: str,
    ssh_username: str,
    ssh_private_key_text: str,
    instance_id: str = None,
    progress_callback=None,
) -> Tuple[bool, str]:

    def progress(msg: str):
        write_audit_log(f"[RELAY_DEPLOY] {msg}")
        if progress_callback:
            progress_callback(msg)

    try:
        import paramiko
    except ImportError:
        return False, "paramiko not installed. Run: pip install paramiko --break-system-packages"

    relay_secret = secrets.token_hex(32)

    progress(f"Connecting to {host}...")

    try:
        pkey = _load_private_key(ssh_private_key_text)
    except Exception as e:
        return False, f"Could not parse SSH private key: {e}"

    client = None
    last_connect_err = None

    for attempt in range(1, 6):
        _client = paramiko.SSHClient()
        _client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            _client.connect(
                hostname=host,
                username=ssh_username,
                pkey=pkey,
                timeout=60,
                banner_timeout=60,
                auth_timeout=30,
                look_for_keys=False,
                allow_agent=False,
            )
            client = _client
            last_connect_err = None
            break
        except paramiko.AuthenticationException:
            _client.close()
            return False, (
                "SSH authentication failed. "
                "Make sure you are using the correct private key (.key file) "
                "for this OCI instance, and that the SSH username is correct "
                "(use 'opc' for Oracle Linux, 'ubuntu' for Ubuntu)."
            )
        except Exception as e:
            _client.close()
            last_connect_err = e
            if attempt < 6:
                progress(f"SSH connect attempt {attempt} failed ({e}), retrying in 8s...")
                time.sleep(8)

    if client is None:
        return False, (
            f"Could not connect to {host} after 5 attempts: {last_connect_err}. "
            "Checklist:\n"
            "1. IP address is correct (Networking tab in OCI console)\n"
            "2. Port 22 Ingress Rule exists in your OCI Security List\n"
            "3. Instance status is Running (not Stopped)\n"
            "4. SSH username is 'opc' for Oracle Linux, 'ubuntu' for Ubuntu"
        )

    progress("Connected. Setting up relay service...")

    try:
        progress("Uploading relay service...")

        ok, _, err = _run(
            client,
            "sudo mkdir -p /opt/scalp-relay && "
            f"sudo chown {ssh_username}:{ssh_username} /opt/scalp-relay",
            timeout=15,
        )
        if not ok:
            return False, f"Failed to create relay directory: {err}"

        sftp = client.open_sftp()
        with sftp.open("/tmp/oci_order_relay.py", "w") as f:
            f.write(RELAY_SERVICE_SOURCE)
        sftp.close()

        ok, _, err = _run(
            client,
            "sudo mv /tmp/oci_order_relay.py /opt/scalp-relay/oci_order_relay.py",
            timeout=10,
        )
        if not ok:
            return False, f"Failed to move relay file: {err}"

        progress("Checking Python installation...")

        _, py3_path, _ = _run(client, "which python3 || which python3.9 || which python3.11", timeout=10)
        py3_bin = py3_path.strip().split("\n")[0].strip() or "python3"

        _, pip_path, _ = _run(client, "which pip3 || which pip", timeout=10)
        pip_present = bool(pip_path.strip())

        _, venv_check, _ = _run(client, f"{py3_bin} -m venv --help 2>&1 | head -1", timeout=10)
        venv_present = "usage" in venv_check.lower() or "optional" in venv_check.lower()

        progress(f"Python: {py3_bin}  pip: {'yes' if pip_present else 'no'}  venv: {'yes' if venv_present else 'no'}")

        if not pip_present or not venv_present:
            _, pkg_out, _ = _run(client, "which dnf || which yum || which apt-get", timeout=10)
            pkg_bin = pkg_out.strip().split("\n")[0].strip()

            if "apt" in pkg_bin:
                ok, _, err = _run(
                    client,
                    "sudo apt-get update -qq && sudo apt-get install -y -qq python3 python3-pip python3-venv",
                    timeout=150,
                )
                if not ok:
                    return False, f"Failed to install system packages: {err}"
            elif "dnf" in pkg_bin or "yum" in pkg_bin:
                if not pip_present:
                    ok, _, err = _run(
                        client,
                        f"sudo {pkg_bin} install -y -q python3-pip "
                        "--disablerepo='*' --enablerepo='ol*_baseos*,ol*_appstream*,baseos,appstream' "
                        "--setopt=timeout=20 --setopt=retries=1",
                        timeout=90,
                    )
                    if not ok:
                        progress("dnf pip install failed, bootstrapping pip via get-pip.py...")
                        ok, _, err = _run(
                            client,
                            "curl -sS https://bootstrap.pypa.io/get-pip.py -o /tmp/get-pip.py && "
                            f"sudo {py3_bin} /tmp/get-pip.py --quiet",
                            timeout=60,
                        )
                        if not ok:
                            return False, f"Failed to install pip: {err}"
            else:
                return False, (
                    "Could not detect a package manager (apt/dnf/yum). "
                    "Make sure your OCI instance is running Ubuntu 22.04 or Oracle Linux 8/9."
                )
        else:
            progress("Python and pip already installed — skipping system packages")

        progress("Creating Python virtual environment...")
        ok, _, err = _run(client, f"{py3_bin} -m venv /opt/scalp-relay/venv", timeout=30)
        if not ok:
            _, pkg_out, _ = _run(client, "which dnf || which yum || which apt-get", timeout=10)
            pkg_bin = pkg_out.strip().split("\n")[0].strip()
            if "apt" in pkg_bin:
                _run(client, "sudo apt-get install -y -qq python3-venv", timeout=60)
            ok, _, err = _run(client, f"{py3_bin} -m venv /opt/scalp-relay/venv", timeout=30)
            if not ok:
                return False, f"Failed to create Python venv: {err}"

        progress("Installing relay Python packages...")
        ok, _, err = _run(
            client,
            "/opt/scalp-relay/venv/bin/pip install --quiet kiteconnect requests",
            timeout=120,
        )
        if not ok:
            return False, f"Failed to install Python packages: {err}"

        progress("Creating system service...")

        # CRITICAL: No RuntimeMaxSec here.
        # The previous version had RuntimeMaxSec=10800 which caused systemd
        # to kill the relay process after exactly 3 hours — this was the
        # root cause of the recurring 2h38m uptime pattern.
        service_content = textwrap.dedent(f"""
            [Unit]
            Description=Scalp Terminal Order Relay
            After=network.target

            [Service]
            Type=simple
            User={ssh_username}
            WorkingDirectory=/opt/scalp-relay
            Environment=RELAY_SECRET={relay_secret}
            ExecStart=/opt/scalp-relay/venv/bin/python3 /opt/scalp-relay/oci_order_relay.py
            Restart=always
            RestartSec=2
            TimeoutStartSec=10
            TimeoutStopSec=5
            LimitNOFILE=65535
            MemoryHigh=400M
            MemoryMax=600M
            CPUQuota=80%

            [Install]
            WantedBy=multi-user.target
        """).lstrip()

        with client.open_sftp() as sftp:
            with sftp.open("/tmp/scalp-relay.service", "w") as f:
                f.write(service_content)

        # Enable sysrq for force-reboot fallback in auto-recovery
        _run(client, "echo 'kernel.sysrq = 1' | sudo tee -a /etc/sysctl.conf", timeout=10)
        _run(client, "sudo sysctl -p", timeout=10)

        _run(client, "sudo systemctl stop scalp-relay 2>/dev/null || true", timeout=15)

        ok, _, err = _run(
            client,
            "sudo cp /tmp/scalp-relay.service /etc/systemd/system/scalp-relay.service "
            "&& sudo systemctl daemon-reload "
            "&& sudo systemctl enable scalp-relay "
            "&& sudo systemctl start scalp-relay",
            timeout=30,
        )
        if not ok:
            return False, f"Failed to start relay service: {err}"

        progress("Opening firewall port 8001...")

        _, fw_out, _ = _run(
            client,
            "sudo systemctl is-active firewalld 2>/dev/null || echo inactive",
            timeout=10,
        )
        if fw_out.strip() == "active":
            _run(
                client,
                "sudo firewall-cmd --permanent --add-port=8001/tcp && sudo firewall-cmd --reload",
                timeout=20,
            )
            progress("Opened port 8001 via firewalld")
        else:
            _run(
                client,
                "sudo iptables -C INPUT -p tcp --dport 8001 -j ACCEPT 2>/dev/null "
                "|| sudo iptables -A INPUT -p tcp --dport 8001 -j ACCEPT",
                timeout=10,
            )
            progress("Opened port 8001 via iptables")

        # --------------------------------------------------
        # WATCHDOG (INSTALLED BUT DISABLED)
        # --------------------------------------------------
        # We keep watchdog files for future use, but DO NOT enable it.
        # Backend handles failover → avoids flapping / false restarts.

        progress("Installing watchdog (disabled — backend managed)...")

        watchdog_script = (
            "#!/bin/bash\n"
            "LOG=/var/log/scalp-relay-watchdog.log\n"
            "\n"
            "check() {\n"
            "  for i in {1..3}; do\n"
            "    CODE=$(curl -s --max-time 5 -o /dev/null -w '%{http_code}' http://localhost:8001/health 2>/dev/null)\n"
            "    [ \"$CODE\" = \"200\" ] && return 0\n"
            "    sleep 1\n"
            "  done\n"
            "  return 1\n"
            "}\n"
            "\n"
            "if ! check; then\n"
            "  echo \"$(date): relay unhealthy — restarting\" >> \"$LOG\"\n"
            "  /bin/systemctl restart scalp-relay\n"
            "  echo \"$(date): restart issued\" >> \"$LOG\"\n"
            "fi\n"
        )

        watchdog_service = (
            "[Unit]\n"
            "Description=Scalp Terminal Relay Watchdog\n"
            "\n"
            "[Service]\n"
            "Type=oneshot\n"
            "ExecStart=/opt/scalp-relay/watchdog.sh\n"
        )

        watchdog_timer = (
            "[Unit]\n"
            "Description=Scalp Terminal Relay Watchdog Timer (every 60s)\n"
            "\n"
            "[Timer]\n"
            "OnBootSec=60\n"
            "OnUnitActiveSec=60\n"
            "AccuracySec=5\n"
            "\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        )

        timer_ok  = True
        timer_err = ""

        try:
            sftp = client.open_sftp()
            sftp.open("/tmp/scalp-relay-watchdog.sh",      "w").write(watchdog_script)
            sftp.open("/tmp/scalp-relay-watchdog.service", "w").write(watchdog_service)
            sftp.open("/tmp/scalp-relay-watchdog.timer",   "w").write(watchdog_timer)
            sftp.close()
        except Exception as e:
            timer_ok = False; timer_err = f"SFTP write: {e}"

        if timer_ok:
            ok, _, e = _run(
                client,
                "sudo cp /tmp/scalp-relay-watchdog.sh /opt/scalp-relay/watchdog.sh "
                "&& sudo chmod +x /opt/scalp-relay/watchdog.sh "
                "&& sudo cp /tmp/scalp-relay-watchdog.service "
                "    /etc/systemd/system/scalp-relay-watchdog.service "
                "&& sudo cp /tmp/scalp-relay-watchdog.timer "
                "    /etc/systemd/system/scalp-relay-watchdog.timer "
                "&& sudo systemctl daemon-reload",
                timeout=15,
            )
            if not ok:
                timer_ok = False; timer_err = f"install: {e}"

        # 🔥 CRITICAL: ALWAYS DISABLE watchdog (no auto-restart)
        _run(
            client,
            "sudo systemctl stop scalp-relay-watchdog.timer 2>/dev/null || true "
            "&& sudo systemctl disable scalp-relay-watchdog.timer 2>/dev/null || true",
            timeout=10,
        )

        # Clean any old keepalive mechanisms
        _run(
            client,
            "sudo systemctl disable --now scalp-relay-keepalive.service 2>/dev/null || true "
            "&& sudo systemctl disable --now scalp-relay-keepalive.timer 2>/dev/null || true "
            "&& sudo rm -f /etc/systemd/system/scalp-relay-keepalive.* "
            "/opt/scalp-relay/keepalive.sh 2>/dev/null || true",
            timeout=10,
        )

        # Clean cron leftovers
        _run(
            client,
            "crontab -l 2>/dev/null | grep -v scalp-relay | crontab - 2>/dev/null || true",
            timeout=10,
        )

        if not timer_ok:
            progress(f"Warning: watchdog install failed ({timer_err}) — relay works fine without it")
        else:
            progress("Watchdog installed but DISABLED — backend controls failover (recommended)")

        progress("Waiting for relay to start...")
        time.sleep(4)

        ok, out, err = _run(
            client,
            "curl -s --max-time 5 http://localhost:8001/health",
            timeout=15,
        )

        if not ok or "scalp-terminal" not in out:
            _, logs, _ = _run(
                client,
                "sudo journalctl -u scalp-relay --since '1 min ago' --no-pager -n 20",
                timeout=10,
            )
            return False, f"Relay started but health check failed. Service logs:\n{logs}"

        progress("Relay is healthy on OCI instance.")

    except Exception as e:
        return False, f"Deployment error: {e}"

    finally:
        client.close()

    progress("Saving relay configuration...")

    # 🔥 BUILD RELAY CONFIG ENTRY
    relay_entry = {
        "host": host,
        "url": f"http://{host}:8001",
        "secret": relay_secret,
        "ssh_username": ssh_username,
        "ssh_key": ssh_private_key_text,
        "instance_id": instance_id,
    }

    # 🔥 LOAD EXISTING CONFIG
    if RELAY_CONFIG_PATH.exists():
        cfg = json.loads(RELAY_CONFIG_PATH.read_text())
    else:
        cfg = {"enabled": True, "relays": []}

    # 🔥 REPLACE OR ADD RELAY
    updated = False
    for r in cfg["relays"]:
        if r["host"] == host:
            r.update(relay_entry)
            updated = True
            break

    if not updated:
        cfg["relays"].append(relay_entry)

    # 🔥 MARK PRIMARY (FIRST ONE)
    for i, r in enumerate(cfg["relays"]):
        r["is_primary"] = (i == 0)

    # 🔥 SAVE
    cfg["enabled"] = True
    RELAY_CONFIG_PATH.write_text(json.dumps(cfg, indent=2))

    # 🔥 IMPORTANT: INVALIDATE CACHE
    try:
        from app.execution.zerodha_executor import _invalidate_relay_cache
        _invalidate_relay_cache()
    except:
        pass

    return True, (
        f"Relay deployed successfully at {host}. "
        f"All order placement will now route through your static IP."
    )


# --------------------------------------------------
# AUTO RECOVERY
# --------------------------------------------------

# ── RELAY_RECOVERY_SAFE_20261115 BEGIN ──
# WHAT WAS WRONG (fleet assurance, 15 Nov 2026 — test_relay_recovery.py):
#   * The health check runs from THIS computer. Three failed checks (90 s)
#     restarted the relay service on the server — even when the server was
#     perfectly healthy and only this computer's network was broken (the
#     transparent-proxy / poor Wi-Fi days). A healthy relay was restarted
#     again and again, in market hours.
#   * A restart that needed more than 5 s to answer escalated straight to a
#     REBOOT (2-3 minutes without a relay).
#   * There was no cooldown at all (_RECOVERY_COOLDOWN_S was defined, never
#     used): every 90 s another restart or reboot.
# NOW
#   1. cooldown: at most one recovery attempt per host every
#      _RECOVERY_COOLDOWN_S, at most one reboot every _REBOOT_COOLDOWN_S;
#   2. look before touching: over SSH, ask the relay on the server itself
#      (localhost). Healthy there → the fault is the path from this computer
#      → NOTHING is restarted; the user is told to check this computer's
#      network (bell + Telegram, once per 30 minutes);
#   3. unhealthy there → restart the service and give it up to 20 s;
#   4. still unhealthy → reboot, cooldown permitting.
# Returns a short outcome word (tests and the audit log use it).
_RECOVERY_COOLDOWN_S = 300
_REBOOT_COOLDOWN_S = 1800
_NET_ALERT_EVERY_S = 1800
_RESTART_WAIT_TRIES = 4
_RESTART_WAIT_S = 5
_recovery_last = {}     # host -> time of the last recovery attempt
_reboot_last = {}       # host -> time a reboot was last issued
_net_alert_last = {}    # host -> time the "check your network" alert last went out


def _server_health_ok(client) -> bool:
    ok, out, _ = _run(client, "curl -s --max-time 4 http://localhost:8001/health", timeout=10)
    return bool(ok and "scalp-terminal" in (out or ""))


def _attempt_relay_recovery(host, ssh_username, ssh_private_key_text, instance_id=None):
    now = time.time()
    if now - _recovery_last.get(host, 0) < _RECOVERY_COOLDOWN_S:
        write_audit_log(f"[RELAY_RECOVERY] {host}: last attempt "
                        f"{int(now - _recovery_last.get(host, 0))}s ago — cooling down, nothing done")
        return "COOLDOWN"
    if not ssh_username or not ssh_private_key_text:
        write_audit_log("[RELAY_RECOVERY] No SSH credentials in config — cannot recover")
        return "NO_CREDENTIALS"
    if not _RECOVERY_LOCK.acquire(blocking=False):
        return "BUSY"
    client = None
    try:
        _recovery_last[host] = now
        write_audit_log(f"[RELAY_RECOVERY] {host}: checking the relay on the server itself...")
        try:
            import paramiko
            pkey = _load_private_key(ssh_private_key_text)
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(hostname=host, username=ssh_username, pkey=pkey, timeout=20,
                           banner_timeout=20, auth_timeout=10, look_for_keys=False,
                           allow_agent=False)
        except Exception as e:
            write_audit_log(f"[RELAY_RECOVERY] {host}: SSH connection failed: {e} — "
                            f"server down or this computer offline; nothing done")
            return "SSH_FAILED"

        # 2. look before touching
        if _server_health_ok(client):
            write_audit_log(f"[RELAY_RECOVERY] {host}: relay is HEALTHY on the server — the "
                            f"fault is the network path from this computer. NOT restarted.")
            if now - _net_alert_last.get(host, 0) >= _NET_ALERT_EVERY_S:
                _net_alert_last[host] = now
                msg = (f"Order relay {host} is healthy on the server but cannot be reached "
                       f"from this computer. Check this computer's network (Wi-Fi, VPN, "
                       f"antivirus web protection / proxy). The relay was NOT restarted.")
                try:
                    record_alert("RELAY_NETWORK", msg, severity="error")
                except Exception:
                    pass
                _send_relay_telegram("🟠 <b>Relay healthy, this computer cannot reach it</b>\n\n" + msg)
            return "HEALTHY_ON_SERVER"

        # 3. restart the service, and give it time
        write_audit_log(f"[RELAY_RECOVERY] {host}: relay unhealthy on the server — "
                        f"systemctl restart scalp-relay")
        ok, _, err = _run(client, "sudo systemctl restart scalp-relay", timeout=15)
        if ok:
            for _ in range(_RESTART_WAIT_TRIES):
                time.sleep(_RESTART_WAIT_S)
                if _server_health_ok(client):
                    write_audit_log(f"[RELAY_RECOVERY] {host}: service restart successful")
                    return "RESTARTED"
            write_audit_log(f"[RELAY_RECOVERY] {host}: still unhealthy "
                            f"{_RESTART_WAIT_TRIES * _RESTART_WAIT_S}s after the restart")
        else:
            write_audit_log(f"[RELAY_RECOVERY] {host}: systemctl restart failed: {err}")

        # 4. reboot — cooldown permitting
        if now - _reboot_last.get(host, 0) < _REBOOT_COOLDOWN_S:
            write_audit_log(f"[RELAY_RECOVERY] {host}: a reboot was issued "
                            f"{int(now - _reboot_last.get(host, 0))}s ago — NOT rebooting again")
            _send_relay_telegram(
                f"🚨 <b>Order relay still down</b>\n\nHost: <code>{host}</code>\n"
                f"A restart did not help and it was rebooted less than "
                f"{_REBOOT_COOLDOWN_S // 60} minutes ago. Check the server by hand.")
            return "REBOOT_COOLDOWN"
        _reboot_last[host] = now
        if instance_id:
            try:
                import subprocess
                subprocess.run(["oci", "compute", "instance", "action", "--instance-id",
                                instance_id, "--action", "RESET", "--force"], timeout=10)
                write_audit_log(f"[RELAY_RECOVERY] OCI reboot triggered for {host}")
                return "REBOOTED"
            except Exception as e:
                write_audit_log(f"[RELAY_RECOVERY] OCI reboot failed: {e}")
        try:
            _run(client, "sudo shutdown -r now", timeout=5)
            write_audit_log(f"[RELAY_RECOVERY] {host}: graceful reboot issued — back in ~2 min")
            return "REBOOTED"
        except Exception as e:
            write_audit_log(f"[RELAY_RECOVERY] Graceful reboot failed: {e}")
        try:
            _run(client, "echo b | sudo tee /proc/sysrq-trigger", timeout=5)
            write_audit_log(f"[RELAY_RECOVERY] {host}: force reboot issued")
            return "REBOOTED"
        except Exception as e:
            write_audit_log(f"[RELAY_RECOVERY] Force reboot failed: {e}")
        write_audit_log("[RELAY_RECOVERY] All recovery methods failed")
        return "FAILED"
    finally:
        try:
            if client is not None:
                client.close()
        except Exception:
            pass
        _RECOVERY_LOCK.release()
# ── RELAY_RECOVERY_SAFE_20261115 END ──


def _get_instance_ocid_from_config() -> str:
    if not RELAY_CONFIG_PATH.exists():
        raise ValueError("relay_config.json not found")
    cfg = json.loads(RELAY_CONFIG_PATH.read_text())
    instance_id = cfg.get("instance_id")
    if not instance_id:
        raise ValueError("instance_id missing in relay_config.json")
    return instance_id


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def _run(client, cmd: str, timeout: int = 30):
    import time as _time
    try:
        transport = client.get_transport()
        channel = transport.open_session()
        channel.set_combine_stderr(False)
        channel.settimeout(5.0)
        channel.exec_command(cmd)

        deadline = _time.time() + timeout
        stdout_buf = b""
        stderr_buf = b""

        while True:
            while channel.recv_ready():
                chunk = channel.recv(4096)
                if chunk:
                    stdout_buf += chunk
            while channel.recv_stderr_ready():
                chunk = channel.recv_stderr(4096)
                if chunk:
                    stderr_buf += chunk
            if channel.exit_status_ready():
                break
            if _time.time() > deadline:
                channel.close()
                return False, "", f"Command timed out after {timeout}s: {cmd[:80]}"
            _time.sleep(0.5)

        while channel.recv_ready():
            stdout_buf += channel.recv(4096)
        while channel.recv_stderr_ready():
            stderr_buf += channel.recv_stderr(4096)

        exit_code = channel.recv_exit_status()
        out = stdout_buf.decode("utf-8", errors="replace").strip()
        err = stderr_buf.decode("utf-8", errors="replace").strip()
        return exit_code == 0, out, err

    except Exception as e:
        return False, "", str(e)


def _load_private_key(key_text: str):
    import paramiko
    key_text = key_text.strip()

    if hasattr(paramiko.pkey.PKey, "from_private_key"):
        try:
            return paramiko.pkey.PKey.from_private_key(io.StringIO(key_text))
        except Exception:
            pass

    key_classes = [paramiko.RSAKey, paramiko.ECDSAKey, paramiko.Ed25519Key]
    dss = getattr(paramiko, "DSSKey", None)
    if dss:
        key_classes.append(dss)

    last_err = None
    for key_class in key_classes:
        try:
            return key_class.from_private_key(io.StringIO(key_text))
        except Exception as e:
            last_err = e
    raise ValueError(
        "Could not parse SSH key. Paste the full key including "
        "-----BEGIN ... PRIVATE KEY----- and -----END ... PRIVATE KEY----- lines. "
        f"Last error: {last_err}"
    )