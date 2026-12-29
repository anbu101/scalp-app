# backend/app/engine/bb_v3/beacon_runtime.py
#
# ── BB3_PAPER_20261226 ── (TD-370) BB_V3 "Beacon": the async entrypoint (Ember's pattern). Never raises out;
# the kill adapter is registered at boot. ── BB3_LIVE_20261229 ── (TD-409) The order connection for LIVE is built at boot and
# tried again every minute until it is there (PAPER does not need it), as Sphinx's.
from __future__ import annotations

import asyncio
from typing import Optional

from app.event_bus.audit_logger import write_audit_log
from app.engine.bb_v3.beacon_manager import BeaconManager, STRATEGY_ID
from app.engine.bb_v3.beacon_engine import BeaconEngine

_MANAGER: Optional[BeaconManager] = None
_ENGINE: Optional[BeaconEngine] = None


def get_bb3_manager() -> Optional[BeaconManager]:
    return _MANAGER


def get_bb3_engine() -> Optional[BeaconEngine]:
    return _ENGINE


def _executor():
    from app.execution.executor_factory import get_executor_for_strategy
    return get_executor_for_strategy(STRATEGY_ID)


async def bb_v3_runtime(broker_manager, *args, **kwargs):
    global _MANAGER, _ENGINE
    try:
        await asyncio.sleep(0)
        if _MANAGER is not None:
            write_audit_log("[BB3][RUNTIME] already initialized — ignoring")
            return
        executor = None
        try:
            executor = _executor()
            write_audit_log("[BB3][RUNTIME] executor pre-built")
        except Exception as e:
            write_audit_log(f"[BB3][RUNTIME] executor build failed ({e!r}) — PAPER unaffected; LIVE will say so at the entry")
        _MANAGER = BeaconManager(executor=executor)
        _ENGINE = BeaconEngine(_MANAGER, broker_manager)
        _ENGINE.start()
        try:
            from app.execution import kill_switch
            kill_switch.register_adapter(STRATEGY_ID, lambda: _MANAGER.kill_adapter())
            write_audit_log("[BB3][RUNTIME] kill adapter registered")
        except Exception as e:
            write_audit_log(f"[BB3][RUNTIME] kill adapter failed: {e!r}")
        write_audit_log(f"[BB3][RUNTIME] BB_V3 runtime up (engine on, mode {_MANAGER.mode()})")
        while True:
            await asyncio.sleep(60)
            if _MANAGER.executor is None:
                try:
                    _MANAGER.attach_executor(_executor())
                    write_audit_log("[BB3][RUNTIME] executor attached")
                except Exception:
                    pass
    except Exception as e:
        write_audit_log(f"[BB3][RUNTIME][FATAL] {e!r}")
        try:
            from app.api.telegram_api import notify_system_alert
            notify_system_alert({"message": f"BB_V3 runtime died: {e!r}", "severity": "error"})
        except Exception:
            pass
