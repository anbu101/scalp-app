from pathlib import Path
from datetime import datetime, timedelta
import tempfile

from app.utils.app_paths import APP_HOME
from app.utils.candle_debug_logger import DEBUG_DIR as CANDLE_DEBUG_DIR

# Dynamic paths (works in dev + bundled + installer)
LOG_DIR = APP_HOME / "logs"
STATE_DIR = APP_HOME / "state"

LOG_RETENTION_DAYS = 60   # ── LOG_RETENTION_60_20261031 ── was 10: parity findings get checked weeks later
CANDLE_DEBUG_RETENTION_DAYS = 7

# ── DISK_HYGIENE_20261212 ── (DEF-162) CandleDebugLogger writes its TSVs to
# app/state/logs/debug/ under the backend's working folder (CANDLE_DEBUG_DIR),
# never to STATE_DIR, where the 7-day rule used to look: it matched nothing and
# 690 MB of debug TSVs (one ~100 MB file per trading day) had piled up. Every
# folder the logger can write to is swept now.
CANDLE_DEBUG_DIRS = (CANDLE_DEBUG_DIR, STATE_DIR / "logs" / "debug", STATE_DIR)

# A parity / recorded-data pack (parity_<day>_*.db in the system temp folder) is
# removed by its caller when the run ends; a run that was killed leaves it (45
# packs, 4.4 GB, on 12 Dec 2026). No run lasts a day: an older pack is stale.
TEMP_PACK_PATTERN = "parity_*.db"
TEMP_PACK_RETENTION_DAYS = 1


def _temp_dir() -> Path:
    return Path(tempfile.gettempdir())


def _cleanup_dir(path: Path, pattern: str, keep_days: int) -> int:
    """Remove `pattern` files under `path` older than `keep_days`; the count removed (never raises)."""
    try:
        if not path.exists():
            return 0
    except OSError:
        return 0

    cutoff = datetime.now() - timedelta(days=keep_days)
    removed = 0

    try:
        files = list(path.glob(pattern))
    except OSError:
        return 0
    for file in files:
        try:
            if not file.is_file():
                continue
            mtime = datetime.fromtimestamp(file.stat().st_mtime)
            if mtime < cutoff:
                file.unlink()
                removed += 1
        except Exception:
            pass  # never crash backend for housekeeping
    return removed


def run_housekeeping() -> int:
    """Sweep the app's own logs and leftovers; the number of files removed."""
    removed = 0

    # 🔹 Regular logs
    removed += _cleanup_dir(
        path=LOG_DIR,
        pattern="*.log",
        keep_days=LOG_RETENTION_DAYS,
    )

    # 🔹 Candle debug TSVs — ── DISK_HYGIENE_20261212 ── where the logger writes them
    for d in CANDLE_DEBUG_DIRS:
        removed += _cleanup_dir(
            path=d,
            pattern="candle_debug_*.tsv",
            keep_days=CANDLE_DEBUG_RETENTION_DAYS,
        )

    # 🔹 Parity packs a killed run left in the system temp folder — ── DISK_HYGIENE_20261212 ──
    removed += _cleanup_dir(
        path=_temp_dir(),
        pattern=TEMP_PACK_PATTERN,
        keep_days=TEMP_PACK_RETENTION_DAYS,
    )
    return removed
