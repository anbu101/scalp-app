# backend/app/api/test_vps_update_routes.py
# ── VPS_UPDATER_20261208 ── (TD-171) TC-VPS-0101…0108
# ── VERSION_STAMP_20261208 ── (DEF-142) TC-VPS-0111…0112 /status and the boot banner version
# GET /api/vps/update, POST /api/vps/update/install and Restart App under
# systemd. Hermetic: HOME is a temp folder, the GitHub manifest fetch and the
# restart launcher / exit are replaced by recorders.
#
#   cd backend && HOME=$(mktemp -d) python3 app/api/test_vps_update_routes.py
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))
os.environ["HOME"] = tempfile.mkdtemp(prefix="vpsroutes_home_")
os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ["SCALP_APP_VERSION"] = "12.0.50"
os.environ.pop("SCALP_SUPERVISED", None)

import app.api.vps_update_routes as V          # noqa: E402
import app.api.system_restart_routes as R      # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


fetches = []


def manifest(version):
    def f():
        fetches.append(version)
        if isinstance(version, Exception):
            raise version
        return {"version": version, "platforms": {}}
    return f


def reset_cache():
    V._latest.update(at=0.0, version=None, error=None)


VPS = Path(os.environ["HOME"]) / ".scalp-app" / "vps"

# ── 0101: not a VPS ─────────────────────────────────────────────────
V._fetch_manifest = manifest("12.0.51")
snap = V.snapshot()
code, body = V.request_install({"confirm": "UPDATE"})
check("TC-VPS-0101 without SCALP_SUPERVISED=systemd (desktop app) the update route is off: "
      "GET says supervised false, install answers 404, GitHub is not asked",
      snap == {"supervised": False} and code == 404 and not fetches and not VPS.exists(), (snap, code, body))

os.environ["SCALP_SUPERVISED"] = "systemd"

# ── 0102: newer release shown ───────────────────────────────────────
reset_cache()
snap = V.snapshot()
check("TC-VPS-0102 on the VPS, GET shows this server's version, the latest Linux release and update_available",
      snap.get("supervised") is True and snap.get("current_version") == "12.0.50"
      and snap.get("latest_version") == "12.0.51" and snap.get("update_available") is True
      and snap.get("status") == {} and snap.get("requested") is False, snap)

reset_cache()
V._fetch_manifest = manifest("12.0.50")
same = V.snapshot().get("update_available")
reset_cache()
V._fetch_manifest = manifest("12.0.9")
older = V.snapshot().get("update_available")
check("TC-VPS-0103 the same or an older release (12.0.50, 12.0.9 — compared as numbers) is not an update",
      same is False and older is False)

# ── 0104: cache and fetch errors ────────────────────────────────────
reset_cache()
V._fetch_manifest = manifest("12.0.51")
V.latest_version()
n = len(fetches)
V.latest_version()
cached = len(fetches) == n
V._latest["at"] = 0.0
V._fetch_manifest = manifest(RuntimeError("offline"))
kept = V.latest_version()
check("TC-VPS-0104 the latest version is fetched at most every 15 minutes; when GitHub fails the last good answer stays",
      cached and kept == "12.0.51" and V._latest.get("error") == "offline", V._latest)

# ── 0105: install request validation ────────────────────────────────
c1, _ = V.request_install(None)
c2, _ = V.request_install({"confirm": "yes"})
c3, _ = V.request_install({"confirm": "UPDATE", "version": "12.0.x; rm -rf /"})
check("TC-VPS-0105 install needs {confirm: UPDATE} and a plain version number; anything else is 400 and writes nothing",
      (c1, c2, c3) == (400, 400, 400) and not (VPS / "update-request.json").exists())

# ── 0106: request written; second request refused ───────────────────
V._fetch_manifest = manifest("12.0.51")   # ── MIN_VER_GUARD_20261219 ── the licence server answers again (0104 left it failing)
code, body = V.request_install({"confirm": "UPDATE", "version": "v12.0.51"})
req = json.loads((VPS / "update-request.json").read_text()) if (VPS / "update-request.json").exists() else {}
code2, _ = V.request_install({"confirm": "UPDATE"})
check("TC-VPS-0106 a confirmed install writes update-request.json (version 12.0.51, from 12.0.50) and answers 202; "
      "a second one while it is pending is 409",
      code == 202 and req.get("version") == "12.0.51" and req.get("from_version") == "12.0.50"
      and code2 == 409 and V.snapshot().get("requested") is True, (code, req, code2))
(VPS / "update-request.json").unlink()

# ── 0107: running / stale status ────────────────────────────────────
st = VPS / "update-status.json"
st.write_text(json.dumps({"state": "installing", "message": "Installing…"}))
code_running, _ = V.request_install({"confirm": "UPDATE"})
shown = V.snapshot()["status"].get("state")
old = time.time() - 2 * 3600
os.utime(st, (old, old))
stale = V.snapshot()["status"]
code_after, _ = V.request_install({"confirm": "UPDATE"})
check("TC-VPS-0107 while the updater reports a running step, install is 409; a 'running' status over an hour old "
      "shows as failed and a new update may start",
      code_running == 409 and shown == "installing" and stale.get("state") == "failed" and code_after == 202,
      (code_running, shown, stale, code_after))
(VPS / "update-request.json").unlink()

# ── 0113: MIN_VER_GUARD_20261219 (DEF-224) an install never falls back to an earlier answer ──
reset_cache()
V._fetch_manifest = manifest("12.0.97")
V.latest_version()                                   # a good answer, cached
V._fetch_manifest = manifest(RuntimeError("release v12.100 manifest unavailable (OSError: 404 Not Found)"))
code113, body113 = V.request_install({"confirm": "UPDATE"})
banner113 = V.latest_version()
import app.license.license_client as _LC   # noqa: E402


class _R503:
    status_code = 503

    def json(self):
        return {"error": "release v12.100 manifest unavailable (OSError: 404 Not Found)"}


_orig_lr = _LC.license_request
_LC.license_request = lambda *a, **k: _R503()
try:
    V._default_fetch_manifest()
    why113 = ""
except Exception as e:
    why113 = str(e)
_LC.license_request = _orig_lr
V._fetch_manifest = manifest("12.0.51")
check("TC-VPS-0113 Update with no version named asks the licence server afresh; when it cannot answer (Min App Ver "
      "names a release that does not exist) the install is refused (503) with the server's reason and writes nothing, "
      "never installing an earlier answer (12.0.97); the banner still shows the last good one",
      code113 == 503 and "12.100" in body113.get("error", "") and not (VPS / "update-request.json").exists()
      and banner113 == "12.0.97" and "12.100" in why113, (code113, body113, banner113, why113))

# ── 0108: Restart App under systemd ─────────────────────────────────
spawned, exits = [], []
R._popen = lambda *a, **k: spawned.append(a) or type("P", (), {"pid": 1})()
R._schedule_exit = lambda d: exits.append(d)
R._restarting["on"] = False
code, body = R.request_restart({"confirm": "RESTART"})
sysd = (code == 200 and body.get("launcher_pid") is None and not spawned and exits == [R.EXIT_DELAY_S])
os.environ.pop("SCALP_SUPERVISED")
R._restarting["on"] = False
code2, body2 = R.request_restart({"confirm": "RESTART"})
check("TC-VPS-0108 Restart App under systemd only exits (systemd starts it again, no second copy); "
      "without systemd it still starts the relauncher",
      sysd and code2 == 200 and len(spawned) == 1 and body2.get("launcher_pid") == 1, (code, body, spawned, exits))

src = (BACKEND / "app" / "api_server.py").read_text()
check("TC-VPS-0109 the update routes are registered in api_server.py",
      "from app.api.vps_update_routes import router as vps_update_router" in src
      and "app.include_router(vps_update_router)" in src)

# ── 0110: a source run reads its own version (DEF-139) ───────────────
from app.license import version_check as VC      # noqa: E402
os.environ.pop("SCALP_APP_VERSION", None)
stamp = (BACKEND / "app" / "version_stamp.txt").read_text().strip()
got = VC._read_current_version()
os.environ["SCALP_APP_VERSION"] = "12.0.50"
check("TC-VPS-0110 run from source (as on a VPS), the app reads its version from backend/app/version_stamp.txt",
      bool(stamp) and got == stamp, (got, stamp))

# ── 0111 / 0112: /status and the boot banner read the build stamp too (DEF-142) ──
from app.utils import version as UV                # noqa: E402
os.environ.pop("SCALP_APP_VERSION", None)
os.environ.pop("SCALP_VERSION", None)
UV.VERSION_FILE = Path(os.environ["HOME"]) / ".scalp-app" / "VERSION"
UV.VERSION_FILE.parent.mkdir(parents=True, exist_ok=True)
UV.VERSION_FILE.write_text("app = scalp-app\nversion = unknown\n")   # what every machine had
# as on a VPS or in a bundle: no desktop/src-tauri/tauri.conf.json anywhere near the module
real_file = UV.__file__
UV.__file__ = str(Path(tempfile.mkdtemp(prefix="no_tauri_")) / "a" / "b" / "c" / "version.py")
UV.write_version_file()
got_file = UV.get_version().get("version")
from app.api import status_routes as SR            # noqa: E402
got_status = SR.get_status()["version"]["version"]
UV.__file__ = real_file
check("TC-VPS-0111 at startup ~/.scalp-app/VERSION is rewritten with the build stamp, so /status (and the "
      "boot banner) show this build's version, not \"unknown\"",
      got_file == stamp and got_status == stamp, (got_file, got_status, stamp))

conf_v = json.loads((BACKEND.parent / "desktop" / "src-tauri" / "tauri.conf.json").read_text())["version"]
os.environ["SCALP_VERSION"] = "9.9.9"
env_first = UV._read_tauri_version()
os.environ.pop("SCALP_VERSION")
real_reader = VC._read_current_version
VC._read_current_version = lambda: None
no_stamp = UV._read_tauri_version()
VC._read_current_version = real_reader
os.environ["SCALP_APP_VERSION"] = "12.0.50"
check("TC-VPS-0112 SCALP_VERSION still wins; with no stamp it falls back to tauri.conf.json as before",
      env_first == "9.9.9" and no_stamp == conf_v, (env_first, no_stamp, conf_v))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
