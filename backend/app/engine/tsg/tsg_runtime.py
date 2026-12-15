# backend/app/engine/tsg/tsg_runtime.py
#
# TSG_V1 — Runtime Entrypoint (mirrors ic_runtime.py; LD10 Phase 1)
# ============================================================================
# Launched from api_server startup behind the STRATEGIES flag + license
# gate. Builds the TsgManager + TsgEngine singletons; registers the kill
# adapter (LD7). FAIL-CLOSED BOOTSTRAP (house doctrine): the engine starts
# even while the broker is not ready; the EXECUTOR is pre-built even for
# PAPER so a mid-session PAPER→LIVE flip never needs a restart; a light
# supervision loop re-attaches a late executor.
# ============================================================================

import asyncio
from typing import Optional

from app.event_bus.audit_logger import write_audit_log

from app.engine.tsg.tsg_manager import TsgManager, STRATEGY_ID
from app.engine.tsg.tsg_engine import TsgEngine
from app.execution.executor_factory import get_executor_for_strategy  # ACC2_W31_IMPORTFIX 20260818

_MANAGER: Optional[TsgManager] = None
_ENGINE: Optional[TsgEngine] = None


def get_tsg_manager() -> Optional[TsgManager]:
    return _MANAGER


def get_tsg_engine() -> Optional[TsgEngine]:
    return _ENGINE


async def tsg_v1_runtime(broker_manager, *args, **kwargs):
    """Async entrypoint. Never raises out — a runtime crash must not take
    the server down; it logs, alerts, and the strategy is simply absent."""
    global _MANAGER, _ENGINE
    try:
        await asyncio.sleep(0)
        if _MANAGER is not None:
            write_audit_log("[TSG][RUNTIME] already initialized — ignoring")
            return

        executor = None
        try:
            from app.execution.zerodha_executor import ZerodhaOrderExecutor
            executor = get_executor_for_strategy('TSG_V1')
            write_audit_log("[TSG][RUNTIME] executor pre-built")
        except Exception as e:
            write_audit_log(f"[TSG][RUNTIME] executor build failed ({e!r}) "
                            f"— PAPER unaffected; LIVE will alert at entry")

        _MANAGER = TsgManager(executor=executor)
        _ENGINE = TsgEngine(_MANAGER, broker_manager)
        _ENGINE.start()

        # LD7: register with the kill framework
        try:
            from app.execution import kill_switch
            kill_switch.register_adapter(STRATEGY_ID,
                                         lambda: _MANAGER.kill_all())
            write_audit_log("[TSG][RUNTIME] kill adapter registered")
        except Exception as e:
            write_audit_log(f"[TSG][RUNTIME] kill adapter failed: {e!r}")

        write_audit_log("[TSG][RUNTIME] TSG_V1 runtime up (engine=on)")

        while True:
            await asyncio.sleep(60)
            if _MANAGER.executor is None:
                try:
                    from app.execution.zerodha_executor import \
                        ZerodhaOrderExecutor
                    _MANAGER.attach_executor(
                        get_executor_for_strategy('TSG_V1'))
                    write_audit_log("[TSG][RUNTIME] executor re-attached")
                except Exception:
                    pass
    except Exception as e:
        write_audit_log(f"[TSG][RUNTIME][FATAL] {e!r}")

# ── TSG_V2_20261216 BEGIN ── TSG_V2 ("Tigris 2"): its own manager + engine
# beside TSG_V1 (separate session file, config, kill adapter, ledger id).
_MANAGER2 = None
_ENGINE2: Optional[TsgEngine] = None


def get_tsg2_manager():
    return _MANAGER2


def get_tsg2_engine() -> Optional[TsgEngine]:
    return _ENGINE2


async def tsg_v2_runtime(broker_manager, *args, **kwargs):
    """Async entrypoint for TSG_V2. Never raises out (same doctrine as V1)."""
    global _MANAGER2, _ENGINE2
    try:
        await asyncio.sleep(0)
        if _MANAGER2 is not None:
            write_audit_log("[TSG2][RUNTIME] already initialized — ignoring")
            return
        from app.engine.tsg.tsg_v2_manager import TsgV2Manager
        executor = None
        try:
            executor = get_executor_for_strategy('TSG_V2')
            write_audit_log("[TSG2][RUNTIME] executor pre-built")
        except Exception as e:
            write_audit_log(f"[TSG2][RUNTIME] executor build failed ({e!r}) "
                            f"— PAPER unaffected; LIVE will alert at entry")
        _MANAGER2 = TsgV2Manager(executor=executor)
        _ENGINE2 = TsgEngine(_MANAGER2, broker_manager)
        _ENGINE2.start()
        try:
            from app.execution import kill_switch
            kill_switch.register_adapter("TSG_V2", lambda: _MANAGER2.kill_all())
            write_audit_log("[TSG2][RUNTIME] kill adapter registered")
        except Exception as e:
            write_audit_log(f"[TSG2][RUNTIME] kill adapter failed: {e!r}")
        write_audit_log("[TSG2][RUNTIME] TSG_V2 runtime up (engine=on)")
        while True:
            await asyncio.sleep(60)
            if _MANAGER2.executor is None:
                try:
                    _MANAGER2.attach_executor(get_executor_for_strategy('TSG_V2'))
                    write_audit_log("[TSG2][RUNTIME] executor re-attached")
                except Exception:
                    pass
    except Exception as e:
        write_audit_log(f"[TSG2][RUNTIME][FATAL] {e!r}")
# ── TSG_V2_20261216 END ──
