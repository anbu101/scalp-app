#!/usr/bin/env python3
# apply_live_trades.py — fence LIVE_TRADES_TABLE_20261229 (TD-408)
# 29 Dec 2026: every LIVE trade is written to the table `trades`. Breaker, Outrider, Ember and Sphinx wrote theirs to `paper_trades` with
# trade_mode LIVE. At its next start the app adds the columns these trades need to `trades` (nothing is removed or moved) and a view, trade_book,
# that shows both tables as one (app/db/live_rows.py). A LIVE trade stored before stays where it is and is found, closed and shown as before.
# If `trades` ever refuses a row, the trade is stored the old way: a real position is never left out. New suite: backend/app/db/test_live_rows.py.
# Needs apply_slip_report.py (SLIP_REPORT_20261229) first.
# Run: python3 apply_live_trades.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'LIVE_TRADES_TABLE_20261229'
PARENTS = {'backend/app/trust/trust_live.py': 'SLIP_REPORT_20261229', 'backend/app/slippage/slip_resolve.py': 'SLIP_REPORT_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_live_trades.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/db', 'backend/app/trust/test_trust_plain.py', 'backend/app/trust/test_trust_view.py', 'backend/app/slippage', 'backend/app/jobs', 'backend/app/services', 'backend/app/engine/orb', 'backend/app/engine/emc', 'backend/app/engine/brk', 'backend/app/engine/bb_v3', 'backend/app/engine/snx_v1/test_sphinx_engine.py', 'backend/app/api/test_closed_recent_routes.py', 'backend/app/backtest/replay/test_replay_open_trade.py']
EDITS = {
    'backend/app/api/bb3_state_routes.py': [
        ('            from app.db.sqlite import get_conn\n            now = datetime.now(IST)\n',
         '            from app.db.sqlite import get_conn\n            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n            now = datetime.now(IST)\n'),
        ('            rows = get_conn().execute(\n',
         '            rows = get_conn().execute(on_book(get_conn(),\n'),
        ('                " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts DESC LIMIT 20", (day0,)).fetchall()\n',
         '                " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts DESC LIMIT 20"), (day0,)).fetchall()\n'),
    ],
    'backend/app/api/brk_v1_state_routes.py': [
        ('            from app.db.sqlite import get_conn\n            day0 = int(datetime.now(IST).replace(\n',
         '            from app.db.sqlite import get_conn\n            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n            day0 = int(datetime.now(IST).replace(\n'),
        ('            rows = conn.execute(\n',
         '            rows = conn.execute(on_book(conn,\n'),
        ('                " AND candle_ts >= ? ORDER BY entry_time DESC LIMIT 20",\n',
         '                " AND candle_ts >= ? ORDER BY entry_time DESC LIMIT 20"),\n'),
    ],
    'backend/app/api/closed_recent_routes.py': [
        ('                    " exit_price, exit_reason, entry_time, exit_time"\n',
         '                    " exit_price, exit_reason, entry_time, exit_time, *"   # ── LIVE_TRADES_TABLE_20261229 ── (*: lots, leg and result where the row has them)\n'),
        ('                d = dict(r)\n                legs.append(_norm(d, book="LIVE", rid=d["trade_id"], open_=d["exit_time"] is None))\n',
         '                d = dict(r)\n                if d.get("lots") is None:\n                    d.pop("trade_class", None)                 # the slot names the leg, as before\n                legs.append(_norm(d, book="LIVE", rid=d["trade_id"], open_=d["exit_time"] is None))\n'),
    ],
    'backend/app/api/emc_state_routes.py': [
        ('            from app.db.sqlite import get_conn\n            now = datetime.now(IST)\n',
         '            from app.db.sqlite import get_conn\n            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n            now = datetime.now(IST)\n'),
        ('            rows = get_conn().execute(\n',
         '            rows = get_conn().execute(on_book(get_conn(),\n'),
        ('                " ORDER BY candle_ts DESC LIMIT 20", (day0,)).fetchall()\n',
         '                " ORDER BY candle_ts DESC LIMIT 20"), (day0,)).fetchall()\n'),
    ],
    'backend/app/api/orb_state_routes.py': [
        ('            from app.db.sqlite import get_conn\n            day0 = int(now.replace(hour=0, minute=0, second=0,\n',
         '            from app.db.sqlite import get_conn\n            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n            day0 = int(now.replace(hour=0, minute=0, second=0,\n'),
        ('            rows = get_conn().execute(\n',
         '            rows = get_conn().execute(on_book(get_conn(),\n'),
        ('                " ORDER BY entry_time DESC LIMIT 20", (day0,)).fetchall()\n',
         '                " ORDER BY entry_time DESC LIMIT 20"), (day0,)).fetchall()\n'),
    ],
    'backend/app/api/snx_state_routes.py': [
        ('            from app.db.sqlite import get_conn\n            now = datetime.now(IST)\n',
         '            from app.db.sqlite import get_conn\n            from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n            now = datetime.now(IST)\n'),
        ('            rows = get_conn().execute(\n',
         '            rows = get_conn().execute(on_book(get_conn(),\n'),
        ('                " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts DESC LIMIT 20", (day0, day0)).fetchall()\n',
         '                " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts DESC LIMIT 20"), (day0, day0)).fetchall()\n'),
    ],
    'backend/app/api/telegram_summary_data.py': [
        ('from app.trading.zerodha_charges_calc import calculate_option_charges, LONG, SHORT\nfrom app.db.scalp_v3_repo import get_closed_v3_trades_today_with_prices\n',
         'from app.trading.zerodha_charges_calc import calculate_option_charges, LONG, SHORT\nfrom app.utils.fo_exchange import charge_kw   # ── LIVE_TRADES_TABLE_20261229 ──\nfrom app.db.scalp_v3_repo import get_closed_v3_trades_today_with_prices\n'),
        ('                   exit_reason                       -- ── EOD_CARD_V2_20260929 ──\n',
         "                   exit_reason,                      -- ── EOD_CARD_V2_20260929 ──\n                   symbol                            -- ── LIVE_TRADES_TABLE_20261229 ── a Sensex option pays BSE's charge\n"),
        ('    for strat, entry, exit_, qty, direction, reason in rows:\n',
         '    for strat, entry, exit_, qty, direction, reason, symbol in rows:\n'),
        ('                direction=SHORT if direction == "SHORT" else LONG,\n            )\n',
         '                direction=SHORT if direction == "SHORT" else LONG,\n                **charge_kw(symbol),\n            )\n'),
    ],
    'backend/app/api/trade_history_routes.py': [
        ('from app.api.standard_view import trades_for_licence\nfrom pathlib import Path\n',
         'from app.api.standard_view import trades_for_licence\nfrom app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nfrom pathlib import Path\n'),
        ('    result = [_row_to_dict(row) for row in rows]\n',
         '    result = [d for d in map(_row_to_dict, rows) if d.get("lots") is None]   # ── LIVE_TRADES_TABLE_20261229 ── the others come from _query_brk_live below, in their own shape\n'),
        ('            f"SELECT * FROM paper_trades WHERE {\' AND \'.join(clauses)} "\n            f"ORDER BY entry_time ASC", params).fetchall()\n',
         '            on_book(conn, f"SELECT * FROM paper_trades WHERE {\' AND \'.join(clauses)} "   # ── LIVE_TRADES_TABLE_20261229 ──\n                    f"ORDER BY entry_time ASC"), params).fetchall()\n'),
    ],
    'backend/app/backtest/replay/test_replay_open_trade.py': [
        ('print("── 2. a strategy that keeps its LIVE rows in the paper table (they are on both pages)")\n',
         'print("── 2. Ember: its LIVE rows are in the trades table since LIVE_TRADES_TABLE_20261229 (on the Analytics page only)")\n'),
        ('check("TC-RPLV-0031", "LIVE opens the live row, PAPER the copy, and the live row is listed once although both pages have it",\n      (f.get("key"), f.get("nav")) == ("t|E1", ["t|E1", "w|EMC_V1"]) and g.get("key") == f"t|{tw}", (f, g))\ncheck("TC-RPLV-0031", "no book asked for: the live row", find("EMC_V1")["key"] == "t|E1", find("EMC_V1"))\n',
         'check("TC-RPLV-0031", "LIVE opens the live row, PAPER the copy, and the live row is listed once",\n      (f.get("key"), f.get("nav")) == ("a|E1", ["a|E1", "w|EMC_V1"]) and g.get("key") == f"t|{tw}", (f, g))\ncheck("TC-RPLV-0031", "no book asked for: the live row", find("EMC_V1")["key"] == "a|E1", find("EMC_V1"))\n'),
    ],
    'backend/app/db/migrations/runner.py': [
        ('from app.event_bus.audit_logger import write_audit_log\nfrom app.db.schema_guard import ensure_schema\n',
         'from app.event_bus.audit_logger import write_audit_log\nfrom app.db import live_rows   # ── LIVE_TRADES_TABLE_20261229 ──\nfrom app.db.schema_guard import ensure_schema\n'),
        ('    }\n\n    # --------------------------------------------------\n    # APPLY SQL MIGRATIONS (CREATE TABLES HERE)\n',
         '    }\n\n    if {f.name for f in MIGRATIONS_DIR.glob("*.sql")} - applied:   # ── LIVE_TRADES_TABLE_20261229 ──\n        live_rows.drop_view(conn)\n\n    # --------------------------------------------------\n    # APPLY SQL MIGRATIONS (CREATE TABLES HERE)\n'),
        ('        _fix_market_timeline_unique_index(cur, conn)\n\n\ndef _fix_market_timeline_unique_index(cur, conn):\n',
         '        _fix_market_timeline_unique_index(cur, conn)\n\n    # ── LIVE_TRADES_TABLE_20261229 ── every LIVE trade goes to `trades`: its columns, rules and the view over both tables\n    live_rows.ensure(conn)\n\n\ndef _fix_market_timeline_unique_index(cur, conn):\n'),
    ],
    'backend/app/db/paper_trade_squareoff.py': [
        ('from app.db.sqlite import get_conn\nfrom app.event_bus.audit_logger import write_audit_log\n',
         "from app.db.sqlite import get_conn\nfrom app.db.live_rows import book   # ── LIVE_TRADES_TABLE_20261229 ── Breaker's, Outrider's and Ember's LIVE rows are swept as before, in `trades`\nfrom app.event_bus.audit_logger import write_audit_log\n"),
        ("            qty\n        FROM paper_trades\n        WHERE state = 'OPEN'\n",
         "            qty\n        FROM {book(conn)}\n        WHERE state = 'OPEN'\n"),
        ('            FROM paper_trades\n',
         '            FROM {book(conn)}\n'),
    ],
    'backend/app/db/paper_trades_repo.py': [
        ("from app.trading.zerodha_charges_calc import calculate_option_charges\nfrom app.utils.fo_exchange import charge_kw   # ── SNX_V1_20261228 ── a Sensex option pays BSE's transaction charge\n",
         "from app.trading.zerodha_charges_calc import calculate_option_charges\nfrom app.db import live_rows as _live   # ── LIVE_TRADES_TABLE_20261229 ── a LIVE trade is stored in `trades`; the functions below find it there by its id\nfrom app.utils.fo_exchange import charge_kw   # ── SNX_V1_20261228 ── a Sensex option pays BSE's transaction charge\n"),
        ('    conn = get_conn()\n    try:\n        conn.execute(\n            """\n            INSERT INTO paper_trades (\n                paper_trade_id,\n                strategy_name,\n                trade_mode,\n                symbol,\n                token,\n                side,\n                entry_time,\n                entry_price,\n                candle_ts,\n                sl_price,\n                tp_price,\n                rr,\n                lots,\n                lot_size,\n                qty,\n                trade_direction,\n                group_id,\n                trade_class,\n                state,\n                created_at\n            )\n            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, \'OPEN\', ?)\n            """,\n            (\n                paper_trade_id,\n                strategy_name,\n                trade_mode,\n                symbol,\n                token,\n                side,\n                int(time.time()),\n                entry_price,\n                candle_ts,\n                sl_price,\n                tp_price,\n                rr,\n                lots,\n                lot_size,\n                qty,\n                trade_direction,\n                group_id,\n                trade_class,\n                int(time.time()),\n            ),\n        )\n        conn.commit()\n',
         '    conn = get_conn()\n    given = dict(locals())\n    try:\n        live = str(trade_mode).upper() == "LIVE" and _live.insert(conn, given)   # ── LIVE_TRADES_TABLE_20261229 ──\n        if not live:\n            conn.execute(\n                """\n                INSERT INTO paper_trades (\n                    paper_trade_id,\n                    strategy_name,\n                    trade_mode,\n                    symbol,\n                    token,\n                    side,\n                    entry_time,\n                    entry_price,\n                    candle_ts,\n                    sl_price,\n                    tp_price,\n                    rr,\n                    lots,\n                    lot_size,\n                    qty,\n                    trade_direction,\n                    group_id,\n                    trade_class,\n                    state,\n                    created_at\n                )\n                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, \'OPEN\', ?)\n                """,\n                (\n                    paper_trade_id,\n                    strategy_name,\n                    trade_mode,\n                    symbol,\n                    token,\n                    side,\n                    int(time.time()),\n                    entry_price,\n                    candle_ts,\n                    sl_price,\n                    tp_price,\n                    rr,\n                    lots,\n                    lot_size,\n                    qty,\n                    trade_direction,\n                    group_id,\n                    trade_class,\n                    int(time.time()),\n                ),\n            )\n        conn.commit()\n'),
        ('            f"[DB][PAPER] OPEN trade_id={paper_trade_id} "\n',
         '            f"[DB][{\'LIVE\' if live else \'PAPER\'}] OPEN trade_id={paper_trade_id} "\n'),
        ('        "SELECT * FROM paper_trades WHERE paper_trade_id = ?",\n',
         '        f"SELECT * FROM {_live.book(conn)} WHERE paper_trade_id = ?",   # ── LIVE_TRADES_TABLE_20261229 ──\n'),
        ('    r = conn.execute("SELECT qty FROM paper_trades WHERE paper_trade_id=? AND state=\'OPEN\'", (paper_trade_id,)).fetchone()\n',
         '    table, key, is_open = _live.where(conn, paper_trade_id)   # ── LIVE_TRADES_TABLE_20261229 ──\n    r = conn.execute(f"SELECT qty FROM {table} WHERE {key}=? AND {is_open}", (paper_trade_id,)).fetchone()\n'),
        ('        n += conn.execute("UPDATE paper_trades SET qty=?, lots=?, entry_price=?, sl_price=?, tp_price=? WHERE paper_trade_id=? AND state=\'OPEN\' AND qty=?",\n',
         '        table, key, is_open = _live.where(conn, rid)\n        n += conn.execute(f"UPDATE {table} SET qty=?, lots=?, entry_price=?, sl_price=?, tp_price=? WHERE {key}=? AND {is_open} AND qty=?",\n'),
        ('    try:\n        cur = conn.execute(\n            """\n            SELECT entry_price, qty,\n',
         '    try:\n        table, key, is_open = _live.where(conn, paper_trade_id)   # ── LIVE_TRADES_TABLE_20261229 ──\n        cur = conn.execute(\n            f"""\n            SELECT entry_price, qty,\n'),
        ("            FROM paper_trades\n            WHERE paper_trade_id = ? AND state = 'OPEN'\n",
         '            FROM {table}\n            WHERE {key} = ? AND {is_open}\n'),
        ('                "SELECT state, exit_price FROM paper_trades "\n                "WHERE paper_trade_id = ?",\n',
         '                f"SELECT state, exit_price FROM {table} "\n                f"WHERE {key} = ?",\n'),
        ('            """\n            UPDATE paper_trades\n',
         '            f"""\n            UPDATE {table}\n'),
        ('                state            = \'CLOSED\'\n            WHERE paper_trade_id = ? AND state = \'OPEN\'\n            """,\n',
         '                state            = \'CLOSED\'\n            WHERE {key} = ? AND {is_open}\n            """,\n'),
        ('            f"[DB][PAPER] CLOSED trade_id={paper_trade_id} "\n',
         '            f"[DB][{\'LIVE\' if table == \'trades\' else \'PAPER\'}] CLOSED trade_id={paper_trade_id} "\n'),
    ],
    'backend/app/db/test_paper_trade_squareoff.py': [
        ('\nimport paper_trade_squareoff as SQ\n',
         '\nimport live_rows                                    # ── LIVE_TRADES_TABLE_20261229 ── the real one: no view in this book, so paper_trades is read\nsys.modules["app.db.live_rows"] = live_rows\nimport paper_trade_squareoff as SQ\n'),
    ],
    'backend/app/engine/bb_v3/beacon_manager.py': [
        ('    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, get_conn\nexcept ImportError:\n',
         '    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, get_conn\n    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nexcept ImportError:\n'),
        ('        cur = get_conn().execute(sql, args)\n',
         '        cur = get_conn().execute(on_book(get_conn(), sql), args)   # ── LIVE_TRADES_TABLE_20261229 ── LIVE rows are in `trades`\n'),
    ],
    'backend/app/engine/brk/brk_manager.py': [
        ('    from app.db.sqlite import get_conn\nexcept ImportError as _e:                                  # pure-test only\n',
         '    from app.db.sqlite import get_conn\n    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nexcept ImportError as _e:                                  # pure-test only\n'),
        ('            rows = conn.execute(\n',
         '            rows = conn.execute(on_book(conn,   # ── LIVE_TRADES_TABLE_20261229 ──\n'),
        ('                "FROM paper_trades WHERE strategy_name = ? AND candle_ts >= ?",\n',
         '                "FROM paper_trades WHERE strategy_name = ? AND candle_ts >= ?"),\n'),
    ],
    'backend/app/engine/brk/test_brk_manager.py': [
        ('HERE = Path(__file__).resolve().parent\n_load("app.engine.brk.brk_live_core", HERE / "brk_live_core.py")\n',
         'HERE = Path(__file__).resolve().parent\nsys.modules["app.db"].live_rows = _load("app.db.live_rows", HERE.parents[1] / "db" / "live_rows.py")   # ── LIVE_TRADES_TABLE_20261229 ── the real one\n_load("app.engine.brk.brk_live_core", HERE / "brk_live_core.py")\n'),
    ],
    'backend/app/engine/emc/emc_manager.py': [
        ('    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, get_conn\nexcept ImportError:\n',
         '    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, get_conn\n    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nexcept ImportError:\n'),
        ('            cur = get_conn().execute(\n',
         '            cur = get_conn().execute(on_book(get_conn(),   # ── LIVE_TRADES_TABLE_20261229 ──\n'),
        ('                " AND candle_ts >= ? AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts",\n',
         '                " AND candle_ts >= ? AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts"),\n'),
        ('            return []\n        cur = get_conn().execute(\n            "SELECT paper_trade_id, symbol, token, side, entry_price, qty, lots, trade_mode, sl_price, tp_price,"\n',
         '            return []\n        cur = get_conn().execute(on_book(get_conn(),\n            "SELECT paper_trade_id, symbol, token, side, entry_price, qty, lots, trade_mode, sl_price, tp_price,"\n'),
        ('            " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts", (STRATEGY_ID,))\n',
         '            " AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY candle_ts"), (STRATEGY_ID,))\n'),
    ],
    'backend/app/engine/orb/orb_manager.py': [
        ('                                          close_paper_trade, get_conn)\nexcept ImportError:\n',
         '                                          close_paper_trade, get_conn)\n    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nexcept ImportError:\n'),
        ('            try:\n                cur = get_conn().execute(\n                    "SELECT paper_trade_id, symbol, token, side, entry_price,"\n',
         '            try:\n                cur = get_conn().execute(on_book(get_conn(),   # ── LIVE_TRADES_TABLE_20261229 ──\n                    "SELECT paper_trade_id, symbol, token, side, entry_price,"\n'),
        ('                    " exit_price IS NULL", (STRATEGY_ID,))\n',
         '                    " exit_price IS NULL"), (STRATEGY_ID,))\n'),
        ('                    raise RuntimeError("paper_trades_repo degraded")\n                cur = get_conn().execute(\n                    "SELECT side, COUNT(*) AS n FROM paper_trades"\n',
         '                    raise RuntimeError("paper_trades_repo degraded")\n                cur = get_conn().execute(on_book(get_conn(),\n                    "SELECT side, COUNT(*) AS n FROM paper_trades"\n'),
        ('                    " AND exit_price IS NOT NULL GROUP BY side",\n',
         '                    " AND exit_price IS NOT NULL GROUP BY side"),\n'),
    ],
    'backend/app/engine/orb/parity_orb.py': [
        ('    from app.backtest.orb.backtest_orb_runner import run_orb_backtest\n    import sqlite3\n',
         '    from app.backtest.orb.backtest_orb_runner import run_orb_backtest\n    from app.db.live_rows import on_book\n    import sqlite3\n'),
        ('        rows = conn.execute(\n',
         '        rows = conn.execute(on_book(conn,   # ── LIVE_TRADES_TABLE_20261229 ──\n'),
        ('            " ORDER BY candle_ts", (d,)).fetchall()\n',
         '            " ORDER BY candle_ts"), (d,)).fetchall()\n'),
    ],
    'backend/app/engine/snx_v1/sphinx_manager.py': [
        ('    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, grow_open_trade, get_conn\nexcept ImportError:\n',
         '    from app.db.paper_trades_repo import insert_paper_trade, close_paper_trade, grow_open_trade, get_conn\n    from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\nexcept ImportError:\n'),
        ('        cur = get_conn().execute(sql, args)\n',
         '        cur = get_conn().execute(on_book(get_conn(), sql), args)   # ── LIVE_TRADES_TABLE_20261229 ── LIVE rows are in `trades`\n'),
    ],
    'backend/app/engine/snx_v1/test_sphinx_engine.py': [
        ('        got = {r["paper_trade_id"]: (r["qty"], r["lots"], r["entry_price"], r["sl_price"], r["pnl_value"]) for r in map(dict, app_conn().execute("SELECT * FROM paper_trades WHERE candle_ts=?", (at(D3, "10:00"),)))}\n',
         '        got = {r["paper_trade_id"]: (r["qty"], r["lots"], r["entry_price"], r["sl_price"], r["pnl_value"]) for r in map(dict, app_conn().execute("SELECT * FROM trade_book WHERE candle_ts=?", (at(D3, "10:00"),)))}\n'),
    ],
    'backend/app/execution/kill_check.py': [
        ('        rows = get_conn().execute("SELECT symbol, trade_class FROM paper_trades WHERE strategy_name = ? AND state = \'OPEN\' AND trade_mode = \'LIVE\'", (sid,)).fetchall()\n',
         '        from app.db.live_rows import on_book    # ── LIVE_TRADES_TABLE_20261229 ──\n        rows = get_conn().execute(on_book(get_conn(), "SELECT symbol, trade_class FROM paper_trades WHERE strategy_name = ? AND state = \'OPEN\' AND trade_mode = \'LIVE\'"), (sid,)).fetchall()\n'),
    ],
    'backend/app/jobs/brk_live_eod.py': [
        ('    try:\n        from app.db.sqlite import get_conn\n',
         '    try:\n        from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n        from app.db.sqlite import get_conn\n'),
        ('        rows = conn.execute(\n',
         '        rows = conn.execute(on_book(conn,\n'),
        ('            "AND candle_ts >= ?", (day0,)).fetchall()\n',
         '            "AND candle_ts >= ?"), (day0,)).fetchall()\n'),
    ],
    'backend/app/jobs/eod_safety.py': [
        ('from app.event_bus.audit_logger import write_audit_log\nfrom app.db.paper_trade_squareoff import OVERNIGHT_EXEMPT_STRATEGIES\n',
         'from app.event_bus.audit_logger import write_audit_log\nfrom app.db.live_rows import book   # ── LIVE_TRADES_TABLE_20261229 ──\nfrom app.db.paper_trade_squareoff import OVERNIGHT_EXEMPT_STRATEGIES\n'),
        ('        FROM paper_trades\n',
         '        FROM {book(conn)}\n'),
    ],
    'backend/app/services/still_working.py': [
        ('        return get_conn().execute("SELECT 1 FROM paper_trades WHERE strategy_name=\'SNX_V1\' AND exit_price IS NULL AND UPPER(trade_mode)=\'LIVE\'"\n                                  " AND trade_class IN (\'weekend\',\'evening\') LIMIT 1").fetchone() is not None\n',
         '        from app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n        return get_conn().execute(on_book(get_conn(), "SELECT 1 FROM paper_trades WHERE strategy_name=\'SNX_V1\' AND exit_price IS NULL AND UPPER(trade_mode)=\'LIVE\'"\n                                  " AND trade_class IN (\'weekend\',\'evening\') LIMIT 1")).fetchone() is not None\n'),
    ],
    'backend/app/slippage/slip_resolve.py': [
        ('            role = _role(sid, r.get(c_role) if c_role else None, short)\n',
         '            role = _role(sid, r.get(c_role) if c_role and r.get("lots") is None else None, short)   # ── LIVE_TRADES_TABLE_20261229 ── lots is kept only by the strategies that buy one option: no hedge\n'),
    ],
    'backend/app/trust/trust_live.py': [
        ('from typing import Dict, List, Optional, Tuple\n\n',
         'from typing import Dict, List, Optional, Tuple\n\nfrom app.db.live_rows import on_book   # ── LIVE_TRADES_TABLE_20261229 ──\n\n'),
        ('                    continue                               # their own tables below\n                if str(r["state"] or "").upper() != "CLOSED" or not r["exit_time"]:\n',
         '                    continue                               # their own tables below\n                if sid in PRICE_ONLY:                      # ── LIVE_TRADES_TABLE_20261229 ── below, with the ones stored the old way\n                    continue\n                if str(r["state"] or "").upper() != "CLOSED" or not r["exit_time"]:\n'),
        ('            for r in c.execute("SELECT * FROM paper_trades WHERE upper(trade_mode)=\'LIVE\' AND strategy_name IN (?,?) "\n                               "AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY entry_time, rowid", PRICE_ONLY):\n',
         '            for r in c.execute(on_book(c, "SELECT * FROM paper_trades WHERE upper(trade_mode)=\'LIVE\' AND strategy_name IN (?,?) "   # ── LIVE_TRADES_TABLE_20261229 ──\n                                          "AND paper_trade_id NOT LIKE \'SHD:%\' ORDER BY entry_time, paper_trade_id"), PRICE_ONLY):\n'),
    ],
}
NEW = {
    'backend/app/db/live_rows.py': '# backend/app/db/live_rows.py\n#\n# ── LIVE_TRADES_TABLE_20261229 ── (TD-408) every LIVE trade is written to `trades`. Until 28 Dec 2026 Breaker, Outrider, Ember and Sphinx\n# wrote theirs to `paper_trades` with trade_mode=\'LIVE\', because `trades` had no place for what they keep: candle time, side, lots, and the\n# charges and net result of the close. `trades` has these columns now (all may be empty: the strategies that wrote there before leave them so).\n#\n#   * paper_trades_repo sends a LIVE trade here and finds it again by its id: the strategies call the same functions as before.\n#   * the view `trade_book` shows paper_trades and these LIVE rows as one table with paper_trades\' columns. Whoever reads "the trades of my\n#     strategy, paper or LIVE" reads book(conn). The rows of the other strategies in `trades` (lots is empty) are not in it.\n#   * a LIVE trade stored before this change stays in paper_trades and is found, closed and shown as before.\n#\n# One switch for all of it: the view is there. A database without it (the upgrade failed, or a hand-made one of a suite) works as before.\n\nimport time\n\nfrom app.event_bus.audit_logger import write_audit_log\n\nFENCE = "LIVE_TRADES_TABLE_20261229"\nVIEW = "trade_book"\n\n_NEW = (("side", "TEXT"), ("candle_ts", "INTEGER"), ("rr", "REAL"), ("lots", "INTEGER"), ("lot_size", "INTEGER"),\n        ("pnl_points", "REAL"), ("pnl_value", "REAL"), ("brokerage", "REAL"), ("stt", "REAL"), ("exchange_charges", "REAL"),\n        ("sebi_charges", "REAL"), ("stamp_duty", "REAL"), ("gst", "REAL"), ("total_charges", "REAL"), ("net_pnl", "REAL"))\n\n_COLS = ("paper_trade_id", "strategy_name", "trade_mode", "symbol", "token", "side", "entry_time", "entry_price", "candle_ts",\n         "sl_price", "tp_price", "rr", "lots", "lot_size", "qty", "exit_time", "exit_price", "exit_reason", "pnl_points", "pnl_value",\n         "brokerage", "stt", "exchange_charges", "sebi_charges", "stamp_duty", "gst", "total_charges", "net_pnl", "state", "created_at",\n         "trade_direction", "group_id", "trade_class")\n_FROM_TRADES = {"paper_trade_id": "trade_id", "strategy_name": "strategy_id", "trade_mode": "\'LIVE\'",\n                "state": "CASE WHEN exit_time IS NULL THEN \'OPEN\' ELSE \'CLOSED\' END"}\n_BOTH = (f"SELECT {\', \'.join(_COLS)} FROM paper_trades UNION ALL SELECT "\n         + ", ".join(f"{_FROM_TRADES[c]} AS {c}" if c in _FROM_TRADES else c for c in _COLS)\n         + " FROM trades WHERE lots IS NOT NULL")\nVIEW_SQL = f"CREATE VIEW {VIEW} AS {_BOTH}"\n\n# The two rules of `trades` that these rows need differently: the rest of one buy order may still join an OPEN trade (grow_open_trade),\n# and an option may end at 0. For every other row they are word for word the old ones.\n_TRIGGERS = {\n    "lock_entry_fields": """CREATE TRIGGER lock_entry_fields\nBEFORE UPDATE ON trades\nFOR EACH ROW\nWHEN\n    (OLD.state != \'BUY_PLACED\' AND OLD.entry_price != NEW.entry_price)\n    OR (OLD.qty != NEW.qty AND (OLD.lots IS NULL OR OLD.state != \'BUY_PLACED\'))\n    OR OLD.buy_order_id != NEW.buy_order_id\nBEGIN\n    SELECT RAISE(ABORT, \'Entry fields are immutable\');\nEND""",\n    "validate_exit_price": """CREATE TRIGGER validate_exit_price\nBEFORE UPDATE ON trades\nFOR EACH ROW\nWHEN NEW.exit_price IS NOT NULL\nAND  (NEW.exit_price < 0 OR (NEW.exit_price = 0 AND OLD.lots IS NULL))\nBEGIN\n    SELECT RAISE(ABORT, \'Invalid exit price\');\nEND""",\n}\n\n\ndef _sql(conn, name):\n    r = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()\n    return r[0] if r else None\n\n\ndef ready(conn) -> bool:\n    try:\n        return _sql(conn, VIEW) is not None\n    except Exception:\n        return False\n\n\ndef book(conn) -> str:\n    """The table to read a strategy\'s own trades from, paper and LIVE."""\n    if ready(conn):\n        return VIEW\n    try:                                                   # a copy of the two tables without the view (the slippage report\'s export)\n        if {c for c, _ in _NEW} <= {r[1] for r in conn.execute("PRAGMA table_info(trades)")}:\n            return f"({_BOTH})"\n    except Exception:\n        pass\n    return "paper_trades"\n\n\ndef on_book(conn, sql: str) -> str:\n    """A statement that reads "FROM paper_trades", asked of both tables."""\n    return sql.replace("FROM paper_trades", "FROM " + book(conn))\n\n\ndef ensure(conn) -> bool:\n    """At every start, after the migrations: columns, rules, view. Together or not at all; changes nothing when all is there."""\n    try:\n        if not (_sql(conn, "trades") and _sql(conn, "paper_trades")):\n            return False\n        have = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}\n        cols = [(c, t) for c, t in _NEW if c not in have]\n        trig = [n for n, s in _TRIGGERS.items() if _sql(conn, n) != s]\n        if not cols and not trig and _sql(conn, VIEW) == VIEW_SQL:\n            return True\n        conn.commit()\n        conn.execute("BEGIN IMMEDIATE")\n        try:\n            conn.execute(f"DROP VIEW IF EXISTS {VIEW}")\n            for c, t in cols:\n                conn.execute(f"ALTER TABLE trades ADD COLUMN {c} {t}")\n            for n in trig:\n                conn.execute(f"DROP TRIGGER IF EXISTS {n}")\n                conn.execute(_TRIGGERS[n])\n            conn.execute(VIEW_SQL)\n            conn.execute(f"SELECT * FROM {VIEW} LIMIT 1").fetchall()\n            conn.execute("COMMIT")\n        except Exception:\n            conn.execute("ROLLBACK")\n            raise\n        write_audit_log(f"[DB][LIVE_ROWS] trades can hold every LIVE trade now ({len(cols)} columns, {len(trig)} rules, view {VIEW})")\n        return True\n    except Exception as e:\n        write_audit_log(f"[DB][LIVE_ROWS][ERROR] not prepared, LIVE trades go where they went before: {e!r}")\n        return False\n\n\ndef drop_view(conn) -> None:\n    """Before a migration that is new to this database: one that renames or rebuilds a table fails while a view reads it."""\n    conn.execute(f"DROP VIEW IF EXISTS {VIEW}")\n    conn.commit()\n\n\ndef where(conn, row_id: str):\n    """(table, id column, test for open) of a trade stored through paper_trades_repo."""\n    if ready(conn) and conn.execute("SELECT 1 FROM trades WHERE trade_id = ? AND lots IS NOT NULL", (row_id,)).fetchone():\n        return "trades", "trade_id", "exit_time IS NULL"\n    return "paper_trades", "paper_trade_id", "state = \'OPEN\'"\n\n\ndef insert(conn, k: dict) -> bool:\n    """A new LIVE trade into `trades`. False = not possible here, the caller stores it the old way: a real position is never left out."""\n    if not ready(conn):\n        return False\n    try:\n        now = int(time.time())\n        row = {"trade_id": k["paper_trade_id"], "strategy_id": k["strategy_name"], "slot": f"{k[\'strategy_name\']}:{k[\'paper_trade_id\']}",\n               "symbol": k["symbol"], "token": int(k["token"] or 0), "entry_time": now, "entry_price": k["entry_price"], "qty": k["qty"],\n               "buy_order_id": "", "sl_price": k["sl_price"], "tp_price": k["tp_price"], "tp_mode": "MANUAL", "state": "BUY_PLACED",\n               "created_at": now, "trade_direction": k["trade_direction"], "group_id": k["group_id"], "trade_class": k["trade_class"],\n               "side": k["side"], "candle_ts": k["candle_ts"], "rr": k["rr"], "lots": int(k["lots"]), "lot_size": k["lot_size"]}\n        conn.execute(f"INSERT INTO trades ({\', \'.join(row)}) VALUES ({\', \'.join(\'?\' * len(row))})", list(row.values()))\n        conn.commit()\n        return True\n    except Exception as e:\n        write_audit_log(f"[DB][LIVE_ROWS][ERROR] {k.get(\'strategy_name\')} {k.get(\'symbol\')}: not stored in trades ({e!r}), stored the old way")\n        return False\n',
    'backend/app/db/test_live_rows.py': '#!/usr/bin/env python3\n# backend/app/db/test_live_rows.py — LIVE_TRADES_TABLE_20261229 (TD-408)\n# Every LIVE trade is written to `trades`. The app\'s own database code on a real file in a throw-away HOME, nothing faked.\n# Run: python3 scripts/run_suites.py backend/app/db/test_live_rows.py\nimport os\nimport sqlite3\nimport sys\nimport tempfile\nimport time\n\nHOME = tempfile.mkdtemp(prefix="live_rows_")\nos.environ["HOME"] = HOME\nsys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))\n\nfrom app.db import live_rows as LR                                             # noqa: E402\nfrom app.db import paper_trades_repo as PR                                     # noqa: E402\nfrom app.db import trades_repo as TR                                           # noqa: E402\nfrom app.db.migrations import runner as RN                                     # noqa: E402\nfrom app.db.sqlite import DB_PATH, get_conn                                    # noqa: E402\n\nassert str(DB_PATH).startswith(HOME), "never the real database"\nFAILS = []\n\n\ndef check(tc, what, ok, got=""):\n    print(("PASS " if ok else "FAIL ") + f"{tc} {what}" + ("" if ok else f"  -> {got!r}"))\n    if not ok:\n        FAILS.append(tc)\n\n\ndef one(sql, *a):\n    return get_conn().execute(sql, a).fetchone()\n\n\ndef raises(sql, *a):\n    try:\n        get_conn().execute(sql, a)\n        return ""\n    except Exception as e:\n        return str(e)\n\n\ndef buy(i, sid="SNX_V1", mode="LIVE", sym="SENSEX26DEC85000CE", px=100.0, lots=2, size=20, cls="morning"):\n    PR.insert_paper_trade(paper_trade_id=i, strategy_name=sid, trade_mode=mode, symbol=sym, token=7, side=sym[-2:], entry_price=px, candle_ts=int(time.time()) - 60,\n                          sl_price=50.0, tp_price=200.0, rr=0.0, lots=lots, lot_size=size, qty=lots * size, trade_direction="LONG", group_id=None, trade_class=cls)\n\n\n# an install of 28 Dec 2026: every migration ran, the old rules of `trades`, a LIVE trade in the paper table, a LIVE condor leg in trades\nkeep, LR.ensure = LR.ensure, (lambda conn: False)\nRN.run_migrations(get_conn())\nLR.ensure = keep\nold_rules = {r[0]: r[1] for r in get_conn().execute("SELECT name, sql FROM sqlite_master WHERE type=\'trigger\'")}\nbuy("old-open")\nTR.insert_trade(trade_id="ic1", strategy_id="IC_V4", slot="IC_V4:L1", symbol="NIFTY26DEC26000CE", token=1, entry_price=50.0, qty=65, buy_order_id="o1",\n                sl_price=0, tp_price=0, tp_mode="MANUAL", trade_direction="SHORT", group_id="g", trade_class="L1")\ncheck("TC-LTAB-0001a", "before the upgrade a LIVE trade is stored the old way", one("SELECT COUNT(*) FROM paper_trades WHERE trade_mode=\'LIVE\'")[0] == 1)\n\nRN.run_migrations(get_conn())\ncols = {r[1] for r in get_conn().execute("PRAGMA table_info(trades)")}\ncheck("TC-LTAB-0001", "the start of the new version adds the columns and the view, and keeps every row",\n      LR.ready(get_conn()) and {"candle_ts", "lots", "net_pnl"} <= cols and one("SELECT COUNT(*) FROM trades")[0] == 1 and one("SELECT entry_price, qty FROM trades")[:] == (50.0, 65), cols)\nv = one("PRAGMA schema_version")[0]\nRN.run_migrations(get_conn())\ncheck("TC-LTAB-0002", "a second start changes nothing", one("PRAGMA schema_version")[0] == v, (v, one("PRAGMA schema_version")[0]))\ncheck("TC-LTAB-0003", "the view has the columns of paper_trades, all of them",\n      {r[1] for r in get_conn().execute("PRAGMA table_info(paper_trades)")} == {r[1] for r in get_conn().execute("PRAGMA table_info(trade_book)")})\n\nbuy("s1")\nbuy("p1", mode="PAPER")\nr = one("SELECT * FROM trades WHERE trade_id=\'s1\'")\ncheck("TC-LTAB-0004", "a LIVE trade is written to trades, with its candle, side and lots, and not to paper_trades",\n      r is not None and (r["strategy_id"], r["side"], r["lots"], r["qty"], r["exit_time"]) == ("SNX_V1", "CE", 2, 40, None)\n      and one("SELECT COUNT(*) FROM paper_trades WHERE paper_trade_id=\'s1\'")[0] == 0, dict(r) if r else None)\ncheck("TC-LTAB-0005", "a PAPER trade stays in paper_trades", one("SELECT COUNT(*) FROM paper_trades WHERE paper_trade_id=\'p1\'")[0] == 1\n      and one("SELECT COUNT(*) FROM trades WHERE trade_id=\'p1\'")[0] == 0)\nb = {x["paper_trade_id"]: x["trade_mode"] + " " + x["state"] for x in get_conn().execute("SELECT * FROM trade_book")}\ncheck("TC-LTAB-0006", "the strategy sees its paper, LIVE and older LIVE trades in one list, the condor\'s leg is not in it",\n      b == {"old-open": "LIVE OPEN", "s1": "LIVE OPEN", "p1": "PAPER OPEN"}, b)\nbuy("s1b", sym="SENSEX26DEC85000CE")\ncheck("TC-LTAB-0007", "two open parts of one buy can stand side by side", one("SELECT COUNT(*) FROM trades WHERE strategy_id=\'SNX_V1\' AND exit_time IS NULL")[0] == 2)\n\nPR.grow_open_trade("s1", qty=60, lots=3, entry_price=102.5, sl_price=51.25, tp_price=205.0)\nr = one("SELECT * FROM trades WHERE trade_id=\'s1\'")\ncheck("TC-LTAB-0008", "the rest of an order joins the open trade: units, average price, stop and target", (r["qty"], r["lots"], r["entry_price"], r["sl_price"], r["tp_price"]) == (60, 3, 102.5, 51.25, 205.0), dict(r))\ncheck("TC-LTAB-0009", "the quantity of any other strategy\'s LIVE leg still cannot be changed", "immutable" in raises("UPDATE trades SET qty=130 WHERE trade_id=\'ic1\'"))\n\nPR.close_paper_trade(paper_trade_id="s1", exit_price=120.0, exit_reason="TARGET")\nr = one("SELECT * FROM trades WHERE trade_id=\'s1\'")\nfrom app.trading.zerodha_charges_calc import calculate_option_charges          # noqa: E402\nfrom app.utils.fo_exchange import charge_kw                                    # noqa: E402\nch = calculate_option_charges(entry_price=102.5, exit_price=120.0, qty=60, direction="LONG", **charge_kw("SENSEX26DEC85000CE")).total_charges\ncheck("TC-LTAB-0010", "closed: price, reason, result and the charges of its own exchange", r["state"] == "CLOSED" and r["exit_reason"] == "TARGET" and abs(r["pnl_value"] - 1050) < 1e-6\n      and abs(r["total_charges"] - ch) < 1e-6 and abs(r["net_pnl"] - (1050 - ch)) < 1e-6, dict(r))\nPR.close_paper_trade(paper_trade_id="s1", exit_price=1.0, exit_reason="AGAIN")\ncheck("TC-LTAB-0011", "a second close changes nothing", one("SELECT exit_price, exit_reason FROM trades WHERE trade_id=\'s1\'")[:] == (120.0, "TARGET"))\nPR.close_paper_trade(paper_trade_id="s1b", exit_price=0.0, exit_reason="EXPIRED")\ncheck("TC-LTAB-0012", "an option that ended at 0 can be closed; a condor\'s leg at 0 is refused as before",\n      one("SELECT exit_price, state FROM trades WHERE trade_id=\'s1b\'")[:] == (0.0, "CLOSED") and "Invalid exit" in raises("UPDATE trades SET exit_price=0, exit_time=1 WHERE trade_id=\'ic1\'"))\nPR.close_paper_trade(paper_trade_id="old-open", exit_price=110.0, exit_reason="EOD")\ncheck("TC-LTAB-0013", "a LIVE trade that was open during the update is closed where it is", one("SELECT state, exit_price FROM paper_trades WHERE paper_trade_id=\'old-open\'")[:] == ("CLOSED", 110.0))\ncheck("TC-LTAB-0014", "a trade is found by its id in both tables", PR.get_paper_trade_by_id("s1")["net_pnl"] == one("SELECT net_pnl FROM trades WHERE trade_id=\'s1\'")[0] and PR.get_paper_trade_by_id("p1")["trade_mode"] == "PAPER")\ncheck("TC-LTAB-0015", "the other strategies\' close is as before", TR.close_trade(trade_id="ic1", exit_price=40.0, exit_order_id="x", exit_reason="TP") is True and one("SELECT net_pnl FROM trades WHERE trade_id=\'ic1\'")[0] is None)\n\n# the pages: each LIVE trade once, never as paper\nfrom app.api import closed_recent_routes as CR, telegram_api as TA, telegram_summary_data as TS, trade_history_routes as TH   # noqa: E402\nTH.DB_PATH = DB_PATH\nCR._db_path = lambda: str(DB_PATH)\nh = [t["trade_id"] for t in TH._query_trades(None, None, None)]\ncheck("TC-LTAB-0016", "Analytics lists every LIVE trade once and no paper trade", sorted(h) == ["ic1", "old-open", "s1", "s1b"], h)\nt = next(x for x in TH._query_trades(None, None, "SNX_V1") if x["trade_id"] == "s1")\ncheck("TC-LTAB-0017", "in the shape the page knows", (t["slot"], t["state"], t["pnl_value"], t["qty"]) == ("SNX", "CLOSED", 1050.0, 60), t)\nw = []\nlegs = {l["id"]: l for l in CR._legs("SNX_V1", w)}\ncheck("TC-LTAB-0018", "the strategy\'s panel and the Dashboard: once each, with leg, lots and net result", set(legs) == {"LIVE:old-open", "LIVE:s1", "LIVE:s1b", "PAPER:p1"}\n      and legs["LIVE:s1"]["leg"] == "morning" and legs["LIVE:s1"]["lots"] == 3 and abs(legs["LIVE:s1"]["net"] - (1050 - ch)) < 1e-6 and not w, (legs, w))\nic = [l for l in CR._legs("IC_V4", [])]\ncheck("TC-LTAB-0019", "a condor\'s leg keeps its name there", [l["leg"] for l in ic] == ["IC_V4:L1"], ic)\ns = TA._query_today_live_summary()\ncheck("TC-LTAB-0020", "Telegram\'s day summary counts them once", s["by_strategy"]["SNX_V1"]["count"] == 3 and "SNX_V1" not in TA._query_today_paper_summary()["by_strategy"], s)\nbuy("s2")\no = TA._query_open_live_positions() + TA._query_open_live_paper_table()\ncheck("TC-LTAB-0021", "and an open one once", [x["strategy_id"] for x in o] == ["SNX_V1"], o)\nrows = {x.strategy_id if hasattr(x, "strategy_id") else str(x): x for x in TS._live_rows()}\ncheck("TC-LTAB-0022", "the evening card can be made from them", len(rows) >= 1, rows)\n\nfrom app.execution.strategy_executor import open_live_rows                     # noqa: E402\nfrom app.strategy import off_gate                                              # noqa: E402\ncheck("TC-LTAB-0023", "KILL and the account switch see one open LIVE trade", open_live_rows("SNX_V1", str(DB_PATH)) == 1, open_live_rows("SNX_V1", str(DB_PATH)))\ncheck("TC-LTAB-0024", "a strategy on OFF does not rest while it is open", off_gate.open_trades("SNX_V1") == 2, off_gate.open_trades("SNX_V1"))\nfrom app.risk import strategy_max_loss_guard as G                              # noqa: E402\ncheck("TC-LTAB-0025", "the daily loss limit of a LIVE strategy counts its closed LIVE trades", abs(G._today_live_pnl("SNX_V1") - (1050 - 4000)) < 1e-6, G._today_live_pnl("SNX_V1"))\n\nbuy("b1", sid="BRK_V1", sym="NIFTY26DEC26000CE", lots=1, size=65, cls="GTT:555")\nfrom app.execution import kill_check as KC                                     # noqa: E402\ncheck("TC-LTAB-0026", "KILL knows the stop order of Breaker\'s trade", KC._own_gtts("BRK_V1") == [("NIFTY26DEC26000CE", "555")], KC._own_gtts("BRK_V1"))\nfrom app.db import paper_trade_squareoff as SQ                                 # noqa: E402\nSQ.square_off_open_paper_trades()\ncheck("TC-LTAB-0027", "the 15:25 sweep reaches Breaker\'s LIVE row as before, and leaves Sphinx\'s", one("SELECT state FROM trades WHERE trade_id=\'b1\'")[0] == "CLOSED"\n      and one("SELECT exit_time FROM trades WHERE trade_id=\'s2\'")[0] is None)\n\n# the paper twin of Paper + Live\nfrom app.risk import execution_modes as EM                                     # noqa: E402\nwas, EM.shadow_active = EM.shadow_active, (lambda sid: True)\nbuy("t1", sid="EMC_V1", sym="NIFTY26DEC26000PE", lots=1, size=65)\ntw = one("SELECT paper_trade_id, state FROM paper_trades WHERE paper_trade_id LIKE \'SHD:%\'")\nPR.close_paper_trade(paper_trade_id="t1", exit_price=111.0, exit_reason="TP")\ncheck("TC-LTAB-0028", "Paper + Live: the LIVE trade in trades, its paper twin in paper_trades, closed together", tw is not None and tw["state"] == "OPEN"\n      and one("SELECT state, exit_price FROM paper_trades WHERE paper_trade_id=?", tw["paper_trade_id"])[:] == ("CLOSED", 111.0) and one("SELECT exit_price FROM trades WHERE trade_id=\'t1\'")[0] == 111.0)\nEM.shadow_active = was\n\n# what may go wrong\nget_conn().execute("DROP VIEW trade_book")\nbuy("f1")\ncheck("TC-LTAB-0029", "without the view a LIVE trade is still stored and read, the old way; the LIVE rows of trades stay readable (a copy of the two tables, as the slippage report\'s export makes)",\n      one("SELECT trade_mode FROM paper_trades WHERE paper_trade_id=\'f1\'")[0] == "LIVE" and LR.book(get_conn()).startswith("(SELECT ")\n      and {"f1", "t1"} <= {r[0] for r in get_conn().execute(f"SELECT paper_trade_id FROM {LR.book(get_conn())}")})\nLR.ensure(get_conn())\nget_conn().execute("CREATE TRIGGER no_insert BEFORE INSERT ON trades BEGIN SELECT RAISE(ABORT, \'disk\'); END")\nbuy("f2")\nget_conn().execute("DROP TRIGGER no_insert")\ncheck("TC-LTAB-0030", "a real position is never left out: trades refuses the row, paper_trades takes it", one("SELECT trade_mode FROM trade_book WHERE paper_trade_id=\'f2\'")[0] == "LIVE"\n      and one("SELECT COUNT(*) FROM trades WHERE trade_id=\'f2\'")[0] == 0)\nreal, RN.MIGRATIONS_DIR = RN.MIGRATIONS_DIR, __import__("pathlib").Path(HOME)\n(RN.MIGRATIONS_DIR / "999_rebuild.sql").write_text("CREATE TABLE p2 AS SELECT * FROM paper_trades; DROP TABLE paper_trades; ALTER TABLE p2 RENAME TO paper_trades;")\nRN.run_migrations(get_conn())\ncheck("TC-LTAB-0031", "a later migration may rebuild a table: the view steps aside and comes back", LR.ready(get_conn()) and one("SELECT COUNT(*) FROM trade_book WHERE paper_trade_id=\'f2\'")[0] == 1)\nRN.MIGRATIONS_DIR = real\nnew = {r[0] for r in get_conn().execute("SELECT name FROM sqlite_master WHERE type=\'trigger\'")}\ncheck("TC-LTAB-0032", "no rule of trades is lost", new == set(old_rules), (new, set(old_rules)))\n\nprint("\\n" + ("all passed" if not FAILS else f"FAILED: {FAILS}"))\nsys.exit(1 if FAILS else 0)\n',
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        from concurrent.futures import ThreadPoolExecutor
        one = lambda s: subprocess.run([sys.executable, rs, s], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(3) as ex: rs_ = list(ex.map(one, TESTS))      # side by side, three at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(s, r) for s, r in zip(TESTS, rs_) if r.returncode or "no such file" in r.stdout.lower()]
    skipped = [s for s, r in zip(TESTS, rs_) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(skipped)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(skipped)}" if skipped else ""))
    if bad:
        for s, r in bad: print(f"--- {s}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: every LIVE trade is written to the table trades from the next start on. Commit the changed files and this script.")
