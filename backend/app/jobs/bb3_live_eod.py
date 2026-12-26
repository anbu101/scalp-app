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
        if mgr is None or mgr.pos is None or getattr(mgr.pos, "leg", None) == "weekend":
            return
        sym = getattr(mgr.pos, "symbol", None)
        ltp = None
        try:
            from app.marketdata.ltp_store import LTPStore
            ltp = LTPStore.get(sym)
        except Exception:
            pass
        mgr.close_trade(reason="EOD", ltp=ltp)
        mgr._alert("EOD_BACKSTOP", f"backstop closed {sym} at 15:23 — the engine's square-off did not run; investigate",
                   "critical")
    except Exception as e:
        write_audit_log(f"[BB3][EOD_JOB][ERR] {e!r}")
        job_failed("bb_v3_eod_backstop")
