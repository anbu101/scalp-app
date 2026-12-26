"""
license_server/db.py

SQLite storage for the Scalp License Server.

Single table, WAL mode, per-call connections (volume is tiny: tens of
users x a few heartbeats/day). All timestamps stored as ISO-8601 UTC
strings except expires_at, which is a plain YYYY-MM-DD date interpreted
as end-of-day in Asia/Kolkata (matches how Anbu thinks about expiry).
"""

import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

DB_PATH = Path(os.environ.get("LICSRV_DB", Path(__file__).resolve().parent / "licenses.db"))

# Unambiguous alphabet for license keys (no I/L/O/0/1)
_KEY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# --------------------------------------------------
# TIER DEFAULTS
# --------------------------------------------------
# max_lots: per-strategy-field lots cap enforced by the client's save
# whitelist. ADMIN: 0 (uncapped). Non-admin tiers default to 5; the mint
# path additionally floors legacy 0/absent values to 5 (see server._issue).
# STANDARD and TRIAL are identical in capability per Anbu's decision;
# they differ only in default duration. ADMIN alone gets ui_level=admin,
# which Phase 2 uses to decide masked-vs-full BB dashboards and full
# strategy visibility.

DEFAULT_NON_ADMIN_STRATEGIES = ["SCALP_V1"]  # TODO(Anbu): confirm default list

TIER_DEFAULTS = {
    "ADMIN": {
        "strategies": ["*"],
        "max_lots": 0,
        "live_trading": True,
        "ui_level": "admin",
    },
    "STANDARD": {
        "strategies": DEFAULT_NON_ADMIN_STRATEGIES,
        "max_lots": 5,
        "live_trading": True,
        "ui_level": "standard",
    },
    "TRIAL": {
        "strategies": DEFAULT_NON_ADMIN_STRATEGIES,
        "max_lots": 5,
        "live_trading": True,
        "ui_level": "standard",
    },
}

DEFAULT_DAYS = {"ADMIN": 3650, "STANDARD": 90, "TRIAL": 7}

# --------------------------------------------------
# CONNECTION
# --------------------------------------------------

@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS licenses (
                key                TEXT PRIMARY KEY,
                label              TEXT NOT NULL,
                tier               TEXT NOT NULL CHECK (tier IN ('ADMIN','STANDARD','TRIAL')),
                entitlements_json  TEXT NOT NULL,
                expires_at         TEXT NOT NULL,   -- YYYY-MM-DD, end-of-day IST
                machine_id         TEXT,
                activated_at       TEXT,
                last_heartbeat_at  TEXT,
                revoked            INTEGER NOT NULL DEFAULT 0,
                notes              TEXT,
                phone              TEXT,   -- ── CONTACT_INFO ── optional
                email              TEXT,   -- ── CONTACT_INFO ── optional
                created_at         TEXT NOT NULL
            )
            """
        )
        # ── CONTACT_INFO ── migration for pre-existing DBs (ALTER is a
        # no-op risk-free add; PRAGMA guard keeps re-runs idempotent).
        cols = {r["name"] for r in c.execute("PRAGMA table_info(licenses)")}
        if "phone" not in cols:
            c.execute("ALTER TABLE licenses ADD COLUMN phone TEXT")
        if "email" not in cols:
            c.execute("ALTER TABLE licenses ADD COLUMN email TEXT")
        # ── MACHINE_ID_HW_20261119 ── audit of the move from the MAC id to the
        # hardware id. Matching never reads these; only machine_id binds.
        if "legacy_machine_id" not in cols:
            c.execute("ALTER TABLE licenses ADD COLUMN legacy_machine_id TEXT")
        if "machine_migrated_at" not in cols:
            c.execute("ALTER TABLE licenses ADD COLUMN machine_migrated_at TEXT")
        # ── CFG_OVERRIDE (role-level) ── generic KV settings; holds the
        # GLOBAL config-override set injected into every non-admin token.
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key        TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def generate_key() -> str:
    groups = [
        "".join(secrets.choice(_KEY_ALPHABET) for _ in range(4))
        for _ in range(3)
    ]
    return "SCLP-" + "-".join(groups)


def expiry_epoch(expires_at: str) -> int:
    """End-of-day IST for the stored YYYY-MM-DD date, as epoch seconds."""
    d = datetime.strptime(expires_at, "%Y-%m-%d")
    eod_ist = d.replace(hour=23, minute=59, second=59, tzinfo=IST)
    return int(eod_ist.timestamp())


def is_expired(expires_at: str) -> bool:
    import time
    return time.time() > expiry_epoch(expires_at)


def row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["entitlements"] = json.loads(d.pop("entitlements_json"))
    d["revoked"] = bool(d["revoked"])
    return d


# --------------------------------------------------
# QUERIES
# --------------------------------------------------

def create_license(
    label: str,
    tier: str,
    days: int | None = None,
    entitlements_override: dict | None = None,
    notes: str = "",
    phone: str = "",     # ── CONTACT_INFO ──
    email: str = "",     # ── CONTACT_INFO ──
) -> dict:
    tier = tier.upper()
    if tier not in TIER_DEFAULTS:
        raise ValueError(f"Unknown tier: {tier}")

    days = days if days and days > 0 else DEFAULT_DAYS[tier]
    expires_at = (datetime.now(IST) + timedelta(days=days)).strftime("%Y-%m-%d")

    entitlements = dict(TIER_DEFAULTS[tier])
    if entitlements_override:
        entitlements.update(entitlements_override)

    key = generate_key()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO licenses
                (key, label, tier, entitlements_json, expires_at, notes,
                 phone, email, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (key, label, tier, json.dumps(entitlements), expires_at, notes,
             phone or "", email or "", _now_iso()),
        )
    return get_license(key)


def get_license(key: str) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM licenses WHERE key = ?", (key,)).fetchone()
    return row_to_dict(row) if row else None


def list_licenses() -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM licenses ORDER BY created_at DESC").fetchall()
    return [row_to_dict(r) for r in rows]


def bind_machine(key: str, machine_id: str, legacy_id: str | None = None):
    # ── MACHINE_ID_HW_20261119 ── a client that sends a legacy id binds its
    # hardware id: record that (admin list "HW"); an old client clears it.
    now = _now_iso()
    with _conn() as c:
        c.execute(
            "UPDATE licenses SET machine_id = ?, activated_at = ?, "
            "legacy_machine_id = ?, machine_migrated_at = ? WHERE key = ?",
            (machine_id, now, legacy_id, now if legacy_id else None, key),
        )


def migrate_machine(key: str, legacy_id: str, new_id: str) -> bool:
    """── MACHINE_ID_HW_20261119 ── move a binding from its legacy (MAC) id to
    the hardware id. Compare-and-set: only while the licence is still bound
    to legacy_id, so two machines presenting the same legacy id cannot both
    move it. True when this call moved it."""
    with _conn() as c:
        cur = c.execute(
            "UPDATE licenses SET machine_id = ?, legacy_machine_id = ?, "
            "machine_migrated_at = ? WHERE key = ? AND machine_id = ?",
            (new_id, legacy_id, _now_iso(), key, legacy_id),
        )
        return cur.rowcount == 1


def touch_heartbeat(key: str):
    with _conn() as c:
        c.execute(
            "UPDATE licenses SET last_heartbeat_at = ? WHERE key = ?",
            (_now_iso(), key),
        )


def set_revoked(key: str, revoked: bool) -> bool:
    with _conn() as c:
        cur = c.execute(
            "UPDATE licenses SET revoked = ? WHERE key = ?",
            (1 if revoked else 0, key),
        )
        return cur.rowcount > 0


def extend_license(key: str, days: int) -> dict | None:
    lic = get_license(key)
    if not lic:
        return None
    # Extend from current expiry if still in the future, else from today.
    current = datetime.strptime(lic["expires_at"], "%Y-%m-%d").replace(tzinfo=IST)
    base = max(current, datetime.now(IST))
    new_expiry = (base + timedelta(days=days)).strftime("%Y-%m-%d")
    with _conn() as c:
        c.execute("UPDATE licenses SET expires_at = ? WHERE key = ?", (new_expiry, key))
    return get_license(key)


def rebind(key: str) -> bool:
    """Clear machine binding so the next /activate from any machine rebinds."""
    with _conn() as c:
        cur = c.execute(
            "UPDATE licenses SET machine_id = NULL WHERE key = ?", (key,)
        )
        return cur.rowcount > 0


def update_license(
    key: str,
    *,
    tier: str | None = None,
    expires_at: str | None = None,
    entitlements_patch: dict | None = None,
    notes: str | None = None,
    phone: str | None = None,    # ── CONTACT_INFO ── None = untouched
    email: str | None = None,    # ── CONTACT_INFO ── None = untouched
    label: str | None = None,    # ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the user's name; None = untouched
) -> dict | None:
    """Update an existing license in place. Entitlement changes reach the
    app's token at its next heartbeat (<=6h); strategy launch changes apply
    at the app's next restart (Option A)."""
    lic = get_license(key)
    if lic is None:
        return None

    new_tier = lic["tier"]
    if tier is not None:
        tier = tier.upper()
        if tier not in TIER_DEFAULTS:
            raise ValueError(f"Unknown tier: {tier}")
        new_tier = tier

    ent = dict(lic["entitlements"])
    if entitlements_patch:
        ent.update(entitlements_patch)

    new_expires = lic["expires_at"]
    if expires_at is not None:
        # validate format strictly
        datetime.strptime(expires_at, "%Y-%m-%d")
        new_expires = expires_at

    new_notes = lic["notes"] if notes is None else notes
    new_phone = lic.get("phone") if phone is None else phone      # ── CONTACT_INFO ──
    new_email = lic.get("email") if email is None else email      # ── CONTACT_INFO ──
    new_label = lic["label"] if label is None else label

    with _conn() as c:
        c.execute(
            """
            UPDATE licenses
               SET tier = ?, entitlements_json = ?, expires_at = ?, notes = ?,
                   phone = ?, email = ?, label = ?
             WHERE key = ?
            """,
            (new_tier, json.dumps(ent), new_expires, new_notes,
             new_phone or "", new_email or "", new_label, key),
        )
    return get_license(key)

# --------------------------------------------------
# ── CFG_OVERRIDE BEGIN ── role-level settings
# --------------------------------------------------
GLOBAL_OVERRIDES_KEY = "global_config_overrides"


def get_setting(key: str, default=None):
    with _conn() as c:
        row = c.execute(
            "SELECT value_json FROM settings WHERE key = ?", (key,)
        ).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value_json"])
    except Exception:
        return default


def set_setting(key: str, value) -> None:
    with _conn() as c:
        c.execute(
            """INSERT INTO settings (key, value_json, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE
               SET value_json = excluded.value_json,
                   updated_at = excluded.updated_at""",
            (key, json.dumps(value), _now_iso()),
        )


def get_global_overrides() -> dict:
    """The role-level config-override set for ALL non-admin licenses."""
    v = get_setting(GLOBAL_OVERRIDES_KEY, {})
    return v if isinstance(v, dict) else {}


def set_global_overrides(co: dict) -> None:
    set_setting(GLOBAL_OVERRIDES_KEY, co)
# ── CFG_OVERRIDE END ──


# ── VPS_ONBOARD_20261215 ── (TD-231) one onboarding run per licence; its state as JSON (onboard.py)
def _onboard_table(c) -> None:
    c.execute("CREATE TABLE IF NOT EXISTS onboard_jobs (key TEXT PRIMARY KEY, state_json TEXT NOT NULL,"
              " updated_at TEXT NOT NULL)")


def onboard_put(key: str, state: dict) -> None:
    with _conn() as c:
        _onboard_table(c)
        c.execute("INSERT INTO onboard_jobs (key, state_json, updated_at) VALUES (?,?,?)"
                  " ON CONFLICT(key) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                  (key, json.dumps(state, default=str), _now_iso()))


def onboard_get(key: str) -> dict | None:
    with _conn() as c:
        _onboard_table(c)
        r = c.execute("SELECT state_json FROM onboard_jobs WHERE key=?", (key,)).fetchone()
    return json.loads(r["state_json"]) if r else None


def onboard_list() -> list[dict]:
    with _conn() as c:
        _onboard_table(c)
        rows = c.execute("SELECT state_json FROM onboard_jobs ORDER BY updated_at DESC").fetchall()
    return [json.loads(r["state_json"]) for r in rows]
