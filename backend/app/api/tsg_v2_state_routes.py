# backend/app/api/tsg_v2_state_routes.py
#
# ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") panel state — same shape as
# /api/tsg_v1/state (tsg_v1_state_routes.build_state) plus the V2 rules:
# "bank" {per_lot, cutoff, banks} and "adj" {ce_max, pe_max, after_iv,
# after_sl, trail_arm_pct, trail_giveback_pct, pending}.
#
# GET  /api/tsg_v2/state
# POST /api/tsg_v2/square_off — manual flatten (reason MANUAL); nothing more
#      lands today. Kill: the shared POST /api/kill/TSG_V2 framework.

from fastapi import APIRouter

from app.event_bus.audit_logger import write_audit_log
from app.api.tsg_v1_state_routes import build_state, _cfg

router = APIRouter(tags=["tsg-v2"])

STRATEGY_ID = "TSG_V2"


def _getters():
    from app.engine.tsg.tsg_runtime import get_tsg2_manager, get_tsg2_engine
    return get_tsg2_manager(), get_tsg2_engine()


@router.get("/api/tsg_v2/state")
def tsg_v2_state():
    out = build_state(STRATEGY_ID, _getters)
    cfg = _cfg(STRATEGY_ID)
    out["exit_time"] = cfg.get("exit_time", "15:29")
    out["bank"] = {"per_lot": cfg.get("mtm_bank_per_lot", 0),
                   "cutoff": cfg.get("bank_reentry_cutoff", "14:30"), "banks": None}
    out["adj"] = {"ce_max": cfg.get("adj_buy_ce_max", 0), "pe_max": cfg.get("adj_buy_pe_max", 0),
                  "after_iv": bool(cfg.get("adj_after_iv_sl", True)),
                  "after_sl": bool(cfg.get("adj_after_mtm_sl", True)),
                  "sl_from": str(cfg.get("adj_sl_from", "") or ""),   # ── TSG_V2_ED11_20261216 ──
                  "trail_arm_pct": cfg.get("adj_trail_arm_pct", 75),
                  "trail_giveback_pct": cfg.get("adj_trail_giveback_pct", 25),
                  "pending": []}
    try:
        gm, _ = _getters()
        core = getattr(gm, "_core", None) if gm is not None else None
        if core is not None:
            out["bank"]["banks"] = getattr(core, "banks", 0)
            out["adj"]["pending"] = [
                {"kind": p.get("kind"), "opt_type": p.get("opt_type"), "cap": p.get("cap")}
                for p in (getattr(core, "pending", None) or [])]
            out["adj"]["post_sl"] = bool(getattr(core, "post_sl", False))
    except Exception as e:
        write_audit_log(f"[TSG2][STATE_ROUTE][ERR] {e!r}")
    return out


@router.post("/api/tsg_v2/square_off")
def tsg_v2_square_off():
    try:
        gm, _ = _getters()
        if gm is None:
            return {"ok": False, "reason": "runtime not up"}
        n = gm.square_off_all("MANUAL")
        write_audit_log(f"[TSG2][MANUAL] square-off: {n} leg(s)")
        return {"ok": True, "closed": n}
    except Exception as e:
        return {"ok": False, "reason": repr(e)}
