"""
license_server/server.py

Scalp License Server - FastAPI app + uvicorn entry point.
(Entry point deliberately NOT named main.py - backend/main.py already
exists in this repo for the PyInstaller desktop bundle.)

Runs on the primary DigitalOcean droplet alongside the relay, as its own
systemd service (scalp-license.service), own port (default 9100), own
SQLite DB. Plain HTTP by design: security lives in the Ed25519-signed
tokens (unforgeable without the private key on this box), not transport.

Endpoints:
  POST /activate              key + machine_id -> bind machine -> 4-day signed token
  POST /heartbeat             key + machine_id -> validate -> fresh 4-day token
  POST /admin/*               create / revoke / unrevoke / extend / update / rebind
  POST /admin/set_min_version set the lowest app version considered current
GET  /admin/portal/users     Fleet Monitor portal accounts + pending links   ── PORTAL_USERS_ADMIN_20261127 ──
POST /admin/portal/invite    {username, role} → one-time setup link (no password here)
POST /admin/portal/action    {username, action: reset|disable|enable|unlock|remove|cancel_invite|make_admin|make_viewer}   ── PORTAL_ROLE_20261215 ──
POST /admin/onboard/start    {license, vps|null} → licence + the setup run (── VPS_ONBOARD_20261215 ── TD-231; also
                             GET /admin/onboard/setup|jobs|{key}, POST /admin/onboard/test|tailscale_key|support_contact,
                             POST /admin/onboard/{key}/retry|action)
GET  /admin/portal/fleet     each licence's Fleet Monitor status                ── FLEET_FROM_LICENSE_ADMIN_20261127 ──
POST /admin/portal/fleet     {key, ONE of membership: in|out | relay: bool | enabled: bool | trades: bool (── TRADES_CHANNEL_20261216 ──)} for a machine that has reported
                             (── NO_PREAPPROVE_20261128 ── no pre-approval; ── FLEET_ADMIN_IN_LICENSE_20261130 ── the portal has no admin controls)
  POST /engine_lease          key + machine_id + account hash -> one LIVE engine per broker account
                              (── ENGINE_LEASE_20261208 ── TD-172; GET /admin/engine_leases lists them)
  POST /backup/upload         a VPS's nightly backup (slim, no broker credentials), HTTPS only
                              (── VPS_OFFSITE_BACKUP_20261208 ── TD-175; vps_backups.py,
                              GET /admin/vps_backups, GET /admin/vps_backups/{id}/{latest|weekly})
  POST /logs/upload           a VPS's day log (gzip, secrets hidden on the VPS), HTTPS only; kept 14 days
                              (── VPS_LOG_UPLOAD_20261215 ── TD-234; vps_logs.py,
                              GET /admin/vps_logs, GET /admin/vps_logs/{id}/{YYYY-MM-DD})
  GET  /admin/list            all licenses (admin)
  GET  /admin/ui              admin web dashboard
  GET  /min_version           PUBLIC - app self-update nudge (advisory only)
  GET  /update/{target}/{arch}/{current_version}
                              PUBLIC - the Min App Ver release's update, or 204 (── UPDATE_PIN_20261208 ── TD-173;
                              the desktop updater endpoint and the VPS updater ask this)
  GET  /health                uptime check

Admin endpoints require header:  X-Admin-Secret: <secrets/admin_secret.txt>
(constant-time compared). The Telegram admin bot (Phase 4) is the caller.

Statuses returned to the app (this is the FIXED Phase 2 contract):
  ok | unknown_key | revoked | expired | machine_mismatch | not_activated

── MACHINE_ID_HW_20261119 ── device requests may carry legacy_machine_id
(the MAC id) beside machine_id (the hardware id). A licence still bound to
the legacy id moves to machine_id on /activate or /heartbeat (compare-and-
set, Telegram ping); /liveness accepts either. Requests without the field
(clients before 12.0.8) behave exactly as before.
"""

import asyncio   # ── VPS_OFFSITE_BACKUP_20261208 ──
import hmac
import json   # ── CFG_OVERRIDE ── size validation
import os
import re   # ── PORTAL_USERS_ADMIN_20261127 ──
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

import db
import strategy_catalog   # ── LICENSE_STRATEGY_LIST_20261228 ──
import engine_lease     # ── ENGINE_LEASE_20261208 ──
import update_pin       # ── UPDATE_PIN_20261208 ──
import vps_backups      # ── VPS_OFFSITE_BACKUP_20261208 ──
import vps_logs         # ── VPS_LOG_UPLOAD_20261215 ──
import vps_mirror       # ── TRUST_MIRROR_20261217 ──
import sphinx_days      # ── SNX_HANDOUT_20261230 ──
import liveness_watch   # ── LIVENESS 2026-09-01 ──
import notify
import portal_users   # ── PORTAL_USERS_ADMIN_20261127 ──
import server_meta
import signing

# --------------------------------------------------
# CONFIG (env-overridable)
# --------------------------------------------------

PORT = int(os.environ.get("LICSRV_PORT", "9100"))
HOST = os.environ.get("LICSRV_HOST", "0.0.0.0")
SECRETS_DIR = Path(os.environ.get("LICSRV_SECRETS_DIR", Path(__file__).resolve().parent / "secrets"))

# --------------------------------------------------
# STARTUP: keys + secret + DB
# --------------------------------------------------

signing.load_private_key(SECRETS_DIR)
ADMIN_SECRET = (SECRETS_DIR / "admin_secret.txt").read_text().strip()
db.init_db()
server_meta.init_meta()
notify.start_expiry_watcher(db.list_licenses)
liveness_watch.start_watcher()   # ── LIVENESS 2026-09-01 ── dead-man's switch
vps_backups.start_watcher(notify.send)   # ── VPS_OFFSITE_BACKUP_20261208 ── overdue alert

app = FastAPI(title="Scalp License Server", docs_url=None, redoc_url=None)


# ── LICENSE_ADMIN_HTTPS_ONLY_20261127 ── (TD-111) /admin/* only over HTTPS (Caddy :8443). The License Admin
# page moved there; on the plain port the admin secret would cross the internet in
# clear. Caddy proxies from 127.0.0.1 with X-Forwarded-Proto: https, which uvicorn
# trusts from 127.0.0.1 only (its default), so a request straight to :9100 stays
# "http" even if it forges that header. The apps never call /admin; their
# activate / heartbeat / liveness / min_version keep working on :9100 (fallback).
def _admin_allowed(path: str, scheme: str) -> bool:
    # ── VPS_OFFSITE_BACKUP_20261208 ── user backups never cross in clear either
    # ── TRUST_MIRROR_20261217 ── nor does a mirror of one
    return not path.startswith(("/admin", "/backup", "/logs", "/mirror", "/sphinx", "/ember")) or scheme == "https"   # ── VPS_LOG_UPLOAD_20261215 ── day logs too


@app.middleware("http")
async def _admin_https_only(request, call_next):
    if not _admin_allowed(request.url.path, request.url.scheme):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return await call_next(request)

# --------------------------------------------------
# MODELS
# --------------------------------------------------

class StrictModel(BaseModel):
    model_config = {"extra": "forbid"}


class DeviceRequest(StrictModel):
    key: str = Field(min_length=8, max_length=64)
    machine_id: str = Field(min_length=8, max_length=128)
    legacy_machine_id: str | None = Field(default=None, min_length=8, max_length=128)  # MACHINE_ID_HW_20261119


# ── LIVENESS 2026-09-01 ── telegram is OPTIONAL (dict or null); holidays
# come from the app's own NSE calendar so the droplet keeps no copy.
class LivenessRequest(StrictModel):
    key: str = Field(min_length=8, max_length=64)
    machine_id: str = Field(min_length=8, max_length=128)
    legacy_machine_id: str | None = Field(default=None, min_length=8, max_length=128)  # MACHINE_ID_HW_20261119
    label: str = Field(default="", max_length=64)
    ts: int = 0
    telegram: dict | None = None
    holidays: list = Field(default_factory=list)


# ── ENGINE_LEASE_20261208 ── account = first 32 hex of sha256("ZERODHA:<client id>")
class EngineLeaseRequest(StrictModel):
    key: str = Field(min_length=8, max_length=64)
    machine_id: str = Field(min_length=8, max_length=128)
    legacy_machine_id: str | None = Field(default=None, min_length=8, max_length=128)
    label: str = Field(default="", max_length=64)
    account: str = Field(min_length=32, max_length=32)
    action: str = Field(default="claim", max_length=16)


class CreateRequest(StrictModel):
    label: str = Field(min_length=1, max_length=120)
    tier: str = "STANDARD"
    days: int | None = None            # None -> tier default (ADMIN 3650 / STANDARD 90 / TRIAL 7)
    strategies: list[str] | None = None  # None -> tier default
    max_lots: int | None = None          # None -> 0 (unlimited)
    notes: str = ""
    phone: str = Field(default="", max_length=32)     # ── CONTACT_INFO ── optional
    email: str = Field(default="", max_length=128)    # ── CONTACT_INFO ── optional
    # config_overrides removed — role-level now (see /admin/global_overrides)


class KeyRequest(StrictModel):
    key: str


class ExtendRequest(StrictModel):
    key: str
    days: int = Field(gt=0, le=3650)


class SetMinVersionRequest(StrictModel):
    min_version: str = Field(min_length=1, max_length=32)


class UpdateRequest(StrictModel):
    key: str
    tier: str | None = None                 # ADMIN / STANDARD / TRIAL
    strategies: list[str] | None = None     # full replacement list, e.g. ["SCALP_V1","BB_V2"]
    max_lots: int | None = None
    live_trading: bool | None = None
    ui_level: str | None = None             # "admin" | "standard"
    expires_at: str | None = None           # SET expiry directly (YYYY-MM-DD); use /admin/extend to add days
    notes: str | None = None
    phone: str | None = Field(default=None, max_length=32)    # ── CONTACT_INFO ── None = untouched
    email: str | None = Field(default=None, max_length=128)   # ── CONTACT_INFO ── None = untouched
    label: str | None = Field(default=None, max_length=120)   # ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the user's name; None = untouched
    # config_overrides removed — role-level now (see /admin/global_overrides)


# ── CFG_OVERRIDE BEGIN ────────────────────────────────────────────────
# D6: server-side validation. Shape-level only — the admin is the sole
# author, so value semantics are trusted; this guard catches typos and
# keeps the signed token (which carries entitlements verbatim) small.
# ── LICENSE_STRATEGY_LIST_20261228 ── (DEF-351) the ids were typed in here too; strategy_catalog.py has the one list now.
CONFIG_OVERRIDES_MAX_BYTES = 8192

# ── MAX_LOTS ── default per-field lots cap for non-admin licenses
DEFAULT_NON_ADMIN_MAX_LOTS = 5


_STRATEGY_DEFAULTS_FILE = Path(__file__).parent / "strategy_defaults.json"
_strategy_defaults_cache: dict | None = None


def _load_strategy_defaults() -> dict:
    """Lots paths + trade_execution_mode are pre-stripped at generation
    (gen_strategy_defaults.py) — regenerate + redeploy the JSON whenever
    DEFAULT_STRATEGY_CONFIGS changes in the app."""
    global _strategy_defaults_cache
    if _strategy_defaults_cache:
        return _strategy_defaults_cache
    # Never cache a failed/empty read — if the JSON lands on disk later
    # (e.g. deployed after server start), the next request picks it up
    # without a service restart.
    try:
        data = json.loads(_STRATEGY_DEFAULTS_FILE.read_text())
        if isinstance(data, dict) and data:
            _strategy_defaults_cache = data
            return data
    except Exception:
        pass
    return {}


# ── CONTACT_INFO ── minimal shape guard; both fields are optional and
# admin-entered, so this only catches obvious typos, not formats.
def _validate_contact(phone: str | None, email: str | None) -> None:
    if email and "@" not in email:
        raise HTTPException(status_code=400, detail="email must contain '@'")


def _validate_config_overrides(co: dict) -> None:
    if not isinstance(co, dict):
        raise HTTPException(status_code=400,
                            detail="config_overrides must be an object")
    unknown = sorted(set(co.keys()) - set(strategy_catalog.strategies()))
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"config_overrides: unknown strategy id(s) {unknown}")
    for sid, patch in co.items():
        if not isinstance(patch, dict):
            raise HTTPException(
                status_code=400,
                detail=f"config_overrides[{sid}] must be an object")
    size = len(json.dumps(co, separators=(",", ":")))
    if size > CONFIG_OVERRIDES_MAX_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"config_overrides too large ({size}B > "
                   f"{CONFIG_OVERRIDES_MAX_BYTES}B) — it rides inside the "
                   f"signed token, keep it lean")
# ── CFG_OVERRIDE END ──────────────────────────────────────────────────


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def _require_admin(x_admin_secret: str | None):
    if not x_admin_secret or not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(status_code=401, detail="invalid admin secret")


def _denied(status: str, message: str) -> dict:
    """Denial responses are HTTP 200 with an explicit status - the desktop
    client switches on `status`, and transport-level errors stay reserved
    for actual connectivity problems (grace-window logic depends on this)."""
    return {"status": status, "message": message, "server_time": int(time.time())}


def _issue(lic: dict, machine_id: str) -> dict:
    # ── CFG_OVERRIDE (role-level) BEGIN ──
    # ONE global override set for ALL non-admin licenses, injected at mint
    # time. Clients are untouched: they already read
    # entitlements.config_overrides from the signed token. Admin tokens
    # never carry it (client-side D3 immunity is the backstop). Any
    # config_overrides stored per-license is ignored — superseded here.
    ent = dict(lic["entitlements"])
    ent.pop("config_overrides", None)   # kill legacy per-license values
    if ent.get("ui_level") != "admin":
        g = db.get_global_overrides()
        if g:
            ent["config_overrides"] = g
        # ── MAX_LOTS ── every non-admin token carries a lots cap. Legacy
        # licenses stored max_lots 0 (= "unlimited" in the old semantics);
        # floor those to the default so the cap is retroactive without a DB
        # migration. NOTE: for non-admin there is no "unlimited" anymore —
        # to effectively uncap a user, set a large explicit value (e.g. 999).
        if not ent.get("max_lots"):
            ent["max_lots"] = DEFAULT_NON_ADMIN_MAX_LOTS
    # ── CFG_OVERRIDE (role-level) END ──
    minted = signing.mint_token(
        license_key=lic["key"],
        machine_id=machine_id,
        tier=lic["tier"],
        entitlements=ent,
        license_expiry_epoch=db.expiry_epoch(lic["expires_at"]),
    )
    db.touch_heartbeat(lic["key"])
    return {
        "status": "ok",
        "token": minted["token"],
        "token_exp": minted["exp"],
        "server_time": minted["iat"],
        "tier": lic["tier"],
        "entitlements": ent,
        "license_expires_at": lic["expires_at"],
        "label": lic["label"],
    }


def _validate_common(lic: dict | None) -> dict | None:
    """Checks shared by activate + heartbeat. Returns a denial dict or None."""
    if lic is None:
        return _denied("unknown_key", "License key not found")
    if lic["revoked"]:
        return _denied("revoked", "License has been revoked")
    if db.is_expired(lic["expires_at"]):
        return _denied("expired", f"License expired on {lic['expires_at']}")
    return None


def _bound_here(lic: dict, req) -> dict | None:
    """── MACHINE_ID_HW_20261119 ── the licence (re-read) when it is bound to
    req.machine_id, moving it there first if it is still bound to
    req.legacy_machine_id; None when it is bound to another machine."""
    if lic["machine_id"] == req.machine_id:
        return lic
    legacy = req.legacy_machine_id
    if legacy and legacy != req.machine_id and lic["machine_id"] == legacy:
        if db.migrate_machine(lic["key"], legacy, req.machine_id):
            notify.notify_machine_migrated(lic["label"], lic["key"], legacy, req.machine_id)
        lic = db.get_license(lic["key"])
        if lic and lic["machine_id"] == req.machine_id:
            return lic
    return None


# --------------------------------------------------
# DEVICE ENDPOINTS
# --------------------------------------------------

@app.post("/activate")
def activate(req: DeviceRequest):
    lic = db.get_license(req.key.strip().upper())
    denial = _validate_common(lic)
    if denial:
        return denial

    if lic["machine_id"]:
        lic = _bound_here(lic, req)   # ── MACHINE_ID_HW_20261119 ──
        if lic is None:
            return _denied(
                "machine_mismatch",
                "License is already activated on another machine. "
                "Ask the admin to rebind it.",
            )

    if not lic["machine_id"]:
        db.bind_machine(lic["key"], req.machine_id, req.legacy_machine_id)   # MACHINE_ID_HW_20261119
        lic = db.get_license(lic["key"])
        # First-time binding -> ping the admin on Telegram (fire-and-forget)
        notify.notify_activation(lic["label"], lic["tier"], lic["key"], req.machine_id)

    return _issue(lic, req.machine_id)


@app.post("/heartbeat")
def heartbeat(req: DeviceRequest):
    lic = db.get_license(req.key.strip().upper())
    denial = _validate_common(lic)
    if denial:
        return denial

    if not lic["machine_id"]:
        return _denied("not_activated", "License not activated - call /activate first")

    lic = _bound_here(lic, req)   # ── MACHINE_ID_HW_20261119 ──
    if lic is None:
        return _denied("machine_mismatch", "License is bound to a different machine")

    return _issue(lic, req.machine_id)


# ── LIVENESS 2026-09-01 ── dead-man's switch. Same key/machine validation
# as /heartbeat; on success the record is stored and the watcher thread
# (liveness_watch) decides whether to alert. Never issues a license token.
@app.post("/liveness")
def liveness(req: LivenessRequest):
    lic = db.get_license(req.key.strip().upper())
    denial = _validate_common(lic)
    if denial:
        return denial
    # ── MACHINE_ID_HW_20261119 ── either id; the move itself happens on /heartbeat
    if not lic["machine_id"] or lic["machine_id"] not in (req.machine_id, req.legacy_machine_id):
        return _denied("machine_mismatch", "License is bound to a different machine")
    tg = req.telegram if isinstance(req.telegram, dict) else None
    if tg is not None:
        tg = {"bot_token": str(tg.get("bot_token") or "")[:128],
              "chat_id": str(tg.get("chat_id") or "")[:64]}
    liveness_watch.record(req.key.strip().upper(), req.machine_id,
                          req.label, tg, [str(h)[:10] for h in req.holidays][:120])
    return {"ok": True}


# ── ENGINE_LEASE_20261208 ── (TD-172) one LIVE engine per broker account.
# Same key/machine validation as /liveness; the holder is the licence key and
# the machine it is bound to. Answers {ok, granted, holder, ...} (engine_lease.py).
_HEX32 = re.compile(r"^[0-9a-f]{32}$")


@app.post("/engine_lease")
def engine_lease_route(req: EngineLeaseRequest):
    lic = db.get_license(req.key.strip().upper())
    denial = _validate_common(lic)
    if denial:
        return denial
    if not lic["machine_id"] or lic["machine_id"] not in (req.machine_id, req.legacy_machine_id):
        return _denied("machine_mismatch", "License is bound to a different machine")
    if not _HEX32.match(req.account) or req.action not in ("claim", "release"):
        raise HTTPException(400, "account must be 32 hex characters; action claim or release")
    if req.action == "release":
        return engine_lease.release(req.account, lic["key"], lic["machine_id"])
    return engine_lease.claim(req.account, lic["key"], lic["machine_id"], req.label or lic["label"])


@app.get("/admin/engine_leases")
def admin_engine_leases(x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    return engine_lease.snapshot()


# ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) a VPS's nightly slim backup (vps_backups.py).
# Body: the .tar.gz itself. Headers: X-Scalp-Key, X-Scalp-Machine (the machine the
# licence is bound to), X-Scalp-Label. HTTPS only (middleware); Caddy allows 1 GB here.
@app.post("/backup/upload")
async def backup_upload(request: Request, x_scalp_key: str = Header(default=""),
                        x_scalp_machine: str = Header(default=""), x_scalp_label: str = Header(default=""),
                        content_length: int = Header(default=0)):
    lic = db.get_license(x_scalp_key.strip().upper()) if x_scalp_key else None
    denial = _validate_common(lic)
    if denial:
        return JSONResponse(status_code=403, content=denial)
    if not lic["machine_id"] or lic["machine_id"] != x_scalp_machine.strip():
        return JSONResponse(status_code=403, content=_denied("machine_mismatch", "License is bound to a different machine"))
    try:
        vps_backups.precheck(content_length)
    except vps_backups.Refused as e:
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    path, f = vps_backups.incoming_file()
    got = 0
    try:
        with f:
            async for chunk in request.stream():
                got += len(chunk)
                if got > min(content_length, vps_backups.MAX_BYTES):
                    raise vps_backups.Refused(413, "more data than Content-Length")
                f.write(chunk)
        if got != content_length:
            raise vps_backups.Refused(400, f"upload incomplete ({got} of {content_length} bytes)")
        out = await asyncio.to_thread(vps_backups.store, lic["key"], lic["machine_id"],
                                      (x_scalp_label or lic["label"] or "")[:64], path, None, notify.send)
        return out
    except vps_backups.Refused as e:
        path.unlink(missing_ok=True)
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    except Exception:
        path.unlink(missing_ok=True)
        raise


@app.get("/admin/vps_backups")
def admin_vps_backups(x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    snap = vps_backups.snapshot()
    for row in snap["backups"]:                     # ── TRUST_MIRROR_20261217 ── is its mirror switched on
        row["mirror"] = vps_mirror.is_allowed(row["id"])
    return snap


@app.get("/admin/vps_backups/{slot}/{which}")
def admin_vps_backup_file(slot: str, which: str, x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    p = vps_backups.file_for(slot, which)
    if p is None:
        raise HTTPException(404, "no such backup")
    return FileResponse(p, media_type="application/gzip", filename=f"scalp-vps-{slot}-{which}.tar.gz")


# ── TRUST_MIRROR_20261217 ── (TD-276) a read-only, filtered mirror of a VPS's latest backup for an ADMIN
# licence on the machine it is bound to (vps_mirror.py). Off per backup until the admin records the owner's
# consent; allow-listed members only; 6 file pulls a day per caller; every call audited. HTTPS only.
class MirrorConsent(StrictModel):
    allow: bool


def _mirror_caller(key: str, machine: str) -> dict | None:
    lic = db.get_license(key.strip().upper()) if key else None
    if (_validate_common(lic) or not lic["machine_id"] or lic["machine_id"] != machine.strip()
            or (lic["entitlements"] or {}).get("ui_level") != "admin"):
        return None
    return lic


def _mirror_refused(action: str, key: str, target: str = ""):
    vps_mirror.audit(action, vps_backups.slot_of(key) if key else "-", "", target[:32], "refused")
    return JSONResponse(status_code=403, content={"ok": False, "error": "an admin licence on its own machine is required"})


@app.get("/mirror/list")
def mirror_list(x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):
    lic = _mirror_caller(x_scalp_key, x_scalp_machine)
    if lic is None:
        return _mirror_refused("list", x_scalp_key)
    rows = vps_mirror.sources()
    vps_mirror.audit("list", vps_backups.slot_of(lic["key"]), lic["label"], "", f"{len(rows)} offered")
    return {"ok": True, "sources": rows, "pulls_per_day": vps_mirror.PULLS_PER_DAY}


@app.get("/mirror/latest")
def mirror_latest(id: str = "", x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):
    lic = _mirror_caller(x_scalp_key, x_scalp_machine)
    if lic is None:
        return _mirror_refused("pull", x_scalp_key, id)
    who = vps_backups.slot_of(lic["key"])
    if not vps_mirror.is_allowed(id):
        vps_mirror.audit("pull", who, lic["label"], id[:32], "not offered")
        return JSONResponse(status_code=404, content={"ok": False, "error": "no such backup"})
    try:
        vps_mirror.take_pull(who)
    except vps_backups.Refused as e:
        vps_mirror.audit("pull", who, lic["label"], id, "limit")
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    try:
        p, info = vps_mirror.build(id)
    except vps_backups.Refused as e:
        vps_mirror.audit("pull", who, lic["label"], id, f"failed {e.code}")
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    vps_mirror.audit("pull", who, lic["label"], id, "ok", p.stat().st_size)
    return FileResponse(p, media_type="application/gzip", filename=f"scalp-mirror-{id}.tar.gz",
                        headers={"X-Mirror-Latest-At": str(info.get("latest_at") or "")})


@app.post("/admin/vps_backups/{slot}/mirror")
def admin_vps_backup_mirror(slot: str, req: MirrorConsent, x_admin_secret: str = Header(default="")):
    _require_admin(x_admin_secret)
    try:
        return vps_mirror.set_allowed(slot, req.allow)
    except vps_backups.Refused as e:
        raise HTTPException(e.code, str(e))


@app.get("/admin/mirror_audit")
def admin_mirror_audit(n: int = 200, x_admin_secret: str = Header(default="")):
    _require_admin(x_admin_secret)
    return {"audit": vps_mirror.audit_tail(n)}


# ── SNX_HANDOUT_20261230 ── (TD-427) Sphinx's option history (sphinx_days.py): the admin's Mac brings it every evening, a
# machine whose licence may run Sphinx fetches the days it lacks. Key and machine in the headers, HTTPS only.
# ── EMBER_F_20270101 ── (TD-438) the same three doors under /ember for Ember's days: the first word of the address says whose.
def _days_kind(request: Request):
    return sphinx_days.KINDS[request.url.path.split("/")[1]]


def _sphinx_caller(key: str, machine: str, kind) -> dict | None:
    lic = db.get_license(key.strip().upper()) if key else None
    if _validate_common(lic) or not lic["machine_id"] or lic["machine_id"] != machine.strip() or not sphinx_days.may_run(lic["entitlements"], kind):
        return None
    return lic


def _sphinx_no(code: int, why: str):
    return JSONResponse(status_code=code, content={"ok": False, "error": why})


@app.get("/sphinx/days")
@app.get("/ember/days")
def sphinx_days_list(request: Request, rules: int = 0, x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):
    kind = _days_kind(request)
    if _sphinx_caller(x_scalp_key, x_scalp_machine, kind) is None:
        return _sphinx_no(403, f"a licence with {kind.name} on its own machine is required")
    m = sphinx_days.meta_of(rules, kind)
    return {"ok": True, **m} if m else _sphinx_no(404, "no days for this version")


@app.get("/sphinx/lines")
@app.get("/ember/lines")
def sphinx_days_lines(request: Request, rules: int = 0, ix: str = "", x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):
    kind = _days_kind(request)
    lic = _sphinx_caller(x_scalp_key, x_scalp_machine, kind)
    if lic is None:
        return _sphinx_no(403, f"a licence with {kind.name} on its own machine is required")
    try:
        blob, m = sphinx_days.part(rules, ix, kind)
        sphinx_days.count(f"{kind.name} get", vps_backups.slot_of(lic["key"]))
    except sphinx_days.Refused as e:
        return _sphinx_no(e.code, str(e))
    return Response(blob, media_type="application/gzip", headers={f"X-{kind.name}-Sha256": m["sha256"]})


@app.post("/sphinx/days")
@app.post("/ember/days")
async def sphinx_days_put(request: Request, x_scalp_key: str = Header(default=""), x_scalp_machine: str = Header(default="")):
    lic = _mirror_caller(x_scalp_key, x_scalp_machine)         # an admin licence on its own machine
    if lic is None:
        return _sphinx_no(403, "an admin licence on its own machine is required")
    kind = _days_kind(request)
    try:
        sphinx_days.count(f"{kind.name} put", vps_backups.slot_of(lic["key"]))
        buf = bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) > sphinx_days.MAX_BYTES:
                raise sphinx_days.Refused(413, "too large")
        return {"ok": True, **await asyncio.to_thread(sphinx_days.store, bytes(buf), None, kind)}
    except sphinx_days.Refused as e:
        return _sphinx_no(e.code, str(e))


# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) a VPS's day log (vps_logs.py), kept 14 days.
# Body: the gzipped log. Headers: X-Scalp-Key, X-Scalp-Machine (the machine the licence
# is bound to), X-Scalp-Day (YYYY-MM-DD), X-Scalp-Label. HTTPS only; Caddy allows 32 MB here.
@app.post("/logs/upload")
async def logs_upload(request: Request, x_scalp_key: str = Header(default=""),
                      x_scalp_machine: str = Header(default=""), x_scalp_day: str = Header(default=""),
                      x_scalp_label: str = Header(default=""), content_length: int = Header(default=0)):
    lic = db.get_license(x_scalp_key.strip().upper()) if x_scalp_key else None
    denial = _validate_common(lic)
    if denial:
        return JSONResponse(status_code=403, content=denial)
    if not lic["machine_id"] or lic["machine_id"] != x_scalp_machine.strip():
        return JSONResponse(status_code=403, content=_denied("machine_mismatch", "License is bound to a different machine"))
    try:
        vps_logs.check_day(x_scalp_day)
        vps_logs.precheck(content_length)
    except vps_backups.Refused as e:
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    path, f = vps_logs.incoming_file()
    got = 0
    try:
        with f:
            async for chunk in request.stream():
                got += len(chunk)
                if got > min(content_length, vps_logs.MAX_BYTES):
                    raise vps_backups.Refused(413, "more data than Content-Length")
                f.write(chunk)
        if got != content_length:
            raise vps_backups.Refused(400, f"upload incomplete ({got} of {content_length} bytes)")
        return await asyncio.to_thread(vps_logs.store, lic["key"], lic["machine_id"],
                                       (x_scalp_label or lic["label"] or "")[:64], x_scalp_day, path)
    except vps_backups.Refused as e:
        path.unlink(missing_ok=True)
        return JSONResponse(status_code=e.code, content={"ok": False, "error": str(e)})
    except Exception:
        path.unlink(missing_ok=True)
        raise


@app.get("/admin/vps_logs")
def admin_vps_logs(x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    return vps_logs.snapshot()


@app.get("/admin/vps_logs/{slot}/{day}")
def admin_vps_log_file(slot: str, day: str, x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    p = vps_logs.file_for(slot, day)
    if p is None:
        raise HTTPException(404, "no such log")
    return FileResponse(p, media_type="application/gzip", filename=f"scalp-vps-{slot}-{day}.log.gz")


@app.get("/admin/liveness")
def admin_liveness(x_admin_secret: str = Header(default="")):
    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):
        raise HTTPException(403, "forbidden")
    return liveness_watch.snapshot()


# --------------------------------------------------
# ADMIN ENDPOINTS
# --------------------------------------------------

@app.post("/admin/create")
def admin_create(req: CreateRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    _validate_contact(req.phone, req.email)   # ── CONTACT_INFO ──
    override = {}
    if req.strategies is not None:
        override["strategies"] = req.strategies
    if req.max_lots is not None:
        override["max_lots"] = req.max_lots
    try:
        lic = db.create_license(
            label=req.label,
            tier=req.tier,
            days=req.days,
            entitlements_override=override or None,
            notes=req.notes,
            phone=req.phone.strip(),   # ── CONTACT_INFO ──
            email=req.email.strip(),   # ── CONTACT_INFO ──
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "license": lic}


class GlobalOverridesRequest(StrictModel):
    config_overrides: dict


@app.get("/admin/global_overrides")
def admin_get_global_overrides(x_admin_secret: str | None = Header(default=None)):
    """── CFG_OVERRIDE (role-level) ── current set for ALL non-admin users."""
    _require_admin(x_admin_secret)
    return {"status": "ok", "config_overrides": db.get_global_overrides()}


@app.post("/admin/global_overrides")
def admin_set_global_overrides(req: GlobalOverridesRequest,
                               x_admin_secret: str | None = Header(default=None)):
    """── CFG_OVERRIDE (role-level) ── replace the set. {} clears (stop
    enforcing; sticky values remain on client machines per D1). Reaches
    every non-admin machine at its next heartbeat (≤6h) or app restart."""
    _require_admin(x_admin_secret)
    _validate_config_overrides(req.config_overrides)
    db.set_global_overrides(req.config_overrides)
    return {"status": "ok", "config_overrides": db.get_global_overrides()}


@app.get("/admin/strategy_defaults")
def admin_strategy_defaults(x_admin_secret: str | None = Header(default=None)):
    """── CFG_OVERRIDE ── default config templates for the overrides editor."""
    _require_admin(x_admin_secret)
    return {"status": "ok", "defaults": _load_strategy_defaults()}


@app.get("/admin/strategies")
def admin_strategies(x_admin_secret: str | None = Header(default=None)):
    """── LICENSE_STRATEGY_LIST_20261228 ── (TD-391) every strategy a licence can be given: the list this server was deployed
    with, plus what the newest app release added. `release_error` says why the release could not be read."""
    _require_admin(x_admin_secret)
    strategy_catalog.refresh()
    return {"status": "ok", "strategies": list(strategy_catalog.strategies().values()),
            "release_error": strategy_catalog.error()}


@app.get("/admin/list")
def admin_list(x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return {"status": "ok", "licenses": db.list_licenses()}


@app.post("/admin/revoke")
def admin_revoke(req: KeyRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    if not db.set_revoked(req.key.strip().upper(), True):
        raise HTTPException(status_code=404, detail="key not found")
    return {"status": "ok"}


@app.post("/admin/unrevoke")
def admin_unrevoke(req: KeyRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    if not db.set_revoked(req.key.strip().upper(), False):
        raise HTTPException(status_code=404, detail="key not found")
    return {"status": "ok"}


@app.post("/admin/extend")
def admin_extend(req: ExtendRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    lic = db.extend_license(req.key.strip().upper(), req.days)
    if not lic:
        raise HTTPException(status_code=404, detail="key not found")
    return {"status": "ok", "license": lic}


@app.post("/admin/update")
def admin_update(req: UpdateRequest, x_admin_secret: str | None = Header(default=None)):
    """Update tier / entitlements / expiry on an EXISTING license.
    Reaches the running app at its next heartbeat (<=6h); strategy launch
    changes take effect at the app's next restart."""
    _require_admin(x_admin_secret)
    if req.ui_level is not None and req.ui_level not in ("admin", "standard"):
        raise HTTPException(status_code=400, detail="ui_level must be 'admin' or 'standard'")
    _validate_contact(req.phone, req.email)   # ── CONTACT_INFO ──
    label = None   # ── LICENSE_EDIT_USER_20261226 ── checked before anything is written
    if req.label is not None:
        label = req.label.strip()
        if not label:
            raise HTTPException(status_code=400, detail="the name cannot be empty")
        try:
            onboard.check_idle(_onb_key(req.key))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    patch = {}
    if req.strategies is not None:
        patch["strategies"] = req.strategies
    if req.max_lots is not None:
        patch["max_lots"] = req.max_lots
    if req.live_trading is not None:
        patch["live_trading"] = req.live_trading
    if req.ui_level is not None:
        patch["ui_level"] = req.ui_level
    try:
        lic = db.update_license(
            req.key.strip().upper(),
            tier=req.tier,
            expires_at=req.expires_at,
            entitlements_patch=patch or None,
            notes=req.notes,
            phone=req.phone.strip() if req.phone is not None else None,   # ── CONTACT_INFO ──
            email=req.email.strip() if req.email is not None else None,   # ── CONTACT_INFO ──
            label=label,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if lic is None:
        raise HTTPException(status_code=404, detail="key not found")
    if label is not None:
        onboard.rename(lic["key"], label)
    return {"status": "ok", "license": lic}


@app.post("/admin/rebind")
def admin_rebind(req: KeyRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    if not db.rebind(req.key.strip().upper()):
        raise HTTPException(status_code=404, detail="key not found")
    return {"status": "ok", "message": "Machine binding cleared - next /activate rebinds"}


@app.post("/admin/set_min_version")
def admin_set_min_version(req: SetMinVersionRequest, x_admin_secret: str | None = Header(default=None)):
    """Set the lowest app version considered current. Apps below this show
    a soft 'update available' banner (advisory only - never blocks trading).
    Set it to a version you have actually published, never ahead of it.
    ── MIN_VER_GUARD_20261219 ── (DEF-224) only X.Y.Z, and only a release whose update manifest can be read (0.0.0 turns
    the nudge off). "12.100" was once saved: every machine looked out of date and no update could be had."""
    _require_admin(x_admin_secret)
    v = req.min_version.strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise HTTPException(status_code=400, detail=f"not a version: {v!r} (write all three numbers, e.g. 12.0.100)")
    if v != "0.0.0":
        try:   # read afresh (not update_pin's cache), so a release published a minute ago is seen
            m = update_pin.fetch(update_pin.MANIFEST_URL.format(version=v, target="linux", arch="x86_64"))
            if not isinstance(m, dict) or not m.get("platforms"):
                raise ValueError("no platforms in it")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"release v{v} is not published (its update manifest cannot be "
                                                        f"read: {str(e)[:120]}); nothing was changed")
    server_meta.set_min_version(v)
    return {"status": "ok", "min_version": server_meta.get_min_version()}


# --------------------------------------------------
# ADMIN WEB DASHBOARD
# --------------------------------------------------
# Single static page; the page itself is public, but every data call it
# makes hits /admin/* and therefore requires the X-Admin-Secret header,
# entered on the page's login screen (held in sessionStorage only).

# ── PORTAL_USERS_ADMIN_20261127 ── (TD-113) Fleet Monitor portal accounts.
# Forwarded to the monitor's internal API on 127.0.0.1 (portal_users.py); the
# monitor owns the accounts. Invites / resets return a one-time HTTPS link.
_PORTAL_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")


class PortalInviteRequest(BaseModel):
    username: str = Field(max_length=40)
    role: str = Field(default="viewer", max_length=10)


class PortalActionRequest(BaseModel):
    username: str = Field(max_length=40)
    action: str = Field(max_length=20)


def _portal(status_and_body):
    status, body = status_and_body
    if status >= 400 or not body.get("ok"):
        raise HTTPException(status_code=status if status >= 400 else 502,
                            detail=str(body.get("error") or "Fleet Monitor error"))
    return body


@app.get("/admin/portal/users")
def admin_portal_users(x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return _portal(portal_users.forward("GET", "/internal/users"))


@app.post("/admin/portal/invite")
def admin_portal_invite(req: PortalInviteRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return _portal(portal_users.forward("POST", "/internal/users/invite",
                                        {"username": req.username.strip().lower(), "role": req.role}))


@app.post("/admin/portal/action")
def admin_portal_action(req: PortalActionRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    name = req.username.strip().lower()
    if not _PORTAL_NAME.match(name):
        raise HTTPException(400, "bad username")
    if req.action not in portal_users.ACTIONS:
        raise HTTPException(400, "unknown action")
    return _portal(portal_users.forward("POST", f"/internal/users/{name}/{req.action}"))


# ── FLEET_FROM_LICENSE_ADMIN_20261127 ── fleet in / out per licence, from the licence row's Actions
class PortalFleetRequest(BaseModel):
    key: str = Field(max_length=64)
    membership: str | None = Field(default=None, max_length=8)
    relay: bool | None = None       # ── FLEET_ADMIN_IN_LICENSE_20261130 ── the machine's "Send to <channel>" switch
    enabled: bool | None = None     # ── FLEET_ADMIN_IN_LICENSE_20261130 ── Pause / Resume its sending
    trades: bool | None = None      # ── TRADES_CHANNEL_20261216 ── (TD-252) its LIVE trades to <channel>


@app.get("/admin/portal/fleet")
def admin_portal_fleet(x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return _portal(portal_users.forward("GET", "/internal/fleet"))


@app.post("/admin/portal/fleet")
def admin_portal_fleet_set(req: PortalFleetRequest, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    key = req.key.strip().upper()
    if not re.match(r"^[A-Z0-9-]{4,64}$", key):
        raise HTTPException(400, "bad licence key")
    # ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) one change per call: membership, the channel switch, or Pause
    given = {k: v for k, v in (("membership", req.membership), ("relay", req.relay), ("enabled", req.enabled),
                               ("trades", req.trades)) if v is not None}   # ── TRADES_CHANNEL_20261216 ──
    if len(given) != 1:
        raise HTTPException(400, "send exactly one of membership / relay / enabled / trades")
    if "membership" in given and given["membership"] not in ("in", "out"):
        raise HTTPException(400, "membership must be in or out")
    body = {k: (1 if v is True else 0 if v is False else v) for k, v in given.items()}
    return _portal(portal_users.forward("POST", f"/internal/fleet/{key}", body))


# ── VPS_ONBOARD_20261215 BEGIN ── (TD-231) "+ New user": the licence plus, optionally, a VPS this droplet sets up
# (onboard.py runs the steps in a thread; state in licenses.db). Every route is admin-only and, like all /admin/*,
# HTTPS-only. The Tailscale API key is write-only here: no route ever returns it.
import onboard   # noqa: E402

_ONB_KEY = re.compile(r"^[A-Z0-9-]{4,64}$")


class OnboardStart(StrictModel):
    license: CreateRequest
    vps: dict | None = None
    support_contact: str | None = Field(default=None, max_length=200)   # ── ONBOARD_NAMES_20261215 ── welcome sheet; kept for the next user


class OnboardIp(StrictModel):
    ip: str = Field(max_length=15)


class OnboardText(StrictModel):
    value: str = Field(default="", max_length=300)


class OnboardAction(StrictModel):
    action: str = Field(max_length=20)


def _onb_key(key: str) -> str:
    key = (key or "").strip().upper()
    if not _ONB_KEY.match(key):
        raise HTTPException(400, "bad licence key")
    return key


@app.get("/admin/onboard/setup")
def admin_onboard_setup(x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return onboard.setup_info()


@app.post("/admin/onboard/tailscale_key")
def admin_onboard_ts_key(req: OnboardText, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    try:
        onboard.set_ts_api_key(req.value)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"status": "ok", "tailscale_key_present": True}


@app.post("/admin/onboard/support_contact")
def admin_onboard_contact(req: OnboardText, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    db.set_setting("onboard_support_contact", req.value.strip())
    return {"status": "ok"}


@app.post("/admin/onboard/test")
def admin_onboard_test(req: OnboardIp, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return onboard.test_connection(req.ip.strip())


@app.post("/admin/onboard/start")
def admin_onboard_start(req: OnboardStart, x_admin_secret: str | None = Header(default=None)):
    """The New user form: the VPS box is checked first, so a refused box creates no licence."""
    _require_admin(x_admin_secret)
    _validate_contact(req.license.phone, req.license.email)
    vps = None
    if req.vps is not None:
        tier = (req.license.tier or "STANDARD").upper()
        strategies = (req.license.strategies if req.license.strategies is not None
                      else list((db.TIER_DEFAULTS.get(tier) or {}).get("strategies") or []))
        cap = None if tier == "ADMIN" else (req.license.max_lots or 5)
        try:
            vps = onboard.clean_vps(req.vps, strategies, cap)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not onboard.ts_api_key():
            raise HTTPException(400, "no Tailscale API key on the droplet yet — paste one in the VPS box first")
        try:   # ── ONBOARD_NAMES_20261215 ──
            onboard.check_name_free(vps["hostname"], req.license.label)
        except ValueError as e:
            raise HTTPException(400, str(e))
    contact = (req.support_contact or "").strip()   # ── ONBOARD_NAMES_20261215 ── entered once, prefilled after
    if not contact and not str(db.get_setting("onboard_support_contact", "") or "").strip():
        raise HTTPException(400, "enter the support contact for the welcome sheet (it is kept for the next user)")
    if contact:
        db.set_setting("onboard_support_contact", contact)
    out = admin_create(req.license, x_admin_secret)
    st = onboard.start(out["license"], vps)
    return {"status": "ok", "license": out["license"], "job": st}


@app.get("/admin/onboard/jobs")
def admin_onboard_jobs(x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    return {"jobs": onboard.jobs()}


@app.get("/admin/onboard/{key}")
def admin_onboard_job(key: str, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    st = onboard.job(_onb_key(key))
    if not st:
        raise HTTPException(404, "no setup for this licence")
    return st


@app.post("/admin/onboard/{key}/retry")
def admin_onboard_retry(key: str, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    try:
        return onboard.retry(_onb_key(key))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/admin/onboard/{key}/action")
def admin_onboard_action(key: str, req: OnboardAction, x_admin_secret: str | None = Header(default=None)):
    """Later, from the licence row: check (the checks again), reinvite (a new share invite), remove_vps."""
    _require_admin(x_admin_secret)
    if req.action not in ("check", "reinvite", "remove_vps"):
        raise HTTPException(400, "unknown action")
    try:
        return onboard.action(_onb_key(key), req.action)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))


# ── LICENSE_EDIT_USER_20261226 ── (DEF-324) the Tailscale email of a server already set up
@app.post("/admin/onboard/{key}/share_email")
def admin_onboard_share_email(key: str, req: OnboardText, x_admin_secret: str | None = Header(default=None)):
    _require_admin(x_admin_secret)
    try:
        return onboard.set_share_email(_onb_key(key), req.value)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(502, str(e))
# ── VPS_ONBOARD_20261215 END ──


ADMIN_UI_FILE = Path(__file__).resolve().parent / "admin_ui.html"


@app.get("/admin/ui")
def admin_ui():
    if ADMIN_UI_FILE.exists():
        return HTMLResponse(ADMIN_UI_FILE.read_text())
    return HTMLResponse(
        "<h3>admin_ui.html not found next to server.py — "
        "re-run the deploy script (it copies it).</h3>",
        status_code=404,
    )


# --------------------------------------------------
# MIN VERSION (app self-update nudge)
# --------------------------------------------------
# PUBLIC read: the desktop app calls this at startup and compares against
# its own version. It is advisory only on the client (fail-open) — the app
# shows an "update available" banner, it does NOT stop trading. Returns
# {"min_version": null} when unset (meaning: no minimum, all versions OK).

@app.get("/min_version")
def min_version():
    return {"min_version": server_meta.get_min_version()}


# ── UPDATE_PIN_20261208 ── (TD-173) PUBLIC: what the updater installs. An app below Min App Ver
# gets the Min App Ver release's update (Tauri dynamic-server format); anything else is 204.
# Publishing a release changes nothing for users until Min App Ver names it.
@app.get("/update/{target}/{arch}/{current_version}")
def update_pin_route(target: str, arch: str, current_version: str):
    from fastapi.responses import Response
    code, body = update_pin.answer(target, arch, current_version, server_meta.get_min_version())
    if code == 204:
        return Response(status_code=204)
    return JSONResponse(status_code=code, content=body)


# --------------------------------------------------
# HEALTH
# --------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok", "service": "scalp-license", "server_time": int(time.time())}


# --------------------------------------------------
# ENTRYPOINT
# --------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, log_level="info", access_log=False)