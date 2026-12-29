# backend/app/db/live_rows.py
#
# ── LIVE_TRADES_TABLE_20261229 ── (TD-408) every LIVE trade is written to `trades`. Until 28 Dec 2026 Breaker, Outrider, Ember and Sphinx
# wrote theirs to `paper_trades` with trade_mode='LIVE', because `trades` had no place for what they keep: candle time, side, lots, and the
# charges and net result of the close. `trades` has these columns now (all may be empty: the strategies that wrote there before leave them so).
#
#   * paper_trades_repo sends a LIVE trade here and finds it again by its id: the strategies call the same functions as before.
#   * the view `trade_book` shows paper_trades and these LIVE rows as one table with paper_trades' columns. Whoever reads "the trades of my
#     strategy, paper or LIVE" reads book(conn). The rows of the other strategies in `trades` (lots is empty) are not in it.
#   * a LIVE trade stored before this change stays in paper_trades and is found, closed and shown as before.
#
# One switch for all of it: the view is there. A database without it (the upgrade failed, or a hand-made one of a suite) works as before.

import sqlite3
import time

from app.event_bus.audit_logger import write_audit_log

FENCE = "LIVE_TRADES_TABLE_20261229"
VIEW = "trade_book"

_NEW = (("side", "TEXT"), ("candle_ts", "INTEGER"), ("rr", "REAL"), ("lots", "INTEGER"), ("lot_size", "INTEGER"),
        ("pnl_points", "REAL"), ("pnl_value", "REAL"), ("brokerage", "REAL"), ("stt", "REAL"), ("exchange_charges", "REAL"),
        ("sebi_charges", "REAL"), ("stamp_duty", "REAL"), ("gst", "REAL"), ("total_charges", "REAL"), ("net_pnl", "REAL"))

_COLS = ("paper_trade_id", "strategy_name", "trade_mode", "symbol", "token", "side", "entry_time", "entry_price", "candle_ts",
         "sl_price", "tp_price", "rr", "lots", "lot_size", "qty", "exit_time", "exit_price", "exit_reason", "pnl_points", "pnl_value",
         "brokerage", "stt", "exchange_charges", "sebi_charges", "stamp_duty", "gst", "total_charges", "net_pnl", "state", "created_at",
         "trade_direction", "group_id", "trade_class")
_FROM_TRADES = {"paper_trade_id": "trade_id", "strategy_name": "strategy_id", "trade_mode": "'LIVE'",
                "state": "CASE WHEN exit_time IS NULL THEN 'OPEN' ELSE 'CLOSED' END"}
_BOTH = (f"SELECT {', '.join(_COLS)} FROM paper_trades UNION ALL SELECT "
         + ", ".join(f"{_FROM_TRADES[c]} AS {c}" if c in _FROM_TRADES else c for c in _COLS)
         + " FROM trades WHERE lots IS NOT NULL")
VIEW_SQL = f"CREATE VIEW {VIEW} AS {_BOTH}"

# The two rules of `trades` that these rows need differently: the rest of one buy order may still join an OPEN trade (grow_open_trade),
# and an option may end at 0. For every other row they are word for word the old ones.
_TRIGGERS = {
    "lock_entry_fields": """CREATE TRIGGER lock_entry_fields
BEFORE UPDATE ON trades
FOR EACH ROW
WHEN
    (OLD.state != 'BUY_PLACED' AND OLD.entry_price != NEW.entry_price)
    OR (OLD.qty != NEW.qty AND (OLD.lots IS NULL OR OLD.state != 'BUY_PLACED'))
    OR OLD.buy_order_id != NEW.buy_order_id
BEGIN
    SELECT RAISE(ABORT, 'Entry fields are immutable');
END""",
    "validate_exit_price": """CREATE TRIGGER validate_exit_price
BEFORE UPDATE ON trades
FOR EACH ROW
WHEN NEW.exit_price IS NOT NULL
AND  (NEW.exit_price < 0 OR (NEW.exit_price = 0 AND OLD.lots IS NULL))
BEGIN
    SELECT RAISE(ABORT, 'Invalid exit price');
END""",
}


def _sql(conn, name):
    r = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    return r[0] if r else None


def ready(conn) -> bool:
    try:
        return _sql(conn, VIEW) is not None
    except Exception:
        return False


def book(conn) -> str:
    """The table to read a strategy's own trades from, paper and LIVE."""
    if ready(conn):
        return VIEW
    try:                                                   # a copy of the two tables without the view (the slippage report's export)
        if {c for c, _ in _NEW} <= {r[1] for r in conn.execute("PRAGMA table_info(trades)")}:
            return f"({_BOTH})"
    except Exception:
        pass
    return "paper_trades"


def on_book(conn, sql: str) -> str:
    """A statement that reads "FROM paper_trades", asked of both tables."""
    return sql.replace("FROM paper_trades", "FROM " + book(conn))


def ensure(conn) -> bool:
    """At every start, after the migrations: columns, rules, view. Together or not at all; changes nothing when all is there."""
    try:
        if not (_sql(conn, "trades") and _sql(conn, "paper_trades")):
            return False
        have = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
        cols = [(c, t) for c, t in _NEW if c not in have]
        trig = [n for n, s in _TRIGGERS.items() if _sql(conn, n) != s]
        if not cols and not trig and _sql(conn, VIEW) == VIEW_SQL:
            return True
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(f"DROP VIEW IF EXISTS {VIEW}")
            for c, t in cols:
                conn.execute(f"ALTER TABLE trades ADD COLUMN {c} {t}")
            for n in trig:
                conn.execute(f"DROP TRIGGER IF EXISTS {n}")
                conn.execute(_TRIGGERS[n])
            conn.execute(VIEW_SQL)
            conn.execute(f"SELECT * FROM {VIEW} LIMIT 1").fetchall()
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        write_audit_log(f"[DB][LIVE_ROWS] trades can hold every LIVE trade now ({len(cols)} columns, {len(trig)} rules, view {VIEW})")
        return True
    except Exception as e:
        write_audit_log(f"[DB][LIVE_ROWS][ERROR] not prepared, LIVE trades go where they went before: {e!r}")
        return False


def drop_view(conn) -> None:
    """Before a migration that is new to this database: one that renames or rebuilds a table fails while a view reads it."""
    conn.execute(f"DROP VIEW IF EXISTS {VIEW}")
    conn.commit()


def where(conn, row_id: str):
    """(table, id column, test for open) of a trade stored through paper_trades_repo."""
    try:                                                   # ── LIVE_DAY1_20261229 ── also without the view: a trade that is sold is closed where it stands
        if conn.execute("SELECT 1 FROM trades WHERE trade_id = ? AND lots IS NOT NULL", (row_id,)).fetchone():
            return "trades", "trade_id", "exit_time IS NULL"
    except sqlite3.OperationalError as e:                  # no such column or table: a database that never held one
        if "no such" not in str(e):
            raise
    return "paper_trades", "paper_trade_id", "state = 'OPEN'"


def insert(conn, k: dict) -> bool:
    """A new LIVE trade into `trades`. False = not possible here, the caller stores it the old way: a real position is never left out."""
    if not ready(conn):
        return False
    try:
        now = int(time.time())
        row = {"trade_id": k["paper_trade_id"], "strategy_id": k["strategy_name"], "slot": f"{k['strategy_name']}:{k['paper_trade_id']}",
               "symbol": k["symbol"], "token": int(k["token"] or 0), "entry_time": now, "entry_price": k["entry_price"], "qty": k["qty"],
               "buy_order_id": "", "sl_price": k["sl_price"], "tp_price": k["tp_price"], "tp_mode": "MANUAL", "state": "BUY_PLACED",
               "created_at": now, "trade_direction": k["trade_direction"], "group_id": k["group_id"], "trade_class": k["trade_class"],
               "side": k["side"], "candle_ts": k["candle_ts"], "rr": k["rr"], "lots": int(k["lots"]), "lot_size": k["lot_size"]}
        conn.execute(f"INSERT INTO trades ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        conn.commit()
        return True
    except Exception as e:
        write_audit_log(f"[DB][LIVE_ROWS][ERROR] {k.get('strategy_name')} {k.get('symbol')}: not stored in trades ({e!r}), stored the old way")
        return False


# ── SNX_BROKER_STOP_20261229 ── (TD-418) the number of its stop order (GTT) at Zerodha: KILL (kill_check._own_gtts) and Analytics read it from here
def set_stop(conn, row_id: str, gtt_id) -> None:
    conn.execute("UPDATE trades SET sl_order_id = ? WHERE trade_id = ? AND lots IS NOT NULL AND exit_time IS NULL", (gtt_id, row_id))
    conn.commit()


def get_stop(conn, row_id: str):
    r = conn.execute("SELECT sl_order_id FROM trades WHERE trade_id = ? AND lots IS NOT NULL AND exit_time IS NULL", (row_id,)).fetchone()
    return str(r[0]) if r and r[0] else None
