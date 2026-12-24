# backend/app/routes/test_config_unreadable.py
# ── AUDIT_FIXES_20261224 ── (DEF-256) TC-AFIX-0031…0038
# A strategy's settings file that is there but cannot be read: the loader gives the engines the
# defaults for that call and leaves the file alone. The Settings page must be told, and no save may
# write those defaults over the file.
# Hermetic: HOME is a temp folder; the routes are called as functions.
#
#   cd backend && HOME=$(mktemp -d) python3 app/routes/test_config_unreadable.py
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2]
sys.path.insert(0, str(BACKEND))
os.environ["HOME"] = tempfile.mkdtemp(prefix="cfgunread_home_")
os.environ.setdefault("SCALP_TEST_MODE", "1")

from fastapi import HTTPException                        # noqa: E402
import app.config.strategy_loader as SL                  # noqa: E402
import app.routes.config_routes as CR                    # noqa: E402
import app.api.setup_routes as SR                        # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


def refused(fn):
    """The HTTPException a route raised, or None when it went through."""
    try:
        fn()
        return None
    except HTTPException as e:
        return e


MINE = {"trade_execution_mode": "LIVE", "s1": {"main": {"lots": 3}, "hedge": {"lots": 3}}}
CUT = json.dumps(MINE)[:-9]                              # a file cut short: there, but not JSON
path = SL._get_strategy_path("TMA_V2")
path.parent.mkdir(parents=True, exist_ok=True)
CR.license_state.ENTITLEMENTS.update(max_lots=10, live_trading=True)
CR._ui_masked = lambda: False                            # an admin licence

# ── 0031–0033: what GET /api/config says ────────────────────────────
path.write_text(CUT)
g = CR.get_config(strategy_id="TMA_V2")
check("TC-AFIX-0031 GET /api/config says so when the stored settings cannot be read; the answer still carries the "
      "defaults for the pages that only show them, and the file is left alone",
      g.get("unreadable") is True and g["config"]["trade_execution_mode"] == "PAPER" and path.read_text() == CUT, g)
path.write_text(json.dumps(MINE))
g = CR.get_config(strategy_id="TMA_V2")
check("TC-AFIX-0032 readable settings are answered exactly as before", sorted(g) == ["config", "strategy_id"]
      and g["config"]["s1"]["main"]["lots"] == 3, sorted(g))
orb = SL._get_strategy_path("ORB_V1")
g = CR.get_config(strategy_id="ORB_V1")
s = CR.save_config(CR.SaveConfigRequest(strategy_id="ORB_V1", config=dict(g["config"], lots=2)))
check("TC-AFIX-0033 a strategy that has no saved settings yet answers its defaults, says nothing, and can be saved",
      sorted(g) == ["config", "strategy_id"] and g["config"] and s["status"] == "ok"
      and json.loads(orb.read_text())["lots"] == 2, (sorted(g), s))

# ── 0034–0035: the lots-only page of everyone else ──────────────────
CR._ui_masked = lambda: True
path.write_text(CUT)
g = CR.get_config(strategy_id="TMA_V2")
check("TC-AFIX-0034 the lots-only page is told too, and still sees nothing but lots and mode",
      g.get("unreadable") is True and set(g["config"]) <= {"s1", "paper_lots", "trade_execution_mode"}, g)
req = CR.SaveConfigRequest(strategy_id="TMA_V2", config={"s1": {"main": {"lots": 1}, "hedge": {"lots": 1}}})
e = refused(lambda: CR.save_config(req))
kept = path.read_text() == CUT
path.write_text(json.dumps(dict(MINE, note="mine")))
s = CR.save_config(req)
now = json.loads(path.read_text())
check("TC-AFIX-0035 a lots-only save is refused while the file cannot be read (it used to store the defaults plus the "
      "new lots); once it can be read the same save works and keeps everything else",
      e is not None and "Nothing has been changed" in str(e.detail) and kept and s["status"] == "ok"
      and now["s1"]["main"]["lots"] == 1 and now["note"] == "mine" and now["trade_execution_mode"] == "LIVE", (e, kept, now))

# ── 0036–0037: the other two routes that change one value of the file ─
CR._ui_masked = lambda: False
path.write_text(CUT)
e = refused(lambda: CR.set_trade_side_mode(CR.TradeSideModeRequest(strategy_id="TMA_V2", mode="CE")))
check("TC-AFIX-0036 the CE / PE / both switch is refused in the same way", e is not None and path.read_text() == CUT, e)


class Req:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


SR.license_state.license_allows_strategy = lambda sid: True
r = asyncio.run(SR.setup_strategy(Req({"strategy_id": "TMA_V2", "mode": "PAPER", "lots": 1})))
check("TC-AFIX-0037 the Setup screen's save is refused with the same words", r.get("ok") is False
      and "Nothing has been changed" in str(r.get("error")) and path.read_text() == CUT, r)

# ── 0038: the engines ───────────────────────────────────────────────
cfg, degraded = SL.load_strategy_config_ex("TMA_V2")
check("TC-AFIX-0038 what the engines get does not change: the defaults for that call, flagged, file untouched",
      degraded is True and cfg == SL.DEFAULT_STRATEGY_CONFIGS["TMA_V2"] and SL.load_strategy_config("TMA_V2") == cfg
      and path.read_text() == CUT, degraded)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
