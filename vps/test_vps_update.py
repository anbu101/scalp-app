# vps/test_vps_update.py
# ── VPS_UPDATER_20261208 ── (TD-171) TC-VPS-0001…0015
# ── VPS_SSH_FALLBACK_20261208 ── (DEF-141) TC-VPS-0016…0019 installer SSH block
# ── KITE_IPV4_20261215 ── (DEF-174) TC-VPS-0020…0022 installer IPv4-preference block
# ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) TC-VPS-0023…0032 installer --ts-authkey / --hostname / --license-key
# ── REMOTE_UPDATE_20261216 ── (TD-255) TC-VPS-0033 a roll-back request (serve-request)
# ── AUDIT_FIXES_20261224 ── (DEF-250) TC-AFIX-0011…0023 a version whose parts fail at boot is not healthy
# The VPS updater (vps/scalp_vps_update.py): signature check, install beside the
# running version, venv reuse, switch, restart, health check, roll-back, pruning.
# Hermetic: a temp ROOT, releases signed with a throw-away key, restart and health
# replaced by shell hooks, venvs built with this Python from an empty requirements.
#   python3 vps/test_vps_update.py      (Run from repo root)
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ROOT = Path(tempfile.mkdtemp(prefix="vpsupd_root_"))
os.environ.update(SCALP_VPS_ROOT=str(ROOT), SCALP_VPS_PYTHON=sys.executable,
                  SCALP_VPS_SMOKE_IMPORTS="", SCALP_VPS_HEALTH_TIMEOUT="2",
                  SCALP_VPS_RESTART_CMD=f"echo restart >> {ROOT}/restarts.log")
sys.path.insert(0, str(HERE))
import scalp_vps_update as U   # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


# ── a throw-away minisign key, in Tauri's encoding ──────────────────
def make_key():
    sk = Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives import serialization as ser
    pk = sk.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    kid = os.urandom(8)
    pub_text = "untrusted comment: test key\n" + base64.b64encode(b"Ed" + kid + pk).decode() + "\n"
    return sk, kid, base64.b64encode(pub_text.encode()).decode()


def sign(sk, kid, data: bytes, trusted="timestamp:1\tfile:x", alg=b"ED"):
    msg = hashlib.blake2b(data, digest_size=64).digest() if alg == b"ED" else data
    sig = sk.sign(msg)
    glob = sk.sign(sig + trusted.encode())
    text = ("untrusted comment: signature from tauri secret key\n"
            + base64.b64encode(alg + kid + sig).decode() + "\n"
            + "trusted comment: " + trusted + "\n" + base64.b64encode(glob).decode() + "\n")
    return base64.b64encode(text.encode()).decode()


SK, KID, PUB = make_key()
SK2, KID2, PUB2 = make_key()
OUT = Path(tempfile.mkdtemp(prefix="vpsupd_out_"))


def make_release(version, requirements="# none\n", extra=None, top=None):
    """A release tarball + its signature file; returns (tar, sig)."""
    top = top or f"scalp-{version}"
    files = {
        "backend/main.py": "print('hi')\n",
        "backend/requirements.txt": requirements,
        "backend/app/version_stamp.txt": version + "\n",
        "frontend/build/index.html": "<html></html>\n",
        "vps/scalp_vps_update.py": "# updater\n",
        "RELEASE.json": json.dumps({"version": version}),
    }
    files.update(extra or {})
    tar = OUT / f"Scalp-v{version}-{time.time_ns()}.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        for name, body in files.items():
            b = body.encode()
            ti = tarfile.TarInfo(f"{top}/{name}" if not name.startswith(("/", "..")) else name)
            ti.size = len(b)
            ti.mode = 0o644
            t.addfile(ti, io.BytesIO(b))
    sig = tar.with_suffix(".sig")
    sig.write_text(sign(SK, KID, tar.read_bytes()))
    return tar, sig


def restarts():
    p = ROOT / "restarts.log"
    return len(p.read_text().splitlines()) if p.exists() else 0


def inst(v, tar, sig, **kw):
    with U.Lock():
        return U.install(tarball=str(tar), sig=str(sig), pubkey=PUB, **kw)


def st():
    return U.read_json(U.data_dir() / "update-status.json", {})


# ── 0001–0003: signatures ───────────────────────────────────────────
f = OUT / "blob.bin"
f.write_bytes(os.urandom(5000))
good = sign(SK, KID, f.read_bytes())
try:
    U.verify_file(f, good, PUB)
    ok1 = True
except U.SignatureError as e:
    ok1 = str(e)
legacy_ok = True
try:
    U.verify_file(f, sign(SK, KID, f.read_bytes(), alg=b"Ed"), PUB)
except U.SignatureError:
    legacy_ok = False
check("TC-VPS-0001 a release file signed with the updater key passes the check (Tauri prehashed and legacy)",
      ok1 is True and legacy_ok, ok1)


def rejects(path, sig, pub):
    try:
        U.verify_file(path, sig, pub)
        return False
    except U.SignatureError:
        return True


bad = OUT / "blob2.bin"
bad.write_bytes(f.read_bytes()[:-1] + b"X")
raw = base64.b64decode(good).decode().splitlines()
raw[2] = "trusted comment: timestamp:2\tfile:x"
forged_comment = base64.b64encode(("\n".join(raw) + "\n").encode()).decode()
check("TC-VPS-0002 a changed file, a different key, or an edited trusted comment fails the check",
      rejects(bad, good, PUB) and rejects(f, good, PUB2) and rejects(f, sign(SK2, KID2, f.read_bytes()), PUB)
      and rejects(f, forged_comment, PUB) and rejects(f, "garbage", PUB))

tauri_pub = json.loads((REPO / "desktop/src-tauri/tauri.conf.json").read_text())["plugins"]["updater"]["pubkey"]
kid_real, _ = U.parse_pubkey(U.PUBKEY_B64)
check("TC-VPS-0003 the updater's built-in key is the desktop updater key (tauri.conf.json), id 83EE1ADCEB135193",
      U.PUBKEY_B64 == tauri_pub and kid_real[::-1].hex().upper() == "83EE1ADCEB135193",
      (U.PUBKEY_B64 == tauri_pub, kid_real[::-1].hex().upper()))

# ── 0004: first install ─────────────────────────────────────────────
t100, s100 = make_release("1.0.0")
v = inst("1.0.0", t100, s100, restart=False)
cur = U.current_link()
venv_link = U.releases_dir() / "1.0.0" / "venv"
check("TC-VPS-0004 first install: release in releases/1.0.0, `current` points at it, venv linked, no restart",
      v == "1.0.0" and cur.is_symlink() and os.readlink(cur) == "releases/1.0.0"
      and venv_link.is_symlink() and (venv_link / "bin" / "python").exists()
      and (venv_link.resolve() / ".complete").exists() and restarts() == 0 and st().get("state") == "done",
      (v, os.readlink(cur) if cur.is_symlink() else None, st()))

# ── 0005: update, same requirements → venv reused, restart + health ─
os.environ["SCALP_VPS_HEALTH_CMD"] = "true"
venvs_before = sorted(p.name for p in U.venvs_dir().iterdir())
t101, s101 = make_release("1.0.1")
v = inst("1.0.1", t101, s101)
venvs_after = sorted(p.name for p in U.venvs_dir().iterdir())
state = U.read_json(U.state_path(), {})
check("TC-VPS-0005 update with unchanged requirements: venv reused, switched, restarted once, healthy, previous recorded",
      v == "1.0.1" and venvs_before == venvs_after and U.current_version() == "1.0.1" and restarts() == 1
      and state.get("previous") == "1.0.0" and st().get("state") == "done"
      and st().get("from_version") == "1.0.0", (v, venvs_before, venvs_after, state, st()))

# ── 0006: changed requirements → new venv; pruning keeps current + previous
t102, s102 = make_release("1.0.2", requirements="# changed\n")
v = inst("1.0.2", t102, s102)
rels = sorted(p.name for p in U.releases_dir().iterdir() if not p.name.startswith("."))
venvs = sorted(p.name for p in U.venvs_dir().iterdir())
check("TC-VPS-0006 changed requirements build a new venv; afterwards only current + previous releases and their venvs remain",
      v == "1.0.2" and rels == ["1.0.1", "1.0.2"] and len(venvs) == 2
      and U.read_json(U.state_path(), {}).get("previous") == "1.0.1", (rels, venvs))

# ── 0007: bad signature → nothing changes ───────────────────────────
t103, s103 = make_release("1.0.3")
s103.write_text(sign(SK2, KID2, t103.read_bytes()))
n0 = restarts()
try:
    inst("1.0.3", t103, s103)
    raised = False
except U.UpdateError:
    raised = True
check("TC-VPS-0007 a release with a bad signature is refused before anything is unpacked: same version, no restart",
      raised and U.current_version() == "1.0.2" and not (U.releases_dir() / "1.0.3").exists()
      and restarts() == n0 and st().get("state") == "failed", st())

# ── 0008: new version unhealthy → automatic roll-back ───────────────
os.environ["SCALP_VPS_HEALTH_CMD"] = f'test "$(basename "$(readlink -f {ROOT}/current)")" = "1.0.2"'
t104, s104 = make_release("1.0.4")
n0 = restarts()
try:
    inst("1.0.4", t104, s104)
    raised = False
except U.UpdateError:
    raised = True
state = U.read_json(U.state_path(), {})
check("TC-VPS-0008 a new version that never turns healthy is rolled back: old version running again, status rolled_back",
      raised and U.current_version() == "1.0.2" and restarts() == n0 + 2 and st().get("state") == "rolled_back"
      and "1.0.2" in st().get("message", "") and state.get("current") == "1.0.2"
      and state.get("previous") == "1.0.1", (st(), state))
os.environ["SCALP_VPS_HEALTH_CMD"] = "true"

# ── 0009: unsafe tarballs ───────────────────────────────────────────
def unsafe(kind):
    tar = OUT / f"unsafe-{kind}.tar.gz"
    with tarfile.open(tar, "w:gz") as t:
        if kind == "dotdot":
            ti = tarfile.TarInfo("scalp-9.9.9/../../evil.txt"); b = b"x"; ti.size = 1
            t.addfile(ti, io.BytesIO(b))
        elif kind == "symlink":
            ti = tarfile.TarInfo("scalp-9.9.9/backend"); ti.type = tarfile.SYMTYPE; ti.linkname = "/etc"
            t.addfile(ti)
        else:
            for top in ("a", "b"):
                ti = tarfile.TarInfo(f"{top}/x"); ti.size = 1; t.addfile(ti, io.BytesIO(b"x"))
    sig = tar.with_suffix(".sig")
    sig.write_text(sign(SK, KID, tar.read_bytes()))
    try:
        inst("9.9.9", tar, sig)
        return False
    except U.UpdateError:
        return U.current_version() == "1.0.2" and not (ROOT.parent / "evil.txt").exists()


check("TC-VPS-0009 a signed tarball with ../ paths, a symlink, or two top folders is refused",
      unsafe("dotdot") and unsafe("symlink") and unsafe("twotops"))

# ── 0010: requested version must match the file ─────────────────────
t105, s105 = make_release("1.0.5")
try:
    with U.Lock():
        U.install(version="1.0.9", tarball=str(t105), sig=str(s105), pubkey=PUB)
    raised = False
except U.UpdateError as e:
    raised = "not v1.0.9" in str(e)
check("TC-VPS-0010 asking for v1.0.9 but getting a file that holds v1.0.5 is refused",
      raised and U.current_version() == "1.0.2")

# ── 0011: same version again / --force ──────────────────────────────
n0 = restarts()
t102b, s102b = make_release("1.0.2", requirements="# changed\n")
v = inst("1.0.2", t102b, s102b)
same_ok = v == "1.0.2" and restarts() == n0 and "Already on" in st().get("message", "")
v = inst("1.0.2", t102b, s102b, force=True)
check("TC-VPS-0011 installing the running version again does nothing; --force reinstalls it and restarts",
      same_ok and v == "1.0.2" and restarts() == n0 + 1 and U.current_version() == "1.0.2"
      and not list(U.releases_dir().glob(".replaced-*")), (same_ok, st()))

# ── 0012: serve-request (what the app's button triggers) ────────────
t106, s106 = make_release("1.0.6")
real_fetch, real_download = U.fetch_manifest, U.download
U.fetch_manifest = lambda version=None: {"version": "1.0.6", "url": t106.as_uri(),
                                         "signature": s106.read_text()}
U.download = lambda url, dest: Path(dest).write_bytes(t106.read_bytes())
real_pub = U.PUBKEY_B64
U.PUBKEY_B64 = PUB
req = U.data_dir() / "update-request.json"
req.parent.mkdir(parents=True, exist_ok=True)
req.write_text(json.dumps({"version": "1.0.6", "requested_at": "now"}))
rc = U.main(["serve-request"])
check("TC-VPS-0012 serve-request removes the request file, installs the requested version and reports done",
      rc == 0 and not req.exists() and U.current_version() == "1.0.6" and st().get("state") == "done", (rc, st()))
U.fetch_manifest, U.download, U.PUBKEY_B64 = real_fetch, real_download, real_pub

# ── 0013: one update at a time ──────────────────────────────────────
with U.Lock():
    r = subprocess.run([sys.executable, str(HERE / "scalp_vps_update.py"), "rollback", "--no-restart"],
                       capture_output=True, text=True, env=dict(os.environ))
check("TC-VPS-0013 a second update while one is running is refused ('another update is already running')",
      r.returncode == 1 and "already running" in r.stderr, r.stderr[-300:])

# ── 0014: rollback command ──────────────────────────────────────────
rc = U.main(["rollback"])
check("TC-VPS-0014 `scalp-update rollback` switches back to the previous version and restarts",
      rc == 0 and U.current_version() == "1.0.2"
      and U.read_json(U.state_path(), {}).get("previous") == "1.0.6", U.read_json(U.state_path(), {}))

# ── 0033: REMOTE_UPDATE_20261216 (TD-255) a roll-back request from the portal ──
req = U.data_dir() / "update-request.json"
req.write_text(json.dumps({"action": "rollback", "requested_at": "now", "by": "anbu"}))
rc1 = U.main(["serve-request"])
there = (U.current_version(), req.exists(), st().get("state"))
req.write_text(json.dumps({"action": "rollback", "requested_at": "now", "by": "anbu"}))
rc2 = U.main(["serve-request"])
check("TC-VPS-0033 serve-request with {\"action\": \"rollback\"} goes back to the previous version (twice = back again), "
      "removes the request and reports done",
      rc1 == 0 and there == ("1.0.6", False, "done") and rc2 == 0 and U.current_version() == "1.0.2"
      and U.read_json(U.state_path(), {}).get("previous") == "1.0.6", (rc1, there, rc2, U.current_version()))

# ── AUDIT_FIXES_20261224 BEGIN ── (DEF-250) the real health check, against a fake app on a port of its own ──
import http.server   # noqa: E402
import threading     # noqa: E402

APP = {}        # release name -> what that version's app answers
GETS = []


class FakeApp(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        GETS.append(self.path)
        a = APP.get(U.current_version(), {})
        body = {"/health": {"status": "ok", "db": "ok"},
                "/system/version": {"current_version": U.current_version()},
                "/boot-status": a.get("boot")}.get(self.path)
        if a.get("down") or body is None:
            self.send_error(404)
            return
        if callable(body):
            body = body()
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeApp)
threading.Thread(target=web.serve_forever, daemon=True).start()
real_port, real_check = U.PORT, os.environ.pop("SCALP_VPS_HEALTH_CMD")
U.PORT, U.BOOT_SETTLE_S = web.server_address[1], 0.6


def boot(*failures, complete=True):
    return {"startup_complete": complete, "startup_phase": "complete", "degraded": bool(failures),
            "failures": [{"phase": p, "error": e} for p, e in failures]}


def update(n, old_app, new_app):
    """v3.<n>.0 is running with old_app, v3.<n>.1 is installed and answers new_app → (healthy, version now, status)"""
    a, b = f"3.{n}.0", f"3.{n}.1"
    APP[a], APP[b] = {"boot": None}, new_app
    inst(a, *make_release(a), restart=False)
    APP[a] = old_app
    try:
        inst(b, *make_release(b))
        ok = True
    except U.UpdateError:
        ok = False
    return ok, U.current_version() == (b if ok else a), st().get("state")


NAME_ERR = ("launch VET_V1", "NameError: name 'x' is not defined")
r = update(1, {"boot": boot()}, {"boot": boot(NAME_ERR)})
check("TC-AFIX-0011 a new version in which a strategy fails to start (it started before) is rolled back, "
      "although /health says ok", r == (False, True, "rolled_back"), r)
r = update(2, {"boot": boot(("launch VET_V1", "KeyError: 'y'"))}, {"boot": boot(NAME_ERR)})
check("TC-AFIX-0012 the same part already failed under the old version: the update stays", r == (True, True, "done"), r)
r = update(3, {"boot": boot()}, {"boot": boot()})
check("TC-AFIX-0013 no failures (broker not logged in, strategies OFF or not licensed list none): the update stays",
      r == (True, True, "done"), r)
outside = (("instruments_and_index_state", "ReadTimeout: HTTPSConnectionPool(host='x', port=443): Read timed out."),
           ("recover_trades", "TokenException: Incorrect `api_key` or `access_token`."),
           ("db_housekeeping", "OperationalError: database is locked"),
           ("log_housekeeping", "OSError: [Errno 28] No space left on device"))
r = update(4, {"boot": boot()}, {"boot": boot(*outside)})
check("TC-AFIX-0014 new failures caused by the broker, the network, a busy database or a full disk never roll back",
      r == (True, True, "done"), r)
r = update(5, {"boot": boot()}, {"boot": boot(("db_housekeeping", "OperationalError: no such column: z"))})
check("TC-AFIX-0015 a database error that is the version's own (a missing column) does roll back",
      r == (False, True, "rolled_back"), r)
t0 = []
r = update(6, {"boot": boot()}, {"boot": lambda: (t0.append(time.time()) or
           boot(*([("vet_selection_loop (crashed after launch)", "AttributeError: 'X' has no attribute 'y'")]
                  if time.time() - t0[0] > 0.3 else [])))})
check("TC-AFIX-0016 a strategy that starts and crashes a moment later is seen too: the check watches for a few seconds",
      r == (False, True, "rolled_back"), r)
t1 = []
r = update(20, {"boot": boot()}, {"boot": lambda: (t1.append(time.time()) or (boot() if len(t1) == 1 else None if time.time() - t1[0] < 1.1
           else boot(("vet_selection_loop (crashed after launch)", "AttributeError: 'X' has no attribute 'y'"))))})
check("TC-AFIX-0023 the app gives its list, is then too busy to answer and lists a crash after that: the updater asks again "
      "instead of taking the silence for a good start", r == (False, True, "rolled_back"), r)
r = update(7, {"boot": boot()}, {"boot": None})
check("TC-AFIX-0017 an app without /boot-status is judged by /health and the version, as before", r == (True, True, "done"), r)
r1 = update(8, {"boot": None}, {"boot": boot(NAME_ERR)})
r2 = update(9, {"boot": boot(complete=False)}, {"boot": boot(NAME_ERR)})
r3 = update(10, {"down": True}, {"boot": boot(NAME_ERR)})
check("TC-AFIX-0018 nothing to compare with (the old version has no list, was still starting or was down): judged as before, "
      "never rolled back to it", r1 == r2 == r3 == (True, True, "done"), (r1, r2, r3))
r = update(11, {"boot": boot()}, {"boot": boot(complete=False)})
check("TC-AFIX-0019 a version still starting when the time is up, with no failure so far, stays (as before)",
      r == (True, True, "done"), r)
APP["3.11.1"] = {"boot": boot(NAME_ERR)}
rc = U.main(["wait-healthy", "--version", "3.11.1"])
n_boot = GETS.count("/boot-status")
U.main(["rollback"])
back = (U.current_version(), st().get("state"))
os.environ["SCALP_VPS_HEALTH_CMD"] = "true"
inst("3.12.0", *make_release("3.12.0"))
check("TC-AFIX-0020 `wait-healthy` (the installer) and a roll-back judge by /health only, and a test hook keeps the updater off "
      "the app's port", rc == 0 and back == ("3.11.0", "done") and GETS.count("/boot-status") == n_boot, (rc, back))
# the app's own code, not a copy of its answer: api_server's boot_status() and _boot_guard(), run on a stub app
import ast            # noqa: E402
import contextlib     # noqa: E402
import traceback      # noqa: E402
import types          # noqa: E402
tree = ast.parse((REPO / "backend/app/api_server.py").read_text())
fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("boot_status", "_boot_guard")]
for n in fns:
    n.decorator_list = [d for d in n.decorator_list if isinstance(d, ast.Name)]        # keep @contextmanager, drop @app.get
stub = types.SimpleNamespace(state=types.SimpleNamespace(startup_failures=[], startup_complete=True))
ns = {"app": stub, "contextmanager": contextlib.contextmanager, "traceback": traceback,
      "write_audit_log": lambda *a: None, "_boot_alert": lambda *a: None}
exec(compile(ast.Module(body=fns, type_ignores=[]), "api_server", "exec"), ns)
clean = json.loads(json.dumps(ns["boot_status"]()))
for part, err in (("launch VET_V1", NameError("name 'x' is not defined")), ("recover_trades", ConnectionResetError(54, "reset"))):
    with ns["_boot_guard"](part):
        raise err
real = ns["boot_status"]()
check("TC-AFIX-0021 the updater reads what the app really answers: a guarded boot step that raised is a fault, "
      "a lost connection is not, a clean start has none",
      len(fns) == 2 and U.boot_failed(clean) == {} and clean.get("startup_complete") is True
      and sorted(U.boot_failed(real)) == ["launch VET_V1", "recover_trades"]
      and list(U.boot_faults(real, set())) == ["launch VET_V1"] and U.boot_faults(real, {"launch VET_V1"}) == {}, real)
# every way the network or the broker can end a request, by the names requests, urllib3, http.client, the broker and the
# websocket clients give it; and the errors only a version itself can cause
net = ("ConnectionError", "ConnectTimeout", "ConnectionResetError", "RemoteDisconnected", "ServerDisconnectedError", "ReadTimeout", "TimeoutError",
       "MaxRetryError", "NewConnectionError", "NameResolutionError", "gaierror", "herror", "ProxyError", "SSLError", "SSLCertVerificationError",
       "ProtocolError", "ChunkedEncodingError", "IncompleteRead", "BadStatusLine", "HTTPError", "HTTPStatusError", "URLError", "RequestException",
       "RequestError", "ReadError", "WriteError", "BrokenPipeError", "JSONDecodeError", "NetworkException", "TokenException", "DataException",
       "GeneralException", "PermissionException", "OrderException", "KiteException", "WebSocketException", "WebSocketConnectionClosedException",
       "OSError", "PermissionError")
own = ("NameError", "UnboundLocalError", "AttributeError", "TypeError", "KeyError", "IndexError", "ValueError", "ImportError", "ModuleNotFoundError",
       "SyntaxError", "IndentationError", "AssertionError", "RuntimeError", "ZeroDivisionError", "FileNotFoundError", "RecursionError",
       "UnicodeDecodeError", "InvalidOperation", "IntegrityError", "OperationalError")
def counted(names):
    return [n for n in names if U.boot_faults(boot(("x", f"{n}: some text")), set())]
check("TC-AFIX-0022 a request that ended for any network or broker reason is never held against a version; "
      "every error in the code itself is", counted(net) == [] and counted(own) == list(own),
      ("wrongly counted", counted(net), "wrongly excused", [n for n in own if n not in counted(own)]))
web.shutdown()
U.PORT, os.environ["SCALP_VPS_HEALTH_CMD"] = real_port, real_check
# ── AUDIT_FIXES_20261224 END ──

# ── 0015: manifest pointing outside the releases repo ───────────────
class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_open(manifest):
    return lambda url, timeout=60: FakeResp(json.dumps(manifest).encode())


real_open = U._urlopen
U._urlopen = fake_open({"version": "2.0.0", "platforms": {"linux-x86_64": {
    "url": "https://evil.example/Scalp.tar.gz", "signature": "x"}}})
try:
    U.fetch_manifest()
    outside = False
except U.UpdateError:
    outside = True
U._urlopen = fake_open({"version": "2.0.0", "platforms": {"linux-x86_64": {
    "url": U.RELEASES_REPO + "/download/v2.0.0/Scalp-v2.0.0-linux-x86_64.tar.gz", "signature": "x"}}})
m = U.fetch_manifest()
U._urlopen = real_open
check("TC-VPS-0015 a manifest whose download URL is outside anbu101/scalp-releases is refused; a normal one is read",
      outside and m["version"] == "2.0.0" and U.manifest_url() .endswith("/latest/download/latest-linux-x86_64.json")
      and U.manifest_url("12.0.51").endswith("/download/v12.0.51/latest-linux-x86_64.json"))

# ── VPS_SSH_FALLBACK_20261208: the installer's SSH block, run with stub sshd / systemctl ──
SSH_SRC = (HERE / "install-scalp-vps.sh").read_text()
SSH_BLOCK = SSH_SRC[SSH_SRC.index("  # >>> ssh-hardening"):SSH_SRC.index("  # <<< ssh-hardening")]


def run_ssh_block(prev=None, sshd_ok=True, key=True):
    t = Path(tempfile.mkdtemp(prefix="vps_ssh_"))
    (t / "bin").mkdir()
    (t / "sshd.d").mkdir()
    for name, body in (("sshd", f"exit {0 if sshd_ok else 1}"), ("systemctl", f'echo "$*" >> {t}/systemctl.log')):
        (t / "bin" / name).write_text("#!/bin/sh\n" + body + "\n")
        (t / "bin" / name).chmod(0o755)
    if prev is not None:
        (t / "sshd.d" / "00-scalp-hardening.conf").write_text(prev)
    (t / "keys").write_text("ssh-ed25519 AAAAC3Nz test\n" if key else "")
    script = ("set -euo pipefail\nok() { echo \"OK $*\"; }\nwarn() { echo \"WARN $*\"; }\n"
              + SSH_BLOCK + "\necho END\n")
    env = dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"], SCALP_SSHD_DIR=str(t / "sshd.d"),
               SCALP_SSH_KEY_FILES=str(t / "keys"))
    r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    conf = t / "sshd.d" / "00-scalp-hardening.conf"
    log = (t / "systemctl.log").read_text() if (t / "systemctl.log").exists() else ""
    return r, (conf.read_text() if conf.exists() else None), log


OLD_CONF = "# hand-made\nPasswordAuthentication no\nPermitRootLogin prohibit-password\n"
r, conf, log = run_ssh_block(prev=OLD_CONF, sshd_ok=False)
check("TC-VPS-0016 installer: when `sshd -t` fails, the hardening file that was there before is put back "
      "unchanged (not deleted, so cloud-init's PasswordAuthentication yes cannot win), SSH is not reloaded",
      r.returncode == 0 and "END" in r.stdout and conf == OLD_CONF and "reload" not in log
      and "put the previous" in r.stdout, (r.returncode, r.stdout, r.stderr, conf, log))

r, conf, log = run_ssh_block(prev=None, sshd_ok=False)
check("TC-VPS-0017 installer: when `sshd -t` fails and there was no hardening file, the new one is removed and SSH is not reloaded",
      r.returncode == 0 and "END" in r.stdout and conf is None and "reload" not in log
      and "left SSH unchanged" in r.stdout, (r.returncode, r.stdout, r.stderr, conf, log))

r, conf, log = run_ssh_block(prev=OLD_CONF, sshd_ok=True)
check("TC-VPS-0018 installer: when `sshd -t` passes, the key-only file is written and SSH reloaded",
      r.returncode == 0 and conf is not None and "PasswordAuthentication no" in conf
      and "KbdInteractiveAuthentication no" in conf and "reload ssh" in log and "OK SSH: keys only" in r.stdout,
      (r.returncode, r.stdout, r.stderr, conf, log))

r, conf, log = run_ssh_block(prev=OLD_CONF, sshd_ok=True, key=False)
check("TC-VPS-0019 installer: with no SSH key installed, SSH settings are left alone and it warns",
      r.returncode == 0 and conf == OLD_CONF and log == "" and "password login left ON" in r.stdout,
      (r.returncode, r.stdout, r.stderr, conf, log))


# ── KITE_IPV4_20261215 (DEF-174): the installer's IPv4-preference block, run on a temp gai.conf ──
GAI_BLOCK = SSH_SRC[SSH_SRC.index("  # >>> ipv4-preference"):SSH_SRC.index("  # <<< ipv4-preference")]


def run_gai_block(prev):
    t = Path(tempfile.mkdtemp(prefix="vps_gai_"))
    gai = t / "gai.conf"
    if prev is not None:
        gai.write_text(prev)
    script = "set -euo pipefail\nok() { echo \"OK $*\"; }\nwarn() { echo \"WARN $*\"; }\n" + GAI_BLOCK + "\necho END\n"
    r = subprocess.run(["bash", "-c", script], env=dict(os.environ, SCALP_GAI_CONF=str(gai)), capture_output=True, text=True)
    return r, (gai.read_text() if gai.exists() else None), (gai.parent / "gai.conf.bak-KITE_IPV4_20261215").exists()


r20, conf20, bak20 = run_gai_block("#\n# Configuration for getaddrinfo(3).\n#precedence ::ffff:0:0/96  100\n")
check("TC-VPS-0020 installer: on a stock gai.conf (the IPv4 line only as a comment) it appends `precedence ::ffff:0:0/96  100` "
      "with the KITE_IPV4 note, keeps a backup, and says Kite's whitelist holds the IPv4",
      r20.returncode == 0 and "END" in r20.stdout and conf20.rstrip().endswith("precedence ::ffff:0:0/96  100")
      and conf20.startswith("#\n# Configuration for getaddrinfo(3).\n") and "KITE_IPV4_20261215" in conf20 and bak20
      and "IPv4 preferred for outbound connections" in r20.stdout, (r20.returncode, r20.stdout, r20.stderr, conf20))
r21, conf21, bak21 = run_gai_block(conf20)
check("TC-VPS-0021 installer: run again on a file that already has the line, it changes nothing and reports 'already set'",
      r21.returncode == 0 and conf21 == conf20 and not bak21 and "already set" in r21.stdout, (r21.returncode, r21.stdout))
r22, conf22, bak22 = run_gai_block(None)
check("TC-VPS-0022 installer: with no gai.conf at all, the file is created with the line and no backup is made",
      r22.returncode == 0 and conf22 is not None and "precedence ::ffff:0:0/96  100" in conf22 and not bak22, (r22.returncode, r22.stdout))


# ── VPS_ONBOARD_FLAGS_20261215 (TD-230): --ts-authkey / --hostname / --license-key ──
TS_BLOCK = SSH_SRC[SSH_SRC.index("  # >>> tailscale-signin"):SSH_SRC.index("  # <<< tailscale-signin")]
LIC_BLOCK = SSH_SRC[SSH_SRC.index("# >>> license-activate"):SSH_SRC.index("# <<< license-activate")]
PRELUDE = ("set -euo pipefail\nok() { echo \"OK $*\"; }\nwarn() { echo \"WARN $*\"; }\nsay() { echo \"== $*\"; }\n"
           "die() { echo \"DIE $*\" >&2; exit 1; }\n")


def stub(t, name, body):
    (t / "bin" / name).write_text("#!/bin/sh\n" + body + "\n")
    (t / "bin" / name).chmod(0o755)


def run_ts_block(signed_in, authkey="", hostname="", up_rc=0):
    t = Path(tempfile.mkdtemp(prefix="vps_ts_"))
    (t / "bin").mkdir()
    stub(t, "tailscale", f'echo "$*" >> {t}/ts.log\ncase "$1" in status) exit {0 if signed_in else 1} ;; up) exit {up_rc} ;; esac\nexit 0')
    script = PRELUDE + f'TS_AUTHKEY="{authkey}"\nTS_HOSTNAME="{hostname}"\n' + TS_BLOCK + "\necho END\n"
    r = subprocess.run(["bash", "-c", script], env=dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"]),
                       capture_output=True, text=True)
    log = (t / "ts.log").read_text() if (t / "ts.log").exists() else ""
    return r, log


r23, log23 = run_ts_block(False, authkey="tskey-auth-abc", hostname="scalp-ravi")
check("TC-VPS-0023 installer: signed out + --ts-authkey + --hostname -> `tailscale up --authkey=… --hostname=…` (no link to open), "
      "reports the sign-in, no `tailscale set`",
      r23.returncode == 0 and "up --authkey=tskey-auth-abc --hostname=scalp-ravi" in log23 and "set " not in log23
      and "signed in to the tailnet with the auth key as scalp-ravi" in r23.stdout and "open the link" not in r23.stdout,
      (r23.returncode, r23.stdout, r23.stderr, log23))
r24, log24 = run_ts_block(True, hostname="scalp-ravi")
check("TC-VPS-0024 installer: already signed in + --hostname -> only `tailscale set --hostname=…`, no `tailscale up`",
      r24.returncode == 0 and "set --hostname=scalp-ravi" in log24 and "up" not in log24.replace("status", "")
      and "machine name set to scalp-ravi" in r24.stdout, (r24.returncode, r24.stdout, log24))
r25, log25 = run_ts_block(False)
check("TC-VPS-0025 installer: signed out with no auth key -> the interactive `tailscale up` with the 'open the link' message, as before",
      r25.returncode == 0 and log25.strip().splitlines()[-1] == "up" and "open the link below" in r25.stdout, (r25.returncode, r25.stdout, log25))
r26, log26 = run_ts_block(False, authkey="tskey-auth-old", up_rc=1)
check("TC-VPS-0026 installer: a refused auth key stops the install with a message naming the key (expired or used)",
      r26.returncode == 1 and "auth key failed" in r26.stderr and "END" not in r26.stdout, (r26.returncode, r26.stdout, r26.stderr))


def run_lic_block(key="SCLP-AAAA-BBBB-CCCC", cur_key=None, token=False, answer='{"status":"ok","message":"Activated"}',
                  curl_rc=0, healthy=True):
    t = Path(tempfile.mkdtemp(prefix="vps_lic_"))
    (t / "bin").mkdir()
    lic = t / ".scalp-app" / "license"
    lic.mkdir(parents=True)
    if cur_key is not None:
        (lic / "license_key.txt").write_text(cur_key)
    if token:
        (lic / "token.jwt").write_text("x.y.z")
    stub(t, "curl", f'echo "$*" >> {t}/curl.log\n[ {curl_rc} -eq 0 ] || exit {curl_rc}\nprintf %s \'{answer}\'')
    stub(t, "systemctl", f'echo "$*" >> {t}/systemctl.log')
    stub(t, "runuser", f'echo "$*" >> {t}/runuser.log\nexit {0 if healthy else 1}')
    script = PRELUDE + f'HOME_DIR="{t}"\nAPP_USER=scalp\nPORT=47321\nCUR=12.0.72\nLICENSE_KEY="{key}"\n' + LIC_BLOCK + "\necho END\n"
    r = subprocess.run(["bash", "-c", script], env=dict(os.environ, PATH=f"{t}/bin:" + os.environ["PATH"]),
                       capture_output=True, text=True)
    rd = lambda n: (t / n).read_text() if (t / n).exists() else ""   # noqa: E731
    return r, rd("curl.log"), rd("systemctl.log"), rd("runuser.log")


r27, c27, s27, u27 = run_lic_block()
check("TC-VPS-0027 installer: --license-key on a fresh server -> POST /system/license/activate with the key through the running "
      "app, then one `systemctl restart scalp.service` and a wait-healthy; reports 'healthy and licensed'",
      r27.returncode == 0 and "END" in r27.stdout and 'http://127.0.0.1:47321/system/license/activate' in c27
      and '{"key":"SCLP-AAAA-BBBB-CCCC"}' in c27 and s27.strip() == "restart scalp.service"
      and "wait-healthy --version 12.0.72" in u27 and "healthy and licensed on v12.0.72" in r27.stdout,
      (r27.returncode, r27.stdout, r27.stderr, c27, s27, u27))
r28, c28, s28, u28 = run_lic_block(cur_key="SCLP-AAAA-BBBB-CCCC", token=True)
check("TC-VPS-0028 installer: run again with the same key already activated (key file + token) -> no activate call, no restart, "
      "'already activated'",
      r28.returncode == 0 and c28 == "" and s28 == "" and "already activated" in r28.stdout, (r28.returncode, r28.stdout, c28, s28))
r29, c29, s29, u29 = run_lic_block(answer='{"status":"revoked","message":"License revoked"}')
check("TC-VPS-0029 installer: a denied activation -> no restart, the install still finishes, the warning carries the server's "
      "status and message",
      r29.returncode == 0 and "END" in r29.stdout and s29 == "" and "licence NOT activated (revoked: License revoked)" in r29.stdout,
      (r29.returncode, r29.stdout, s29))
r30, c30, s30, u30 = run_lic_block(curl_rc=7)
check("TC-VPS-0030 installer: the app not answering the activate call -> no restart, warning says the app did not answer",
      r30.returncode == 0 and s30 == "" and "the app did not answer" in r30.stdout, (r30.returncode, r30.stdout, r30.stderr))
r31, c31, s31, u31 = run_lic_block(cur_key="SCLP-AAAA-BBBB-CCCC", token=False)
check("TC-VPS-0031 installer: a key file with no token (written but never activated) is activated again, not treated as done",
      r31.returncode == 0 and "/system/license/activate" in c31 and "restart scalp.service" in s31, (r31.returncode, c31, s31))
HELP = "\n".join(SSH_SRC.splitlines()[1:30])
check("TC-VPS-0032 installer: the three flags are parsed and shown by --help with the other options",
      all(f"{o}) {v}=\"$2\"; shift 2 ;;" in SSH_SRC for o, v in (("--ts-authkey", "TS_AUTHKEY"), ("--hostname", "TS_HOSTNAME"), ("--license-key", "LICENSE_KEY")))
      and "sed -n '2,30p'" in SSH_SRC and all(o in HELP for o in ("--ts-authkey", "--hostname", "--license-key", "--uninstall"))
      and "grep -qE '^SCLP(-[A-Z0-9]{4}){3}$'" in SSH_SRC, HELP)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
