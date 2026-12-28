# backend/app/engine/snx_v1/sphinx_runtime.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": the async entrypoint (Beacon's and Ember's pattern). Never raises out; the
# KILL adapter is registered at boot; the order connection for LIVE is built at boot and tried again every minute until it
# is there (PAPER does not need it).
from __future__ import annotations

import asyncio
from typing import Optional

from app.event_bus.audit_logger import write_audit_log
from app.engine.snx_v1.sphinx_manager import SphinxManager, STRATEGY_ID
from app.engine.snx_v1.sphinx_engine import SphinxEngine

_MANAGER: Optional[SphinxManager] = None
_ENGINE: Optional[SphinxEngine] = None


def get_snx_manager() -> Optional[SphinxManager]:
    return _MANAGER


def get_snx_engine() -> Optional[SphinxEngine]:
    return _ENGINE


def _executor():
    from app.execution.executor_factory import get_executor_for_strategy
    return get_executor_for_strategy(STRATEGY_ID)


async def snx_v1_runtime(broker_manager, *args, **kwargs):
    global _MANAGER, _ENGINE
    try:
        await asyncio.sleep(0)
        if _MANAGER is not None:
            write_audit_log("[SNX][RUNTIME] already initialized — ignoring")
            return
        executor = None
        try:
            executor = _executor()
            write_audit_log("[SNX][RUNTIME] executor pre-built")
        except Exception as e:
            write_audit_log(f"[SNX][RUNTIME] executor build failed ({e!r}) — PAPER unaffected; LIVE will say so at the entry")
        _MANAGER = SphinxManager(executor=executor)
        _ENGINE = SphinxEngine(_MANAGER, broker_manager)
        _ENGINE.start()
        try:
            from app.execution import kill_switch
            kill_switch.register_adapter(STRATEGY_ID, lambda: _MANAGER.kill_adapter())
            write_audit_log("[SNX][RUNTIME] kill adapter registered")
        except Exception as e:
            write_audit_log(f"[SNX][RUNTIME] kill adapter failed: {e!r}")
        write_audit_log(f"[SNX][RUNTIME] SNX_V1 runtime up (engine on, mode {_MANAGER.mode()})")
        while True:
            await asyncio.sleep(60)
            if _MANAGER.executor is None:
                try:
                    _MANAGER.attach_executor(_executor())
                    write_audit_log("[SNX][RUNTIME] executor attached")
                except Exception:
                    pass
    except Exception as e:
        write_audit_log(f"[SNX][RUNTIME][FATAL] {e!r}")
        try:
            from app.api.telegram_api import notify_system_alert
            notify_system_alert({"message": f"SNX_V1 runtime died: {e!r}", "severity": "error"})
        except Exception:
            pass
