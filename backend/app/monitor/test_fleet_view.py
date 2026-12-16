# backend/app/monitor/test_fleet_view.py — ── FLEET_IN_APP_20261216 ── (TD-260) TC-FLEETAPP-0001…0008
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
        return self._send(404, {})

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("authorization"), None, self.headers.get("host")))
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

srv.shutdown()
print(f"\n{'FAIL' if FAILS else 'OK'}: {8 - len(FAILS)}/8 checks")
sys.exit(1 if FAILS else 0)
