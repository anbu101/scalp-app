"""
monitor_server/support.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 6)

The droplet half of the support door. A portal admin (or the scalp-support
command with an admin token) asks a machine for its logs, settings or health,
changes an allow-listed setting, or restarts its app. The request waits here;
the machine's Fleet Monitor shipper picks it up in the reply to its next
POST /api/v1/ingest and brings the answer with the POST after that. The
machine does the work and keeps its own allow-list (backend/app/monitor/support.py);
this module only stores, signs and shows.

  create(device_key, kind, args, by, via)   validate → sign → store (status pending)
  pending_for(device_key, now)              the wire form of what the machine should run
  store_results(device_key, results, now)   the machine's answers → status done, audited
  listing(device_key) / get(id)             for the Support page and the API
  new_token / check_token / list_tokens / revoke_token   personal admin tokens for the CLI

Signature: HMAC-SHA256 with the machine's licence key (= its device key, which only the
licence server, this service and the machine know) over "id\\nkind\\nexp\\ncanonical-json(args)".
A request expires MAX_AGE_S after it is made; the machine refuses anything older or re-sent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Dict, List, Optional

import store

KINDS = ("logs", "settings", "health", "set", "restart", "kill",   # ── TG_COMMANDS_20261215 ── kill = /exitall (Telegram)
         "update", "rollback")                                  # ── REMOTE_UPDATE_20261216 ── (TD-255) VPS only
MAX_AGE_S = 600
KEEP_S = 30 * 86400             # answers (logs can be large) are kept a month; the audit table keeps the who/what 400 days
MAX_RESULT_BYTES = 1_200_000
MODE_KEY = "trade_execution_mode"
MODE_VALUES = ("OFF", "PAPER", "LIVE", "PAPER_LIVE")
LIVE_MODES = ("LIVE", "PAPER_LIVE")
VTYPES = ("bool", "int", "float", "str", "json")   # ── SUPPORT_MIRROR_20261215 ── how a set value is typed
TOKEN_PREFIX = "sst_"
# ── FLEET_WIDGET_20261223 ── the iPhone widget's key: reads GET /api/v1/widget and nothing else. Its own prefix, so every
# other door (check_token below, and the code before this change) refuses it
WIDGET_PREFIX = "swt_"
SCOPES = ("full", "read", "widget")
TAB_OF = {"logs": "logs", "settings": "settings", "health": "health", "set": "actions", "restart": "actions",
          "update": "actions", "rollback": "actions"}   # ── REMOTE_UPDATE_20261216 ──

SCHEMA = """
CREATE TABLE IF NOT EXISTS support_requests (
  id TEXT PRIMARY KEY, device_key TEXT NOT NULL, kind TEXT NOT NULL, args TEXT NOT NULL, by TEXT NOT NULL,
  via TEXT NOT NULL, created REAL NOT NULL, exp REAL NOT NULL, sent_at REAL, status TEXT NOT NULL,
  result TEXT, result_ok INTEGER, result_at REAL);
CREATE INDEX IF NOT EXISTS support_dev ON support_requests (device_key, created);
CREATE TABLE IF NOT EXISTS support_tokens (
  token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, label TEXT, created REAL NOT NULL,
  last_used REAL, revoked_at REAL);
"""


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)
        # ── DEBUG_LINK_20261215 ── (TD-238) a token is "full" (read and change) or "read" (read only: a cloud Claude session)
        if "scope" not in {r[1] for r in c.execute("PRAGMA table_info(support_tokens)")}:
            c.execute("ALTER TABLE support_tokens ADD COLUMN scope TEXT NOT NULL DEFAULT 'full'")


# ── signing (the same bytes as the app's support.sign) ───────────────
def canonical_args(args: Any) -> str:
    return json.dumps(args if isinstance(args, dict) else {}, sort_keys=True, separators=(",", ":"), default=str)


def sign(key: str, req_id: str, kind: str, exp: float, args: Any) -> str:
    msg = f"{req_id}\n{kind}\n{int(exp)}\n{canonical_args(args)}".encode()
    return hmac.new(str(key).strip().upper().encode(), msg, hashlib.sha256).hexdigest()


# ── validation (the machine checks again; this gives the admin a clear message now) ──
def _hhmm(v: Any) -> Optional[str]:
    s = str(v or "").strip()
    if not s:
        return None
    if not re.match(r"^\d{2}:\d{2}$", s):
        raise ValueError("time must be HH:MM")
    return s


def clean_args(kind: str, args: Any) -> Dict[str, Any]:
    """The allow-listed, typed arguments for a kind; ValueError says what is wrong."""
    a = args if isinstance(args, dict) else {}
    out: Dict[str, Any] = {}
    if kind not in KINDS:
        raise ValueError(f"unknown kind {str(kind)[:20]!r}")
    if kind == "logs":
        if a.get("list"):
            return {"list": True}
        day = str(a.get("day") or "").strip()
        if day:
            if day == "backend":
                out["file"] = "backend"
            elif re.match(r"^\d{4}-\d{2}-\d{2}$", day):
                out["day"] = day
            else:
                raise ValueError("day must be YYYY-MM-DD (or 'backend' for backend.log)")
        g = str(a.get("grep") or "").strip()[:200]
        if g:
            out["grep"] = g
        if a.get("errors") in (True, 1, "1", "on", "true"):
            out["errors"] = True
        for k in ("from", "to"):
            v = _hhmm(a.get(k))
            if v:
                out[k] = v
        if a.get("tail") not in (None, ""):
            try:
                out["tail"] = max(1, min(5000, int(a["tail"])))
            except Exception:
                raise ValueError("tail must be a number of lines")
        return out
    if kind == "settings":
        s = str(a.get("strategy") or "").strip().upper()
        if s:
            if not re.match(r"^[A-Z0-9_]{2,20}$", s):
                raise ValueError("strategy looks wrong")
            out["strategy"] = s
        return out
    if kind == "health":
        return {}
    if kind == "set":
        path = str(a.get("path") or "").strip()
        if not path or len(path) > 80 or not re.match(r"^[A-Za-z0-9_./]+$", path):
            raise ValueError("path is required (trade_execution_mode, a lots path such as quantity.lots, or global.trade_on)")
        out["path"] = path
        s = str(a.get("strategy") or "").strip().upper()
        if path != "global.trade_on":
            if not re.match(r"^[A-Z0-9_]{2,20}$", s):
                raise ValueError("strategy is required (for example VET_V1)")
            out["strategy"] = s
        v = a.get("value")
        if path == "global.trade_on":
            if isinstance(v, str):
                v = v.strip().lower() in ("1", "true", "on", "yes")
            if not isinstance(v, bool):
                raise ValueError("value must be on or off")
        elif path == MODE_KEY:
            v = str(v or "").strip().upper()
            if v not in MODE_VALUES:
                raise ValueError(f"mode must be one of {', '.join(MODE_VALUES)}")
            if v in LIVE_MODES and a.get("confirm") not in (True, 1, "1", "on", "true"):
                raise ValueError("switching a strategy to LIVE needs the confirmation box ticked")
        elif str(a.get("vtype") or "") in VTYPES:   # ── SUPPORT_MIRROR_20261215 ── any setting, typed as the file has it
            vt = str(a.get("vtype"))
            out["vtype"] = vt
            if vt == "bool":
                if isinstance(v, str):
                    v = v.strip().lower() in ("1", "true", "on", "yes")
                if not isinstance(v, bool):
                    raise ValueError("value must be on or off")
            elif vt in ("int", "float"):
                if isinstance(v, bool) or v is None:
                    raise ValueError("value must be a number")
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    raise ValueError("value must be a number")
                v = int(fv) if vt == "int" and fv == int(fv) else fv
            elif vt == "json":
                if isinstance(v, str):
                    try:
                        v = json.loads(v)
                    except ValueError:
                        raise ValueError("value must be JSON")
                if not isinstance(v, (dict, list)):
                    raise ValueError("value must be a JSON list or object")
            else:
                v = str(v if v is not None else "")[:400]
        else:
            try:
                v = int(str(v).strip())
            except Exception:
                raise ValueError("lots must be a whole number")
            if v < 0 or v > 1000:
                raise ValueError("lots must be between 0 and 1000")
        out["value"] = v
        if a.get("confirm") in (True, 1, "1", "on", "true"):
            out["confirm"] = True
        return out
    if kind == "restart":
        if a.get("confirm") in (True, 1, "1", "on", "true"):
            out["confirm"] = True
        return out
    if kind in ("update", "rollback"):   # ── REMOTE_UPDATE_20261216 ── confirm = also in market hours / with LIVE legs open
        if a.get("confirm") in (True, 1, "1", "on", "true"):
            out["confirm"] = True
        v = str(a.get("version") or "").strip().lstrip("vV")
        if kind == "update" and v:
            if not re.match(r"^\d+(\.\d+){1,3}$", v):
                raise ValueError("version looks wrong")
            out["version"] = v
        return out
    if kind == "kill":   # ── TG_COMMANDS_20261215 ──
        if a.get("confirm") not in (True, 1, "1", "on", "true"):
            raise ValueError("exit all needs confirm: true")
        out["confirm"] = True
        s = str(a.get("strategy") or "").strip().upper()
        if s:
            if not re.match(r"^[A-Z0-9_]{2,20}$", s):
                raise ValueError("strategy looks wrong")
            out["strategy"] = s
        return out
    return out


def summary(kind: str, args: Dict[str, Any]) -> str:
    if kind == "set":
        tgt = args.get("path") if args.get("path") == "global.trade_on" else f"{args.get('strategy')}.{args.get('path')}"
        return f"set {tgt} = {args.get('value')!r}" + (" (confirmed)" if args.get("confirm") else "")
    if kind == "restart":
        return "restart" + (" (confirmed with LIVE legs open)" if args.get("confirm") else "")
    if kind == "update":   # ── REMOTE_UPDATE_20261216 ──
        return "update to " + (f"v{args['version']}" if args.get("version") else "Min App Ver") + (" (confirmed)" if args.get("confirm") else "")
    if kind == "rollback":
        return "roll back to the previous version" + (" (confirmed)" if args.get("confirm") else "")
    if kind == "logs":
        bits = [args.get("file") or args.get("day") or "today"]
        if args.get("errors"):
            bits.append("errors")
        if args.get("grep"):
            bits.append(f"grep {args['grep']}")
        if args.get("from") or args.get("to"):
            bits.append(f"{args.get('from') or ''}–{args.get('to') or ''}")
        if args.get("list"):
            bits = ["list of days"]
        return "logs " + " · ".join(bits)
    if kind == "settings":
        return "settings" + (f" {args['strategy']}" if args.get("strategy") else "")
    if kind == "kill":   # ── TG_COMMANDS_20261215 ──
        return "exit all (KILL)" + (f" {args['strategy']}" if args.get("strategy") else "")
    return kind


# ── requests ─────────────────────────────────────────────────────────
def create(device_key: str, kind: str, args: Any, by: str, via: str = "portal",
           now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    key = str(device_key or "").strip().upper()
    if not re.match(r"^[A-Z0-9-]{4,64}$", key):
        raise ValueError("bad machine key")
    clean = clean_args(kind, args)
    rid = secrets.token_urlsafe(18)
    exp = now + MAX_AGE_S
    with store.conn() as c:
        c.execute("INSERT INTO support_requests (id, device_key, kind, args, by, via, created, exp, status)"
                  " VALUES (?,?,?,?,?,?,?,?,'pending')",
                  (rid, key, kind, canonical_args(clean), str(by)[:40], str(via)[:16], now, exp))
    return {"id": rid, "device_key": key, "kind": kind, "args": clean, "by": str(by)[:40], "via": via,
            "created": now, "exp": exp, "status": "pending", "summary": summary(kind, clean)}


def expire(now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    with store.conn() as c:
        n = c.execute("UPDATE support_requests SET status='expired' WHERE status='pending' AND exp<=?", (now,)).rowcount
        c.execute("DELETE FROM support_requests WHERE created<?", (now - KEEP_S,))
    return n


def pending_for(device_key: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """What the machine should run now, signed; marks when each was first handed over."""
    now = time.time() if now is None else now
    expire(now)
    out = []
    with store.conn() as c:
        rows = c.execute("SELECT * FROM support_requests WHERE device_key=? AND status='pending' AND exp>?"
                         " ORDER BY created LIMIT 20", (device_key, now)).fetchall()
        for r in rows:
            args = json.loads(r["args"])
            out.append({"id": r["id"], "kind": r["kind"], "args": args, "by": r["by"], "exp": r["exp"],
                        "sig": sign(device_key, r["id"], r["kind"], r["exp"], args)})
            if r["sent_at"] is None:
                c.execute("UPDATE support_requests SET sent_at=? WHERE id=?", (now, r["id"]))
    return out


def store_results(device_key: str, results: Any, now: Optional[float] = None) -> int:
    now = time.time() if now is None else now
    if not isinstance(results, list):
        return 0
    n = 0
    with store.conn() as c:
        for res in results[:20]:
            if not isinstance(res, dict):
                continue
            rid = str(res.get("id") or "")[:64]
            row = c.execute("SELECT * FROM support_requests WHERE id=? AND device_key=?", (rid, device_key)).fetchone()
            if row is None or row["status"] == "done":
                continue
            ok = bool(res.get("ok"))
            body = json.dumps({"ok": ok, "data": res.get("data"), "error": res.get("error"), "ts": res.get("ts")},
                              separators=(",", ":"), default=str)
            if len(body) > MAX_RESULT_BYTES:
                body = json.dumps({"ok": False, "error": "the answer was too large to keep", "ts": res.get("ts")})
                ok = False
            c.execute("UPDATE support_requests SET status='done', result=?, result_ok=?, result_at=? WHERE id=?",
                      (body, 1 if ok else 0, now, rid))
            n += 1
            try:
                args = json.loads(row["args"])
            except Exception:
                args = {}
            detail = f"{device_key} {summary(row['kind'], args)} → " + ("ok" if ok else f"error: {str(res.get('error') or '')[:200]}")
            c.execute("INSERT INTO audit (ts, username, action, detail, ip) VALUES (?,?,?,?,?)",
                      (now, row["by"], "support_result", detail[:500], row["via"]))
    return n


def _row(r) -> Dict[str, Any]:
    d = dict(r)
    try:
        d["args"] = json.loads(d.get("args") or "{}")
    except Exception:
        d["args"] = {}
    if d.get("result"):
        try:
            d["result"] = json.loads(d["result"])
        except Exception:
            d["result"] = {"ok": False, "error": "unreadable answer"}
    d["summary"] = summary(d["kind"], d["args"])
    return d


def listing(device_key: str, kinds: Optional[List[str]] = None, limit: int = 40) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM support_requests WHERE device_key=?"
    args: list = [device_key]
    if kinds:
        sql += f" AND kind IN ({','.join('?' * len(kinds))})"
        args += list(kinds)
    sql += " ORDER BY created DESC LIMIT ?"
    args.append(int(limit))
    with store.conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(args)).fetchall()]


def get(req_id: str, device_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with store.conn() as c:
        if device_key:
            r = c.execute("SELECT * FROM support_requests WHERE id=? AND device_key=?", (req_id, device_key)).fetchone()
        else:
            r = c.execute("SELECT * FROM support_requests WHERE id=?", (req_id,)).fetchone()
    return _row(r) if r else None


# ── personal admin tokens (the scalp-support command) ────────────────
def _th(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(username: str, label: str = "", now: Optional[float] = None, scope: str = "full") -> str:
    now = time.time() if now is None else now
    tok = (WIDGET_PREFIX if scope == "widget" else TOKEN_PREFIX) + secrets.token_urlsafe(32)   # ── FLEET_WIDGET_20261223 ──
    with store.conn() as c:
        c.execute("INSERT INTO support_tokens (token_hash, username, label, created, scope) VALUES (?,?,?,?,?)",
                  (_th(tok), username, str(label or "")[:60], now, scope if scope in SCOPES else "full"))
    return tok


def check_token(token: Optional[str], now: Optional[float] = None, prefix: str = TOKEN_PREFIX) -> Optional[Dict[str, Any]]:
    now = time.time() if now is None else now
    if not token or not str(token).startswith(prefix) or len(token) > 120:
        return None
    with store.conn() as c:
        r = c.execute("SELECT * FROM support_tokens WHERE token_hash=? AND revoked_at IS NULL", (_th(token),)).fetchone()
        if r is None:
            return None
        if not r["last_used"] or now - r["last_used"] > 60:
            c.execute("UPDATE support_tokens SET last_used=? WHERE token_hash=?", (now, r["token_hash"]))
    return {"username": r["username"], "label": r["label"], "token_hash": r["token_hash"],
            "scope": r["scope"] if r["scope"] in SCOPES else "full"}   # ── DEBUG_LINK_20261215 ──


def list_tokens(username: str) -> List[Dict[str, Any]]:
    with store.conn() as c:
        rows = c.execute("SELECT token_hash, label, created, last_used, scope FROM support_tokens WHERE username=?"
                         " AND revoked_at IS NULL ORDER BY created DESC", (username,)).fetchall()
    return [{"id": r["token_hash"][:12], "label": r["label"], "created": r["created"], "last_used": r["last_used"],
             "scope": r["scope"] if r["scope"] in SCOPES else "full"}
            for r in rows]


def revoke_token(username: str, token_id: str, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    tid = re.sub(r"[^0-9a-f]", "", str(token_id or "").lower())[:12]
    if len(tid) < 8:
        return False
    with store.conn() as c:
        return c.execute("UPDATE support_tokens SET revoked_at=? WHERE username=? AND revoked_at IS NULL"
                         " AND substr(token_hash,1,12)=?", (now, username, tid)).rowcount > 0
