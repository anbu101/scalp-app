#!/usr/bin/env python3
# scripts/restore_backup.py — ── BACKUPS_20261224 ── (TD-344) put a backup back into ~/.scalp-app.
#
#   python3 scripts/restore_backup.py                  list the backups on this computer
#   python3 scripts/restore_backup.py FILE             check it, then restore it (Scalp Terminal must be closed)
#   python3 scripts/restore_backup.py FILE --check     only check it, change nothing
#
# FILE: a scalp-backup-YYYY-MM-DD.tar.gz of a desktop, or a backup of a VPS. What it replaces is moved to
# ~/.scalp-app/before-restore-<time>/, not deleted. Without this script: docs/BACKUPS.md, "By hand".
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
try:
    from app.services import data_backup as B   # noqa: E402
except ModuleNotFoundError as e:                # a new Mac's own Python
    sys.exit(f"This Python has no package {e.name}. Install it (python3 -m pip install {e.name}) and try again, or restore by hand: "
             "docs/BACKUPS.md, section 2.")


def main(argv, port: int = B.APP_PORT) -> int:
    files = [a for a in argv if not a.startswith("--")]
    if [a for a in argv if a.startswith("--") and a != "--check"] or len(files) > 1:
        print("usage: restore_backup.py [FILE [--check]]")
        return 2
    if not files:
        found = B.archives()
        print("\n".join(f"{p}   {p.stat().st_size / 1e6:.1f} MB" for p in found) or f"no backups in {B.folder()}")
        return 0
    f = Path(files[0]).expanduser()
    try:
        if "--check" in argv:
            with tempfile.TemporaryDirectory() as d:
                got = B.unpack_checked(f, Path(d))
            print(f"good: {got['files']} files, {len(got['databases'])} databases, "
                  f"{sum(got['databases'][B.MAIN_DB].values())} rows in {B.MAIN_DB}")
            return 0
        got = B.restore(f, port=port)
    except Exception as e:
        print(f"not restored: {e}. Nothing was changed." if "--check" not in argv else f"not good: {e}")
        return 1
    print(f"restored {got['files']} files; {sum(got['databases'][B.MAIN_DB].values())} rows in {B.MAIN_DB}, checked.")
    if got["moved_to"]:
        print(f"The files that were there are in {got['moved_to']}")
    print("Every strategy is back in the mode it had: one that was LIVE is LIVE again, with the positions of the evening "
          "of the backup.\nNext: start Scalp Terminal, enter the licence and the Zerodha login if it asks, and compare the "
          "open positions with Kite before the market opens. If they differ, switch that strategy off first.\n"
          "On a new computer: if a strategy traded on Angel One, set up that account and choose it again for that strategy in "
          "Settings. Until then it trades on Zerodha.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
