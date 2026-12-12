# backend/app/utils/test_tmp_guard.py — ── DISK_HYGIENE_20261212 ── (DEF-163) TC-UTIL-0049…0054
#
# A test run leaves no temp folder behind (backend/app/__init__.py _guard_tmp):
# every tempfile.mkdtemp / mkstemp made after `import app` is removed when the
# process ends, whatever the exit code. Never in the packaged app, never outside
# a test run, and SCALP_KEEP_TMP=1 keeps one run's files for a look.
#
# Each case starts a small probe with its own TMPDIR (so this suite's own files
# are never confused with the probe's) and checks what is left afterwards.
#
#   cd backend && python3 app/utils/test_tmp_guard.py
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


PROBE = r"""
import json, os, sys, tempfile
if os.environ.get("PROBE_FROZEN"):
    sys.frozen = True
import app
d = tempfile.mkdtemp(prefix="probe_dir_")
open(os.path.join(d, "pack.db"), "wb").write(b"x" * 1024)
fd, f = tempfile.mkstemp(prefix="probe_file_", suffix=".db")
os.write(fd, b"y"); os.close(fd)
with tempfile.TemporaryDirectory(prefix="probe_ctx_") as td:
    pass
# an atomic write: the temp name is replaced by the target, which must stay
fd2, tmp2 = tempfile.mkstemp(prefix="probe_atomic_", dir=os.environ["PROBE_OUT"])
os.write(fd2, b"final"); os.close(fd2)
target = os.path.join(os.environ["PROBE_OUT"], "config.json")
os.replace(tmp2, target)
print("PROBE" + json.dumps({"dir": d, "file": f, "ctx": td, "target": target}))
sys.exit(int(os.environ.get("PROBE_EXIT", "0")))
"""

ROOT = Path(tempfile.mkdtemp(prefix="tmp_guard_suite_"))


def probe(name, test_mode=True, extra=None):
    case = ROOT / name
    tmpdir, out = case / "tmp", case / "out"
    tmpdir.mkdir(parents=True)
    out.mkdir()
    script = case / ("test_probe.py" if test_mode else "probe.py")
    script.write_text(PROBE)
    env = {k: v for k, v in os.environ.items()
           if k not in ("SCALP_TEST_MODE", "SCALP_TEST_HOME", "SCALP_KEEP_TMP", "PYTEST_CURRENT_TEST")}
    env.update(PYTHONPATH=str(BACKEND), TMPDIR=str(tmpdir), PROBE_OUT=str(out), HOME=str(case / "home"),
               **(extra or {}))
    if test_mode:
        env["SCALP_TEST_MODE"] = "1"
    (case / "home").mkdir()
    r = subprocess.run([sys.executable, script.name], cwd=str(case), env=env, capture_output=True, text=True,
                       timeout=120)
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("PROBE")), None)
    info = json.loads(line[5:]) if line else None
    return info, r, sorted(p.name for p in tmpdir.iterdir())


print("TC-UTIL-0049 — a test run removes the temp folders and files it made")
info, r, left = probe("test_run")
check("TC-UTIL-0049", "probe ran", info is not None, r.stdout + r.stderr)
if info:
    check("TC-UTIL-0049", "mkdtemp folder gone", not os.path.exists(info["dir"]), left)
    check("TC-UTIL-0049", "mkstemp file gone", not os.path.exists(info["file"]), left)
    check("TC-UTIL-0049", "TemporaryDirectory gone (and no error from removing it twice)",
          not os.path.exists(info["ctx"]) and "Traceback" not in r.stderr, r.stderr)
    check("TC-UTIL-0049", "nothing of the probe's left in its TMPDIR", left == [], left)

print("TC-UTIL-0050 — a run that fails (non-zero exit) still cleans up")
info, r, left = probe("test_fail", extra={"PROBE_EXIT": "3"})
check("TC-UTIL-0050", "probe exited 3", r.returncode == 3, r.returncode)
check("TC-UTIL-0050", "nothing left", info is not None and left == [], left)

print("TC-UTIL-0051 — not a test run: tempfile is left alone")
info, r, left = probe("plain", test_mode=False)
check("TC-UTIL-0051", "probe ran", info is not None, r.stdout + r.stderr)
if info:
    check("TC-UTIL-0051", "folder and file kept", os.path.isdir(info["dir"]) and os.path.isfile(info["file"]), left)

print("TC-UTIL-0052 — the packaged app (sys.frozen) is never touched")
info, r, left = probe("test_frozen", extra={"PROBE_FROZEN": "1"})
check("TC-UTIL-0052", "folder and file kept", info is not None and os.path.isdir(info["dir"])
      and os.path.isfile(info["file"]), left)

print("TC-UTIL-0053 — SCALP_KEEP_TMP=1 keeps one run's files for a look")
info, r, left = probe("test_keep", extra={"SCALP_KEEP_TMP": "1"})
check("TC-UTIL-0053", "folder and file kept", info is not None and os.path.isdir(info["dir"])
      and os.path.isfile(info["file"]), left)

print("TC-UTIL-0054 — an atomic write through mkstemp + os.replace keeps its target")
info, r, left = probe("test_atomic")
check("TC-UTIL-0054", "replaced target stays with its content",
      info is not None and Path(info["target"]).read_bytes() == b"final", info)
check("TC-UTIL-0054", "no error at exit for the moved temp name", "Traceback" not in r.stderr, r.stderr)

import shutil
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1)
