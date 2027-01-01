"""
── ATTRS_PIN_20270101 ── (DEF-430) Packages the packed app cannot start without, whatever is newest on the day of a build.
Run: python3 scripts/run_suites.py scripts/test_build_pins.py
"""
import os
import re
import sys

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
print(f"{2 - len(FAILS)} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
