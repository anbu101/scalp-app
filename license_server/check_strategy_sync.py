#!/usr/bin/env python3
# license_server/check_strategy_sync.py
"""
── LICENSE_STRATEGY_LIST_20261228 ── (TD-391, DEF-351) Is what the licence server is about to be deployed with the
app's own list of strategies? strategy_list.json (License Admin's chips) and strategy_defaults.json (the overrides
templates) must be exactly what gen_strategy_defaults.py writes from the app now, and nothing else may keep a list.

Until 28 Dec 2026 this compared three hand-kept lists. It passed while BB_V3 was missing, because the "admins only"
mark took a strategy out of the comparison too.

Exit 0 = in sync, 1 = not. A gate of deploy-license-server.command.
    python3 license_server/check_strategy_sync.py      (from anywhere, no packages needed)
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gen_strategy_defaults as G   # noqa: E402

TYPED = re.compile(r"\b(ALL_STRATEGIES|KNOWN_STRATEGY_IDS|LOTS_PATHS)\b[^=\n]*=\s*[\[{]")


def main(files=None, sources=("server.py", "onboard.py", "admin_ui.html")) -> int:
    bad = [f"{p.name} is not the app's list any more: run python3 license_server/gen_strategy_defaults.py"
           for p in G.stale()] if files is None else \
          [f"{p.name} is not the app's list any more" for p, text in files if not p.exists() or p.read_text(encoding="utf-8") != text]
    for name in sources:
        for m in TYPED.finditer((HERE / name).read_text(encoding="utf-8")):
            bad.append(f"{name}: a typed-in list is back ({m.group(1)}); use strategy_catalog.strategies()")
    if bad:
        print("✗ license-server strategy list OUT OF SYNC:")
        for b in bad:
            print("   - " + b)
        return 1
    print(f"✓ license-server strategy list in sync ({len(G.build()[0]['strategies'])} strategies, templates current)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
