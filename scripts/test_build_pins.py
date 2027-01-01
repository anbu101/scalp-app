"""
── ATTRS_PIN_20270101 ── (DEF-430) Packages the packed app cannot start without, whatever is newest on the day of a build.
── BUILD_PINS_20270101 ── (TD-440, DEF-431) Every package has one fixed version, the check that every build makes of it, and the start test.
Run: python3 scripts/run_suites.py scripts/test_build_pins.py
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


def check(tc, name, ok, got=""):
    print(("  PASS " if ok else "  FAIL ") + tc + " " + name + ("" if ok else f"  [{got}]"))
    if not ok:
        FAILS.append(tc)


pins = dict(re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)\s*$", read("backend/requirements.txt"), re.M))
check("TC-BUILD-0001", "attrs is fixed to one version below 26.2, where PyInstaller finds all of it", tuple(int(x) for x in pins.get("attrs", "99").split(".")[:2]) < (26, 2), pins.get("attrs"))
gate3 = read("desktop/build-scalp.sh").split("REQUIRED = [", 1)[1].split("]", 1)[0]
check("TC-BUILD-0002", "the Mac build stops when attr.validators is not in the packed backend", '"attr.validators"' in gate3)

# ── BUILD_PINS_20270101 ── the list and its check
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import check_build_pins as cbp  # noqa: E402

text = read("backend/requirements.txt")
reqs = cbp.read_list(text)
loose = [str(x) for x in reqs if cbp.version(x) is None]
check("TC-BUILD-0003", "every package has one fixed version (setuptools comes with Python), none is there twice, and pip takes ready wheels only",
      loose == ["setuptools<81"] and len({cbp.key(x.name) for x in reqs}) == len(reqs) and len(reqs) > 80 and "\n--only-binary :all:\n" in text, loose)


class Dist:
    def __init__(self, version, *requires):
        self.version, self.requires = version, list(requires)


def faults(lines, **there):
    def dist(name):
        if cbp.key(name) not in there:
            raise metadata.PackageNotFoundError(name)
        return there[cbp.key(name)]
    return cbp.installed_faults(cbp.read_list(lines), dist)[0]


got = faults("kite==5.0\n", kite=Dist("5.0", "twisted"), twisted=Dist("26.10", "attrs>=22", "setuptools"), attrs=Dist("26.2"), setuptools=Dist("65.5"))
check("TC-BUILD-0004", "a package that only came along with another one, without a fixed version, is named with the one that needs it",
      got == ["attrs 26.2 has no fixed version (needed by twisted)", "twisted 26.10 has no fixed version (needed by kite)"], got)
ALL = "web[fast]==1.0  # note\n# a comment\n--only-binary :all:\nLoop_X==2.0\nattrs==26.1\nwinonly==1.0 ; sys_platform == 'nowhere'\n"
WEB = Dist("1.0", "loop.x ; extra == 'fast'", "attrs", "typing ; extra == 'other'", "old ; python_version < '3'")
good = faults(ALL, web=WEB, attrs=Dist("26.1"), something=Dist("9"), **{"loop-x": Dist("2.0")})
bad = faults(ALL, web=WEB, attrs=Dist("26.2"))
check("TC-BUILD-0005", "the right versions pass, whatever else this Python holds; another version and a missing package are named, those of an extra too",
      good == [] and len(bad) == 2 and bad[0] == "attrs is 26.2, the list says 26.1" and bad[1].startswith("loop-x is not installed"), (good, bad))

arm_only = [f"bcrypt-5.1.0-cp39-abi3-{x}.whl" for x in ("macosx_11_0_arm64", "win_amd64", "manylinux_2_28_x86_64")]
everywhere = ["x-1-cp39-abi3-macosx_10_12_universal2.whl", "x-1-cp310-cp310-win_amd64.whl", "x-1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"]
new_only = [x.replace("cp39-abi3", "cp311-abi3").replace("cp310-cp310", "cp311-cp311") for x in everywhere]
one, no_win = cbp.read_list("x==1\ny==1 ; sys_platform != 'win32'\n")
gaps = [cbp.wheel_gaps(one, x) for x in (arm_only, everywhere, ["x-1-py3-none-any.whl"], ["x-1.tar.gz"], new_only)]
check("TC-BUILD-0006", "a version without a ready wheel for the Intel Mac is named for that platform only; a source package or wheels for a newer Python only, for all four",
      gaps == [["Mac Intel"], [], [], list(cbp.PLATFORMS), list(cbp.PLATFORMS)] and cbp.wheel_gaps(no_win, [x for x in everywhere if "win" not in x]) == [], gaps)

# ── the start test, with made-up backends
FAKE = """#!%s
import http.server, json, os, signal, sys, time
mode = os.path.basename(sys.argv[0])
out = os.path.dirname(os.path.abspath(sys.argv[0]))
open(out + "/seen", "w").write(json.dumps({"pid": os.getpid(), "env": dict(os.environ), "home": os.listdir(os.environ["HOME"])}))
if mode == "broken":
    sys.exit("No module named 'attr.validators'")
if mode == "silent":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(120)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404); self.end_headers(); self.wfile.write(b'{"status":"ok"}')
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["SCALP_PORT"])), H).serve_forever()
""" % sys.executable


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def start(mode, limit="30", busy=False):
    with tempfile.TemporaryDirectory(prefix="scalp_pins_test_") as d, socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        if busy:
            s.listen(1)
            threading.Thread(target=lambda: s.accept(), daemon=True).start()
        else:
            s.close()
        os.makedirs(d + "/t")
        with open(f"{d}/{mode}", "w") as f:
            f.write(FAKE)
        os.chmod(f"{d}/{mode}", 0o755)
        env = dict(os.environ, START_TEST_PORT=str(port), TMPDIR=d + "/t", SCALP_APP_HOME="/real/data", DB_PATH="/real/app.db")
        p = subprocess.run(["bash", os.path.join(ROOT, "scripts", "start_test.sh"), f"{d}/{mode}", limit], env=env, capture_output=True, text=True, timeout=60)
        seen = json.load(open(d + "/seen")) if os.path.exists(d + "/seen") else None
        return p.returncode, p.stdout + p.stderr, seen, port, os.listdir(d + "/t")


with ThreadPoolExecutor(4) as ex:
    ok, broken, silent, busy = [f.result() for f in (ex.submit(start, "ok"), ex.submit(start, "broken"), ex.submit(start, "silent", "3"), ex.submit(start, "ok", "30", True))]
env = (ok[2] or {}).get("env", {})
check("TC-BUILD-0007", "a backend that answers passes: empty home folder, own port, dead addresses for licence and Fleet, none of the shell's paths; then it is stopped and its folder removed",
      ok[0] == 0 and ok[2]["home"] == [] and env["HOME"] != os.environ.get("HOME") and env["SCALP_PORT"] == str(ok[3]) and env["SCALP_LICENSE_SERVER"] == env["SCALP_MONITOR_URL"] == "http://127.0.0.1:9"
      and not {"SCALP_APP_HOME", "DB_PATH"} & set(env) and gone(ok[2]["pid"]) and ok[4] == [], ok)
check("TC-BUILD-0008", "a backend that stops at its start fails at once, and its last words are shown",
      broken[0] == 1 and "stopped by itself" in broken[1] and "No module named 'attr.validators'" in broken[1] and broken[4] == [], broken)
check("TC-BUILD-0009", "a backend that never answers fails after the time given and is stopped, also when it does not listen to the first request",
      silent[0] == 1 and "within 3 seconds" in silent[1] and gone(silent[2]["pid"]) and silent[4] == [], silent)
check("TC-BUILD-0010", "when another program listens on the port the test fails and starts nothing",
      busy[0] == 1 and "in use" in busy[1] and busy[2] is None, busy)

# ── every build uses them
mac, flow = read("desktop/build-scalp.sh"), read(".github/workflows/build-release.yml")
order = [mac.find(x) for x in ("pip install -q -r requirements.txt", "scripts/check_build_pins.py\" || error", "pyinstaller scalp-backend.spec",
                               "scripts/start_test.sh\" \"$BACKEND_DEST/dist/scalp-backend/scalp-backend\" || error", "cp -R dist/scalp-backend/. ./", "npm run tauri build")]
jobs = {m: flow.split(f"\n  {m}:\n", 1)[1].split("\n  build-", 1)[0] for m in ("build-macos", "build-macos-intel", "build-windows", "build-linux")}
check("TC-BUILD-0011", "the Mac build checks the packages before it packs and starts the packed backend before it goes on, and stops at a fault; all four release jobs check the packages",
      -1 not in order and order == sorted(order) and all(0 < j.find("-r ") < j.find("scripts/check_build_pins.py") for j in jobs.values()), (order, [k for k, j in jobs.items() if "check_build_pins" not in j]))

npm = [p for p in (".github/workflows/build-release.yml", "desktop/build-scalp.sh", "desktop/build-scalp-intel.sh") if re.search(r"^\s*npm install", read(p), re.M) or "npm ci" not in read(p)]
locks = []
for d in ("frontend", "desktop"):
    pkg, lock = json.loads(read(d + "/package.json")), json.loads(read(d + "/package-lock.json"))["packages"]
    if any(pkg.get(k, {}) != lock[""].get(k, {}) for k in ("dependencies", "devDependencies")) or [k for k, v in lock.items() if k and not v.get("integrity")]:
        locks.append(d)
    clis = {k.rsplit("/", 1)[1] for k in lock if "@tauri-apps/cli-" in k}
    if not {"cli-darwin-arm64", "cli-darwin-x64", "cli-win32-x64-msvc", "cli-linux-x64-gnu"} <= clis:
        locks.append(d + " lacks a platform")
check("TC-BUILD-0012", "the builds install exactly the npm packages of the lock files, which fit package.json and hold the parts of all platforms", npm == [] and locks == [], (npm, locks))
total = len(set(re.findall(r'check\("(TC-BUILD-\d+)"', read("scripts/test_build_pins.py"))))
print(f"{total - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
