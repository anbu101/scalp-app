from fastapi import APIRouter
from datetime import datetime

from app.brokers.zerodha_auth import is_trading_enabled
from app.utils.market_hours import is_trading_day   # ── UI_SAY_IT_20261225 ──
from app.utils.version import get_version

router = APIRouter(tags=["status"])


@router.get("/status")
def get_status():
    return {
        # 🔑 Canonical runtime status
        "backend": "UP",                  # backend process reachable
        "engine": "RUNNING",               # engine state
        "market": "OPEN",                  # placeholder (refine later)
        "trading_day": is_trading_day(),   # ── UI_SAY_IT_20261225 ── (TD-356) the pages know weekends only: on an NSE holiday they said "Market open"
        "mode": "LIVE" if is_trading_enabled() else "PAPER",

        # Metadata
        "version": get_version(),
        "timestamp": datetime.utcnow().isoformat(),
    }
