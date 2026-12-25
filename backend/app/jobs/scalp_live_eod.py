# app/jobs/scalp_live_eod.py
"""
SCALP V1 EOD Square-Off Job
============================
Scheduled at 15:25 IST by api_server.py (alongside bb_live_eod_job).

Handles BOTH paper and live SCALP_V1 trades.

LIVE SHORT trades  → place_buy_exit()   (buy back the sold option)
LIVE LONG  trades  → place_market_sell() (sell the bought option)
PAPER trades       → close_paper_trade() with EOD_SQUARE_OFF
                     (direction read from DB — fix B ensures correctness)

Safe to run multiple times:
  - close_trade() has WHERE exit_time IS NULL guard
  - close_paper_trade() has WHERE state='OPEN' guard

IN-APP ALERTS:
  - Fires ONE "EOD square-off complete" bell alert with the count of slots
    closed.
  - Resets the per-strategy max-loss / max-profit alert keys so they can fire
    again next session (reset_strategy_risk_alerts is idempotent — safe even
    though other EOD jobs also call it).
"""

import time

from app.event_bus.audit_logger import write_audit_log
from app.event_bus.inapp_events import record_alert
from app.execution import broker_truth
from app.risk.strategy_max_loss_guard import reset_strategy_risk_alerts
from app.trading.trade_state_manager import TradeStateManager
from app.db.trades_repo import close_trade
from app.marketdata.ltp_store import LTPStore


STRATEGY_ID = "SCALP_V1"
EXIT_REASON = "EOD_SQUARE_OFF"


def scalp_live_eod_job():
    # ── EOD_1515_FIX_20260821 ── TRADING_DAY_GATE pattern: this job was
    # the ONLY EOD job without the holiday/weekend guard (it predated
    # TRADING_DAY_GATE_20260816 and was unregistered when that fix landed).
    from app.utils.market_hours import is_trading_day
    if not is_trading_day():
        write_audit_log("[EOD][SCALP] non-trading day — no-op")
        return
    write_audit_log("[EOD][SCALP] Square-off triggered")

    # ── PAPER trades ─────────────────────────────────────────────
    paper_closed = _squareoff_paper_trades()

    # ── LIVE trades (via TradeStateManager) ──────────────────────
    live_closed = _squareoff_live_trades()

    # ── Daily reset of risk-alert keys (idempotent) ──────────────
    reset_strategy_risk_alerts()

    total_closed = paper_closed + live_closed
    write_audit_log("[EOD][SCALP] Square-off complete")

    # ── In-app bell alert ────────────────────────────────────────
    # ── EOD_1515_FIX_20260821 ── CAS_NOTIF discipline (mirrors the BB
    # jobs): no bell when there was nothing to close — a daily 15:15 bell
    # with "0 closed" reads as a late close and trains alert-blindness.
    if total_closed > 0:
        record_alert(
            "EOD_SQUAREOFF",
            f"SCALP_V1: end-of-day square-off complete — {total_closed} position(s) closed.",
            severity="info",
            strategy_id=STRATEGY_ID,
        )


# ==============================================================
# PAPER
# ==============================================================

def _squareoff_paper_trades() -> int:
    """
    Force-close all OPEN paper trades for SCALP_V1 at EOD.
    direction is read from DB — close_paper_trade(trade_direction=None)
    ensures DB value is used (Fix B).

    Returns the number of trades closed.
    """
    from app.db.sqlite import get_conn
    from app.db.paper_trades_repo import close_paper_trade

    conn = get_conn()

    rows = conn.execute(
        """
        SELECT paper_trade_id, symbol, entry_price, trade_direction
        FROM paper_trades
        WHERE strategy_name = ?
          AND state = 'OPEN'
        """,
        (STRATEGY_ID,),
    ).fetchall()

    if not rows:
        write_audit_log("[EOD][SCALP][PAPER] No open paper trades")
        return 0

    write_audit_log(f"[EOD][SCALP][PAPER] Squaring off {len(rows)} trades")

    closed = 0
    for row in rows:
        trade_id  = row["paper_trade_id"]
        symbol    = row["symbol"]
        entry     = row["entry_price"]

        # Best-effort exit price from LTPStore
        ltp = LTPStore.get(symbol)
        exit_price = float(ltp) if ltp and ltp > 0 else float(entry)

        if not ltp or ltp <= 0:
            write_audit_log(
                f"[EOD][SCALP][PAPER][WARN] LTP unavailable for {symbol} "
                f"— using entry_price={entry} as fallback (P&L = 0)"
            )

        try:
            # trade_direction=None → DB value used (Fix B)
            close_paper_trade(
                paper_trade_id=trade_id,
                exit_price=exit_price,
                exit_reason=EXIT_REASON,
            )
            closed += 1
            write_audit_log(
                f"[EOD][SCALP][PAPER] Closed {trade_id} {symbol} @ {exit_price}"
            )
        except Exception as e:
            write_audit_log(
                f"[EOD][SCALP][PAPER][ERROR] trade_id={trade_id} ERR={repr(e)}"
            )

    return closed


# ==============================================================
# LIVE
# ==============================================================

def _squareoff_live_trades() -> int:
    """
    Close all LIVE open SCALP_V1 slots at EOD.

    SHORT trade → place_buy_exit()    (buy back to close the sold position)
    LONG  trade → place_market_sell() (sell to close the bought position)

    Returns the number of slots closed.
    """
    from app.execution.executor_factory import get_executor_for_strategy

    # ── PAUSE_EXITS_20261224 ── (DEF-243) the Trading switch no longer skips this:
    # it stops new trades only, and this is also what KILL runs for SCALP_V1.
    strategy_slots = TradeStateManager._REGISTRY.get(STRATEGY_ID, {})

    if not strategy_slots:
        write_audit_log("[EOD][SCALP][LIVE] No slots registered — nothing to do")
        return 0

    # ── ACC2_W3 ── EOD flatten uses the account the entries used.
    executor = get_executor_for_strategy(STRATEGY_ID)

    closed = 0
    for slot_name, mgr in strategy_slots.items():

        trade = mgr.active_trade
        if not trade:
            continue

        symbol    = trade.symbol
        qty       = trade.qty
        trade_id  = trade.trade_id
        direction = getattr(trade, "trade_direction", "LONG")

        write_audit_log(
            f"[EOD][SCALP][LIVE] Closing slot={slot_name} "
            f"symbol={symbol} direction={direction} qty={qty}"
        )

        exit_order_id = None
        exit_price    = None
        confirmed     = False                        # the trade is closed at the broker

        # ── PAUSE_EXITS_20261224 ── (DEF-243) closed already? Its GTT may have fired, or
        # a person closed it, since the last 10-second broker check: an order now would
        # open the opposite position. Left out only on proof: the broker shows the
        # contract flat, no other strategy is on it, and a completed exit on it that
        # this app did not place. Anything less, or an unreadable broker → the exit goes.
        try:
            if broker_truth.own_net_qty(executor, symbol, STRATEGY_ID, log=write_audit_log) == 0:
                got, exit_price = broker_truth.foreign_exit_fill(
                    executor, symbol, direction == "SHORT", want_qty=qty,
                    not_before_ts=getattr(trade, "entry_time", None))
                confirmed = got > 0
        except Exception as e:
            write_audit_log(f"[EOD][SCALP][LIVE][FLAT_CHECK_ERR] {symbol} ERR={repr(e)}")

        try:
            if confirmed:
                write_audit_log(
                    f"[EOD][SCALP][LIVE] {symbol} was already closed at the broker "
                    f"@ {exit_price} — no order sent"
                )
            elif direction == "SHORT":
                # Sold entry → Buy back to close
                exit_order_id = executor.place_buy_exit(
                    symbol=symbol,
                    qty=qty,
                    reason=EXIT_REASON,
                )
            else:
                # Bought entry → Sell to close (original LONG behavior)
                exit_order_id = executor.place_market_sell(
                    symbol=symbol,
                    qty=qty,
                )

            if exit_order_id:
                write_audit_log(
                    f"[EOD][SCALP][LIVE] Exit order placed "
                    f"order_id={exit_order_id} slot={slot_name}"
                )

        except Exception as e:
            write_audit_log(
                f"[EOD][SCALP][LIVE][ERROR] Exit FAILED "
                f"slot={slot_name} symbol={symbol} ERR={repr(e)}"
            )
            # Do NOT skip DB close — position may have been hit by GTT already.
            # Mark as BROKER_EXIT so reconciliation handles it.
            exit_order_id = None

        # Fill price. ── PAUSE_EXITS_20261224 ── read until the order is COMPLETE, up to
        # 7.5 s as in TradeStateManager._force_exit (was one read after 1.5 s): the GTT
        # below may go only once the exit is filled.
        for _ in range(15 if exit_order_id else 0):
            time.sleep(0.5)
            try:
                fill = executor.get_order_fill(exit_order_id) or {}
                status = str(fill.get("status") or "").upper()
                exit_price = float(fill.get("avg_price") or 0) or exit_price
            except Exception:
                continue
            confirmed = status == "COMPLETE"
            if status in ("REJECTED", "CANCELLED", "LAPSED") or (confirmed and exit_price):
                break

        # ── PAUSE_EXITS_20261224 ── (DEF-243) the trade's stop-and-target GTT goes as soon
        # as the trade is closed: the slot is cleared below, so a GTT left armed has no
        # owner and can open a position later. Not before: if the exit does not go through,
        # that GTT is the only stop the position has. Anything left at the broker → alert.
        gtt_id = getattr(trade, "gtt_id", None)
        left = ""
        if not confirmed:                       # ── ACCOUNT_GUARD_20261224 ── (the stop may have been cancelled already)
            left = (f"Scala: the exit of {symbol} is not confirmed, so the position may still be open. "
                    f"Check the broker now, and close it there if it is open. "
                    + (f"Its stop is GTT {gtt_id}: once the position is closed, delete that too if it is still there."
                       if gtt_id else "It has no stop GTT."))
        elif gtt_id:
            gone = fired = False
            try:
                gone = executor.cancel_gtt_verified(gtt_id)
                fired = bool(exit_order_id) and executor.gtt_last_state(gtt_id) == "triggered"
            except Exception as e:
                write_audit_log(f"[EOD][SCALP][LIVE][GTT_CANCEL_WARN] gtt={gtt_id} ERR={repr(e)}")
            if not gone:
                left = (f"Scala: {symbol} is closed, but its GTT {gtt_id} could not be cancelled and may still "
                        f"be armed. Delete this GTT at the broker yourself, or it can place an order later.")
            elif fired:
                left = (f"Scala: {symbol} is closed, but its GTT {gtt_id} fired as well. Check the broker now for "
                        f"an extra position or a waiting order on it.")
        if left:
            write_audit_log(f"[EOD][SCALP][LIVE][LEFT_AT_BROKER] {left}")
            try:
                from app.api.telegram_api import notify_critical
                notify_critical({"message": left, "severity": "error"})
            except Exception as e:
                write_audit_log(f"[EOD][SCALP][LIVE][ALERT_ERR] {repr(e)}")

        if not exit_price or exit_price <= 0:
            exit_price = LTPStore.get(symbol)

        # Close in DB
        try:
            close_trade(
                trade_id=trade_id,
                exit_price=exit_price,
                exit_order_id=exit_order_id,
                exit_reason=EXIT_REASON,
            )
        except Exception as e:
            write_audit_log(
                f"[EOD][SCALP][LIVE][DB_ERROR] "
                f"trade_id={trade_id} ERR={repr(e)}"
            )

        # Clear in-memory state
        mgr.active_trade     = None
        mgr.in_trade         = False
        mgr.selection_locked = False
        mgr._save_state()

        closed += 1

        write_audit_log(
            f"[EOD][SCALP][LIVE] Slot cleared slot={slot_name} "
            f"trade_id={trade_id}"
        )

        # Telegram notification
        try:
            from app.api.telegram_api import notify_manual_exit
            notify_manual_exit({
                "strategy_id": STRATEGY_ID,
                "mode":        "live",
                "symbol":      symbol,
                "entry_price": trade.buy_price,
                "exit_price":  exit_price,
                "exit_reason": EXIT_REASON,
                "pnl":         None,  # DB net_pnl will reflect correct value
            })
        except Exception as e:
            write_audit_log(f"[EOD][SCALP][LIVE][TELEGRAM_ERROR] {e}")

    return closed