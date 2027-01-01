# backend/app/jobs/snx_live_eod.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the 15:23 backstop UNDER the engine's own sales (morning 15:01, break 15:11;
# the engine's own backstop from 15:22). Sphinx is exempt from the generic 15:25 paper sweep because its weekend and evening trades are held
# overnight on purpose, so this job is the line below the engine: it sells anything but those two.
from __future__ import annotations
from app.event_bus.audit_logger import write_audit_log
from app.services.still_working import job_failed


def snx_live_eod_job():
    try:
        from app.utils.market_hours import is_trading_day
        from datetime import date
        if not is_trading_day(date.today()):
            return
    except Exception:
        pass
    try:
        from app.engine.snx_v1.sphinx_runtime import get_snx_manager
        mgr = get_snx_manager()
        pos = getattr(mgr, "pos", None)
        if pos is None or getattr(pos, "leg", None) in ("weekend", "evening"):      # ── SNX_WEEKEND_20261229 ── (sphinx_core.NIGHTS)
            return
        sym = pos.symbol
        own = "" if getattr(pos, "leaving", None) else " — the engine's own sale did not run; investigate"      # ── SNX_LIVE_SAFE_20261228 ── (it is at it, and has not got through)
        done = mgr.close_trade(reason="EOD")               # at what it sells for now, else the last price seen
        if done is None and mgr.pos is not pos:            # ── EMBER_F_20270101 ── the engine's own sale was running, and it is through
            return
        mgr._alert("EOD_BACKSTOP", f"{sym}: the 15:23 check " + ("sold it" if done is not None else "could NOT sell it yet, the engine tries "
                   "again; look at Positions in Kite") + own, "critical")
    except Exception as e:
        write_audit_log(f"[SNX][EOD_JOB][ERR] {e!r}")
        job_failed("snx_v1_eod_backstop")
