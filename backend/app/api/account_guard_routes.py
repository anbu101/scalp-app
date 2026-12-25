# backend/app/api/account_guard_routes.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-338, TD-339) HTTP shell over app/risk/account_guard.py.
#
#   GET  /api/guard/status     the "no new trades today" state, the limits, the last checked figure and
#                              the last "close everything" run. Memory only, cheap to poll; the trade book
#                              (and at most every 30 s the broker) is asked only for a strategy that run left open.
#   GET  /api/guard/open       what "close everything" would act on: strategy, legs, open P&L
#   POST /api/guard/stop       no new LIVE trades today
#   POST /api/guard/allow      allow new trades again
#   POST /api/guard/close_all  {"confirm": true}: the state above, then KILL for every LIVE strategy, in the
#                              background; follow it in /status. A second call does not start a second run.
#   POST /api/guard/limits     {"warn", "stop", "close"}: rupees, empty = off
#
# Open to every user of the machine, like the KILL button (api/kill_routes.py): they are the user's own
# safety controls. Not under /api/kill, where "/{strategy_id}" would take any second word as a strategy.

from fastapi import APIRouter, Body, HTTPException

from app.risk import account_guard as AG

router = APIRouter(prefix="/api/guard", tags=["account-guard"])


@router.get("/status")
def guard_status():
    return AG.status()


@router.get("/open")
def guard_open_list():
    return AG.close_list()


@router.post("/stop")
def guard_stop():
    return {**_saved(AG.stop_new_trades("button")), **AG.status()}


@router.post("/allow")
def guard_allow():
    if AG.closing():
        raise HTTPException(status_code=409, detail="Positions are being closed right now. Try again when it has finished.")
    return {**_saved(AG.allow_new_trades()), **AG.status()}


@router.post("/close_all")
def guard_close_all(body: dict = Body(default={})):
    if (body or {}).get("confirm") is not True:
        raise HTTPException(status_code=400, detail="Closing everything needs a confirmation.")
    return {"started": AG.start_close_all("button"), **AG.status()}


@router.post("/limits")
def guard_limits(body: dict = Body(...)):
    try:
        ok = AG.set_limits(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {**_saved(ok), **AG.status()}


def _saved(ok: bool) -> dict:
    return {"saved": bool(ok)}
