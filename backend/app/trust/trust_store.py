# backend/app/trust/trust_store.py
#
# ── TRUST_BRIDGE_20261217 ── (TD-277, phase P2 of the backtest-trust design TD-273)
# ~/.scalp-app/trust/trust.db: what the evening job found. One row per run (its summary as JSON), and the rows
# behind it: fills (one per LIVE leg side), pairs (one per LIVE-vs-replay record) and days (the bridge per
# strategy and day). A run replaces the rows of its own source and window, so a day is stored once.
# Admin Mac only; never part of a backup or the mirror.
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import List, Optional

FENCE = "TRUST_BRIDGE_20261217"

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ran_at INTEGER NOT NULL, source TEXT NOT NULL, label TEXT,
  d_from TEXT, d_to TEXT, mirror_at INTEGER, status TEXT NOT NULL, took_s REAL,
  summary_json TEXT, notes_json TEXT);
CREATE INDEX IF NOT EXISTS runs_source ON runs(source, ran_at);
CREATE TABLE IF NOT EXISTS days (
  source TEXT NOT NULL, strategy TEXT NOT NULL, day TEXT NOT NULL, run_id INTEGER, lots INTEGER,
  live_net REAL, bt_net REAL, g REAL, unexplained REAL, human_exit INTEGER, clean TEXT, flags TEXT, row_json TEXT,
  PRIMARY KEY (source, strategy, day));
CREATE TABLE IF NOT EXISTS fills (
  id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, strategy TEXT NOT NULL, day TEXT NOT NULL,
  run_id INTEGER, symbol TEXT, which TEXT, role TEXT, cls TEXT, qty INTEGER, f REAL, d REAL, c REAL, row_json TEXT);
CREATE INDEX IF NOT EXISTS fills_key ON fills(source, strategy, day);
CREATE TABLE IF NOT EXISTS pairs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, strategy TEXT NOT NULL, anchor TEXT NOT NULL,
  run_id INTEGER, line TEXT, live_net REAL, bt_net REAL, gap REAL, row_json TEXT);
CREATE INDEX IF NOT EXISTS pairs_key ON pairs(source, strategy, anchor);
"""


def db_path() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "trust" / "trust.db"


def connect(path=None) -> sqlite3.Connection:
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    c = sqlite3.connect(str(p), timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    if new:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return c


def save_run(source: str, label: Optional[str], d_from: Optional[str], d_to: Optional[str],
             mirror_at: Optional[int], status: str, took_s: float, summary: Optional[dict], notes: List[str],
             res: Optional[dict], ran_at: int, path=None) -> int:
    """One run and, when it computed something (res = trust_core.compute's answer), its rows; the earlier rows
    of this source from d_from on are replaced in the same transaction."""
    c = connect(path)
    try:
        with c:
            cur = c.execute(
                "INSERT INTO runs (ran_at, source, label, d_from, d_to, mirror_at, status, took_s, summary_json, "
                "notes_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (int(ran_at), source, label, d_from, d_to, mirror_at, status, float(took_s or 0),
                 json.dumps(summary, ensure_ascii=False, default=str) if summary is not None else None,
                 json.dumps(list(notes or []), ensure_ascii=False)))
            rid = int(cur.lastrowid)
            if res is None or not d_from:
                return rid
            c.execute("DELETE FROM days WHERE source=? AND day>=?", (source, d_from))
            c.execute("DELETE FROM fills WHERE source=? AND day>=?", (source, d_from))
            c.execute("DELETE FROM pairs WHERE source=? AND anchor>=?", (source, d_from))
            for r in res.get("days") or []:
                c.execute("INSERT OR REPLACE INTO days VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (source, r["strategy"], r["day"], rid, r.get("lots"), r.get("live_net"), r.get("bt_net"),
                           r.get("G"), r.get("unexplained"), 1 if r.get("human_exit") else 0, r.get("clean"),
                           r.get("flags"), json.dumps(r, ensure_ascii=False, default=str)))
            for r in res.get("fills") or []:
                c.execute("INSERT INTO fills (source, strategy, day, run_id, symbol, which, role, cls, qty, f, d, c, "
                          "row_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (source, r["strategy"], r["day"], rid, r.get("symbol"), r.get("which"), r.get("role"),
                           r.get("cls"), r.get("qty"), r.get("F"), r.get("D"), r.get("c"),
                           json.dumps(r, ensure_ascii=False, default=str)))
            for r in res.get("pairs") or []:
                c.execute("INSERT INTO pairs (source, strategy, anchor, run_id, line, live_net, bt_net, gap, row_json) "
                          "VALUES (?,?,?,?,?,?,?,?,?)",
                          (source, r["strategy"], r.get("anchor") or "", rid, r.get("line"), r.get("live_net"),
                           r.get("bt_net"), r.get("gap"), json.dumps(r, ensure_ascii=False, default=str)))
            return rid
    finally:
        c.close()


def last_run(source: Optional[str] = None, status: Optional[str] = None, path=None) -> Optional[dict]:
    p = Path(path) if path else db_path()
    if not p.exists():
        return None
    c = connect(p)
    try:
        q, a = "SELECT * FROM runs WHERE 1=1", []
        if source:
            q, a = q + " AND source=?", a + [source]
        if status:
            q, a = q + " AND status=?", a + [status]
        r = c.execute(q + " ORDER BY id DESC LIMIT 1", a).fetchone()
        if not r:
            return None
        d = dict(r)
        d["summary"] = json.loads(d.pop("summary_json")) if d.get("summary_json") else None
        d["notes"] = json.loads(d.pop("notes_json") or "[]")
        return d
    finally:
        c.close()


def sources(path=None) -> List[dict]:
    """── TRUST_VIEW_20261217 ── the latest good run of every source, newest first (summary and notes read)."""
    p = Path(path) if path else db_path()
    if not p.exists():
        return []
    c = connect(p)
    try:
        out = []
        for r in c.execute("SELECT * FROM runs WHERE id IN (SELECT max(id) FROM runs WHERE status='ok' GROUP BY source) "
                           "ORDER BY ran_at DESC, id DESC"):
            d = dict(r)
            d["summary"] = json.loads(d.pop("summary_json")) if d.get("summary_json") else None
            d["notes"] = json.loads(d.pop("notes_json") or "[]")
            out.append(d)
        return out
    finally:
        c.close()


def day_rows(source: str, path=None) -> List[dict]:
    p = Path(path) if path else db_path()
    if not p.exists():
        return []
    c = connect(p)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM days WHERE source=? ORDER BY day, strategy", (source,))]
    finally:
        c.close()
