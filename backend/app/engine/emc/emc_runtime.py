# backend/app/engine/emc/emc_runtime.py
#
# ── EMBER_F_20270101 ── (TD-438) EMC_V1 "Ember": the async entrypoint of the new edition, Sphinx's and Beacon's pattern (the names are those of the editions
# before). Never raises out; the KILL adapter is registered at boot; the order connection for LIVE is built at boot and tried again every minute until it is
# there (PAPER does not need it). An open trade, today's trades and today's index are taken up by the engine.
from __future__ import annotations

import asyncio
from typing import Optional

from app.event_bus.audit_logger import write_audit_log
from app.engine.emc.ember_manager import EmberManager, STRATEGY_ID
from app.engine.emc.ember_engine import EmberEngine

_MANAGER: Optional[EmberManager] = None
_ENGINE: Optional[EmberEngine] = None


def get_emc_manager() -> Optional[EmberManager]:
    return _MANAGER


def get_emc_engine() -> Optional[EmberEngine]:
    return _ENGINE


def _executor():
    from app.execution.executor_factory import get_executor_for_strategy
    return get_executor_for_strategy(STRATEGY_ID)


async def emc_v1_runtime(broker_manager, *args, **kwargs):
    global _MANAGER, _ENGINE
    try:
        await asyncio.sleep(0)
        if _MANAGER is not None:
            write_audit_log("[EMC][RUNTIME] already initialized — ignoring")
            return
        executor = None
        try:
            executor = _executor()
            write_audit_log("[EMC][RUNTIME] executor pre-built")
        except Exception as e:
            write_audit_log(f"[EMC][RUNTIME] executor build failed ({e!r}) — PAPER unaffected; LIVE will say so at the entry")
        _MANAGER = EmberManager(executor=executor)
        _ENGINE = EmberEngine(_MANAGER, broker_manager)
        _ENGINE.start()
        try:
            from app.execution import kill_switch
            kill_switch.register_adapter(STRATEGY_ID, lambda: _MANAGER.kill_adapter())
            write_audit_log("[EMC][RUNTIME] kill adapter registered")
        except Exception as e:
            write_audit_log(f"[EMC][RUNTIME] kill adapter failed: {e!r}")
        write_audit_log(f"[EMC][RUNTIME] EMC_V1 runtime up (Edition F, engine on, mode {_MANAGER.mode()})")
        while True:
            await asyncio.sleep(60)
            if _MANAGER.executor is None:
                try:
                    _MANAGER.attach_executor(_executor())
                    write_audit_log("[EMC][RUNTIME] executor attached")
                except Exception:
                    pass
    except Exception as e:
        write_audit_log(f"[EMC][RUNTIME][FATAL] {e!r}")
        try:
            from app.api.telegram_api import notify_system_alert
            notify_system_alert({"message": f"EMC_V1 runtime died: {e!r}", "severity": "error"})
        except Exception:
            pass
