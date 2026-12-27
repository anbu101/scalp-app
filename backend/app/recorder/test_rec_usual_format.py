# backend/app/recorder/test_rec_usual_format.py
# ── REC_COMPACT_20261227 ── (TD-378) TC-REC-0232
# A new recorder file starts in the smaller format, so the recorder's own suites now run on it. A machine
# that has not changed its file yet (the change waits for a day off, for room on the disk, or for the
# button where the recorder is switched off) still records into the usual format: the same suites are
# run here once more on a file in that format (SCALP_REC_NEW_FORMAT=usual).
# The keep-awake helper the recorder would start is replaced by a stand-in that exits at once.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_rec_usual_format.py
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
SUITES = ["test_recorder.py", "test_seam.py", "test_capture_import.py", "test_rec_switch.py"]
TMP = tempfile.mkdtemp(prefix="rec_usual_")
stub = Path(TMP) / "bin" / "caffeinate"
stub.parent.mkdir()
stub.write_text("#!/bin/sh\nexit 0\n")
stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
env = dict(os.environ, SCALP_REC_NEW_FORMAT="usual", SCALP_TEST_MODE="1", HOME=TMP, TMPDIR=TMP,
           PYTHONPATH=str(BACKEND), PATH=str(stub.parent) + os.pathsep + os.environ.get("PATH", ""))
bad = []
try:
    for name in SUITES:
        r = subprocess.run([sys.executable, str(HERE.parent / name)], env=env, cwd=str(BACKEND),
                           capture_output=True, text=True, timeout=600)
        out = (r.stdout or "").strip().splitlines()
        tail = " | ".join(out[-2:])
        ok = r.returncode == 0
        print(f"  {'PASS' if ok else 'FAIL'}  TC-REC-0232 {name} on a recorder file in the usual format: {tail[:200]}")
        if not ok:
            bad.append(name)
            print("\n".join(x for x in out if "FAIL" in x)[:3000])
            print((r.stderr or "")[-1500:])
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{len(SUITES) - len(bad)} passed, {len(bad)} failed")
if bad:
    print("FAILED:", bad)
    sys.exit(1)
