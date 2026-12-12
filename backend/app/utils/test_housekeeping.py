# backend/app/utils/test_housekeeping.py — ── DISK_HYGIENE_20261212 ── (DEF-162) TC-UTIL-0045…0048
#
# Housekeeping removes what the app itself leaves on the disk: old *.log files,
# the candle debug TSVs where CandleDebugLogger really writes them (the 7-day rule
# used to look in STATE_DIR and matched nothing: 690 MB had piled up), and parity
# packs a killed run left in the system temp folder.
#
#   cd backend && python3 app/utils/test_housekeeping.py
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")

from app.utils import housekeeping as hk                     # noqa: E402
from app.utils import candle_debug_logger as cdl             # noqa: E402

FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:400]}")


def aged(path: Path, days: float, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    t = time.time() - days * 86400
    os.utime(path, (t, t))
    return path


root = Path(tempfile.mkdtemp(prefix="hk_test_"))
logs, dbg, state, tmpd = root / "logs", root / "cwd" / "app" / "state" / "logs" / "debug", root / "state", root / "tmp"
for d in (logs, dbg, state, tmpd):
    d.mkdir(parents=True)

old_log = aged(logs / "app_2026-09-01.log", hk.LOG_RETENTION_DAYS + 1)
new_log = aged(logs / "app_today.log", 1)
old_tsv = aged(dbg / "candle_debug_2026-11-20.tsv", hk.CANDLE_DEBUG_RETENTION_DAYS + 1)
new_tsv = aged(dbg / "candle_debug_today.tsv", 1)
old_state_tsv = aged(state / "candle_debug_2026-10-01.tsv", 30)
other_old = aged(dbg / "notes.txt", 60)
old_pack = aged(tmpd / "parity_2026-12-11_abc123.db", 2)
new_pack = aged(tmpd / "parity_2026-12-12_def456.db", 0.1)
stranger = aged(tmpd / "someone_elses.db", 30)
stale_dir = tmpd / "parity_2026-12-10_dir.db"
stale_dir.mkdir()
os.utime(stale_dir, (time.time() - 5 * 86400,) * 2)

SHIPPED_DIRS = hk.CANDLE_DEBUG_DIRS
hk.LOG_DIR = logs
hk.CANDLE_DEBUG_DIRS = (dbg, state)
hk._temp_dir = lambda: tmpd

print("TC TC-UTIL-0045 — the candle debug folder housekeeping sweeps is the one the logger writes to")
check("TC-UTIL-0045", "CANDLE_DEBUG_DIRS (as shipped) holds candle_debug_logger.DEBUG_DIR",
      cdl.DEBUG_DIR in SHIPPED_DIRS and "app/state/logs/debug" == cdl.DEBUG_DIR.as_posix(), SHIPPED_DIRS)
check("TC-UTIL-0045", "the logger builds its file under DEBUG_DIR",
      cdl.CandleDebugLogger.__init__.__code__.co_names.count("DEBUG_DIR") >= 1)

print("TC TC-UTIL-0046 — run_housekeeping removes only what is old, where it really is")
n = hk.run_housekeeping()
check("TC-UTIL-0046", "old .log removed", not old_log.exists())
check("TC-UTIL-0046", "fresh .log kept", new_log.exists())
check("TC-UTIL-0046", "old candle debug TSV in the logger's folder removed", not old_tsv.exists())
check("TC-UTIL-0046", "fresh candle debug TSV kept", new_tsv.exists())
check("TC-UTIL-0046", "old candle debug TSV in STATE_DIR removed too", not old_state_tsv.exists())
check("TC-UTIL-0046", "a file that is not a candle debug TSV is never touched", other_old.exists())
check("TC-UTIL-0046", "returns the number removed", n == 4, n)

print("TC TC-UTIL-0047 — a parity pack a killed run left in the temp folder goes after a day")
check("TC-UTIL-0047", "pack older than a day removed", not old_pack.exists())
check("TC-UTIL-0047", "pack of a run in progress kept", new_pack.exists())
check("TC-UTIL-0047", "another program's .db in the temp folder kept", stranger.exists())
check("TC-UTIL-0047", "a folder with a pack-like name is not a file: kept", stale_dir.exists())

print("TC TC-UTIL-0048 — a missing folder never crashes the backend")
hk.LOG_DIR = root / "nowhere"
hk.CANDLE_DEBUG_DIRS = (root / "nowhere2",)
hk._temp_dir = lambda: root / "nowhere3"
try:
    check("TC-UTIL-0048", "run_housekeeping with no folders returns 0", hk.run_housekeeping() == 0)
except Exception as e:                                       # noqa: BLE001
    check("TC-UTIL-0048", "run_housekeeping with no folders", False, repr(e))

import shutil
shutil.rmtree(root, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1)
