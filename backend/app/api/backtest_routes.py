# backend/app/api/backtest_routes.py
#
# FastAPI routes for the backtest feature. Mount in api_server.py behind the
# SAME admin-license gate used for debug routes:
#
#     from app.api.backtest_routes import router as backtest_router
#     app.include_router(backtest_router, dependencies=[Depends(_require_admin_ui)])
#
# SECURITY NOTE: the backfill route hits the broker historical API and the run
# route exposes strategy behavior. It is admin-gated here. It must remain OFF
# the public Tailscale Funnel until the API auth audit is complete.
#
# Background-job model: backfill (~12 min) and run (seconds–minutes) execute in
# daemon threads. A single in-memory job registry tracks progress; the UI polls
# status. One job of each kind at a time (simple lock) — single-user app.

from __future__ import annotations

import threading
import time
import uuid
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.event_bus.audit_logger import write_audit_log

router = APIRouter(prefix="/api/backtest", tags=["backtest"])


# ----------------------------------------------------------------------
# In-memory job state (single-user app; not persisted across restarts)
# ----------------------------------------------------------------------
class _JobState:
    def __init__(self):
        self.lock = threading.Lock()
        self.backfill = {"running": False, "progress": None, "result": None,
                         "error": None, "started_at": None, "cancel": False}
        self.run = {"running": False, "progress": None, "result": None,
                    "error": None, "started_at": None, "run_id": None,
                    "cancel": False}
        # Dhan backfill (expired-options corpus fill) — data-only, backtest-scoped.
        self.dhan = {"running": False, "progress": None, "result": None,
                     "error": None, "started_at": None, "cancel": False}
        # ── STOCK_BACKFILL_UI ── per-stock spot+options corpus fill into
        # corpus/<UNDERLYING>.db (Dhan, data-only). Same job contract.
        self.stock_bf = {"running": False, "progress": None, "result": None,
                         "error": None, "started_at": None, "cancel": False,
                         "underlying": None}
        # BANKNIFTY futures backfill (continuous front-month series for BB).
        # ── SPOT_BACKFILL ── NIFTY index 1m job (sibling of the options job)
        self.spot = {"running": False, "progress": None, "result": None,
                     "error": None, "started_at": None, "cancel": False}
        self.dhan_fut = {"running": False, "progress": None, "result": None,
                         "error": None, "started_at": None, "cancel": False}
        # BANKNIFTY options backfill (per-contract ATM-band, for BB).
        self.bnf_opt = {"running": False, "progress": None, "result": None,
                        "error": None, "started_at": None, "cancel": False}


_JOBS = _JobState()


class _JobCancelled(Exception):
    """Raised inside a worker's progress callback to stop a running job."""
    pass


# ----------------------------------------------------------------------
# Request models
# ----------------------------------------------------------------------
class BackfillRequest(BaseModel):
    underlyings: list[str] = ["NIFTY"]
    lookback_days: int = 60
    forward_buffer_days: int = 14


class RunRequest(BaseModel):
    strategy_id: str = "SCALP_V1"
    underlying: str = "NIFTY"
    date_from: str            # YYYY-MM-DD
    date_to: str              # YYYY-MM-DD
    config_override: Optional[dict] = None

class RunMetaRequest(BaseModel):   # ── RUN_FAVOURITES_20260830 ──
    favourite: Optional[bool] = None
    note: Optional[str] = None

class DhanCredsRequest(BaseModel):
    client_id: str
    access_token: str


class DhanBackfillRequest(BaseModel):
    underlying: str = "NIFTY"
    date_from: str            # YYYY-MM-DD
    date_to: str              # YYYY-MM-DD
    atm_window: int = 10
    refetch: bool = False     # ── DAY_SOURCE_20261226 ── True: also days already stored or recorded here

class DhanFutBackfillRequest(BaseModel):
    underlying: str = "BANKNIFTY"
    date_from: str            # YYYY-MM-DD
    date_to: str              # YYYY-MM-DD

class BnfOptBackfillRequest(BaseModel):
    underlying: str = "BANKNIFTY"
    date_from: str            # YYYY-MM-DD
    date_to: str              # YYYY-MM-DD
    atm_band: int = 50        # ATM±band strikes (step 100)


class QueueJobRequest(BaseModel):
    strategy_id: str
    underlying: str = "NIFTY"
    date_from: str
    date_to: str
    config_override: dict
    label: str | None = None


# ── QUEUE_REORDER BEGIN ──
class QueueMoveRequest(BaseModel):
    direction: str    # "up" | "down" | "top"
# ── QUEUE_REORDER END ──

# ── REPORT_ENGINE BEGIN ──
class ReportRequest(BaseModel):
    run_ids: list[str]
    title: str | None = None
# ── REPORT_ENGINE END ──

# ----------------------------------------------------------------------
# BACKFILL
# ----------------------------------------------------------------------
@router.post("/backfill/start")
def backfill_start(req: BackfillRequest):
    with _JOBS.lock:
        if _JOBS.backfill["running"]:
            raise HTTPException(409, "A backfill is already running")
        _JOBS.backfill.update(running=True, progress=None, result=None,
                              error=None, started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.backtest.backfill.kite_backfill import run_backfill

            def _cb(p):
                _JOBS.backfill["progress"] = p
                # cooperative cancel: raising stops the backfill loop
                if _JOBS.backfill.get("cancel"):
                    raise _JobCancelled("backfill cancelled by user")

            result = run_backfill(
                underlyings=req.underlyings,
                lookback_days=req.lookback_days,
                forward_buffer_days=req.forward_buffer_days,
                progress_cb=_cb,
            )
            _JOBS.backfill["result"] = result
            if result.get("status") == "error":
                _JOBS.backfill["error"] = result.get("error")
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][BACKFILL_CANCELLED]")
            _JOBS.backfill["error"] = "cancelled"
        except Exception as e:
            write_audit_log(f"[BACKTEST_API][BACKFILL_ERR] {e!r}")
            _JOBS.backfill["error"] = str(e)
        finally:
            _JOBS.backfill["running"] = False
            _JOBS.backfill["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="backtest-backfill").start()
    return {"status": "started"}


@router.get("/backfill/status")
def backfill_status():
    b = _JOBS.backfill
    elapsed, eta, pct = _eta(b["progress"], b["started_at"], "done", "total")
    return {"running": b["running"], "progress": b["progress"],
            "result": b["result"], "error": b["error"],
            "started_at": b["started_at"],
            "elapsed_s": round(elapsed), "eta_s": round(eta) if eta is not None else None,
            "pct": round(pct, 1)}


# ----------------------------------------------------------------------
# RUN
# ----------------------------------------------------------------------
@router.post("/run/start")
def run_start(req: RunRequest):
    # ── WICK_PST_V1_REMOVAL ── WICK_V1 and PST_V1 retired from the backtest
    # surface. ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE retired too; the whole
    # pst_v1_engine signal stack is gone (pst_indicators stays: TMA/VET use it).
    # ── HA_SELL_REMOVAL_20260922 ── HA_SELL retired (never used); backtest_ha_sell_runner.py deleted.
    # ── STRAT_PRUNE_20261216 ── GC_V1, CBO_V1 and FVG_V1 removed from the app (runners deleted).
    if req.strategy_id not in ("SCALP_V1", "SCALP_V3", "SCALP_V5", "HA_V1", "IC_V1", "IC_V2", "IC_V3", "FIB_V1", "BB_V3", "SNX_V1", "IC_V4", "TSG_V1", "TSG_V2", "TMA_V1", "TMA_V2", "VAP_V1", "VET_V1", "BB_V1", "BB_V2", "BRK_V1", "ORV_V1", "ORB_V1", "STFC_V1", "EMC_V1"):   # ── STFC_OPT_20260913 ── ── FVG_V1_20260916 ── ── EMC_V1_20261011 ──   # ── IC3_BACKTEST_20261205 ──
        raise HTTPException(400, "Supported: SCALP_V1, SCALP_V3, SCALP_V5, HA_V1, IC_V1, IC_V2, IC_V3, FIB_V1, BB_V3, SNX_V1, IC_V4, TSG_V1, TSG_V2, TMA_V1, TMA_V2, VAP_V1, VET_V1, BB_V1, BB_V2, BRK_V1, ORV_V1, ORB_V1, STFC_V1, EMC_V1")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")

    with _JOBS.lock:
        if _JOBS.run["running"]:
            raise HTTPException(409, "A backtest is already running")
        _JOBS.run.update(running=True, progress=None, result=None,
                         error=None, started_at=time.time(), run_id=None,
                         cancel=False)

    def _worker():
        meta = {"strategy_id": req.strategy_id, "underlying": req.underlying,
                "date_from": req.date_from, "date_to": req.date_to,
                "created_at": int(time.time()),
                "config": (req.config_override or {})}   # ── LOT_COMP_ECHO_20260930 ── persist_run restores lot_comp_* from it
        try:
            from app.backtest.repo.backtest_repo import persist_run

            def _cb(p):
                _JOBS.run["progress"] = p
                if _JOBS.run.get("cancel"):
                    raise _JobCancelled("backtest cancelled by user")

            # ── AUDIT_MUTE BEGIN ── mute the runner replay (per-candle logging +
            # runner START/DONE/DIAG lines). Only the dispatch is wrapped; persist_run
            # and the RUN_ERR/RUN_CANCELLED audit lines stay OUTSIDE the mute so job
            # outcomes remain auditable. The flag defaults OFF and is restored on every
            # exit path, so live logging is unaffected.
            from app.event_bus.audit_logger import audit_muted
            with audit_muted():
                # ── RECORDED_SOURCE_FIX2_20261031 ── "Use recorded data": the Run
                # button's own dispatch chain hard-codes backtest.db per strategy,
                # so a recorded-data run is handed to queue_worker._dispatch_run_impl
                # (which builds the corpus ∪ recorder pack, sets the calendar, and
                # enforces the seam-check / NIFTY / 120-day rules). Same result
                # shape, persisted below exactly like any other run.
                # ── RECORDED_AUTO_20261216 ── no box any more: the same rule as a queued
                # run decides (queue_worker.recorded_wanted — range past the cutover, NIFTY,
                # passed seam check; data_source "recorded" / "dhan" still decide)
                from app.backtest import queue_worker as _QW
                if _QW.recorded_wanted(req.strategy_id, req.underlying, dt, req.config_override):
                    result = _QW._dispatch_run_impl(
                        strategy_id=req.strategy_id, underlying=req.underlying, df=df, dt=dt,
                        config=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False)) or {}
                    result.setdefault("strategy_id", req.strategy_id)
                    result.setdefault("config", {k: v for k, v in (req.config_override or {}).items() if k != "data_source"})
                elif req.strategy_id in ("BB_V1", "BB_V2"):
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.bb.backtest_bb_runner import run_bb_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    bb = run_bb_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        date_from=df, date_to=dt,
                        config=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    # adapt BB report → the persist/summary shape the UI expects
                    import uuid as _uuid
                    result = {
                        "run_id": str(_uuid.uuid4()),
                        "summary": bb["summary"],
                        "config": (req.config_override or {}),
                        "trades": bb["trades"],
                        "strategy_id": req.strategy_id,
                    }
                elif req.strategy_id == "SCALP_V3":
                    from app.backtest.runner.backtest_hedge_runner import run_hedge_backtest
                    result = run_hedge_backtest(
                        strategy_id=req.strategy_id, underlying=req.underlying,
                        date_from=df, date_to=dt,
                        config_override=req.config_override, progress_cb=_cb,
                    )
                elif req.strategy_id == "SCALP_V5":
                    # SCALP_V5: LONG option-BUYING, single instrument, 3m candles.
                    # Indicators run on the OPTION contract itself; entry = green ∧
                    # EMA8 crosses above EMA20_HIGH ∧ close>EMA20_HIGH; exit = first
                    # of EMA_EXIT / SL / TP / MAX_LOSS / MAX_PROFIT / EOD. The runner
                    # already returns run_id / summary / config / trades in the UI's
                    # render shape.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.scalpv5.backtest_scalpv5_runner import run_scalpv5_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    v5 = run_scalpv5_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": v5["run_id"],
                        "summary": v5["summary"],
                        "config": v5.get("config", (req.config_override or {})),
                        "trades": v5["trades"],
                        "strategy_id": req.strategy_id,
                    }
                elif req.strategy_id == "HA_V1":
                    # HA_V1: LONG option-BUYING, Heikin Ashi, 1-minute candles.
                    # Indicators (HA + EMA20-of-HA-low) run on the OPTION contract;
                    # entry = COND1/COND2/COND3 (HA pattern vs EMA20-low); exit =
                    # first of TP (intrabar 1m high) / SL (1m close <= sl) / EOD.
                    # SINGLE GLOBAL open trade with same-1m-candle highest-premium
                    # arbitration. The runner returns run_id / summary / config /
                    # trades in the UI's render shape.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.ha.backtest_ha_runner import run_ha_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    ha = run_ha_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": ha["run_id"],
                        "summary": ha["summary"],
                        "config": ha.get("config", (req.config_override or {})),
                        "trades": ha["trades"],
                        "strategy_id": req.strategy_id,
                    }
                # ── HA_SELL_REMOVAL_20260922 ── HA_SELL branch removed (strategy retired; runner deleted).
                elif req.strategy_id == "TMA_V1":
                    # ── TMA_V1 BEGIN ── triple-EMA (5/13/89 @5m) spot-signal
                    # option-BUYING; two independent conditions (C1 big-trend
                    # double-cross of EMA89, C2 EMA5×EMA13 inside the trend),
                    # per-condition premium cap / lots / daily cap / SL% / TP%,
                    # crossover-reversal + SL/TP + EOD exits. PST fill pair.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.tma.backtest_tma_runner import run_tma_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    tma = run_tma_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": tma["run_id"], "summary": tma["summary"],
                        "config": tma.get("config", (req.config_override or {})),
                        "trades": tma["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── the repack was dropping
                        # these two keys, so every runner abort surfaced as the
                        # generic "no data" fallback instead of its real reason
                        "aborted": tma.get("aborted"), "reason": tma.get("reason"),
                    }
                    # ── TMA_V1 END ──
                elif req.strategy_id == "TMA_V2":
                    # ── TMA_V2 BEGIN ── four-EMA STACK (13/55/89/144 @5m)
                    # spot signals; option BUY (trend side) or SELL opposite
                    # + hedge (V1 SPREAD mechanics); ONE slot; optional
                    # 13/89 crossover exit. Keep this chain in sync with
                    # queue_worker._dispatch_run_impl (two hand-maintained
                    # copies — the IC omission happened twice).
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.tma.backtest_tma_v2_runner import run_tma_v2_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    tma2 = run_tma_v2_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": tma2["run_id"], "summary": tma2["summary"],
                        "config": tma2.get("config", (req.config_override or {})),
                        "trades": tma2["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see TMA block above
                        "aborted": tma2.get("aborted"), "reason": tma2.get("reason"),
                    }
                    # ── TMA_V2 END ──
                elif req.strategy_id == "VAP_V1":
                    # ── VAP_V1 BEGIN ── anchored VWAP on the OPTION
                    # premium (5m signals, contracts fixed at 09:20 so the
                    # anchor never restarts); BUY the signal side or SELL
                    # the opposite side + same-side deeper-OTM hedge.
                    # Intraday only. Keep this chain in sync with
                    # queue_worker._dispatch_run_impl (two hand-maintained
                    # copies — the IC omission happened twice).
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.vap.backtest_vap_runner import run_vap_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    vap = run_vap_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": vap["run_id"], "summary": vap["summary"],
                        "config": vap.get("config", (req.config_override or {})),
                        "trades": vap["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see TMA block above
                        "aborted": vap.get("aborted"), "reason": vap.get("reason"),
                    }
                    # ── VAP_V1 END ──
                elif req.strategy_id == "BRK_V1":
                    # ── BRK_V1_20260830 BEGIN ── 09:25 premium breakout scalp:
                    # pick the CE and PE nearest-below ₹180 at 09:25, buy
                    # whichever CLOSES above ₹180 first between 09:30 and
                    # 09:35, SL −20 / TP +40 in premium, optional trail,
                    # EOD square-off. One trade a day. Keep this chain in
                    # sync with queue_worker._dispatch_run_impl — two
                    # hand-maintained copies.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.brk.backtest_brk_runner import run_brk_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    brk = run_brk_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": brk["run_id"], "summary": brk["summary"],
                        "config": brk.get("config", (req.config_override or {})),
                        "trades": brk["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see the TMA block
                        "aborted": brk.get("aborted"), "reason": brk.get("reason"),
                    }
                    # ── BRK_V1_20260830 END ──
                elif req.strategy_id == "FIB_V1":
                    # ── FIB_V1_20261224 ── "Firebird", opening-candle Fibonacci breakout, backtest only.
                    # Same arm in queue_worker._dispatch_run_impl.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.fib.backtest_fib_runner import run_fib_backtest
                    result = run_fib_backtest(
                        db_path=str(APP_HOME / "backtest" / "backtest.db"), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                elif req.strategy_id == "BB_V3":
                    # ── BB3_BACKTEST_20261226 ── "Beacon", BankNifty monthly options (TD-370).
                    # Same arm in queue_worker._dispatch_run_impl.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.bb3.backtest_bb3_runner import run_bb3_backtest
                    result = run_bb3_backtest(
                        db_path=str(APP_HOME / "backtest" / "backtest.db"), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                elif req.strategy_id == "SNX_V1":
                    # ── SNX_V1_20261228 ── "Sphinx", Sensex weekly options, bought (TD-390).
                    # Same arm in queue_worker._dispatch_run_impl.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.snx.backtest_snx_runner import run_snx_backtest
                    result = run_snx_backtest(
                        db_path=str(APP_HOME / "backtest" / "backtest.db"), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                elif req.strategy_id == "STFC_V1":
                    # ── STFC_OPT_20260913 BEGIN ── SuperTrend flip-confirm on
                    # index SPOT (tf bars), ATM±offset weekly option BUY at the
                    # trade bar's 1m open, premium SL/TP + candle-close or
                    # N-minute time exit, one position at a time. Keep this
                    # chain in sync with queue_worker._dispatch_run_impl —
                    # two hand-maintained copies.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.stfc.backtest_stfc_runner import run_stfc_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    stf = run_stfc_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": stf["run_id"], "summary": stf["summary"],
                        "config": stf.get("config", (req.config_override or {})),
                        "trades": stf["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see the TMA block
                        "aborted": stf.get("aborted"), "reason": stf.get("reason"),
                    }
                    # ── STFC_OPT_20260913 END ──
                elif req.strategy_id == "EMC_V1":
                    # ── EMC_V1_20261011 BEGIN ── "Ember": NIFTY spot EMA(9/21)
                    # cross on candle close arms the weekly CE/PE picked by
                    # premium band; the option's own EMA(9/21) alignment buys
                    # it. Premium-point SL/TP (+ optional trail), opposite-cross
                    # exit, cutoff/EOD, daily trade + losing-trade caps. Keep this
                    # chain in sync with queue_worker._dispatch_run_impl — two
                    # hand-maintained copies.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.emc.backtest_emc_runner import run_emc_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    emc = run_emc_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": emc["run_id"], "summary": emc["summary"],
                        "config": emc.get("config", (req.config_override or {})),
                        "trades": emc["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see the TMA block
                        "aborted": emc.get("aborted"), "reason": emc.get("reason"),
                    }
                    # ── EMC_V1_20261011 END ──
                elif req.strategy_id == "ORB_V1":
                    # ── ORB_V1_20260903 BEGIN ── "Outrider" static opening-range
                    # breakout: touch of the ORB high/low buys the
                    # continuation side (CE up / PE down) at the next 1m
                    # open; CBO premium target, spot range/points stop plus
                    # optional premium stop, re-arm after a tf close back
                    # inside, max 2/day. Keep this chain in sync with
                    # queue_worker._dispatch_run_impl — two hand-maintained
                    # copies.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.orb.backtest_orb_runner import run_orb_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    orb = run_orb_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": orb["run_id"], "summary": orb["summary"],
                        "config": orb.get("config", (req.config_override or {})),
                        "trades": orb["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see the TMA block
                        "aborted": orb.get("aborted"), "reason": orb.get("reason"),
                    }
                    # ── ORB_V1_20260903 END ──
                elif req.strategy_id == "ORV_V1":
                    # ── ORV_V1_20260903 BEGIN ── "Orbit" ORB-Reversal: opening-range
                    # high/low over orb_minutes; trade only when the range
                    # exceeds atr_pct% of the daily ATR; a close outside the
                    # range arms a side and a reversal candle (hammer /
                    # shooting star / engulfing) BUYS the nearest-below-premium
                    # weekly option at the next bar's open. SPOT-level SL/TP,
                    # EOD square-off, max 2 trades/day. Keep this chain in
                    # sync with queue_worker._dispatch_run_impl — two
                    # hand-maintained copies.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.orv.backtest_orv_runner import run_orv_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    orv = run_orv_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": orv["run_id"], "summary": orv["summary"],
                        "config": orv.get("config", (req.config_override or {})),
                        "trades": orv["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see the TMA block
                        "aborted": orv.get("aborted"), "reason": orv.get("reason"),
                    }
                    # ── ORV_V1_20260903 END ──
                elif req.strategy_id == "VET_V1":
                    # ── VET_V1 BEGIN ── dual-EMA trend follower with an
                    # SMA±ATR regime filter on SPOT (5m/15m); option
                    # BUYING, weeklies for indexes and monthlies for
                    # stocks. Positions CARRY OVERNIGHT by default (the
                    # source is a swing system) — EOD square, SL and TP
                    # are OPTIONAL overlays, off in the baseline config.
                    # Keep this chain in sync with
                    # queue_worker._dispatch_run_impl (two hand-maintained
                    # copies — the IC omission happened twice).
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.vet.backtest_vet_runner import run_vet_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    vet = run_vet_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": vet["run_id"], "summary": vet["summary"],
                        "config": vet.get("config", (req.config_override or {})),
                        "trades": vet["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see TMA block above
                        "aborted": vet.get("aborted"), "reason": vet.get("reason"),
                    }
                    # ── VET_V1 END ──
                elif req.strategy_id in ("TSG_V1", "TSG_V2"):   # ── TSG_V2_20261216 ── same runner, V2 rules by config
                    # ── TSG_V1 BEGIN ── time strangle + hedges: 4 legs at a
                    # fixed entry time, combined-MTM target OR EOD exit. No
                    # per-leg SL/TP. Keep this chain in sync with
                    # queue_worker._dispatch_run_impl (two hand-maintained
                    # copies — the IC omission happened twice, same lesson).
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.tsg.backtest_tsg_runner import run_tsg_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    tsg = run_tsg_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": tsg["run_id"], "summary": tsg["summary"],
                        "config": tsg.get("config", (req.config_override or {})),
                        "trades": tsg["trades"], "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see TMA block above
                        "aborted": tsg.get("aborted"), "reason": tsg.get("reason"),
                    }
                    # ── TSG_V1 END ──
                elif req.strategy_id == "IC_V3":
                    # ── IC3_BACKTEST_20261205 ── IC_V3 ("Ionic"), backtest only.
                    # Keep in sync with queue_worker._dispatch_run_impl.
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.ic3.backtest_ic3_runner import run_ic3_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    ic3 = run_ic3_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": ic3["run_id"], "summary": ic3["summary"],
                        "config": ic3.get("config", (req.config_override or {})),
                        "trades": ic3["trades"], "strategy_id": req.strategy_id,
                        "aborted": ic3.get("aborted"), "reason": ic3.get("reason"),
                    }
                elif req.strategy_id in ("IC_V1", "IC_V2", "IC_V4"):   # ── IC4_ICEFIELD_20261211 ──
                    # IC_V1: iron condor — decision logic in ic_v1_engine
                    # (pure, unit-tested); runner does corpus/charges/DIAG.
                    # ── IC_V2 ── same runner, same engine: the CONFIG carries
                    # exit_mode=NEXT_OPEN + adjust_on_sl, so one dispatch arm
                    # serves both and an IC_V1 config still takes the legacy
                    # branch inside the runner. Keep this chain in sync with
                    # queue_worker._dispatch_run_impl — they are two hand-
                    # maintained copies and they HAVE drifted (this fix, and
                    # the queue's missing arm, were the same omission twice).
                    from app.utils.app_paths import APP_HOME
                    from app.backtest.ic.backtest_ic_runner import run_ic_backtest
                    db = APP_HOME / "backtest" / "backtest.db"
                    icr = run_ic_backtest(
                        db_path=str(db), strategy_id=req.strategy_id,
                        underlying=req.underlying, date_from=df, date_to=dt,
                        config_override=(req.config_override or {}), progress_cb=_cb,
                        cancel_cb=lambda: _JOBS.run.get("cancel", False),
                    )
                    result = {
                        "run_id": icr["run_id"],
                        "summary": icr["summary"],
                        "config": icr.get("config", (req.config_override or {})),
                        "trades": icr["trades"],
                        "strategy_id": req.strategy_id,
                        # ── ABORT_REASON_PASSTHROUGH ── see TMA block above
                        "aborted": icr.get("aborted"), "reason": icr.get("reason"),
                    }
                else:
                    from app.backtest.runner.backtest_runner import run_backtest
                    result = run_backtest(
                        strategy_id=req.strategy_id, underlying=req.underlying,
                        date_from=df, date_to=dt,
                        config_override=req.config_override, progress_cb=_cb,
                    )
            # ── AUDIT_MUTE END ──
            # ── AUDIT_FIXES_20261224 BEGIN ── (DEF-248) a stopped run. The runners
            # leave their loop on the cancel flag and hand back the days they did, so
            # without this check half a run was stored as "done". Same as the queue
            # (queue_worker._run_one): the run is stored as cancelled, without results.
            if _JOBS.run.get("cancel"):
                from app.backtest.repo.backtest_repo import mark_run_error
                mark_run_error(result.get("run_id") or str(uuid.uuid4()), "cancelled", meta)
                write_audit_log(f"[BACKTEST_API][RUN_CANCELLED] {req.strategy_id}")
                _JOBS.run["error"] = "cancelled"
                return
            # ── AUDIT_FIXES_20261224 END ──
            # ── ABORTED_RUN_GUARD BEGIN ── runners return {run_id: None,
            # aborted: True, reason: ...} when the corpus has no data for the
            # range. Persisting that shape mints a backtest_runs row with a
            # NULL run_id — a ghost the UI shows as all-zeros and can never
            # open or delete ("run not found"). Surface the reason as the job
            # error instead; nothing is persisted.
            if result.get("aborted") or not result.get("run_id"):
                reason = result.get("reason") or "aborted: no data for the requested range"
                write_audit_log(f"[BACKTEST_API][RUN_ABORTED] {req.strategy_id} — {reason}")
                _JOBS.run["error"] = reason
                return
            # ── ABORTED_RUN_GUARD END ──
            result["meta"] = meta
            persist_run(result)
            _JOBS.run["run_id"] = result["run_id"]
            # return a JSON-safe summary (trades are dataclasses) for the UI
            _JOBS.run["result"] = {
                "run_id": result["run_id"],
                "summary": result["summary"],
                "config": result["config"],
            }
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][RUN_CANCELLED]")
            _JOBS.run["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][RUN_ERR] {e!r}\n{traceback.format_exc()}")
            _JOBS.run["error"] = str(e)
            try:
                from app.backtest.repo.backtest_repo import mark_run_error
                mark_run_error(str(uuid.uuid4()), str(e), meta)
            except Exception:
                pass
        finally:
            _JOBS.run["running"] = False
            _JOBS.run["cancel"] = False
            # Defensive: ensure the backtest config override never outlives the
            # job, even on exception/cancel (the runner clears on the normal
            # path; this is belt-and-suspenders for the worker thread).
            try:
                from app.config.strategy_loader import clear_backtest_config_override
                clear_backtest_config_override()
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True, name="backtest-run").start()
    return {"status": "started"}


def _eta(progress, started_at, done_key, total_key):
    """Tentative ETA in seconds from elapsed × remaining/done. Returns
    (elapsed_s, eta_s, pct). For the backtest run, blends day-level progress
    with intra-day minute progress so a SINGLE-day run still animates smoothly
    instead of jumping from 0 to 100 (minute/minutes_total, when present)."""
    if not started_at:
        return (0, None, 0.0)
    elapsed = max(0.0, time.time() - started_at)
    if not progress:
        return (elapsed, None, 0.0)
    done = progress.get(done_key) or 0
    total = progress.get(total_key) or 0
    if total <= 0:
        return (elapsed, None, 0.0)

    # Fine-grained fraction: (completed_days + fraction_of_current_day) / total.
    minute = progress.get("minute")
    minutes_total = progress.get("minutes_total")
    if minute is not None and minutes_total:
        # `done` here is the current day index (1-based). Completed days =
        # done-1; add the current day's minute fraction.
        day_frac = min(1.0, float(minute) / float(minutes_total))
        completed = max(0, done - 1) + day_frac
        frac = completed / total
    else:
        frac = done / total

    frac = max(0.0, min(1.0, frac))
    pct = 100.0 * frac
    if frac <= 0.0:
        return (elapsed, None, pct)
    eta = elapsed * (1.0 - frac) / frac
    return (elapsed, eta, pct)


@router.get("/run/status")
def run_status():
    r = _JOBS.run
    elapsed, eta, pct = _eta(r["progress"], r["started_at"], "day", "total_days")
    return {"running": r["running"], "progress": r["progress"],
            "result": r["result"], "error": r["error"],
            "started_at": r["started_at"], "run_id": r["run_id"],
            "elapsed_s": round(elapsed), "eta_s": round(eta) if eta is not None else None,
            "pct": round(pct, 1)}


@router.post("/run/cancel")
def run_cancel():
    if not _JOBS.run["running"]:
        return {"status": "not_running"}
    _JOBS.run["cancel"] = True
    return {"status": "cancelling"}


@router.post("/backfill/cancel")
def backfill_cancel():
    if not _JOBS.backfill["running"]:
        return {"status": "not_running"}
    _JOBS.backfill["cancel"] = True
    return {"status": "cancelling"}


# ----------------------------------------------------------------------
# DHAN BACKFILL (expired-options corpus fill) — DATA-ONLY, backtest-scoped.
# Dhan is used ONLY to backfill historical option candles into backtest.db.
# It is NEVER an order/trade path. Credentials live in a backtest-scoped file,
# separate from the live Zerodha connection.
# ----------------------------------------------------------------------
import json as _json
from pathlib import Path as _Path


def _dhan_creds_path() -> "_Path":
    from app.utils.app_paths import STATE_DIR
    return STATE_DIR / "dhan_creds.json"


def _load_dhan_creds() -> Optional[dict]:
    p = _dhan_creds_path()
    if not p.exists():
        return None
    try:
        d = _json.loads(p.read_text())
        if d.get("client_id") and d.get("access_token"):
            return d
    except Exception:
        return None
    return None


@router.post("/dhan/creds")
def dhan_save_creds(req: DhanCredsRequest):
    """Persist Dhan data-API credentials (backfill-only). Token is 24h; the user
    re-pastes when it expires. Stored in the backtest-scoped state file."""
    from app.utils.app_paths import STATE_DIR
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = _dhan_creds_path()
    # Atomic write.
    import os, tempfile
    fd, tmp = tempfile.mkstemp(dir=str(STATE_DIR), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(_json.dumps({"client_id": req.client_id.strip(),
                                 "access_token": req.access_token.strip()}))
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, str(p))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    write_audit_log("[BACKTEST_API][DHAN] credentials saved (data-only)")
    return {"status": "saved"}


@router.get("/dhan/status")
def dhan_status():
    d = _JOBS.dhan
    creds = _load_dhan_creds()
    elapsed, eta, pct = _eta(d["progress"], d["started_at"], "done", "planned")
    return {"creds_set": creds is not None,
            "client_id": (creds or {}).get("client_id"),
            "running": d["running"], "progress": d["progress"],
            "result": d["result"], "error": d["error"],
            "started_at": d["started_at"],
            "elapsed_s": round(elapsed),
            "eta_s": round(eta) if eta is not None else None,
            "pct": round(pct, 1)}


# ── SPOT_BACKFILL BEGIN ── NIFTY index 1m → corpus (SPOT rows). Same creds,
# same job pattern as the options backfill; module has zero order capability.
class DhanSpotBackfillRequest(BaseModel):
    date_from: str
    date_to: str
    refetch: bool = False     # ── DAY_SOURCE_20261226 ── True: also recorder-era days that already hold spot


def _spot_days_to_keep(db, df, dt, refetch: bool = False) -> set:
    """── DAY_SOURCE_20261226 ── from the recorder's first day on, a day that already holds
    a whole day of spot candles (in backtest.db or in the recorder) keeps them: results of
    runs over days recorded here do not move when later months are downloaded. Earlier
    days are downloaded again as before (that is how a bad day is repaired)."""
    if refetch:
        return set()
    try:
        from app.recorder import rec_db as _RD
        from app.backtest.util import day_source as _DS
        from app.backtest.queue_worker import _recorded_cutover
        lo = max(df, _recorded_cutover(_RD))
        if lo > dt:
            return set()
        return _DS.spot_days_held([p for p in (db, _RD.db_path()) if _Path(str(p)).exists()], lo.isoformat(), dt.isoformat())
    except Exception:
        return set()


@router.post("/dhan/spot/start")
def dhan_spot_start(req: DhanSpotBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")

    with _JOBS.lock:
        if _JOBS.spot["running"]:
            raise HTTPException(409, "A spot backfill is already running")
        _JOBS.spot.update(running=True, progress=None, result=None,
                          error=None, started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.utils.app_paths import APP_HOME
            from app.backtest.dhan.dhan_spot_backfill import backfill_nifty_spot
            db = APP_HOME / "backtest" / "backtest.db"

            def _cb(p):
                _JOBS.spot["progress"] = p
                if _JOBS.spot.get("cancel"):
                    raise _JobCancelled("spot backfill cancelled by user")

            report = backfill_nifty_spot(
                db_path=str(db), client_id=creds["client_id"],
                access_token=creds["access_token"],
                date_from=df, date_to=dt, progress_cb=_cb,
                cancel_cb=lambda: _JOBS.spot.get("cancel", False),
                skip_days=_spot_days_to_keep(db, df, dt, req.refetch),
            )
            _JOBS.spot["result"] = report
            if report.get("cancelled"):
                _JOBS.spot["error"] = "cancelled"
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][SPOT] backfill cancelled")
            _JOBS.spot["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][SPOT] backfill error: {e!r}\n{traceback.format_exc()}")
            _JOBS.spot["error"] = str(e)
        finally:
            _JOBS.spot["running"] = False
            _JOBS.spot["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="dhan-spot-backfill").start()
    return {"status": "started"}


@router.get("/dhan/spot/status")
def dhan_spot_status():
    d = _JOBS.spot
    prog = d.get("progress") or {}
    pct = None
    if prog.get("total_chunks"):
        pct = round(100.0 * prog.get("chunk", 0) / prog["total_chunks"], 1)
    return {"running": d["running"], "progress": prog, "pct": pct,
            "result": d.get("result"), "error": d.get("error"),
            "started_at": d.get("started_at")}


@router.post("/dhan/spot/cancel")
def dhan_spot_cancel():
    if not _JOBS.spot["running"]:
        return {"status": "not_running"}
    _JOBS.spot["cancel"] = True
    return {"status": "cancelling"}
# ── SPOT_BACKFILL END ──


@router.post("/dhan/backfill/start")
def dhan_backfill_start(req: DhanBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")

    with _JOBS.lock:
        if _JOBS.dhan["running"]:
            raise HTTPException(409, "A Dhan backfill is already running")
        _JOBS.dhan.update(running=True, progress=None, result=None,
                          error=None, started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.utils.app_paths import APP_HOME
            from app.backtest.dhan.dhan_client import DhanDataClient
            from app.backtest.dhan.dhan_backfill import backfill_nifty_dhan
            db = APP_HOME / "backtest" / "backtest.db"

            client = DhanDataClient(creds["client_id"], creds["access_token"])

            def _cb(p):
                _JOBS.dhan["progress"] = p
                if _JOBS.dhan.get("cancel"):
                    raise _JobCancelled("dhan backfill cancelled by user")

            # ── DAY_SOURCE_20261226 ── a day this machine recorded whole keeps its recorded
            # candles (the download is not asked for it); a day already stored is not asked again
            from app.backtest.util import day_source as _DS
            report = backfill_nifty_dhan(
                db_path=str(db), client=client,
                date_from=df, date_to=dt, atm_window=int(req.atm_window),
                progress_cb=_cb,
                cancel_cb=lambda: _JOBS.dhan.get("cancel", False),
                skip_days=None if req.refetch else _DS.recorded_clean_days(),
                refetch=bool(req.refetch),
            )
            _JOBS.dhan["result"] = report
            if report.get("errors"):
                # surface count but don't treat as fatal
                write_audit_log(f"[BACKTEST_API][DHAN] backfill finished with "
                                f"{len(report['errors'])} call errors")
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][DHAN] backfill cancelled")
            _JOBS.dhan["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][DHAN] backfill error: {e!r}\n{traceback.format_exc()}")
            _JOBS.dhan["error"] = str(e)
        finally:
            _JOBS.dhan["running"] = False
            _JOBS.dhan["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="dhan-backfill").start()
    return {"status": "started"}


# ── CORPUS_INVENTORY BEGIN ── what data exists locally: main backtest.db +
# every corpus/<U>.db, grouped underlying × kind (SPOT / OPTIONS / anything
# else verbatim). A full GROUP-BY over the 27M-row main db costs seconds, so
# results are cached per db file keyed on (mtime, size) — a db is re-scanned
# only after it actually changed (i.e. after a backfill). Read-only.
import json as _json


def _scan_corpus_db(path) -> list:
    import sqlite3 as _sq
    conn = _sq.connect(f"file:{path}?mode=ro", uri=True, timeout=15)
    try:
        # ── COMPACT_CANDLES_20261225 ── the same six figures from either format (the usual statement is unchanged)
        from app.backtest.util import compact_store as _cs
        out = []
        for u, kind, rows, days, t0, t1 in _cs.inventory_rows(conn):
            from datetime import datetime as _dt, timezone as _tz, timedelta as _td
            ist = _tz(_td(hours=5, minutes=30))
            out.append({"underlying": u, "kind": kind, "rows": rows,
                        "days": days,
                        "date_from": _dt.fromtimestamp(t0, ist).date().isoformat(),
                        "date_to": _dt.fromtimestamp(t1, ist).date().isoformat()})
        return out
    finally:
        conn.close()


@router.get("/corpus-inventory")
def corpus_inventory(refresh: bool = False):
    from app.utils.app_paths import APP_HOME
    base = APP_HOME / "backtest"
    cache_path = base / "corpus_inventory_cache.json"
    try:
        cache = _json.loads(cache_path.read_text()) if cache_path.exists() else {}
    except Exception:
        cache = {}
    dbs = []
    main = base / "backtest.db"
    if main.exists():
        dbs.append(main)
    corpus_dir = base / "corpus"
    if corpus_dir.exists():
        dbs.extend(sorted(p for p in corpus_dir.glob("*.db")))
    # ── DATA_RECORDER_20261029 ── the recorder DB (NIFTY, Kite) as its own rows;
    # small, so it is rescanned on every call (its WAL keeps the main file's
    # mtime still between checkpoints).
    _rec = base / "recorder" / "NIFTY.db"   # ── CHECKS_LAYOUT_20261029 ── beside backtest.db
    if _rec.exists():
        dbs.append(_rec)
    items, dirty = [], False
    for p in dbs:
        try:
            st = p.stat()
            wal = p.with_name(p.name + "-wal")
            size = st.st_size + (wal.stat().st_size if wal.exists() else 0)
            key = str(p)
            c = cache.get(key)
            if refresh or p.parent.name == "recorder" or not c or c.get("mtime") != st.st_mtime_ns                     or c.get("bytes") != st.st_size:
                groups = _scan_corpus_db(p)
                cache[key] = {"mtime": st.st_mtime_ns, "bytes": st.st_size,
                              "groups": groups}
                dirty = True
            for g in cache[key]["groups"]:
                items.append({**g, "db_name": (f"recorder/{p.name}" if p.parent.name == "recorder" else p.name),   # ── DATA_RECORDER_20261029 ──
                              "db_path": str(p),
                              "size_gb": round(size / 1e9, 2)})
        except Exception as e:                              # noqa: BLE001
            items.append({"underlying": p.stem, "kind": "ERROR",
                          "error": str(e), "db_name": p.name,
                          "db_path": str(p), "rows": 0})
    if dirty:
        try:
            cache_path.write_text(_json.dumps(cache))
        except Exception:
            pass
    return {"ok": True, "items": items}
# ── CORPUS_INVENTORY END ──


# ── STOCK_BACKFILL_UI BEGIN ── one F&O stock's SPOT 1m + expired MONTHLY
# options → corpus/<U>.db. Wraps app.backtest.dhan.stock_backfill (the CLI
# module) in the standard background-job contract. DATA-ONLY, Dhan creds
# shared with the NIFTY backfill.
class StockBackfillRequest(BaseModel):
    underlying: str
    date_from: str
    date_to: str
    atm_window: int = 10
    do_spot: bool = True
    do_options: bool = True


@router.post("/stock-backfill/start")
def stock_backfill_start(req: StockBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    und = (req.underlying or "").upper().strip()
    if not und or und in ("NIFTY", "BANKNIFTY"):
        raise HTTPException(400, "Give an F&O STOCK symbol (indexes use the "
                                 "NIFTY backfills above)")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")
    if not req.do_spot and not req.do_options:
        raise HTTPException(400, "Nothing to do — enable spot and/or options")

    with _JOBS.lock:
        if _JOBS.stock_bf["running"]:
            raise HTTPException(409, "A stock backfill is already running")
        _JOBS.stock_bf.update(running=True, progress=None, result=None,
                              error=None, started_at=time.time(), cancel=False,
                              underlying=und)

    def _worker():
        try:
            from app.utils.app_paths import APP_HOME
            from app.backtest.dhan.dhan_client import DhanDataClient
            from app.backtest.dhan.stock_backfill import (
                resolve_stock_ids, backfill_stock_spot,
                backfill_stock_options, coverage_report)
            corpus_dir = APP_HOME / "backtest" / "corpus"
            corpus_dir.mkdir(parents=True, exist_ok=True)
            db = corpus_dir / f"{und}.db"

            client = DhanDataClient(creds["client_id"], creds["access_token"])
            tok = client.check_token()
            if not tok.get("ok"):
                raise RuntimeError(f"Dhan token pre-flight failed: {tok.get('reason')}")

            _JOBS.stock_bf["progress"] = {"phase": "resolve"}
            ids = resolve_stock_ids(und)

            def _cb(p):
                _JOBS.stock_bf["progress"] = p
                if _JOBS.stock_bf.get("cancel"):
                    raise _JobCancelled("stock backfill cancelled by user")

            report = {"underlying": und, "lot_size": ids["lot_size"],
                      "db": str(db)}
            # ── STOCK_LOT_AUTO_20260828 ── stamp the lot onto the corpus so the DB is
            # self-describing: a runner can then size correctly with no
            # network and no code entry for this symbol. Best-effort.
            try:
                from app.backtest.util.lot_sizes import write_corpus_meta
                from datetime import date as _d
                write_corpus_meta(
                    str(db), underlying=und, lot_size=ids["lot_size"],
                    lot_size_asof=_d.today().isoformat(),
                    eq_security_id=ids["eq_security_id"],
                    underlying_security_id=ids["underlying_security_id"])
            except Exception:
                pass
            if req.do_spot:
                report["spot"] = backfill_stock_spot(
                    db_path=str(db), client_id=creds["client_id"],
                    access_token=creds["access_token"], underlying=und,
                    eq_security_id=ids["eq_security_id"],
                    date_from=df, date_to=dt, progress_cb=_cb,
                    cancel_cb=lambda: _JOBS.stock_bf.get("cancel", False))
                if report["spot"].get("cancelled"):
                    raise _JobCancelled("cancelled")
            if req.do_options:
                report["options"] = backfill_stock_options(
                    db_path=str(db), client=client, underlying=und,
                    underlying_security_id=ids["underlying_security_id"],
                    date_from=df, date_to=dt,
                    atm_window=int(req.atm_window), progress_cb=_cb,
                    cancel_cb=lambda: _JOBS.stock_bf.get("cancel", False))
                if report["options"].get("cancelled"):
                    raise _JobCancelled("cancelled")
            report["coverage"] = coverage_report(str(db), und)
            _JOBS.stock_bf["result"] = report
        except _JobCancelled:
            write_audit_log(f"[BACKTEST_API][STOCK_BF] {und} cancelled")
            _JOBS.stock_bf["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][STOCK_BF] {und} error: {e!r}\n"
                            f"{traceback.format_exc()}")
            _JOBS.stock_bf["error"] = str(e)
        finally:
            _JOBS.stock_bf["running"] = False
            _JOBS.stock_bf["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="stock-backfill").start()
    return {"status": "started", "underlying": und}


@router.get("/stock-backfill/status")
def stock_backfill_status():
    j = _JOBS.stock_bf
    prog = j.get("progress") or {}
    pct = None
    if prog.get("phase") == "options" and prog.get("planned"):
        pct = round(100.0 * prog.get("done", 0) / prog["planned"], 1)
    elif prog.get("phase") == "spot" and prog.get("total_chunks"):
        pct = round(100.0 * prog.get("chunk", 0) / prog["total_chunks"], 1)
    return {"running": j["running"], "underlying": j.get("underlying"),
            "progress": prog, "pct": pct, "result": j.get("result"),
            "error": j.get("error")}


@router.post("/stock-backfill/cancel")
def stock_backfill_cancel():
    if not _JOBS.stock_bf["running"]:
        return {"status": "not_running"}
    _JOBS.stock_bf["cancel"] = True
    return {"status": "cancelling"}
# ── STOCK_BACKFILL_UI END ──


# ── BNF_BACKFILL_20261225 BEGIN ── BANKNIFTY spot 1m + expired options (front
# monthly, and front weekly up to Nov 2024) → corpus/BANKNIFTY.db, from Dhan
# with the index id 25 (TD-354). Same job contract as the stock backfill.
# DATA-ONLY. A second run skips the pieces that are already stored.
class BankNiftyBackfillRequest(BaseModel):
    date_from: str
    date_to: str
    atm_window: int = 10
    do_spot: bool = True
    do_monthly: bool = True
    do_weekly: bool = True


_BNF_BF = {"running": False, "progress": None, "result": None, "error": None,
           "started_at": None, "cancel": False}


def _bnf_bf_db():
    from app.utils.app_paths import APP_HOME
    return APP_HOME / "backtest" / "corpus" / "BANKNIFTY.db"


def _bnf_bf_dates(date_from: str, date_to: str):
    try:
        df = datetime.strptime(date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(date_to, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "The To date is before the From date")
    return df, dt


@router.get("/banknifty-backfill/plan")
def banknifty_backfill_plan(date_from: str, date_to: str, do_spot: bool = True,
                            do_monthly: bool = True, do_weekly: bool = True,
                            atm_window: int = 10):
    """Requests and disk a fresh run of this range needs, and the free disk."""
    from app.backtest.dhan.banknifty_backfill import plan, free_gb, MIN_FREE_GB
    df, dt = _bnf_bf_dates(date_from, date_to)
    p = plan(df, dt, do_spot=do_spot, do_monthly=do_monthly, do_weekly=do_weekly,
             atm_window=atm_window)
    free = round(free_gb(str(_bnf_bf_db())), 1)
    return {**p, "free_gb": free, "min_free_gb": MIN_FREE_GB,
            "enough": free - p["est_gb"] >= MIN_FREE_GB}


@router.post("/banknifty-backfill/start")
def banknifty_backfill_start(req: BankNiftyBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    df, dt = _bnf_bf_dates(req.date_from, req.date_to)
    if not (req.do_spot or req.do_monthly or req.do_weekly):
        raise HTTPException(400, "Nothing to do — tick spot, monthly or weekly")
    from app.backtest.dhan.banknifty_backfill import free_gb, MIN_FREE_GB
    db = _bnf_bf_db()
    if free_gb(str(db)) < MIN_FREE_GB:
        raise HTTPException(400, f"Only {free_gb(str(db)):.1f} GB is free on the disk; "
                                 f"this needs at least {MIN_FREE_GB} GB free to start")
    with _JOBS.lock:
        if _BNF_BF["running"]:
            raise HTTPException(409, "A BANKNIFTY backfill is already running")
        _BNF_BF.update(running=True, progress=None, result=None, error=None,
                       started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.backtest.dhan.banknifty_backfill import run_banknifty_backfill

            def _cb(p):
                if p.get("phase") != (_BNF_BF.get("progress") or {}).get("phase"):
                    _BNF_BF["started_at"] = time.time()      # time left is per phase
                _BNF_BF["progress"] = p
                if _BNF_BF.get("cancel"):
                    raise _JobCancelled("banknifty backfill cancelled by user")

            report = run_banknifty_backfill(
                db_path=str(db), client_id=creds["client_id"],
                access_token=creds["access_token"], date_from=df, date_to=dt,
                do_spot=req.do_spot, do_monthly=req.do_monthly,
                do_weekly=req.do_weekly, atm_window=int(req.atm_window),
                progress_cb=_cb, cancel_cb=lambda: _BNF_BF.get("cancel", False))
            if report.get("cancelled"):
                raise _JobCancelled("cancelled")
            _BNF_BF["result"] = report
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][BNF_BACKFILL] cancelled")
            _BNF_BF["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][BNF_BACKFILL] error: {e!r}\n"
                            f"{traceback.format_exc()}")
            _BNF_BF["error"] = str(e)
        finally:
            _BNF_BF["running"] = False
            _BNF_BF["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="banknifty-backfill").start()
    return {"status": "started"}


def _backfill_eta(prog, started_at):
    """BACKFILL_OUTAGE_20261227 (DEF-333): the time left of a BankNifty or Sensex
    download. `done` also counts the pieces an earlier run had stored, which take
    no time, so after a restart elapsed × remaining/done said "a minute" with
    hours to go. The options phase reports `asked`, the pieces this run put to
    Dhan: the time one of those took, times the pieces still ahead. The time
    spent waiting for Dhan to be reachable (`waited_s`) is left out."""
    elapsed, eta, pct = _eta(prog, started_at, "done", "planned")
    if not prog or prog.get("asked") is None:
        return elapsed, eta, pct                  # the index phase: every piece is asked
    asked = prog.get("asked") or 0
    left = max(0, (prog.get("planned") or 0) - (prog.get("done") or 0))
    busy = max(0.0, elapsed - (prog.get("waited_s") or 0))
    return elapsed, (busy / asked * left if asked > 0 else None), pct


@router.get("/banknifty-backfill/status")
def banknifty_backfill_status():
    j = _BNF_BF
    prog = j.get("progress") or {}
    elapsed, eta, pct = _backfill_eta(prog, j.get("started_at"))   # ── BACKFILL_OUTAGE_20261227 ──
    return {"running": j["running"], "progress": prog,
            "pct": round(pct, 1) if prog.get("planned") else None,
            "eta_s": round(eta) if (eta is not None and j["running"]) else None,
            "result": j.get("result"), "error": j.get("error")}


@router.post("/banknifty-backfill/cancel")
def banknifty_backfill_cancel():
    if not _BNF_BF["running"]:
        return {"status": "not_running"}
    _BNF_BF["cancel"] = True
    return {"status": "cancelling"}
# ── BNF_BACKFILL_20261225 END ──


# ── SENSEX_BACKFILL_20261227 BEGIN ── SENSEX index 1m + expired weekly options (from
# May 2023) → corpus/SENSEX.db, from Dhan with BSE_FNO and the index id 51 (TD-375).
# The same job contract as the BankNifty card above. DATA-ONLY.
class SensexBackfillRequest(BaseModel):
    date_from: str
    date_to: str
    atm_window: int = 10
    do_spot: bool = True
    do_weekly: bool = True


_SENSEX_BF = {"running": False, "progress": None, "result": None, "error": None,
              "started_at": None, "cancel": False}


def _sensex_bf_db():
    from app.utils.app_paths import APP_HOME
    return APP_HOME / "backtest" / "corpus" / "SENSEX.db"


@router.get("/sensex-backfill/plan")
def sensex_backfill_plan(date_from: str, date_to: str, do_spot: bool = True,
                         do_weekly: bool = True, atm_window: int = 10):
    """Requests and disk a fresh run of this range needs, and the free disk."""
    from app.backtest.dhan import sensex_backfill as _sx
    df, dt = _bnf_bf_dates(date_from, date_to)
    p = _sx.plan(df, dt, do_spot=do_spot, do_weekly=do_weekly, atm_window=atm_window)
    free = round(_sx.free_gb(str(_sensex_bf_db())), 1)
    return {**p, "free_gb": free, "min_free_gb": _sx.MIN_FREE_GB,
            "enough": free - p["est_gb"] >= _sx.MIN_FREE_GB,
            "weekly_from": _sx.FIRST_WEEKLY_DAY.isoformat()}


@router.post("/sensex-backfill/start")
def sensex_backfill_start(req: SensexBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    df, dt = _bnf_bf_dates(req.date_from, req.date_to)
    if not (req.do_spot or req.do_weekly):
        raise HTTPException(400, "Nothing to do — tick index or weekly options")
    from app.backtest.dhan import sensex_backfill as _sx
    db = _sensex_bf_db()
    if _sx.free_gb(str(db)) < _sx.MIN_FREE_GB:
        raise HTTPException(400, f"Only {_sx.free_gb(str(db)):.1f} GB is free on the disk; "
                                 f"this needs at least {_sx.MIN_FREE_GB} GB free to start")
    with _JOBS.lock:
        if _SENSEX_BF["running"]:
            raise HTTPException(409, "A Sensex backfill is already running")
        _SENSEX_BF.update(running=True, progress=None, result=None, error=None,
                          started_at=time.time(), cancel=False)

    def _worker():
        try:
            def _cb(p):
                if p.get("phase") != (_SENSEX_BF.get("progress") or {}).get("phase"):
                    _SENSEX_BF["started_at"] = time.time()   # time left is per phase
                _SENSEX_BF["progress"] = p
                if _SENSEX_BF.get("cancel"):
                    raise _JobCancelled("sensex backfill cancelled by user")

            report = _sx.run_sensex_backfill(
                db_path=str(db), client_id=creds["client_id"],
                access_token=creds["access_token"], date_from=df, date_to=dt,
                do_spot=req.do_spot, do_weekly=req.do_weekly,
                atm_window=int(req.atm_window), progress_cb=_cb,
                cancel_cb=lambda: _SENSEX_BF.get("cancel", False))
            if report.get("cancelled"):
                raise _JobCancelled("cancelled")
            _SENSEX_BF["result"] = report
        except _JobCancelled:
            write_audit_log("[BACKTEST_API][SENSEX_BACKFILL] cancelled")
            _SENSEX_BF["error"] = "cancelled"
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][SENSEX_BACKFILL] error: {e!r}\n"
                            f"{traceback.format_exc()}")
            _SENSEX_BF["error"] = str(e)
        finally:
            _SENSEX_BF["running"] = False
            _SENSEX_BF["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="sensex-backfill").start()
    return {"status": "started"}


@router.get("/sensex-backfill/status")
def sensex_backfill_status():
    j = _SENSEX_BF
    prog = j.get("progress") or {}
    elapsed, eta, pct = _backfill_eta(prog, j.get("started_at"))   # ── BACKFILL_OUTAGE_20261227 ──
    return {"running": j["running"], "progress": prog,
            "pct": round(pct, 1) if prog.get("planned") else None,
            "eta_s": round(eta) if (eta is not None and j["running"]) else None,
            "result": j.get("result"), "error": j.get("error")}


@router.post("/sensex-backfill/cancel")
def sensex_backfill_cancel():
    if not _SENSEX_BF["running"]:
        return {"status": "not_running"}
    _SENSEX_BF["cancel"] = True
    return {"status": "cancelling"}
# ── SENSEX_BACKFILL_20261227 END ──


# ── COMPACT_CANDLES_20261225 BEGIN ── Backtest → Backfill: make a history file smaller.
# The file keeps every candle, value for value, in about a third of the room (compact_store.py).
# The copy and the check run beside the old table; the old table goes only when every candle
# was found identical. A stop or a failure before that leaves the file exactly as it was.
class CompactRequest(BaseModel):
    file: str            # "backtest.db", "corpus/<NAME>.db" or (REC_COMPACT_20261227) "recorder/NIFTY.db"
    reclaim: bool = False    # True: only give already-freed room back to the disk


_COMPACT = {"running": False, "progress": None, "result": None, "error": None,
            "started_at": None, "cancel": False, "file": None}


def _compact_files() -> list:
    from app.utils.app_paths import APP_HOME
    base = APP_HOME / "backtest"
    out = [("backtest.db", base / "backtest.db")]
    if (base / "corpus").exists():
        out += [(f"corpus/{p.name}", p) for p in sorted((base / "corpus").glob("*.db"))]
    out.append((_REC_FILE, base / "recorder" / "NIFTY.db"))   # ── REC_COMPACT_20261227 ── (TD-378) the recorder's file
    return [(n, p) for n, p in out if p.exists()]


_REC_FILE = "recorder/NIFTY.db"


def _rec_compact_row(r: dict, p) -> dict:
    """── REC_COMPACT_20261227 ── what the recorder's row adds: the room for the copy that is kept
    first, why the button must wait (the market is open), and one sentence about the change."""
    from app.recorder import rec_compact as _RC
    out = {}
    if r.get("format") == "usual":
        need = _RC.room_needed_gb(p, r, _RC.backup_folder())
        out.update(need_gb=need, need_shrink_gb=need, wait=_RC.blocker())
        if _RC.STATE["running"] and not _COMPACT["running"]:
            out["wait"] = "The recorder is making this file smaller by itself right now."
    out["note"] = _RC.note(r.get("format"), p)
    return out


def _compact_blocker() -> Optional[str]:
    """What is running that also writes to the history, in the words the page shows."""
    for name, st in (("a backtest", _JOBS.run), ("a backfill", _JOBS.backfill), ("the Dhan backfill", _JOBS.dhan),
                     ("the spot backfill", _JOBS.spot), ("the stock backfill", _JOBS.stock_bf),
                     ("the futures backfill", _JOBS.dhan_fut), ("the BankNifty options backfill", _JOBS.bnf_opt),
                     ("the BankNifty backfill", _BNF_BF),
                     ("the Sensex backfill", _SENSEX_BF)):   # ── SENSEX_BACKFILL_20261227 ──
        if st.get("running"):
            return name
    try:                                   # ── REC_COMPACT_20261227 ── the recorder changing its own file by itself
        from app.recorder import rec_compact as _RC
        if _RC.STATE["running"] and not _COMPACT["running"]:
            return "the change of the recorder's file"
    except Exception:
        pass
    return None


def _rec_other_work() -> Optional[str]:
    """── REC_COMPACT_20261227 ── what the recorder's own change waits for: a backtest (also one from
    the queue), a backfill, or another history file being made smaller."""
    if _COMPACT["running"]:
        return "a history file being made smaller"
    busy = _compact_blocker()              # a backtest or any backfill (the recorder's own change is not running here)
    if busy:
        return busy
    try:
        from app.backtest import queue_worker as _qw
        if _qw.STATE.active:
            return "a queued backtest"
    except Exception:
        pass
    return None


try:
    from app.recorder import rec_compact as _rec_compact_mod
    _rec_compact_mod.OTHER_WORK = _rec_other_work
except Exception:                          # a build without the recorder
    pass


@router.get("/compact/status")
def compact_status():
    from app.backtest.util import compact_store as _cs
    files = []
    for name, p in _compact_files():
        try:
            r = _cs.size_report(str(p))
        except Exception as e:
            r = {"error": str(e)[:200]}
        if r.get("format") or r.get("error"):
            files.append({"file": name, "format": r.get("format"), "size_gb": r.get("size_gb"),
                          "candles": r.get("candles"), "est_after_gb": r.get("est_after_gb"),
                          "need_gb": r.get("need_copy_gb"), "need_shrink_gb": r.get("need_free_gb"),
                          "free_gb": r.get("free_gb"), "reclaim_gb": r.get("reclaim_gb"),
                          "reclaim_need_gb": r.get("shrink_need_gb"), "error": r.get("error")})
            if name == _REC_FILE and not r.get("error"):          # ── REC_COMPACT_20261227 ──
                try:
                    files[-1].update(_rec_compact_row(r, p))
                except Exception:
                    pass
    with _JOBS.lock:
        j = dict(_COMPACT)
    prog = j["progress"] or {}
    planned = prog.get("planned") or 0
    # ── REC_COMPACT_20261227 ── the recorder's file has two steps more: "backup" (the copy kept first and
    # its day sums) and "days" (every day compared with that copy)
    rec = j.get("file") == _REC_FILE
    step = ({"backup": 0.0, "copy": 0.15, "check": 0.5, "swap": 0.75, "shrink": 0.75, "days": 0.9} if rec else
            {"copy": 0.0, "check": 0.45, "swap": 0.8, "shrink": 0.8}).get(prog.get("phase"), 0.0)
    part = ({"backup": 0.15, "copy": 0.35, "check": 0.25, "days": 0.1} if rec else
            {"copy": 0.45, "check": 0.35}).get(prog.get("phase"), 0.0)
    pct = round(100 * (step + part * (prog.get("done", 0) / planned if planned else 0)), 1) if j["running"] else None
    return {"files": files, "running": j["running"], "file": j["file"], "progress": j["progress"], "pct": pct,
            "result": j["result"], "error": j["error"], "blocked_by": _compact_blocker()}


@router.post("/compact/start")
def compact_start(req: CompactRequest):
    from app.backtest.util import compact_store as _cs
    path = dict(_compact_files()).get(req.file)
    if path is None:
        raise HTTPException(status_code=400, detail="No such history file")
    rep = _cs.size_report(str(path))
    if rep["format"] is None:
        raise HTTPException(status_code=400, detail="This file has no candles in it")
    if req.reclaim:
        if rep["free_gb"] < rep["shrink_need_gb"]:
            raise HTTPException(status_code=400, detail=(
                f"Not enough room: {rep['free_gb']} GB is free and this needs about {rep['shrink_need_gb']} GB while it runs."))
    elif rep["format"] == "compact":
        raise HTTPException(status_code=400, detail="This file is already in the smaller format")
    elif rep["free_gb"] < rep["need_copy_gb"]:
        raise HTTPException(status_code=400, detail=(
            f"Not enough room: {rep['free_gb']} GB is free and this needs about {rep['need_copy_gb']} GB while it runs."))
    if req.file == _REC_FILE:                                     # ── REC_COMPACT_20261227 ──
        from app.recorder import rec_compact as _RC
        if _RC.STATE["running"]:
            raise HTTPException(status_code=409, detail="The recorder's file is already being made smaller")
        wait = _RC.blocker()
        if wait:
            raise HTTPException(status_code=409, detail=wait)
        if not req.reclaim:
            need = _RC.room_needed_gb(path, rep, _RC.backup_folder())
            if rep["free_gb"] < need:
                raise HTTPException(status_code=400, detail=(
                    f"Not enough room: {rep['free_gb']} GB is free and this needs about {need} GB while it runs "
                    "(a copy of the file as it is now is kept first)."))
    with _JOBS.lock:
        if _COMPACT["running"]:
            raise HTTPException(status_code=409, detail="A history file is already being made smaller")
        busy = _compact_blocker()
        if busy:
            raise HTTPException(status_code=409, detail=f"Wait until {busy} has finished, then press the button again")
        _COMPACT.update({"running": True, "progress": {"phase": "shrink" if req.reclaim else "copy", "done": 0, "planned": rep["candles"]},
                         "result": None, "error": None, "started_at": time.time(), "cancel": False, "file": req.file})

    def _work():
        def _prog(p):
            with _JOBS.lock:
                _COMPACT["progress"] = p
        try:
            if req.file == _REC_FILE and not req.reclaim:        # ── REC_COMPACT_20261227 ── copy kept first, days checked after
                from app.recorder import rec_compact as _RC
                res = _RC.make_smaller(path, progress_cb=_prog, cancel_cb=lambda: _COMPACT["cancel"])
            else:
                res = (_cs.shrink(str(path)) if req.reclaim else
                       _cs.convert(str(path), progress_cb=_prog, cancel_cb=lambda: _COMPACT["cancel"]))
            with _JOBS.lock:
                if res.get("cancelled"):
                    _COMPACT["error"] = "cancelled"
                else:
                    _COMPACT["result"] = res
            write_audit_log(f"[BACKTEST_API][COMPACT] {req.file}: {res}")
        except _cs.CompactError as e:
            with _JOBS.lock:
                _COMPACT["error"] = str(e)
            write_audit_log(f"[BACKTEST_API][COMPACT_REFUSED] {req.file}: {e}")
        except Exception as e:
            with _JOBS.lock:
                _COMPACT["error"] = f"It stopped on an error ({e!r}). The old candles are removed only after every one " \
                                    "was checked, so look at the file's format above before pressing again."
            write_audit_log(f"[BACKTEST_API][COMPACT_ERR] {req.file}: {e!r}")
        finally:
            with _JOBS.lock:
                _COMPACT["running"] = False

    threading.Thread(target=_work, name="compact-candles", daemon=True).start()
    return {"status": "started", "file": req.file}


@router.post("/compact/cancel")
def compact_cancel():
    with _JOBS.lock:
        if not _COMPACT["running"]:
            return {"status": "not_running"}
        _COMPACT["cancel"] = True
    return {"status": "cancelling"}
# ── COMPACT_CANDLES_20261225 END ──


@router.post("/dhan/backfill/cancel")
def dhan_backfill_cancel():
    if not _JOBS.dhan["running"]:
        return {"status": "not_running"}
    _JOBS.dhan["cancel"] = True
    return {"status": "cancelling"}

@router.get("/dhan/fut/status")
def dhan_fut_status():
    d = _JOBS.dhan_fut
    elapsed, eta, pct = _eta(d["progress"], d["started_at"], "done", "planned")
    return {"running": d["running"], "progress": d["progress"],
            "result": d["result"], "error": d["error"],
            "started_at": d["started_at"],
            "elapsed_s": round(elapsed),
            "eta_s": round(eta) if eta is not None else None,
            "pct": round(pct, 1)}


@router.post("/dhan/fut/backfill/start")
def dhan_fut_backfill_start(req: DhanFutBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")

    with _JOBS.lock:
        if _JOBS.dhan_fut["running"]:
            raise HTTPException(409, "A BANKNIFTY FUT backfill is already running")
        _JOBS.dhan_fut.update(running=True, progress=None, result=None,
                              error=None, started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.utils.app_paths import APP_HOME
            from app.backtest.dhan.dhan_client import DhanDataClient
            from app.backtest.dhan.fut_backfill import backfill_banknifty_futures
            db = APP_HOME / "backtest" / "backtest.db"

            client = DhanDataClient(creds["client_id"], creds["access_token"])

            report = backfill_banknifty_futures(
                db_path=str(db), client=client,
                date_from=df, date_to=dt, underlying=req.underlying,
                progress_cb=lambda p: _JOBS.dhan_fut.__setitem__("progress", p),
                cancel_cb=lambda: _JOBS.dhan_fut.get("cancel", False),
            )
            _JOBS.dhan_fut["result"] = report
            if report.get("errors"):
                write_audit_log(f"[BACKTEST_API][DHAN_FUT] finished with "
                                f"{len(report['errors'])} call errors")
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][DHAN_FUT] error: {e!r}\n{traceback.format_exc()}")
            _JOBS.dhan_fut["error"] = str(e)
        finally:
            _JOBS.dhan_fut["running"] = False
            _JOBS.dhan_fut["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="dhan-fut-backfill").start()
    return {"status": "started"}


@router.post("/dhan/fut/backfill/cancel")
def dhan_fut_backfill_cancel():
    if not _JOBS.dhan_fut["running"]:
        return {"status": "not_running"}
    _JOBS.dhan_fut["cancel"] = True
    return {"status": "cancelling"}

@router.get("/bnf/opt/status")
def bnf_opt_status():
    d = _JOBS.bnf_opt
    elapsed, eta, pct = _eta(d["progress"], d["started_at"], "done", "planned")
    return {"running": d["running"], "progress": d["progress"],
            "result": d["result"], "error": d["error"],
            "started_at": d["started_at"],
            "elapsed_s": round(elapsed),
            "eta_s": round(eta) if eta is not None else None,
            "pct": round(pct, 1)}


@router.post("/bnf/opt/backfill/start")
def bnf_opt_backfill_start(req: BnfOptBackfillRequest):
    creds = _load_dhan_creds()
    if not creds:
        raise HTTPException(400, "Dhan credentials not set — add them in Connections")
    try:
        df = datetime.strptime(req.date_from, "%Y-%m-%d").date()
        dt = datetime.strptime(req.date_to, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if dt < df:
        raise HTTPException(400, "date_to is before date_from")

    with _JOBS.lock:
        if _JOBS.bnf_opt["running"]:
            raise HTTPException(409, "A BANKNIFTY options backfill is already running")
        _JOBS.bnf_opt.update(running=True, progress=None, result=None,
                             error=None, started_at=time.time(), cancel=False)

    def _worker():
        try:
            from app.utils.app_paths import APP_HOME
            from app.backtest.dhan.dhan_client import DhanDataClient
            from app.backtest.dhan.bnf_options_backfill import backfill_banknifty_options
            db = APP_HOME / "backtest" / "backtest.db"
            client = DhanDataClient(creds["client_id"], creds["access_token"])
            report = backfill_banknifty_options(
                db_path=str(db), client=client,
                date_from=df, date_to=dt, atm_band=int(req.atm_band),
                underlying=req.underlying,
                progress_cb=lambda p: _JOBS.bnf_opt.__setitem__("progress", p),
                cancel_cb=lambda: _JOBS.bnf_opt.get("cancel", False),
            )
            _JOBS.bnf_opt["result"] = report
            if report.get("errors"):
                write_audit_log(f"[BACKTEST_API][BNF_OPT] finished with "
                                f"{len(report['errors'])} errors")
        except Exception as e:
            import traceback
            write_audit_log(f"[BACKTEST_API][BNF_OPT] error: {e!r}\n{traceback.format_exc()}")
            _JOBS.bnf_opt["error"] = str(e)
        finally:
            _JOBS.bnf_opt["running"] = False
            _JOBS.bnf_opt["cancel"] = False

    threading.Thread(target=_worker, daemon=True, name="bnf-opt-backfill").start()
    return {"status": "started"}


@router.post("/bnf/opt/backfill/cancel")
def bnf_opt_backfill_cancel():
    if not _JOBS.bnf_opt["running"]:
        return {"status": "not_running"}
    _JOBS.bnf_opt["cancel"] = True
    return {"status": "cancelling"}

# ----------------------------------------------------------------------
# HISTORY + DETAIL + CSV
# ----------------------------------------------------------------------
@router.get("/runs")
def list_runs(limit: int = 50):
    from app.backtest.repo.backtest_repo import list_runs as _list
    return {"runs": _list(limit=limit)}


@router.get("/runs/{run_id}")
def run_detail(run_id: str):
    from app.backtest.repo.backtest_repo import get_run
    d = get_run(run_id)
    if d is None:
        raise HTTPException(404, "run not found")
    # ── BT_DTE_SESSIONS_20260911 ── sessions-to-expiry per trade, from the
    # corpus trading-day calendar (best-effort; absent → "Unknown" in the UI)
    try:
        from app.backtest.repo.trading_calendar import attach_dte
        d = attach_dte(d)
    except Exception as _e:
        write_audit_log(f"[BACKTEST][CALENDAR] {_e!r}")
    # ── BT_CALENDAR_FAST_20260929 ── the detail is plain JSON types (SQLite
    # scalars + json.loads'd summary/config): render it directly instead of
    # FastAPI's per-value jsonable_encoder walk (~250 ms per 6k trades).
    # Anything unexpected falls back to the default encoder path.
    try:
        from fastapi.responses import JSONResponse
        return JSONResponse(content=d)
    except (TypeError, ValueError):
        return d


@router.get("/runs/{run_id}/csv")
def run_csv(run_id: str):
    from app.backtest.repo.backtest_repo import run_trades_csv
    csv_text = run_trades_csv(run_id)
    if csv_text is None:
        raise HTTPException(404, "run not found")
    return PlainTextResponse(
        csv_text, media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="backtest_{run_id[:8]}.csv"'},
    )


# ── TRADE_REPLAY_20260928 ── read-only replay payload for one trade group:
# underlying + contract bars, the strategy's own indicators, entry/exit
# markers, SL/TP on the pane they live on. See app/backtest/replay/.
@router.get("/runs/{run_id}/replay/{trade_id}")
def run_trade_replay(run_id: str, trade_id: int):
    from app.backtest.replay.replay_core import build_replay
    try:
        out = build_replay(run_id, int(trade_id))
    except Exception as e:
        write_audit_log(f"[BACKTEST][REPLAY] {run_id[:8]}/{trade_id} failed: {e!r}")
        raise HTTPException(500, f"replay failed: {type(e).__name__}: {e}")
    if not out.get("ok"):
        raise HTTPException(404, out.get("error") or "not found")
    return out


# ----------------------------------------------------------------------
# DATA COVERAGE (what's in the corpus — helps the UI pick a date range)
# ----------------------------------------------------------------------
# ── DATA_RECORDER_20261029 ── last minute of the Dhan option chain (surrogate
# tokens ≥ 9e9). After it the corpus holds spot plus whatever Trade Replay
# filled, so a run past it is not a fair test. Walks expiries newest-first on
# the (underlying, expiry, ts) index and stops at the first expiry with any
# Dhan row (Dhan stored the front week only, so that expiry ends on the last
# Dhan session). Cached per corpus file state.
_FULL_CHAIN_CACHE: dict = {}


def _recorded_info() -> dict:
    """── RECORDED_SOURCE_20261031 ── for the Run form: may recorded (Kite) days
    be used, and from when."""
    try:
        from app.recorder import rec_seam, rec_db as _RD
        sc = rec_seam.last()
        first = None
        if _RD.db_path().exists():
            c = _RD.connect()
            try:
                try:                                        # ── CHAIN_GAP_20261126 ── (DEF-077)
                    from app.recorder import rec_pull as _RP
                    _RP.regrade_chain_once(c)               # before 'recorded_from' and the partial days
                except Exception:
                    pass
                r = c.execute("SELECT MIN(day) FROM day_status WHERE quality='clean'").fetchone()
                first = r[0] if r else None
            finally:
                c.close()
        partial = []
        if _RD.db_path().exists():                   # ── RECORDED_SKIP_PARTIAL_20261031 ──
            c = _RD.connect()
            try:
                partial = [r[0] for r in c.execute("SELECT day FROM day_status WHERE COALESCE(quality,'') <> 'clean' ORDER BY day")]
            finally:
                c.close()
        # ── DAY_SOURCE_20261226 ── a partial day with a whole downloaded chain is read from
        # the download, so it is no longer a skipped day
        downloaded = []
        if partial and _RD.main_db_path().exists():
            try:
                from app.backtest.util import day_source as _DS
                m = _DS.open_ro(_RD.main_db_path())
                try:
                    downloaded = _DS.dhan_whole_days(m, partial)
                finally:
                    m.close()
                partial = [d for d in partial if d not in set(downloaded)]
            except Exception:
                downloaded = []
        return {"seam_ok": bool(sc and sc.get("ok")), "seam_checked_at": (sc or {}).get("checked_at"),
                "recorded_from": first, "partial_days": partial, "downloaded_days": downloaded,
                "recorder_from": _recorder_first_day()}
    except Exception:
        return {"seam_ok": False, "recorded_from": None}


def _full_chain_to(c, db, underlying: str):
    try:
        st = db.stat()
        key = (str(db), underlying, st.st_mtime_ns, st.st_size)
        if key in _FULL_CHAIN_CACHE:
            return _FULL_CHAIN_CACHE[key]
        out, hi = None, None
        for _ in range(60):
            from app.backtest.util import compact_store as _cs
            e = _cs.max_expiry(c, underlying, hi)             # ── COMPACT_EDGES_20261225 ──
            if not e:
                break
            t = _cs.edge_ts(c, "MAX", underlying, expiry=e, min_token=9_000_000_000)
            if t:
                out = int(t)
                break
            hi = e
        _FULL_CHAIN_CACHE.clear()
        _FULL_CHAIN_CACHE[key] = out
        return out
    except Exception:
        return None


def _recorder_first_day():
    """The recorder's first day on this machine (ISO), None without a recorder."""
    try:
        from app.recorder import rec_db as _RD
        from app.backtest.queue_worker import _recorded_cutover
        return _recorded_cutover(_RD).isoformat() if _RD.db_path().exists() else None
    except Exception:
        return None


def _dhan_era_end(fc_day):
    """── DAY_SOURCE_20261226 ── "Dhan up to": on a machine with a recorder the day-by-day
    choice starts at the recorder's first day, so a later download does not move this
    date (and a run that ends after it keeps saying where its days come from)."""
    if not fc_day:
        return fc_day
    try:
        from datetime import timedelta as _td
        cut = _recorder_first_day()
        if cut:
            return min(fc_day, (date.fromisoformat(cut) - _td(days=1)).isoformat())
    except Exception:
        pass
    return fc_day


@router.get("/coverage")
def coverage(underlying: str = "NIFTY"):
    """Min/max candle dates available for the underlying, so the UI can default
    the date range to what's actually backfilled."""
    import sqlite3
    from app.utils.app_paths import APP_HOME
    db = APP_HOME / "backtest" / "backtest.db"
    if not db.exists():
        return {"available": False}
    try:
        c = sqlite3.connect(str(db))
        from app.backtest.util import compact_store as _cs
        row = _cs.span(c, underlying)                         # ── COMPACT_EDGES_20261225 ──
        fc = _full_chain_to(c, db, underlying)   # ── DATA_RECORDER_20261029 ──
        c.close()
        if not row or row[0] is None:
            return {"available": False}
        from datetime import datetime, timedelta
        IST = 5 * 3600 + 30 * 60
        def d(e): return (datetime(1970, 1, 1) + timedelta(seconds=e + IST)).strftime("%Y-%m-%d")
        return {"available": True, "date_from": d(row[0]), "date_to": d(row[1]),
                "candles": row[2],
                "full_chain_to": _dhan_era_end(d(fc) if fc else None),   # ── DATA_RECORDER_20261029 ──
                "downloaded_to": d(fc) if fc else None,     # ── DAY_SOURCE_20261226 ── the last downloaded option day
                **_recorded_info()}                        # ── RECORDED_SOURCE_20261031 ──
    except Exception as e:
        return {"available": False, "error": str(e)}


@router.patch("/runs/{run_id}/meta")
def run_meta(run_id: str, req: RunMetaRequest):
    # ── RUN_FAVOURITES_20260830 ── favourite star + free-text note on a run. Partial
    # update: only the fields present in the body change.
    from app.backtest.repo.backtest_repo import update_run_meta
    if req.note is not None and len(req.note) > 2000:
        raise HTTPException(400, "note too long (max 2000 chars)")
    d = update_run_meta(run_id, favourite=req.favourite, note=req.note)
    if d is None:
        raise HTTPException(404, "run not found")
    return {"ok": True, **d}


@router.delete("/runs/{run_id}")
def delete_run(run_id: str):
    # ── IDEMPOTENT_DELETE ── deleting an id that isn't there is success, not
    # a 404: the desired end-state (run gone) already holds. The old 404 turned
    # every stale/ghost row into a scary "run not found" the user can't clear.
    from app.backtest.repo.backtest_repo import delete_run as _delete
    n = _delete(run_id)
    return {"ok": True, "run_id": run_id, "deleted": int(n)}


# ----------------------------------------------------------------------
# QUEUE (scheduled back-to-back runs)
# ----------------------------------------------------------------------
@router.post("/queue/enqueue")
def queue_enqueue(req: QueueJobRequest):
    from app.backtest.repo import backtest_queue_repo as q
    res = q.enqueue(
        strategy_id=req.strategy_id, underlying=req.underlying,
        date_from=req.date_from, date_to=req.date_to,
        config=req.config_override, label=req.label,
    )
    return {"ok": True, **res}


@router.get("/queue/status")
def queue_status():
    from app.backtest import queue_worker
    return queue_worker.status()


@router.post("/queue/start")
def queue_start():
    from app.backtest import queue_worker
    started = queue_worker.start_queue()
    return {"ok": True, "started": started}


@router.post("/queue/cancel")
def queue_cancel():
    """Cancel the whole queue (running job + all pending)."""
    from app.backtest import queue_worker
    queue_worker.cancel_queue()
    return {"ok": True}


@router.post("/queue/cancel-current")
def queue_cancel_current():
    """Cancel just the currently-running job; queue continues with the next."""
    from app.backtest import queue_worker
    queue_worker.cancel_current_job()
    return {"ok": True}


# ── QUEUE_ROW_DELETE BEGIN ── status-aware remove:
#   pending           → cancelled (tombstone stays until deleted/cleared)
#   done/error/cancel → the queue ROW is deleted (the persisted RUN is untouched)
#   running           → 409 (use /queue/cancel-current to stop it)
#   unknown           → idempotent success (desired end state already holds)
@router.delete("/queue/{job_id}")
def queue_remove_job(job_id: str):
    from app.backtest.repo import backtest_queue_repo as q
    st = q.job_status(job_id)
    if st is None:
        return {"ok": True, "job_id": job_id, "action": "noop"}
    if st == "running":
        raise HTTPException(409, "job is running — use /queue/cancel-current to stop it")
    if st == "pending":
        n = q.cancel_job(job_id)
        return {"ok": True, "job_id": job_id, "action": "cancelled" if n else "noop"}
    n = q.delete_job(job_id)
    return {"ok": True, "job_id": job_id, "action": "deleted" if n else "noop"}
# ── QUEUE_ROW_DELETE END ──


# ── QUEUE_REORDER BEGIN ── reorder a PENDING job among the pending set.
# No-op (unknown job / not pending / already at the edge) is SUCCESS with
# moved=0 — idempotent-delete philosophy: the desired end state holds, and the
# UI edge-disables anyway, so a stale click during a poll gap never errors.
@router.post("/queue/{job_id}/move")
def queue_move_job(job_id: str, req: QueueMoveRequest):
    if req.direction not in ("up", "down", "top"):
        raise HTTPException(400, "direction must be up, down, or top")
    from app.backtest.repo import backtest_queue_repo as q
    moved = q.move_job(job_id, req.direction)
    return {"ok": True, "job_id": job_id, "direction": req.direction, "moved": int(moved)}
# ── QUEUE_REORDER END ──


# ── TMA_MARGIN_ESTIMATE ── live basket-margin preview for the configured
# spread (read-only; needs a Kite session; present-day proxy by design).
@router.post("/margin-estimate")
def margin_estimate(body: dict):
    from app.backtest.tma.margin_estimate import estimate_tma_margin
    return estimate_tma_margin(
        sell_cap=float(body.get("sell_premium_max") or 0),
        buy_cap=float(body.get("buy_premium_max") or 0),
        sell_lots=int(body.get("sell_lots") or 0),
        buy_lots=int(body.get("buy_lots") or 0),
        side=str(body.get("side") or "PE").upper(),
        underlying=str(body.get("underlying") or "NIFTY"),   # ── STOCK_MARGIN ──
        legs=body.get("legs"))   # ── GENERIC_LEGS ── arbitrary structures


# ── QUEUE_REQUEUE BEGIN ── restart cancelled/errored jobs (config lives in
# the row — a restart is a status reset to pending with a fresh position).
# Same idempotent contract as QUEUE_ROW_DELETE: noop is success.
@router.post("/queue/{job_id}/requeue")
def queue_requeue_job(job_id: str):
    from app.backtest.repo import backtest_queue_repo as q
    n = q.requeue_job(job_id)
    return {"ok": True, "job_id": job_id,
            "action": "requeued" if n else "noop"}


@router.post("/queue/requeue-cancelled")
def queue_requeue_cancelled():
    """Requeue ALL cancelled + errored jobs, preserving their relative order."""
    from app.backtest.repo import backtest_queue_repo as q
    n = q.requeue_all_cancelled()
    return {"ok": True, "requeued": n}
# ── QUEUE_REQUEUE END ──


@router.post("/queue/clear")
def queue_clear():
    """Remove finished/cancelled/errored jobs from the list."""
    from app.backtest.repo import backtest_queue_repo as q
    n = q.clear_finished()
    return {"ok": True, "cleared": n}

# ── REPORT_ENGINE BEGIN ── deterministic report over selected runs. Loads via
# the repo, computes in report_engine (pure module), saves markdown to
# ~/.scalp-app/backtest/reports/. Every number is computed; the Observations
# section stays a placeholder until the Phase-3 narrative layer.
@router.post("/report")
def generate_report_route(req: ReportRequest):
    if not (2 <= len(req.run_ids) <= 60):
        raise HTTPException(400, "Select between 2 and 60 runs for a report")
    from app.backtest.repo.backtest_repo import get_run
    runs, missing = [], []
    for rid in req.run_ids:
        d = get_run(rid)
        (runs if d is not None else missing).append(d if d is not None else rid)
    if missing:
        raise HTTPException(404, f"runs not found: {', '.join(m[:8] for m in missing)}")
    # ── REPORT_ERR_SURFACE ── every failure becomes a REAL 4xx/5xx message.
    # An unhandled exception here returns a 500 that can bypass the CORS
    # middleware, which the Tauri webview reports as the useless "Load
    # failed" — never let that happen again.
    try:
        from app.backtest.report.report_engine import generate_report
        title = (req.title or f"report-{len(runs)}runs").strip()
        rep = generate_report(runs, title=title)
        from app.utils.app_paths import APP_HOME
        rdir = APP_HOME / "backtest" / "reports"
        rdir.mkdir(parents=True, exist_ok=True)
        safe = "".join(ch for ch in title if ch.isalnum() or ch in "-_") or "report"
        fname = f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}.md"
        (rdir / fname).write_text(rep["markdown"], encoding="utf-8")
        # ── AI_NARRATIVE ── data sidecar for the narrative layer
        import json as _sidecar_json
        (rdir / (fname[:-3] + ".json")).write_text(
            _sidecar_json.dumps(rep["summary"], default=str), encoding="utf-8")
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        write_audit_log(f"[BACKTEST_API][REPORT_ERR] {e!r}\n{traceback.format_exc()}")
        raise HTTPException(500, f"report failed: {e!r}")
    write_audit_log(f"[BACKTEST_API][REPORT] {len(runs)} runs -> {fname}")
    return {"ok": True, "file": str(rdir / fname),
            "markdown": rep["markdown"], "summary": rep["summary"]}
# ── REPORT_ENGINE END ──

# ── REPORT_LIBRARY BEGIN ── browse/reopen/delete saved reports.
# SECURITY: name is validated by strict regex AND the resolved path must stay
# inside the reports dir — no traversal, ever (this file is on the pre-Funnel
# audit list; a file-serving route is exactly where traversal bugs live).
import re as _re
_REPORT_NAME_RX = _re.compile(r"^[A-Za-z0-9_\-]+\.md$")


def _reports_dir():
    from app.utils.app_paths import APP_HOME
    d = APP_HOME / "backtest" / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_report_path(name: str):
    if not _REPORT_NAME_RX.match(name):
        raise HTTPException(400, "invalid report name")
    p = _reports_dir() / name
    if p.resolve().parent != _reports_dir().resolve():
        raise HTTPException(400, "invalid report name")
    return p


@router.get("/reports")
def list_reports():
    try:
        out = []
        for p in sorted(_reports_dir().glob("*.md"),
                        key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                st = p.stat()
                out.append({"name": p.name, "size": st.st_size,
                            "modified": int(st.st_mtime)})
            except Exception:
                continue
        return {"reports": out}
    except Exception as e:
        import traceback
        write_audit_log(f"[BACKTEST_API][REPORT_LIST_ERR] {e!r}\n{traceback.format_exc()}")
        raise HTTPException(500, f"couldn't list reports: {e!r}")


@router.get("/reports/{name}")
def get_report(name: str):
    p = _safe_report_path(name)
    if not p.is_file():
        raise HTTPException(404, "report not found")
    return {"name": name, "markdown": p.read_text(encoding="utf-8")}


@router.delete("/reports/{name}")
def delete_report(name: str):
    # idempotent: already-gone is success (same philosophy as run/queue deletes)
    p = _safe_report_path(name)
    deleted = 0
    if p.is_file():
        p.unlink()
        deleted = 1
    sj = p.with_suffix(".json")   # ── AI_NARRATIVE ── data sidecar goes with it
    if sj.is_file():
        sj.unlink()
    return {"ok": True, "name": name, "deleted": deleted}
# ── REPORT_LIBRARY END ──
# ── AI_ROUTES ── /api/backtest/ai/* (Ollama management + report narrative).
# Sub-router: inherits this router's mount AND the admin gate applied at
# app.include_router() — no api_server.py change needed.
from app.api.backtest_ai_routes import ai_router
router.include_router(ai_router)
# ── CRYPTO_LAB BEGIN ── /api/backtest/crypto/* (Delta Exchange BTC daily
# options: corpus collection + configurable IC/strangle lab backtests).
# MOUNT MOVED to api_server.py (CRYPTO_LAB_OPEN fence) so the admin gate can
# be toggled for the lab WITHOUT affecting this router's gate. Do not mount
# the crypto sub-router here — it would register the routes twice.
# Backtest-scoped only: no broker, no live-money paths.
# ── CRYPTO_LAB END ──