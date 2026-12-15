"""UI_ROLES_20261215 — the server's admin/standard rule (TD-233 follow-up).

Admin users see everything; every other user is standard and gets a limited view. The server decides it from the
signed licence alone (license_state.ui_level), so a phone over Tailscale, a browser on the computer and the desktop
window all get the same answer. These checks keep it that way.
    cd backend && PYTHONPATH=. python3 app/license/test_ui_level_rule.py
"""
import inspect
import pathlib
import re
import sys

from app.license import license_state as L

FAILS = []


def check(tc, cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + f"{tc}  {msg}")
    if not cond:
        FAILS.append(tc)


def level(status, ents):
    L.LICENSE_STATUS, L.ENTITLEMENTS = status, ents
    return L.ui_level()


S = L.LicenseStatus
check("TC-PHONE-0007", all([
    level(S.VALID, {"ui_level": "admin"}) == "admin",
    level(S.GRACE, {"ui_level": "admin"}) == "admin",
    level(S.VALID, {"ui_level": "standard"}) == "standard",
    level(S.VALID, {}) == "standard",
    level(S.EXPIRED, {"ui_level": "admin"}) == "standard",
    level(S.UNACTIVATED, {}) == "standard",
    level(S.INVALID, {"ui_level": "admin"}) == "standard",
]), "admin only for a usable licence that says admin; anything else is standard")

APP = pathlib.Path(__file__).resolve().parents[1]
src = [p for p in APP.rglob("*.py") if not p.name.startswith("test_") and ".bak" not in p.name]
writers = [str(p.relative_to(APP)) for p in src
           if re.search(r"license_state\.(ENTITLEMENTS|ui_level)\s*=(?!=)", p.read_text(encoding="utf-8", errors="ignore"))]
check("TC-PHONE-0008", inspect.signature(L.ui_level).parameters == {} and writers == ["license/license_client.py"],
      f"ui_level() takes nothing from a request, and only the licence client sets it ({writers})")

FG = (APP / "utils" / "funnel_guard.py").read_text(encoding="utf-8")
check("TC-PHONE-0009", "license_state" not in FG and "ui_level" not in FG,
      "the Tailscale/Funnel guard only blocks requests; it never changes who sees what")

print(f"\n{'FAIL' if FAILS else 'OK'}: {3 - len(FAILS)}/3 checks")
sys.exit(1 if FAILS else 0)
