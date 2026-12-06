#!/usr/bin/env python3
# scripts/test_check_import_targets.py — ── TRACK_BT_TOOLS_20261206 ── (DEF-135, TD-161) TC-IMPORT-0001…0006
#
# Checks of scripts/check_import_targets.py (the CI / build gate: every app.* module that
# tracked backend code imports is itself in git) in throw-away git repos — never this repo.
#   python3 scripts/test_check_import_targets.py      (stdlib; exit 1 on a failure)
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "scripts", "check_import_targets.py")
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
ENV["HOME"] = tempfile.mkdtemp(prefix="impgate_home_")
F = 0


def chk(tc, msg, ok, info=""):
    global F
    print(("  ok   " if ok else "  FAIL ") + f"{tc} {msg}" + ("" if ok else f"  -> {str(info)[:600]}"))
    F += 0 if ok else 1


def git(d, *a):
    return subprocess.run(["git", *a], cwd=d, env=ENV, capture_output=True, text=True)


def put(d, rel, text):
    p = os.path.join(d, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def run(d):
    r = subprocess.run([sys.executable, GATE, "--repo", d], env=ENV, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


LAZY = ("def load():\n    try:\n        from app.bt.tools.san import ensure\n    except Exception:\n"
        "        ensure = None\n    return ensure\n")

d = tempfile.mkdtemp(prefix="impgate_")
git(d, "init", "-q", "-b", "main")
put(d, ".gitignore", "tools/\n")
for rel in ("backend/app/__init__.py", "backend/app/bt/__init__.py", "backend/app/bt/data/__init__.py",
            "backend/app/bt/tools/__init__.py"):
    put(d, rel, "")
put(d, "backend/app/bt/tools/san.py", "def ensure():\n    return 1\n")
put(d, "backend/app/bt/data/src.py", LAZY)
git(d, "add", "-A")
git(d, "commit", "-qm", "base")

rc, out = run(d)
chk("TC-IMPORT-0001", "a lazy import (in a function, in try) of a module that .gitignore keeps out of git fails, "
    "naming the file and that it is on disk but not in git",
    rc == 1 and "backend/app/bt/data/src.py:3" in out and "backend/app/bt/tools/san.py is on disk but NOT in git" in out,
    out)

git(d, "add", "-f", "backend/app/bt/tools")
git(d, "commit", "-qm", "track tools")
rc, out = run(d)
chk("TC-IMPORT-0002", "once the module is tracked, the gate passes", rc == 0 and "is in git" in out, out)

put(d, "backend/app/bt/data/attr.py", "from app.bt.tools.san import ensure\nfrom app.bt import tools\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "attr")
rc, out = run(d)
chk("TC-IMPORT-0003", "`from app.x import name` where name is a function or a tracked subpackage is no finding",
    rc == 0, out)

shutil.rmtree(os.path.join(d, "backend/app/bt/tools"))
git(d, "rm", "-rq", "--cached", "backend/app/bt/tools")
git(d, "commit", "-qm", "drop tools")
rc, out = run(d)
chk("TC-IMPORT-0004", "a module in no checkout at all (as on CI when it was never committed) fails: 'no such module in git'",
    rc == 1 and "imports app.bt.tools.san: no such module in git" in out, out)

git(d, "rm", "-q", "backend/app/bt/data/src.py", "backend/app/bt/data/attr.py")
put(d, "backend/app/main.py", "from app.trading.slot_executor import SlotExecutor\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "legacy")
rc, out = run(d)
chk("TC-IMPORT-0005", "a legacy import on the known-missing baseline (main.py -> app.trading.slot_executor) is no finding",
    rc == 0, out)
put(d, "backend/app/bt/data/new.py", "from app.trading.slot_executor import SlotExecutor\n")
git(d, "add", "-A")
git(d, "commit", "-qm", "new")
rc, out = run(d)
chk("TC-IMPORT-0006", "…but the same missing module imported from any other file fails",
    rc == 1 and "backend/app/bt/data/new.py:1: imports app.trading.slot_executor" in out
    and "backend/app/main.py" not in out, out)

shutil.rmtree(d, ignore_errors=True)
shutil.rmtree(ENV["HOME"], ignore_errors=True)
print("\n" + ("ALL IMPORT-TARGET GATE CHECKS PASSED" if F == 0 else f"{F} FAILURES"))
sys.exit(1 if F else 0)
