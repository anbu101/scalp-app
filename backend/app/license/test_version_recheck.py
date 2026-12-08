# backend/app/license/test_version_recheck.py
# ── MIN_VERSION_RECHECK_20261208 ── (DEF-143) TC-VER-0001…0006
# The update banner's Min App Ver check runs at start-up AND every 15 minutes,
# so raising Min App Ver on the licence server reaches an app that is already
# running. Hermetic: temp HOME, the licence server is a stub.
#
#   cd backend && HOME=$(mktemp -d) python3 app/license/test_version_recheck.py
import asyncio
import os
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))
os.environ["HOME"] = tempfile.mkdtemp(prefix="vrecheck_home_")
os.environ["SCALP_TEST_MODE"] = "1"
os.environ["SCALP_APP_VERSION"] = "12.0.52"

import app.event_bus.audit_logger as AL           # noqa: E402
AUDIT = []
AL.write_audit_log = lambda m: AUDIT.append(m)

# the licence client is replaced whole (hermetic; no PyJWT needed)
SERVER = {"min": "12.0.49", "down": False, "calls": 0}


class Resp:
    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


def license_request(method, path, **kw):
    SERVER["calls"] += 1
    if SERVER["down"]:
        raise OSError("licence server unreachable")
    assert path == "/min_version"
    return Resp({"min_version": SERVER["min"]})


LC = types.ModuleType("app.license.license_client")
LC.license_request = license_request
sys.modules["app.license.license_client"] = LC
import app.license as _lic_pkg                    # noqa: E402
_lic_pkg.license_client = LC

from app.license import version_check as VC       # noqa: E402
VC.write_audit_log = lambda m: AUDIT.append(m)
S = VC.version_state

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


def reset():
    S.UPDATE_AVAILABLE, S.MIN_VERSION, S.CURRENT_VERSION, S.MESSAGE = False, None, None, ""
    VC._RECHECK.update(answered=False, failing=False, advised=None)
    SERVER.update(min="12.0.49", down=False, calls=0)
    AUDIT.clear()


# ── 0001: the DEF-143 scenario, through the real loop ──────────────────
reset()


async def scenario():
    task = asyncio.create_task(VC.recheck_loop(interval_s=0.05))
    await asyncio.sleep(0.02)
    before = (S.UPDATE_AVAILABLE, S.MIN_VERSION)
    SERVER["min"] = "12.0.53"                      # Anbu raises Min App Ver while the app runs
    await asyncio.sleep(0.15)
    after = (S.UPDATE_AVAILABLE, S.MIN_VERSION)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    return before, after


before, after = asyncio.run(scenario())
check("TC-VER-0001 Min App Ver raised on the licence server while the app runs (12.0.49 → 12.0.53, app on "
      "12.0.52): the next re-check sets update_available, without a restart (DEF-143)",
      before == (False, "12.0.49") and after == (True, "12.0.53") and SERVER["calls"] >= 2, (before, after))

# ── 0002: start-up behaviour unchanged ─────────────────────────────────
reset()
SERVER["min"] = "12.0.53"
VC.check_for_update()
up = (S.UPDATE_AVAILABLE, S.CURRENT_VERSION, "v12.0.52" in S.MESSAGE)
reset()
SERVER["min"] = "12.0.52"
VC.check_for_update()
same = S.UPDATE_AVAILABLE
check("TC-VER-0002 at start-up: below Min App Ver → update_available with a message; equal → none",
      up == (True, "12.0.52", True) and same is False, (up, same))

# ── 0003 / 0004: failures ──────────────────────────────────────────────
reset()
SERVER["down"] = True
VC.check_for_update()
first_fail = S.UPDATE_AVAILABLE
check("TC-VER-0003 licence server unreachable before any answer: no update shown (fail-open, as before)",
      first_fail is False and any("skipped" in a for a in AUDIT), (first_fail, AUDIT))

reset()
SERVER["min"] = "12.0.53"
VC.check_for_update()
SERVER["down"] = True
VC.check_for_update()
VC.check_for_update()
kept = (S.UPDATE_AVAILABLE, S.MIN_VERSION)
n_skip = sum("skipped" in a for a in AUDIT)
SERVER["down"] = False
SERVER["min"] = "12.0.49"
VC.check_for_update()
lowered = S.UPDATE_AVAILABLE
check("TC-VER-0004 a re-check that fails keeps the last good answer (banner does not blink offline), logs the "
      "outage once; Min App Ver lowered again → the banner goes",
      kept == (True, "12.0.53") and n_skip == 1 and lowered is False, (kept, n_skip, lowered))

# ── 0005: log noise ────────────────────────────────────────────────────
reset()
SERVER["min"] = "12.0.53"
for _ in range(4):
    VC.check_for_update()
n_adv = sum("Update advised" in a for a in AUDIT)
SERVER["min"] = "12.0.54"
VC.check_for_update()
n_adv2 = sum("Update advised" in a for a in AUDIT)
check("TC-VER-0005 'Update advised' is logged once per Min App Ver, not on every 15-minute re-check",
      n_adv == 1 and n_adv2 == 2, (n_adv, n_adv2))

# ── 0006: wiring ───────────────────────────────────────────────────────
src = (BACKEND / "app" / "api_server.py").read_text()
check("TC-VER-0006 api_server runs the re-check loop as a perpetual task every 15 minutes (was one-shot)",
      "_supervise(asyncio.create_task(version_check.recheck_loop())" in src
      and "asyncio.to_thread(version_check.check_for_update)" not in src and VC.RECHECK_S == 900)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
