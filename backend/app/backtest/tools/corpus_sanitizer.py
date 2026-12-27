# backend/app/backtest/tools/corpus_sanitizer.py
#
# ── CORPUS_SANITIZER ── self-healing data-quality gate for the 1m corpus.
# ══════════════════════════════════════════════════════════════════════
# WHY THIS EXISTS (2026-08-02 forensics on a 6y TSG run):
#   * NIFTY22D0818750CE printed a FLAT candle (o=h=l=c) of 488.65 between
#     neighbors of 0.75 — a wrong-spot vendor print. Its PE cratered to
#     paise on the same minute (the vendor emitted a coherent snapshot
#     from a phantom spot ~500 pts away, so the pair is parity-consistent
#     — which is exactly why a cross-strike parity check can be FOOLED and
#     the time-series test below is the right detector). One such print
#     manufactured a +₹3.31L phantom day = 7% of the run's entire net.
#   * NIFTY2460623250CE (2024-06-06, election week) carried TWO
#     interleaved price series — the June MONTHLY's candles were ingested
#     under the WEEKLY symbol (the monthly had 0 rows that day). Closes
#     alternate 1.35 → 36.35 → 1.4 minute by minute. That is not
#     repairable row-by-row: the whole symbol-day is a mixture and must
#     be quarantined wholesale (re-ingest from the vendor to restore).
#
# DESIGN:
#   * Runs automatically from CandleSource.__init__ on EVERY machine that
#     runs ANY backtest — the fleet self-heals on next use, nobody types
#     SQL. A meta table stamps (sanitizer_version, rowid watermark):
#     when the version matches and no rows exist past the watermark, the
#     whole call is ONE SELECT (~zero cost). New ingests are scanned
#     incrementally (full days containing any new row, so window context
#     is complete). A version bump forces a one-time full rescan.
#   * QUARANTINE, never destroy: flagged rows move to
#     backtest_candles_1m_quarantine (same columns + reason/version/when)
#     and are deleted from the main table in the same transaction.
#     Reversible, auditable, and re-ingest simply lands fresh rows past
#     the watermark where the next call re-checks them.
#   * FAIL-OPEN: any error rolls back and returns ok=False; the caller
#     (CandleSource) swallows it. A broken sanitizer must never block a
#     backtest — worst case is yesterday's status quo.
#
# RULES (thresholds tuned on the real incident roster — 28 rows, 7 days):
#   R1 FLAT_SPIKE / FLAT_CRATER: an isolated FLAT candle (o=h=l=c) whose
#      close is >5x BOTH neighbors AND >₹20 above them (or the inverse).
#      The flat requirement + both-neighbor + absolute floor keeps
#      legitimate 0.05→0.20 expiry scalps and real crash moves untouched
#      (real moves echo in adjacent candles; these don't).
#   R2 INTERLEAVE ESCALATION: >= 3 R1 flags in one (symbol, day) means
#      the series is a mixture, not a series with bad ticks — quarantine
#      the ENTIRE symbol-day and report it as NEEDS_REINGEST.
#   R3 MOCK_SESSION ── MOCK_DAYS_20261227 ── (DEF-329, TD-377): a Saturday
#      on which the exchange ran a test session with made-up prices (NIFTY
#      7 Aug 2021: 15,580 to 17,887 after a close of 16,238). Strategies that
#      take their days from the index candles (Velvet, Timberwolf) read it as
#      a trading day. All the underlying has on that day goes. A fixed list,
#      not "every weekend": the exchange really traded on eight weekend days
#      since 2020, and two of those have no option candles either. It is
#      looked up on EVERY call, ahead of the stamp (a few ms, an index seek a
#      day), so it needs no full rescan and a later download cannot bring the
#      days back. (corpus/BANKNIFTY.db has nine such Saturdays and a Sensex
#      download may bring some too; Beacon, the only reader, leaves every
#      weekend out by itself. List them here before a strategy takes its days
#      from such a file.)
# ══════════════════════════════════════════════════════════════════════

from __future__ import annotations

import sqlite3
import time
from datetime import datetime
from typing import Dict, Optional
from app.backtest.util import compact_store as _cs   # ── COMPACT_CANDLES_20261225 ──

SANITIZER_VERSION = 1
META_TABLE = "corpus_sanitizer_meta"
QUAR_TABLE = "backtest_candles_1m_quarantine"

RATIO = 5.0          # spike must exceed BOTH neighbors by this factor
ABS_FLOOR = 20.0     # ...and by at least this many rupees
INTERLEAVE_MIN = 3   # R1 flags in one symbol-day that escalate to R2
# ── MOCK_DAYS_20261227 ── R3: (underlying, day) of the exchange's test sessions
MOCK_DAYS = (("NIFTY", "2021-08-07"), ("NIFTY", "2021-11-13"))

_COLS = ("underlying,tradingsymbol,instrument_type,strike,expiry,"
         "ts,open,high,low,close,volume,oi")

_SPIKES_SQL = """
WITH x AS (
  SELECT rowid AS rid, tradingsymbol, ts,
         date(ts,'unixepoch','+5 hours','+30 minutes') AS d,
         open, high, low, close,
         LAG(close)  OVER w AS prev_c,
         LEAD(close) OVER w AS next_c
  FROM backtest_candles_1m
  WHERE instrument_type IN ('CE','PE')
    AND date(ts,'unixepoch','+5 hours','+30 minutes') IN
        (SELECT d FROM scan_days)
  WINDOW w AS (PARTITION BY tradingsymbol,
                            date(ts,'unixepoch','+5 hours','+30 minutes')
               ORDER BY ts)
)
SELECT rid, tradingsymbol, d, ts, close, prev_c, next_c FROM x
WHERE prev_c IS NOT NULL AND next_c IS NOT NULL
  AND open = high AND high = low AND low = close
  AND ( (close > :ratio*prev_c AND close > :ratio*next_c
         AND close - MAX(prev_c, next_c) > :floor)
     OR (:ratio*close < prev_c AND :ratio*close < next_c
         AND MIN(prev_c, next_c) - close > :floor) )
"""


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass


def _ensure_tables(c: sqlite3.Connection) -> None:
    c.execute(f"""CREATE TABLE IF NOT EXISTS {META_TABLE}(
        id INTEGER PRIMARY KEY CHECK (id = 1),
        sanitizer_version INTEGER NOT NULL,
        rowid_watermark INTEGER NOT NULL,
        last_run_ts INTEGER NOT NULL,
        rows_quarantined_total INTEGER NOT NULL DEFAULT 0)""")
    c.execute(f"""CREATE TABLE IF NOT EXISTS {QUAR_TABLE}(
        underlying TEXT, tradingsymbol TEXT, instrument_type TEXT,
        strike REAL, expiry TEXT, ts INTEGER,
        open REAL, high REAL, low REAL, close REAL,
        volume INTEGER, oi INTEGER,
        reason TEXT, sanitizer_version INTEGER, quarantined_at INTEGER)""")


def _take_out_mock_days(conn: sqlite3.Connection, now: int, dry_run: bool) -> int:
    """── MOCK_DAYS_20261227 ── R3. Returns the candles found on the listed days.
    Looks first and writes only when there are any, so a backtest never waits
    here for a download that is writing. Commits by itself: a failure in the
    scan that may follow must not put the days back."""
    where = ("underlying=? AND instrument_type IN ('SPOT','FUT','CE','PE') "
             "AND ts>=? AND ts<?")
    found = []
    for und, day in MOCK_DAYS:
        lo = int(datetime.fromisoformat(day + "T00:00:00+05:30").timestamp())
        a = (und, lo, lo + 86400)
        n = conn.execute(f"SELECT COUNT(*) FROM backtest_candles_1m WHERE {where}",
                         a).fetchone()[0]
        if not n:
            continue
        found.append((f"{und} {day}", n))
        if not dry_run:
            conn.execute(
                f"INSERT INTO {QUAR_TABLE}({_COLS},reason,sanitizer_version,"
                f"quarantined_at) SELECT {_COLS},'MOCK_SESSION',?,? "
                f"FROM backtest_candles_1m WHERE {where}",
                (SANITIZER_VERSION, now, *a))
            conn.execute(f"DELETE FROM backtest_candles_1m WHERE {where}", a)
    total = sum(n for _d, n in found)
    if found and not dry_run:
        # the watermark follows when these were the newest rows (freed rowids
        # are used again, see the stamp below)
        conn.execute(f"UPDATE {META_TABLE} SET rows_quarantined_total="
                     "rows_quarantined_total+?, rowid_watermark="
                     "MIN(rowid_watermark, ?)", (total, _cs.max_rowid(conn)))
        conn.commit()
        _audit("[CORPUS_SANITIZER] exchange test sessions taken out of the "
               "history: " + ", ".join(f"{d} ({n} candles)" for d, n in found))
    return total


def ensure_corpus_sane(db_path: str, *, dry_run: bool = False) -> Dict:
    """Idempotent, version-stamped corpus check. Cheap no-op when the DB is
    already stamped at SANITIZER_VERSION with no rows past the watermark.
    Returns a report dict; never raises (ok=False on internal failure)."""
    t0 = time.time()
    report: Dict = {"ok": True, "scanned_days": 0, "flagged_rows": 0,
                    "quarantined_rows": 0, "reingest_symbol_days": [],
                    "dry_run": dry_run, "elapsed_ms": 0}
    conn: Optional[sqlite3.Connection] = None
    try:
        if sqlite3.sqlite_version_info < (3, 25, 0):
            report.update(ok=False, reason="sqlite<3.25 (no window functions)")
            return report
        conn = sqlite3.connect(db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        # main table may not exist yet on a fresh install — nothing to do
        if not _cs.has_candles(conn):
            report["reason"] = "no corpus table"
            return report
        _ensure_tables(c)
        mock = _take_out_mock_days(conn, int(t0), dry_run)   # ── MOCK_DAYS_20261227 ──
        report["quarantined_rows"] = mock
        meta = c.execute(f"SELECT * FROM {META_TABLE} WHERE id=1").fetchone()
        max_rid = _cs.max_rowid(conn)

        if meta is not None and meta["sanitizer_version"] == SANITIZER_VERSION \
                and meta["rowid_watermark"] >= max_rid:
            report["reason"] = "already sane (stamped)"
            return report          # ── the every-run fast path: one SELECT ──

        # scan scope: full rescan on version change / first run; otherwise
        # only the DAYS containing rows beyond the watermark (full days, so
        # LAG/LEAD windows have complete context).
        wm = meta["rowid_watermark"] if (
            meta is not None and
            meta["sanitizer_version"] == SANITIZER_VERSION) else 0
        c.execute("DROP TABLE IF EXISTS temp.scan_days")
        c.execute("""CREATE TEMP TABLE scan_days AS
                     SELECT DISTINCT
                            date(ts,'unixepoch','+5 hours','+30 minutes') AS d
                     FROM backtest_candles_1m WHERE rowid > ?""", (wm,))
        report["scanned_days"] = c.execute(
            "SELECT COUNT(*) FROM scan_days").fetchone()[0]

        flagged = c.execute(_SPIKES_SQL,
                            {"ratio": RATIO, "floor": ABS_FLOOR}).fetchall()
        report["flagged_rows"] = len(flagged)

        # R2: symbol-days with too many flags are mixtures → whole-day
        by_symday: Dict = {}
        for r in flagged:
            by_symday.setdefault((r["tradingsymbol"], r["d"]), []).append(r)
        reingest = sorted(k for k, v in by_symday.items()
                          if len(v) >= INTERLEAVE_MIN)
        report["reingest_symbol_days"] = [f"{s} {d}" for s, d in reingest]
        r1_rids = [r["rid"] for k, v in by_symday.items()
                   if len(v) < INTERLEAVE_MIN for r in v]

        if dry_run:
            report["quarantined_rows"] += len(r1_rids) + sum(
                c.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE "
                          "tradingsymbol=? AND date(ts,'unixepoch',"
                          "'+5 hours','+30 minutes')=?", (s, d)).fetchone()[0]
                for s, d in reingest)
            conn.rollback()
            return report

        cols = _COLS
        moved = 0
        # R1 singles
        if r1_rids:
            ph = ",".join("?" * len(r1_rids))
            c.execute(
                f"INSERT INTO {QUAR_TABLE}({cols},reason,sanitizer_version,"
                f"quarantined_at) SELECT {cols},'FLAT_SPIKE',?,? "
                f"FROM backtest_candles_1m WHERE rowid IN ({ph})",
                [SANITIZER_VERSION, int(t0), *r1_rids])
            c.execute(f"DELETE FROM backtest_candles_1m WHERE rowid IN ({ph})",
                      r1_rids)
            moved += len(r1_rids)
        # R2 whole symbol-days
        for s, d in reingest:
            c.execute(
                f"INSERT INTO {QUAR_TABLE}({cols},reason,sanitizer_version,"
                f"quarantined_at) SELECT {cols},'INTERLEAVED_SERIES',?,? "
                f"FROM backtest_candles_1m WHERE tradingsymbol=? AND "
                f"date(ts,'unixepoch','+5 hours','+30 minutes')=?",
                (SANITIZER_VERSION, int(t0), s, d))
            n = c.execute(
                "SELECT changes()").fetchone()[0]
            c.execute(
                "DELETE FROM backtest_candles_1m WHERE tradingsymbol=? AND "
                "date(ts,'unixepoch','+5 hours','+30 minutes')=?", (s, d))
            moved += n
        report["quarantined_rows"] += moved

        # Stamp the watermark from the POST-deletion max rowid: SQLite
        # reuses freed rowids, so rows ingested after a quarantine of the
        # top of the table would land BELOW a pre-deletion watermark and
        # silently skip scanning (caught by the incremental regression
        # test). Post-deletion max guarantees fresh inserts exceed it.
        max_rid = _cs.max_rowid(conn)
        prev_total = meta["rows_quarantined_total"] if meta is not None else mock
        c.execute(f"""INSERT INTO {META_TABLE}
                      (id, sanitizer_version, rowid_watermark, last_run_ts,
                       rows_quarantined_total)
                      VALUES (1, ?, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET
                        sanitizer_version=excluded.sanitizer_version,
                        rowid_watermark=excluded.rowid_watermark,
                        last_run_ts=excluded.last_run_ts,
                        rows_quarantined_total=excluded.rows_quarantined_total
                   """, (SANITIZER_VERSION, max_rid, int(t0),
                         prev_total + moved))
        conn.commit()
        if moved or reingest:
            _audit(f"[CORPUS_SANITIZER] v{SANITIZER_VERSION}: quarantined "
                   f"{moved} rows over {report['scanned_days']} scanned days"
                   + (f"; NEEDS_REINGEST: {report['reingest_symbol_days']}"
                      if reingest else ""))
        return report
    except Exception as exc:
        try:
            if conn is not None:
                conn.rollback()
        except Exception:
            pass
        report.update(ok=False, reason=repr(exc))
        _audit(f"[CORPUS_SANITIZER] FAILED (fail-open): {exc!r}")
        return report
    finally:
        report["elapsed_ms"] = int((time.time() - t0) * 1000)
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


if __name__ == "__main__":     # CLI: report without touching anything
    import json
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if path is None:
        from pathlib import Path
        path = str(Path.home() / ".scalp-app" / "backtest" / "backtest.db")
    print(json.dumps(ensure_corpus_sane(path, dry_run="--apply" not in
                                        sys.argv), indent=2))
