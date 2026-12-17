#!/usr/bin/env python3
# scripts/trust_first_look.py — ── TRUST_RESCUE_KIT_20261217 ── (TD-274) ── TRUST_BRIDGE_20261217 ── (TD-277)
#
# Backtest trust, first look: the command-line study of a LIVE month from files (Analytics export, portal legs,
# Zerodha tradebooks, a day calendar, marks, replay JSONs). The engine now lives in the app,
# backend/app/trust/trust_core.py, where the evening job uses the same code; this file only runs it.
# Its header there describes S, W, the classes, the views and the bridge.
#
#   python3 scripts/trust_first_look.py --export EXPORT.csv [--portal LEGS.csv] [--tradebook TB.csv ...]
#        [--days DAYS.csv] [--marks MARKS.csv] [--replay WINDOW.json ...] [--machine NAME] [--out FOLDER]
import sys
from pathlib import Path

for _root in (Path(__file__).resolve().parent.parent, Path.cwd()):
    if (_root / "backend" / "app" / "trust" / "trust_core.py").exists():
        sys.path.insert(0, str(_root / "backend"))
        break
from app.trust import trust_core as _core      # noqa: E402

globals().update({k: v for k, v in vars(_core).items() if not k.startswith("__")})   # the engine's names, as before

if __name__ == "__main__":
    sys.exit(_core.main())
