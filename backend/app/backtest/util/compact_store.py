# backend/app/backtest/util/compact_store.py
# ── COMPACT_CANDLES_20261225 ── the smaller way to keep 1-minute candles.
#
# The usual table `backtest_candles_1m` writes the contract's name, underlying, type,
# strike and expiry into every candle and into three indexes: about 200 bytes a candle,
# most of it repeated text. Here each contract is named once (`bt_contracts`) and a
# candle (`bt_c1m`) keeps only the contract's number, the minute, four prices, volume
# and open interest: about 45 bytes. A VIEW with the old name and the old columns
# stands in for the old table, so every backtest reads exactly what it read before.
#
# Nothing is rounded. A price is kept as whole paise (an integer) only when dividing
# that integer by 100 gives back the very same number; any other price (the 2020 index
# candles have four decimals) is kept as it is.
#
# A database is in one format or the other: a TABLE named backtest_candles_1m (usual)
# or a VIEW of that name (compact). Every function here takes either.
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import time
from typing import Callable, Dict, Iterable, Optional, Sequence

FENCE = "COMPACT_CANDLES_20261225"
NAME = "backtest_candles_1m"
CONTRACTS = "bt_contracts"
GROUPS = "bt_groups"
CANDLES = "bt_c1m"
META_KEY = "compact_candles"
COLS = ("instrument_token", "ts", "underlying", "tradingsymbol", "instrument_type",
        "strike", "expiry", "open", "high", "low", "close", "volume", "oi")
OLD_INDEXES = ("idx_bt1m_sym_ts", "idx_bt1m_under_exp_ts", "idx_bt1m_under_type_ts")
CHUNK = 400_000


class CompactError(Exception):
    """A plain sentence the page can show."""


def _dec(col: str) -> str:
    return f"CASE typeof({col}) WHEN 'integer' THEN {col}/100.0 ELSE {col} END"


def _enc(expr: str) -> str:
    return (f"CASE WHEN CAST(round(({expr})*100) AS INTEGER)/100.0 = ({expr}) "
            f"THEN CAST(round(({expr})*100) AS INTEGER) ELSE ({expr}) END")


def _grp(p: str) -> str:
    return (f"(SELECT grp_id FROM {GROUPS} WHERE underlying={p}underlying AND expiry={p}expiry "
            f"AND instrument_type={p}instrument_type)")


def _cid(p: str) -> str:
    return (f"(SELECT contract_id FROM {CONTRACTS} WHERE instrument_token={p}instrument_token AND "
            f"tradingsymbol={p}tradingsymbol AND strike={p}strike AND grp_id={_grp(p)})")


def _tables_sql(s: str) -> str:
    return f"""
CREATE TABLE IF NOT EXISTS {s}{GROUPS} (
    grp_id          INTEGER PRIMARY KEY,
    underlying      TEXT NOT NULL,
    expiry          TEXT NOT NULL,
    instrument_type TEXT NOT NULL,
    UNIQUE (underlying, expiry, instrument_type)
);
CREATE TABLE IF NOT EXISTS {s}{CONTRACTS} (
    contract_id      INTEGER PRIMARY KEY,
    grp_id           INTEGER NOT NULL,
    instrument_token INTEGER NOT NULL,
    tradingsymbol    TEXT    NOT NULL,
    strike           REAL    NOT NULL,
    UNIQUE (instrument_token, tradingsymbol, strike, grp_id)
);
CREATE INDEX IF NOT EXISTS {s}idx_btc_sym ON {CONTRACTS} (tradingsymbol);
CREATE TABLE IF NOT EXISTS {s}{CANDLES} (
    contract_id INTEGER NOT NULL,
    grp_id      INTEGER NOT NULL,
    ts          INTEGER NOT NULL,
    o, h, l, c,                       -- no declared type: whole paise as an integer, anything else as it came
    volume      INTEGER DEFAULT 0,
    oi          INTEGER DEFAULT 0,
    UNIQUE (contract_id, ts)
);
CREATE INDEX IF NOT EXISTS {s}idx_btc1m_grp_ts ON {CANDLES} (grp_id, ts);
"""


def _view_statements(s: str):
    n = "NEW."
    ensure = f"""
  INSERT INTO {GROUPS} (underlying, expiry, instrument_type)
    SELECT NEW.underlying, NEW.expiry, NEW.instrument_type WHERE {_grp(n)} IS NULL;
  INSERT INTO {CONTRACTS} (grp_id, instrument_token, tradingsymbol, strike)
    SELECT {_grp(n)}, NEW.instrument_token, NEW.tradingsymbol, NEW.strike WHERE {_cid(n)} IS NULL;"""
    return [f"""CREATE VIEW {s}{NAME} AS
  SELECT k.instrument_token AS instrument_token, c.ts AS ts, g.underlying AS underlying,
         k.tradingsymbol AS tradingsymbol, g.instrument_type AS instrument_type,
         k.strike AS strike, g.expiry AS expiry,
         {_dec('c.o')} AS open, {_dec('c.h')} AS high, {_dec('c.l')} AS low, {_dec('c.c')} AS close,
         c.volume AS volume, c.oi AS oi, c.rowid AS rowid
  FROM {CANDLES} c JOIN {CONTRACTS} k ON k.contract_id = c.contract_id JOIN {GROUPS} g ON g.grp_id = c.grp_id""",
            f"""CREATE TRIGGER {s}bt_c1m_ins INSTEAD OF INSERT ON {NAME} BEGIN{ensure}
  INSERT INTO {CANDLES} (contract_id, grp_id, ts, o, h, l, c, volume, oi)
    VALUES ({_cid(n)}, {_grp(n)}, NEW.ts, {_enc('NEW.open')}, {_enc('NEW.high')}, {_enc('NEW.low')}, {_enc('NEW.close')},
            COALESCE(NEW.volume, 0), COALESCE(NEW.oi, 0));   -- a writer that leaves them out gets 0, as the usual table gives
END""",
            f"""CREATE TRIGGER {s}bt_c1m_upd INSTEAD OF UPDATE ON {NAME} BEGIN{ensure}
  UPDATE {CANDLES} SET contract_id = {_cid(n)}, grp_id = {_grp(n)},
    ts = NEW.ts, o = {_enc('NEW.open')}, h = {_enc('NEW.high')}, l = {_enc('NEW.low')}, c = {_enc('NEW.close')},
    volume = NEW.volume, oi = NEW.oi
  WHERE rowid = OLD.rowid;
END""",
            f"""CREATE TRIGGER {s}bt_c1m_del INSTEAD OF DELETE ON {NAME} BEGIN
  DELETE FROM {CANDLES} WHERE rowid = OLD.rowid;
END"""]


# The planner has no way to know that a day is a tiny slice of six years, so it is told:
# fixed figures (SQLite's documented sqlite_stat1) that make "all options of an underlying in a
# time window" or "one expiry in a time window" go by (group, minute) and "one contract" go by
# (contract, minute), as the old indexes did. A group is an underlying, an expiry and a type. They do not depend on the data, so every compact database plans the same way.
_STATS = ((CANDLES, "sqlite_autoindex_bt_c1m_1", "20000000 900 1"),
          (CANDLES, "idx_btc1m_grp_ts", "20000000 20000 1"),
          (CONTRACTS, "sqlite_autoindex_bt_contracts_1", "30000 2 1 1 1"),
          (CONTRACTS, "idx_btc_sym", "30000 1"),
          (GROUPS, "sqlite_autoindex_bt_groups_1", "1000 1000 2 1"))


def _write_stats(conn: sqlite3.Connection, schema: str = "main") -> None:
    s = _pre(schema)
    try:
        conn.execute(f"SELECT 1 FROM {s}sqlite_stat1 LIMIT 1")
    except sqlite3.OperationalError:
        conn.execute(f"ANALYZE {s}{GROUPS}")                 # makes sqlite_stat1 exist
    conn.execute(f"DELETE FROM {s}sqlite_stat1 WHERE tbl IN (?,?,?)", (CANDLES, CONTRACTS, GROUPS))
    conn.executemany(f"INSERT INTO {s}sqlite_stat1 (tbl, idx, stat) VALUES (?,?,?)", _STATS)
    conn.execute(f"ANALYZE {s}sqlite_master")                # load them into this connection


def _pre(schema: str) -> str:
    return "" if schema in ("", "main") else f"{schema}."


def kind(conn: sqlite3.Connection, schema: str = "main") -> Optional[str]:
    """'table' (usual), 'view' (compact) or None (no candles in this database)."""
    row = conn.execute(f"SELECT type FROM {schema}.sqlite_master WHERE name=? AND type IN ('table','view')",
                       (NAME,)).fetchone()
    return row[0] if row else None


def is_compact(conn: sqlite3.Connection, schema: str = "main") -> bool:
    return kind(conn, schema) == "view"


def has_candles(conn: sqlite3.Connection, schema: str = "main") -> bool:
    """True when the database has the candle table in either format."""
    return kind(conn, schema) is not None


def create_compact(conn: sqlite3.Connection, schema: str = "main") -> None:
    """An empty compact store (new databases, tests)."""
    s = _pre(schema)
    conn.executescript(_tables_sql(s))
    if kind(conn, schema) is None:
        for stmt in _view_statements(s):
            conn.execute(stmt)
    _write_stats(conn, schema)
    conn.commit()


_INDEX_ON_CANDLES = re.compile(r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?[\w.]+\s+ON\s+"
                               + NAME + r"\s*\([^;]*\)\s*;", re.I | re.S)


def ensure_schema(conn: sqlite3.Connection, ddl: str, schema: str = "main") -> None:
    """Run a schema script (CREATE TABLE IF NOT EXISTS …, CREATE INDEX IF NOT EXISTS …).
    On a compact database the indexes on the candle table are left out: SQLite refuses an
    index on a view, and the compact store has its own. Everything else runs as written."""
    if is_compact(conn, schema):
        ddl = _INDEX_ON_CANDLES.sub("", ddl)
    conn.executescript(ddl)


def max_rowid(conn: sqlite3.Connection, schema: str = "main") -> int:
    """The highest row number, in a single index step in either format."""
    t = CANDLES if is_compact(conn, schema) else NAME
    return int(conn.execute(f"SELECT COALESCE(MAX(rowid),0) FROM {_pre(schema)}{t}").fetchone()[0])


def count(conn: sqlite3.Connection, schema: str = "main") -> int:
    t = CANDLES if is_compact(conn, schema) else NAME
    return int(conn.execute(f"SELECT COUNT(*) FROM {_pre(schema)}{t}").fetchone()[0])


def encode_price(x):
    """Whole paise when that is exactly the same number, otherwise the number itself."""
    try:
        p = int(round(x * 100))
        return p if p / 100.0 == x else float(x)
    except (TypeError, ValueError, OverflowError):
        return x


def upsert(conn: sqlite3.Connection, plain_sql: str, rows: Iterable[Sequence], *, on_conflict: str = "update",
           schema: str = "main") -> int:
    """Write candle rows (the 13 columns of COLS, in that order).

    Usual format: runs the writer's own statement, unchanged.
    Compact format: SQLite cannot UPSERT a view, so the rows go into the two tables here.
    on_conflict says what the writer's statement does with a candle that is already there
    (same instrument_token and minute): 'update' its prices, volume and open interest,
    'ignore' the new one, or 'replace' the old one. Returns the rows handed in."""
    rows = rows if isinstance(rows, list) else list(rows)
    if not rows:
        return 0
    if not is_compact(conn, schema):
        conn.executemany(plain_sql, rows)
        return len(rows)
    if on_conflict not in ("update", "ignore", "replace"):
        raise ValueError(on_conflict)
    s = _pre(schema)
    grp: Dict[tuple, int] = {}
    ids: Dict[tuple, int] = {}
    key_of = lambda r: (r[0], r[3], r[6], float(r[5]), r[4], r[2])          # noqa: E731
    for r in rows:
        key = key_of(r)
        if key in ids:
            continue
        gk = (r[2], r[6], r[4])
        if gk not in grp:
            got = conn.execute(f"SELECT grp_id FROM {s}{GROUPS} WHERE underlying=? AND expiry=? AND instrument_type=?",
                               gk).fetchone()
            grp[gk] = int(got[0]) if got else int(conn.execute(
                f"INSERT INTO {s}{GROUPS} (underlying, expiry, instrument_type) VALUES (?,?,?)", gk).lastrowid)
        ck = (key[0], key[1], key[3], grp[gk])
        got = conn.execute(f"SELECT contract_id FROM {s}{CONTRACTS} WHERE instrument_token=? AND tradingsymbol=? "
                           "AND strike=? AND grp_id=?", ck).fetchone()
        ids[key] = int(got[0]) if got else int(conn.execute(
            f"INSERT INTO {s}{CONTRACTS} (instrument_token, tradingsymbol, strike, grp_id) VALUES (?,?,?,?)",
            ck).lastrowid)
    # The old key was (instrument_token, minute). A token that names more than one contract
    # (the week-rolling tokens of the Dhan backfill) must still hold one candle a minute.
    tokens = sorted({k[0] for k in ids})
    shared: Dict[int, list] = {}
    for i in range(0, len(tokens), 500):
        part = tokens[i:i + 500]
        for tok, cid in conn.execute(f"SELECT instrument_token, contract_id FROM {s}{CONTRACTS} "
                                     f"WHERE instrument_token IN ({','.join('?' * len(part))})", part):
            shared.setdefault(tok, []).append(cid)
    shared = {t: c for t, c in shared.items() if len(c) > 1}
    out = []
    for r in rows:
        cid = ids[key_of(r)]
        g = grp[(r[2], r[6], r[4])]
        if r[0] in shared:
            others = [c for c in shared[r[0]] if c != cid]
            ph = ",".join("?" * len(others))
            if on_conflict == "ignore":
                if conn.execute(f"SELECT 1 FROM {s}{CANDLES} WHERE ts=? AND contract_id IN ({ph}) LIMIT 1",
                                [r[1], *others]).fetchone():
                    continue
            elif on_conflict == "replace":
                conn.execute(f"DELETE FROM {s}{CANDLES} WHERE ts=? AND contract_id IN ({ph})", [r[1], *others])
            else:   # update: the candle keeps the name it has, as with the usual table
                old = conn.execute(f"SELECT contract_id, grp_id FROM {s}{CANDLES} WHERE ts=? AND contract_id IN ({ph}) LIMIT 1",
                                   [r[1], *others]).fetchone()
                if old:
                    cid, g = int(old[0]), int(old[1])
        out.append((cid, g, r[1], encode_price(r[7]), encode_price(r[8]), encode_price(r[9]), encode_price(r[10]),
                    0 if r[11] is None else r[11], 0 if r[12] is None else r[12]))
    tail = {"update": " ON CONFLICT(contract_id, ts) DO UPDATE SET o=excluded.o, h=excluded.h, l=excluded.l, "
                      "c=excluded.c, volume=excluded.volume, oi=excluded.oi",
            "ignore": " ON CONFLICT(contract_id, ts) DO NOTHING", "replace": ""}[on_conflict]
    verb = "INSERT OR REPLACE" if on_conflict == "replace" else "INSERT"
    conn.executemany(f"{verb} INTO {s}{CANDLES} (contract_id, grp_id, ts, o, h, l, c, volume, oi) "
                     f"VALUES (?,?,?,?,?,?,?,?,?){tail}", out)
    return len(rows)


# ───────────────────────── converting a database ─────────────────────────

def free_gb(path: str) -> float:
    return shutil.disk_usage(os.path.dirname(os.path.abspath(path)) or ".").free / 1e9


_COUNTS: Dict[str, tuple] = {}


def _counted(db_path: str, conn: sqlite3.Connection) -> int:
    """The number of candles. Counting 28 million takes seconds and the page asks every 1.5 s, so the
    figure is kept until the file (or its write-ahead log) changes."""
    def stamp(p):
        try:
            st = os.stat(p)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
    key = (stamp(db_path), stamp(db_path + "-wal"))
    hit = _COUNTS.get(db_path)
    if hit and hit[0] == key:
        return hit[1]
    n = count(conn)
    _COUNTS[db_path] = (key, n)
    return n


def size_report(db_path: str) -> Dict:
    """What the page shows before a conversion: format, size, candles, and the room needed."""
    out = {"db": db_path, "exists": os.path.exists(db_path), "format": None, "size_gb": 0.0, "candles": 0,
           "free_gb": round(free_gb(db_path), 1), "est_after_gb": None, "need_free_gb": None, "enough": True}
    if not out["exists"]:
        return out
    out["size_gb"] = round(os.path.getsize(db_path) / 1e9, 2)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
    try:
        k = kind(conn)
        out["format"] = {"table": "usual", "view": "compact"}.get(k)
        if k:
            out["candles"] = _counted(db_path, conn)
            size, unused = (conn.execute(f"PRAGMA {x}").fetchone()[0] for x in ("page_size", "freelist_count"))
            out["reclaim_gb"] = round(size * unused / 1e9, 1)  # freed room still inside the file
            out["shrink_need_gb"] = round(_shrink_need_gb(conn), 1)
    finally:
        conn.close()
    if out["format"] == "usual":
        candle_gb = out["candles"] * 200 / 1e9                 # measured on 27.7 million real candles: 198 bytes each
        new_gb = out["candles"] * 70 / 1e9                     # measured on the same candles: 69 bytes each
        rest = max(0.0, out["size_gb"] - candle_gb)
        out["est_after_gb"] = round(rest + new_gb, 1)
        # room while it runs: the new copy beside the old one, then one rewrite of the smaller file
        out["need_copy_gb"] = round(new_gb * 1.2 + 1.0, 1)
        out["need_free_gb"] = round(new_gb * 1.2 + (rest + new_gb) * 2.1 + 1.0, 1)
        out["enough"] = out["free_gb"] >= out["need_free_gb"]
    return out


_VERIFY = f"""
SELECT COUNT(*) FROM {NAME} o
JOIN {CANDLES} c ON c.rowid = o.rowid
JOIN {CONTRACTS} k ON k.contract_id = c.contract_id
JOIN {GROUPS} g ON g.grp_id = c.grp_id
WHERE o.rowid > ? AND o.rowid <= ?
  AND k.grp_id = c.grp_id
  AND o.instrument_token = k.instrument_token AND o.underlying = g.underlying AND o.tradingsymbol = k.tradingsymbol
  AND o.instrument_type = g.instrument_type AND o.strike = k.strike AND o.expiry = g.expiry AND o.ts = c.ts
  AND o.open IS {_dec('c.o')} AND o.high IS {_dec('c.h')} AND o.low IS {_dec('c.l')} AND o.close IS {_dec('c.c')}
  AND o.volume IS c.volume AND o.oi IS c.oi
"""

DIRTY = "bt_compact_dirty"
_OTHER_WRITER = ("Something else wrote to this history file while it was being made smaller (a backtest or a "
                 "backfill). Nothing was changed; press the button again when nothing else is running.")
_DROP_NEW = (f"DROP TABLE IF EXISTS {CANDLES}; DROP TABLE IF EXISTS {CONTRACTS}; DROP TABLE IF EXISTS {GROUPS}; "
             + "".join(f"DROP TRIGGER IF EXISTS bt_compact_w{k}; " for k in "iud") + f"DROP TABLE IF EXISTS {DIRTY};")
# While the copy runs, anything else that writes a candle leaves a mark here, so the old table is
# never dropped with a candle the copy does not have. (The marks go with the old table.)
_WATCH = (f"CREATE TABLE IF NOT EXISTS {DIRTY} (n INTEGER); DELETE FROM {DIRTY}; "
          + "".join(f"CREATE TRIGGER bt_compact_w{k} AFTER {verb} ON {NAME} BEGIN INSERT INTO {DIRTY} VALUES (1); END; "
                    for k, verb in (("i", "INSERT"), ("u", "UPDATE"), ("d", "DELETE"))))


def convert(db_path: str, *, progress_cb: Optional[Callable[[Dict], None]] = None,
            cancel_cb: Optional[Callable[[], bool]] = None, vacuum: bool = True) -> Dict:
    """Turn a usual candle database into a compact one, in place.

    1 copy   every candle into the two new tables (the old table is not touched)
    2 check  every candle, value for value, against the old table
    3 swap   only when the check counted every candle: drop the old table, put the view in
    4 shrink rewrite the file so the freed room goes back to the disk
    A stop or a failure before step 3 leaves the database exactly as it was."""
    t0 = time.time()
    say = progress_cb or (lambda p: None)
    stop = cancel_cb or (lambda: False)
    rep = size_report(db_path)
    if not rep["exists"]:
        raise CompactError("There is no history file to make smaller.")
    if rep["format"] == "compact":
        return {"already": True, **rep}
    if rep["format"] is None:
        raise CompactError("This file has no candles in it.")
    if rep["free_gb"] < rep["need_copy_gb"]:
        raise CompactError(f"Not enough room: {rep['free_gb']} GB is free and this needs about {rep['need_copy_gb']} GB "
                           "while it runs. Nothing was changed.")
    conn = sqlite3.connect(db_path, timeout=60, isolation_level=None)
    swapped = False
    try:
        conn.execute("PRAGMA busy_timeout=60000")
        # a half-made copy from a run that was stopped: start clean
        conn.executescript(_DROP_NEW)
        conn.executescript(_tables_sql(""))
        conn.executescript(_WATCH)
        total = conn.execute(f"SELECT COUNT(*) FROM {NAME}").fetchone()[0]
        top = max_rowid(conn)
        say({"phase": "copy", "done": 0, "planned": total})
        done, lo = 0, 0
        while lo < top:
            if stop():
                conn.executescript(_DROP_NEW)
                return {"cancelled": True, **rep}
            hi = lo + CHUNK
            conn.execute("BEGIN IMMEDIATE")
            # the contracts of this piece first (a piece at a time: one pass over the table, no big sort)
            conn.execute(f"INSERT OR IGNORE INTO {GROUPS} (underlying, expiry, instrument_type) SELECT DISTINCT underlying, "
                         f"expiry, instrument_type FROM {NAME} WHERE rowid > ? AND rowid <= ?", (lo, hi))
            on_g = "g.underlying = o.underlying AND g.expiry = o.expiry AND g.instrument_type = o.instrument_type"
            conn.execute(f"INSERT OR IGNORE INTO {CONTRACTS} (grp_id, instrument_token, tradingsymbol, strike) "
                         f"SELECT DISTINCT g.grp_id, o.instrument_token, o.tradingsymbol, o.strike FROM {NAME} o "
                         f"JOIN {GROUPS} g ON {on_g} WHERE o.rowid > ? AND o.rowid <= ?", (lo, hi))
            cur = conn.execute(f"""
                INSERT INTO {CANDLES} (rowid, contract_id, grp_id, ts, o, h, l, c, volume, oi)
                SELECT o.rowid, k.contract_id, g.grp_id, o.ts, {_enc('o.open')}, {_enc('o.high')}, {_enc('o.low')},
                       {_enc('o.close')}, o.volume, o.oi
                FROM {NAME} o
                JOIN {GROUPS} g ON {on_g}
                JOIN {CONTRACTS} k ON k.instrument_token = o.instrument_token AND k.tradingsymbol = o.tradingsymbol
                     AND k.strike = o.strike AND k.grp_id = g.grp_id
                WHERE o.rowid > ? AND o.rowid <= ?""", (lo, hi))
            done += cur.rowcount
            conn.execute("COMMIT")
            lo = hi
            say({"phase": "copy", "done": done, "planned": total})
        same, lo = 0, 0
        say({"phase": "check", "done": 0, "planned": total})
        while lo < top:
            if stop():
                conn.executescript(_DROP_NEW)
                return {"cancelled": True, **rep}
            same += conn.execute(_VERIFY, (lo, lo + CHUNK)).fetchone()[0]
            lo += CHUNK
            say({"phase": "check", "done": same, "planned": total})
        now = conn.execute(f"SELECT COUNT(*) FROM {NAME}").fetchone()[0]
        if not (same == total == now == done):
            wrote = conn.execute(f"SELECT COUNT(*) FROM {DIRTY}").fetchone()[0]
            conn.executescript(_DROP_NEW)
            if wrote:
                raise CompactError(_OTHER_WRITER)
            raise CompactError(f"The check did not pass: {total:,} candles, {done:,} copied, {same:,} identical. "
                               "Nothing was changed; the history is as it was.")
        say({"phase": "swap", "done": total, "planned": total})
        conn.execute("BEGIN IMMEDIATE")
        if (conn.execute(f"SELECT COUNT(*) FROM {DIRTY}").fetchone()[0]
                or conn.execute(f"SELECT COUNT(*) FROM {NAME}").fetchone()[0] != total):
            conn.execute("ROLLBACK")
            conn.executescript(_DROP_NEW)
            raise CompactError(_OTHER_WRITER)
        conn.execute(f"DROP TABLE {NAME}")                      # its indexes and the watch triggers go with it
        conn.execute(f"DROP TABLE IF EXISTS {DIRTY}")
        for stmt in _view_statements(""):
            conn.execute(stmt)
        conn.execute("CREATE TABLE IF NOT EXISTS bt_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT OR REPLACE INTO bt_meta (key, value) VALUES (?, ?)",
                     (META_KEY, f"{FENCE} {time.strftime('%Y-%m-%d %H:%M:%S')} candles={total}"))
        conn.execute("COMMIT")
        swapped = True
        shrunk = False
        room = free_gb(db_path) >= _shrink_need_gb(conn)
        if vacuum and room:
            say({"phase": "shrink", "done": total, "planned": total})
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                shrunk = True
            except sqlite3.Error:
                shrunk = False                                   # the data is safe; the room comes back on a later shrink
        _write_stats(conn)
    except BaseException:
        if not swapped:                                          # anything at all before the swap: put it back as it was
            try:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                conn.executescript(_DROP_NEW)
            except sqlite3.Error:
                pass                                             # the next run starts by clearing the half-made copy
        raise
    finally:
        conn.close()
    after = size_report(db_path)
    return {"converted": True, "candles": total, "before_gb": rep["size_gb"], "after_gb": after["size_gb"],
            "shrunk": shrunk, "seconds": round(time.time() - t0)}


def _shrink_need_gb(conn: sqlite3.Connection) -> float:
    """Room a rewrite needs: twice the pages still in use, and a gigabyte to spare."""
    size, pages, free = (conn.execute(f"PRAGMA {x}").fetchone()[0] for x in ("page_size", "page_count", "freelist_count"))
    return (pages - free) * size * 2.1 / 1e9 + 1.0


def shrink(db_path: str) -> Dict:
    """Give freed room back to the disk (the last step of convert, when it could not run then)."""
    before = os.path.getsize(db_path) / 1e9
    conn = sqlite3.connect(db_path, timeout=60, isolation_level=None)
    try:
        need = _shrink_need_gb(conn)
        if free_gb(db_path) < need:
            raise CompactError(f"Not enough room to do this now: {free_gb(db_path):.1f} GB is free and it needs about "
                               f"{need:.1f} GB while it runs. Nothing was changed.")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    return {"shrunk_only": True, "before_gb": round(before, 2), "after_gb": round(os.path.getsize(db_path) / 1e9, 2)}


# ── COMPACT_EDGES_20261225 ── first / last / how many ──────────────────────
# SQLite answers MIN(ts) or MAX(ts) from one index step on a table, but not through the
# compact view (it would read every candle: 36 s on the main history). These ask the
# groups and the candles' own indexes instead; on the usual format they run the plain
# statement the callers ran before.

def _edge_where(underlying, instrument_type, expiry, g=""):
    w, a = [], []
    for col, val in (("underlying", underlying), ("instrument_type", instrument_type), ("expiry", expiry)):
        if val is not None:
            w.append(f"{g}{col}=?"); a.append(val)
    return w, a


def edge_ts(conn, fn: str, underlying=None, instrument_type=None, expiry=None, min_token=None):
    """MIN or MAX ts of the candles of an underlying / type / expiry (any may be left out),
    optionally only contracts whose token is min_token or higher. None when there are none."""
    fn = "MAX" if str(fn).upper() == "MAX" else "MIN"
    if not is_compact(conn):
        w, a = _edge_where(underlying, instrument_type, expiry)
        if min_token is not None:
            w.append("instrument_token>=?"); a.append(int(min_token))
        return conn.execute(f"SELECT {fn}(ts) FROM {NAME}" + (" WHERE " + " AND ".join(w) if w else ""), a).fetchone()[0]
    w, a = _edge_where(underlying, instrument_type, expiry, "g.")
    if min_token is None:
        sql = (f"SELECT {fn}((SELECT {fn}(c.ts) FROM {CANDLES} c WHERE c.grp_id = g.grp_id)) FROM {GROUPS} g"
               + (" WHERE " + " AND ".join(w) if w else ""))
    else:
        w.append("k.instrument_token>=?"); a.append(int(min_token))
        sql = (f"SELECT {fn}((SELECT {fn}(c.ts) FROM {CANDLES} c WHERE c.contract_id = k.contract_id)) "
               f"FROM {CONTRACTS} k JOIN {GROUPS} g ON g.grp_id = k.grp_id WHERE " + " AND ".join(w))
    return conn.execute(sql, a).fetchone()[0]


def expiries(conn, underlying: str) -> list:
    """The expiry dates an underlying has candles for, in order ('' — spot — left out)."""
    if not is_compact(conn):
        return [r[0] for r in conn.execute(f"SELECT DISTINCT expiry FROM {NAME} WHERE underlying=? "
                                           "AND expiry<>'' ORDER BY expiry", (underlying,))]
    return [r[0] for r in conn.execute(
        f"SELECT DISTINCT g.expiry FROM {GROUPS} g WHERE g.underlying=? AND g.expiry<>'' AND EXISTS "
        f"(SELECT 1 FROM {CANDLES} c WHERE c.grp_id = g.grp_id) ORDER BY g.expiry", (underlying,))]


def max_expiry(conn, underlying: str, below=None):
    """The latest expiry with candles (before `below` when given), or None."""
    if not is_compact(conn):
        if below is None:
            return conn.execute(f"SELECT MAX(expiry) FROM {NAME} WHERE underlying=? AND expiry>''", (underlying,)).fetchone()[0]
        return conn.execute(f"SELECT MAX(expiry) FROM {NAME} WHERE underlying=? AND expiry>'' AND expiry<?",
                            (underlying, below)).fetchone()[0]
    xs = [e for e in expiries(conn, underlying) if below is None or e < below]
    return xs[-1] if xs else None


def span(conn, underlying: str) -> tuple:
    """(first ts, last ts, candles) of an underlying."""
    if not is_compact(conn):
        return tuple(conn.execute(f"SELECT MIN(ts), MAX(ts), COUNT(*) FROM {NAME} WHERE underlying = ?", (underlying,)).fetchone())
    n = conn.execute(f"SELECT COUNT(*) FROM {GROUPS} g JOIN {CANDLES} c ON c.grp_id = g.grp_id WHERE g.underlying = ?",
                     (underlying,)).fetchone()[0]
    return (edge_ts(conn, "MIN", underlying), edge_ts(conn, "MAX", underlying), n)


# ── DAY_SOURCE_20261226 ── how many contracts a day holds
def day_contracts(conn, underlying: str, lo: int, hi: int, min_token=None) -> dict:
    """{'CE': n, 'PE': n}: the option contracts of an underlying with at least one candle in
    [lo, hi), optionally only those whose token is min_token or higher (the downloaded ones).
    Compact: the groups whose expiry is near the day, then their candles' own (grp_id, ts)
    index, so a day costs a few milliseconds however long the history is."""
    out = {"CE": 0, "PE": 0}
    if not is_compact(conn):
        sql = (f"SELECT instrument_type, COUNT(DISTINCT tradingsymbol) FROM {NAME} WHERE underlying=? "
               "AND instrument_type IN ('CE','PE') AND ts>=? AND ts<?")
        a = [underlying, int(lo), int(hi)]
        if min_token is not None:
            sql += " AND instrument_token>=?"; a.append(int(min_token))
        rows = conn.execute(sql + " GROUP BY instrument_type", a).fetchall()
    else:
        from datetime import datetime, timedelta, timezone
        day = datetime.fromtimestamp(int(lo) + 19800, timezone.utc).date()
        a = [underlying, (day - timedelta(days=7)).isoformat(), (day + timedelta(days=100)).isoformat(), int(lo), int(hi)]
        tok = ""
        if min_token is not None:
            tok = " AND k.instrument_token>=?"; a.append(int(min_token))
        rows = conn.execute(
            f"SELECT g.instrument_type, COUNT(DISTINCT c.contract_id) FROM {GROUPS} g "
            f"CROSS JOIN {CANDLES} c ON c.grp_id = g.grp_id CROSS JOIN {CONTRACTS} k ON k.contract_id = c.contract_id "
            "WHERE g.underlying=? AND g.instrument_type IN ('CE','PE') AND g.expiry>=? AND g.expiry<=? "
            f"AND c.ts>=? AND c.ts<?{tok} GROUP BY g.instrument_type", a).fetchall()
    for t, n in rows:
        out[str(t)] = int(n or 0)
    return out


# ───────────────────────── whole-history reads ─────────────────────────
# Through the view these would look up every candle's contract name, which they do not need.

_DAY = "date(c.ts,'unixepoch','+5 hours','+30 minutes')"


def option_days(conn: sqlite3.Connection, underlying: str) -> list:
    """Compact only: the IST dates with at least one CE or PE candle, by index steps alone."""
    days = set()
    for (g,) in conn.execute(f"SELECT grp_id FROM {GROUPS} WHERE underlying=? AND instrument_type IN ('CE','PE')",
                             (underlying,)).fetchall():
        days.update(r[0] for r in conn.execute(
            f"SELECT DISTINCT {_DAY} FROM {CANDLES} c WHERE c.grp_id=?", (g,)))
    return sorted(d for d in days if d)


_DAYS_SQL = ("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') AS d FROM " + NAME +
             " WHERE underlying = ? AND instrument_type IN ('CE','PE') AND ts >= ? AND ts < ? ORDER BY d")


def option_day_rows(cur, underlying: str, lo: int, hi: int) -> list:
    """The IST dates with option candles of an underlying in [lo, hi), one row each, in order: what the
    runners ask before a run. Usual format, or a connection whose candles are a combined view (the
    recorder attached): the runners' own statement. Compact: the same dates from the groups and the
    candles alone, without looking up every candle's contract name."""
    conn = getattr(cur, "connection", cur)
    combined = conn.execute("SELECT 1 FROM sqlite_temp_master WHERE name = ?", (NAME,)).fetchone()
    if combined or not is_compact(conn):
        return cur.execute(_DAYS_SQL, (underlying, lo, hi)).fetchall()
    rows = cur.execute(f"SELECT DISTINCT {_DAY} AS d FROM {GROUPS} g JOIN {CANDLES} c ON c.grp_id = g.grp_id "
                       "WHERE g.underlying = ? AND g.instrument_type IN ('CE','PE') AND c.ts >= ? AND c.ts < ?",
                       (underlying, lo, hi)).fetchall()
    return sorted(rows, key=lambda r: r[0])


def inventory_rows(conn: sqlite3.Connection) -> list:
    """(underlying, kind, candles, days, first ts, last ts) for the data list, in either format."""
    kind_of = "CASE WHEN {t} = 'SPOT' THEN 'SPOT' WHEN {t} IN ('CE','PE') THEN 'OPTIONS' ELSE {t} END"
    if is_compact(conn):
        sql = (f"SELECT g.underlying, {kind_of.format(t='g.instrument_type')} AS kind, COUNT(*), COUNT(DISTINCT {_DAY}), "
               f"MIN(c.ts), MAX(c.ts) FROM {GROUPS} g JOIN {CANDLES} c ON c.grp_id = g.grp_id "
               "GROUP BY g.underlying, kind ORDER BY g.underlying, kind")
    else:
        sql = (f"SELECT underlying, {kind_of.format(t='instrument_type')} AS kind, COUNT(*), "
               "COUNT(DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes')), MIN(ts), MAX(ts) "
               f"FROM {NAME} GROUP BY underlying, kind ORDER BY underlying, kind")
    return conn.execute(sql).fetchall()
