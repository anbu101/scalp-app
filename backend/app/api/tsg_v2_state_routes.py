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
from app.api.standard_view import close_for_licence, for_licence   # ── UI_SAY_IT_20261225 ── (TD-356) rules stay out for a standard licence

router = APIRouter(tags=["tsg-v2"])

STRATEGY_ID = "TSG_V2"


def _getters():
    from app.engine.tsg.tsg_runtime import get_tsg2_manager, get_tsg2_engine
    return get_tsg2_manager(), get_tsg2_engine()


@router.get("/api/tsg_v2/state")
@for_licence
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
    # ── TSG_V2_ED2_20261217 ── Edition 2: expiry-day rules + the noon buy (config, then today's status)
    out["adj"]["sl_expiry_only"] = bool(cfg.get("adj_sl_expiry_only", False))
    out["wing_max_away"] = cfg.get("wing_max_away", 0)
    out["noon"] = {"on": bool(cfg.get("noon_buy", False)), "time": cfg.get("noon_time", "12:00"),
                   "move_pct": cfg.get("noon_move_pct", 0.25), "cap": cfg.get("noon_cap", 120),
                   "stop_pct": cfg.get("noon_stop_pct", 40), "be_pct": cfg.get("noon_be_pct", 50),
                   "check": cfg.get("noon_check", "13:30"),
                   "min_per_lot": cfg.get("noon_min_mtm_per_lot", 2000), "status": ""}
    try:
        gm, _ = _getters()
        core = getattr(gm, "_core", None) if gm is not None else None
        if core is not None:
            out["bank"]["banks"] = getattr(core, "banks", 0)
            out["adj"]["pending"] = [
                {"kind": p.get("kind"), "opt_type": p.get("opt_type"), "cap": p.get("cap")}
                for p in (getattr(core, "pending", None) or [])]
            out["adj"]["post_sl"] = bool(getattr(core, "post_sl", False))
            out["noon"]["status"] = str(getattr(core, "noon_done", "") or "")   # ── TSG_V2_ED2_20261217 ──
            out["noon"]["spot_ref"] = getattr(core, "spot_ref", None)
            out["is_expiry"] = bool(getattr(core, "is_expiry", False))
    except Exception as e:
        write_audit_log(f"[TSG2][STATE_ROUTE][ERR] {e!r}")
    return out


@router.post("/api/tsg_v2/square_off")
@close_for_licence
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
