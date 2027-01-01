# backend/app/jobs/bb3_live_eod.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": the 15:23 backstop UNDER the engine's own square-off
# (15:20 for a put on its slow exit, 15:21 for the rest; the engine's own backstop from 15:22). Beacon is exempt
# from the generic 15:25 paper sweep because its weekend call is held overnight on purpose, so this job is the
# line below the engine: it sells anything bought today except the weekend call.
from __future__ import annotations
from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import job_failed


def bb3_live_eod_job():
    try:
        from app.utils.market_hours import is_trading_day
        from datetime import date
        if not is_trading_day(date.today()):
            return
    except Exception:
        pass
    try:
        from app.engine.bb_v3.beacon_runtime import get_bb3_manager
        mgr = get_bb3_manager()
        pos = getattr(mgr, "pos", None)
        if pos is None or getattr(pos, "leg", None) == "weekend":
            return
        sym = pos.symbol
        own = "" if getattr(pos, "leaving", None) else " — the engine's own square-off did not run; investigate"      # ── BB3_LIVE_20261229 ── (it is at it, and has not got through)
        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen
        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through
            return
        mgr._alert("EOD_BACKSTOP", f"{sym}: the 15:23 check " + ("sold it" if done is not None else "could NOT sell it yet, the engine tries "
                   "again; look at Positions in Kite") + own, "critical")
    except Exception as e:
        write_audit_log(f"[BB3][EOD_JOB][ERR] {e!r}")
        job_failed("bb_v3_eod_backstop")
