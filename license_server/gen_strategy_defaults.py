#!/usr/bin/env python3
# license_server/gen_strategy_defaults.py
"""
── LICENSE_STRATEGY_LIST_20261228 ── (TD-391, DEF-351) writes what the licence server knows about strategies,
from the app itself (DEFAULT_STRATEGY_CONFIGS):

  strategy_list.json      every strategy: id, codename, lots fields, "admins only" mark. License Admin's
                          chips, the overrides check and New user's lots come from it, through
                          strategy_catalog.py. Every app release publishes it, and the licence
                          server reads it from there by itself.
  strategy_defaults.json  the templates of the overrides editor: the default settings without the
                          user's own lots fields and trade_execution_mode.

Nobody has to remember to run this: the commit hook strategy-list-refresh does, and so does the release build.
By hand, from anywhere (no packages needed):

    python3 license_server/gen_strategy_defaults.py [--check]      --check: write nothing, exit 1 if stale
"""
import json
import sys
import types
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "strategy_defaults.json"
LIST_OUT = HERE / "strategy_list.json"

if str(HERE.parent / "backend") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "backend"))
# strategy_loader's one import that needs a package (pytz) is the log writer, which reading the defaults does not use.
_LOG, _stub = "app.event_bus.audit_logger", None
if _LOG not in sys.modules:
    _stub = types.ModuleType(_LOG)
    _stub.write_audit_log = lambda *a, **k: None
    sys.modules[_LOG] = _stub

from app.config.lots_whitelist import LOTS_PATHS                    # noqa: E402
from app.config.strategy_display import STRATEGY_DISPLAY            # noqa: E402
from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS     # noqa: E402

if _stub is not None and sys.modules.get(_LOG) is _stub:
    del sys.modules[_LOG]

# Strategies meant for admins so far. They ARE in License Admin, marked "admins only", and giving one to a user with
# the standard view asks first. (Until 28 Dec 2026 this set kept them off the list altogether, and nothing said so: DEF-351.)
ADMIN_ONLY: set = {"BB_V3", "SNX_V1"}   # Beacon, Sphinx


def _path_delete(obj, dotted):
    segs = dotted.split(".")
    cur = obj
    for seg in segs[:-1]:
        if isinstance(cur, list):
            try:
                cur = cur[int(seg)]
            except (ValueError, IndexError):
                return
        elif isinstance(cur, dict):
            cur = cur.get(seg)
        else:
            return
        if cur is None:
            return
    last = segs[-1]
    if isinstance(cur, list):
        try:
            cur[int(last)] = None  # keep list shape; admin sees a placeholder
        except (ValueError, IndexError):
            pass
    elif isinstance(cur, dict):
        cur.pop(last, None)


def build(configs=None, admin_only=None):
    """(strategy_list, strategy_defaults) as the app is right now."""
    configs = DEFAULT_STRATEGY_CONFIGS if configs is None else configs
    admin_only = ADMIN_ONLY if admin_only is None else admin_only
    rows, defaults = [], {}
    for sid, cfg in configs.items():
        rows.append({"id": sid, "code": (STRATEGY_DISPLAY.get(sid) or ("", ""))[1], "admin_only": sid in admin_only,
                     "lots": list(LOTS_PATHS.get(sid, []))})
        c = deepcopy(cfg)
        c.pop("trade_execution_mode", None)
        c.pop("edition", None)                     # ── EMBER_F_20270101 ── under which rules a machine's file was saved: only its own app writes that
        for p in LOTS_PATHS.get(sid, []):
            _path_delete(c, p)
        defaults[sid] = c
    return {"strategies": rows}, defaults


def render():
    lst, defaults = build()
    rows = ",\n".join("  " + json.dumps(r, sort_keys=True) for r in lst["strategies"])
    return {LIST_OUT: '{"strategies": [\n' + rows + "\n]}\n", OUT: json.dumps(defaults, indent=2, sort_keys=True)}


def stale():
    return [p for p, text in render().items() if not p.exists() or p.read_text(encoding="utf-8") != text]


def main(argv=()):
    old = stale()
    if "--check" in argv:
        if old:
            print("stale: " + ", ".join(p.name for p in old))
        return 1 if old else 0
    for p, text in render().items():
        if p in old:
            p.write_text(text, encoding="utf-8")
    print(f"wrote {', '.join(p.name for p in old)}" if old else "strategy_list.json and strategy_defaults.json are current")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
