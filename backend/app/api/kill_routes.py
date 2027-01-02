# backend/app/api/kill_routes.py
#
# KILL SWITCH routes (2026-07-26). Thin HTTP shell over
# app/execution/kill_switch.py — all doctrine (LIVE-only gating, mode flip
# strictly after verified-flat, per-strategy locks) lives there.
#
#   GET  /api/kill/eligibility   → { SID: {eligible, mode, reason, in_flight, last} }
#                                  last = the report of its last KILL (+ id), null while one runs
#   POST /api/kill/{strategy_id} → kill report (see kill_switch.kill)
#
# The POST runs synchronously in FastAPI's threadpool — adapters place
# market orders and return; typical latency is a few seconds, and up to three
# minutes while an order of the strategy is on its way (kill_check.py). The UI's
# two-tap confirm is the consent step; there is no extra confirm here.
# ============================================================================

import re

from fastapi import APIRouter

from app.execution import kill_switch

router = APIRouter()

# ── UI_SAY_IT_20261225 ── (TD-356) the report's lines are the strategies' own notes (engines, leg ids, names of rules). A licence
# that is not the admin's gets those that KillSwitch.jsx words for it: what is still open and what to do. `left` stays as it is.
_SAID = ("GTT ", "watching:", "positions flat", "The strategy is not running", kill_switch.PAPER_LATER)   # ── SETTINGS_KEPT_20270102 ── the last one
_CONTRACT, _LEG = re.compile(r"[A-Z]{3,}\w*\d[CP]E\b"), re.compile(r"^\S+ (?=[A-Z]{3,}\w*\d[CP]E\b)")


def _admin() -> bool:
    from app.api.closed_recent_routes import _is_admin
    return _is_admin()


def _plain(rep: dict) -> dict:
    out = dict(rep)
    if "detail" in out:
        lines = [str(d) for d in out["detail"] or []]
        out["detail"] = [d if d.startswith(_SAID) else _LEG.sub("", d) for d in lines
                         if d.startswith(_SAID) or (_CONTRACT.search(d) and "ERROR" not in d)]
    if str(out.get("error") or "").startswith("ADAPTER_ERROR"):
        out["error"] = "ADAPTER_ERROR"
    return out


@router.get("/api/kill/eligibility")
def kill_eligibility():
    out = kill_switch.eligibility()
    for sid, e in out.items():
        e["last"] = kill_switch.last(sid)       # ── ACCOUNT_GUARD_20261224 ── for a page whose own request broke off
    if _admin():
        return out
    # ── SNX_LIVE_SAFE_20261228 ── "LIVE trade": Sphinx with real money still out while its setting is PAPER or OFF
    return {sid: dict(e, last=e["last"] and _plain(e["last"]), reason="a LIVE trade is still open" if e["reason"].startswith(("LIVE group", "LIVE trade")) else e["reason"]) for sid, e in out.items()}


@router.post("/api/kill/{strategy_id}")
def kill_strategy(strategy_id: str):
    out = kill_switch.kill(strategy_id)
    return out if _admin() else _plain(out)
