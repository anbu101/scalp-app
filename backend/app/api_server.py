from fastapi import FastAPI
import asyncio
import threading
import os

from fastapi.middleware.cors import CORSMiddleware
from apscheduler.schedulers.background import BackgroundScheduler

from app.strategy.strategy_runtime import StrategyRuntimeManager
from app.execution.executor_factory import get_executor_for_broker
from app.jobs.bb_live_eod_v2 import bb_live_eod_v2_job

# Eagerly import the backtest entry points so PyInstaller's static analysis
# traces their (otherwise lazy) submodule tree into the bundle — same as the
# live trading stack. Fixes Windows "ModuleNotFoundError: app.backtest.*".
# Import-only; the routes/runners are still invoked lazily as before.
import app.backtest.scalpv5.backtest_scalpv5_runner  # noqa: F401
import app.backtest.runner.backtest_runner            # noqa: F401
import app.backtest.runner.backtest_hedge_runner      # noqa: F401
import app.backtest.bb.backtest_bb_runner             # noqa: F401
import app.backtest.repo.backtest_repo                # noqa: F401
import app.backtest.repo.backtest_queue_repo          # noqa: F401
import app.backtest.queue_worker                      # noqa: F401
import app.backtest.dhan.dhan_backfill                # noqa: F401
import app.backtest.dhan.fut_backfill                 # noqa: F401
import app.backtest.dhan.bnf_options_backfill         # noqa: F401
import app.backtest.backfill.kite_backfill            # noqa: F401
import app.backtest.data.candle_source              # noqa: F401
# --------------------------------------------------
# RUNTIME ENV
# --------------------------------------------------

SCALP_ENV = os.environ.get("SCALP_ENV", "dev")
SCALP_PORT = int(os.environ.get("SCALP_PORT", "8000"))

# --------------------------------------------------
# LICENSE
# --------------------------------------------------
# PHASE 2: TEMP DEV BYPASS removed. license_client is the only writer of
# license_state; api_server only reads it (strategy gating below).

from app.license import license_state
from app.license import license_client
from app.event_bus.audit_logger import write_audit_log

from fastapi import Depends, HTTPException as _HTTPException

def _require_admin_ui():
    if license_state.ui_level() != "admin":
        raise _HTTPException(status_code=403, detail="admin license required")

# --------------------------------------------------
# PATHS
# --------------------------------------------------

from app.utils.app_paths import ensure_app_dirs, export_env, STATE_DIR

# --------------------------------------------------
# ROUTERS
# --------------------------------------------------

from app.api.health_routes import router as health_router
from app.api.selection_routes import router as selection_router
from app.api.strategy_routes import router as strategy_router
from app.api.zerodha_routes import router as zerodha_router
from app.api.acc2_routes import router as acc2_router  # ACC2
from app.api.status_routes import router as status_router
from app.api.trade_history_routes import router as trade_history_router
from app.api.positions_routes import router as positions_router
from app.api.trade_state_routes import router as trade_state_router
from app.api.signal_routes import router as signal_router
from app.api.log_routes import router as log_router
from app.routes.config_routes import router as config_router
from app.api.debug_routes import router as debug_router
from app.api.debug_ui_routes import router as debug_ui_router
from app.api.ltp_routes import router as ltp_router
from app.api.market_indices_routes import router as market_indices_router
from app.api.paper_trades_routes import router as paper_trades_router
from app.api.system_routes import router as system_router
from app.api.telegram_api import router as telegram_router
from app.indicators.pivot_cache import PivotCache
from app.api.relay_routes import router as relay_router
from app.api.scalp_v3_state_routes import router as scalp_v3_state_router
from app.api.scalpv5_state_routes import router as scalpv5_state_router
from app.api.ic_state_routes import router as ic_state_router   # ← IC_SPLIT (shared V1/V2)
from app.api.tsg_v1_state_routes import router as tsg_v1_state_router  # ← NEW (TSG_V1)
from app.api.tsg_v2_state_routes import router as tsg_v2_state_router  # ── TSG_V2_20261216 ──
from app.api.tma_state_routes import router as tma_state_router       # ← NEW (TMA_V1)
from app.api.tma2_state_routes import router as tma2_state_router     # ← NEW (TMA_V2)
from app.api.orb_state_routes import router as orb_state_router       # ← NEW (ORB_V1)
try:   # ── EMC_V1_LIVE_20261011 ── isolated: an EMC import failure must never stop the app booting
    from app.api.emc_state_routes import router as emc_state_router
except Exception as _emc_imp_err:   # pragma: no cover
    emc_state_router = None
    print(f"[SYSTEM] EMC_V1 state routes unavailable: {_emc_imp_err!r}")
try:   # ── BB3_PAPER_20261226 ── isolated: a BB_V3 import failure must never stop the app booting
    from app.api.bb3_state_routes import router as bb3_state_router
except Exception as _bb3_imp_err:   # pragma: no cover
    bb3_state_router = None
    print(f"[SYSTEM] BB_V3 state routes unavailable: {_bb3_imp_err!r}")
try:   # ── SNX_V1_20261228 ── isolated: a SNX_V1 import failure must never stop the app booting
    from app.api.snx_state_routes import router as snx_state_router
except Exception as _snx_imp_err:   # pragma: no cover
    snx_state_router = None
    print(f"[SYSTEM] SNX_V1 state routes unavailable: {_snx_imp_err!r}")
from app.api.vet_state_routes import router as vet_state_router       # ← NEW (VET_V1)
from app.api.closed_recent_routes import router as closed_recent_router   # ── CLOSED_RECENT_FLEET_20260921 ──
from app.api.fleet_today_routes import router as fleet_today_router, fleet_mtm_sample_job   # ── DASH_MODERN_20260925 ──
from app.api.margin_log_routes import router as margin_log_router, margin_log_sample_job   # ── MARGIN_LOG_20261016 ──
from app.api.live_sizer_routes import router as live_sizer_router   # ── LIVE_SIZER_20261024 ── suggest-only lot sizer
from app.risk.live_sizer import live_sizer_job   # ── LIVE_SIZER_20261024 ──
from app.api.brk_v1_state_routes import router as brk_state_router    # ← NEW (BRK_V1)
from app.api.backtest_routes import router as backtest_router


# 🔔 TELEGRAM ALERT
from app.api.telegram_api import notify_system_alert

# 🔔 TELEGRAM SCHEDULER
from app.services.telegram_scheduler import TelegramScheduler

# with the other router imports (near line 59):
from app.api.app_settings_api import router as app_settings_router

# --------------------------------------------------
# JOBS
# --------------------------------------------------

from app.jobs.paper_trade_eod import paper_trade_eod_job
# ── EOD_1515_FIX_20260821 ── scalp_live_eod_job existed but was registered
# NOWHERE (lost in the D2 scheduler move 2026-08-17); eod_safety adds the
# boot stale-row sweep + 15:35 open-row watchdog.
from app.jobs.scalp_live_eod import scalp_live_eod_job
from app.jobs.eod_safety import (
    boot_close_stale_paper_rows,
    eod_open_row_watchdog_job,
)
# ── EOD_1515_FIX_20260821 END (imports) ──
# ── EOD_OBS_20260821 ── APScheduler is silent in the audit log: a job that
# raises/misses/skips is reported only on apscheduler's own logger (stderr,
# discarded in the packaged app) — exactly how five EOD jobs went dark on
# 2026-08-21 with zero trace. This bridges every job lifecycle event and
# scheduler log line into the audit log, and dumps the jobs table at boot.
from app.jobs.scheduler_observability import (
    attach_scheduler_observability,
    log_scheduled_jobs,
)
# ── EOD_OBS_20260821 END (imports) ──
from app.jobs.bb_live_eod import bb_live_eod_job
from app.jobs.ha_live_eod import ha_live_eod_job          # ← NEW
from app.jobs.scalp_v3_live_eod import scalp_v3_live_eod_job   # ← NEW (SCALP_V3)
from app.jobs.scalpv5_live_eod import (scalpv5_live_eod_job,     # ← NEW (SCALP_V5)
                                       scalpv5_eod_tick)   # ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ──
from app.jobs.ic_live_eod import ic_live_eod_job, ic_morning_job  # ← IC_SPLIT (shared V1/V2)
from app.jobs.tsg_live_eod import tsg_live_eod_job, tsg_v2_live_eod_job  # ← NEW (TSG_V1) ── TSG_V2_20261216 ──
from app.jobs.tma_live_eod import tma_live_eod_job             # ← NEW (TMA_V1)
from app.jobs.tma2_live_eod import tma2_live_eod_job           # ← NEW (TMA_V2)
from app.jobs.orb_live_eod import orb_live_eod_job             # ← NEW (ORB_V1)
from app.jobs.vet_live_eod import vet_live_eod_job             # ← NEW (VET_V1)
from app.jobs.brk_live_eod import brk_live_eod_job             # ← NEW (BRK_V1)
from app.jobs.liveness_ping import liveness_ping_loop      # ← NEW (dead-man's switch)
from app.jobs.broker_session_watch import broker_session_watch_job   # ── BROKER_SESSION_GUARD_20261022 ──
from app.api.futures_candles_routes import router as futures_candles_router
from contextlib import contextmanager
import traceback

# --------------------------------------------------
# MARKET DATA
# --------------------------------------------------

from app.marketdata.load_index_prev_close import (
    load_index_prev_close_once,
    seed_index_ltp_once,
    index_prev_close_watchdog,   # ← INDEX_PREVCLOSE_ROLLOVER
)

# --------------------------------------------------
# CORE ENGINE
# --------------------------------------------------

from app.engine.broker_reconciliation import BrokerReconciliationJob

# --------------------------------------------------
# TRADING
# --------------------------------------------------

from app.trading.trade_state_manager import TradeStateManager
from app.trading.recovery import recover_trades_from_zerodha

# --------------------------------------------------
# BROKER
# --------------------------------------------------

from app.brokers.zerodha_broker import ZerodhaBroker
from app.brokers.zerodha_manager import ZerodhaManager

# --------------------------------------------------
# DB
# --------------------------------------------------

from app.db.sqlite import init_db
from app.db.migrations.runner import run_migrations
from app.db.housekeeping import run_housekeeping, housekeeping_loop

# --------------------------------------------------
# LOGGING
# --------------------------------------------------

from app.utils.housekeeping import run_housekeeping as run_log_housekeeping

# --------------------------------------------------
# INSTRUMENTS
# --------------------------------------------------

from app.fetcher.zerodha_instruments import contract_list_job, ensure_instruments_dump
from app.fetcher.instruments_snapshot import (
    snapshot_instruments_for_today, snapshot_job_factory)

# --------------------------------------------------
# RELAY MONITOR
# --------------------------------------------------
 
from app.services.relay_deployer import start_relay_monitor
 
# ── DISK_GUARD BEGIN ──────────────────────────────
# Free-space watchdog (own daemon thread). Warns on low/critical disk before a
# full volume starts failing SQLite writes mid-trade. Pure observer — never
# blocks trading. Remove: delete this import + the start block below + the file
# app/services/disk_guard.py. grep "DISK_GUARD".
from app.services.disk_guard import start_disk_guard
# ── DISK_GUARD END ────────────────────────────────
# ── STILL_WORKING_20261224 ── (TD-343, DEF-249) says when a strategy has stopped checking the market or cannot
# see prices, and wakes a scheduler that slept with the computer. Own daemon thread, read-only.
from app.services.still_working import start_still_working, told_label, watch_scheduler

# --------------------------------------------------
# SCALP_V3 (standalone async selection loop — NOT via StrategyRuntimeManager)
# Mirrors SCALP_V2's launch pattern. TEST option-BUYING hedge strategy.
# --------------------------------------------------

from app.engine.scalp_v3.scalp_v3_selection_loop import scalp_v3_selection_loop
from app.engine.scalpv5.scalpv5_selection_loop import scalpv5_selection_loop
# ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE retired: selection loop, EOD job and
# state router removed (engine/pst keeps only the shared helpers).
from app.engine.ic.ic_runtime import ic_runtime, IC_STRATEGY_IDS  # ← IC_SPLIT (shared V1/V2)
from app.engine.tsg.tsg_runtime import tsg_v1_runtime, tsg_v2_runtime   # ← NEW (TSG_V1) ── TSG_V2_20261216 ──
from app.engine.tma.tma_selection_loop import tma_selection_loop  # ← NEW (TMA_V1)
from app.engine.tma2.tma2_selection_loop import tma2_selection_loop  # ← NEW (TMA_V2)
from app.engine.orb.orb_runtime import orb_v1_runtime                 # ← NEW (ORB_V1)
from app.engine.vet.vet_selection_loop import vet_selection_loop      # ← NEW (VET_V1)
from app.engine.brk.brk_runtime import brk_v1_runtime                 # ← NEW (BRK_V1)

# SCALP_V3 hedge-GTT reconcile loop — detects the hedge SL-only GTT firing in
# LIVE mode and closes the trade so the single-trade gate is freed. Launched as
# a standalone async task next to the V3 selection loop (same enabled+license
# gate). Self-contained: V1 / BB / HA / V2 untouched.
from app.jobs.scalp_v3_gtt_reconcile import scalp_v3_gtt_reconcile_loop

from app.backtest import queue_worker

# ── EXPIRY_ERA_STARTUP BEGIN ──────────────────────
# One-time, marker-gated repair of pre-Sep-2025 expiry labels in the backtest
# corpus (Thursday→Tuesday era change; see app/backtest/maintenance.py).
# Runs BEFORE the backtest worker resumes so no run sees a half-labeled
# corpus. Marker present → instant no-op. FAIL-SAFE: any error is logged and
# swallowed — the trading app must boot regardless; the repair retries next
# boot and unrepaired old years stay days_uncovered (fail closed) meanwhile.
# Remove: this block + app/backtest/maintenance.py. grep "EXPIRY_ERA_STARTUP".
try:
    from app.backtest.maintenance import ensure_expiry_era_labels
    _era = ensure_expiry_era_labels()

    # ── SPOT_STAMP_REPAIR ── self-gating one-time fix for the 1-minute
    # spot stamp shift (see app/backtest/spot_stamp_repair.py). Runs on
    # every machine, no-ops instantly once the marker is set.
    # ── SPOT_STAMP_ALWAYS_20261031 ── every boot, on its own thread (boot
    # never waits on the scan); logs only when it repairs something.
    def _spot_stamp_bg():
        try:
            from app.backtest.spot_stamp_repair import ensure_spot_stamps
            _spot = ensure_spot_stamps(log=write_audit_log)
            if _spot.get("days_repaired"):
                write_audit_log(f"[BACKTEST][SPOT_STAMP] {_spot}")
        except Exception as _e:
            write_audit_log(f"[BACKTEST][SPOT_STAMP][FAIL] {_e!r}")
    import threading as _ss_threading
    _ss_threading.Thread(target=_spot_stamp_bg, daemon=True, name="spot-stamp-check").start()
    if _era.get("status") not in ("already_done", "no_db"):
        print(f"[EXPIRY_ERA_STARTUP] {_era}")
except Exception as _e:                                    # noqa: BLE001
    print(f"[EXPIRY_ERA_STARTUP] repair failed (will retry next boot): {_e}")
# ── EXPIRY_ERA_STARTUP END ────────────────────────

queue_worker.resume_on_startup()

# --------------------------------------------------
# APP
# --------------------------------------------------

app = FastAPI(title="Scalp App Backend")

# --------------------------------------------------
# REGISTER ROUTERS
# --------------------------------------------------

app.include_router(system_router)
app.include_router(log_router, dependencies=[Depends(_require_admin_ui)])   # ── UI_SAY_IT_20261225 ── (TD-356) the whole engine log, rules included: only the admin's Debug panel reads it
app.include_router(config_router)
app.include_router(debug_router,    dependencies=[Depends(_require_admin_ui)])
app.include_router(debug_ui_router, dependencies=[Depends(_require_admin_ui)])
app.include_router(market_indices_router)
app.include_router(paper_trades_router)
# ── KILL_SWITCH BEGIN ── per-strategy kill: close all live exposure, verify
# flat, then flip mode → PAPER (app/execution/kill_switch.py owns doctrine)
from app.api.kill_routes import router as kill_router
app.include_router(kill_router)
# ── ACCOUNT_GUARD_20261224 ── (TD-338, TD-339) the Stop button and the account loss limit; same rule as KILL
from app.api.account_guard_routes import router as account_guard_router
app.include_router(account_guard_router)
# ── KILL_SWITCH END ──

app.include_router(status_router)
app.include_router(selection_router)
app.include_router(strategy_router)
app.include_router(zerodha_router)
app.include_router(acc2_router)  # ACC2
app.include_router(trade_state_router)
app.include_router(trade_history_router)
app.include_router(positions_router)
app.include_router(signal_router)
app.include_router(ltp_router)
app.include_router(health_router)
app.include_router(telegram_router)
app.include_router(futures_candles_router)
app.include_router(relay_router)
app.include_router(app_settings_router)
app.include_router(scalp_v3_state_router)
app.include_router(scalpv5_state_router)
app.include_router(ic_state_router)
app.include_router(tsg_v1_state_router)
app.include_router(tsg_v2_state_router)   # ── TSG_V2_20261216 ──
app.include_router(tma_state_router)
app.include_router(tma2_state_router)
app.include_router(orb_state_router)
if emc_state_router is not None:   # ── EMC_V1_LIVE_20261011 ──
    app.include_router(emc_state_router)
if bb3_state_router is not None:   # ── BB3_PAPER_20261226 ──
    app.include_router(bb3_state_router)
if snx_state_router is not None:   # ── SNX_V1_20261228 ──
    app.include_router(snx_state_router)
app.include_router(vet_state_router)
app.include_router(closed_recent_router)   # ── CLOSED_RECENT_FLEET_20260921 ──
app.include_router(fleet_today_router)   # ── DASH_MODERN_20260925 ── GET /api/fleet/today
from app.api.payoff_routes import router as payoff_router   # ── PAYOFF_20261224 ── (TD-346)
app.include_router(payoff_router)   # ── PAYOFF_20261224 ── GET /api/fleet/payoff (read-only)
from app.api.strategy_visibility_routes import router as strategy_visibility_router   # ── OFF_HIDDEN_20261117 ── (TD-009)
app.include_router(strategy_visibility_router)   # ── OFF_HIDDEN_20261117 ── GET /api/strategies/visibility
app.include_router(margin_log_router)    # ── MARGIN_LOG_20261016 ── /api/margin-log/*
app.include_router(live_sizer_router)    # ── LIVE_SIZER_20261024 ── /api/live-sizer/*
from app.api.system_restart_routes import router as system_restart_router   # ── APP_RESTART_20261028 ──
app.include_router(system_restart_router)   # ── APP_RESTART_20261028 ── /api/system/restart, /api/system/boot-id
from app.api.vps_update_routes import router as vps_update_router   # ── VPS_UPDATER_20261208 ──
app.include_router(vps_update_router)       # ── VPS_UPDATER_20261208 ── /api/vps/update (VPS under systemd only)
from app.api.support_routes import router as support_router   # ── SUPPORT_DOOR_20261214 ──
app.include_router(support_router)          # ── SUPPORT_DOOR_20261214 ── /api/support/* (the user's switch, the banner)
from app.api.local_access_routes import router as local_access_router   # ── LOCAL_API_GUARD_20261224 ── (DEF-252)
app.include_router(local_access_router)     # ── LOCAL_API_GUARD_20261224 ── /api/local-access/* (the Wi-Fi control switch)
from app.api.statement_routes import router as statement_router   # ── STATEMENT_20261224 ── (TD-345)
app.include_router(statement_router)        # ── STATEMENT_20261224 ── /api/statement/* (Analytics → Statement; codenames only, so every licence)
from app.api.setup_routes import router as setup_router   # ── SETUP_SCREEN_20261215 ── (TD-232)
app.include_router(setup_router)            # ── SETUP_SCREEN_20261215 ── /api/setup/* (the first-run Setup screen)
from app.api.backup_routes import router as backup_router   # ── BACKUPS_20261224 ── (TD-344)
app.include_router(backup_router)           # ── BACKUPS_20261224 ── /api/backup/* (this computer's own daily backup)
from app.api.fleet_view_routes import router as fleet_view_router   # ── FLEET_IN_APP_20261216 ── (TD-260)
app.include_router(fleet_view_router, dependencies=[Depends(_require_admin_ui)])   # ── FLEET_IN_APP_20261216 ── /api/fleet-view/* (admin licences)
app.include_router(brk_state_router)
app.include_router(backtest_router, dependencies=[Depends(_require_admin_ui)])
# ── TRADE_REPLAY_LIVE_20261017 ── Trade Replay on the Trades / Analytics pages (/api/replay/*), same admin gate
from app.api.live_replay_routes import router as live_replay_router
app.include_router(live_replay_router, dependencies=[Depends(_require_admin_ui)])
# ── PARITY_V1_20261030 ── backtest-vs-app parity (/api/parity/*), same admin gate
from app.parity.parity_routes import router as parity_router
app.include_router(parity_router, dependencies=[Depends(_require_admin_ui)])
# ── SLIP_VIEW_20261031 ── live slippage report (/api/slippage/*), same admin gate
from app.slippage.slip_routes import router as slippage_router
app.include_router(slippage_router, dependencies=[Depends(_require_admin_ui)])
# ── TRUST_VIEW_20261217 ── backtest trust (/api/trust/*), same admin gate (each route also checks the licence)
from app.trust.trust_routes import router as trust_router
app.include_router(trust_router, dependencies=[Depends(_require_admin_ui)])
# ── GAP_RISK_20261218 ── overnight gap risk (/api/gap-risk/*), same admin gate (each route also checks the licence)
from app.risk.gap_risk_routes import router as gap_risk_router
app.include_router(gap_risk_router, dependencies=[Depends(_require_admin_ui)])
# ── BROKER_RECON_20261029 ── fleet broker reconciliation (/api/recon/*), same admin gate
from app.recon.recon_routes import router as recon_router
app.include_router(recon_router, dependencies=[Depends(_require_admin_ui)])
# ── DATA_RECORDER_20261029 ── own NIFTY data recorder (/api/recorder/*), same admin gate
from app.recorder.rec_routes import router as recorder_router
app.include_router(recorder_router, dependencies=[Depends(_require_admin_ui)])
# ── PF_SAVED_PDF_20261008 ── saved portfolios + portfolio PDF (/api/backtest/portfolios/*), same admin gate
from app.api.backtest_portfolio_routes import router as backtest_portfolio_router
app.include_router(backtest_portfolio_router, dependencies=[Depends(_require_admin_ui)])
# ── CRYPTO_LAB_OPEN BEGIN ── TEMPORARY gate toggle for the Crypto Lab.
# The crypto sub-router is mounted HERE (not inside backtest_router) so its
# gate is independent of the Backtest page's admin gate. Paths are unchanged:
# /api/backtest/crypto/*.
#   CRYPTO_LAB_OPEN_TO_ALL = True   -> any licensed user may use the lab
#   CRYPTO_LAB_OPEN_TO_ALL = False  -> admin-only (same gate as Backtest)
# REVERT: set False here AND in App.jsx (same flag name), rebuild.
# NOTE: while True, these routes are reachable WITHOUT admin on anything that
# can reach the port — keep the app OFF the public Funnel (same rule as the
# Backtest routes; see the auth-audit note in Backtest.jsx).
from app.api.crypto_lab_routes import crypto_router
CRYPTO_LAB_OPEN_TO_ALL = False   # ── CRYPTO_ADMIN_20261117 ── admin-only (Anbu 17 Nov); was True
if CRYPTO_LAB_OPEN_TO_ALL:
    app.include_router(crypto_router, prefix="/api/backtest")
else:
    app.include_router(crypto_router, prefix="/api/backtest",
                       dependencies=[Depends(_require_admin_ui)])
# ── CRYPTO_LAB_OPEN END ──


# ── BOOT_ISOLATION_20260817 (route) BEGIN ────────────────────────────
# MUST stay ABOVE the SCALP_UI_SERVE mount below. Starlette matches routes
# in registration order and Mount("/") matches everything, so any explicit
# route registered after it is unreachable (returns StaticFiles' 404).
@app.get("/boot-status")
def boot_status():
    """
    D3: makes a partial boot answerable without log archaeology.
    degraded=True means the process is serving but at least one component
    did not start. failures[] names them.
    """
    return {
        "startup_complete": getattr(app.state, "startup_complete", False),
        "startup_phase": getattr(app.state, "startup_phase", "unknown"),
        "degraded": getattr(app.state, "startup_degraded", False),
        "failures": getattr(app.state, "startup_failures", []),
    }
# ── BOOT_ISOLATION_20260817 (route) END ──────────────────────────────


# ====================================================================
# >>> SCALP_UI_SERVE BEGIN <<<
# Feature: serve the built React UI from the backend so mobile can use a
# single always-on origin (:47321 / Tailscale Funnel) instead of the
# fragile :3000 dev server. PURELY ADDITIVE — registered AFTER all routers
# above, so it can only ever catch requests no API router claimed.
# To remove this feature entirely: delete this whole block (BEGIN..END),
# revert the tauri.conf.json resources line, and revert main.rs. Find all
# parts with:  grep -rn "SCALP_UI_SERVE" .
#
# Safety properties:
#   - Mount at "/" sits LAST in the route table; Starlette checks mounts
#     after explicit routes, so /system/*, /api/scalp_v3/state, etc. win.
#   - Confirmed `curl :47321/` returned 404 before adding this (root free).
#   - Fail-open: if the build dir is missing, we log and serve API only —
#     startup never crashes, behavior degrades to exactly today's.
#   - React uses hash routing (/#/connections), so the server only needs
#     to serve "/" + static assets; no aggressive catch-all required.
# ====================================================================
import sys as _UISERVE_sys
from pathlib import Path as _UISERVE_Path
from fastapi.staticfiles import StaticFiles as _UISERVE_StaticFiles

# ── UISERVE_NOCACHE_20260908 ── the shell (index.html) must always be
# revalidated: a cached shell after a rebuild points at a hashed bundle
# that no longer exists → blank page on the phone. Hashed assets are
# immutable and keep default caching. no-cache (not no-store) still lets
# the browser use the ETag/304 path, so it costs nothing when unchanged.
class _UISERVE_NoCacheShell(_UISERVE_StaticFiles):
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        ctype = resp.headers.get("content-type", "")
        if ctype.startswith("text/html"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

# Resolve where the React build lives. Two execution modes:
#
#  (1) FROZEN (PyInstaller binary inside Scalp.app): __file__ points into
#      PyInstaller's temp extraction dir (_MEIPASS), NOT the on-disk
#      Resources/backend. The reliable anchor is sys.executable, which IS
#      the real on-disk binary path: Resources/backend/scalp-backend.
#         sys.executable           -> Resources/backend/scalp-backend
#         .parent                  -> Resources/backend
#         .parent.parent           -> Resources
#         .parent.parent/frontend/build -> Resources/frontend/build  (bundled)
#
#  (2) DEV (loose .py via uvicorn): __file__ is the real source path, so the
#      __file__-anchored candidates find the source-tree frontend/build.
#
# We try frozen-style first, then dev-style, and pick the first that has an
# index.html. Order is harmless: only an existing index.html is selected.
_uiserve_exe = _UISERVE_Path(_UISERVE_sys.executable).resolve().parent
_uiserve_here = _UISERVE_Path(__file__).resolve().parent
_uiserve_candidates = [
    _uiserve_exe.parent / "frontend" / "build",           # frozen: Resources/frontend/build
    _uiserve_here.parent / "frontend" / "build",          # dev: one up from api_server.py
    _uiserve_here.parent.parent / "frontend" / "build",   # dev: two up (source-tree fallback)
]
_uiserve_build_dir = next(
    (p for p in _uiserve_candidates if (p / "index.html").is_file()),
    None,
)

if _uiserve_build_dir is not None:
    # html=True serves index.html at "/" (and as fallback) while still
    # serving real asset files (JS/CSS/png) directly.
    app.mount(
        "/",
        _UISERVE_NoCacheShell(directory=str(_uiserve_build_dir), html=True),   # ── UISERVE_NOCACHE_20260908 ──
        name="scalp_ui_serve",
    )
    write_audit_log(f"[SCALP_UI_SERVE] Serving React UI from {_uiserve_build_dir}")
else:
    write_audit_log(
        "[SCALP_UI_SERVE] React build not found — UI not served from backend "
        f"(API only). Looked in: {[str(p) for p in _uiserve_candidates]}"
    )
# ====================================================================
# >>> SCALP_UI_SERVE END <<<
# ====================================================================

# --------------------------------------------------
# CORS
# --------------------------------------------------

# ── LOCAL_API_GUARD_20261224 ── (DEF-252) no more "*": only the app's window and pages served by this computer may read
# the answers from another origin. LocalApiGuard decides who may CHANGE something (this computer, Tailscale, and Wi-Fi
# devices only when the user allowed it). It is added first so it runs inside CORS: a refusal keeps its CORS headers.
from app.utils.local_api_guard import CORS_ORIGIN_REGEX, WINDOW_ORIGINS, LocalApiGuard
app.add_middleware(LocalApiGuard)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(WINDOW_ORIGINS),
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── TS_FUNNEL_SCOPE_20261017 ── FunnelGuard MUST stay the OUTERMOST middleware
# (Starlette runs the last-added middleware first, so keep this the LAST
# add_middleware call in this file). Anything that arrived via Tailscale
# serve/funnel may only reach GET /zerodha/callback; everything else gets a
# 404 before CORS, routers or the UI mount see it. Local, tailnet-IP and LAN
# access are untouched. See app/utils/funnel_guard.py.
from app.utils.funnel_guard import FunnelGuard as _TS_FunnelGuard
app.add_middleware(_TS_FunnelGuard)

# --------------------------------------------------
# CORE SINGLETONS
# --------------------------------------------------

zerodha_manager = ZerodhaManager()
broker = ZerodhaBroker(zerodha_manager)

# 🔔 TELEGRAM SCHEDULER INSTANCE
telegram_scheduler = TelegramScheduler()
app.state.telegram_scheduler = telegram_scheduler

# --------------------------------------------------
# BACKGROUND STARTUP STATE
# --------------------------------------------------
# Exposes background-init progress so /status (or a health route) can report
# whether heavy startup has finished. The HTTP server is live well before this
# flips to True.
app.state.startup_complete = False
app.state.startup_phase = "pending"


# --------------------------------------------------
# HEAVY STARTUP WORK (runs in background AFTER port is bound)
# --------------------------------------------------
# This is the exact same sequence as before, in the same order — only it now
# runs off the critical path so the HTTP port opens in a few seconds instead
# of waiting 80s+. Each block is timed so boot cost is visible in the log.
# ── BOOT_ISOLATION_20260817 BEGIN ────────────────────────────────────────
# Phase-isolated startup. Rationale in full at the top of
# apply_boot_isolation_20260817.py; short version: on 2026-08-16/17 a single
# NameError in the GC_V1 launch aborted _run_heavy_startup() and took every
# later launch AND all 13 EOD/morning crons down with it, silently, for a
# whole trading session.
#
# INVARIANT: no single strategy launch can prevent another launch, the
# scheduler, or startup completion. Failures are loud, not fatal.

def _boot_alert(label: str, err: BaseException) -> None:
    """
    Telegram CRITICAL for a startup phase failure. Infrastructure alert —
    deliberately NOT gated on any per-strategy notification toggle, mirroring
    services/disk_guard.py. Never raises: a Telegram outage must not turn a
    recoverable boot failure into a fatal one.
    """
    try:
        from app.api import telegram_api
        cfg = telegram_api.TELEGRAM_CONFIG or {}
        bot_token = (cfg.get("bot_token") or "").strip()
        if not bot_token:
            return
        msg = (f"\U0001F6A8 SCALP BOOT FAILURE\n\n"
               f"Phase: {label}\n"
               f"Error: {type(err).__name__}: {err}\n\n"
               f"That component did NOT start. Other components continued. "
               f"Check GET /boot-status.")
        for ch in (cfg.get("channels") or []):
            try:
                if not ch.get("enabled"):
                    continue
                chat_id = (ch.get("chat_id") or "").strip()
                if not chat_id:
                    continue
                if telegram_api.send_telegram_message(bot_token, chat_id, msg):   # ── STILL_WORKING_20261224 ──
                    told_label(label)
            except Exception as e:
                write_audit_log(f"[BOOT_GUARD][TG_CH_ERR] {e}")
    except Exception as e:
        write_audit_log(f"[BOOT_GUARD][TG_ERR] {e}")


# ── ACC2_TASKGUARD 20260818 ──────────────────────────────────────────
# asyncio.create_task() SCHEDULES a coroutine; it does not run it. If the
# coroutine raises later, asyncio swallows the exception until the task is
# garbage-collected — so a strategy can die seconds after we log
# "<X> standalone runtime launched" with no error anywhere. _boot_guard
# protects the SCHEDULING; this protects the RUNNING. Same Telegram
# CRITICAL path, never raises.
def _supervise(task, label: str, perpetual: bool = True):
    """perpetual=True  -> a clean return is ABNORMAL (strategy loops must
                          never exit while the app runs).
       perpetual=False -> one-shot work (startup phase, version check);
                          returning is the SUCCESS path, only raises alert.
    ── TASKGUARD_FIX 20260818 ── v1 alerted on every clean return, which
    fired false "BOOT FAILURE" alerts for _run_heavy_startup and the
    version check the moment they finished normally."""
    def _done(t):
        try:
            if t.cancelled():
                write_audit_log(f"[SYSTEM][TASK_CANCELLED] {label}")
                return
            err = t.exception()
        except Exception:
            return
        if err is None:
            if not perpetual:
                write_audit_log(f"[SYSTEM][TASK_DONE] {label} — completed")
                return
            # A perpetual strategy loop returning IS abnormal.
            write_audit_log(f"[SYSTEM][TASK_EXITED] {label} — coroutine "
                            f"returned; strategy is no longer running")
            _boot_alert(f"{label} (task exited)",
                        RuntimeError("coroutine returned unexpectedly"))
            return
        write_audit_log(f"[SYSTEM][TASK_CRASHED] {label} — "
                        f"{type(err).__name__}: {err}")
        try:
            write_audit_log(f"[SYSTEM][TASK_CRASHED][TRACE] {label} — "
                            f"{''.join(traceback.format_exception(type(err), err, err.__traceback__))}")
        except Exception:
            pass
        try:
            app.state.startup_failures.append(
                {"phase": f"{label} (crashed after launch)",
                 "error": f"{type(err).__name__}: {err}"})
        except Exception:
            pass
        _boot_alert(f"{label} (crashed after launch)", err)
    try:
        task.add_done_callback(_done)
    except Exception:
        pass
    return task
# ── ACC2_TASKGUARD END ───────────────────────────────────────────────


@contextmanager
def _boot_guard(label: str):
    """
    Isolate one startup phase. Logs + alerts + records on failure, then lets
    startup continue. app.state.startup_failures is the machine-readable
    record; /boot-status serves it.
    """
    try:
        yield
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        write_audit_log(f"[SYSTEM][BOOT_FAIL] {label} — {detail}")
        write_audit_log(f"[SYSTEM][BOOT_FAIL][TRACE] {label} — "
                        f"{traceback.format_exc()}")
        try:
            app.state.startup_failures.append({"phase": label,
                                               "error": detail})
        except Exception:
            pass
        _boot_alert(label, e)


async def _run_heavy_startup():
    import time
    _t = time.time()

    def lap(label):
        nonlocal _t
        now = time.time()
        write_audit_log(f"[BOOT-TIMING] {label}: {now - _t:.1f}s")
        _t = now

    app.state.startup_failures = []

    # --------------------------------------------------
    # HOUSEKEEPING
    # --------------------------------------------------
    app.state.startup_phase = "housekeeping"
    with _boot_guard("log_housekeeping"):
        run_log_housekeeping()
        write_audit_log("[SYSTEM] Log housekeeping completed")
        lap("log_housekeeping")

    with _boot_guard("db_housekeeping"):
        run_housekeeping()
        _supervise(asyncio.create_task(housekeeping_loop()), "housekeeping_loop")
        write_audit_log("[SYSTEM] DB housekeeping started")
        lap("db_housekeeping")

    with _boot_guard("state_dir"):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        write_audit_log(f"[SYSTEM] State dir = {STATE_DIR}")

    # ── SETTINGS_KEPT_20270102 ── (DEF-466) before any strategy runs: one that KILL has closed, and that could not be set to PAPER since
    # because its settings could not be read, opens no new real trade until it is
    with _boot_guard("kill_holds"):
        from app.execution import kill_switch
        kill_switch.take_up()

    # --------------------------------------------------
    # STRATEGY INIT  (unchanged order/logic + PHASE 2 license gate)
    # --------------------------------------------------
    app.state.startup_phase = "strategies"
    from app.strategy.strategy_registry import STRATEGIES

    for strategy_id, cfg in STRATEGIES.items():

        if not cfg.get("enabled", False):
            write_audit_log(f"[SYSTEM] Strategy {strategy_id} disabled — skipping")
            continue

        # PHASE 2 LICENSE GATE: ADMIN entitlements are ["*"] so this is
        # always True for admin builds — provably identical behavior.
        if not license_state.license_allows_strategy(strategy_id):
            write_audit_log(
                f"[LICENSE] Strategy {strategy_id} not licensed — skipping"
            )
            continue

        if strategy_id == "SCALP_V3":
            write_audit_log(
                "[SYSTEM] SCALP_V3 deferred — launched via standalone selection loop"
            )
            continue

        if strategy_id == "SCALP_V5":
            write_audit_log(
                "[SYSTEM] SCALP_V5 deferred — launched via standalone selection loop"
            )
            continue

        if strategy_id in ("TSG_V1", "TSG_V2"):   # ── TSG_V2_20261216 ──
            write_audit_log(
                f"[SYSTEM] {strategy_id} deferred — launched via standalone runtime"
            )
            continue
        if strategy_id in ("IC_V1", "IC_V2", "IC_V4"):   # ── IC_SPLIT ── ── IC4_ICEFIELD_20261211 ──
            write_audit_log(
                f"[SYSTEM] {strategy_id} deferred — launched via "
                f"standalone runtime"
            )
            continue

        # D1: per-strategy isolation. A bad slot/executor for one strategy
        # no longer prevents the others from initialising.
        with _boot_guard(f"strategy_init {strategy_id}"):
            write_audit_log(f"[SYSTEM] Initializing strategy {strategy_id}")

            # ── ACC2_W3 ── executor follows the per-strategy account binding
            from app.execution.executor_factory import get_executor_for_strategy
            strategy_executor = get_executor_for_strategy(strategy_id)

            for slot_name in cfg.get("slots", []):
                TradeStateManager(
                    strategy_id=strategy_id,
                    name=slot_name,
                    executor=strategy_executor,
                    state_file=STATE_DIR / f"{strategy_id}_{slot_name}.json",
                    price_provider=None,
                )

            StrategyRuntimeManager.start(strategy_id, zerodha_manager)
            write_audit_log(f"[SYSTEM] Strategy {strategy_id} runtime started")
            lap(f"strategy {strategy_id}")

    # --------------------------------------------------
    # TRADE RECOVERY
    # --------------------------------------------------
    app.state.startup_phase = "recovery"
    with _boot_guard("recover_trades"):
        recover_trades_from_zerodha()
        lap("recover_trades")

    # --------------------------------------------------
    # ZERODHA INSTRUMENTS + INDEX STATE + PIVOTS
    # --------------------------------------------------
    with _boot_guard("instruments_and_index_state"):
        if zerodha_manager.is_trade_ready():
            kite = (
                zerodha_manager.get_data_kite()
                or zerodha_manager.get_trade_kite()
            )
            if kite:
                app.state.startup_phase = "instruments"
                ensure_instruments_dump(kite.api_key, kite.access_token)
                # Fix 1: capture a DATED snapshot of today's NFO master so future
                # backtests can reconstruct the correct per-day weekly expiry and
                # backfill expired weeklies (whose tokens Kite flushes at expiry).
                try:
                    snapshot_instruments_for_today(kite)
                except Exception as _e:
                    write_audit_log(f"[INSTR_SNAPSHOT][WARN] startup snapshot failed: {_e!r}")
                lap("instruments")

                load_index_prev_close_once(kite)
                seed_index_ltp_once(kite)
                lap("index_state")

                PivotCache.initialize(kite)
                write_audit_log("[PIVOT] PivotCache initialized")
                lap("pivot_cache")

                write_audit_log("[ZERODHA] Instruments + index state loaded")

    # ── INDEX_PREVCLOSE_ROLLOVER BEGIN (watchdog launch) ──
    # Started OUTSIDE the is_trade_ready() gate on purpose:
    #   (a) rolls prev_close over the midnight boundary so a backend
    #       left running overnight never serves a stale reference
    #       (2026-08-13 bug: BANKNIFTY change sign flipped on dash);
    #   (b) self-heals a startup where trade wasn't ready and the
    #       gated loader above never ran — watchdog populates
    #       prev_close once the morning login lands.
    with _boot_guard("index_prev_close_watchdog"):
        _supervise(asyncio.create_task(index_prev_close_watchdog(zerodha_manager)), "index_prev_close_watchdog")
        write_audit_log("[SYSTEM] Index prev_close rollover watchdog launched")
    # ── INDEX_PREVCLOSE_ROLLOVER END (watchdog launch) ──

    # ── INDEX_LTP_FEEDER_20261015 BEGIN (feeder launch) ──
    # Index LTP was written only by the SCALP_V1/V3/V5 tick engines; a licence
    # running none of them froze the Dashboard index strip at the boot seed.
    # REST fallback, active ONLY while no tick engine feeds the indices (zero
    # calls on WS-fed machines). Outside is_trade_ready() on purpose: it
    # waits politely for the morning login, like the watchdog above.
    with _boot_guard("index_ltp_feeder"):
        from app.marketdata.index_ltp_feeder import index_ltp_feeder
        _supervise(asyncio.create_task(index_ltp_feeder(zerodha_manager)), "index_ltp_feeder")
        write_audit_log("[SYSTEM] Index LTP feeder launched (REST fallback when no WS index ticks)")
    # ── INDEX_LTP_FEEDER_20261015 END (feeder launch) ──

    # ── STRATEGY_INDEPENDENCE_20261015 BEGIN (shared feed launch) ──
    # BB_V1 / BB_V2 / HA_V1 ride the shared socket only SCALP_V1 creates. The
    # loop decides: feed-only socket when a BB/HA strategy runs WITHOUT
    # SCALP_V1; otherwise it logs "not needed" and returns (one-shot task).
    with _boot_guard("shared_tick_feed"):
        from app.marketdata.shared_tick_feed import shared_tick_feed_loop
        _supervise(asyncio.create_task(shared_tick_feed_loop(zerodha_manager)),
                   "shared_tick_feed", perpetual=False)
    # ── STRATEGY_INDEPENDENCE_20261015 END (shared feed launch) ──

    # --------------------------------------------------
    # SCHEDULER
    # --------------------------------------------------
    # D2: MOVED AHEAD OF THE STANDALONE LAUNCHES (2026-08-17). These crons
    # are the last-resort EOD/morning safety net for every strategy. They
    # previously sat behind ~8 unguarded launch statements, so one typo in a
    # launch line silently deregistered all 13. Registration order has no
    # behavioural effect — cron triggers fire on wall clock — so registering
    # first is strictly safer.
    # ── EOD_1515_FIX_20260821 BEGIN ── stale-row sweep BEFORE anything
    # else in this phase and before every strategy launch: a prior-day OPEN
    # paper row must be closed as STALE_EOD_SWEEP before an engine can
    # resume it as a live position (the 2026-08-21 09:48 SL-on-yesterday's-
    # row symptom). Own guard: a sweep failure must not take the scheduler
    # down with it.
    app.state.startup_phase = "stale_paper_sweep"
    with _boot_guard("stale_paper_sweep"):
        boot_close_stale_paper_rows()
    # ── EOD_1515_FIX_20260821 END ──
    app.state.startup_phase = "scheduler"
    with _boot_guard("scheduler"):
        # ── EOD_1515_FIX_20260821 ── APScheduler's default
        # misfire_grace_time is 1 SECOND: a sleeping Mac / closed app at the
        # cron second silently discarded the entire EOD fleet for the day
        # (2026-08-19/20 overnight-carry incident). One hour of grace +
        # coalesce means a wake-up at e.g. 15:41 still runs each missed EOD
        # exactly once; every close path is idempotent (WHERE state='OPEN' /
        # exit_time IS NULL) and trading-day gated, so a late run is safe.
        scheduler = BackgroundScheduler(
            timezone="Asia/Kolkata",
            job_defaults={"misfire_grace_time": 3600, "coalesce": True},
        )

        scheduler.add_job(
            paper_trade_eod_job, trigger="cron", hour=15, minute=25,
            id="paper_trade_eod_squareoff", replace_existing=True,
        )
        # ── EOD_1515_FIX_20260821 BEGIN ──
        # SCALP_V1 EOD re-registered (its docstring always claimed this cron
        # existed; it was lost in the D2 move). 15:15 per CAS doctrine: the
        # index stops continuous trading at 15:15, so spot-signal intraday
        # strategies must be flat by then. Handles paper AND live internally.
        scheduler.add_job(
            scalp_live_eod_job, trigger="cron", hour=15, minute=15,
            id="scalp_v1_live_eod_squareoff", replace_existing=True,
        )
        # Watchdog AFTER every intraday EOD layer (15:15 primaries, 15:25
        # sweep, 15:26 TSG, 15:28 PST): any surviving OPEN non-exempt paper
        # row → bell + Telegram CRITICAL while NFO still trades (to 15:40),
        # so a failed EOD is fixable same-day instead of carrying overnight.
        scheduler.add_job(
            eod_open_row_watchdog_job, trigger="cron", hour=15, minute=35,
            id="eod_open_row_watchdog", replace_existing=True,
        )
        # ── EOD_1515_FIX_20260821 END ──
        scheduler.add_job(
            # ── EOD_1515_FIX_20260821 ── 15:25 → 15:15. The BB engine has
            # no internal EOD clock (auto_square_off_time is stored but read
            # by no backend code), so THIS cron is BB's primary exit — it now
            # fires at the time the UI has always promised, and by 15:15 per
            # CAS doctrine (index frozen after 15:15).
            bb_live_eod_job, trigger="cron", hour=15, minute=15,
            id="bb_live_eod_squareoff", replace_existing=True,
        )
        scheduler.add_job(
            # ── EOD_1515_FIX_20260821 ── 15:25 → 15:15 (same rationale as
            # BB_V1: cron IS the primary exit; CAS doctrine).
            bb_live_eod_v2_job, trigger="cron", hour=15, minute=15,
            id="bb_v2_live_eod_squareoff", replace_existing=True,
        )
        scheduler.add_job(
            ha_live_eod_job, trigger="cron", hour=15, minute=25,
            id="ha_live_eod_squareoff", replace_existing=True,
        )
        scheduler.add_job(
            scalp_v3_live_eod_job, trigger="cron", hour=15, minute=25,
            id="scalp_v3_live_eod_squareoff", replace_existing=True,
        )
        # ── SCALP_V5 BEGIN ──
        scheduler.add_job(
            scalpv5_live_eod_job, trigger="cron", hour=15, minute=25,
            id="scalpv5_live_eod_squareoff", replace_existing=True,
        )
        # ── SCALP_V5_LIVE_EOD_SETTINGS_20260826 ── config-driven square-off.
        # The cron above is left registered as an unconditional BACKSTOP; this
        # watchdog fires the same (idempotent) job at the Settings-configured
        # minute, so changing the time needs no restart. If the watchdog dies,
        # 15:25 still happens — the failure mode is "squared off later", never
        # "carried overnight".
        scheduler.add_job(
            scalpv5_eod_tick, trigger="cron", hour=15, minute="0-29",
            id="scalpv5_eod_watchdog", replace_existing=True,
        )
        # ── BROKER_SESSION_GUARD_20261022 ── Kite-login alarm: 08:45 warn,
        # 09:10 critical, mid-day loss critical, recovery info.
        scheduler.add_job(
            broker_session_watch_job, trigger="cron", day_of_week="mon-fri",
            hour="8-15", minute="*/2", args=[zerodha_manager],
            id="broker_session_watch", replace_existing=True,
        )
        # ── SCALP_V5 END ──
        # ── IC BEGIN (IC_SPLIT: shared V1/V2) ──
        # ONE EOD job serves BOTH IC instances: fires 15:25, iterates the
        # IC_REGISTRY and waits internally per instance to expiry_exit_time
        # (NEXT_OPEN mode: closes ONLY today-entered expiring legs, DA5) or
        # exit_time (legacy EOD mode: full square-off). Misfire acts
        # immediately. Second layer: each ICEngine's own continuous
        # session-end backstop.
        scheduler.add_job(
            ic_live_eod_job, trigger="cron", hour=15, minute=25,
            id="ic_live_eod_squareoff", replace_existing=True,
        )
        scheduler.add_job(
            tsg_live_eod_job, trigger="cron", hour=15, minute=26,
            id="tsg_v1_live_eod_squareoff", replace_existing=True,
        )
        scheduler.add_job(   # ── TSG_V2_20261216 ── belt to the engine's backstop at its 15:29 exit
            tsg_v2_live_eod_job, trigger="cron", hour=15, minute=29,
            id="tsg_v2_live_eod_squareoff", replace_existing=True,
        )
        # IC carry morning (ONE_NIGHT_MAX instances only): fires 09:08 IST —
        # pre-market GTT teardown (first-candle rule), waits to
        # next_open_time (09:16), then the morning square-off retry loop.
        # No-op with no carried legs on any instance (an EOD-mode IC_V1
        # never carries — structural no-op). Second layer: each ICEngine's
        # continuous carry-morning state machine.
        scheduler.add_job(
            ic_morning_job, trigger="cron", hour=9, minute=8,
            id="ic_morning_squareoff", replace_existing=True,
        )
        # ── IC END ──
        # ── TMA_V1 BEGIN ──
        # Layer-three safety net (candle path + coordinator are layers 1-2).
        # trade_mode-aware: INTRADAY/expiry-day → square off; positional
        # carry → no-op; loop dead → STALE paper rows / CRITICAL for live.
        scheduler.add_job(
            tma_live_eod_job, trigger="cron", hour=15, minute=25,
            id="tma_live_eod_squareoff", replace_existing=True,
        )
        # ── TMA_V1 END ──
        # ── TMA_V2 BEGIN ── same three-layer square-off contract as TMA_V1
        # (candle path → coordinator boundary → this cron), own manager and
        # own tma2_trades rows.
        scheduler.add_job(
            tma2_live_eod_job, trigger="cron", hour=15, minute=25,
            id="tma2_live_eod_squareoff", replace_existing=True,
        )
        # ── TMA_V2 END ──
        # ── ORB_V1 BEGIN ── 13:05 EOD backstop UNDER the engine's own
        # 13:00 exit (LD5). Intraday-only; the generic 15:25 sweep is a
        # second backstop below this one (no exemption). Unique id — a
        # reused id silently replaces another strategy's cron.
        scheduler.add_job(
            orb_live_eod_job, trigger="cron", hour=13, minute=5,
            id="orb_v1_eod_backstop", replace_existing=True,
            day_of_week="mon-fri", timezone="Asia/Kolkata")
        # ── ORB_V1 END ──
        # ── VET_V1 BEGIN ── 15:25 safety net UNDER the coordinator's own
        # boundary exits (expiry 15:20, eod_square at exit_time). Positional
        # carries are a deliberate no-op inside the job itself; same-day
        # expiry always closes. Unique id — a reused id silently replaces
        # another strategy's cron (replace_existing=True).
        scheduler.add_job(
            vet_live_eod_job, trigger="cron", hour=15, minute=25,
            id="vet_live_eod_squareoff", replace_existing=True,
            day_of_week="mon-fri", timezone="Asia/Kolkata")
        # ── VET_V1 END ──
        # ── BRK_V1 BEGIN ── 15:16 safety net ONE MINUTE after the engine's
        # own 15:15 EOD tick (the parity path). LD6: BRK is NOT overnight-
        # exempt — the generic 15:25 paper sweep is the second backstop for
        # PAPER rows; this job's real duty is LIVE rows (CRITICAL alert if
        # the runtime is unreachable — it has no executor of its own).
        # Unique id — a reused id silently replaces another strategy's cron.
        scheduler.add_job(
            brk_live_eod_job, trigger="cron", hour=15, minute=16,
            id="brk_live_eod_squareoff", replace_existing=True,
            day_of_week="mon-fri", timezone="Asia/Kolkata")
        # ── BRK_V1 END ──
        # ── EMC_V1_LIVE_20261011 BEGIN ── 15:17 backstop UNDER the engine's own
        # sale at 15:01 (── EMBER_F_20270101 ──; the generic 15:25 sweep leaves Ember
        # alone, as it does Sphinx and Beacon). Lazy import: an EMC import error
        # never blocks the scheduler. Unique id.
        try:
            from app.jobs.emc_live_eod import emc_live_eod_job
            scheduler.add_job(
                emc_live_eod_job, trigger="cron", hour=15, minute=17,
                id="emc_v1_eod_backstop", replace_existing=True,
                day_of_week="mon-fri", timezone="Asia/Kolkata")
        except Exception as _emc_job_err:
            write_audit_log(f"[SYSTEM] EMC_V1 EOD backstop NOT scheduled: {_emc_job_err!r}")
        # ── EMC_V1_LIVE_20261011 END ──
        # ── BB3_PAPER_20261226 ── BEGIN — 15:23 backstop under Beacon's own square-off (15:20 / 15:21; the engine's own backstop from
        # 15:22). It keeps the weekend call. Lazy import: a BB_V3 import error never blocks the scheduler.
        try:
            from app.jobs.bb3_live_eod import bb3_live_eod_job
            scheduler.add_job(
                bb3_live_eod_job, trigger="cron", hour=15, minute=23,
                id="bb_v3_eod_backstop", replace_existing=True,
                day_of_week="mon-fri", timezone="Asia/Kolkata")
        except Exception as _bb3_job_err:
            write_audit_log(f"[SYSTEM] BB_V3 EOD backstop NOT scheduled: {_bb3_job_err!r}")
        # ── BB3_PAPER_20261226 ── END
        # ── SNX_V1_20261228 ── BEGIN — 15:23 backstop under Sphinx's own sales (morning 15:01, break 15:11; the engine's own backstop
        # from 15:22). It keeps the weekend and the evening trade. Lazy import: a SNX_V1 import error never blocks the scheduler.
        try:
            from app.jobs.snx_live_eod import snx_live_eod_job
            scheduler.add_job(
                snx_live_eod_job, trigger="cron", hour=15, minute=23,
                id="snx_v1_eod_backstop", replace_existing=True,
                day_of_week="mon-fri", timezone="Asia/Kolkata")
        except Exception as _snx_job_err:
            write_audit_log(f"[SYSTEM] SNX_V1 EOD backstop NOT scheduled: {_snx_job_err!r}")
        # ── SNX_V1_20261228 ── END
        # Fix 1: daily dated NFO instrument snapshot (Mon–Fri, 09:05 IST). Builds
        # ~/.scalp-app/state/instruments_history/NFO_YYYY-MM-DD.csv so future
        # backtests can resolve expired weeklies' tokens. Idempotent per day.
        scheduler.add_job(
            snapshot_job_factory(zerodha_manager),
            trigger="cron", day_of_week="mon-fri", hour=9, minute=5,
            id="instruments_daily_snapshot", replace_existing=True,
        )
        # ── CONTRACT_LIST_20261229 ── (DEF-402) the day's contract list before the market opens, never inside an entry
        scheduler.add_job(
            contract_list_job, args=[zerodha_manager],
            trigger="cron", day_of_week="mon-fri", hour="8-15", minute="*", second=30,
            id="contract_list_daily", replace_existing=True, timezone="Asia/Kolkata",
        )

        # ── EOD_OBS_20260821 ── listener + logging bridge BEFORE start
        # (so even the very first fire is covered), jobs-table dump AFTER
        # (so the boot log proves what is actually scheduled).
        # ── DASH_MODERN_20260925 ── fleet MTM sampler for the Modern dashboard's
        # chart: one row per (strategy, book) + per-book fleet totals, every
        # minute; the NFO-session gate (holiday-aware is_market_open) lives in
        # the job itself. Read-only against every engine; never raises. Unique
        # id — a reused id silently replaces another strategy's cron.
        scheduler.add_job(
            fleet_mtm_sample_job, trigger="cron", day_of_week="mon-fri",
            hour="9-15", minute="*", id="fleet_mtm_sampler",
            replace_existing=True, timezone="Asia/Kolkata")
        # ── MARGIN_LOG_20261016 ── basket margin of every strategy's open
        # legs (paper + live, separately). Read-only; never raises; own id.
        # ── MARGIN_LOG_ENTRY_20261016 ── every minute now: a margin call on
        # each ENTRY / leg CHANGE from 09:17 (clear of the 09:16 burst), a
        # TIMER pass every 5th minute 09:20–15:25; the gates live in the job.
        scheduler.add_job(
            margin_log_sample_job, trigger="cron", day_of_week="mon-fri",
            hour="9-15", minute="*", id="margin_log_sampler",
            replace_existing=True, timezone="Asia/Kolkata")
        # ── LIVE_SIZER_20261024 ── suggest-only lot sizer: 09:05 morning check
        # (snapshot + one bell alert when a suggestion differs from Settings),
        # 15:50 ledger ingest. Trading-day gate inside; never raises; own ids.
        scheduler.add_job(
            live_sizer_job, trigger="cron", day_of_week="mon-fri", hour=9, minute=5,
            args=["morning"], id="live_sizer_morning", replace_existing=True, timezone="Asia/Kolkata")
        scheduler.add_job(
            live_sizer_job, trigger="cron", day_of_week="mon-fri", hour=15, minute=50,
            args=["close"], id="live_sizer_close", replace_existing=True, timezone="Asia/Kolkata")
        # ── DATA_RECORDER_20261029 ── own NIFTY data recorder: ONE driver every
        # minute, every day; it only decides and hands the work to its own worker
        # thread (no overlap, never blocks the scheduler). Admin licence only;
        # writes ~/.scalp-app/recorder/NIFTY.db, never backtest.db. Lazy import,
        # unique id.
        try:
            from app.recorder.rec_jobs import recorder_driver_job
            scheduler.add_job(
                recorder_driver_job, trigger="cron", minute="*",
                id="data_recorder_driver", replace_existing=True, timezone="Asia/Kolkata")
        except Exception as _rec_job_err:
            write_audit_log(f"[SYSTEM] data recorder NOT scheduled: {_rec_job_err!r}")
        # ── REPLAY_OWN_INDEX_20261228 ── the candles of Beacon's and Sphinx's trades, for their replay, before the contracts
        # expire (Kite forgets them then). Charts only; asks Kite for nothing when there is no such trade.
        try:
            from app.backtest.replay.live_replay import keep_job
            scheduler.add_job(
                keep_job, trigger="cron", day_of_week="mon-fri", hour="15-16", minute=52, id="replay_keep_candles",
                replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3600, timezone="Asia/Kolkata")
        except Exception as _keep_job_err:
            write_audit_log(f"[SYSTEM] replay candles NOT scheduled: {_keep_job_err!r}")
        # ── BROKER_RECON_20261029 ── broker vs app positions every 45 s (alert-only,
        # Zerodha, admin licence; window + 09:15–09:18 burst gate inside the job).
        # Lazy import, unique id.
        try:
            from app.recon.recon_core import recon_job, POLL_S as _RECON_POLL_S
            scheduler.add_job(
                recon_job, trigger="interval", seconds=_RECON_POLL_S,
                id="broker_recon_poll", replace_existing=True, max_instances=1)
        except Exception as _recon_job_err:
            write_audit_log(f"[SYSTEM] broker reconciliation NOT scheduled: {_recon_job_err!r}")
        # ── STOP_AUDIT_20261224 ── (TD-342) every sold option has its stop at Zerodha, and no stop order is
        # left without a position: every 4 minutes, alert only, on EVERY licence (the job above is admin only).
        # Window, holidays and "nothing LIVE" are checked inside the job. Lazy import, unique id.
        try:
            from app.recon.stop_audit import stop_audit_job, EVERY_MIN as _STOP_AUDIT_MIN
            scheduler.add_job(
                stop_audit_job, trigger="cron", hour="9-15", minute=f"*/{_STOP_AUDIT_MIN}", second=35,
                id="broker_stop_audit", replace_existing=True, max_instances=1, coalesce=True,
                misfire_grace_time=60, timezone="Asia/Kolkata")
        except Exception as _stop_job_err:
            write_audit_log(f"[SYSTEM] stop check NOT scheduled: {_stop_job_err!r}")
        # ── SLIP_CAPTURE_20261029 ── fills of today's stamped orders (Kite only
        # returns TODAY's orders): 15:36 and 15:50, Mon–Fri. Lazy import, own ids.
        try:
            # ── TRUST_KEEP_20261217 ── (TD-275) every 5 min from 15:36 to 16:16 until the day is whole: final
            # status of every stamped order + (admin licence) the broker's day book under slippage/raw/.
            # If the trust module cannot load, the two runs of before.
            try:
                from app.trust.trust_keep import fill_job as _trust_fill_job, FILL_TIMES as _TRUST_FILL_TIMES
                for _hh, _mm in _TRUST_FILL_TIMES:
                    scheduler.add_job(_trust_fill_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,
                                      id=f"slip_fill_{_hh}{_mm:02d}", replace_existing=True, timezone="Asia/Kolkata",
                                      max_instances=1, coalesce=True)
            except Exception as _trust_fill_err:
                write_audit_log(f"[SYSTEM] broker day book NOT scheduled ({_trust_fill_err!r}); slippage fills at 15:36 and 15:50")
                from app.slippage.slip_store import slip_fill_job
                for _hh, _mm in ((15, 36), (15, 50)):
                    scheduler.add_job(slip_fill_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,
                                      id=f"slip_fill_{_hh}{_mm}", replace_existing=True, timezone="Asia/Kolkata")
        except Exception as _slip_err:
            write_audit_log(f"[SYSTEM] slippage fill job NOT scheduled: {_slip_err!r}")
        # ── TRUST_KEEP_20261217 ── (TD-275) the day's settings of every licensed strategy into
        # exports/trust_config.json (admin licence; also with the recorder off, as on a VPS). The first run of a
        # trading day from 09:14 writes; :44 and the later hours only catch a late start.
        try:
            from app.trust.trust_keep import config_job as _trust_config_job
            scheduler.add_job(_trust_config_job, trigger="cron", day_of_week="mon-fri", hour="9-15", minute="14,44",
                              id="trust_config_capture", replace_existing=True, timezone="Asia/Kolkata",
                              max_instances=1, coalesce=True)
        except Exception as _trust_cfg_err:
            write_audit_log(f"[SYSTEM] settings capture NOT scheduled: {_trust_cfg_err!r}")
        # ── ANGEL_SCRIP_SYNC_20261030 ── Angel One contract list: daily download
        # 08:30 (+08:50 retry) and a 09:05 pre-open check, Mon–Fri; a background
        # download at boot. All no-ops when no strategy is on Account 2.
        try:
            from app.marketdata.angel_scrip_sync import (
                sync_job as _angel_sync_job, preopen_check_job as _angel_preopen_job,
                start_boot_sync as _angel_boot_sync)
            for _hh, _mm in ((8, 30), (8, 50)):
                scheduler.add_job(_angel_sync_job, trigger="cron", day_of_week="mon-fri",
                                  hour=_hh, minute=_mm, args=[f"{_hh:02d}:{_mm:02d}"],
                                  id=f"angel_scrip_sync_{_hh:02d}{_mm:02d}",
                                  replace_existing=True, timezone="Asia/Kolkata")
            scheduler.add_job(_angel_preopen_job, trigger="cron", day_of_week="mon-fri",
                              hour=9, minute=5, id="angel_scrip_preopen",
                              replace_existing=True, timezone="Asia/Kolkata")
            _angel_boot_sync()
        except Exception as _angel_sync_err:
            write_audit_log(f"[SYSTEM] Angel scrip sync NOT scheduled: {_angel_sync_err!r}")
        # ── PARITY_DAILY_20261030 ── backtest-vs-app parity for the day, after the
        # recorder's final pull (15:40; job waits for it). 15:50 + a 16:10 retry,
        # once per day, admin only. Lazy import, own ids.
        try:
            from app.parity.parity_core import parity_daily_job
            for _hh, _mm in ((15, 50), (16, 10)):
                scheduler.add_job(parity_daily_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,
                                  id=f"parity_daily_{_hh}{_mm}", replace_existing=True, timezone="Asia/Kolkata")
        except Exception as _par_err:
            write_audit_log(f"[SYSTEM] daily parity NOT scheduled: {_par_err!r}")
        # ── TRUST_BRIDGE_20261217 ── (TD-277) backtest trust: after the LIVE VPS's nightly backup (16:30) the
        # admin's Mac pulls its read-only copy, replays the sessions and stores S and the bridge. 17:10 and
        # three retries; a copy already worked on is a no-op. Never on a VPS. Lazy import, own ids.
        try:
            from app.trust.trust_job import evening_job as _trust_evening_job, JOB_TIMES as _TRUST_JOB_TIMES
            for _hh, _mm in _TRUST_JOB_TIMES:
                scheduler.add_job(_trust_evening_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,
                                  id=f"trust_evening_{_hh}{_mm:02d}", replace_existing=True, timezone="Asia/Kolkata",
                                  max_instances=1, coalesce=True)
        except Exception as _trust_job_err:
            write_audit_log(f"[SYSTEM] backtest-trust evening job NOT scheduled: {_trust_job_err!r}")
        # ── SCREENER_VPS_20261231 ── (TD-435) the 10-year highs for the Fleet Monitor's stock screener, on an admin's VPS after the market:
        # daily candles only, in a thread of its own. Anywhere else the job answers "off". Lazy import, own ids.
        try:
            from app.monitor.screener_highs import vps_job as _highs_job, VPS_TIMES as _HIGHS_TIMES
            for _hh, _mm in _HIGHS_TIMES:
                scheduler.add_job(_highs_job, trigger="cron", day_of_week="mon-fri", hour=_hh, minute=_mm,
                                  id=f"screener_highs_{_hh}{_mm:02d}", replace_existing=True, timezone="Asia/Kolkata",
                                  max_instances=1, coalesce=True)
        except Exception as _highs_err:
            write_audit_log(f"[SYSTEM] the screener's 10-year highs NOT scheduled: {_highs_err!r}")
        # ── GAP_RISK_20261218 ── (TD-289) the evening gap-risk line, 15:20 on a trading day: what the LIVE legs carried
        # tonight lose if NIFTY opens 1,000 / 1,500 points away. Telegram on an admin licence, a line to the Fleet
        # Monitor from every machine that carries LIVE legs, nothing on a standard user's machine. Read-only.
        try:
            from app.risk.gap_risk import evening_job as _gap_risk_job, JOB_TIME as _GAP_RISK_TIME
            scheduler.add_job(_gap_risk_job, trigger="cron", day_of_week="mon-fri", hour=_GAP_RISK_TIME[0],
                              minute=_GAP_RISK_TIME[1], id="gap_risk_evening", replace_existing=True,
                              timezone="Asia/Kolkata", max_instances=1, coalesce=True)
        except Exception as _gap_risk_err:
            write_audit_log(f"[SYSTEM] gap-risk line NOT scheduled: {_gap_risk_err!r}")
        # ── TRUST_VIEW_20261217 ── the week's trust line, Fridays after the evening run
        try:
            from app.trust.trust_job import friday_job as _trust_friday_job, FRIDAY_TIME as _TRUST_FRIDAY
            scheduler.add_job(_trust_friday_job, trigger="cron", day_of_week="fri", hour=_TRUST_FRIDAY[0],
                              minute=_TRUST_FRIDAY[1], id="trust_friday", replace_existing=True,
                              timezone="Asia/Kolkata", max_instances=1, coalesce=True)
        except Exception as _trust_fri_err:
            write_audit_log(f"[SYSTEM] backtest-trust Friday line NOT scheduled: {_trust_fri_err!r}")
        # ── BACKUPS_20261224 ── (TD-344) this computer's own daily backup: a look every 10 minutes (the first one 2
        # minutes after the start). The look decides only: once a day, never 09:00–16:00 on a trading day, never on a
        # VPS; the work has its own thread. Lazy import, own id.
        try:
            from app.services.data_backup import backup_job as _backup_job, CHECK_EVERY_MIN as _BACKUP_MIN, FIRST_LOOK_S as _BACKUP_FIRST
            from datetime import datetime as _bdt, timedelta as _btd, timezone as _btz
            scheduler.add_job(_backup_job, trigger="interval", minutes=_BACKUP_MIN, id="data_backup", replace_existing=True,
                              next_run_time=_bdt.now(_btz.utc) + _btd(seconds=_BACKUP_FIRST), max_instances=1, coalesce=True)
        except Exception as _backup_err:
            write_audit_log(f"[SYSTEM] daily backup NOT scheduled: {_backup_err!r}")
        watch_scheduler(scheduler)   # ── STILL_WORKING_20261224 ──
        attach_scheduler_observability(scheduler)
        scheduler.start()
        log_scheduled_jobs(scheduler)
        # ── EOD_OBS_20260821 END ──
        write_audit_log("[SYSTEM] All EOD schedulers started)")
        lap("schedulers")

    # --------------------------------------------------
    # STANDALONE STRATEGY LAUNCHES
    # --------------------------------------------------
    # D1: each launch is independently guarded. Gates and call arguments are
    # byte-for-byte unchanged.
    app.state.startup_phase = "launches"

    # ── PST_REMOVAL_20260909 ── PST standalone launch removed (strategies retired).

    # --------------------------------------------------
    # SCALP_V3 STANDALONE LAUNCH  (mirrors SCALP_V2 + PHASE 2 license gate)
    # --------------------------------------------------
    with _boot_guard("launch SCALP_V3"):
        if STRATEGIES.get("SCALP_V3", {}).get("enabled", False) and \
                license_state.license_allows_strategy("SCALP_V3"):
            _supervise(asyncio.create_task(scalp_v3_selection_loop(zerodha_manager)), "scalp_v3_selection_loop")
            write_audit_log("[SYSTEM] SCALP_V3 standalone selection loop launched")

            # Hedge-GTT reconcile loop: closes a live V3 trade when its hedge
            # SL-only GTT fires at the broker, freeing the single-trade gate.
            # Without this the row stays OPEN until the signal contract hits its
            # own SL/TP or EOD, blocking the next trade. (LIVE only; paper exits
            # via the tick engine's _watch_exit.)
            _supervise(asyncio.create_task(scalp_v3_gtt_reconcile_loop()), "scalp_v3_gtt_reconcile_loop")
            write_audit_log("[SYSTEM] SCALP_V3 hedge-GTT reconcile loop launched")

    # ── SCALP_V5 BEGIN ──
    # SCALP_V5 STANDALONE LAUNCH (mirrors SCALP_V3 + PHASE 2 license gate).
    # No GTT-reconcile loop: V5 has no hedge SL-only GTT to reconcile — its
    # SL/TP GTT (when present) is handled by the tick watcher's cancel→verify
    # exit path + the TIME exit, and a fired SL/TP OCO leg flattens the
    # position which the next close_trade()/EOD reconciles via ALREADY_FLAT.
    with _boot_guard("launch SCALP_V5"):
        if STRATEGIES.get("SCALP_V5", {}).get("enabled", False) and \
                license_state.license_allows_strategy("SCALP_V5"):
            _supervise(asyncio.create_task(scalpv5_selection_loop(zerodha_manager)), "scalpv5_selection_loop")
            write_audit_log("[SYSTEM] SCALP_V5 standalone selection loop launched")
    # ── SCALP_V5 END ──

    # ── IC BEGIN (IC_SPLIT: shared V1/V2) ──
    # IC STANDALONE LAUNCH (mirrors SCALP_V5 + PHASE 2 license gate).
    # Time-entry iron condor: no selection loop, no candle pipeline. ONE
    # runtime PER STRATEGY (IC_V1 = legacy EOD condor, IC_V2 = NEXT_OPEN
    # / ONE_NIGHT_MAX + ADJ_ON_MTC); each builds its own group manager +
    # engine (entry scheduler + REST LTP watcher + continuous EOD
    # backstop) + GTT backstop monitor. Defaults ship
    # trade_execution_mode=OFF — launching a runtime with mode OFF places
    # no orders and enters no positions.
    # D1: guarded PER INSTANCE — IC_V1 failing must not strand IC_V2.
    for _ic_sid in IC_STRATEGY_IDS:
        with _boot_guard(f"launch {_ic_sid}"):
            if STRATEGIES.get(_ic_sid, {}).get("enabled", False) and \
                    license_state.license_allows_strategy(_ic_sid):
                _supervise(asyncio.create_task(ic_runtime(zerodha_manager, _ic_sid)), "ic_runtime")
                write_audit_log(f"[SYSTEM] {_ic_sid} standalone runtime launched")

    # ── TSG_V1 BEGIN ──
    # TSG_V1 STANDALONE LAUNCH (mirrors IC_V1; LD10 Phase 1).
    with _boot_guard("launch TSG_V1"):
        if STRATEGIES.get("TSG_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("TSG_V1"):
            _supervise(asyncio.create_task(tsg_v1_runtime(zerodha_manager)), "tsg_v1_runtime")
            write_audit_log("[SYSTEM] TSG_V1 standalone runtime launched")
    # ── TSG_V1 END ──
    # ── TSG_V2_20261216 ── TSG_V2 ("Tigris 2") beside it, same gates
    with _boot_guard("launch TSG_V2"):
        if STRATEGIES.get("TSG_V2", {}).get("enabled", False) and \
                license_state.license_allows_strategy("TSG_V2"):
            _supervise(asyncio.create_task(tsg_v2_runtime(zerodha_manager)), "tsg_v2_runtime")
            write_audit_log("[SYSTEM] TSG_V2 standalone runtime launched")

    # ── IC END ──

    # ── TMA_V1 BEGIN ──
    # TMA_V1 STANDALONE LAUNCH (mirrors PST + license gate). Triple-EMA
    # credit spread: 3-session EMA warmup, own KiteTicker, parity-by-
    # construction signals (backtest build_signals re-run per minute).
    # Ships mode=PAPER — launching starts paper trading; LIVE is a
    # Settings flip (dynamic mode, stamped per position).
    with _boot_guard("launch TMA_V1"):
        if STRATEGIES.get("TMA_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("TMA_V1"):
            _supervise(asyncio.create_task(tma_selection_loop(zerodha_manager)), "tma_selection_loop")
            write_audit_log("[SYSTEM] TMA_V1 standalone selection loop launched")
    # ── TMA_V1 END ──

    # ── TMA_V2 BEGIN ── four-EMA STACK (13/55/89/144 @5m) SELL-spread,
    # parity-by-construction signals (backtest build_signals_v2 re-run per
    # minute, 5-session warmup). Ships mode=PAPER — launching starts paper
    # trading; LIVE is a Settings flip (dynamic mode, stamped per position).
    # Own _boot_guard: a TMA_V2 launch failure must never abort the
    # launches that follow it (v10.2.9 NameError incident).
    with _boot_guard("launch TMA_V2"):
        if STRATEGIES.get("TMA_V2", {}).get("enabled", False) and \
                license_state.license_allows_strategy("TMA_V2"):
            _supervise(asyncio.create_task(tma2_selection_loop(zerodha_manager)), "tma2_selection_loop")
            write_audit_log("[SYSTEM] TMA_V2 standalone selection loop launched")
    # ── TMA_V2 END ──

    # ── ORB_V1 BEGIN ── static opening-range breakout (sealed 2026-09-03).
    # Standalone runtime: 1m spot builder -> parity core -> engine exits.
    # Own _boot_guard: an ORB_V1 failure must never abort other launches.
    with _boot_guard("launch ORB_V1"):
        if STRATEGIES.get("ORB_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("ORB_V1"):
            # ── ORB_BOOTFIX_20260904 ── the in-scope broker handle is
            # zerodha_manager (boot NameError 2026-09-04); _supervise per
            # the VET/BRK house pattern so a runtime death is logged.
            _supervise(asyncio.create_task(orb_v1_runtime(zerodha_manager)), "orb_v1_runtime")
            write_audit_log("[SYSTEM] ORB_V1 standalone runtime launched")
    # ── ORB_V1 END ──
    # ── VET_V1 BEGIN ── dual-EMA(10/20) + regime-channel trend following on
    # 5m NIFTY spot; parity-by-construction signals (the live engine re-runs
    # the backtest's vet_states over the growing day prefix, 10-session
    # warmup, prefix-stability guard that FREEZES on drift). One position at
    # a time; four sealed configs (buy/sell × intraday/positional) are all
    # Settings, not code. Ships mode=PAPER. No GTT layer exists (sl/tp are 0
    # by design), so the kill path is a plain flatten via the manager.
    # Own _boot_guard: a VET_V1 launch failure must never abort the launches
    # that follow it (v10.2.9 NameError incident).
    with _boot_guard("launch VET_V1"):
        if STRATEGIES.get("VET_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("VET_V1"):
            _supervise(asyncio.create_task(vet_selection_loop(zerodha_manager)), "vet_selection_loop")
            write_audit_log("[SYSTEM] VET_V1 standalone selection loop launched")
    # ── VET_V1 END ──

    # ── BRK_V1 BEGIN ── 09:25 premium breakout scalp (sealed 2026-09-02,
    # strategy bible in docs/). Decisions ONLY at 1m closes via the sealed
    # backtest helpers (parity by construction); one trade per session, the
    # optional 10:25 second session is a SETTING (s2_enabled). Ships
    # mode=PAPER, lots=1. LIVE exits are ONE OCO GTT with cancel-verified
    # on every engine exit. Own _boot_guard: a BRK_V1 launch failure must
    # never abort the launches that follow it.
    with _boot_guard("launch BRK_V1"):
        if STRATEGIES.get("BRK_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("BRK_V1"):
            _supervise(asyncio.create_task(brk_v1_runtime(zerodha_manager)), "brk_v1_runtime")
            write_audit_log("[SYSTEM] BRK_V1 standalone runtime launched")
    # ── BRK_V1 END ──

    # ── EMC_V1_LIVE_20261011 BEGIN ── "Ember", ── EMBER_F_20270101 ── (TD-438) Edition F:
    # buys NIFTY's weekly options, Sensex's on the day its contract ends, on what the
    # options themselves say. Decisions by engine/emc/ember_core.py, the backtest's rules;
    # REST only — NO new KiteTicker. PAPER by default; LIVE = Sphinx's order code, with the
    # stop at Zerodha. Own _boot_guard + lazy import: an EMC failure never aborts others.
    with _boot_guard("launch EMC_V1"):
        if STRATEGIES.get("EMC_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("EMC_V1"):
            from app.engine.emc.emc_runtime import emc_v1_runtime
            _supervise(asyncio.create_task(emc_v1_runtime(zerodha_manager)), "emc_v1_runtime")
            write_audit_log("[SYSTEM] EMC_V1 standalone runtime launched")
    # ── EMC_V1_LIVE_20261011 END ──
    # ── BB3_PAPER_20261226 ── BEGIN — BB_V3 "Beacon" (TD-370): BankNifty monthly options on BankNifty index signals. Own
    # _boot_guard + lazy import: a Beacon failure never aborts the others.
    with _boot_guard("launch BB_V3"):
        if STRATEGIES.get("BB_V3", {}).get("enabled", False) and \
                license_state.license_allows_strategy("BB_V3"):
            from app.engine.bb_v3.beacon_runtime import bb_v3_runtime
            _supervise(asyncio.create_task(bb_v3_runtime(zerodha_manager)), "bb_v3_runtime")
            write_audit_log("[SYSTEM] BB_V3 standalone runtime launched")
    # ── BB3_PAPER_20261226 ── END
    # ── SNX_V1_20261228 ── BEGIN — SNX_V1 "Sphinx" (TD-390): Sensex weekly options, bought. Own _boot_guard + lazy import: a Sphinx
    # failure never aborts the others.
    with _boot_guard("launch SNX_V1"):
        if STRATEGIES.get("SNX_V1", {}).get("enabled", False) and \
                license_state.license_allows_strategy("SNX_V1"):
            from app.engine.snx_v1.sphinx_runtime import snx_v1_runtime
            _supervise(asyncio.create_task(snx_v1_runtime(zerodha_manager)), "snx_v1_runtime")
            write_audit_log("[SYSTEM] SNX_V1 standalone runtime launched")
    # ── SNX_V1_20261228 ── END
    # ── STRAT_PRUNE_20261216 ── LVB_V1 "Tripwire" and TVX_V1 "TV Alerts" removed (Dec 2026).

    # --------------------------------------------------
    # BROKER RECONCILIATION
    # --------------------------------------------------
    app.state.startup_phase = "reconciliation"
    with _boot_guard("broker_reconciliation_thread"):
        threading.Thread(
            target=BrokerReconciliationJob(
                get_executor_for_broker("ZERODHA")
            ).run_forever,
            daemon=True,
        ).start()
        lap("broker_reconciliation_thread")

    # 🔔 TELEGRAM SCHEDULER START
    try:
        telegram_scheduler.start()
        write_audit_log("[TELEGRAM] Scheduler started")
    except Exception as e:
        write_audit_log(f"[TELEGRAM] Scheduler failed to start: {e}")

    # 🛡️ RELAY MONITOR START
    try:
        start_relay_monitor()
        write_audit_log("[RELAY_MONITOR] Started")
    except Exception as e:
        write_audit_log(f"[RELAY_MONITOR] Failed to start: {e}")

    # ── DISK_GUARD BEGIN ── free-space watchdog (own daemon thread)
    try:
        start_disk_guard()
    except Exception as e:
        write_audit_log(f"[DISK_GUARD] Failed to start: {e}")
    # ── DISK_GUARD END ──
    # ── STILL_WORKING_20261224 ── last: every strategy has been launched by now
    try:
        start_still_working()
    except Exception as e:
        write_audit_log(f"[STILL_WORKING] Failed to start: {e}")

    # --------------------------------------------------
    # COMPLETION
    # --------------------------------------------------
    # startup_complete flips True even with failures — the process IS up and
    # serving, and callers need to distinguish "still booting" from "booted,
    # degraded". startup_degraded carries the latter.
    _failures = list(getattr(app.state, "startup_failures", []))
    app.state.startup_complete = True
    app.state.startup_degraded = bool(_failures)
    if _failures:
        app.state.startup_phase = f"complete_with_failures ({len(_failures)})"
        write_audit_log(
            f"[SYSTEM][ERROR] Background startup completed WITH "
            f"{len(_failures)} FAILURE(S): "
            f"{', '.join(f['phase'] for f in _failures)}"
        )
    else:
        app.state.startup_phase = "complete"
        write_audit_log("[SYSTEM] Background startup complete")

# ── BOOT_ISOLATION_20260817 END ──────────────────────────────────────────


# --------------------------------------------------
# STARTUP  (fast path — only what must finish before serving)
# --------------------------------------------------

@app.on_event("startup")
async def on_startup():

    write_audit_log("[SYSTEM] Backend startup initiated")

    # Fast, essential setup that later code depends on. Kept synchronous.
    ensure_app_dirs()
    export_env()
    from app.utils.version import write_version_file
    write_version_file()
    write_audit_log("[SYSTEM] App directories ensured")

    # ── BOOT_BANNER BEGIN ── one unmissable line answering "when did THIS
    # process actually start" (2026-08-13 incident: a hibernate-surviving
    # backend was mistaken for a fresh morning start; the diagnosis took
    # ps/grep archaeology that a boot banner reduces to a one-grep question).
    try:
        from datetime import datetime as _dt
        from app.utils.version import get_version as _gv
        _v = str((_gv() or {}).get("version", "unknown"))
        write_audit_log(f"[BOOT_BANNER] scalp-backend STARTED — version={_v} "
                        f"pid={os.getpid()} started_at="
                        f"{_dt.now().isoformat(timespec='seconds')} "
                        f"(any lines above this are from a PREVIOUS process)")
    except Exception as _e:
        write_audit_log(f"[BOOT_BANNER] banner failed ({_e!r}) — non-fatal")
    # ── BOOT_BANNER END ──

    # PHASE 2: real license check (local token verify; one short network
    # refresh ONLY if a stored token is stale). Never raises, never blocks
    # beyond a 6s cap in the stale-token case.
    license_client.initialize_license()

    conn = init_db()
    run_migrations(conn)
    write_audit_log("[DB] Migrations completed")

    # ── IC_SPLIT (2026-08-04) ── one-time IC_V1→IC_V2 FILE migration
    # (config json + latch/carry/session renames). Must run AFTER the DB
    # migration (023 retags rows) and BEFORE any strategy runtime launches
    # — an IC engine booting on unmigrated files would resurrect the
    # pre-split identity. Idempotent (marker file); never raises.
    from app.config.ic_split_migration import run_ic_split_migration
    run_ic_split_migration()

    # Everything heavy now runs in the background so the HTTP port binds
    # immediately and the UI's BackendBootGuard unblocks in a few seconds.
    _supervise(asyncio.create_task(_run_heavy_startup()),
               "_run_heavy_startup", perpetual=False)
    write_audit_log("[SYSTEM] Heavy startup dispatched to background task")

    # PHASE 2: license heartbeat loop (6h cadence, 30m retry on failure).
    _supervise(asyncio.create_task(license_client.heartbeat_loop()),
               "license heartbeat")   # perpetual  # ACC2_TASKGUARD
    # ── LIVENESS 2026-09-01 ── dead-man's switch: 60s pings to the license
    # server, which alerts the user's Telegram from OFF-BOX if the pings
    # stop during market hours (the 2026-09-01 Wi-Fi outage: every on-box
    # watchdog saw it, none could tell anyone). Inert without a license
    # key; cannot raise; Telegram optional.
    _supervise(asyncio.create_task(liveness_ping_loop()),
               "liveness ping")   # perpetual
    # ── FLEET_MONITOR_20261127 ── (TD-110) LIVE trades + criticals → Fleet Monitor
    # on the droplet (outbox + 60 s snapshot). Inert without a license key; cannot raise.
    try:
        from app.monitor.shipper import monitor_ship_loop
        _supervise(asyncio.create_task(monitor_ship_loop()), "fleet monitor")   # perpetual
    except Exception as _me:
        write_audit_log(f"[MONITOR] not started: {_me!r}")
    write_audit_log("[LICENSE] Heartbeat loop launched")

    # Advisory app-version check (non-blocking, fail-open). Never gates
    # trading; only sets a flag the UI reads for a soft update banner.
    from app.license import version_check
    # ── MIN_VERSION_RECHECK_20261208 ── (DEF-143) at start-up and every 15 minutes, so a raised
    # Min App Ver reaches an app that is already running (it ran once before).
    _supervise(asyncio.create_task(version_check.recheck_loop()),
               "version check")   # perpetual; ACC2_TASKGUARD
    write_audit_log("[VERSION] Advisory update check dispatched")
# --------------------------------------------------
# ENTRYPOINT
# --------------------------------------------------

if __name__ == "__main__":
    import uvicorn

    write_audit_log(
        f"[SYSTEM] Starting backend (env={SCALP_ENV}, port={SCALP_PORT})"
    )

    uvicorn.run(
        "api_server:app",
        host="0.0.0.0",
        port=SCALP_PORT,
        log_level="info",
        access_log=False,
    )