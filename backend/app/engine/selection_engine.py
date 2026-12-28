import asyncio
import time
from datetime import date

from app.selector.option_selector import OptionSelector
from app.fetcher.zerodha_instruments import (
    load_nifty_weekly_options,
    load_nifty_weekly_universe,
)
from app.config.strategy_loader import load_strategy_config
from app.utils.selection_persistence import save_selection
from app.event_bus.audit_logger import write_audit_log
from app.marketdata.zerodha_tick_engine import ZerodhaTickEngine
from app.brokers.zerodha_manager import ZerodhaManager
from app.trading.trade_state_manager import TradeStateManager
from app.strategy.strategy_registry import STRATEGIES
from app.strategy import off_gate   # ── OFF_REST_20261228 ──

# 🔒 LICENSE
from app.license import license_state
from app.license.license_state import LicenseStatus


# =========================
# Constants
# =========================

INDEX_SYMBOL = "NIFTY"
TRADE_MODE = "BOTH"
ATM_RANGE = 800
STRIKE_STEP = 50
RECHECK_INTERVAL = 120  # seconds


# =========================
# Cadence alignment
# =========================

def _seconds_to_next_boundary(interval: int, phase_offset: int = 0) -> float:
    """
    Snap the steady-state cycle to a fixed wall-clock grid so SCALP_V1 and
    SCALP_V3 take their LTP snapshots at the same instants (both call this with
    the same interval + phase_offset). Independent of when each task started or
    how long the loop body took.

      interval=120, phase_offset=30  -> wakes at :30 past every even minute
      (09:30:30, 09:32:30, ...).
    """
    now = time.time()
    base = (int(now) // interval + 1) * interval + phase_offset
    if base - now < 1.0:        # offset landed us essentially "now" -> next grid slot
        base += interval
    return base - now


# =========================
# Internal state
# =========================

_WS_ENGINES = {}  # strategy_id -> ZerodhaTickEngine


# =========================
# API compatibility
# =========================

def recompute_selection():
    return {"status": "selection engine runs automatically"}


# =========================
# Timeframe helpers
# =========================

def _get_timeframe_sec(strategy_id: str) -> int:
    """
    Returns candle width in seconds for the given strategy.

    Source priority:
      1. strategy_registry STRATEGIES["timeframe_sec"]  — explicit override
      2. strategy_registry STRATEGIES["timeframe"]      — parse "5m", "1m", "3m"
      3. Hardcoded fallback: 60 (1 minute)

    BB_V1 never enters this function — it uses BBOptionsTickEngine directly.
    """
    reg = STRATEGIES.get(strategy_id, {})

    # Explicit seconds field wins
    if "timeframe_sec" in reg:
        return int(reg["timeframe_sec"])

    # Parse timeframe string
    tf = reg.get("timeframe", "1m")
    try:
        if tf.endswith("m"):
            return int(tf[:-1]) * 60
        if tf.endswith("s"):
            return int(tf[:-1])
    except (ValueError, IndexError):
        pass

    write_audit_log(
        f"[V1-SELECT] Could not parse timeframe '{tf}' for {strategy_id} "
        f"— defaulting to 60s"
    )
    return 60


# =========================
# Main async loop
# =========================

async def selection_loop(strategy_id: str, broker_manager: ZerodhaManager):

    # 🔑 CRITICAL: yield immediately (Windows asyncio requirement)
    await asyncio.sleep(0)

    if not license_state.is_usable():
        write_audit_log(
            f"[V1-SELECT] License not usable ({license_state.LICENSE_STATUS}) — engine & WS not started"
        )
        return

    await off_gate.wait_until_in_use(strategy_id)   # ── OFF_REST_20261228 ── OFF with nothing open: no work, no connection

    # Resolve candle width for this strategy once at startup.
    # BB_V1 never reaches here so this is always SCALP_V1's value.
    timeframe_sec = _get_timeframe_sec(strategy_id)
    timeframe_str = STRATEGIES.get(strategy_id, {}).get("timeframe", "1m")

    write_audit_log(
        f"[V1-SELECT] Selection engine started "
        f"({strategy_id}) timeframe={timeframe_str} ({timeframe_sec}s)"
    )

    while True:
        try:
            write_audit_log(f"[V1-SELECT] loop tick ({strategy_id})")

            # --------------------------------------------------
            # Broker refresh
            # --------------------------------------------------
            if not broker_manager.is_ready():
                write_audit_log(f"[V1-SELECT] Broker not ready ({strategy_id})")
                await asyncio.sleep(RECHECK_INTERVAL)
                continue

            kite_trade = broker_manager.get_trade_kite()
            kite_data = broker_manager.get_data_kite()

            if not kite_trade or not kite_data:
                write_audit_log(f"[V1-SELECT] Trade/Data session not ready ({strategy_id})")
                await asyncio.sleep(RECHECK_INTERVAL)
                continue

            cfg = load_strategy_config(strategy_id)
            premium_cfg = cfg.get("option_premium", {})

            # --------------------------------------------------
            # 1️⃣ LOAD OPTIONS
            # --------------------------------------------------
            instruments = await off_gate.light(   # ── OFF_REST_20261228 ── beside the app, not in its thread
                load_nifty_weekly_options,
                api_key=kite_trade.api_key,
                access_token=kite_trade.access_token,
            )

            if not instruments:
                write_audit_log("[V1-SELECT][ERROR] No instruments loaded")
                await asyncio.sleep(RECHECK_INTERVAL)
                continue

            all_instruments = instruments[:]

            expiries = sorted({o["expiry"] for o in instruments})
            weekly_expiries = expiries[:2]

            instruments = [
                o for o in instruments
                if o["expiry"] in weekly_expiries
            ]

            # Also expose the resolved expiry for logging
            current_weekly_expiry = weekly_expiries[0] if weekly_expiries else None
            write_audit_log(
                f"[V1-SELECT] Current weekly expiry = {current_weekly_expiry}"
            )

            # --------------------------------------------------
            # 2️⃣ OPTION SELECTION
            # --------------------------------------------------
            selector = OptionSelector(
                instruments=instruments,
                price_min=premium_cfg.get("min", 0),
                price_max=premium_cfg.get("max", 1e9),
                trade_mode=TRADE_MODE,
                atm_range=ATM_RANGE,
                strike_step=STRIKE_STEP,
                index_symbol=INDEX_SYMBOL,
                kite=kite_trade,
            )

            raw = await off_gate.light(selector.select)

            if not raw:
                write_audit_log("[V1-SELECT] selector returned empty")
                await asyncio.sleep(RECHECK_INTERVAL)
                continue

            ce = raw.get("CE", [])
            pe = raw.get("PE", [])

            # --------------------------------------------------
            # 🔒 LOCKED SLOTS
            # --------------------------------------------------
            locked_ce = []
            locked_pe = []

            strategy_slots = TradeStateManager._REGISTRY.get(strategy_id, {})

            for mgr in strategy_slots.values():
                if not mgr.in_trade or not mgr.active_trade:
                    continue

                sym = mgr.active_trade.symbol
                if sym.endswith("CE"):
                    locked_ce.append(sym)
                elif sym.endswith("PE"):
                    locked_pe.append(sym)

            # --------------------------------------------------
            # 3️⃣ START WS (PER STRATEGY)
            # --------------------------------------------------
            if strategy_id not in _WS_ENGINES:

                universe = await off_gate.light(
                    load_nifty_weekly_universe,
                    api_key=kite_trade.api_key,
                    access_token=kite_trade.access_token,
                    atm_range=ATM_RANGE,
                    strike_step=STRIKE_STEP,
                )

                if not universe:
                    write_audit_log("[UNIVERSE][FATAL] Weekly universe empty")
                    await asyncio.sleep(RECHECK_INTERVAL)
                    continue

                tokens = [o["instrument_token"] for o in universe]

                # 🔥 Always include current month NIFTY FUT for BB strategy
                try:
                    from app.engine.bb_options.futures_resolver import resolve_current_month_banknifty_fut

                    resolved = resolve_current_month_banknifty_fut()
                    if resolved:
                        fut_token, _ = resolved
                        if fut_token not in tokens:
                            tokens.append(fut_token)
                            write_audit_log(f"[WS] Injected BB FUT token={fut_token}")

                except Exception as e:
                    write_audit_log(f"[WS][BB_FUT_INJECT_ERROR] {e}")

                engine = await off_gate.build(   # ── OFF_REST_20261228 ──
                    ZerodhaTickEngine,
                    strategy_id=strategy_id,
                    kite_data=kite_data,
                    instrument_tokens=tokens,
                    timeframe_sec=timeframe_sec,   # ← was hardcoded 60, now from registry
                )

                engine.start()
                _WS_ENGINES[strategy_id] = engine

                write_audit_log(
                    f"[WS] Tick engine started ({strategy_id}) "
                    f"timeframe={timeframe_str} ({timeframe_sec}s) "
                    f"tokens={len(tokens)}"
                )

            # --------------------------------------------------
            # 4️⃣ FINAL SELECTION
            # --------------------------------------------------
            final = []

            for sym in locked_ce + locked_pe:
                match = next(
                    (o for o in all_instruments if o["tradingsymbol"] == sym),
                    None,
                )
                if match:
                    final.append(match)

            free_ce = [o for o in ce if o["tradingsymbol"] not in locked_ce]
            free_pe = [o for o in pe if o["tradingsymbol"] not in locked_pe]

            final.extend(free_ce[: max(0, 2 - len(locked_ce))])
            final.extend(free_pe[: max(0, 2 - len(locked_pe))])

            # --------------------------------------------------
            # 🔒 SAFETY CHECK
            # --------------------------------------------------
            for mgr in strategy_slots.values():
                if mgr.in_trade and mgr.active_trade:
                    sym = mgr.active_trade.symbol
                    if not any(o["tradingsymbol"] == sym for o in final):
                        raise RuntimeError(
                            f"LOCK VIOLATION: active trade {sym} missing"
                        )

            # --------------------------------------------------
            # 5️⃣ SAVE
            # --------------------------------------------------
            if final:
                save_selection(strategy_id, final)
                write_audit_log(
                    f"[V1-SELECT] Updated selection ({strategy_id}): "
                    + ", ".join(o["tradingsymbol"] for o in final)
                )

        except Exception as e:
            write_audit_log(f"[V1-SELECT] ERROR ({strategy_id}) {repr(e)}")

        # Steady-state cadence: snap to the shared wall-clock grid so V1 and V3
        # take their LTP snapshots together. (Retry sleeps above stay fixed.)
        await asyncio.sleep(_seconds_to_next_boundary(RECHECK_INTERVAL, phase_offset=30))