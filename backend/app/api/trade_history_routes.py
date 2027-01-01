from fastapi import APIRouter, Query
from app.api.standard_view import trades_for_licence
from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──
from pathlib import Path
from datetime import date, datetime, timezone
from typing import Optional
import sqlite3

router = APIRouter(tags=["trade-history"])

DB_PATH = Path.home() / ".scalp-app" / "data" / "app.db"

# All terminal states — normalised to "CLOSED" for the frontend
CLOSED_STATES = {"SL_HIT", "TP_HIT", "EXITED", "CLOSED", "BROKER_EXIT"}


# ── VPS_PARITY_20261229 ── (TD-424) the parity report of another machine reads that machine's trades with the same readers as this
# one's. A ContextVar, not a global: only the reader's own call sees the copy, the pages keep this machine's app.db.
import contextvars as _cv
READ_DB: "_cv.ContextVar" = _cv.ContextVar("trades_read_db", default=None)


def _get_db():
    conn = sqlite3.connect(str(READ_DB.get() or DB_PATH))   # ── VPS_PARITY_20261229 ──
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)

    # Convert unix timestamps
    for col in ("entry_time", "exit_time"):
        ts = d.get(col)
        if ts:
            try:
                d[f"{col}_iso"] = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            except Exception:
                d[f"{col}_iso"] = None

    # Compute P&L  (trades table has no pnl_value column — computed on read).
    # Direction-aware, mirroring close_paper_trade() in paper_trades_repo.py:
    #   LONG  (BB / HA): (exit - entry) * qty
    #   SHORT (SCALP_V1/V2 option selling): (entry - exit) * qty
    # trade_direction is written by TradeStateManager ('SHORT' for sells).
    # Falls back to LONG only when the column is missing/NULL (old rows).
    entry = d.get("entry_price")
    exit_ = d.get("exit_price")
    qty   = d.get("qty")
    direction = (d.get("trade_direction") or "LONG").upper()
    if entry is not None and exit_ is not None and qty is not None:
        if direction == "SHORT":
            d["pnl_value"] = round((entry - exit_) * qty, 2)
        else:
            d["pnl_value"] = round((exit_ - entry) * qty, 2)
    else:
        d["pnl_value"] = None

    # Normalise state so frontend `t.state === "CLOSED"` filter works
    if d.get("state") in CLOSED_STATES:
        d["state"] = "CLOSED"

    # Alias for frontend compatibility
    d["tradingsymbol"] = d.get("symbol", "")

    return d


def _query_trades(from_ts, to_ts, strategy_id):
    if not DB_PATH.exists():
        return []

    conn = _get_db()
    try:
        clauses = []
        params  = []

        if from_ts is not None:
            clauses.append("entry_time >= ?")
            params.append(from_ts)
        if to_ts is not None:
            clauses.append("entry_time < ?")
            params.append(to_ts)
        if strategy_id and strategy_id != "all":
            clauses.append("strategy_id = ?")
            params.append(strategy_id)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        rows = conn.execute(
            f"SELECT * FROM trades {where} ORDER BY entry_time ASC",
            params,
        ).fetchall()
    finally:
        conn.close()

    result = [d for d in map(_row_to_dict, rows) if d.get("lots") is None]   # ── LIVE_TRADES_TABLE_20261229 ── the others come from _query_brk_live below, in their own shape

    # ── SCALP_V3 LIVE union (isolated — never breaks live history) ──
    # Only add V3 rows when the strategy filter would include them.
    if (not strategy_id) or strategy_id == "all" or strategy_id == "SCALP_V3":
        try:
            result.extend(_query_scalp_v3_live(from_ts, to_ts))
        except Exception:
            # V3 table may not exist yet (strategy never ran) — ignore.
            pass

    # SCALPV5_HISTORY BEGIN
    # ── SCALP_V5 LIVE union (isolated — never breaks live history) ──
    # V5 buys weekly options; the traded contract IS the position (no hedge).
    # Own table scalpv5_trades, paper=0 for live rows.
    if (not strategy_id) or strategy_id == "all" or strategy_id == "SCALP_V5":
        try:
            result.extend(_query_scalp_v5_live(from_ts, to_ts))
        except Exception:
            # V5 table may not exist yet (strategy never ran) — ignore.
            pass
    # SCALPV5_HISTORY END

    # ── PST_REMOVAL_20260909 ── PST_HISTORY union removed.

    # TMA_HISTORY BEGIN
    # ── TMA_V1 LIVE union (isolated — never breaks live history) ──
    # Own table tma_trades; one row per leg (SELL monitored / BUY hedge)
    # linked by group_id; only LIVE rows join the live-history endpoint
    # (paper rows stay on the paper-trades page).
    if (not strategy_id) or strategy_id == "all" or strategy_id == "TMA_V1":
        try:
            result.extend(_query_tma_live(from_ts, to_ts))
        except Exception:
            # table may not exist yet (strategy never ran live) — ignore.
            pass
    # TMA_HISTORY END

    # TMA2_HISTORY BEGIN
    # ── TMA_V2 LIVE union ── same shape, own private table.
    if (not strategy_id) or strategy_id == "all" or strategy_id == "TMA_V2":
        try:
            result.extend(_query_tma_live(from_ts, to_ts,
                                          table="tma2_trades",
                                          strategy_id="TMA_V2"))
        except Exception:
            pass
    # TMA2_HISTORY END

    # VET_HISTORY BEGIN — same shape, own private table; per-leg rows with
    # group_id so Analytics can pair a short with its wing.
    if (not strategy_id) or strategy_id == "all" or strategy_id == "VET_V1":
        try:
            result.extend(_query_tma_live(from_ts, to_ts,
                                          table="vet_trades",
                                          strategy_id="VET_V1"))
        except Exception:
            pass
    # VET_HISTORY END

    # BRK_HISTORY BEGIN ── paper-table LIVE union — GENERIC since
    # ── ORB_HISTORY_UNION_20260904 ── (was BRK-only on day 1). Every
    # strategy storing LIVE rows in the generic paper_trades table
    # (trade_mode='LIVE': BRK_V1, ORB_V1, TSG_V1's live legs, any future
    # one — NO edit needed) is invisible to the trades+private-table reads
    # above; this union surfaces them all. A specific strategy filter is
    # applied INSIDE the mapper; private-table ids simply match nothing.
    # Checklist 2.9/2.12 mode-split rule.
    try:
        result.extend(_query_brk_live(from_ts, to_ts, strategy_id=strategy_id))
    except Exception:
        # table/column drift must never break the whole history feed.
        pass
    # BRK_HISTORY END

    # Keep the merged list in entry-time order after the V3/V4/V5 unions.
    result.sort(key=lambda t: t.get("entry_time") or 0)

    return result


# ==================================================
# BRK_V1 (live rows in GENERIC paper_trades) → trades-row shape
# ==================================================
# Maps paper_trades WHERE trade_mode='LIVE' — ALL paper-table strategies,
# generic since ── ORB_HISTORY_UNION_20260904 ── (name kept for grep
# history) — to
# the exact keys Analytics.jsx consumes (contract documented at the
# SCALP_V3 mapper below). slot carries the session tag (BRK / BRK·S2) so
# the Config B slice stays separable on every surface — the bible's paper
# mandate depends on it. sl_order_id carries the OCO GTT id parsed from
# trade_class ("GTT:<id>"). trade_direction='LONG' keeps P&L sign, pill and
# track orientation correct.
def _query_brk_live(from_ts, to_ts, strategy_id=None):
    conn = _get_db()
    try:
        clauses = ["trade_mode = 'LIVE'"]   # ── ORB_HISTORY_UNION_20260904 ──
        params = []
        if strategy_id and strategy_id != "all":
            # specific filter — private-table ids match nothing, harmlessly
            clauses.append("strategy_name = ?")
            params.append(strategy_id)
        if from_ts is not None:
            clauses.append("entry_time >= ?")
            params.append(from_ts)
        if to_ts is not None:
            clauses.append("entry_time < ?")
            params.append(to_ts)
        rows = conn.execute(
            on_book(conn, f"SELECT * FROM paper_trades WHERE {' AND '.join(clauses)} "   # ── LIVE_TRADES_TABLE_20261229 ──
                    f"ORDER BY entry_time ASC"), params).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        entry = float(d.get("entry_price") or 0)
        exit_px = d.get("exit_price")
        qty = int(d.get("qty") or 0)
        closed = (d.get("state") == "CLOSED" and exit_px is not None)
        tc = d.get("trade_class") or ""
        gtt = tc[4:] if tc.startswith("GTT:") else None
        out.append({
            "trade_id": d.get("paper_trade_id"),
            "strategy_id": d.get("strategy_name") or "BRK_V1",   # ── ORB_HISTORY_UNION_20260904 ──
            "symbol": d.get("symbol"),
            "tradingsymbol": d.get("symbol"),
            "slot": d.get("group_id") or (d.get("strategy_name") or "BRK")[:3],
            "entry_price": entry,
            "exit_price": float(exit_px) if closed else None,
            "qty": qty,
            "sl_price": d.get("sl_price"),
            "tp_price": d.get("tp_price") or None,
            "trade_direction": "LONG",
            "pnl_value": round((float(exit_px) - entry) * qty, 2) if closed else None,
            "total_charges": d.get("total_charges") if closed else None,   # ── EMBER_F_20270101 ── (DEF-423) what the app stored at the sale
            "state": d.get("state"),
            "sl_order_id": gtt,
            "entry_time": d.get("entry_time"),
            "exit_time": d.get("exit_time"),
            "exit_reason": d.get("exit_reason"),
        })
    return out


# ==================================================
# SCALP_V3 (live, paper=0) → trades-row shape for Analytics
# ==================================================
# The displayed "trade" is the HEDGE (the bought option) — the actual position
# carrying P&L. The signal contract is tracked-only and not shown. Mapped to the
# exact keys Analytics.jsx consumes:
#   trade_id, strategy_id, symbol/tradingsymbol, slot (=side), entry_price,
#   exit_price, qty, sl_price, tp_price(None), trade_direction="LONG",
#   pnl_value, state, sl_order_id(=hedge_gtt_id), entry_time, exit_time,
#   exit_reason.
# trade_direction="LONG" makes isShortTrade() return LONG immediately, so the
# P&L sign, direction pill, and open-trade track orientation are all correct.

def _query_scalp_v3_live(from_ts, to_ts):
    conn = _get_db()
    try:
        # Guard: table may not exist if V3 never ran.
        exists = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='scalp_v3_trades'"
        ).fetchone()
        if not exists:
            return []

        clauses = ["paper = 0"]
        params  = []
        if from_ts is not None:
            clauses.append("entry_time >= ?")
            params.append(from_ts)
        if to_ts is not None:
            clauses.append("entry_time < ?")
            params.append(to_ts)

        where = f"WHERE {' AND '.join(clauses)}"

        rows = conn.execute(
            f"""
            SELECT
                v3_trade_id,
                hedge_symbol,
                hedge_side,
                hedge_qty,
                hedge_entry_price,
                hedge_sl,
                hedge_gtt_id,
                entry_time,
                exit_time,
                exit_price,
                exit_reason,
                realized_pnl,
                state
            FROM scalp_v3_trades
            {where}
            ORDER BY entry_time ASC
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    out = []
    for r in rows:
        d = dict(r)
        entry = d.get("hedge_entry_price")
        exitp = d.get("exit_price")
        qty   = d.get("hedge_qty")
        rpnl  = d.get("realized_pnl")
        state = d.get("state")
        is_closed = (state == "CLOSED")

        # Prefer stored realized_pnl (closed); else compute LONG client-parity.
        if rpnl is not None:
            pnl_value = round(float(rpnl), 2)
        elif entry is not None and exitp is not None and qty is not None:
            pnl_value = round((float(exitp) - float(entry)) * int(qty), 2)
        else:
            pnl_value = None

        symbol = d.get("hedge_symbol") or ""
        trade = {
            "trade_id":        d.get("v3_trade_id"),
            "strategy_id":     "SCALP_V3",
            "symbol":          symbol,
            "tradingsymbol":   symbol,
            "slot":            d.get("hedge_side"),   # CE/PE → extractSide()
            "token":           None,

            "entry_price":     entry,
            "exit_price":      exitp,
            "qty":             qty,

            "sl_price":        d.get("hedge_sl"),
            "tp_price":        None,                  # hedge is SL-only
            "trade_direction": "LONG",                # hedge is a BUY

            "sl_order_id":     d.get("hedge_gtt_id"), # drives "✓ GTT" badge

            "pnl_value":       pnl_value,
            "exit_reason":     d.get("exit_reason"),

            "entry_time":      d.get("entry_time"),
            "exit_time":       d.get("exit_time"),

            # Normalise state to the frontend's OPEN/CLOSED contract.
            "state":           "CLOSED" if is_closed else "OPEN",
        }

        # ISO aliases for parity with _row_to_dict.
        for col in ("entry_time", "exit_time"):
            ts = trade.get(col)
            if ts:
                try:
                    trade[f"{col}_iso"] = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                except Exception:
                    trade[f"{col}_iso"] = None

        out.append(trade)

    return out


# SCALPV5_HISTORY_FN BEGIN
# ==================================================
# SCALP_V5 (live, paper=0) → trades-row shape for Analytics
# ==================================================
# V5 is option BUYING where the signalling contract IS the position (no hedge
# leg). Mapped to the exact keys Analytics.jsx consumes. Differences from V3/V4:
#   - real tp_price (not SL-only)
#   - direction already 'LONG' in-table; forced 'LONG' here for isShortTrade()
#   - PK is v5_trade_id; P&L stored in realized_pnl
# state in-table is 'OPEN'/'CLOSED' already, so no CLOSED_STATES remap needed.

def _query_scalp_v5_live(from_ts, to_ts):
    conn = _get_db()
    try:
        # Guard: table may not exist if V5 never ran.
        exists = conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name='scalpv5_trades'"
        ).fetchone()
        if not exists:
            return []

        clauses = ["paper = 0"]
        params  = []
        if from_ts is not None:
            clauses.append("entry_time >= ?")
            params.append(from_ts)
        if to_ts is not None:
            clauses.append("entry_time < ?")
            params.append(to_ts)

        where = f"WHERE {' AND '.join(clauses)}"

        rows = conn.execute(
            f"""
            SELECT
                v5_trade_id,
                symbol,
                side,
                qty,
                entry_price,
                sl_price,
                tp_price,
                gtt_id,
                entry_time,
                exit_time,
                exit_price,
                exit_reason,
                realized_pnl,
                state
            FROM scalpv5_trades
            {where}
            ORDER BY entry_time ASC
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    out = []
    for r in rows:
        d = dict(r)
        entry = d.get("entry_price")
        exitp = d.get("exit_price")
        qty   = d.get("qty")
        rpnl  = d.get("realized_pnl")
        state = d.get("state")
        is_closed = (state == "CLOSED")

        # Prefer stored realized_pnl (closed); else compute LONG client-parity.
        if rpnl is not None:
            pnl_value = round(float(rpnl), 2)
        elif entry is not None and exitp is not None and qty is not None:
            pnl_value = round((float(exitp) - float(entry)) * int(qty), 2)
        else:
            pnl_value = None

        symbol = d.get("symbol") or ""
        trade = {
            "trade_id":        d.get("v5_trade_id"),
            "strategy_id":     "SCALP_V5",
            "symbol":          symbol,
            "tradingsymbol":   symbol,
            "slot":            d.get("side"),         # CE/PE → extractSide()
            "token":           None,

            "entry_price":     entry,
            "exit_price":      exitp,
            "qty":             qty,

            "sl_price":        d.get("sl_price"),
            "tp_price":        d.get("tp_price"),     # V5 has a real TP
            "trade_direction": "LONG",                # V5 buys

            "sl_order_id":     d.get("gtt_id"),       # drives "✓ GTT" badge

            "pnl_value":       pnl_value,
            "exit_reason":     d.get("exit_reason"),

            "entry_time":      d.get("entry_time"),
            "exit_time":       d.get("exit_time"),

            # V5 state is already OPEN/CLOSED; pass through defensively.
            "state":           "CLOSED" if is_closed else "OPEN",
        }

        # ISO aliases for parity with _row_to_dict.
        for col in ("entry_time", "exit_time"):
            ts = trade.get(col)
            if ts:
                try:
                    trade[f"{col}_iso"] = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                except Exception:
                    trade[f"{col}_iso"] = None

        out.append(trade)

    return out
# SCALPV5_HISTORY_FN END


# ── /trades/today ─────────────────────────────────────────────
# Returns a FLAT LIST — Analytics.jsx does Array.isArray() check.
# TMA_HISTORY BEGIN
def _query_tma_live(from_ts, to_ts, table="tma_trades", strategy_id="TMA_V1"):
    """tma_trades (mode='LIVE') → trades-row shape for Analytics. Direction
    is PER ROW (SELL leg → SHORT, BUY hedge → LONG) — unlike PST's fixed
    per-table mapping. group_id + trade_class(direction) travel through so
    the Analytics page can pair the two legs of one spread."""
    conn = _get_db()
    try:
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table,)
        ).fetchone()
        if not exists:
            return []
        clauses = ["mode = 'LIVE'"]
        params = []
        if from_ts is not None:
            clauses.append("entry_ts >= ?"); params.append(from_ts)
        if to_ts is not None:
            clauses.append("entry_ts < ?"); params.append(to_ts)
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE {' AND '.join(clauses)} "
            f"ORDER BY entry_ts ASC", params).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        # SELL = tma legs · vet_trades already stores LONG/SHORT (2026-08-29)
        direction = ("SHORT" if d.get("direction") in ("SELL", "SHORT") else "LONG")
        entry, exitp, qty = d.get("entry_price"), d.get("exit_price"), d.get("qty")
        # ── ANALYTICS_GROSS_PNL_20261209 ── (DEF-145) pnl_value is GROSS, as
        # for every other strategy (and Kite's "Realized P&L"). It used to be
        # the stored net_pnl, so Analytics mixed after-charges VET/TMA legs
        # with before-charges IC/TSG legs. Charges + net travel separately.
        if entry is not None and exitp is not None and qty is not None:
            sgn = -1 if direction == "SHORT" else 1
            pnl_value = round(sgn * (float(exitp) - float(entry)) * int(qty), 2)
        elif d.get("pnl") is not None:
            pnl_value = round(float(d["pnl"]), 2)
        else:
            pnl_value = None
        _ch, _np = d.get("charges"), d.get("net_pnl")
        sym = d.get("tradingsymbol") or ""
        trade = {
            "trade_id":        f"{table}:{d.get('id')}",
            "strategy_id":     strategy_id,
            "symbol":          sym,
            "tradingsymbol":   sym,
            "slot":            d.get("instrument_type"),
            "token":           d.get("token"),
            "entry_price":     entry,
            "exit_price":      exitp,
            "qty":             qty,
            "sl_price":        d.get("sl"),
            "tp_price":        d.get("tp"),
            "trade_direction": direction,
            "group_id":        d.get("group_id"),
            "trade_class":     d.get("direction"),   # SELL | BUY (leg role)
            "sl_order_id":     d.get("sell_gtt_id"),
            "pnl_value":       pnl_value,
            "total_charges":   (round(float(_ch), 2) if _ch is not None else None),   # ── ANALYTICS_GROSS_PNL_20261209 ──
            "net_pnl":         (round(float(_np), 2) if _np is not None else None),   # ── ANALYTICS_GROSS_PNL_20261209 ──
            "exit_reason":     d.get("exit_reason"),
            "entry_time":      d.get("entry_ts"),
            "exit_time":       d.get("exit_ts"),
            "state":           "OPEN" if d.get("status") == "OPEN" else "CLOSED",
        }
        for col in ("entry_time", "exit_time"):
            ts = trade.get(col)
            if ts is not None:
                from datetime import datetime, timezone
                trade[col + "_iso"] = datetime.fromtimestamp(
                    int(ts), tz=timezone.utc).isoformat()
        out.append(trade)
    return out
# TMA_HISTORY END


def _stops_now(rows):   # ── UI_CHECK_20261228 ── (DEF-354, DEF-355) the condors' stops and stop orders as the strategy has them now
    from app.api.live_stops import put_in
    return put_in(rows)


def get_today_trades():
    today      = date.today()
    start_unix = int(datetime(today.year, today.month, today.day, 0, 0, 0).timestamp())
    end_unix   = start_unix + 86400
    return _stops_now(_query_trades(start_unix, end_unix, None))   # ── UI_CHECK_20261228 ──


# ── /trades/history ────────────────────────────────────────────
# Supports arbitrary date range + optional strategy filter.
# Used by the full Analytics page.

def get_trade_history(
    from_ts:     Optional[int] = Query(None, description="Unix timestamp start (inclusive)"),
    to_ts:       Optional[int] = Query(None, description="Unix timestamp end (exclusive)"),
    strategy_id: Optional[str] = Query(None, description="BB_V1 | BB_V2 | HA_V1 | SCALP_V3 | SCALP_V5 | omit for all"),
    day_by:      str = "entry",   # ── STATEMENT_20261224 ── (DEF-247) "exit" = closed legs by the day they closed (Analytics)
    open_now:    bool = False,    # ── UI_TRADES_20261225 ── (TD-359) with day_by=exit: every position still open comes too, whatever day it was entered
):
    if day_by == "exit":   # ── STATEMENT_20261224 ──
        return _stops_now(_with_charges(_query_trades_by_exit(from_ts, to_ts, strategy_id, open_now)))   # ── UI_CHECK_20261228 ──
    return _stops_now(_with_charges(_query_trades(from_ts, to_ts, strategy_id)))


# ── STATEMENT_20261224 ── (DEF-247) the range is read on the day a leg CLOSED, as the Dashboard, the Trades page and the
# fleet totals count it; an open leg (and a closed row with no exit time) stays on its entry day. A position is never cut
# in two: when one of its legs is in the range, its other legs come with it, marked in_range=False, so the page can show
# the whole position and still count each leg on its own day. The whole history is read (some hundred rows, as the Fleet
# ledger does every 5 minutes), so the readers above stay as they are for everyone else who calls them.
# Tigris holds nothing overnight but keeps its group id for days while the app keeps running, so its entry day (IST) counts too.
# ── UI_SAY_IT_20261225 ── (TD-356) legs that carry no group of their own (old rows, Tigris) belong together by the minute they were
# entered, as the Statement counts them (statement_routes._positions; test_trades_whole.py holds the two together). They come along
# too, or such a position would be counted once on every day one of its legs closed.
def _entered_together(rows):
    from app.api.statement_routes import BASKET_STRATEGIES, BASKET_WINDOW_S, BY_GROUP
    loose, sets = {}, {}
    for r in rows:
        sid = r.get("strategy_id")
        if sid not in BASKET_STRATEGIES or (r.get("group_id") and sid in BY_GROUP):
            continue
        if r.get("pnl_value") is None and (r.get("state") == "CLOSED" or r.get("exit_time")):
            continue                                    # closed without a price: the Statement leaves it out of the count
        loose.setdefault(sid, []).append(r)
    for sid, legs in loose.items():
        first = None
        for r in sorted(legs, key=lambda x: x.get("entry_time") or 0):
            t = int(r.get("entry_time") or 0)
            if first is None or t - first > BASKET_WINDOW_S:
                first = t
            sets[id(r)] = (sid, first)
    return sets


def _query_trades_by_exit(from_ts, to_ts, strategy_id, open_now=False):
    from app.api.closed_recent_routes import BASKET_STRATEGIES as TIGRIS

    def position(r):
        return (r.get("strategy_id"), r.get("group_id"),
                ((r.get("entry_time") or 0) + 19800) // 86400 if r.get("strategy_id") in TIGRIS else None)
    rows = _query_trades(None, None, strategy_id)
    entered = _entered_together(rows)                   # ── UI_SAY_IT_20261225 ──
    whole = set()
    for r in rows:
        ts = r.get("exit_time") or r.get("entry_time") or 0
        r["in_range"] = (from_ts is None or ts >= from_ts) and (to_ts is None or ts < to_ts)
        # ── UI_TRADES_20261225 ── (TD-359) "Open now" on Analytics; in_range stays what it was, so nothing more is counted
        sent = r["in_range"] or (open_now and r.get("state") != "CLOSED" and not r.get("exit_time"))
        if sent:
            whole.add(("row", id(r)))
        if sent and r.get("group_id"):
            whole.add(position(r))
        if sent and id(r) in entered:
            whole.add(entered[id(r)])
    return [r for r in rows if ("row", id(r)) in whole or position(r) in whole or entered.get(id(r)) in whole]


# ── ANALYTICS_GROSS_PNL_20261209 ── (DEF-145) every closed row carries
# total_charges + net_pnl next to the gross pnl_value: the strategy's own
# booked charges where it stored them, else the Zerodha charges model
# (charges_est=True). Analytics shows gross, charges and after-charges apart.
def _with_charges(rows):
    from app.api.closed_recent_routes import _model_charges
    for d in rows:
        if d.get("state") != "CLOSED" or d.get("pnl_value") is None:
            continue
        if d.get("total_charges") is not None:
            d["total_charges"] = round(float(d["total_charges"]), 2)
            d["net_pnl"] = round(float(d["pnl_value"]) - d["total_charges"], 2)
            d["charges_est"] = False
            continue
        ent, ext, qty = d.get("entry_price"), d.get("exit_price"), d.get("qty")
        if ent is None or ext is None or not qty:
            continue
        short = str(d.get("trade_direction") or "LONG").upper() == "SHORT"
        ch, ok = _model_charges(short, ent, ext, qty, d.get("symbol"))   # ── EMBER_F_20270101 ── (DEF-423) BSE's rate for a Sensex option
        if not ok:
            continue
        d["total_charges"] = round(ch, 2)
        d["net_pnl"] = round(float(d["pnl_value"]) - ch, 2)
        d["charges_est"] = True
    return rows


# ── UI_SAY_IT_20261225 ── (TD-356) the pages' answers: a licence that is not the admin's gets no stop, no target and no reason of a rule
router.get("/trades/today")(trades_for_licence(get_today_trades))
router.get("/trades/history")(trades_for_licence(get_trade_history))
