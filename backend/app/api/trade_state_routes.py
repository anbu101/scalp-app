from fastapi import APIRouter
from app.trading.trade_state_manager import TradeStateManager
from app.event_bus.audit_logger import write_audit_log
from app.api.standard_view import for_licence   # ── UI_SAY_IT_20261225 ── (TD-356) rules stay out for a standard licence

router = APIRouter(tags=["trade-state"])


@router.get("/trade/state")
@for_licence
def get_trade_state():
    """
    Authoritative trade + slot state for UI.

    Slot states expected by UI:
    - ARMED
    - BUY_PLACED
    - BUY_FILLED
    - PROTECTED
    - IN_TRADE
    - EXITING
    - CLOSED

    MULTI-STRATEGY SAFE.
    Always returns payload per slot.
    NEVER throws.
    """

    result = {}

    try:
        registry = TradeStateManager._REGISTRY
    except Exception as e:
        write_audit_log(
            f"[TRADE_STATE][ERROR] Failed to access registry: {e}"
        )
        return result

    for strategy_id, strategy_slots in registry.items():

        for slot_name, manager in strategy_slots.items():

            key = f"{strategy_id}:{slot_name}"

            # -------------------------
            # DEFAULT: NO ACTIVE TRADE
            # -------------------------
            payload = {
                "state": "ARMED",
                "symbol": None,
                "buy_price": None,
                "sl_price": None,
                "tp_price": None,
                "qty": None,
                "tp_hit": False,
            }

            try:
                trade = manager.active_trade

                if trade:
                    payload.update({
                        "state": getattr(trade, "state", "UNKNOWN"),
                        "symbol": getattr(trade, "symbol", None),
                        "buy_price": getattr(trade, "buy_price", None),
                        "sl_price": getattr(trade, "sl_price", None),
                        "tp_price": getattr(trade, "tp_price", None),
                        "qty": getattr(trade, "qty", None),
                        "tp_hit": getattr(trade, "tp_triggered", False),
                    })

            except Exception as e:
                write_audit_log(
                    f"[TRADE_STATE][WARN] Slot read failed "
                    f"SLOT={key} ERR={e}"
                )

            result[key] = payload

    return result
