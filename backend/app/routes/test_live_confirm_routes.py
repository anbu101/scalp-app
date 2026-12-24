"""
test_live_confirm_routes.py — ── LIVE_CONFIRM_20261224 ── (TD-340) TC-LCONF-0017…0026, 0040

The server's half of "ask before more real money is at risk": which lots a save refuses, that a settings file saved
before the rule keeps working, the licence walls on every route that writes a strategy's settings, and the audit line
"mode/lots changed: old → new, from where". Route functions are called directly with a throw-away HOME.

Run:  cd backend && PYTHONPATH=. python3 app/routes/test_live_confirm_routes.py
"""
import asyncio
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace

TMP = tempfile.mkdtemp(prefix="live_confirm_")
os.environ["HOME"] = TMP

from fastapi import HTTPException                            # noqa: E402

import app.api.setup_routes as S                             # noqa: E402
import app.api.strategy_routes as SR                         # noqa: E402
import app.config.strategy_loader as L                       # noqa: E402
import app.license.config_override_applier as OV             # noqa: E402
import app.routes.config_routes as CR                        # noqa: E402
from app.event_bus import audit_logger as AL                 # noqa: E402
from app.license import license_state as LS                  # noqa: E402
from app.license.license_state import LicenseStatus          # noqa: E402

assert str(L._get_strategy_path("VET_V1")).startswith(TMP), L._get_strategy_path("VET_V1")

fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + f"{tc} {msg}" + ("" if cond else f"  [{str(detail)[:600]}]"))
    if not cond:
        fails.append(tc)


def user(level, max_lots=0, live=True):
    LS.LICENSE_STATUS = LicenseStatus.VALID
    LS.ENTITLEMENTS = {"strategies": ["*"], "max_lots": max_lots, "live_trading": live, "ui_level": level}


def log_lines():
    f = AL._log_file()
    return [x for x in (f.read_text(encoding="utf-8").splitlines() if f.exists() else []) if "mode/lots changed" in x]


FROM = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))


def save(sid, cfg):
    """(status code, answer) of the Settings page's save."""
    try:
        return 200, CR.save_config(CR.SaveConfigRequest(strategy_id=sid, config=cfg), FROM)
    except HTTPException as e:
        return e.status_code, e.detail


def store(sid, mode="PAPER", **top):
    cfg = L.load_strategy_config(sid)
    cfg["trade_execution_mode"] = mode
    for k, v in top.items():
        cfg[k] = {**cfg.get(k, {}), **v} if isinstance(v, dict) else v
    L.save_strategy_config(sid, cfg)
    return L.load_strategy_config(sid)


def lots(sid="VET_V1"):
    return L.load_strategy_config(sid)["quantity"]["lots"]


# ── admin ───────────────────────────────────────────────────────────
user("admin")
cfg = store("VET_V1", quantity={"lots": 2})
got = {v: save("VET_V1", {**cfg, "quantity": {**cfg["quantity"], "lots": v}}) for v in (2.5, 0, -3, 1000, "x", True)}
check("TC-LCONF-0017", all(c == 400 for c, _ in got.values()) and lots() == 2
      and got[2.5][1] == "Lots must be a whole number." and got[0][1] == "Lots must be 1 or more." and got[1000][1] == "Lots must be 999 or fewer.",
      "Settings refuses lots that are not a whole number from 1 to 999 and keeps the saved ones", got)

code, ans = save("VET_V1", {**cfg, "quantity": {**cfg["quantity"], "lots": 24}, "hedge_max_premium": 6})
check("TC-LCONF-0018", code == 200 and ans["status"] == "ok" and lots() == 24 and L.load_strategy_config("VET_V1")["hedge_max_premium"] == 6,
      "an ordinary save goes through as before, with no confirmation asked by the server", (code, ans))

odd = store("VET_V1", quantity={"lots": 0})
c1 = save("VET_V1", {**odd, "hedge_max_premium": 7})[0]
tsg = store("TSG_V1", lots=10, expiry_lots=5)
c2 = save("TSG_V1", {**tsg, "expiry_lots": 0})[0]
ic = L.load_strategy_config("IC_V2")
c3 = save("IC_V2", {**ic, "legs": [{**leg, "lots": 0} for leg in ic["legs"]]})[0]
bare = {k: v for k, v in store("ORB_V1", lots=3).items() if k != "lots"}
c4 = save("ORB_V1", bare)[0]
check("TC-LCONF-0019", (c1, c2, c3, c4) == (200, 200, 200, 200), "an odd value already saved does not block another change, nor do lots that "
      "are not sent; 0 stays allowed for the expiry-day lots and a condor leg", (c1, c2, c3, c4))

cfg = store("VET_V1", quantity={"lots": 2})
got = {}
for body in ("null", "[]", "{bad", ""):          # a settings file damaged on disk: Save is how it is repaired
    L._get_strategy_path("VET_V1").write_text(body)
    code = save("VET_V1", cfg)[0]
    got[body] = (code, lots() if code == 200 else None)
L.save_strategy_config("VET_V1", cfg)
check("TC-LCONF-0040", all(v == (200, 2) for v in got.values()), "a damaged settings file does not stop the save that repairs it", got)

cfg = store("VET_V1", mode="PAPER", quantity={"lots": 1}, dte_lot_mult={})
n0 = len(log_lines())
save("VET_V1", {**cfg, "trade_execution_mode": "LIVE", "quantity": {**cfg["quantity"], "lots": 10}, "dte_lot_mult": {"0": 0}})
new = log_lines()[n0:]
check("TC-LCONF-0020", len(new) == 1 and "[VET_V1] mode/lots changed: mode PAPER → LIVE, quantity.lots 1 → 10, dte_lot_mult " in new[0]
      and "{'0': 0}" in new[0] and new[0].rstrip().endswith("from Settings (admin) at 127.0.0.1"),
      "the audit log says what changed, old → new, and from where", new)
n0 = len(log_lines())
now = L.load_strategy_config("VET_V1")
save("VET_V1", {**now, "hedge_max_premium": 5})
check("TC-LCONF-0021", len(log_lines()) == n0, "a save that changes neither mode nor lots writes no such line", log_lines()[n0:])

# ── a standard user ─────────────────────────────────────────────────
user("standard", max_lots=5)
store("VET_V1", mode="PAPER", quantity={"lots": 3})
n0 = len(log_lines())
a0 = save("VET_V1", {"quantity": {"lots": 0}, "trade_execution_mode": "PAPER"})
zero = lots()
a1 = save("VET_V1", {"quantity": {"lots": 50}, "trade_execution_mode": "LIVE"})
new = log_lines()[n0:]
check("TC-LCONF-0022", a0[0] == 200 and zero == 3 and lots() == 5 and a1[1]["saved"]["quantity"]["lots"] == 5,
      "a standard user's 0 lots leaves the saved number (an engine reads 0 as its own default size); the licence cap still holds", (zero, a1))
check("TC-LCONF-0023", len(new) == 1 and "mode PAPER → LIVE, quantity.lots 3 → 5, from Settings (standard user) at 127.0.0.1" in new[0],
      "their change is logged with what was really saved", new)


class Req:
    client = FROM.client

    def __init__(self, body):
        self._b = body

    async def json(self):
        return self._b


n0 = len(log_lines())
r = asyncio.run(S.setup_strategy(Req({"strategy_id": "VET_V1", "mode": "PAPER", "lots": 4})))
new = log_lines()[n0:]
check("TC-LCONF-0024", r["ok"] and len(new) == 1 and "mode LIVE → PAPER, quantity.lots 5 → 4, from the Setup screen at 127.0.0.1" in new[0],
      "the Setup screen's change is logged too", (r, new))

user("admin")
n0, before = len(log_lines()), L.load_strategy_config("VET_V1")
gone = SR.retired("VET_V1")                                  # retired by LOCAL_API_GUARD_20261224: it saves nothing for anybody
check("TC-LCONF-0025", gone.status_code == 410 and not hasattr(SR, "save_strategy") and L.load_strategy_config("VET_V1") == before
      and len(log_lines()) == n0, "the older settings route can not switch a strategy to LIVE or raise its lots", (gone.status_code, before))
L.save_strategy_config("VET_V1", {**before, "trade_execution_mode": "LIVE"})

# ── a change the licence sends ──────────────────────────────────────
user("standard", max_lots=5)
LS.ENTITLEMENTS["config_overrides"] = {"VET_V1": {"trade_execution_mode": "PAPER"}}
n0 = len(log_lines())
OV.apply_config_overrides()
new = log_lines()[n0:]
check("TC-LCONF-0026", len(new) == 1 and "mode LIVE → PAPER, from the licence" in new[0], "a mode the licence sets is logged with old → new", new)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed" + (f": {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
