# backend/app/monitor/test_fleet_view.py — ── FLEET_IN_APP_20261216 ── (TD-260) TC-FLEETAPP-0001…0008
# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) TC-FLEETAPP-0026: the Day summary and Health
# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) TC-FLEETAPP-0015…0017: Machine / Alerts / Trades / Timeline, Acknowledge
# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) TC-FLEETAPP-0033…0034: Support (the menu, a machine's page; requests
# and Save, each change with a fresh code passed on once and never kept)
# ── FLEET_SOUNDS_20261217 ── (TD-265) TC-FLEETAPP-0041: the sounds feed, without this machine's own events
# The Fleet page's backend half: sign-in through the portal, the kept token, the data, sign-out, the admin gate.
# A fake portal on a free local port stands in for the droplet (SCALP_MONITOR_URL); nothing leaves the machine.
#   cd backend && SCALP_TEST_MODE=1 python3 app/monitor/test_fleet_view.py
# Runs against a throw-away HOME (nothing here touches the real ~/.scalp-app).
import asyncio
import atexit
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))          # .../backend
os.environ.setdefault("SCALP_TEST_MODE", "1")
TMP = Path(tempfile.mkdtemp(prefix="fleet_view_"))
atexit.register(shutil.rmtree, TMP, True)
os.environ["HOME"] = str(TMP)
os.environ["USERPROFILE"] = str(TMP)
(TMP / ".scalp-app" / "state").mkdir(parents=True, exist_ok=True)

SEEN = []                                          # (method, path, auth header, body) the fake portal got
PORTAL = {"token": "tok-" + "x" * 40, "valid": True, "down": False, "fleet_calls": 0}


class FakePortal(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        SEEN.append(("POST", self.path, self.headers.get("authorization"), body, self.headers.get("host")))
        if self.path == "/api/v1/app/login":
            if body.get("code") == "123456" and body.get("password") == "pw-secret-99":
                PORTAL["valid"] = True
                return self._send(200, {"ok": True, "token": PORTAL["token"], "username": body["username"], "role": "admin"})
            return self._send(401, {"ok": False, "error": "Sign-in failed. Check all three fields; after 5 failures "
                                                          "the account waits 15 minutes."})
        if self.path == "/api/v1/app/logout":
            PORTAL["valid"] = False
            return self._send(200, {"ok": True})
        if self.path.startswith("/api/v1/app/support/"):   # ── FLEET_APP_SUPPORT_20261216 ──
            if not (PORTAL["valid"] and self.headers.get("authorization") == f"Bearer {PORTAL['token']}"):
                return self._send(401, {"ok": False, "error": "not signed in"})
            if self.path.startswith("/api/v1/app/support/KEY-OLD/"):
                return self._send(404, {"detail": "Not Found"})           # a portal without the route
            change = self.path.endswith("/save") or body.get("kind") in ("set", "restart", "update", "rollback")
            if change and body.get("code") != "654321":
                return self._send(403, {"ok": False, "code_failed": True, "error": "That code did not work: type the code "
                                        "your authenticator app shows now."})
            if body.get("path") == "trade_execution_mode" and body.get("value") == "LIVE" and not body.get("confirm"):
                return self._send(400, {"ok": False, "error": "switching a strategy to LIVE needs the confirmation box ticked"})
            return self._send(200, {"ok": True, "id": "r1", "summary": str(body.get("kind") or "save"), "got": body})
        if self.path.startswith("/api/v1/app/alerts/") and self.path.endswith("/ack"):   # ── FLEET_APP_VIEWS_20261216 ──
            if not (PORTAL["valid"] and self.headers.get("authorization") == f"Bearer {PORTAL['token']}"):
                return self._send(401, {"ok": False, "error": "not signed in"})
            if self.path == "/api/v1/app/alerts/999/ack":
                return self._send(404, {"ok": False, "error": "No such alert."})
            return self._send(200, {"ok": True, "badge": 0})
        return self._send(404, {})

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("authorization"), None, self.headers.get("host")))
        # ── FLEET_APP_VIEWS_20261216 ── the reading pages: echo what arrived
        from urllib.parse import parse_qs, urlsplit
        u = urlsplit(self.path)
        if u.path.startswith(("/api/v1/app/machine/", "/api/v1/app/alerts", "/api/v1/app/trades", "/api/v1/app/timeline",
                              "/api/v1/app/day", "/api/v1/app/health",   # ── FLEET_APP_DAY_20261216 ── day, health
                              "/api/v1/app/support")):                    # ── FLEET_APP_SUPPORT_20261216 ──
            if not (PORTAL["valid"] and self.headers.get("authorization") == f"Bearer {PORTAL['token']}"):
                return self._send(401, {"ok": False, "error": "not signed in"})
            if u.path.endswith("/KEY-NOPE"):
                return self._send(404, {"ok": False, "error": "No such machine in the fleet."})
            if u.path == "/api/v1/app/timeline" and PORTAL.get("old"):
                return self._send(404, {"detail": "Not Found"})   # a portal without the new routes
            return self._send(200, {"ok": True, "path": u.path, "query": parse_qs(u.query)})
        if u.path == "/api/v1/app/sounds":   # ── FLEET_SOUNDS_20261217 ── this machine (KEY-OWN) and two others
            if not (PORTAL["valid"] and self.headers.get("authorization") == f"Bearer {PORTAL['token']}"):
                return self._send(401, {"ok": False, "error": "not signed in"})
            if PORTAL.get("old"):
                return self._send(404, {"detail": "Not Found"})
            return self._send(200, {"ok": True, "after": 41, "t": 1797400000.5, "query": parse_qs(u.query), "sounds": [
                {"id": "e39", "sound": "win", "key": "KEY-RAVI", "machine": "Ravi", "text": "Icefield exit … P&L +5,210"},
                {"id": "e40", "sound": "loss", "key": "KEY-OWN", "machine": "Anbu main", "text": "Timberwolf exit"},
                {"id": "o7", "sound": "critical", "key": "key-own", "machine": "Anbu main", "text": "Offline"},
                {"id": "e41", "sound": "entry", "key": "KEY-DHIV", "machine": "Dhivakar VPS", "text": "Velvet 2-leg entry"}]})
        if self.path == "/api/v1/app/fleet":
            PORTAL["fleet_calls"] += 1
            if PORTAL["valid"] and self.headers.get("authorization") == f"Bearer {PORTAL['token']}":
                return self._send(200, {"ok": True, "totals": {"mtm": 1100}, "machines": [{"label": "Ravi"}]})
            return self._send(401, {"ok": False, "error": "not signed in"})
        return self._send(404, {})


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakePortal)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["SCALP_MONITOR_URL"] = f"http://127.0.0.1:{srv.server_address[1]}"
os.environ["SCALP_MONITOR_SNI"] = "monitor.test"

from app.license import license_state          # noqa: E402
from app.monitor import fleet_view             # noqa: E402
from app.api import fleet_view_routes as R     # noqa: E402

AUDIT = []
fleet_view._audit = AUDIT.append
license_state.LICENSE_STATUS = license_state.LicenseStatus.VALID
license_state.ENTITLEMENTS.clear()
license_state.ENTITLEMENTS.update({"ui_level": "admin", "strategies": ["*"]})
SESS = TMP / ".scalp-app" / "state" / "fleet_view_session.json"

FAILS = []


def check(tc, cond, msg, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}" + ("" if cond else f"  [{str(detail)[:300]}]"))
    if not cond:
        FAILS.append(tc)


class Req:
    """Just enough of a starlette Request for the login route."""
    def __init__(self, body):
        self._b = body

    async def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


def body_of(resp):
    return json.loads(resp.body) if hasattr(resp, "body") else resp


# ── TC-FLEETAPP-0001 ── sign-in: the three fields go to the portal once; only the token is kept, owner-only
st0 = fleet_view.status()
short = fleet_view.login("anbu", "pw-secret-99", "12 34")
r = fleet_view.login("anbu", "pw-secret-99", "123 456")
raw = SESS.read_text() if SESS.exists() else ""
mode = stat.S_IMODE(SESS.stat().st_mode) if SESS.exists() else None
login_posts = [x for x in SEEN if x[1] == "/api/v1/app/login"]
check("TC-FLEETAPP-0001", st0["signed_in"] is False and short["ok"] is False and len(login_posts) == 1
      and r["ok"] is True and r["signed_in"] is True and r["username"] == "anbu"
      and login_posts[0][3] == {"username": "anbu", "password": "pw-secret-99", "code": "123456"}
      and login_posts[0][4] == "monitor.test" and json.loads(raw)["token"] == PORTAL["token"]
      and "pw-secret-99" not in raw and "123456" not in raw and (os.name == "nt" or mode == 0o600)
      and not any("pw-secret-99" in a or PORTAL["token"] in a for a in AUDIT),
      "sign-in sends username + password + the 6-digit code (spaces dropped) to the portal once, with the sslip name as "
      "Host; a short code never leaves the app; only the session token is kept (0600), never the password or the code, "
      "and neither the password nor the token reaches the audit log",
      (short, r, login_posts, raw, oct(mode or 0), AUDIT))

# ── TC-FLEETAPP-0002 ── a wrong code: the portal's message, nothing kept
SESS.unlink()
SEEN.clear()
bad = fleet_view.login("anbu", "pw-secret-99", "654321")
check("TC-FLEETAPP-0002", bad["ok"] is False and "after 5 failures" in bad["error"] and not SESS.exists()
      and fleet_view.status()["signed_in"] is False,
      "a refused sign-in shows the portal's own message and keeps nothing", bad)

# ── TC-FLEETAPP-0003 ── the data: Bearer token to the portal; one answer serves callers within FRESH_S
fleet_view.login("anbu", "pw-secret-99", "123456")
SEEN.clear()
PORTAL["fleet_calls"] = 0
a = fleet_view.fleet(now=1000.0)
b = fleet_view.fleet(now=1002.0)
c = fleet_view.fleet(now=1000.0 + fleet_view.FRESH_S + 1)
gets = [x for x in SEEN if x[1] == "/api/v1/app/fleet"]
check("TC-FLEETAPP-0003", a["ok"] is True and a["data"]["totals"]["mtm"] == 1100 and a["portal"] == fleet_view.PORTAL_WEB
      and fleet_view.PORTAL_WEB == "https://139-59-8-202.sslip.io" and b is a and PORTAL["fleet_calls"] == 2
      and c["ok"] is True and all(x[2] == f"Bearer {PORTAL['token']}" for x in gets),
      "the dashboard is read with the kept token as a Bearer header; a second caller within 4 s gets the same answer "
      "(the portal is asked once), later ones ask again; the answer names the website for 'Open in browser'",
      (a, PORTAL["fleet_calls"], gets))

# ── TC-FLEETAPP-0004 ── the portal ended the session (idle, 7 days, reset): token forgotten, the page asks again
PORTAL["valid"] = False
ended = fleet_view.fleet(now=5000.0)
check("TC-FLEETAPP-0004", ended["ok"] is False and ended["signed_in"] is False and ended.get("ended") is True
      and "Sign in again" in ended["error"] and not SESS.exists() and fleet_view.fleet(now=5001.0)["signed_in"] is False,
      "a 401 from the portal forgets the token and the page shows the sign-in form with a reason", ended)

# ── TC-FLEETAPP-0005 ── the portal cannot be reached: still signed in, a plain message, the token kept
fleet_view.login("anbu", "pw-secret-99", "123456")
keep_url = os.environ["SCALP_MONITOR_URL"]
os.environ["SCALP_MONITOR_URL"] = "http://127.0.0.1:9"      # nothing listens on the discard port
down = fleet_view.fleet(now=9000.0)
down_login = fleet_view.login("anbu", "pw-secret-99", "123456")
os.environ["SCALP_MONITOR_URL"] = keep_url
check("TC-FLEETAPP-0005", down["ok"] is False and down["signed_in"] is True and down["error"] == fleet_view.UNREACHABLE
      and SESS.exists() and down_login["ok"] is False and down_login["error"] == fleet_view.UNREACHABLE,
      "when the droplet cannot be reached the page stays signed in and says so; a sign-in says the same", (down, down_login))

# ── TC-FLEETAPP-0006 ── sign-out ends the portal session and forgets the token
SEEN.clear()
out = fleet_view.logout()
posts = [x for x in SEEN if x[1] == "/api/v1/app/logout"]
check("TC-FLEETAPP-0006", out["ok"] is True and out["signed_in"] is False and not SESS.exists()
      and len(posts) == 1 and posts[0][2] == f"Bearer {PORTAL['token']}",
      "sign-out tells the portal (the token then stops working) and deletes the kept token", (out, posts))

# ── TC-FLEETAPP-0007 ── a standard licence gets 403 from every route; api_server mounts them behind the admin gate
license_state.ENTITLEMENTS["ui_level"] = "standard"
fleet_view.login("anbu", "pw-secret-99", "123456")            # a token left from an admin session must not leak
codes = [R.fleet_view_status().status_code, R.fleet_view_data().status_code, R.fleet_view_logout().status_code,
         asyncio.run(R.fleet_view_login(Req({"username": "a", "password": "b", "code": "123456"}))).status_code]
license_state.LICENSE_STATUS = license_state.LicenseStatus.EXPIRED
license_state.ENTITLEMENTS["ui_level"] = "admin"
expired = R.fleet_view_data()
license_state.LICENSE_STATUS = license_state.LicenseStatus.VALID
api_src = (HERE.parents[1] / "api_server.py").read_text(encoding="utf-8")
check("TC-FLEETAPP-0007", codes == [403, 403, 403, 403] and getattr(expired, "status_code", 200) == 403
      and "app.include_router(fleet_view_router, dependencies=[Depends(_require_admin_ui)])" in api_src,
      "standard licence → 403 on status, data, logout and login (even with a token on disk); an expired admin licence "
      "too; api_server mounts /api/fleet-view/* behind _require_admin_ui", (codes, expired))

# ── TC-FLEETAPP-0008 ── the routes as the page calls them (admin): sign-in, data, bad body, refusal codes
SEEN.clear()
ok_login = asyncio.run(R.fleet_view_login(Req({"username": "anbu", "password": "pw-secret-99", "code": "123456"})))
data = R.fleet_view_data()
bad_body = asyncio.run(R.fleet_view_login(Req(ValueError("not json"))))
refused = asyncio.run(R.fleet_view_login(Req({"username": "anbu", "password": "nope", "code": "123456"})))
os.environ["SCALP_MONITOR_URL"] = "http://127.0.0.1:9"
unreach = asyncio.run(R.fleet_view_login(Req({"username": "anbu", "password": "pw-secret-99", "code": "123456"})))
os.environ["SCALP_MONITOR_URL"] = keep_url
check("TC-FLEETAPP-0008", body_of(ok_login)["ok"] is True and data["ok"] is True and data["signed_in"] is True
      and bad_body.status_code == 400 and refused.status_code == 401 and body_of(refused)["ok"] is False
      and unreach.status_code == 502 and R.fleet_view_status()["signed_in"] is True,
      "the routes: sign-in → signed in, data → the dashboard; not JSON → 400; refused → 401; droplet down → 502",
      (ok_login, data, bad_body.status_code, refused.status_code, unreach.status_code))

# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) ─────────────────────────────────────────────────────────────────────
class QReq(Req):
    """Just enough of a starlette Request for the view route: repeated query keys."""
    def __init__(self, items, body=None):
        super().__init__(body)
        self.query_params = type("Q", (), {"multi_items": lambda _self: list(items)})()


license_state.ENTITLEMENTS["ui_level"] = "admin"
fleet_view.login("anbu", "pw-secret-99", "123456")
SEEN.clear()
mach = fleet_view.view("machine", {"key": "KEY/1 ?x"})
al = fleet_view.view("alerts", {"device": "KEY-A", "days": "7", "unacked": "1", "strategy": "Velvet", "evil": "1"})
trd = R.fleet_view_page("trades", QReq([("device", "KEY-A"), ("device", "KEY-B"), ("strategy", "IC_V2"), ("from", "2026-12-01"),
                                         ("to", "2026-12-16"), ("token", "x")]))
tl = R.fleet_view_page("timeline", QReq([("day", "2026-12-16"), ("device", "KEY-A")]))
gets = [x for x in SEEN if x[0] == "GET"]
check("TC-FLEETAPP-0015", mach["ok"] is True and mach["data"]["path"] == "/api/v1/app/machine/KEY%2F1%20%3Fx"
      and al["ok"] is True and al["data"]["query"] == {"device": ["KEY-A"], "days": ["7"], "unacked": ["1"], "strategy": ["Velvet"]}
      and trd["data"]["query"] == {"device": ["KEY-A", "KEY-B"], "strategy": ["IC_V2"], "from": ["2026-12-01"], "to": ["2026-12-16"]}
      and tl["data"]["path"] == "/api/v1/app/timeline" and tl["data"]["query"] == {"day": ["2026-12-16"], "device": ["KEY-A"]}
      and len(gets) == 4 and all(x[2] == f"Bearer {PORTAL['token']}" and x[4] == "monitor.test" for x in gets)
      and all(r["signed_in"] is True and r["portal"] == fleet_view.PORTAL_WEB for r in (mach, al, trd, tl)),
      "Machine, Alerts, Trades and Timeline are read from the portal with the kept token as a Bearer header; only the "
      "website's own filters go along (a repeated machine for Trades; anything else is dropped) and a machine key is "
      "escaped into the path",
      (mach, al, trd, tl, gets))

nf = fleet_view.view("machine", {"key": "KEY-NOPE"})
no_key = fleet_view.view("machine", {})
unknown = fleet_view.view("users", {})      # ── FLEET_APP_SUPPORT_20261216 ── was "support", which part 3 adds; users stay on the website
PORTAL["old"] = True
old = fleet_view.view("timeline", {})
PORTAL["old"] = False
os.environ["SCALP_MONITOR_URL"] = "http://127.0.0.1:9"
down = fleet_view.view("alerts", {})
os.environ["SCALP_MONITOR_URL"] = keep_url
PORTAL["valid"] = False
ended = fleet_view.view("trades", {})
signed_out = fleet_view.view("alerts", {})
check("TC-FLEETAPP-0016", nf["ok"] is False and nf["not_found"] is True and nf["error"] == "No such machine in the fleet."
      and no_key["ok"] is False and unknown["ok"] is False and unknown["error"] == "unknown page"
      and old["ok"] is False and "needs its update" in old["error"]
      and down["ok"] is False and down["signed_in"] is True and down["error"] == fleet_view.UNREACHABLE
      and ended["signed_in"] is False and ended.get("ended") is True and not SESS.exists()
      and signed_out["signed_in"] is False,
      "a machine not in the fleet says so; a page the portal does not have yet says it needs its update; the droplet "
      "down → still signed in with the usual message; a session the portal ended → the token is forgotten and the page "
      "asks to sign in again; only the website's reading pages and Support exist (no Users here)",
      (nf, no_key, unknown, old, down, ended))

fleet_view.login("anbu", "pw-secret-99", "123456")
SEEN.clear()
AUDIT.clear()
a1 = asyncio.run(R.fleet_view_ack(Req({"id": 42, "note": "added funds " + "y" * 400})))
a404 = fleet_view.ack(999, "")
abad = fleet_view.ack("x", "")
r400 = asyncio.run(R.fleet_view_ack(Req({"note": "no id"})))
posts = [x for x in SEEN if x[0] == "POST"]
license_state.ENTITLEMENTS["ui_level"] = "standard"
std = [R.fleet_view_page("alerts", QReq([])).status_code, asyncio.run(R.fleet_view_ack(Req({"id": 42}))).status_code]
license_state.ENTITLEMENTS["ui_level"] = "admin"
check("TC-FLEETAPP-0017", a1["ok"] is True and a1["data"]["badge"] == 0 and a404["ok"] is False and a404["error"] == "No such alert."
      and abad["ok"] is False and r400.status_code == 400 and len(posts) == 2
      and posts[0][1] == "/api/v1/app/alerts/42/ack" and posts[0][2] == f"Bearer {PORTAL['token']}"
      and posts[0][3] == {"note": "added funds " + "y" * 288} and std == [403, 403]
      and any("acknowledged alert #42" in x for x in AUDIT),
      "Acknowledge sends the alert id and the note (300 characters at most) to the portal under the signed-in account and "
      "notes it in the app's audit log; an unknown alert says so; a bad id never leaves the app; a standard licence gets 403",
      (a1, a404, abad, r400.status_code, posts, std, AUDIT))

# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary and Health
SEEN.clear()
waits = []
_real_call = fleet_view._call


def _spy(*a, **k):
    waits.append((a[1], k.get("timeout")))
    return _real_call(*a, **k)


fleet_view._call = _spy
dsum = R.fleet_view_page("day", QReq([("from", "2026-12-01"), ("to", "2026-12-16"), ("device", "KEY-A"), ("device", "KEY-B"),
                                      ("view", "kpis"), ("csv", "1"), ("junk", "x")]))
done = R.fleet_view_page("day", QReq([("day", "2026-12-15")]))
dhealth = R.fleet_view_page("health", QReq([("days", "3")]))
fleet_view._call = _real_call
license_state.ENTITLEMENTS["ui_level"] = "standard"
std2 = [R.fleet_view_page("day", QReq([])).status_code, R.fleet_view_page("health", QReq([])).status_code]
license_state.ENTITLEMENTS["ui_level"] = "admin"
check("TC-FLEETAPP-0026", dsum["ok"] is True and dsum["data"]["path"] == "/api/v1/app/day"
      and dsum["data"]["query"] == {"from": ["2026-12-01"], "to": ["2026-12-16"], "device": ["KEY-A", "KEY-B"], "view": ["kpis"]}
      and done["data"]["query"] == {"day": ["2026-12-15"]} and dhealth["data"] == {"ok": True, "path": "/api/v1/app/health", "query": {}}
      and waits == [("/api/v1/app/day", fleet_view.CSV_TIMEOUT_S), ("/api/v1/app/day", fleet_view.TIMEOUT_S),
                    ("/api/v1/app/health", fleet_view.TIMEOUT_S)] and std2 == [403, 403],
      "the Day summary is read with the website's own filters (day, or from / to, the ticked machines, the analytics tab; "
      "anything else dropped) and Health with none; an analytics tab may take up to a minute (a year of trade legs), "
      "the rest the usual 10 s; a standard licence gets 403",
      (dsum, done, dhealth, waits, std2))

# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support
SEEN.clear()
sp_home = R.fleet_view_page("support", QReq([("tab", "logs"), ("junk", "x")]))
sp_page = R.fleet_view_page("support", QReq([("key", "KEY-RAVI"), ("tab", "settings"), ("s", "VET_V1"), ("opened", "1"),
                                             ("code", "654321"), ("junk", "x")]))
sp_404 = R.fleet_view_page("support", QReq([("key", "KEY-NOPE")]))
license_state.ENTITLEMENTS["ui_level"] = "standard"
std3 = R.fleet_view_page("support", QReq([])).status_code
license_state.ENTITLEMENTS["ui_level"] = "admin"
check("TC-FLEETAPP-0033", sp_home["ok"] is True and sp_home["data"]["path"] == "/api/v1/app/support" and sp_home["data"]["query"] == {}
      and sp_page["data"]["path"] == "/api/v1/app/support/KEY-RAVI"
      and sp_page["data"]["query"] == {"tab": ["settings"], "s": ["VET_V1"], "opened": ["1"]}
      and sp_404["ok"] is False and sp_404.get("not_found") is True and sp_404["error"] == "No such machine in the fleet."
      and std3 == 403,
      "Support is read with the website's own fields: the menu with none; a machine's page with its tab, the strategy "
      "picked and whether it was just opened (anything else, a code included, is dropped); an unknown machine says so; a "
      "standard licence gets 403",
      (sp_home, sp_page, sp_404, std3))

SEEN.clear()
AUDIT.clear()
k_read = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-RAVI", "kind": "logs", "day": "yesterday", "show": "errors",
                                                      "list": False, "junk": "x", "by": "someone else"})))
k_wrong = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-RAVI", "kind": "restart", "confirm": "1", "code": "111 111"})))
k_ok = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-RAVI", "kind": "restart", "confirm": "1", "code": "654 321"})))
k_live = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-RAVI", "kind": "set", "strategy": "VET_V1",
                                                      "path": "trade_execution_mode", "value": "LIVE", "code": "654321"})))
k_save = asyncio.run(R.fleet_view_support("save", Req({"key": "KEY-RAVI", "strategy": "VET_V1", "confirm": True, "code": "654321",
                                                      "fields": {"quantity.lots": ["3", "int"], "bad": "x", "exits.sl": [None, "int"]}})))
k_old = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-OLD", "kind": "health"})))
k_400 = [asyncio.run(R.fleet_view_support("ask", Req({"kind": "health"}))).status_code,
         asyncio.run(R.fleet_view_support("kill", Req({"key": "KEY-RAVI"}))).status_code]
license_state.ENTITLEMENTS["ui_level"] = "standard"
k_std = asyncio.run(R.fleet_view_support("ask", Req({"key": "KEY-RAVI", "kind": "health"}))).status_code
license_state.ENTITLEMENTS["ui_level"] = "admin"
posts = [x for x in SEEN if x[0] == "POST"]
kept = SESS.read_text() if SESS.exists() else ""
check("TC-FLEETAPP-0034", k_read["ok"] is True and posts[0][1] == "/api/v1/app/support/KEY-RAVI/ask"
      and posts[0][2] == f"Bearer {PORTAL['token']}" and posts[0][3] == {"kind": "logs", "day": "yesterday", "show": "errors"}
      and k_wrong["ok"] is False and k_wrong["code_failed"] is True and k_wrong["error"].startswith("That code did not work")
      and k_wrong["signed_in"] is True and fleet_view.status()["signed_in"] is True
      and posts[1][3] == {"kind": "restart", "confirm": "1", "code": "111111"}
      and k_ok["ok"] is True and posts[2][3]["code"] == "654321"
      and k_live["ok"] is False and k_live["code_failed"] is False and "confirmation box" in k_live["error"]
      and k_save["ok"] is True and posts[4][1] == "/api/v1/app/support/KEY-RAVI/save"
      and posts[4][3] == {"strategy": "VET_V1", "fields": {"quantity.lots": ["3", "int"]}, "confirm": "1", "code": "654321"}
      and k_old["ok"] is False and k_old["error"] == fleet_view.NOT_YET and k_400 == [400, 400] and k_std == 403
      and "654321" not in kept and "111111" not in kept and not any("654321" in a or "111111" in a for a in AUDIT)
      and any("support restart on KEY-RAVI: sent" in a for a in AUDIT) and any("refused (403)" in a for a in AUDIT),
      "a Support request goes to the portal with only the website's form fields (anything else dropped) and, for a "
      "change, the 6-digit code typed for it; a wrong code comes back as the portal's words with the app still signed "
      "in; a refused value says why; Save sends the strategy, its typed fields and the tick; a portal without the "
      "route says it needs its update; no machine or an unknown action → 400; a standard licence gets 403; the code is "
      "never kept or written to the app's log",
      (k_read, k_wrong, k_live, posts, k_old, k_400, k_std, AUDIT))

# ── FLEET_SOUNDS_20261217 ── (TD-265) ─────────────────────────────────────────────────────────────────────────────
from app.license import license_client          # noqa: E402
PORTAL.update(valid=True, old=False)
fleet_view._write({"token": PORTAL["token"], "username": "anbu", "role": "admin"})
license_client.KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
license_client.KEY_FILE.write_text("  key-own \n")
n0 = len(SEEN)
r_first = fleet_view.view("sounds", {})
r_next = fleet_view.view("sounds", {"after": "39", "t": "1797399990.25", "code": "123456", "device": "KEY-RAVI"})
gets = [x for x in SEEN[n0:] if x[0] == "GET"]
r_route = body_of(R.fleet_view_page("sounds", type("Q", (), {"query_params": type("P", (), {
    "multi_items": lambda self: [("after", "39"), ("t", "1797399990.25")]})()})()))
license_client.KEY_FILE.unlink()
r_nokey = fleet_view.view("sounds", {"after": "39", "t": "1"})
PORTAL["old"] = True
r_old = fleet_view.view("sounds", {"after": "39", "t": "1"})
PORTAL["old"] = False
license_state.ENTITLEMENTS["ui_level"] = "standard"
r_std = R.fleet_view_page("sounds", type("Q", (), {"query_params": type("P", (), {"multi_items": lambda self: []})()})())
license_state.ENTITLEMENTS["ui_level"] = "admin"
ids = lambda r: [x["id"] for x in r["data"]["sounds"]]
check("TC-FLEETAPP-0041", r_first["ok"] is True and gets[0][1] == "/api/v1/app/sounds" and gets[0][2] == f"Bearer {PORTAL['token']}"
      and r_next["data"]["query"] == {"after": ["39"], "t": ["1797399990.25"]} and ids(r_next) == ["e39", "e41"]
      and r_next["data"]["after"] == 41 and r_route["ok"] is True and ids(r_route) == ["e39", "e41"]
      and ids(r_nokey) == ["e39", "e40", "o7", "e41"]
      and r_old["ok"] is False and r_old.get("not_found") is True and r_old["error"] == fleet_view.NOT_YET
      and getattr(r_std, "status_code", 0) == 403,
      "the Fleet page's sounds ask the portal's /api/v1/app/sounds with the kept token and only the cursor (after, t; "
      "anything else dropped); this machine's own events (its licence key, any case) are taken out, since the app "
      "already beeps for its own trades; with no licence key nothing is taken out; a portal without the feed says it "
      "needs its update; a standard licence gets 403",
      (gets[:2], r_next, r_nokey, r_old, getattr(r_std, "status_code", r_std)))

srv.shutdown()
print(f"\n{'FAIL' if FAILS else 'OK'}: {15 - len(FAILS)}/15 checks")
sys.exit(1 if FAILS else 0)
