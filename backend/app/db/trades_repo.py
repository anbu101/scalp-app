# backend/app/db/trades_repo.py

import sqlite3
import time
from typing import Optional

from app.db.sqlite import get_conn
from app.event_bus.audit_logger import write_audit_log

# ── FLEET_MODES_20260923 ── PAPER_LIVE twin hooks. shadow_book is a no-op unless the
# strategy's config reads PAPER_LIVE cleanly; every failure is an audit line.
try:
    from app.trading import shadow_book as _shadow
except Exception:                                          # harness
    _shadow = None


# ==================================================
# INSERT TRADE
# ==================================================

def insert_trade(
    *,
    trade_id: str,
    strategy_id: str,
    slot: str,
    symbol: str,
    token: int,
    entry_price: float,
    qty: int,
    buy_order_id: str,
    sl_price: float,
    tp_price: float,
    tp_mode: str,
    state: str = "BUY_PLACED",
    sl_order_id: Optional[str] = None,
    trade_direction: str = "LONG",   # "LONG" | "SHORT"
    # ── IC_GROUPING BEGIN ──
    # Additive, both default None so every existing caller (BB/HA/etc.) is
    # byte-for-byte unaffected — a NULL group_id/trade_class is exactly what
    # those rows had before. Populated only by multi-leg strategies (IC_V1)
    # that need their legs tied into one logical trade for Analytics.
    #   group_id    : shared per-condor key; the four IC legs share one value.
    #   trade_class : per-leg role tag (e.g. leg_id L1..L4) for labelling.
    group_id: Optional[str] = None,
    trade_class: Optional[str] = None,
    # ── IC_GROUPING END ──
    entry_time: Optional[int] = None,      # ── ADJ_PART_FILL_20270102 ── None = now; else when it was bought (the app learnt of it later)
):
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO trades (
                trade_id,
                strategy_id,
                slot,
                symbol,
                token,
                entry_time,
                entry_price,
                qty,
                buy_order_id,
                sl_price,
                sl_order_id,
                tp_price,
                tp_mode,
                state,
                trade_direction,
                group_id,
                trade_class
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade_id,
                strategy_id,
                slot,
                symbol,
                token,
                int(entry_time or time.time()),
                entry_price,
                qty,
                buy_order_id,
                sl_price,
                sl_order_id,
                tp_price,
                tp_mode,
                state,
                trade_direction,
                group_id,
                trade_class,
            ),
        )
        conn.commit()

        write_audit_log(
            f"[DB] TRADE INSERTED trade_id={trade_id} "
            f"strategy={strategy_id} slot={slot} "
            f"state={state} direction={trade_direction}"
            + (f" group_id={group_id} class={trade_class}" if group_id else "")
        )
        if _shadow is not None:   # ── FLEET_MODES_20260923 ── paper twin (PAPER_LIVE only)
            _shadow.mirror_open(live_ref=trade_id, strategy_id=strategy_id, symbol=symbol,
                                side="", entry_price=entry_price, qty=qty, token=token,
                                sl_price=sl_price, tp_price=tp_price,
                                trade_direction=trade_direction, group_id=group_id,
                                trade_class=trade_class, candle_ts=entry_time)      # ── ADJ_PART_FILL_20270102 ── + candle_ts

    except Exception as e:
        conn.rollback()
        write_audit_log(
            f"[DB][FATAL] INSERT FAILED trade_id={trade_id} ERR={e}"
        )
        raise


# ==================================================
# UPDATE GTT
# ==================================================

def update_gtt(
    *,
    trade_id: str,
    gtt_id: str,
):
    conn = get_conn()
    try:
        conn.execute(
            """
            UPDATE trades
            SET
                sl_order_id = ?,
                state = 'PROTECTED'
            WHERE trade_id = ?
              AND exit_time IS NULL
            """,
            (gtt_id, trade_id),
        )

        conn.commit()

        write_audit_log(
            f"[DB] GTT LINKED trade_id={trade_id} gtt_id={gtt_id}"
        )

    except Exception as e:
        conn.rollback()
        write_audit_log(
            f"[DB][ERROR] GTT UPDATE FAILED trade_id={trade_id} ERR={e}"
        )
        raise


# ── CLOSE_CONFLICT_ALERT_20261116 ── DEF-032. A close that changes no row
# because the row is ALREADY closed with a different exit (16 Nov: Icarus
# L2 bought back at 19.30, row still holding the false 14 Nov close at
# 96.90) used to leave only a [DB][SKIP] log line. Now it is a CRITICAL
# alert naming both exits. A repeat close at the same price stays quiet.
# Never raises: the caller's close path is unchanged.
def _close_conflict(conn, trade_id, exit_price, exit_reason):
    try:
        row = conn.execute(
            "SELECT strategy_id, symbol, qty, exit_price, exit_reason, exit_time "
            "FROM trades WHERE trade_id = ?", (trade_id,)).fetchone()
        if not row or row[5] is None:
            return
        old_px, new_px = row[3], exit_price
        same_px = (old_px is not None and new_px is not None
                   and abs(float(old_px) - float(new_px)) <= max(0.05, 0.005 * abs(float(new_px))))
        if same_px or new_px is None:
            return
        when = time.strftime("%d %b %H:%M", time.localtime(int(row[5])))
        msg = (f"{row[0]}: DB NOT UPDATED — {row[1]} x{row[2]} was closed now at "
               f"{new_px} ({exit_reason}) but its row was already closed at {old_px} "
               f"({row[4]}, {when}). P&L in the app's records is wrong; fix the row. "
               f"trade_id={trade_id}")
        write_audit_log(f"[DB][CLOSE_CONFLICT] {msg}")
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": "error", "strategy_id": row[0]})
        except Exception as e:
            write_audit_log(f"[DB][CLOSE_CONFLICT] alert failed: {e!r}")
    except Exception as e:
        write_audit_log(f"[DB][CLOSE_CONFLICT] check failed trade_id={trade_id}: {e!r}")


# ==================================================
# CLOSE TRADE
# ==================================================

def close_trade(
    *,
    trade_id: str,
    exit_price: Optional[float],
    exit_order_id: Optional[str],
    exit_reason: str,
    exit_time: Optional[int] = None,     # ── HA_RESTART_20261225 ── (DEF-295) None = now
):
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            UPDATE trades
            SET
                exit_time = ?,
                exit_price = ?,
                exit_order_id = ?,
                exit_reason = ?,
                state = 'CLOSED'
            WHERE trade_id = ?
              AND exit_time IS NULL
            """,
            (
                int(exit_time or time.time()),
                exit_price,
                exit_order_id,
                exit_reason,
                trade_id,
            ),
        )

        conn.commit()

        if cur.rowcount == 0:
            write_audit_log(
                f"[DB][SKIP] CLOSE IGNORED trade_id={trade_id}"
            )
            _close_conflict(conn, trade_id, exit_price, exit_reason)
            return False
        else:
            write_audit_log(
                f"[DB] TRADE CLOSED trade_id={trade_id} reason={exit_reason}"
            )
            if _shadow is not None:   # ── FLEET_MODES_20260923 ──
                _shadow.mirror_close(live_ref=trade_id, exit_price=exit_price,
                                     exit_reason=exit_reason)
            return True

    except Exception as e:
        conn.rollback()
        write_audit_log(
            f"[DB][ERROR] CLOSE FAILED trade_id={trade_id} ERR={e}"
        )
        raise


# ==================================================
# STRATEGY PnL  (direction-aware)
# ==================================================

def get_total_pnl_for_strategy(strategy_id: str) -> float:
    """
    Calculates realized PnL for CLOSED trades only.
    Direction-aware:
      LONG  → pnl = (exit - entry) * qty
      SHORT → pnl = (entry - exit) * qty
    Fail-safe: return 0.0 if DB read fails.
    """

    conn = get_conn()

    try:
        rows = conn.execute(
            """
            SELECT entry_price, exit_price, qty,
                   COALESCE(trade_direction, 'LONG') AS trade_direction
            FROM trades
            WHERE strategy_id = ?
              AND state = 'CLOSED'
              AND exit_price IS NOT NULL
            """,
            (strategy_id,),
        ).fetchall()

        total = 0.0

        for entry_price, exit_price, qty, direction in rows:
            if direction == "SHORT":
                total += (entry_price - exit_price) * qty
            else:
                total += (exit_price - entry_price) * qty

        return float(total)

    except Exception as e:
        write_audit_log(
            f"[DB][ERROR] PNL_FETCH_FAILED strategy={strategy_id} ERR={e}"
        )
        return 0.0


# ==================================================
# GET TRADE BY ID
# ==================================================

def get_trade_by_id(trade_id: str) -> Optional[dict]:
    """
    Returns a single trade row as a dict, or None if not found.
    Includes trade_direction for downstream P&L calculations.
    """
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            SELECT trade_id, strategy_id, slot, symbol, token,
                   entry_time, entry_price, qty, buy_order_id,
                   sl_price, sl_order_id, tp_price, tp_mode,
                   exit_time, exit_price, exit_order_id, exit_reason,
                   state,
                   COALESCE(trade_direction, 'LONG') AS trade_direction,
                   group_id, trade_class
            FROM trades
            WHERE trade_id = ?
            """,
            (trade_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        cols = [d[0] for d in cur.description]
        return dict(zip(cols, row))
    except Exception as e:
        write_audit_log(
            f"[DB][ERROR] GET_TRADE_FAILED trade_id={trade_id} ERR={e}"
        )
        return None
    
# ==================================================
# GET OPEN LIVE TRADES FOR A STRATEGY (READ ONLY)
#
# Used by ha_tick_engine._reload_active_trades to keep monitoring live
# positions. "Open" = exit_time IS NULL (the row hasn't been closed). Returns
# a list of dicts (may be empty). Fail-safe: returns [] on read error so a
# transient DB glitch never throws into the reconcile loop — the in-memory
# _live set remains the authority for live positions regardless.
# ==================================================

def get_open_trades_for_strategy(strategy_id: str) -> list:
    conn = get_conn()
    try:
        cur = conn.execute(
            """
            SELECT trade_id, strategy_id, slot, symbol, token,
                   entry_price, qty, tp_price, sl_price, state,
                   group_id, trade_class, sl_order_id
            FROM trades
            WHERE strategy_id = ?
              AND exit_time IS NULL
            """,
            (strategy_id,),
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception as e:
        write_audit_log(
            f"[DB][ERROR] GET_OPEN_TRADES_FAILED strategy={strategy_id} ERR={e}"
        )
        return []