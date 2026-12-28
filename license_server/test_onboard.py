# license_server/test_onboard.py
# ── VPS_ONBOARD_20261215 ── (TD-231) TC-LICONB-0001…0014
# ── ONBOARD_NAMES_20261215 ── server names never clash, support contact typed once: TC-LICONB-0018…0021
# ── LICENSE_EDIT_USER_20261226 ── (DEF-324, DEF-325) name and share email corrected later: TC-LICONB-0022…0025
# "+ New user" on the License Admin page: the licence plus, optionally, a VPS the droplet sets up step by step
# (onboard.py). Everything outside this process is faked: the Tailscale API and the Fleet Monitor are local
# http.servers that record what they receive, ssh is a small script that answers like the installer and the
# checks would, and the internet probes are replaced. Nothing reaches a real server, tailnet or machine.
#   python3 license_server/test_onboard.py      (from the repo root)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_onb_"))
(TMP / "secrets").mkdir()
(TMP / "secrets" / "admin_secret.txt").write_text("test-admin-secret")
(TMP / "mon_token.txt").write_text("T" * 43 + "\n")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402
from cryptography.hazmat.primitives import serialization                          # noqa: E402
(TMP / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:500]}]")


# ── fakes: Tailscale API, Fleet Monitor, ssh ─────────────────────────
TS_SEEN, MON_SEEN = [], []
TS_JOINED = []   # ONBOARD_NAMES: machines appear on the fake tailnet only once an auth key was made
MON_STATE = {"fail_path": None, "reported": True}
INV = [0]
TS_FAIL = {}   # LICENSE_EDIT_USER_20261226: method → status the invite calls answer with


def _reply(h, code, out):
    b = json.dumps(out).encode()
    h.send_response(code)
    h.send_header("content-type", "application/json")
    h.send_header("content-length", str(len(b)))
    h.end_headers()
    h.wfile.write(b)


class TS(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self, method):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        TS_SEEN.append({"method": method, "path": self.path, "auth": self.headers.get("authorization"), "body": body})
        p = self.path
        if method == "POST" and p == "/api/v2/tailnet/-/keys":
            TS_JOINED.append(1)
            return _reply(self, 200, {"id": "k1", "key": f"tskey-auth-ONE{len(TS_SEEN)}"})
        if method == "GET" and p == "/api/v2/tailnet/-/devices":
            return _reply(self, 200, {"devices": [{"id": "d-legacy", "nodeId": "n1", "hostname": "scalp-ravi",
                                                   "name": "scalp-ravi.tail1234.ts.net."}] if TS_JOINED else []})
        if method == "POST" and p == "/api/v2/device/n1/key":
            return _reply(self, 200, {})
        if TS_FAIL.get(method) and "device-invites" in p:   # LICENSE_EDIT_USER_20261226
            return _reply(self, TS_FAIL[method], {"message": "refused"})
        if method == "POST" and p == "/api/v2/device/n1/device-invites":
            INV[0] += 1
            k = INV[0]
            return _reply(self, 200, [{"id": f"inv{k}", "inviteUrl": f"https://login.tailscale.com/admin/invite/x{k}"}])
        if method == "DELETE" and p.startswith("/api/v2/device-invites/"):
            return _reply(self, 200, {})
        return _reply(self, 404, {"message": "not found"})

    def do_GET(self):
        self._go("GET")

    def do_POST(self):
        self._go("POST")

    def do_DELETE(self):
        self._go("DELETE")


class Mon(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self, method):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        MON_SEEN.append({"method": method, "path": self.path, "token": self.headers.get("x-internal-token"), "body": body})
        if self.path == "/internal/fleet":
            import db
            fleet = {lic["key"]: {"membership": "pending", "last_seen": 1, "support_on": 1}
                     for lic in db.list_licenses()} if MON_STATE["reported"] else {}
            return _reply(self, 200, {"ok": True, "fleet": fleet, "channel": "c"})
        if self.path.startswith("/internal/fleet/"):
            return _reply(self, 200, {"ok": True})
        m = re.match(r"^/internal/support/([A-Z0-9-]+)$", self.path)
        if m and method == "POST":
            rid = f"r{len(MON_SEEN)}"
            MON_STATE.setdefault("reqs", {})[rid] = body
            return _reply(self, 200, {"ok": True, "request": {"id": rid, "summary": json.dumps(body["args"])}})
        m = re.match(r"^/internal/support/([A-Z0-9-]+)/(r\d+)$", self.path)
        if m:
            b = MON_STATE["reqs"].get(m.group(2)) or {}
            bad = MON_STATE["fail_path"] and (b.get("args") or {}).get("path") == MON_STATE["fail_path"]
            res = {"ok": False, "error": "lots must be a whole number"} if bad else {"ok": True}
            return _reply(self, 200, {"ok": True, "request": {"id": m.group(2), "status": "done", "result": res}})
        return _reply(self, 404, {"ok": False, "error": "no route"})

    def do_GET(self):
        self._go("GET")

    def do_POST(self):
        self._go("POST")


ts_srv = HTTPServer(("127.0.0.1", 0), TS)
mon_srv = HTTPServer(("127.0.0.1", 0), Mon)
for s in (ts_srv, mon_srv):
    threading.Thread(target=s.serve_forever, daemon=True).start()

SSH = TMP / "fake_ssh.py"
SSH.write_text(r'''#!/usr/bin/env python3
import json, os, sys
T = os.environ["ONB_T"]
cmd = sys.argv[-1]
with open(os.path.join(T, "ssh.log"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
mode = open(os.path.join(T, "ssh_mode")).read().strip() if os.path.exists(os.path.join(T, "ssh_mode")) else "ok"
if "install-scalp-vps.sh" in cmd:
    if mode == "install_fail":
        print("== Packages")
        print("✗ could not read Min App Ver from the licence server", file=sys.stderr)
        sys.exit(1)
    print("   ✓ on the tailnet as scalp-ravi.tail1234.ts.net")
    print("   ✓ healthy and licensed on v12.0.72")
    sys.exit(0)
if "SCALP_OK" in cmd:
    if mode == "no_login":
        print("root@203.0.113.10: Permission denied (publickey).", file=sys.stderr)
        sys.exit(255)
    print("SCALP_OK\nx86_64\nubuntu 24.04\ntailscale:no\nscalp:none")
    sys.exit(0)
if "svc=" in cmd:
    print("svc=active\ntimer=active\nhealth={\"status\":\"ok\"}\nversion={\"current_version\":\"12.0.72\"}\nufw=1\n"
          "dns=scalp-ravi.tail1234.ts.net\nbackup=started")
    sys.exit(0)
sys.exit(3)
''')
SSH.chmod(0o755)
os.environ.update(LICSRV_SECRETS_DIR=str(TMP / "secrets"), LICSRV_DB=str(TMP / "licenses.db"),
                  LICSRV_DATA_DIR=str(TMP / "data"), LICSRV_MONITOR_URL=f"http://127.0.0.1:{mon_srv.server_address[1]}",
                  LICSRV_MONITOR_TOKEN=str(TMP / "mon_token.txt"),
                  LICSRV_TS_API=f"http://127.0.0.1:{ts_srv.server_address[1]}/api/v2", LICSRV_SSH_BIN=str(SSH),
                  LICSRV_INSTALLER_URL="https://example.invalid/install-scalp-vps.sh", ONB_T=str(TMP))
sys.path.insert(0, str(HERE))

import notify          # noqa: E402
notify.start_expiry_watcher = lambda fn: None
import liveness_watch  # noqa: E402
liveness_watch.start_watcher = lambda: None
import server          # noqa: E402
import db              # noqa: E402
import onboard         # noqa: E402
import vps_backups     # noqa: E402
from fastapi import HTTPException   # noqa: E402

A = "test-admin-secret"
PROBE = {"tcp_open": False, "http": 200}
onboard._tcp_open = lambda ip, port, timeout=4.0: PROBE["tcp_open"]
onboard._http_status = lambda url, timeout=8.0: PROBE["http"]
onboard._sleep = lambda s: None
vps_backups.read_meta = lambda slot: {"latest_at": time.time()}


def status_of(fn):
    try:
        return 200, fn()
    except HTTPException as e:
        return e.status_code, e.detail


def wait(key, limit=30.0):
    end = time.time() + limit
    while time.time() < end:
        with onboard._lock:
            if key not in onboard._threads:
                return onboard.job(key)
        time.sleep(0.05)
    return onboard.job(key)


def ssh_log():
    p = TMP / "ssh.log"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def lic_req(**kw):
    base = dict(label="Ravi - cousin", tier="STANDARD", strategies=["IC_V4", "VET_V1"], phone="", email="ravi@example.com")
    base.update(kw)
    return server.CreateRequest(**base)


VPS = {"ip": "203.0.113.10", "hostname": "scalp-ravi", "share_email": "ravi@example.com",
       "strategies": {"IC_V4": {"mode": "PAPER", "lots": 2}, "VET_V1": {"mode": "OFF", "lots": None}}}

# ── 0001 validation ───────────────────────────────────────────────
bad = {}
for name, v, strategies, cap in [
        ("ip", {**VPS, "ip": "203.0.113"}, ["IC_V4"], None),
        ("ip256", {**VPS, "ip": "203.0.113.300"}, ["IC_V4"], None),
        ("host", {**VPS, "hostname": "Scalp_Ravi"}, ["IC_V4"], None),
        ("email", {**VPS, "share_email": "ravi.example.com"}, ["IC_V4"], None),
        ("mode", {**VPS, "strategies": {"IC_V4": {"mode": "PAPER_LIVE"}}}, ["IC_V4"], None),
        ("lots", {**VPS, "strategies": {"IC_V4": {"mode": "PAPER", "lots": 1000}}}, ["IC_V4"], None),
        ("cap", {**VPS, "strategies": {"IC_V4": {"mode": "PAPER", "lots": 6}}}, ["IC_V4"], 5),
        ("live", {**VPS, "strategies": {"IC_V4": {"mode": "LIVE", "lots": 1}}}, ["IC_V4"], None)]:
    try:
        onboard.clean_vps(v, strategies, cap)
        bad[name] = "accepted"
    except ValueError as e:
        bad[name] = str(e)
ok_live = onboard.clean_vps({**VPS, "confirm_live": True, "strategies": {"IC_V4": {"mode": "LIVE", "lots": 1}}}, ["IC_V4"], None)
ok_all = onboard.clean_vps({**VPS, "strategies": {}}, ["*"], None)
check("TC-LICONB-0001 the VPS box is checked before anything runs: a bad IP, server name, share email, mode, lots out of "
      "range, lots above the licence's max lots, or LIVE without the confirmation box are refused with a sentence; "
      "LIVE with the box passes; ALL ★ means every strategy with a lots map; the name comes from the label's first word",
      all(v != "accepted" for v in bad.values()) and "max lots (5)" in bad["cap"] and "confirmation box" in bad["live"]
      and ok_live["strategies"]["IC_V4"] == {"mode": "LIVE", "lots": 1} and set(ok_all["strategies"]) == set(onboard.strategy_catalog.lots_paths())
      and onboard.hostname_for("Ravi - cousin") == "scalp-ravi" and onboard.hostname_for("  Priya K.") == "scalp-priya"
      and onboard.hostname_for("") == "", bad)

# ── 0002 lots list = the app's allow-list ──────────────────────────
src = (REPO / "backend" / "app" / "config" / "lots_whitelist.py").read_text()
ns = {}
exec(compile(src.split("PAPER_LOTS_KEY")[0], "lots_whitelist", "exec"), ns)
check("TC-LICONB-0002 the lots fields onboarding sets are exactly the app's lots allow-list (backend/app/config/"
      "lots_whitelist.py), so the app accepts every one of them",
      ns.get("LOTS_PATHS") == onboard.strategy_catalog.lots_paths(), (ns.get("LOTS_PATHS"), onboard.strategy_catalog.lots_paths()))

# ── 0003 admin-only, no Tailscale key, refused box creates no licence ──
n0 = len(db.list_licenses())
s_noauth = status_of(lambda: server.admin_onboard_start(server.OnboardStart(license=lic_req(), vps=VPS), None))
s_nots = status_of(lambda: server.admin_onboard_start(server.OnboardStart(license=lic_req(), vps=VPS), A))
s_bad = status_of(lambda: server.admin_onboard_start(server.OnboardStart(license=lic_req(), vps={**VPS, "ip": "x"}), A))
n1 = len(db.list_licenses())
check("TC-LICONB-0003 without the admin secret → 401; with a VPS but no Tailscale API key on the droplet → 400 naming the key; "
      "a refused VPS box → 400; none of these creates a licence",
      s_noauth[0] == 401 and s_nots[0] == 400 and "Tailscale API key" in str(s_nots[1]) and s_bad[0] == 400 and n1 == n0,
      (s_noauth, s_nots, s_bad, n0, n1))

# ── 0018 support contact typed for the first user ────────────────────
n0 = len(db.list_licenses())
s_noc = status_of(lambda: server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Zed"), vps=None), A))
check("TC-LICONB-0018 the first New user with no support contact typed (and none kept) is refused with a sentence and "
      "creates no licence",
      s_noc[0] == 400 and "support contact" in str(s_noc[1]) and len(db.list_licenses()) == n0, (s_noc,))

# ── 0004 the Tailscale key is write-only ───────────────────────────
s_badkey = status_of(lambda: server.admin_onboard_ts_key(server.OnboardText(value="not-a-key"), A))
s_key = status_of(lambda: server.admin_onboard_ts_key(server.OnboardText(value="tskey-api-TESTKEY1234567890"), A))
setup = server.admin_onboard_setup(A)
keyfile = TMP / "secrets" / "tailscale_api_key.txt"
check("TC-LICONB-0004 the Tailscale API key is saved from the page into the droplet's secrets folder (mode 600), a malformed "
      "one is refused, and no answer ever contains it; the setup answer shows the droplet's SSH public key",
      s_badkey[0] == 400 and s_key[0] == 200 and keyfile.read_text().strip() == "tskey-api-TESTKEY1234567890"
      and oct(keyfile.stat().st_mode & 0o777) == "0o600" and setup["tailscale_key_present"] is True
      and "TESTKEY" not in json.dumps(setup) and setup["ssh_public_key"].startswith("ssh-ed25519 "),
      (s_badkey, s_key, {k: v for k, v in setup.items() if k != "lots_paths"}))

server.admin_onboard_contact(server.OnboardText(value="Anbu · Telegram @anbu"), A)

# ── 0005 test connection ───────────────────────────────────────────
t_ok = server.admin_onboard_test(server.OnboardIp(ip="203.0.113.10"), A)
(TMP / "ssh_mode").write_text("no_login")
t_bad = server.admin_onboard_test(server.OnboardIp(ip="203.0.113.10"), A)
(TMP / "ssh_mode").write_text("ok")
first_ssh = ssh_log()[0]
check("TC-LICONB-0005 Test connection logs in once as root with the droplet's own key (batch mode, its own known-hosts file) "
      "and reports the server; a refused login says so and asks whether the key was added at purchase",
      t_ok.get("ok") and "ubuntu 24.04" in t_ok.get("note", "") and not t_bad.get("ok") and "Permission denied" in t_bad["error"]
      and "added at purchase" in t_bad["error"] and "root@203.0.113.10" in first_ssh and "BatchMode=yes" in first_ssh
      and str(TMP / "secrets" / "onboard_ssh_key") in first_ssh, (t_ok, t_bad, first_ssh))

# ── 0006 the full run ──────────────────────────────────────────────
(TMP / "ssh.log").unlink(missing_ok=True)
TS_SEEN.clear()
MON_SEEN.clear()
out = server.admin_onboard_start(server.OnboardStart(license=lic_req(), vps=VPS), A)
KEY = out["license"]["key"]
st = wait(KEY)
steps = {s: st["steps"][s]["status"] for s in onboard.STEPS}
install = [a for a in ssh_log() if "install-scalp-vps.sh" in a[-1]]
authkeys = [s for s in TS_SEEN if s["path"].endswith("/keys")]
check("TC-LICONB-0006 Create and set up: the licence is made, then every step ticks off in order (licence, Tailscale key, "
      "install, Fleet Monitor, starting strategies, Tailscale settings, checks, welcome sheet)",
      out["status"] == "ok" and st["status"] == "done" and all(v == "done" for v in steps.values())
      and len(db.list_licenses()) == n1 + 1, (steps, st.get("steps")))
check("TC-LICONB-0007 the install runs the published installer over ssh with --ts-authkey (a fresh one-use, pre-authorised, "
      "untagged key from the Tailscale API), --hostname scalp-ravi and --license-key <the new key>; the auth key is never "
      "kept in the saved state",
      len(install) == 1 and "--ts-authkey tskey-auth-ONE" in install[0][-1] and "--hostname scalp-ravi" in install[0][-1]
      and f"--license-key {KEY}" in install[0][-1] and "https://example.invalid/install-scalp-vps.sh" in install[0][-1]
      and authkeys and authkeys[0]["body"]["capabilities"]["devices"]["create"] == {"reusable": False, "ephemeral": False,
                                                                                  "preauthorized": True, "tags": []}
      and authkeys[0]["auth"] == "Bearer tskey-api-TESTKEY1234567890"
      and "tskey-auth" not in json.dumps(db.onboard_get(KEY)), (install, authkeys[:1]))
sets = [m["body"] for m in MON_SEEN if m["method"] == "POST" and m["path"] == f"/internal/support/{KEY}"]
fleet_in = [m for m in MON_SEEN if m["path"] == f"/internal/fleet/{KEY}" and m["body"] == {"membership": "in"}]
ic_lots = [b["args"]["path"] for b in sets if b["kind"] == "set" and b["args"]["strategy"] == "IC_V4" and b["args"]["path"] != "trade_execution_mode"]
check("TC-LICONB-0008 once the app reports it joins the fleet; each chosen strategy gets its mode (IC_V4 PAPER, VET_V1 OFF) and, "
      "where lots were given, every lots field (IC_V4 × 2 on all six) as support requests answered by the machine; then one "
      "restart so the strategies launch",
      len(fleet_in) == 1 and {"kind": "set", "args": {"strategy": "IC_V4", "path": "trade_execution_mode", "value": "PAPER",
                                                     "vtype": "str", "confirm": False}, "by": "onboarding"} in sets
      and any(b["args"].get("strategy") == "VET_V1" and b["args"].get("value") == "OFF" for b in sets)
      and ic_lots == onboard.strategy_catalog.lots_paths()["IC_V4"] and all(b["args"]["value"] == 2 for b in sets if b["args"].get("path") in ic_lots)
      and not any(b["args"].get("strategy") == "VET_V1" and "lots" in b["args"].get("path", "") for b in sets)
      and [b["kind"] for b in sets].count("restart") == 1 and sets[-1]["kind"] == "restart"
      and all(m["token"] == "T" * 43 for m in MON_SEEN), (sets, fleet_in))
exp = [s for s in TS_SEEN if s["path"] == "/api/v2/device/n1/key"]
inv = [s for s in TS_SEEN if s["path"] == "/api/v2/device/n1/device-invites"]
check("TC-LICONB-0009 Tailscale settings: key expiry off for the new machine, then a single-use share invite to the user's email",
      exp and exp[0]["body"] == {"keyExpiryDisabled": True}
      and inv and inv[0]["body"] == [{"multiUse": False, "allowExitNode": False, "email": "ravi@example.com"}]
      and st["facts"]["invite"]["id"] == "inv1", (exp, inv))
chk = {c["name"]: c["ok"] for c in st["facts"]["checks"]}
w = st["welcome"]["text"]
check("TC-LICONB-0010 the checks pass (app running and answering, version, 47321 only over Tailscale and closed from the "
      "internet, the Kite callback answers, backup timer on, a first backup reached the droplet); the welcome sheet names "
      "the app address (its full name: a shared machine does not open by the short one), the Kite redirect URL and IP to whitelist, the invite, the strategies as set and the support contact",
      all(chk.values()) and len(chk) == 8 and "- App: http://scalp-ravi.tail1234.ts.net:47321\n" in w and "http://scalp-ravi:47321" not in w
      and "Redirect URL: https://scalp-ravi.tail1234.ts.net/zerodha/callback" in w and "IP whitelist: 203.0.113.10" in w
      and "invite/x1" in w and "IC_V4: PAPER, 2 lot(s)" in w and "Support: Anbu · Telegram @anbu" in w
      and "<code>203.0.113.10</code>" in st["welcome"]["html"], (chk, w))

# ── 0011 no VPS ─────────────────────────────────────────────────────
n_ssh, n_ts = len(ssh_log()), len(TS_SEEN)
o2 = server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Priya", email=""), vps=None), A)
st2 = wait(o2["license"]["key"])
check("TC-LICONB-0011 with the VPS box unticked the form does what it did before plus the welcome sheet: licence and welcome "
      "sheet done, the other steps skipped, no ssh and no Tailscale call; the sheet carries the licence key",
      st2["status"] == "done" and st2["steps"]["license"]["status"] == "done" and st2["steps"]["welcome"]["status"] == "done"
      and all(st2["steps"][s]["status"] == "skipped" for s in onboard.STEPS if s not in ("license", "welcome"))
      and len(ssh_log()) == n_ssh and len(TS_SEEN) == n_ts and o2["license"]["key"] in st2["welcome"]["text"]
      and "STRATEGIES ON YOUR LICENCE\n- IC_V4\n- VET_V1" in st2["welcome"]["text"] and "—" not in st2["welcome"]["text"],
      (st2["steps"], st2["welcome"]["text"]))

# ── 0019 contact kept for the next user ────────────────────────────────
o19 = server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Meena", email=""), vps=None,
                                                     support_contact="  Anbu · Telegram @anbu_support  "), A)
st19 = wait(o19["license"]["key"])
o19b = server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Gopal", email=""), vps=None), A)
st19b = wait(o19b["license"]["key"])
check("TC-LICONB-0019 a support contact typed in the form goes on that user's welcome sheet and is kept: the next user "
      "without one gets the same contact, and the form's setup answer prefills it",
      "Support: Anbu · Telegram @anbu_support" in st19["welcome"]["text"]
      and "Support: Anbu · Telegram @anbu_support" in st19b["welcome"]["text"]
      and server.admin_onboard_setup(A)["support_contact"] == "Anbu · Telegram @anbu_support",
      (st19["welcome"]["text"][-120:], st19b["welcome"]["text"][-120:]))

# ── 0020 server names never clash ───────────────────────────────────
n0 = len(db.list_licenses())
s_clash = status_of(lambda: server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Ravi Kumar"), vps=VPS), A))
taken = server.admin_onboard_setup(A)["taken_hostnames"]
check("TC-LICONB-0020 server names: scalp-<first name>, and when that is taken the next word's initial, then a number; a "
      "name already on the tailnet or used by another setup is refused with a free one to use, before any licence is made; "
      "the form's setup answer lists the names in use",
      onboard.hostname_for("Ravi Kumar", {"scalp-ravi"}) == "scalp-ravi-k"
      and onboard.hostname_for("Ravi", {"scalp-ravi"}) == "scalp-ravi-2"
      and onboard.hostname_for("Ravi Kumar", {"scalp-ravi", "scalp-ravi-k"}) == "scalp-ravi-2"
      and onboard.hostname_for("Ravi Kumar", set()) == "scalp-ravi"
      and s_clash[0] == 400 and "scalp-ravi is already used" in str(s_clash[1]) and "use scalp-ravi-k" in str(s_clash[1])
      and len(db.list_licenses()) == n0 and "scalp-ravi" in taken, (s_clash, taken))

# ── 0012 a failed step stops the run; Retry step resumes there ────────
(TMP / "ssh_mode").write_text("install_fail")
o3 = server.admin_onboard_start(server.OnboardStart(license=lic_req(label="Kumar"), vps={**VPS, "hostname": "scalp-kumar"}), A)
K3 = o3["license"]["key"]
st3 = wait(K3)
n_lic = len(db.list_licenses())
(TMP / "ssh_mode").write_text("ok")
n_keys = len([s for s in TS_SEEN if s["path"].endswith("/keys")])
server.admin_onboard_retry(K3, A)
st3b = wait(K3)
check("TC-LICONB-0012 a failed install stops the run with the installer's own last line and leaves the later steps waiting; "
      "Retry step resumes at the install with a NEW one-use key and does not make another licence",
      st3["status"] == "failed" and st3["steps"]["install"]["status"] == "failed"
      and "could not read Min App Ver" in st3["steps"]["install"]["note"] and st3["steps"]["fleet"]["status"] == "pending"
      and st3b["steps"]["install"]["status"] == "done" and st3b["steps"]["ts_key"]["status"] == "done"
      and len([s for s in TS_SEEN if s["path"].endswith("/keys")]) == n_keys + 1 and len(db.list_licenses()) == n_lic,
      (st3["steps"]["install"], st3b["status"], st3b["steps"]))

# ── 0013 a hard check failure; a run cut off by a restart ─────────────
PROBE["tcp_open"] = True
server.admin_onboard_action(KEY, server.OnboardAction(action="check"), A)
st4 = wait(KEY)
PROBE["tcp_open"] = False
cut = db.onboard_get(K3)
cut["status"] = "running"
cut["steps"]["checks"] = {"status": "running", "note": "", "at": 1}
db.onboard_put(K3, cut)
st5 = server.admin_onboard_job(K3, A)
check("TC-LICONB-0013 Check runs only the checks and the sheet again: the app port open to the internet fails the run with "
      "'OPEN — stop and fix the firewall'; a run left 'running' by a licence-server restart reads back as failed at that "
      "step with 'interrupted', so Retry step can resume it",
      st4["status"] == "failed" and st4["steps"]["checks"]["status"] == "failed" and "OPEN" in st4["steps"]["checks"]["note"]
      and st4["steps"]["install"]["status"] == "done" and st5["status"] == "failed"
      and "interrupted" in st5["steps"]["checks"]["note"], (st4["steps"]["checks"], st5["steps"]["checks"]))

# ── 0022…0025 LICENSE_EDIT_USER_20261226: the name and the share email, corrected after the setup ──
def upd(**kw):
    return status_of(lambda: server.admin_update(server.UpdateRequest(key=KEY, **kw), A))


def share(key, email):
    return status_of(lambda: server.admin_onboard_share_email(key, server.OnboardText(value=email), A))


u1 = upd(label="  Arjun Rao ")
j1 = db.onboard_get(KEY)
u2 = upd(notes="moved")
u3, u4 = upd(label="   "), upd(label="")
check("TC-LICONB-0022 Edit changes the user's name on the licence, the setup and the welcome sheet; saving without a name "
      "leaves it as it is; an empty name → 400; the server name and Kite redirect URL stay",
      u1[0] == 200 and db.get_license(KEY)["label"] == "Arjun Rao" and j1["label"] == "Arjun Rao"
      and j1["welcome"]["text"].startswith("Hi Arjun Rao,") and "for Arjun Rao" in j1["welcome"]["html"]
      and u2[0] == 200 and db.get_license(KEY)["notes"] == "moved" and u3[0] == u4[0] == 400
      and j1["vps"]["hostname"] == "scalp-ravi" and "https://scalp-ravi.tail1234.ts.net/zerodha/callback" in j1["welcome"]["text"],
      (u1, u3, j1["welcome"]["text"]))
with onboard._lock:
    onboard._threads[KEY] = threading.current_thread()
busy = [upd(label="Someone", notes="lost?"), share(KEY, "b@example.com"), upd(notes="fine")]
with onboard._lock:
    onboard._threads.pop(KEY)
check("TC-LICONB-0023 while a setup run is in progress a new name or share email is refused (400, 'in progress') and nothing "
      "is saved; an edit without them still goes through",
      [b[0] for b in busy] == [400, 400, 200] and "in progress" in busy[0][1] and db.get_license(KEY)["label"] == "Arjun Rao"
      and db.get_license(KEY)["notes"] == "fine" and db.onboard_get(KEY)["vps"]["share_email"] == "ravi@example.com", busy)
TS_SEEN.clear()
s_same = share(KEY, "Ravi@example.com")
n_same = len(TS_SEEN)
TS_FAIL["DELETE"] = 500
s_del = share(KEY, "arjun@example.com")
kept = db.onboard_get(KEY)
TS_FAIL.clear()
TS_FAIL["POST"] = 500
s_post = share(KEY, "arjun@example.com")
half = db.onboard_get(KEY)
TS_FAIL.clear()
TS_SEEN.clear()
s_again = share(KEY, "arjun@example.com")
full = db.onboard_get(KEY)
TS_SEEN2 = list(TS_SEEN)
TS_FAIL["DELETE"] = 404
s_gone = share(KEY, "third@example.com")
TS_FAIL.clear()
s_bad, s_novps = share(KEY, "not-an-email"), share(o2["license"]["key"], "a@example.com")
s_noauth = status_of(lambda: server.admin_onboard_share_email(KEY, server.OnboardText(value="a@example.com"), None))
check("TC-LICONB-0024 a new share email withdraws the old invite and then sends one to the new address, which the welcome "
      "sheet and the jobs list show; the same address does nothing; an invite already gone (404) is no obstacle; a bad "
      "address or a user without a VPS → 400, no secret → 401",
      s_same[0] == 200 and n_same == 0 and s_again[0] == 200 and full["vps"]["share_email"] == "arjun@example.com"
      and [s["body"] for s in TS_SEEN2] == [[{"multiUse": False, "allowExitNode": False, "email": "arjun@example.com"}]]
      and "arjun@example.com" in full["welcome"]["text"] and "ravi@example.com" not in full["welcome"]["text"]
      and s_gone[0] == 200 and server.admin_onboard_jobs(A)["jobs"][KEY]["share_email"] == "third@example.com"
      and s_bad[0] == s_novps[0] == 400 and s_noauth[0] == 401, (s_same, n_same, s_again, s_gone, s_bad, s_novps, s_noauth))
check("TC-LICONB-0025 when the old invite cannot be withdrawn nothing changes and no new one is sent (502); when only the new "
      "invite fails the address is saved, the answer says to press Re-send invite, and saving it again sends the invite",
      s_del[0] == 502 and "nothing was changed" in s_del[1] and kept["vps"]["share_email"] == "ravi@example.com"
      and kept["facts"]["invite"]["id"] == "inv1" and s_post[0] == 502 and "Re-send invite" in s_post[1]
      and half["vps"]["share_email"] == "arjun@example.com" and not half["facts"].get("invite")
      and "NOT shared" in half["steps"]["ts_settings"]["note"] and full["facts"]["invite"]["id"], (s_del, s_post, half["facts"]))

# ── 0014 Re-send invite, Remove VPS, the jobs list ───────────────────
cur = db.onboard_get(KEY)["facts"]["invite"]["id"]
TS_SEEN.clear()
MON_SEEN.clear()
server.admin_onboard_action(KEY, server.OnboardAction(action="reinvite"), A)
after_inv = db.onboard_get(KEY)["facts"]["invite"]
server.admin_onboard_action(KEY, server.OnboardAction(action="remove_vps"), A)
st6 = server.admin_onboard_job(KEY, A)
jl = server.admin_onboard_jobs(A)["jobs"]
s_unk = status_of(lambda: server.admin_onboard_action(KEY, server.OnboardAction(action="wipe"), A))
s_again = status_of(lambda: server.admin_onboard_retry(KEY, A))
check("TC-LICONB-0014 Re-send invite deletes the old share invite and sends a new one; Remove VPS deletes the invite and takes "
      "the machine out of the fleet, keeps the licence and says to cancel the server at Hostinger; the jobs list shows each "
      "licence's run; an unknown action → 400 and a removed VPS cannot be retried",
      [s["path"] for s in TS_SEEN[:2]] == [f"/api/v2/device-invites/{cur}", "/api/v2/device/n1/device-invites"]
      and after_inv["id"] != cur and any(s["method"] == "DELETE" and s["path"].endswith("/" + after_inv["id"]) for s in TS_SEEN)
      and any(m["body"] == {"membership": "out"} for m in MON_SEEN) and st6["status"] == "removed"
      and "Hostinger" in st6["facts"]["removed_note"] and db.get_license(KEY) is not None
      and jl[KEY]["removed"] and jl[o2["license"]["key"]]["vps"] is False and s_unk[0] == 400 and s_again[0] == 400,
      (TS_SEEN, MON_SEEN, st6.get("facts", {}).get("removed_note"), s_unk, s_again))

# ── 0015 the page ───────────────────────────────────────────────────
HTML = (HERE / "admin_ui.html").read_text(encoding="utf-8")
check("TC-LICONB-0015 the page: '+ New user' opens the form with a VPS box (IP, server name, share email, Test connection, "
      "mode and lots per strategy, LIVE confirmation); Create goes to /admin/onboard/start; the run dialog shows each step, "
      "Retry step, Copy message and Download PDF; each licence row with a VPS has Setup, Check, Re-send invite, Remove VPS",
      all(x in HTML for x in ('onclick="openCreate()">+ New user</button>', 'id="fVps"', 'id="fVpsIp"', 'id="fVpsHost"',
                              'id="fVpsEmail"', 'onclick="onbTest()"', 'id="fVpsStrats"', 'id="fVpsLive"',
                              'call("/admin/onboard/start"', 'id="onbRun"', ">Retry step</button>", ">Copy message</button>",
                              ">Download PDF</button>", "'check')\">Check</button>", ">Re-send invite</button>",
                              ">Remove VPS</button>", "${onbCell(l)}", "loadOnb();")), "")

node = shutil.which("node")
if node:
    fns = []
    for name in ("onbHost", "onbVpsBody"):
        m = re.search(r"^(async )?function " + name + r"\s*\(.*?^\}", HTML, re.S | re.M)
        fns.append(m.group(0) if m else "")
    harness = r"""
const els = {};
const el = id => els[id] || (els[id] = {id, style: {}, textContent: "", value: "", checked: false});
const rows = [];
globalThis.document = {getElementById: el, querySelectorAll: sel => sel === "#fVpsStrats [data-sid]" ? rows : []};
const row = (sid, mode, lots) => ({dataset: {sid}, querySelector: q => q === "select" ? {value: mode} : {value: lots}});
let onbSetup = {tailscale_key_present: true};
__F__
const out = {};
out.hosts = [onbHost("Ravi - cousin"), onbHost("  Priya K."), onbHost("")];
onbSetup.taken_hostnames = ["scalp-ravi", "SCALP-PRIYA"];
out.taken = [onbHost("Ravi Kumar"), onbHost("Priya"), onbHost("Arun")];
delete onbSetup.taken_hostnames;
const err = {textContent: ""};
out.none = onbVpsBody(err, [], {});
el("fVps").checked = true; el("fVpsIp").value = "203.0.113.10"; el("fVpsHost").value = "scalp-ravi"; el("fVpsEmail").value = "r@x.io";
rows.push(row("IC_V4", "LIVE", "2"), row("VET_V1", "PAPER", ""));
out.refused = onbVpsBody(err, [], {}) === undefined; out.msg = err.textContent;
el("fVpsLive").checked = true;
out.body = onbVpsBody(err, [], {});
console.log(JSON.stringify(out));
"""
    f = Path(tempfile.mkdtemp(prefix="licsrv_onb_js_")) / "h.js"
    f.write_text(harness.replace("__F__", "\n".join(fns)), encoding="utf-8")
    r = subprocess.run([node, str(f)], capture_output=True, text=True, timeout=60)
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        o = {}
    check("TC-LICONB-0016 in the page: the server name suggested from the label matches the droplet's rule; an unticked box "
          "sends no VPS; a LIVE strategy without the confirmation box is refused with a sentence; ticked, the body carries "
          "IP, name, email, each strategy's mode and lots, and the confirmation",
          o.get("hosts") == ["scalp-ravi", "scalp-priya", ""] and o.get("none") is None and o.get("refused") is True
          and "IC_V4 in LIVE" in o.get("msg", "") and o.get("body") == {
              "ip": "203.0.113.10", "hostname": "scalp-ravi", "share_email": "r@x.io", "confirm_live": True,
              "strategies": {"IC_V4": {"mode": "LIVE", "lots": 2}, "VET_V1": {"mode": "PAPER", "lots": None}}},
          (o, r.stderr[-400:]))
    check("TC-LICONB-0021 in the page: the suggested server name skips names in use the same way (scalp-ravi taken → "
          "scalp-ravi-k; scalp-priya taken → scalp-priya-2); the support contact field sits in the New user form, is "
          "prefilled from the last user, and Create sends it (an empty one is refused in the form)",
          o.get("taken") == ["scalp-ravi-k", "scalp-priya-2", "scalp-arun"]
          and all(x in HTML for x in ('id="fContact"', "onbSetup.support_contact", "{license: body, vps, support_contact}",
                                      "Enter the support contact for the welcome sheet"))
          and "onbSaveContact" not in HTML, o)
else:
    print("  SKIP  TC-LICONB-0016 / 0021 (node not installed)")

# ── 0017 deploy ships the module ─────────────────────────────────────
dep = (HERE / "deploy-license-server.command").read_text()
check("TC-LICONB-0017 the licence-server deploy checks for and copies onboard.py with the other server files",
      dep.count("portal_users.py onboard.py requirements.txt") == 2, "")

for s in (ts_srv, mon_srv):
    s.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
