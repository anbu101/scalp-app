"""
monitor_server/store.py — ── FLEET_MONITOR_20261127 ── (TD-110)

The Fleet Monitor's own SQLite database (monitor.db). Separate from the
license server's licenses.db, which it only ever opens READ-ONLY to check a
device's key + machine id and to read the licence label and tier.

Tables
  devices        one row per licence key that has reported
  events         every shipped event, de-duplicated on (device, epoch, seq)
  snapshot       the latest LIVE snapshot per device (the heartbeat)
  day_summary    the last snapshot's totals + rows per device per IST day
  legs           every LIVE leg ever seen in a snapshot, by leg id (trade history)
  acks           who acknowledged an alert, when, with a note
  users          portal logins (see auth.py)
  sessions       portal sessions, token stored as sha256
  audit          logins, acks and admin actions
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DB_PATH = Path(os.environ.get("MONSRV_DB", Path(__file__).resolve().parent / "monitor.db"))
LICENSE_DB = Path(os.environ.get("MONSRV_LICENSE_DB", "/opt/scalp-license/licenses.db"))

# ── FLEET_MEMBERSHIP_20261127 ── which machines are in the fleet. A NEW install waits for an admin's
# approval ("pending") and nothing it sends is stored; "out" = removed by an admin
# (its earlier data stays, hidden, and returns with "Add back"). MONSRV_NEW_MACHINES=auto
# lets new installs straight in (tests; or if you ever want the old behaviour).
NEW_MACHINES = os.environ.get("MONSRV_NEW_MACHINES", "approval")
MEMBERSHIPS = ("in", "pending", "out")
IN_FLEET = "device_key IN (SELECT key FROM devices WHERE membership='in')"

ALERT_KINDS = ("CRITICAL", "ORDER_REJECTED", "SYSTEM_ALERT")
TRADE_KINDS = ("TRADE_ENTRY", "TRADE_EXIT", "GROUP_ENTRY", "GROUP_EXIT")
KNOWN_KINDS = ALERT_KINDS + TRADE_KINDS
KEEP_EVENTS_DAYS = 400
KEEP_MTM_DAYS = 14          # ── FLEET_LIVE_5S_20261127 ── the per-minute MTM line behind the sparklines


def set_paths(db: str, license_db: str) -> None:
    """Tests point the store at temp files."""
    global DB_PATH, LICENSE_DB
    DB_PATH, LICENSE_DB = Path(db), Path(license_db)


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
  key TEXT PRIMARY KEY, machine_id TEXT, label TEXT, tier TEXT, app_version TEXT,
  first_seen REAL, last_seen REAL, last_ip TEXT, epoch TEXT,
  enabled INTEGER NOT NULL DEFAULT 1, dropped INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, device_key TEXT NOT NULL, epoch TEXT NOT NULL,
  seq INTEGER NOT NULL, ts REAL NOT NULL, received_at REAL NOT NULL, kind TEXT NOT NULL,
  strategy_id TEXT, codename TEXT, severity TEXT, summary TEXT, data TEXT NOT NULL,
  UNIQUE (device_key, epoch, seq));
CREATE INDEX IF NOT EXISTS events_ts ON events (ts);
CREATE INDEX IF NOT EXISTS events_dev_ts ON events (device_key, ts);
CREATE INDEX IF NOT EXISTS events_kind_ts ON events (kind, ts);
CREATE TABLE IF NOT EXISTS snapshot (
  device_key TEXT PRIMARY KEY, ts REAL NOT NULL, day TEXT, market_open INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS day_summary (
  device_key TEXT NOT NULL, day TEXT NOT NULL, ts REAL NOT NULL, totals TEXT NOT NULL,
  rows TEXT NOT NULL, PRIMARY KEY (device_key, day));
CREATE TABLE IF NOT EXISTS legs (
  device_key TEXT NOT NULL, leg_id TEXT NOT NULL, strategy_id TEXT, day TEXT,
  entry_ts INTEGER, exit_ts INTEGER, is_open INTEGER, data TEXT NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (device_key, leg_id));
CREATE INDEX IF NOT EXISTS legs_day ON legs (day);
CREATE TABLE IF NOT EXISTS acks (
  event_id INTEGER PRIMARY KEY, username TEXT NOT NULL, ts REAL NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, totp_secret TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','viewer')), created_at REAL NOT NULL,
  disabled INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0,
  locked_until REAL NOT NULL DEFAULT 0, last_totp_step INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, csrf TEXT NOT NULL,
  created REAL NOT NULL, last_seen REAL NOT NULL, ip TEXT);
CREATE TABLE IF NOT EXISTS mtm_points (
  device_key TEXT NOT NULL, day TEXT NOT NULL, minute INTEGER NOT NULL, gross REAL NOT NULL,
  PRIMARY KEY (device_key, day, minute));
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, username TEXT, action TEXT NOT NULL,
  detail TEXT, ip TEXT);
-- ── FLEET_LEDGER_20261215 ── (TD-244) each machine's trade ledger: every closed LIVE leg, as its Analytics page reads it
CREATE TABLE IF NOT EXISTS ledger (
  device_key TEXT NOT NULL, trade_id TEXT NOT NULL, strategy_id TEXT, entry_ts INTEGER, exit_ts INTEGER,
  entry_day TEXT, exit_day TEXT, data TEXT NOT NULL, updated_at REAL NOT NULL, PRIMARY KEY (device_key, trade_id));
CREATE INDEX IF NOT EXISTS ledger_entry_day ON ledger (entry_day);
-- ── FLEET_WEB_HERO_20261218 ── (TD-296) NIFTY / BANKNIFTY, one point a minute, from the machines' snapshots
CREATE TABLE IF NOT EXISTS index_points (
  idx TEXT NOT NULL, day TEXT NOT NULL, minute INTEGER NOT NULL, price REAL NOT NULL, prev_close REAL NOT NULL,
  PRIMARY KEY (idx, day, minute));
"""
INDEX_NAMES = ("NIFTY", "BANKNIFTY", "SENSEX")   # ── FLEET_WEB_HERO_20261218 ──   ── SENSEX_TICKER_20261230 ──
INDEX_OPEN_MIN, INDEX_CLOSE_MIN = 555, 930   # 09:15 … 15:30 IST
# ── MARKET_CLOCK_20261224 ── (DEF-251) the options market closes 15:45 IST since 7 Dec 2026; the index above stops at
# 15:30. The droplet has no copy of the backend: this follows FNO_CLOSE in backend/app/utils/market_hours.py (TC-CLOCK-0021).
NFO_CLOSE_MIN = 15 * 60 + 45


def _index_point(v: Any) -> Optional[tuple]:
    """── FLEET_WEB_HERO_20261218 ── (price, previous close) from a snapshot's index entry, or None: both numbers, above
    zero, and the price within 20 % of the previous close (an index never moves that far in a day: anything else is
    a bad reading, not the market)."""
    if not isinstance(v, dict):
        return None
    ltp, prev = v.get("ltp"), v.get("prev_close")
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 and x == x and x != float("inf")
               for x in (ltp, prev)):
        return None
    return (float(ltp), float(prev)) if abs(ltp - prev) <= 0.2 * prev else None


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        # ── FLEET_RELAY_PER_MACHINE_20261127 ── (TD-117) per-machine "send its criticals to Telegram"; existing
        # and new machines start ON (a duplicate beats a missed alert); admins switch it.
        cols = {r[1] for r in c.execute("PRAGMA table_info(devices)")}
        if "relay" not in cols:
            c.execute("ALTER TABLE devices ADD COLUMN relay INTEGER NOT NULL DEFAULT 1")
        if "trades" not in cols:   # ── TRADES_CHANNEL_20261216 ── (TD-252) "Trades to <channel>": machines already in the fleet start
            # as their alert switch is (Anbu's own Macs stay quiet); new machines start ON
            c.execute("ALTER TABLE devices ADD COLUMN trades INTEGER NOT NULL DEFAULT 1")
            if "relay" in cols:
                c.execute("UPDATE devices SET trades=relay")
        if "support_on" not in cols:      # ── SUPPORT_DOOR_20261214 ── the machine's own "Remote support" switch, as last reported
            c.execute("ALTER TABLE devices ADD COLUMN support_on INTEGER NOT NULL DEFAULT 1")
        had_membership = "membership" in cols
        if "membership" not in cols:      # ── FLEET_MEMBERSHIP_20261127 ── machines already reporting stay in the fleet
            c.execute("ALTER TABLE devices ADD COLUMN membership TEXT NOT NULL DEFAULT 'in'")
        if had_membership:
            # ── NO_PREAPPROVE_20261128 ── (DEF-121) no pre-approval. A licence pre-approved before this change: never reported → the
            # placeholder row goes; reported only because of it (no first_seen) → waits for Add to fleet like any
            # new machine. Machines Anbu added after they reported are untouched (they have first_seen).
            c.execute("DELETE FROM devices WHERE last_seen IS NULL")
            c.execute("UPDATE devices SET membership='pending', first_seen=last_seen"
                      " WHERE first_seen IS NULL AND membership='in'")
            c.execute("UPDATE devices SET first_seen=last_seen WHERE first_seen IS NULL")


def ist_day(ts: Optional[float]) -> Optional[str]:
    if not ts:
        return None
    return datetime.fromtimestamp(float(ts), IST).strftime("%Y-%m-%d")


def audit(username: Optional[str], action: str, detail: str = "", ip: str = "") -> None:
    with conn() as c:
        c.execute("INSERT INTO audit (ts, username, action, detail, ip) VALUES (?,?,?,?,?)",
                  (time.time(), username, action, detail[:500], ip[:64]))


# ── licence check (read-only) ────────────────────────────────────────
def licence_for(key: str, machine_id: str, legacy_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The licence row when key exists and is bound to one of the ids, else
    None. A revoked or expired licence still reports: it may hold a position."""
    if not key or not machine_id or not LICENSE_DB.exists():
        return None
    c = sqlite3.connect(f"file:{LICENSE_DB}?mode=ro", uri=True, timeout=5)
    c.row_factory = sqlite3.Row
    try:
        r = c.execute("SELECT key, label, tier, machine_id, revoked FROM licenses WHERE key=?",
                      (key.strip().upper(),)).fetchone()
    finally:
        c.close()
    if r is None or not r["machine_id"]:
        return None
    if r["machine_id"] not in tuple(x for x in (machine_id, legacy_id) if x):
        return None
    return dict(r)


# ── ingest ───────────────────────────────────────────────────────────
MAIN_HEDGE = ("VET_V1",)   # ── VET_TIMELINE_LEGS_20261218 ── baskets of one main leg (L1) and its wing (L2)


def _px(v: Any) -> str:
    try:
        return f"{float(v):.2f}"
    except (TypeError, ValueError):
        return "—"


def _main_hedge_summary(kind: str, d: Dict[str, Any], name: str) -> Optional[str]:
    """── VET_TIMELINE_LEGS_20261218 ── (TD-285) Velvet's basket in Timberwolf's words: which leg was sold (or
    bought) and where, and its hedge. Entry: 'Velvet entry SELL NIFTY26D2225750PE 65 @ 205.50 · hedge BUY
    NIFTY26D2224700PE 65 @ 4.00'. Exit: 'Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · hedge exit
    @1.70 · P&L +9,776'. None (the old '2-leg' line) for another strategy or a basket without its main leg."""
    if d.get("strategy_id") not in MAIN_HEDGE:
        return None
    legs = [x for x in (d.get("legs") or []) if isinstance(x, dict)]
    main = next((x for x in legs if x.get("leg_id") == "L1"), None)
    if main is None:
        return None
    wing = next((x for x in legs if x is not main), None)
    entry = kind == "GROUP_ENTRY"
    pk = "entry_price" if entry else "exit_price"

    def leg(x: Dict[str, Any]) -> str:
        act = str(x.get("action") or "").upper()
        qty = f" {x['qty']}" if x.get("qty") else ""
        return f"{act + ' ' if act in ('BUY', 'SELL') else ''}{x.get('symbol') or '?'}{qty} @ {_px(x.get(pk))}"
    out = f"{name} {'entry' if entry else 'exit'} {leg(main)}"
    if not entry and d.get("reason"):
        out += f" {d['reason']}"
    if wing is not None:
        out += f" · hedge {leg(wing)}" if entry else f" · hedge exit @{_px(wing.get('exit_price'))}"
    if not entry and isinstance(d.get("pnl"), (int, float)):
        out += f" · P&L {d['pnl']:+,.0f}"
    return out[:300]


def _summary(kind: str, d: Dict[str, Any]) -> str:
    name = d.get("codename") or d.get("strategy_id") or ""
    if kind in ALERT_KINDS:
        head = d.get("title") or ""
        msg = d.get("message") or ""
        return (f"{head}: {msg}" if head else msg)[:300]
    if kind in ("GROUP_ENTRY", "GROUP_EXIT"):
        legs = d.get("legs") or []
        mh = _main_hedge_summary(kind, d, name)   # ── VET_TIMELINE_LEGS_20261218 ──
        if mh:
            return mh
        tail = f" · P&L {d['pnl']:+,.0f}" if isinstance(d.get("pnl"), (int, float)) else ""
        return f"{name} {len(legs)}-leg {'entry' if kind == 'GROUP_ENTRY' else 'exit'}" \
               f"{(' ' + d['reason']) if d.get('reason') else ''}{tail}"[:300]
    px = d.get("exit_price") if kind == "TRADE_EXIT" else d.get("entry_price")
    tail = f" · P&L {d['pnl']:+,.0f}" if kind == "TRADE_EXIT" and isinstance(d.get("pnl"), (int, float)) else ""
    return (f"{name} {'exit' if kind == 'TRADE_EXIT' else 'entry'} {d.get('symbol') or ''} "
            f"{d.get('side') or ''} {d.get('qty') or ''} @ {px if px is not None else '—'}"
            f"{(' ' + d['reason']) if kind == 'TRADE_EXIT' and d.get('reason') else ''}{tail}")[:300]


def _with_strategy(kind: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """── ALERT_STRATEGY_INFER_20261127 ── an alert the app sent without a strategy gets the one its text names;
    a strategy id without a codename gets its codename. Never raises."""
    try:
        import strategies
        d = dict(data)
        if not d.get("strategy_id") and kind in ALERT_KINDS:
            sid, cn = strategies.infer(str(d.get("message") or ""))
            if not sid:
                sid, cn = strategies.infer(str(d.get("title") or ""))
            if sid:
                d["strategy_id"], d["codename"] = sid, cn
        if d.get("strategy_id") and not d.get("codename"):
            d["codename"] = strategies.codename(d["strategy_id"]) or d["strategy_id"]
        return d
    except Exception:
        return data


def backfill_summaries() -> int:
    """── VET_TIMELINE_LEGS_20261218 ── once at start-up: stored Velvet baskets get today's line (Timeline,
    feed). Idempotent (only rows whose line differs); returns rows updated."""
    n = 0
    with conn() as c:
        rows = c.execute("SELECT id, kind, summary, data FROM events WHERE kind IN ('GROUP_ENTRY','GROUP_EXIT')"
                         f" AND strategy_id IN ({','.join('?' * len(MAIN_HEDGE))})", MAIN_HEDGE).fetchall()
        for r in rows:
            try:
                s = _summary(r["kind"], json.loads(r["data"] or "{}"))
            except Exception:
                continue
            if s and s != r["summary"]:
                c.execute("UPDATE events SET summary=? WHERE id=?", (s, r["id"]))
                n += 1
    return n


def backfill_strategies() -> int:
    """── ALERT_STRATEGY_INFER_20261127 ── once at start-up: stored alerts without a strategy get the one their
    text names. Idempotent (only rows still without one); returns rows updated."""
    n = 0
    with conn() as c:
        rows = c.execute("SELECT id, kind, data FROM events WHERE (strategy_id IS NULL OR strategy_id='')"
                         " AND kind IN ('CRITICAL','ORDER_REJECTED','SYSTEM_ALERT')").fetchall()
        for r in rows:
            try:
                d = _with_strategy(r["kind"], json.loads(r["data"] or "{}"))
            except Exception:
                continue
            if d.get("strategy_id"):
                c.execute("UPDATE events SET strategy_id=?, codename=?, data=? WHERE id=?",
                          (str(d["strategy_id"])[:40], str(d.get("codename") or "")[:60] or None,
                           json.dumps(d, separators=(",", ":"))[:20000], r["id"]))
                n += 1
    return n


def upsert_device(lic: Dict[str, Any], machine_id: str, app_version: Optional[str],
                  ip: str, epoch: str, dropped: int, now: float) -> Dict[str, Any]:
    with conn() as c:
        c.execute(
            "INSERT INTO devices (key, machine_id, label, tier, app_version, first_seen, last_seen,"
            " last_ip, epoch, dropped, membership) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET machine_id=excluded.machine_id, label=excluded.label,"
            " first_seen=COALESCE(devices.first_seen, excluded.first_seen),"   # ── NO_PREAPPROVE_20261128 ──
            " tier=excluded.tier, app_version=COALESCE(excluded.app_version, devices.app_version),"
            " last_seen=excluded.last_seen, last_ip=excluded.last_ip, epoch=excluded.epoch,"
            " dropped=excluded.dropped",
            (lic["key"], machine_id, lic.get("label") or lic["key"][:8], lic.get("tier"),
             (app_version or None), now, now, ip[:64], epoch[:64], int(dropped or 0),
             "in" if NEW_MACHINES == "auto" else "pending"))   # ── FLEET_MEMBERSHIP_20261127 ──
        return dict(c.execute("SELECT * FROM devices WHERE key=?", (lic["key"],)).fetchone())


def store_events(device_key: str, epoch: str, events: Iterable[Dict[str, Any]],
                 now: float) -> Dict[str, Any]:
    """Insert new events (duplicates ignored). Returns {"acked": max seq seen
    in a valid event, "new": [rows inserted now]}."""
    acked = None
    new: List[Dict[str, Any]] = []
    with conn() as c:
        for ev in events:
            try:
                seq = int(ev["seq"])
                kind = str(ev.get("kind") or "")[:40]
                data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
                ts = float(ev.get("ts") or now)
            except Exception:
                continue
            acked = seq if acked is None else max(acked, seq)
            if kind not in KNOWN_KINDS:
                continue
            data = _with_strategy(kind, data)   # ── ALERT_STRATEGY_INFER_20261127 ──
            body = json.dumps(data, separators=(",", ":"))[:20000]
            cur = c.execute(
                "INSERT OR IGNORE INTO events (device_key, epoch, seq, ts, received_at, kind,"
                " strategy_id, codename, severity, summary, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (device_key, epoch, seq, ts, now, kind, str(data.get("strategy_id") or "")[:40] or None,
                 str(data.get("codename") or "")[:60] or None,
                 str(data.get("severity") or "")[:10] or None, _summary(kind, data), body))
            if cur.rowcount:
                new.append({"id": cur.lastrowid, "device_key": device_key, "seq": seq, "ts": ts,
                            "kind": kind, "data": data, "summary": _summary(kind, data)})
    return {"acked": acked, "new": new}


def store_snapshot(device_key: str, snap: Dict[str, Any], now: float) -> None:
    if not isinstance(snap, dict):
        return
    body = json.dumps(snap, separators=(",", ":"))[:1_500_000]
    day = str(snap.get("day") or ist_day(now))[:10]
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO snapshot (device_key, ts, day, market_open, data)"
                  " VALUES (?,?,?,?,?)", (device_key, now, day, 1 if snap.get("market_open") else 0, body))
        if snap.get("error"):
            return
        c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows)"
                  " VALUES (?,?,?,?,?)",
                  (device_key, day, now, json.dumps(snap.get("totals") or {}),
                   json.dumps(snap.get("rows") or [])))
        # ── FLEET_LIVE_5S_20261127 ── one MTM point per machine per minute (the last snapshot of that minute)
        gross = (snap.get("totals") or {}).get("gross")
        if isinstance(gross, (int, float)) and day == ist_day(now):
            d = datetime.fromtimestamp(now, IST)
            c.execute("INSERT OR REPLACE INTO mtm_points (device_key, day, minute, gross) VALUES (?,?,?,?)",
                      (device_key, day, d.hour * 60 + d.minute, float(gross)))
        # ── FLEET_WEB_HERO_20261218 ── the market's minute, from whichever machine reported last in it (09:15–15:30 IST,
        # today only); an app older than v12.0.97 sends no `indices` and adds nothing
        ix = snap.get("indices")
        if isinstance(ix, dict) and day == ist_day(now):
            d = datetime.fromtimestamp(now, IST)
            m = d.hour * 60 + d.minute
            if INDEX_OPEN_MIN <= m <= INDEX_CLOSE_MIN:
                for name in INDEX_NAMES:
                    pt = _index_point(ix.get(name))
                    if pt:
                        c.execute("INSERT OR REPLACE INTO index_points (idx, day, minute, price, prev_close) VALUES (?,?,?,?,?)",
                                  (name, day, m, pt[0], pt[1]))
        for lg in (snap.get("legs") or [])[:1000]:
            if not isinstance(lg, dict) or not lg.get("id"):
                continue
            ets, xts = lg.get("entry_ts"), lg.get("exit_ts")
            c.execute(
                "INSERT OR REPLACE INTO legs (device_key, leg_id, strategy_id, day, entry_ts, exit_ts,"
                " is_open, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (device_key, str(lg["id"])[:80], str(lg.get("strategy_id") or "")[:40],
                 ist_day(xts or ets) or day, int(ets or 0) or None, int(xts or 0) or None,
                 1 if lg.get("open") else 0, json.dumps(lg, separators=(",", ":")), now))


# ── reads for the portal ─────────────────────────────────────────────
def _rows(sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def devices(include_all: bool = False) -> List[Dict[str, Any]]:
    """In-fleet machines; include_all=True adds waiting / removed ones (admin lists). ── FLEET_MEMBERSHIP_20261127 ──"""
    if include_all:
        return _rows("SELECT * FROM devices ORDER BY label COLLATE NOCASE")
    # ── FLEET_FROM_LICENSE_ADMIN_20261127 ── a machine with no report (last_seen NULL) is shown nowhere
    # (── NO_PREAPPROVE_20261128 ── such rows no longer exist: no pre-approval)
    return _rows("SELECT * FROM devices WHERE membership='in' AND last_seen IS NOT NULL ORDER BY label COLLATE NOCASE")


def licence_label(key: str) -> Optional[str]:
    """── FLEET_FROM_LICENSE_ADMIN_20261127 ── the licence's label (read-only licenses.db), or None if no such licence."""
    if not LICENSE_DB.exists():
        return None
    c = sqlite3.connect(f"file:{LICENSE_DB}?mode=ro", uri=True, timeout=5)
    try:
        r = c.execute("SELECT label FROM licenses WHERE key=?", (key,)).fetchone()
    finally:
        c.close()
    return (r[0] or key[:8]) if r else None


def fleet_statuses() -> Dict[str, Dict[str, Any]]:
    """── FLEET_FROM_LICENSE_ADMIN_20261127 ── every machine the monitor knows, by licence key, for License Admin."""
    return {d["key"]: {"membership": d.get("membership") or "in", "last_seen": d.get("last_seen"),
                       "label": d.get("label"),
                       "relay": int(d.get("relay", 1) or 0), "enabled": int(d.get("enabled", 1) or 0),   # ── FLEET_ADMIN_IN_LICENSE_20261130 ──
                       "trades": int(d.get("trades", 1) if d.get("trades") is not None else 1),   # ── TRADES_CHANNEL_20261216 ──
                       "support_on": int(d.get("support_on", 1) if d.get("support_on") is not None else 1)}   # ── SUPPORT_DOOR_20261214 ──
            for d in devices(include_all=True)}


def set_fleet(key: str, membership: str) -> Optional[str]:
    """── FLEET_FROM_LICENSE_ADMIN_20261127 ── License Admin's Add to / Remove from fleet. Returns None on success,
    else why. ── NO_PREAPPROVE_20261128 ── (DEF-121) no pre-approval: only a machine that has reported can be added (Anbu presses
    Add to fleet for each one); a licence that never reported is refused and nothing is stored."""
    if membership not in ("in", "out"):
        return "membership must be in or out"
    d = device(key)
    if d and d.get("last_seen"):
        set_membership(key, membership)
        return None
    if licence_label(key) is None and not d:
        return "no such licence"
    return "has not reported yet — it can be added once its app reports"


def set_membership(key: str, membership: str) -> bool:   # ── FLEET_MEMBERSHIP_20261127 ──
    if membership not in MEMBERSHIPS:
        return False
    with conn() as c:
        return c.execute("UPDATE devices SET membership=? WHERE key=?", (membership, key)).rowcount == 1


def device(key: str) -> Optional[Dict[str, Any]]:
    r = _rows("SELECT * FROM devices WHERE key=?", (key,))
    return r[0] if r else None


def set_enabled(key: str, enabled: bool) -> None:
    with conn() as c:
        c.execute("UPDATE devices SET enabled=? WHERE key=?", (1 if enabled else 0, key))


def set_trades(key: str, on: bool) -> None:   # ── TRADES_CHANNEL_20261216 ── (TD-252)
    with conn() as c:
        c.execute("UPDATE devices SET trades=? WHERE key=?", (1 if on else 0, key))


def set_relay(key: str, on: bool) -> None:   # ── FLEET_RELAY_PER_MACHINE_20261127 ──
    with conn() as c:
        c.execute("UPDATE devices SET relay=? WHERE key=?", (1 if on else 0, key))


def set_support_on(key: str, on: bool) -> None:   # ── SUPPORT_DOOR_20261214 ──
    with conn() as c:
        c.execute("UPDATE devices SET support_on=? WHERE key=?", (1 if on else 0, key))


def audit_for(key: str, limit: int = 100) -> List[Dict[str, Any]]:
    """── SUPPORT_DOOR_20261214 ── the audit rows about one machine (support asks and answers, fleet switches)."""
    return _rows("SELECT * FROM audit WHERE detail=? OR detail LIKE ? ORDER BY ts DESC LIMIT ?",
                 (key, key + " %", int(limit)))


def snapshots() -> Dict[str, Dict[str, Any]]:
    out = {}
    for r in _rows(f"SELECT * FROM snapshot WHERE {IN_FLEET}"):   # ── FLEET_MEMBERSHIP_20261127 ──
        try:
            r["data"] = json.loads(r["data"])
        except Exception:
            r["data"] = {}
        out[r["device_key"]] = r
    return out


def unacked_counts(since: float) -> Dict[str, int]:
    rows = _rows("SELECT e.device_key, COUNT(*) AS n FROM events e LEFT JOIN acks a ON a.event_id=e.id"
                 " WHERE e.kind IN ('CRITICAL','ORDER_REJECTED') AND a.event_id IS NULL AND e.ts>=?"
                 f" AND e.{IN_FLEET}"   # ── FLEET_MEMBERSHIP_20261127 ──
                 " GROUP BY e.device_key", (since,))
    return {r["device_key"]: r["n"] for r in rows}


def alerts(device_key: Optional[str], unacked_only: bool, since: float, limit: int = 300,
           strategy: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = ("SELECT e.*, a.username AS ack_user, a.ts AS ack_ts, a.note AS ack_note FROM events e"
           " LEFT JOIN acks a ON a.event_id=e.id WHERE e.kind IN ('CRITICAL','ORDER_REJECTED','SYSTEM_ALERT')"
           f" AND e.ts>=? AND e.{IN_FLEET}")   # ── FLEET_MEMBERSHIP_20261127 ──
    args: list = [since]
    if device_key:
        sql += " AND e.device_key=?"
        args.append(device_key)
    if unacked_only:
        sql += " AND a.event_id IS NULL AND e.kind IN ('CRITICAL','ORDER_REJECTED')"
    if strategy:                                            # ── ALERT_STRATEGY_INFER_20261127 ──
        sql += " AND (e.strategy_id=? OR e.codename=?)"
        args += [strategy, strategy]
    sql += " ORDER BY e.ts DESC LIMIT ?"
    args.append(int(limit))
    return _rows(sql, tuple(args))


def ack(event_id: int, username: str, note: str) -> bool:
    with conn() as c:
        if not c.execute("SELECT 1 FROM events WHERE id=? AND kind IN ('CRITICAL','ORDER_REJECTED','SYSTEM_ALERT')",
                         (int(event_id),)).fetchone():
            return False
        c.execute("INSERT OR IGNORE INTO acks (event_id, username, ts, note) VALUES (?,?,?,?)",
                  (int(event_id), username, time.time(), (note or "")[:300]))
        return True


def events(day: str, device_key: Optional[str], kinds: Iterable[str], limit: int = 1000) -> List[Dict[str, Any]]:
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST).timestamp()
    kinds = tuple(kinds)
    sql = (f"SELECT * FROM events WHERE ts>=? AND ts<? AND kind IN ({','.join('?' * len(kinds))}) AND {IN_FLEET}")   # ── FLEET_MEMBERSHIP_20261127 ──
    args: list = [start, start + 86400, *kinds]
    if device_key:
        sql += " AND device_key=?"
        args.append(device_key)
    sql += " ORDER BY ts DESC LIMIT ?"
    args.append(int(limit))
    return _rows(sql, tuple(args))


def legs(day_from: str, day_to: str, device_key: Any, strategy_id: Optional[str],
         limit: int = 2000) -> List[Dict[str, Any]]:
    sql = f"SELECT * FROM legs WHERE ((day>=? AND day<=?) OR is_open=1) AND {IN_FLEET}"   # ── FLEET_MEMBERSHIP_20261127 ──
    args: list = [day_from, day_to]
    if isinstance(device_key, (list, tuple)):   # ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) several machines; empty = all
        keys = [str(k) for k in device_key if k][:50]
        if keys:
            sql += f" AND device_key IN ({','.join('?' * len(keys))})"
            args.extend(keys)
    elif device_key:
        sql += " AND device_key=?"
        args.append(device_key)
    if strategy_id:
        sql += " AND strategy_id=?"
        args.append(strategy_id)
    # ── FLEET_DAY_RANGE_20261215 ── (DEF-180) newest ENTRY first, the "In" column: a trade's legs sit together (open legs first,
    # then the latest exit); was the latest of exit/entry, which matched neither column and looked unsorted
    sql += (" ORDER BY COALESCE(entry_ts, exit_ts, 0) DESC, device_key, strategy_id,"
            " COALESCE(exit_ts, 9000000000000) DESC, leg_id LIMIT ?")
    args.append(int(limit))
    out = []
    for r in _rows(sql, tuple(args)):
        try:
            r["data"] = json.loads(r["data"])
        except Exception:
            r["data"] = {}
        out.append(r)
    out.reverse()   # ── FLEET_DAY_ANALYTICS_20261215 ── (DEF-181) in the order entered, oldest first: SQL picks the newest `limit`
    return out


def fleet_legs(day: str) -> Dict[str, List[Dict[str, Any]]]:
    """── FLEET_STRAT_DETAIL_20261221 ── (TD-311) today's legs of every machine in the fleet, by machine, in the order
    entered: a leg closed today, and each leg still open as of the machine's latest leg list (an open row the app
    stopped sending is left out, as open_legs does). Each item is the leg as the app sent it."""
    rows = _rows(f"SELECT device_key, is_open, data, updated_at FROM legs WHERE (day=? OR is_open=1) AND {IN_FLEET}"
                 " ORDER BY COALESCE(entry_ts, 0), leg_id", (str(day),))
    newest: Dict[str, float] = {}
    for r in rows:
        newest[r["device_key"]] = max(newest.get(r["device_key"], 0.0), float(r["updated_at"] or 0))
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        if r["is_open"] and float(r["updated_at"] or 0) < newest[r["device_key"]] - 180:
            continue
        try:
            lg = json.loads(r["data"])
        except Exception:
            continue
        if isinstance(lg, dict):
            out.setdefault(r["device_key"], []).append(lg)
    return out


def legs_open_at(day: str, device_keys: Iterable[str] = ()) -> Dict[str, List[Dict[str, Any]]]:
    """── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the legs open at the end of an India day (of today: open now), by machine: still
    open, or closed on a later day. An open row the app stopped sending (as in open_legs) counts only up to its last report."""
    end = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST).timestamp() + 86400
    keys = [str(k) for k in device_keys if k]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in _rows("SELECT device_key, data FROM legs AS l WHERE entry_ts < ? AND ((is_open=1 AND (updated_at >= ? OR updated_at >="
                   " (SELECT MAX(updated_at) FROM legs WHERE device_key=l.device_key) - 180)) OR (is_open=0 AND exit_ts >= ?))"
                   f" AND {IN_FLEET} ORDER BY entry_ts, leg_id", (end, end, end)):
        if keys and r["device_key"] not in keys:
            continue
        try:
            lg = json.loads(r["data"])
        except Exception:
            lg = {}
        out.setdefault(r["device_key"], []).append(lg if isinstance(lg, dict) else {})
    return out


def open_legs(device_key: str) -> List[Dict[str, Any]]:
    """── FLEET_LIVE_5S_20261127 ── the machine's open legs as of its latest leg list: a row the app stopped
    sending (not refreshed within 3 min of the newest) is left out rather than shown as open forever."""
    rows = _rows("SELECT * FROM legs WHERE device_key=? AND is_open=1 AND updated_at >="
                 " (SELECT MAX(updated_at) FROM legs WHERE device_key=?) - 180 ORDER BY entry_ts",
                 (device_key, device_key))
    for r in rows:
        try:
            r["data"] = json.loads(r["data"])
        except Exception:
            r["data"] = {}
    return rows


def mtm_series(day: str) -> Dict[str, List[tuple]]:
    """── FLEET_LIVE_5S_20261127 ── {device_key: [(minute, gross), …]} for the day, in-fleet machines only."""
    out: Dict[str, List[tuple]] = {}
    for r in _rows(f"SELECT device_key, minute, gross FROM mtm_points WHERE day=? AND {IN_FLEET} ORDER BY minute", (day,)):
        out.setdefault(r["device_key"], []).append((int(r["minute"]), float(r["gross"])))
    return out


def index_series(day: str) -> Dict[str, Dict[str, Any]]:
    """── FLEET_WEB_HERO_20261218 ── (TD-296) {"NIFTY": {"path": [(minute, price), …], "ltp", "prev_close"}, …} for the
    day: the last point's price and previous close are the ticker's. An index with no point today is left out."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in _rows("SELECT idx, minute, price, prev_close FROM index_points WHERE day=? ORDER BY idx, minute", (day,)):
        o = out.setdefault(r["idx"], {"path": []})
        o["path"].append((int(r["minute"]), float(r["price"])))
        o["ltp"], o["prev_close"] = float(r["price"]), float(r["prev_close"])
    return out


def day_summaries(day: str) -> List[Dict[str, Any]]:
    out = []
    for r in _rows(f"SELECT * FROM day_summary WHERE day=? AND {IN_FLEET}", (day,)):   # ── FLEET_MEMBERSHIP_20261127 ──
        r["totals"] = json.loads(r["totals"] or "{}")
        r["rows"] = json.loads(r["rows"] or "[]")
        out.append(r)
    return out


def day_summaries_between(day_from: str, day_to: str) -> List[Dict[str, Any]]:
    """── FLEET_DAY_RANGE_20261215 ── (TD-239) every in-fleet machine's day summary from day_from to day_to (both included),
    oldest day first: the Day summary page adds them up for a period."""
    out = []
    for r in _rows(f"SELECT * FROM day_summary WHERE day>=? AND day<=? AND {IN_FLEET} ORDER BY day, device_key",
                   (day_from, day_to)):
        try:
            r["totals"] = json.loads(r["totals"] or "{}")
            r["rows"] = json.loads(r["rows"] or "[]")
        except Exception:
            r["totals"], r["rows"] = {}, []
        out.append(r)
    return out


# ── FLEET_LEDGER_20261215 ── (TD-244) the machines' trade ledgers
MAX_LEDGER = 1000
LEDGER_NUM = ("qty", "entry_price", "exit_price", "gross", "charges", "net")
LEDGER_STR = (("trade_id", 120), ("strategy_id", 40), ("symbol", 60), ("direction", 5), ("reason", 60), ("group_id", 80))


def store_ledger(device_key: str, rows: Any, now: float) -> int:
    """Keeps each row by machine + trade id (a resend replaces it). Returns how many rows were read, kept or
    not (a malformed one is skipped, never asked for again): the machine marks that many sent."""
    if not isinstance(rows, list):
        return 0
    rows = rows[:MAX_LEDGER]
    with conn() as c:
        for r in rows:
            if not isinstance(r, dict) or not str(r.get("trade_id") or "").strip():
                continue
            x: Dict[str, Any] = {k: (str(r[k])[:n] if r.get(k) is not None else None) for k, n in LEDGER_STR}
            for k in LEDGER_NUM:
                try:
                    x[k] = round(float(r[k]), 2) if r.get(k) is not None else None
                except Exception:
                    x[k] = None
            ets, xts = None, None
            try:
                ets = int(float(r.get("entry_ts") or 0)) or None
                xts = int(float(r.get("exit_ts") or 0)) or None
            except Exception:
                pass
            x.update(entry_ts=ets, exit_ts=xts, charges_est=bool(r.get("charges_est")))
            c.execute("INSERT OR REPLACE INTO ledger (device_key, trade_id, strategy_id, entry_ts, exit_ts, entry_day,"
                      " exit_day, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (device_key, x["trade_id"], x["strategy_id"] or "", ets, xts, ist_day(ets or xts),
                       ist_day(xts or ets), json.dumps(x, separators=(",", ":")), now))
    return len(rows)


def ledger_between(day_from: str, day_to: str, device_keys: Any = ()) -> List[Dict[str, Any]]:
    """In-fleet machines' ledger rows CLOSED from day_from to day_to (both included), as the app's Analytics
    counts them (── STATEMENT_20261224 ── DEF-247: was the day entered); device_keys = only those machines (empty = all)."""
    sql = f"SELECT * FROM ledger WHERE exit_day>=? AND exit_day<=? AND {IN_FLEET}"
    args: list = [day_from, day_to]
    keys = [str(k) for k in (device_keys or []) if k][:50]
    if keys:
        sql += f" AND device_key IN ({','.join('?' * len(keys))})"
        args.extend(keys)
    out = []
    for r in _rows(sql + " ORDER BY entry_ts, trade_id", tuple(args)):
        try:
            r["data"] = json.loads(r["data"])
        except Exception:
            r["data"] = {}
        out.append(r)
    return out


def ledger_devices() -> set:
    """Machines that have sent their ledger (any row, any day)."""
    return {r["device_key"] for r in _rows("SELECT DISTINCT device_key FROM ledger")}


def event_counts(day: str, day_to: Optional[str] = None) -> Dict[str, Dict[str, int]]:
    """Per device: trade events streamed that day (for the summary's check); with day_to, from day to day_to
    (both included). ── FLEET_DAY_RANGE_20261215 ──"""
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST).timestamp()
    end = datetime.strptime(day_to or day, "%Y-%m-%d").replace(tzinfo=IST).timestamp() + 86400
    out: Dict[str, Dict[str, int]] = {}
    for r in _rows(f"SELECT device_key, kind, COUNT(*) AS n FROM events WHERE ts>=? AND ts<? AND {IN_FLEET}"   # ── FLEET_MEMBERSHIP_20261127 ──
                   " GROUP BY device_key, kind", (start, end)):
        out.setdefault(r["device_key"], {})[r["kind"]] = r["n"]
    return out


def housekeeping(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    with conn() as c:
        c.execute("DELETE FROM events WHERE ts < ? AND id NOT IN (SELECT event_id FROM acks)",
                  (now - KEEP_EVENTS_DAYS * 86400,))
        c.execute("DELETE FROM audit WHERE ts < ?", (now - KEEP_EVENTS_DAYS * 86400,))
        c.execute("DELETE FROM mtm_points WHERE day < ?", (ist_day(now - KEEP_MTM_DAYS * 86400),))   # ── FLEET_LIVE_5S_20261127 ──
        c.execute("DELETE FROM index_points WHERE day < ?", (ist_day(now - KEEP_MTM_DAYS * 86400),))   # ── FLEET_WEB_HERO_20261218 ──
