# backend/app/api/test_update_pin_app.py
# ── UPDATE_PIN_20261208 ── (TD-173) TC-PIN-0101…0104
# The app's updaters install the Min App Ver release: the VPS route asks the
# licence server (GET /update/linux/x86_64/<current>) instead of GitHub's
# "latest", and the desktop updater endpoint (tauri.conf.json) is that same
# licence-server URL. Hermetic: temp HOME, the licence client is a stub.
#
#   cd backend && HOME=$(mktemp -d) python3 app/api/test_update_pin_app.py
import json
import os
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))
os.environ["HOME"] = tempfile.mkdtemp(prefix="pin_app_home_")
os.environ["SCALP_TEST_MODE"] = "1"
os.environ["SCALP_APP_VERSION"] = "12.0.52"
os.environ["SCALP_SUPERVISED"] = "systemd"

CALLS = []
SERVER = {"code": 200, "body": {"version": "12.0.53"}}


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def license_request(method, path, **kw):
    CALLS.append((method, path))
    return Resp(SERVER["code"], SERVER["body"])


LC = types.ModuleType("app.license.license_client")
LC.license_request = license_request
sys.modules["app.license.license_client"] = LC
import app.license as _lic_pkg                    # noqa: E402
_lic_pkg.license_client = LC

import app.api.vps_update_routes as V             # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


def reset(code, body=None):
    V._latest.update(at=0.0, version=None, error=None)
    SERVER.update(code=code, body=body)
    CALLS.clear()


reset(200, {"version": "12.0.53", "url": "u", "signature": "s"})
snap = V.snapshot()
check("TC-PIN-0101 on a VPS the offered version comes from the licence server's pinned answer "
      "(GET /update/linux/x86_64/12.0.52), not GitHub's latest",
      CALLS == [("GET", "/update/linux/x86_64/12.0.52")] and snap["latest_version"] == "12.0.53"
      and snap["update_available"] is True, (CALLS, snap))

reset(204)
s204 = V.snapshot()
reset(404, {"detail": "Not Found"})
s404 = V.snapshot()
check("TC-PIN-0102 204 (not below Min App Ver) or a licence server from before the pin (404): no update offered",
      s204["latest_version"] is None and s204["update_available"] is False
      and s404["latest_version"] is None and s404["update_available"] is False, (s204, s404))

reset(204)
c_none, b_none = V.request_install({"confirm": "UPDATE"})
reset(200, {"version": "12.0.53"})
c_pin, b_pin = V.request_install({"confirm": "UPDATE"})
req = json.loads((V.vps_dir() / "update-request.json").read_text())
(V.vps_dir() / "update-request.json").unlink()
check("TC-PIN-0103 an install request without a version installs the offered (Min App Ver) version, never "
      "'latest'; with nothing offered it is refused (409)",
      c_none == 409 and c_pin == 202 and req.get("version") == "12.0.53", (c_none, b_none, c_pin, req))

conf = json.loads((BACKEND.parent / "desktop" / "src-tauri" / "tauri.conf.json").read_text())
eps = conf["plugins"]["updater"]["endpoints"] if "plugins" in conf else conf["tauri"]["updater"]["endpoints"]
check("TC-PIN-0104 the desktop updater asks only the licence server's pinned endpoint "
      "(…/update/{{target}}/{{arch}}/{{current_version}}), never GitHub's latest",
      eps == ["https://139-59-8-202.sslip.io:8443/update/{{target}}/{{arch}}/{{current_version}}"], eps)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
