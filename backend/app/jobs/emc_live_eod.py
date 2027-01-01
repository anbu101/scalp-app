# backend/app/jobs/emc_live_eod.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember": the 15:17 backstop UNDER the engine's own sale at 15:01 (a trap after 90 minutes at the latest): it sells
# whatever is still open. The generic 15:25 sweep leaves Ember alone, as it leaves Sphinx and Beacon: it would write a real option that Zerodha has not sold yet off as sold;
# the engine tries on until 15:44 and at 09:16 the next morning.
from __future__ import annotations
from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import job_failed   # ── STILL_WORKING_20261224 ──


def emc_live_eod_job():
    try:
        from app.utils.market_hours import is_trading_day
        from datetime import date
        if not is_trading_day(date.today()):
            return
    except Exception:
        pass
    try:
        from app.engine.emc.emc_runtime import get_emc_manager
        mgr = get_emc_manager()
        pos = getattr(mgr, "pos", None)
        if pos is None:
            return
        sym = pos.symbol
        own = "" if getattr(pos, "leaving", None) else " — the engine's own sale did not run; investigate"      # (it is at it, and has not got through)
        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen
        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through
            return
        mgr._alert("EOD_BACKSTOP", f"{sym}: the 15:17 check " + ("sold it" if done is not None else "could NOT sell it yet, the engine tries "
                   "again; look at Positions in Kite") + own, "critical")
    except Exception as e:
        write_audit_log(f"[EMC][EOD_JOB][ERR] {e!r}")
        job_failed("emc_v1_eod_backstop")
