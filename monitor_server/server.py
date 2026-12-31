"""
Scalp Fleet Monitor — ── FLEET_MONITOR_20261127 ── (TD-110)

One read-only portal where Anbu and invited friends watch every install's
LIVE trades, critical alerts, daily summary and trade history. Runs on the
license droplet as its OWN service (scalp-monitor, 127.0.0.1:9200) with its
OWN database, behind Caddy (HTTPS on 443): a fault here can never touch the
license server that every app depends on.

  POST /api/v1/ingest      apps: {key, machine_id, legacy_machine_id?, app_version,
                           epoch, events:[{seq,ts,kind,data}], snapshot?, dropped}
                           → {ok, acked, enabled}; 401 unknown key / machine
  GET  /healthz            uptime check
  GET  /login  POST /login POST /logout
  GET  /                   Fleet: one card per install (auto-refresh 30 s)
  GET  /alerts             alerts, filter + "Got it" (POST /alerts/{id}/ack, all shown: POST /alerts/ack-all ── UI_FLEET_20261225 ──)
  GET  /trades  /trades.csv  LIVE legs from each machine's trade tables
  GET  /timeline           every event of a day, in order (investigation)
  GET  /day                daily summary per machine + fleet
  (── FLEET_ADMIN_IN_LICENSE_20261130 ── no admin routes on the portal: approve / remove / channel switch / pause are done on the
   License Admin page, through the internal API below)
  GET/POST /setup/{token}  one-time link: the invited person sets password + authenticator
  ── SUPPORT_DOOR_20261214 ── (TD-176 piece 6) the support door
  GET  /machine/{key}/support?tab=   Health (everyone) · Logs · Settings · Actions · Audit (admins): ask the machine, see answers
  POST /machine/{key}/support/ask    a request (kind + fields) → waits for the machine's shipper (its ingest reply carries it)
  ── LOG_AGENT_20261215 ── (TD-235) the nightly health check, done by a scheduled Claude task on Anbu's plan
  GET  /api/v1/support/digest?day=   every machine's alerts (with the known-cause diagnosis) + VPS day-log errors (admin token)
  POST /api/v1/support/report        the report it writes back → the Health page + the Telegram targets
  GET  /health                       the reports
  ── STOCK_SCREENER_20261231 ── (TD-434) GET /screener?day=&any=1 and /api/v1/app/screener; POST /api/v1/screener/highs (the admin's Mac)
  POST /machine/{key}/support/token  new | revoke a personal admin token for the scalp-support command
  GET  /api/v1/support/machines, POST /api/v1/support/{key}/ask, GET /api/v1/support/{key}/result/{id}
                           the same door for scalp-support (Authorization: Bearer sst_… of a portal admin)
  ── FLEET_IN_APP_20261216 ── (TD-260) the Fleet page inside the Scalp app (admin licences; app_fleet.py)
  POST /api/v1/app/login   {username, password, code} → {ok, token, username, role}: the website's own sign-in (auth.login)
  GET  /api/v1/app/fleet   the Fleet dashboard as data (Authorization: Bearer <that token>)
  POST /api/v1/app/logout  ends that session
  ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support in the app: GET /api/v1/app/support, GET /api/v1/app/support/{key}?tab=,
  POST /api/v1/app/support/{key}/ask and /save; a change also needs a fresh 6-digit code (auth.fresh_code)
  ── FLEET_SOUNDS_20261217 ── (TD-265) GET /api/v1/sounds?after=&t= (the website's session) and /api/v1/app/sounds (the app's
  token): what to sound since a cursor (sounds.py: entries, positive / negative exits without wings, criticals, offline)

── PORTAL_USERS_ADMIN_20261127 ── accounts are managed from the License Admin page
(license server :9100 → /admin/portal/*), which calls the internal API below on
127.0.0.1 with the token in secrets/internal_token.txt. Caddy never forwards
/internal/* (404 there), and the token is required anyway. users.py still works.
  GET  /internal/users                    accounts + pending links
  POST /internal/users/invite             {username, role} → {url, expires}
  POST /internal/users/{name}/{action}    reset | disable | enable | unlock | remove | cancel_invite
                                         | make_admin | make_viewer   ── PORTAL_ROLE_20261215 ── role in place
  GET  /internal/fleet                    every machine's fleet status by licence key   ── FLEET_FROM_LICENSE_ADMIN_20261127 ──
  POST /internal/support/{key}           {kind: set|restart|health|settings, args} from License Admin's onboarding run
  GET  /internal/support/{key}/{rid}     that request and its answer   (── VPS_ONBOARD_20261215 ── TD-231)
  POST /internal/fleet/{key}             ONE of {membership: in|out} | {relay: 0|1} | {enabled: 0|1} | {trades: 0|1} (── TRADES_CHANNEL_20261216 ──) for a machine that has
                                         reported (── NO_PREAPPROVE_20261128 ── no pre-approval; ── FLEET_ADMIN_IN_LICENSE_20261130 ── relay / enabled)
"""

from __future__ import annotations

import csv
import io
import os
import secrets
import json   # ── SUPPORT_MIRROR_20261215 ──
import time
from datetime import datetime, timedelta   # ── SUPPORT_UX_20261215 ──
from typing import List, Optional   # ── SETTINGS_FRESH_20261216 ── List

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

import accounts   # ── PORTAL_USERS_ADMIN_20261127 ──
import auth
import pages
import portal_fonts   # ── FLEET_PORTAL_ARCADE_20261127 ──
import relay
import store
import trade_relay   # ── TRADES_CHANNEL_20261216 ── (TD-252) LIVE trades to the channel, batched
import support   # ── SUPPORT_DOOR_20261214 ──
import debug_link   # ── DEBUG_LINK_20261215 ──
import health    # ── LOG_AGENT_20261215 ──
import tg_commands   # ── TG_COMMANDS_20261215 ──
import watcher   # ── FLEET_WATCH_20261127 ──
import day_analytics   # ── FLEET_LEDGER_20261215 ──
import app_fleet   # ── FLEET_IN_APP_20261216 ── (TD-260) the Fleet page inside the Scalp app
import screener    # ── STOCK_SCREENER_20261231 ── (TD-434) two stock screens over the NSE list, with Telegram
import sounds      # ── FLEET_SOUNDS_20261217 ── (TD-265) alert sounds on the website and the app's Fleet page

MAX_BODY = 4_000_000   # ── SUPPORT_DOOR_20261214 ── was 2 MB: a support answer rides along with the snapshot
MAX_EVENTS = 500
INGEST_PER_MIN = 60

app = FastAPI(title="Scalp Fleet Monitor", docs_url=None, redoc_url=None, openapi_url=None)
_ingest_hits: dict = {}

SEC_HEADERS = {
    # ── FLEET_PORTAL_REDESIGN_20261127 ── script-src/connect-src 'self': the live refresh (/static/app.js, no inline script)
    # ── FLEET_PORTAL_ARCADE_20261127 ── font-src 'self': the Arcade theme's two fonts, served below
    "Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self';"
                               " form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


@app.on_event("startup")
def _startup() -> None:
    store.init_db()
    accounts.init()            # ── PORTAL_USERS_ADMIN_20261127 ──
    support.init()             # ── SUPPORT_DOOR_20261214 ──
    health.init()              # ── LOG_AGENT_20261215 ──
    tg_commands.init()         # ── TG_COMMANDS_20261215 ──
    _internal_token()
    store.housekeeping()
    store.backfill_strategies()   # ── ALERT_STRATEGY_INFER_20261127 ──
    store.backfill_summaries()    # ── VET_TIMELINE_LEGS_20261218 ── Velvet's basket lines in Timberwolf's words
    screener.init()               # ── STOCK_SCREENER_20261231 ──
    watcher.init()             # ── FLEET_WATCH_20261127 ── (TD-112) offline / daily summary / reminders
    if os.environ.get("MONSRV_NO_WATCHER") != "1":
        watcher.start()
        tg_commands.start()    # ── TG_COMMANDS_20261215 ── (TD-236) the admins' group commands
        trade_relay.start()    # ── TRADES_CHANNEL_20261216 ── (TD-252) the minute batcher's sender
        screener.start()       # ── STOCK_SCREENER_20261231 ──


@app.middleware("http")
async def _headers(request: Request, call_next):
    resp = await call_next(request)
    for k, v in SEC_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    if peer in ("127.0.0.1", "::1"):
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()[:64]
    return peer[:64]


# ── ingest (apps) ────────────────────────────────────────────────────
def _rate_ok(key: str, now: float) -> bool:
    hits = [t for t in _ingest_hits.get(key, []) if t > now - 60]
    hits.append(now)
    _ingest_hits[key] = hits
    return len(hits) <= INGEST_PER_MIN


@app.post("/api/v1/ingest")
async def ingest(request: Request):
    raw = await request.body()
    if len(raw) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    try:
        import json
        body = json.loads(raw)
        assert isinstance(body, dict)
    except Exception:
        return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    now = time.time()
    key = str(body.get("key") or "").strip().upper()[:64]
    lic = store.licence_for(key, str(body.get("machine_id") or "")[:128],
                            str(body.get("legacy_machine_id") or "")[:128] or None)
    if lic is None:
        return JSONResponse({"ok": False, "error": "unknown key or machine"}, status_code=401)
    if not _rate_ok(key, now):
        return JSONResponse({"ok": False, "error": "slow down"}, status_code=429)
    events = body.get("events") if isinstance(body.get("events"), list) else []
    epoch = str(body.get("epoch") or "none")[:64]
    dev = store.upsert_device(lic, str(body.get("machine_id"))[:128], body.get("app_version"),
                              client_ip(request), epoch, int(body.get("dropped") or 0), now)
    # ── FLEET_MEMBERSHIP_20261127 ── a machine not in the fleet (waiting for approval, or removed) is seen
    # (last seen, version) but nothing it sends is kept; it is told to hold off.
    if dev.get("membership", "in") != "in":
        seqs = [int(e["seq"]) for e in events[:MAX_EVENTS] if isinstance(e, dict) and str(e.get("seq", "")).lstrip("-").isdigit()]
        return {"ok": True, "acked": max(seqs) if seqs else None, "enabled": False}
    res = store.store_events(lic["key"], epoch, events[:MAX_EVENTS], now)
    if isinstance(body.get("snapshot"), dict):
        store.store_snapshot(lic["key"], body["snapshot"], now)
    led = store.store_ledger(lic["key"], body["ledger"], now) if isinstance(body.get("ledger"), list) else None   # ── FLEET_LEDGER_20261215 ──
    if res["new"]:
        relay.submit(dev, res["new"])
        trade_relay.add(dev, res["new"], now)   # ── TRADES_CHANNEL_20261216 ──
    out = {"ok": True, "acked": res["acked"], "enabled": bool(dev.get("enabled", 1))}
    if led is not None:
        out["ledger_acked"] = led   # ── FLEET_LEDGER_20261215 ── the machine marks that many rows sent
    # ── SUPPORT_DOOR_20261214 ── the machine's switch state and its answers come in; waiting requests go out
    try:
        if isinstance(body.get("support_on"), bool) and bool(dev.get("support_on", 1)) != body["support_on"]:
            store.set_support_on(lic["key"], body["support_on"])
            store.audit("machine", "support_switch", f"{lic['key']} remote support {'on' if body['support_on'] else 'off'}")
        if isinstance(body.get("support_results"), list):
            support.store_results(lic["key"], body["support_results"], now)
        reqs = support.pending_for(lic["key"], now)
        if reqs:
            out["support"] = reqs
    except Exception as e:
        print(f"[SUPPORT] ingest side failed for {lic['key']}: {e!r}")
    return out


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/static/app.css")
def css(v: str = ""):
    return Response(pages.CSS, media_type="text/css", headers={"Cache-Control": _asset_cache(v, pages.CSS_VER)})


def _asset_cache(v: str, current: str) -> str:
    """── FLEET_ASSET_VERSION_20261127 ── (TD-129) the page's own versioned address may be kept for a year (a change
    gets a new address); anything else (an old page, a bare URL) only for a minute."""
    return "public, max-age=31536000, immutable" if v == current else "max-age=60"


@app.get("/static/fonts/{name}.woff2")   # ── FLEET_PORTAL_ARCADE_20261127 ── Orbitron / Space Grotesk (OFL-1.1)
def font(name: str):
    b = portal_fonts.font(name)
    if b is None:
        return Response(status_code=404)
    return Response(b, media_type="font/woff2", headers={"Cache-Control": "max-age=86400"})


@app.get("/favicon.ico")   # ── FLEET_PORTAL_REDESIGN_20261127 ── browsers ask; answer quietly
def favicon():
    return Response(status_code=204)


@app.get("/static/app.js")   # ── FLEET_PORTAL_REDESIGN_20261127 ── the live refresh
def js(v: str = ""):
    return Response(pages.APP_JS, media_type="text/javascript", headers={"Cache-Control": _asset_cache(v, pages.JS_VER)})


def _partial(request: Request) -> bool:
    """── FLEET_PORTAL_REDESIGN_20261127 ── the page's own live refresh asks for <main> only."""
    return request.headers.get("x-partial") == "1"


def _badge(now: Optional[float] = None) -> int:
    """Unacknowledged criticals / rejections of the last 7 days (the count on Alerts in the menu)."""
    now = time.time() if now is None else now
    return sum(store.unacked_counts(now - 7 * 86400).values())


# ── FLEET_OUTDATED_WIDE_20261130 ── (TD-138) the newest app version: the release the app's updater installs (the
# "latest" manifest on GitHub), or the licence server's /min_version when that is higher or GitHub cannot be read.
# Cached 1 min (MIN_VER_GUARD_20261219, DEF-224: was 10, so a corrected Min App Ver showed late), keeping the last good
# number after a failed read; None = unknown, and then no machine is
# marked out of date.
LATEST_URLS = [u for u in os.environ.get(
    "MONSRV_LATEST_URLS",
    "http://127.0.0.1:9100/min_version").split() if u]
# ── REMOTE_UPDATE_20261216 ── (TD-255) the version a machine should run is the licence server's Min App Ver only (what License Admin
# sets, and what the apps are offered); a release on GitHub alone no longer marks the fleet out of date.
_latest_cache = {"at": 0.0, "v": None, "ok": False}


def _read_version(url: str) -> Optional[str]:
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "fleet-monitor"}), timeout=2.5) as r:
            j = json.loads(r.read(65536).decode())
        v = str(j.get("version") or j.get("min_version") or "").strip().lstrip("vV")
        return v or None
    except Exception:
        return None


def _min_version(now: Optional[float] = None) -> Optional[str]:
    now = time.time() if now is None else now
    if now - _latest_cache["at"] < 60:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) once a minute, from the local licence server
        return _latest_cache["v"]
    found = [v for v in (_read_version(u) for u in LATEST_URLS) if v]
    v = found[0] if found else None
    for x in found[1:]:
        if pages.out_of_date(v, x):
            v = x
    _latest_cache.update(at=now, v=v or _latest_cache["v"], ok=bool(v))
    return _latest_cache["v"]


def _back(request: Request, default: str = "/", asked: str = "") -> str:
    """Where a form goes back to: the page it was sent from, when that is a portal page. ── UI_FLEET_20261225 ── `asked`: the
    address the page put in its own form. The portal sends no referrer (SEC_HEADERS), so a browser never told, and every
    press ended on Alerts. Only the path and the filters of these pages are taken from it, never another site."""
    from urllib.parse import urlsplit
    try:
        ref = urlsplit(asked[:500] or request.headers.get("referer") or "")
    except ValueError:
        return default
    if ref.path == "/" or ref.path == "/alerts" or ref.path.startswith("/machine/"):
        return ref.path + (f"?{ref.query}" if ref.query else "")
    return default


# ── portal ───────────────────────────────────────────────────────────
def _user(request: Request) -> Optional[dict]:
    return auth.session(request.cookies.get(auth.COOKIE))


def _to_login() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


async def _form(request: Request) -> dict:
    from urllib.parse import parse_qs
    raw = (await request.body())[:20000].decode("utf-8", "replace")
    return {k: v[0] for k, v in parse_qs(raw).items()}


def _csrf_ok(user: dict, form: dict) -> bool:
    import hmac
    return hmac.compare_digest(str(form.get("csrf") or ""), user["csrf"])


@app.get("/login", response_class=HTMLResponse)
def login_get(request: Request):
    if _user(request):
        return RedirectResponse("/", status_code=303)
    return pages.login_page()


@app.post("/login")
async def login_post(request: Request):
    f = await _form(request)
    s = auth.login(f.get("username", "")[:64], f.get("password", "")[:200], f.get("code", "")[:10], client_ip(request))
    if not s:
        return HTMLResponse(pages.login_page("Sign-in failed. Check all three fields; after 5 failures the "
                                             "account waits 15 minutes."), status_code=401)
    r = RedirectResponse("/", status_code=303)
    r.set_cookie(auth.COOKIE, s["token"], max_age=auth.MAX_AGE_S, httponly=True,
                 secure=os.environ.get("MONSRV_INSECURE_COOKIE") != "1", samesite="strict", path="/")
    return r


@app.post("/logout")
async def logout(request: Request):
    u = _user(request)
    f = await _form(request)
    if u and _csrf_ok(u, f):
        auth.logout(request.cookies.get(auth.COOKIE))
        store.audit(u["username"], "logout", "", client_ip(request))
    r = _to_login()
    r.delete_cookie(auth.COOKIE, path="/")
    return r


# ── FLEET_IN_APP_20261216 ── (TD-260) the Fleet page inside the Scalp app. The app's backend signs in with the website's
# three fields (auth.login: same lockouts, a code works once, same audit line), keeps the token and sends it as a Bearer
# header. No cookie, so no CSRF to carry; an sst_ support token is not a session and is refused here.
APP_SIGNIN_FAILED = "Sign-in failed. Check all three fields; after 5 failures the account waits 15 minutes."


def _app_user(request: Request) -> Optional[dict]:
    return auth.session(app_fleet.bearer(request.headers))


def _app_refused():
    return JSONResponse({"ok": False, "error": "not signed in"}, status_code=401)


@app.post("/api/v1/app/login")
async def app_login(request: Request):
    try:
        body = await request.json()
        assert isinstance(body, dict)
    except Exception:
        return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    s = auth.login(str(body.get("username") or "")[:64], str(body.get("password") or "")[:200],
                   str(body.get("code") or "")[:10], client_ip(request))
    if not s:
        return JSONResponse({"ok": False, "error": APP_SIGNIN_FAILED}, status_code=401)
    u = auth.session(s["token"]) or {}
    store.audit(s["username"], "app_login", "the Fleet page in the Scalp app", client_ip(request))
    return {"ok": True, "token": s["token"], "username": s["username"], "role": u.get("role")}


@app.get("/api/v1/app/fleet")
def app_fleet_data(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    today = pages.now_ist_day(now)
    return app_fleet.facts(u, store.devices(), store.snapshots(), store.unacked_counts(now - 7 * 86400), now, today,
                           attention=store.alerts(None, True, now - 7 * 86400, limit=50), series=store.mtm_series(today),
                           feed=store.events(today, None, store.KNOWN_KINDS, limit=12), min_version=_min_version(now),
                           legs=store.fleet_legs(today))   # ── FLEET_STRAT_DETAIL_20261221 ── a strategy box opens to its legs


@app.post("/api/v1/app/logout")
def app_logout(request: Request):
    u = _app_user(request)
    if u:
        auth.logout(app_fleet.bearer(request.headers))
        store.audit(u["username"], "logout", "the Fleet page in the Scalp app", client_ip(request))
    return {"ok": True}


# ── FLEET_WIDGET_20261223 ── (TD-330) the fleet on the iPhone Home Screen (tools/phone_widget/ScalpFleet.js). The widget has
# no sign-in: it sends a "phone widget" key made on Support → Actions, which opens this address only, for reading.
@app.get("/api/v1/widget")
def widget_data(request: Request):
    t = support.check_token(app_fleet.bearer(request.headers), prefix=support.WIDGET_PREFIX)
    u = auth.get_user(t["username"]) if t else None
    if not u or u["disabled"]:
        return JSONResponse({"ok": False, "error": "a valid phone widget key is required"}, status_code=401)
    now = time.time()
    if not _rate_ok("tok:" + t["token_hash"], now):
        return JSONResponse({"ok": False, "error": "too many requests"}, status_code=429)
    today = pages.now_ist_day(now)
    return app_fleet.widget(app_fleet.facts(
        u, store.devices(), store.snapshots(), store.unacked_counts(now - 7 * 86400), now, today,
        attention=store.alerts(None, True, now - 7 * 86400, limit=50), series=store.mtm_series(today)))


# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's Machine, Alerts, Trades and Timeline pages for the app:
# the same inputs, filters and limits as the HTML routes below (machine, alerts, ack, trades, trades_csv, timeline),
# the same Bearer session as /api/v1/app/fleet. Any signed-in account, viewer or admin, as on the website.
@app.get("/api/v1/app/machine/{key}")
def app_machine(request: Request, key: str):
    u = _app_user(request)
    if not u:
        return _app_refused()
    d = store.device(key[:64])
    if not d or d.get("membership", "in") != "in" or not d.get("last_seen"):
        return JSONResponse({"ok": False, "error": "No such machine in the fleet."}, status_code=404)
    now = time.time()
    today = pages.now_ist_day(now)
    return app_fleet.machine(u, d, store.snapshots().get(d["key"]), now, today, relay.target_label(),
                             store.alerts(d["key"], False, now - 86400, limit=100), store.open_legs(d["key"]),
                             store.events(today, d["key"], store.KNOWN_KINDS, limit=40),
                             store.mtm_series(today).get(d["key"], []), min_version=_min_version(now), badge=_badge(now))


@app.get("/api/v1/app/alerts")
def app_alerts(request: Request, device: str = "", unacked: str = "", days: int = 1, strategy: str = ""):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    days = days if days in (1, 7, 30, 90) else 1
    since = now - days * 86400
    device, strategy = device[:64], strategy[:40]
    rows = store.alerts(device or None, unacked == "1", since, strategy=strategy or None)
    names = sorted({r["codename"] for r in store.alerts(device or None, False, since, limit=2000) if r.get("codename")})
    return app_fleet.alerts(u, store.devices(), rows, device, unacked == "1", days, strategy, names, now,
                            badge=_badge(now))


@app.post("/api/v1/app/alerts/{event_id}/ack")
async def app_ack(request: Request, event_id: int):
    u = _app_user(request)
    if not u:
        return _app_refused()
    try:
        body = await request.json()
    except Exception:
        body = None
    note = str((body if isinstance(body, dict) else {}).get("note") or "")[:300]
    if not store.ack(event_id, u["username"], note):
        return JSONResponse({"ok": False, "error": "No such alert."}, status_code=404)
    store.audit(u["username"], "ack", str(event_id), client_ip(request))   # the website's own audit line
    return {"ok": True, "badge": _badge()}


@app.get("/api/v1/app/trades")
def app_trades(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    f = _trade_filters(request)
    if request.query_params.get("csv") == "1":            # the website's own CSV, for the app to save
        text, n = _trades_csv(f)
        store.audit(u["username"], "csv", f"{f}", client_ip(request))
        return {"ok": True, "filename": f'fleet-trades-{f["from"]}-{f["to"]}.csv', "rows": n, "csv": text}
    legs = store.legs(f["from"], f["to"], f["device"] or None, f["strategy"] or None)
    return app_fleet.trades(u, store.devices(), legs, f, time.time(), badge=_badge(), names=_traded(f))   # ── UI_FLEET_20261225 ── names


@app.get("/api/v1/app/timeline")
def app_timeline(request: Request, day: str = "", device: str = ""):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    today = pages.now_ist_day(now)
    day = _day(day, today)
    rows = store.events(day, device[:64] or None, store.KNOWN_KINDS)
    return app_fleet.timeline(u, store.devices(), rows, day, device[:64], today, now, badge=_badge(now))


# ── FLEET_SOUNDS_20261217 ── (TD-265) the sounds feed: entries, positive / negative exits (no wings) and criticals since a
# cursor (sounds.feed). Any signed-in account, viewer or admin, as the pages that show the same events. The website's ♪
# asks with its session cookie, the app's Fleet page with its Bearer token. A GET that changes nothing: no CSRF.
@app.get("/api/v1/sounds")
def web_sounds(request: Request, after: str = "", t: str = ""):
    if not _user(request):
        return JSONResponse({"ok": False, "error": "not signed in"}, status_code=401)
    return sounds.feed(after[:20], t[:30], time.time())


@app.get("/api/v1/app/sounds")
def app_sounds(request: Request, after: str = "", t: str = ""):
    if not _app_user(request):
        return _app_refused()
    return sounds.feed(after[:20], t[:30], time.time())


@app.get("/", response_class=HTMLResponse)
def fleet(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    now = time.time()
    today = pages.now_ist_day(now)
    attention = store.alerts(None, True, now - 7 * 86400, limit=50)   # ── FLEET_PORTAL_REDESIGN_20261127 ── unacked, newest first
    devs = store.devices()
    # ── FLEET_WEB_HERO_20261218 ── (TD-296) the chart's choices from the address; the index lines from the machines' reports
    picks = pages.hero_picks(request.query_params.getlist("m"), request.query_params.get("ix"), devs,
                             request.query_params.getlist("x"))   # ── FLEET_STRAT_DETAIL_20261221 ── the open strategy boxes
    return pages.fleet_page(u, devs, store.snapshots(), store.unacked_counts(now - 7 * 86400),
                            now, today, relay.target_label(),
                            attention=attention, series=store.mtm_series(today),
                            feed=store.events(today, None, store.KNOWN_KINDS, limit=12), partial=_partial(request),
                            min_version=_min_version(now),   # ── FLEET_OUTDATED_WIDE_20261130 ──
                            indices=store.index_series(today), picks=picks,
                            legs=store.fleet_legs(today) if picks["x"] else None)


@app.get("/machine/{key}", response_class=HTMLResponse)   # ── FLEET_PORTAL_REDESIGN_20261127 ── one machine
def machine(request: Request, key: str):
    u = _user(request)
    if not u:
        return _to_login()
    d = store.device(key[:64])
    if not d or d.get("membership", "in") != "in" or not d.get("last_seen"):
        return HTMLResponse(pages.layout("Not found", '<div class="box"><p class="empty">No such machine in the fleet. '
                                         '<a href="/">Back to the fleet</a></p></div>', u, "/"), status_code=404)
    now = time.time()
    today = pages.now_ist_day(now)
    return pages.machine_page(u, d, store.snapshots().get(d["key"]), now, today, relay.target_label(),
                              store.alerts(d["key"], False, now - 86400, limit=100), store.open_legs(d["key"]),
                              store.events(today, d["key"], store.KNOWN_KINDS, limit=40),
                              store.mtm_series(today).get(d["key"], []), badge=_badge(now), partial=_partial(request),
                              min_version=_min_version(now))   # ── FLEET_OUTDATED_WIDE_20261130 ──


@app.get("/alerts", response_class=HTMLResponse)
def alerts(request: Request, device: str = "", unacked: str = "", days: int = 1, strategy: str = ""):
    u = _user(request)
    if not u:
        return _to_login()
    days = days if days in (1, 7, 30, 90) else 1
    since = time.time() - days * 86400
    rows = store.alerts(device or None, unacked == "1", since, strategy=strategy[:40] or None)   # ── ALERT_STRATEGY_INFER_20261127 ──
    names = sorted({r["codename"] for r in store.alerts(device or None, False, since, limit=2000) if r.get("codename")})
    return pages.alerts_page(u, store.devices(), rows, device, unacked == "1", days, strategy[:40], names,
                             badge=_badge(), partial=_partial(request))


@app.post("/alerts/{event_id}/ack")
async def ack(request: Request, event_id: int):
    u = _user(request)
    if not u:
        return _to_login()
    f = await _form(request)
    if not _csrf_ok(u, f):
        return HTMLResponse("Form expired — go back and reload.", status_code=403)
    if store.ack(event_id, u["username"], f.get("note", "")):
        store.audit(u["username"], "ack", str(event_id), client_ip(request))
    return RedirectResponse(_back(request, "/alerts", f.get("back", "")), status_code=303)   # ── FLEET_PORTAL_REDESIGN_20261127 ── Fleet / machine too ── UI_FLEET_20261225 ── back


@app.post("/alerts/ack-all")
async def ack_all(request: Request):
    """── UI_FLEET_20261225 ── (TD-358, finding 26) "Got it, all": the alerts that were on the page. Their numbers come with the
    form, so an alert that arrived after the page was drawn keeps waiting. The same protection as the single one above."""
    import re
    u = _user(request)
    if not u:
        return _to_login()
    f = await _form(request)
    if not _csrf_ok(u, f):
        return HTMLResponse("Form expired — go back and reload.", status_code=403)
    ids = [int(x) for x in f.get("ids", "").split(",") if re.fullmatch(r"[0-9]{1,15}", x)][:300]
    done = [i for i in ids if store.ack(i, u["username"], "")]
    if done:
        store.audit(u["username"], "ack_all", f"{len(done)}: " + ",".join(map(str, done)), client_ip(request))
    return RedirectResponse(_back(request, "/alerts", f.get("back", "")), status_code=303)


def _day(s: str, default: str) -> str:
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except Exception:
        return default


# ── PORTAL_USERS_ADMIN_20261127 ── one-time setup links ─────────────────
_setup_fails: dict = {}


@app.get("/setup/{token}", response_class=HTMLResponse)
def setup_get(token: str):
    inv = accounts.pending(token)
    if inv is None:
        return HTMLResponse(pages.setup_gone_page(), status_code=410)
    uri = auth.otpauth_uri(inv["username"], inv["totp_secret"])
    return pages.setup_page(inv, accounts.qr_svg(uri), uri)


@app.post("/setup/{token}")
async def setup_post(request: Request, token: str):
    ip = client_ip(request)
    now = time.time()
    if auth._ip_blocked(ip, now):
        return HTMLResponse(pages.setup_gone_page(), status_code=429)
    f = await _form(request)
    sess, err = accounts.complete(token, f.get("password", "")[:200], f.get("password2", "")[:200],
                                  f.get("code", "")[:10], ip, now)
    if not sess:
        auth._ip_fails.setdefault(ip, []).append(now)
        inv = accounts.pending(token, now)
        if inv is None:
            return HTMLResponse(pages.setup_gone_page(), status_code=410)
        uri = auth.otpauth_uri(inv["username"], inv["totp_secret"])
        return HTMLResponse(pages.setup_page(inv, accounts.qr_svg(uri), uri, err), status_code=400)
    r = RedirectResponse("/", status_code=303)
    r.set_cookie(auth.COOKIE, sess["token"], max_age=auth.MAX_AGE_S, httponly=True,
                 secure=os.environ.get("MONSRV_INSECURE_COOKIE") != "1", samesite="strict", path="/")
    return r


# ── PORTAL_USERS_ADMIN_20261127 ── internal API for the License Admin page ──
def _internal_token() -> str:
    p = relay.SECRETS_DIR / "internal_token.txt"
    try:
        t = p.read_text().strip()
        if len(t) >= 32:
            return t
    except FileNotFoundError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    t = secrets.token_urlsafe(32)
    p.write_text(t + "\n")
    os.chmod(p, 0o600)
    return t


def _internal_ok(request: Request) -> bool:
    import hmac
    peer = request.client.host if request.client else ""
    if peer not in ("127.0.0.1", "::1"):
        return False
    return hmac.compare_digest(request.headers.get("x-internal-token", ""), _internal_token())


def _by(request: Request) -> str:
    return (request.headers.get("x-admin-name") or "license-admin")[:40]


@app.get("/internal/users")
def internal_users(request: Request):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    return {"ok": True, **accounts.listing()}


@app.post("/internal/users/invite")
async def internal_invite(request: Request):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    out = accounts.invite(str(body.get("username") or ""), str(body.get("role") or "viewer"), _by(request))
    if isinstance(out, str):
        return JSONResponse({"ok": False, "error": out}, status_code=400)
    return {"ok": True, **out}


@app.get("/internal/fleet")   # ── FLEET_FROM_LICENSE_ADMIN_20261127 ──
def internal_fleet(request: Request):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    return {"ok": True, "fleet": store.fleet_statuses(), "channel": relay.target_label()}   # ── FLEET_ADMIN_IN_LICENSE_20261130 ── channel name


@app.post("/internal/fleet/{key}")   # ── FLEET_FROM_LICENSE_ADMIN_20261127 ──
async def internal_fleet_set(request: Request, key: str):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    import re as _re
    key = key.strip().upper()
    if not _re.match(r"^[A-Z0-9-]{4,64}$", key):
        return JSONResponse({"ok": False, "error": "bad licence key"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        body = {}
    # ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) one change per call: membership, or the channel switch (relay), or Pause (enabled)
    given = [k for k in ("membership", "relay", "enabled", "trades") if k in body]   # ── TRADES_CHANNEL_20261216 ── trades
    if len(given) != 1:
        return JSONResponse({"ok": False, "error": "send exactly one of membership / relay / enabled / trades"}, status_code=400)
    if given[0] == "membership":
        why = store.set_fleet(key, str(body.get("membership") or ""))
        if why:
            return JSONResponse({"ok": False, "error": why},
                                status_code=404 if why == "no such licence" else 409 if "not reported" in why else 400)
        store.audit(_by(request), "fleet_add" if body.get("membership") == "in" else "fleet_remove", key)
    else:
        v = body.get(given[0])
        if v not in (0, 1, True, False):
            return JSONResponse({"ok": False, "error": f"{given[0]} must be 0 or 1"}, status_code=400)
        d = store.device(key)
        if not d or not d.get("last_seen"):
            return JSONResponse({"ok": False, "error": "has not reported yet"}, status_code=409)
        on = bool(v)
        if given[0] == "relay":
            store.set_relay(key, on)
            store.audit(_by(request), "relay_on" if on else "relay_off", key)
        elif given[0] == "trades":   # ── TRADES_CHANNEL_20261216 ── (TD-252) the machine's "Trades to <channel>" switch
            store.set_trades(key, on)
            store.audit(_by(request), "trades_on" if on else "trades_off", key)
        else:
            store.set_enabled(key, on)
            store.audit(_by(request), "resume" if on else "pause", key)
    return {"ok": True, "fleet": store.fleet_statuses().get(key), "channel": relay.target_label()}


# ── VPS_ONBOARD_20261215 ── (TD-231) License Admin's onboarding run sets a new machine's starting strategies through
# the support door (the same signed requests the portal's Settings page makes) and reads the answer back.
ONBOARD_KINDS = ("set", "restart", "health", "settings")


@app.post("/internal/support/{key}")
async def internal_support_create(request: Request, key: str):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        body = {}
    kind = str((body or {}).get("kind") or "")
    if kind not in ONBOARD_KINDS:
        return JSONResponse({"ok": False, "error": "onboarding may ask set / restart / health / settings only"}, status_code=400)
    key = key.strip().upper()[:64]
    d = store.device(key)
    if not d or not d.get("last_seen"):
        return JSONResponse({"ok": False, "error": "this machine has not reported yet"}, status_code=400)
    if d.get("membership", "in") != "in":
        return JSONResponse({"ok": False, "error": "this machine is not in the fleet"}, status_code=400)
    try:
        row = support.create(key, kind, body.get("args") or {}, "onboarding", via="license-admin")
    except ValueError as ex:
        return JSONResponse({"ok": False, "error": str(ex)}, status_code=400)
    store.audit("license-admin", "support_ask", f"{key} {row['summary']}", "license-admin")
    return {"ok": True, "request": row}


@app.get("/internal/support/{key}/{rid}")
def internal_support_get(request: Request, key: str, rid: str):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    support.expire()
    r = support.get(rid[:64], key.strip().upper()[:64])
    if not r:
        return JSONResponse({"ok": False, "error": "no such request"}, status_code=404)
    return {"ok": True, "request": r}


@app.post("/internal/users/{name}/{action}")
def internal_action(request: Request, name: str, action: str):
    if not _internal_ok(request):
        return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    by = _by(request)
    if action == "reset":
        out = accounts.reset(name, by)
        if isinstance(out, str):
            return JSONResponse({"ok": False, "error": out}, status_code=400)
        return {"ok": True, **out}
    # ── PORTAL_ROLE_20261215 ── (TD-229) viewer ↔ admin in place
    if action in ("make_admin", "make_viewer"):
        out = accounts.set_role(name, action[len("make_"):], by)
        if isinstance(out, str):
            return JSONResponse({"ok": False, "error": out}, status_code=400)
        if not out:
            return JSONResponse({"ok": False, "error": f"nothing to {action} for {name}"}, status_code=404)
        return {"ok": True}
    fn = {"disable": lambda: accounts.set_disabled(name, True, by),
          "enable": lambda: accounts.set_disabled(name, False, by),
          "unlock": lambda: accounts.unlock(name, by),
          "remove": lambda: accounts.remove(name, by),
          "cancel_invite": lambda: accounts.cancel_invite(name, by)}.get(action)
    if fn is None:
        return JSONResponse({"ok": False, "error": "unknown action"}, status_code=400)
    if not fn():
        return JSONResponse({"ok": False, "error": f"nothing to {action} for {name}"}, status_code=404)
    return {"ok": True}


# ── SUPPORT_DOOR_20261214 ── (TD-176 piece 6) the support door on the portal ──────────────────────
SUPPORT_TABS = ("health", "logs", "settings", "actions", "audit")
SETTINGS_FRESH_S = 120   # ── SUPPORT_UX_20261215 ── the Settings tab reads the machine itself when its copy is older than this


def _support_machine(request: Request, key: str):
    u = _user(request)
    if not u:
        return None, None, _to_login()
    d = store.device(key[:64])
    if not d or d.get("membership", "in") != "in" or not d.get("last_seen"):
        return u, None, HTMLResponse(pages.layout("Not found", '<div class="box"><p class="empty">No such machine in the fleet. '
                                                  '<a href="/support">Back to Support</a></p></div>', u, "/support"), status_code=404)
    return u, d, None


SETTINGS_OPEN_MAX_AGE_S = 300   # ── SETTINGS_FRESH_20261216 ── opening the tab re-reads an answer older than this


def _norm_mode(v) -> str:
    return str(v or "").strip().upper().replace("+", "_").replace(" ", "_")


def _mode_drift(done: Optional[dict], snap: Optional[dict]) -> List[str]:
    """── SETTINGS_FRESH_20261216 ── (DEF-187) strategies whose mode in the machine's report (newer than the settings answer) differs
    from the answer: a change made in the app itself, which the portal never hears of otherwise."""
    if not done or not isinstance(snap, dict) or float(snap.get("ts") or 0) <= float(done.get("result_at") or 0):
        return []
    data = ((done.get("result") or {}).get("data") or {})
    strats = data.get("strategies") if isinstance(data.get("strategies"), dict) else {}
    key = data.get("mode_key") or "trade_execution_mode"
    out = []
    for r in ((snap.get("data") or {}).get("rows") or []):
        sid, m = str(r.get("id") or ""), _norm_mode(r.get("mode"))
        cfg = strats.get(sid)
        if m and isinstance(cfg, dict) and _norm_mode(cfg.get(key)) and _norm_mode(cfg.get(key)) != m:
            out.append(sid)
    return out


def _settings_auto_ask(u: dict, d: dict, now: float, ask: bool = True, snap: Optional[dict] = None, opened: bool = False):
    """── SUPPORT_UX3 / SUPPORT_MIRROR_20261215 ── (the settings answer to show, the changes since it, a fresh read on
    its way?). The machine is asked only when there is no answer at all, the last one expired a while ago, or a change
    landed after it — never on a timer; Read again asks any time.
    ── SETTINGS_FRESH_20261216 ── (DEF-187) also when the tab is opened (not a live refresh) and the answer is over 5 min old, and when
    the machine's report shows a strategy mode the answer does not (changed in the app: VET / TMA2 set LIVE there)."""
    rows = [r for r in support.listing(d["key"], ["settings"], limit=8) if not (r.get("args") or {}).get("strategy")]
    pending = next((r for r in rows if r["status"] == "pending"), None)
    done = next((r for r in rows if r["status"] == "done"), None)
    since = float(done.get("result_at") or 0) if done else 0.0
    sets = [r for r in support.listing(d["key"], ["set"], limit=12)
            if r["status"] == "pending" or float(r.get("created") or 0) > since or (not done and now - float(r.get("created") or 0) < 600)]
    stale = done is None or any(r["status"] == "done" and float(r.get("result_at") or 0) > since for r in sets)
    stale = stale or (opened and now - since > SETTINGS_OPEN_MAX_AGE_S) or bool(_mode_drift(done, snap))   # ── SETTINGS_FRESH_20261216 ──
    expired_lately = bool(rows and rows[0]["status"] == "expired" and now - float(rows[0].get("created") or 0) < 1200)
    if (stale and pending is None and not expired_lately and ask and u["role"] == "admin"
            and int(d.get("support_on", 1) if d.get("support_on") is not None else 1)):
        try:
            pending = support.create(d["key"], "settings", {}, u["username"], via="portal")
            store.audit(u["username"], "support_ask", f"{d['key']} {pending['summary']} (auto)")
        except ValueError:
            pass
    if done is not None:
        return done, sets, pending is not None
    return pending or (rows[0] if rows else None), sets, False


VTYPES = ("bool", "int", "float", "str", "json")


def _coerce(vt: str, raw: str):
    """A form value → the typed value a set request carries (ValueError says what is wrong)."""
    s = str(raw if raw is not None else "").strip()
    if vt == "bool":
        if s.lower() in ("true", "on", "1", "yes"):
            return True
        if s.lower() in ("false", "off", "0", "no", ""):
            return False
        raise ValueError("must be on or off")
    if vt in ("int", "float"):
        try:
            f = float(s)
        except ValueError:
            raise ValueError("must be a number")
        return int(f) if vt == "int" and f == int(f) else f
    if vt == "json":
        try:
            v = json.loads(s) if s else None
        except ValueError:
            raise ValueError("must be JSON, e.g. {\"0\": 0, \"4+\": -3}")
        if not isinstance(v, (dict, list)):
            raise ValueError("must be a JSON list or object")
        return v
    return s


def _same(cur, val) -> bool:
    if cur is None:
        return val in ("", None)
    if isinstance(cur, bool) or isinstance(val, bool):
        return cur is val
    if isinstance(cur, (int, float)) and isinstance(val, (int, float)):
        return float(cur) == float(val)
    return cur == val


@app.post("/machine/{key}/support/save")
async def machine_support_save(request: Request, key: str):
    """── SUPPORT_MIRROR_20261215 ── one Save on a mirrored strategy page: every field that differs from the machine's
    last answer becomes a set request (typed as the file has it); unchanged fields are not sent."""
    u, d, bad = _support_machine(request, key)
    if bad is not None:
        return bad
    f = await _form(request)
    if not _csrf_ok(u, f):
        return HTMLResponse("Form expired — go back and reload.", status_code=403)
    if u["role"] != "admin":
        return _support_page(request, u, d, "health", error="Admins only.", status=403, auto=False)
    sid = str(f.get("strategy") or "").strip().upper()
    now = time.time()
    done, _sets, _r = _settings_auto_ask(u, d, now, ask=False)
    data = ((done or {}).get("result") or {}).get("data") or {}
    cfg = (data.get("strategies") or {}).get(sid) if done and done.get("status") == "done" else None
    if not isinstance(cfg, dict):
        return _support_page(request, u, d, "settings", error="Read the settings first (Read again), then save.", status=400, auto=False, pick=sid)
    confirm = f.get("confirm") in ("1", "on", "true")
    made, errors = [], []
    for k, raw in f.items():
        if not k.startswith("f."):
            continue
        path = k[2:]
        vt = str(f.get("t." + path) or "str")
        try:
            val = _coerce(vt if vt in VTYPES else "str", raw)
        except ValueError as ex:
            errors.append(f"{path}: {ex}")
            continue
        if _same(pages._pget(cfg, path), val):
            continue
        try:
            row = support.create(d["key"], "set", {"strategy": sid, "path": path, "value": val, "vtype": vt, "confirm": confirm},
                                 u["username"], via="portal")
            store.audit(u["username"], "support_ask", f"{d['key']} {row['summary']}", client_ip(request))
            made.append(path)
        except ValueError as ex:
            errors.append(f"{path}: {ex}")
    if errors:
        return _support_page(request, u, d, "settings", error="; ".join(errors)[:600], status=400, auto=False, pick=sid)
    if not made:
        return _support_page(request, u, d, "settings", error="Nothing changed.", status=400, auto=False, pick=sid)
    return RedirectResponse(f"/machine/{key}/support?tab=settings&s={sid}", status_code=303)   # ── SUPPORT_RAIL_20261215 ──


def _support_page(request: Request, u: dict, d: dict, tab: str, error: str = "", new_token: str = "", status: int = 200,
                  auto: bool = True, pick: str = "", link_code: str = ""):   # ── SUPPORT_SAVE_ERR_20261215: pick = the strategy a refused Save was on ──
    now = time.time()
    is_admin = u["role"] == "admin"
    tab = tab if tab in SUPPORT_TABS else "health"
    if not is_admin:
        tab = "health"
    kinds = {"health": ["health"], "logs": ["logs"], "actions": ["set", "restart", "update", "rollback"]}.get(tab)   # ── REMOTE_UPDATE_20261216 ──
    reqs = support.listing(d["key"], kinds, limit=8) if kinds else []
    audit_rows = store.audit_for(d["key"]) if tab == "audit" else []
    tokens = support.list_tokens(u["username"]) if (tab == "actions" and is_admin) else []
    snap = store.snapshots().get(d["key"]) or {}
    strategies = sorted({str(r.get("id")) for r in ((snap.get("data") or {}).get("rows") or []) if r.get("id")})
    sreq = setres = None
    refreshing = False
    if tab == "settings":
        sreq, setres, refreshing = _settings_auto_ask(u, d, now, ask=auto, snap=store.snapshots().get(d["key"]),
                                                      opened=not _partial(request))   # ── SUPPORT_UX3_20261215 / SETTINGS_FRESH_20261216 ──
    html = pages.support_page(u, d, tab, reqs, audit_rows, tokens, strategies, now, badge=_badge(now),
                              partial=_partial(request), error=error, new_token=new_token, devs=store.devices(),
                              sreq=sreq, setres=setres, refreshing=refreshing, link_code=link_code,   # ── TG_COMMANDS_20261215 ──
                              tg_links=(tg_commands.links_for(u["username"]) if (tab == "actions" and is_admin) else []),
                              min_version=(_min_version(now) if tab == "actions" else None),   # ── REMOTE_UPDATE_20261216 ──
                              is_vps=((snap.get("data") or {}).get("vps") if isinstance(snap.get("data"), dict) else None),
                              pick=pick or (request.query_params.get("s") or "").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 / SUPPORT_SAVE_ERR_20261215 ──
    return HTMLResponse(html, status_code=status)


@app.get("/support", response_class=HTMLResponse)
def support_home(request: Request):
    """── SUPPORT_UX_20261215 ── the Support menu: every machine and its last request."""
    u = _user(request)
    if not u:
        return _to_login()
    now = time.time()
    support.expire(now)
    devs = store.devices()
    latest = {}
    for d in devs:
        r = support.listing(d["key"], None, limit=1)
        if r:
            latest[d["key"]] = r[0]
    return HTMLResponse(pages.support_home(u, devs, latest, now, badge=_badge(now), partial=_partial(request)))


@app.get("/support/go")
def support_go(request: Request, key: str = "", tab: str = "health"):
    if not _user(request):
        return _to_login()
    tab = tab if tab in SUPPORT_TABS else "health"
    return RedirectResponse(f"/machine/{key.strip().upper()[:64]}/support?tab={tab}", status_code=303)


@app.get("/machine/{key}/support", response_class=HTMLResponse)
def machine_support(request: Request, key: str, tab: str = "health"):
    u, d, bad = _support_machine(request, key)
    if bad is not None:
        return bad
    return _support_page(request, u, d, tab)


def _support_args(kind: str, f: dict) -> dict:
    if kind == "logs":
        if f.get("list"):
            return {"list": True}
        day = str(f.get("day") or "")
        if day == "yesterday":   # ── SUPPORT_UX_20261215 ── the quick buttons
            day = (datetime.now(store.IST).date() - timedelta(days=1)).isoformat()
        a = {"day": day, "grep": f.get("grep", ""), "from": f.get("from", ""), "to": f.get("to", ""), "tail": f.get("tail", ""),
             "errors": bool(f.get("errors")) or f.get("show") == "errors"}
        return a
    if kind == "settings":
        return {"strategy": f.get("strategy", "")}
    if kind == "set":
        return {"strategy": f.get("strategy", ""), "path": f.get("path", ""), "value": f.get("value", ""),
                "confirm": f.get("confirm")}
    if kind == "restart":
        return {"confirm": f.get("confirm")}
    if kind in ("update", "rollback"):   # ── REMOTE_UPDATE_20261216 ── the version is the app's call (Min App Ver), never the form's
        return {"confirm": f.get("confirm")}
    return {}


@app.post("/machine/{key}/support/ask")
async def machine_support_ask(request: Request, key: str):
    u, d, bad = _support_machine(request, key)
    if bad is not None:
        return bad
    f = await _form(request)
    if not _csrf_ok(u, f):
        return HTMLResponse("Form expired — go back and reload.", status_code=403)
    kind = str(f.get("kind") or "")[:16]
    tab = support.TAB_OF.get(kind, "health")
    if kind == "set":
        tab = "settings"   # ── SUPPORT_UX_20261215 ── a change comes from the Settings tab and its answer shows there
    if u["role"] != "admin" and kind != "health":
        return _support_page(request, u, d, "health", error="Viewers can run the health check only.", status=403)
    try:
        row = support.create(d["key"], kind, _support_args(kind, f), u["username"], via="portal")
    except ValueError as e:
        return _support_page(request, u, d, tab, error=str(e), status=400, auto=False)
    store.audit(u["username"], "support_ask", f"{d['key']} {row['summary']}", client_ip(request))
    # ── ACTIONS_ANSWER_20261216 ── (DEF-193) back on Actions at its answers (right under the buttons)
    return RedirectResponse(f"/machine/{key}/support?tab={tab}" + ("#answers" if tab == "actions" else ""), status_code=303)


@app.post("/machine/{key}/support/token")
async def machine_support_token(request: Request, key: str):
    u, d, bad = _support_machine(request, key)
    if bad is not None:
        return bad
    f = await _form(request)
    if not _csrf_ok(u, f):
        return HTMLResponse("Form expired — go back and reload.", status_code=403)
    if u["role"] != "admin":
        return _support_page(request, u, d, "health", error="Admins only.", status=403)
    if f.get("action") == "new":
        scope = f.get("scope") if f.get("scope") in support.SCOPES else "full"   # ── DEBUG_LINK_20261215 / FLEET_WIDGET_20261223 ──
        tok = support.new_token(u["username"], f.get("label", "")[:60], scope=scope)
        store.audit(u["username"], "support_token_new", f"{f.get('label', '')[:60]} ({ {'read': 'read only', 'widget': 'phone widget'}.get(scope, 'full') })", client_ip(request))
        return _support_page(request, u, d, "actions", new_token=tok)
    if f.get("action") == "tglink":   # ── TG_COMMANDS_20261215 ── a one-time code for /link in the admins' group
        code = tg_commands.new_link_code(u["username"])
        store.audit(u["username"], "telegram_link_code", "", client_ip(request))
        return _support_page(request, u, d, "actions", link_code=code)
    if f.get("action") == "tgunlink" and tg_commands.unlink(u["username"], f.get("tg_user_id", "")):
        store.audit(u["username"], "telegram_unlink", f.get("tg_user_id", "")[:20], client_ip(request))
    if f.get("action") == "revoke" and support.revoke_token(u["username"], f.get("token_id", "")):
        store.audit(u["username"], "support_token_revoke", f.get("token_id", "")[:12], client_ip(request))
    return RedirectResponse(f"/machine/{key}/support?tab=actions", status_code=303)


# the same door for scalp-support (a portal admin's personal token)
def _token_admin(request: Request) -> Optional[dict]:
    h = request.headers.get("authorization", "")
    tok = h[7:].strip() if h.lower().startswith("bearer ") else ""
    t = support.check_token(tok)
    if not t:
        return None
    u = auth.get_user(t["username"])
    if not u or u["disabled"] or u["role"] != "admin":
        return None
    if not _rate_ok("tok:" + t["token_hash"], time.time()):
        return None
    return {"username": u["username"], "label": t["label"], "scope": t.get("scope", "full")}   # ── DEBUG_LINK_20261215 ──


READ_ONLY = "this support token is read-only: it reads logs, settings, health and alerts, but cannot change settings, restart or post reports"


def _token_refused():
    return JSONResponse({"ok": False, "error": "a valid admin token is required (Authorization: Bearer sst_…)"}, status_code=401)


@app.get("/api/v1/support/machines")
def support_machines(request: Request):
    if not _token_admin(request):
        return _token_refused()
    return {"ok": True, "machines": [{"key": d["key"], "label": d.get("label"), "last_seen": d.get("last_seen"),
                                      "app_version": d.get("app_version"), "support_on": int(d.get("support_on", 1) or 0)}
                                     for d in store.devices()]}


@app.post("/api/v1/support/{key}/ask")
async def support_ask_api(request: Request, key: str):
    who = _token_admin(request)
    if not who:
        return _token_refused()
    d = store.device(key.strip().upper()[:64])
    if not d or d.get("membership", "in") != "in" or not d.get("last_seen"):
        return JSONResponse({"ok": False, "error": "no such machine in the fleet"}, status_code=404)
    try:
        body = await request.json()
        assert isinstance(body, dict)
    except Exception:
        return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    if who["scope"] == "read" and str(body.get("kind") or "") in ("set", "restart", "kill", "update", "rollback"):   # ── DEBUG_LINK_20261215 / REMOTE_UPDATE_20261216 ──
        return JSONResponse({"ok": False, "error": READ_ONLY}, status_code=403)
    try:
        row = support.create(d["key"], str(body.get("kind") or ""), body.get("args"), who["username"], via="cli")
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    store.audit(who["username"], "support_ask", f"{d['key']} {row['summary']} (via Claude / CLI)", client_ip(request))
    return {"ok": True, "id": row["id"], "exp": row["exp"], "summary": row["summary"]}


@app.get("/api/v1/support/{key}/result/{rid}")
def support_result_api(request: Request, key: str, rid: str):
    if not _token_admin(request):
        return _token_refused()
    support.expire()
    r = support.get(rid[:64], key.strip().upper()[:64])
    if not r:
        return JSONResponse({"ok": False, "error": "no such request"}, status_code=404)
    return {"ok": True, "id": r["id"], "kind": r["kind"], "status": r["status"], "created": r["created"],
            "result_at": r.get("result_at"), "result": r.get("result")}


# ── LOG_AGENT_20261215 ── (TD-235 layer 2) the nightly health check: a scheduled Claude task on Anbu's plan
# reads the digest, writes the report back; the report goes to the Health page and the Telegram targets.
@app.get("/api/v1/support/digest")
def support_digest(request: Request, day: str = ""):
    who = _token_admin(request)
    if not who:
        return _token_refused()
    d = _day(day, pages.now_ist_day())
    store.audit(who["username"], "health_digest", d, client_ip(request))
    return {"ok": True, **health.digest(d)}


# ── DEBUG_LINK_20261215 ── (TD-238) `scalp-support alert <id>`: what a "Debug with Claude" session starts from
@app.get("/api/v1/support/alert/{event_id}")
def support_alert_api(request: Request, event_id: int):
    if not _token_admin(request):
        return _token_refused()
    out = debug_link.alert_detail(event_id)
    if out is None:
        return JSONResponse({"ok": False, "error": "no such alert"}, status_code=404)
    return out


@app.post("/api/v1/support/report")
async def support_report(request: Request):
    who = _token_admin(request)
    if not who:
        return _token_refused()
    if who["scope"] == "read":   # ── DEBUG_LINK_20261215 ──
        return JSONResponse({"ok": False, "error": READ_ONLY}, status_code=403)
    try:
        body = await request.json()
        assert isinstance(body, dict)
    except Exception:
        return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    try:
        rep = health.save_report(str(body.get("day") or ""), who["username"], body)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    sent = relay.broadcast(health.telegram_text(rep)) if body.get("send", True) else 0
    store.audit(who["username"], "health_report", f"{rep['day']} #{rep['id']} (via Claude / CLI)", client_ip(request))
    return {"ok": True, "id": rep["id"], "telegram": sent}


@app.get("/health", response_class=HTMLResponse)
def health_page(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    return pages.health_page(u, health.reports(30), badge=_badge())


# ── STOCK_SCREENER_20261231 ── (TD-434) the Stock screener: the website's page, the app's data, and the door the admin's Mac
# brings the 10-year highs through (backend/app/monitor/screener_highs.py). Any signed-in account, viewer or admin.
def _screener_view(request: Request) -> dict:
    return screener.view(str(request.query_params.get("day") or "")[:10], request.query_params.get("any") == "1")


@app.get("/screener", response_class=HTMLResponse)
def screener_page(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    return HTMLResponse(pages.screener_page(u, _screener_view(request), badge=_badge(), partial=_partial(request)))


@app.get("/api/v1/app/screener")
def app_screener(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    return app_fleet.screener(u, _screener_view(request), now, badge=_badge(now))


@app.post("/api/v1/screener/highs")
async def screener_highs(request: Request):
    """{key, machine_id, highs: [{symbol, high, day, from, asof}], names: {symbol: name}} → {ok, saved, need: [symbols]}"""
    raw = await request.body()
    try:
        body = json.loads(raw) if len(raw) <= MAX_BODY else None
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    key, now = str(body.get("key") or "").strip().upper()[:64], time.time()
    lic = store.licence_for(key, str(body.get("machine_id") or "")[:128], str(body.get("legacy_machine_id") or "")[:128] or None)
    # ── SCREENER_DOOR_20261231 ── (DEF-420) an admin's licence on its own machine is enough: the admin's Mac was taken out of the fleet
    if not lic or lic["revoked"] or str(lic["tier"] or "").upper() != "ADMIN":
        return JSONResponse({"ok": False, "error": "an admin licence on its own machine is required"}, status_code=401)
    if not _rate_ok("highs:" + key, now):
        return JSONResponse({"ok": False, "error": "slow down"}, status_code=429)
    from starlette.concurrency import run_in_threadpool
    saved = await run_in_threadpool(screener.take_highs, body.get("highs"), body.get("names"))
    return {"ok": True, "saved": saved, "need": await run_in_threadpool(screener.need_highs, now)}


def _trade_filters(request: Request) -> dict:
    today = pages.now_ist_day()
    q = request.query_params
    d_from = _day(q.get("from", ""), today)
    d_to = _day(q.get("to", ""), d_from if q.get("from") else today)
    if d_to < d_from:
        d_from, d_to = d_to, d_from
    # ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) ?device=KEY, repeated: one or several machines (none = all)
    devices = [k for k in dict.fromkeys(x[:64] for x in q.getlist("device")) if k][:50]
    return {"device": devices, "strategy": q.get("strategy", "").strip().upper()[:40],
            "from": d_from, "to": d_to}


def _traded(f: dict) -> list:
    """── UI_FLEET_20261225 ── (TD-358, finding 26) the strategies to pick from: every one with a LIVE trade on the portal, and the picked one."""
    import strategies
    with store.conn() as c:
        return strategies.choices([r[0] for r in c.execute("SELECT DISTINCT strategy_id FROM legs")] + [f["strategy"]])


@app.get("/trades", response_class=HTMLResponse)
def trades(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    f = _trade_filters(request)
    legs = store.legs(f["from"], f["to"], f["device"] or None, f["strategy"] or None)
    return pages.trades_page(u, store.devices(), legs, f, badge=_badge(), names=_traded(f))   # ── UI_FLEET_20261225 ── names


@app.get("/trades.csv")
def trades_csv(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    f = _trade_filters(request)
    text, _n = _trades_csv(f)   # ── FLEET_APP_VIEWS_20261216 ── shared with the app (/api/v1/app/trades?csv=1)
    store.audit(u["username"], "csv", f"{f}", client_ip(request))
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="fleet-trades-{f["from"]}-{f["to"]}.csv"'})


def _trades_csv(f: dict) -> tuple:
    """── FLEET_APP_VIEWS_20261216 ── the Trades CSV (text, rows) for these filters: the website's download and the app's."""
    labels = {d["key"]: d["label"] for d in store.devices()}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["day", "machine", "strategy", "symbol", "side", "qty", "entry", "exit", "entry_time_ist",
                "exit_time_ist", "gross", "charges", "net", "reason", "open", "leg_id"])
    n = 0
    import strategies   # ── UI_FLEET_20261225 ── (TD-358, finding 25) the code name here too; the contract stays the exchange's code
    for r in store.legs(f["from"], f["to"], f["device"] or None, f["strategy"] or None, limit=50000):
        x = r["data"]
        row = [r.get("day"), labels.get(r["device_key"], r["device_key"]), strategies.codename(r.get("strategy_id")) or r.get("strategy_id"), x.get("symbol"),
               "SELL" if x.get("short") else "BUY", x.get("qty"), x.get("entry"), x.get("exit"),
               pages.dt(x.get("entry_ts")), pages.dt(x.get("exit_ts")) if x.get("exit_ts") else "",
               x.get("gross"), x.get("charges"), x.get("net"), x.get("reason"), bool(x.get("open")), x.get("id")]
        w.writerow([("'" + str(v)) if isinstance(v, str) and v[:1] in "=+-@" else v for v in row])
        n += 1
    return buf.getvalue(), n


@app.get("/timeline", response_class=HTMLResponse)
def timeline(request: Request, day: str = "", device: str = ""):
    u = _user(request)
    if not u:
        return _to_login()
    today = pages.now_ist_day()
    day = _day(day, today)
    rows = store.events(day, device[:64] or None, store.KNOWN_KINDS)
    return pages.timeline_page(u, store.devices(), rows, day, device, badge=_badge(), partial=_partial(request),
                               live=day == today)


@app.get("/day", response_class=HTMLResponse)
def day_summary(request: Request):
    u = _user(request)
    if not u:
        return _to_login()
    x = _day_inputs(request)   # ── FLEET_APP_DAY_20261216 ── what was read here, moved out unchanged (shared with the app)
    if x["from"] != x["to"]:
        return pages.day_range_page(u, x["devs"], x["sums"], x["counts"], x["from"], x["to"], badge=_badge(),
                                    partial=_partial(request), live=x["to"] == x["today"], picked=x["pick"],
                                    legs=x["legs"], view=x["view"], an=x["an"], old=x["old"],   # ── UI_FLEET_20261225 ──
                                    open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──
    return pages.day_page(u, x["devs"], x["sums"], x["counts"], x["from"],
                          badge=_badge(), partial=_partial(request), live=x["from"] == x["today"], picked=x["pick"], old=x["old"],
                          open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──


def _day_inputs(request: Request) -> dict:
    """── FLEET_APP_DAY_20261216 ── (TD-263 part 2) what the Day summary reads for ?day= / ?from=&to= / ?device= / ?view=:
    the website's /day and the app's /api/v1/app/day both use it, so both read the same days, machines and legs."""
    today = pages.now_ist_day()
    # ── FLEET_DAY_RANGE_20261215 ── (TD-239) a period: ?from=&to= (both included, at most 366 days); ?day= or from == to is one
    # day, shown as before (open legs and all)
    q = request.query_params
    d_from = _day(q.get("from", "") or q.get("day", ""), today)
    d_to = _day(q.get("to", ""), d_from)
    if d_to < d_from:
        d_from, d_to = d_to, d_from
    if (datetime.strptime(d_to, "%Y-%m-%d") - datetime.strptime(d_from, "%Y-%m-%d")).days > 365:
        d_from = (datetime.strptime(d_to, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    # ── FLEET_DAY_MACHINES_20261215 ── (TD-240) ?device=KEY, repeated: only those machines (none ticked = all)
    devs = store.devices()
    known = {d["key"] for d in devs}
    pick = [k for k in dict.fromkeys(x[:64] for x in q.getlist("device")) if k in known]

    def only(rows):
        return [r for r in rows if r["device_key"] in pick] if pick else rows

    def only_c(c):
        return {k: v for k, v in c.items() if k in pick} if pick else c
    out = {"today": today, "devs": devs, "from": d_from, "to": d_to, "pick": pick,
           # ── UI_FLEET_20261225 ── (TD-358, finding 11) the machines whose figures of today are old, and from when; a past day has none
           "old": pages.fleet_scope(devs, store.snapshots(), time.time())["old"] if d_to == today else {},
           # ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the entry charges of the legs open at the end of the day or period
           "open_entry": day_analytics.open_entry(store.legs_open_at(d_to, pick))}
    if d_from != d_to:
        # ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) ?view= an analytics tab; the trade legs are read only for those tabs
        view = q.get("view", "summary")[:20]
        legs = store.legs(d_from, d_to, pick, None, limit=50000) if view not in ("", "summary") else None
        sums = only(store.day_summaries_between(d_from, d_to))
        an = None   # ── FLEET_LEDGER_20261215 ── (TD-244) a machine that sends its ledger: the analytics read it, as its Analytics page
        if legs is not None:
            cov = store.ledger_devices()
            a_s, a_l = day_analytics.merge(sums, legs, store.ledger_between(d_from, d_to, pick), cov)
            an = (a_s, a_l, cov)
        out.update(sums=sums, counts=only_c(store.event_counts(d_from, d_to)), view=view, legs=legs, an=an)
    else:
        out.update(sums=only(store.day_summaries(d_from)), counts=only_c(store.event_counts(d_from)))
    return out


# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the website's Day summary (a day, or a period with its analytics tabs) and
# Health for the app: the same inputs as /day and /health above, the same Bearer session as /api/v1/app/fleet.
@app.get("/api/v1/app/day")
def app_day(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    x = _day_inputs(request)
    if x["from"] != x["to"]:
        return app_fleet.day_range(u, x["devs"], x["sums"], x["counts"], x["from"], x["to"], x["today"], now,
                                   x["pick"], x["view"], x["legs"], x["an"], badge=_badge(now), old=x["old"],   # ── UI_FLEET_20261225 ──
                                   open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──
    return app_fleet.day(u, x["devs"], x["sums"], x["counts"], x["from"], x["today"], now, x["pick"], badge=_badge(now),
                         old=x["old"], open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──


@app.get("/api/v1/app/health")
def app_health(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    return app_fleet.health(u, health.reports(30), now, badge=_badge(now))



# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) the website's Support for the app: the menu, a machine's Support page
# (the same inputs as support_home / _support_page above), its requests (the website's form fields through
# _support_args) and Save on a strategy's settings (the website's typing and comparing: _coerce, _same). Reading needs
# the session only; a change (a setting, the trading switch, restart, update, roll-back) also needs a FRESH 6-digit
# code from the account's authenticator (auth.fresh_code), because the app's backend answers any device on its Wi-Fi /
# tailnet. The request is checked before the code is spent; a wrong code is a 403 (never a 401, which would end the
# app's sign-in). Recorded as the website records it, the audit line saying it came from the Scalp app.
APP_SUPPORT_KINDS = ("health", "logs", "settings", "set", "restart", "update", "rollback")
APP_CODE_KINDS = ("set", "restart", "update", "rollback")
APP_ASK_FIELDS = ("day", "show", "grep", "from", "to", "tail", "list", "errors", "strategy", "path", "value", "confirm")
APP_CODE_FAILED = ("That code did not work: type the code your authenticator app shows now (a code works once; the "
                   "next one comes within 30 s). After 5 wrong codes the account waits 15 minutes.")
APP_VIA = " (from the Scalp app)"


def _app_support_machine(request: Request, key: str):
    u = _app_user(request)
    if not u:
        return None, None, _app_refused()
    d = store.device(key[:64])
    if not d or d.get("membership", "in") != "in" or not d.get("last_seen"):
        return u, None, JSONResponse({"ok": False, "error": "No such machine in the fleet."}, status_code=404)
    return u, d, None


def _app_bad(msg: str, status: int = 400, **extra):
    return JSONResponse({"ok": False, "error": str(msg)[:600], **extra}, status_code=status)


async def _app_body(request: Request) -> Optional[dict]:
    try:
        b = await request.json()
    except Exception:
        return None
    return b if isinstance(b, dict) else None


@app.get("/api/v1/app/support")
def app_support_home(request: Request):
    u = _app_user(request)
    if not u:
        return _app_refused()
    now = time.time()
    support.expire(now)
    devs = store.devices()
    latest = {}
    for d in devs:
        r = support.listing(d["key"], None, limit=1)
        if r:
            latest[d["key"]] = r[0]
    return app_fleet.support_home(u, devs, latest, now, badge=_badge(now))


@app.get("/api/v1/app/support/{key}")
def app_support_page(request: Request, key: str, tab: str = "health", s: str = "", opened: str = ""):
    u, d, bad = _app_support_machine(request, key)
    if bad is not None:
        return bad
    now = time.time()
    support.expire(now)
    tab = tab if tab in SUPPORT_TABS else "health"
    if u["role"] != "admin":
        tab = "health"
    kinds = {"health": ["health"], "logs": ["logs"], "actions": ["set", "restart", "update", "rollback"]}.get(tab)
    reqs = support.listing(d["key"], kinds, limit=8) if kinds else []
    snap = store.snapshots().get(d["key"]) or {}
    sreq = setres = None
    refreshing = False
    if tab == "settings":
        sreq, setres, refreshing = _settings_auto_ask(u, d, now, ask=True, snap=snap or None, opened=opened == "1")
    return app_fleet.support(u, d, tab, reqs, store.audit_for(d["key"]) if tab == "audit" else [], now,
                             devs=store.devices(), sreq=sreq, setres=setres, refreshing=refreshing,
                             pick=s.strip().upper()[:20] or None, min_version=_min_version(now) if tab == "actions" else None,
                             is_vps=((snap.get("data") or {}).get("vps") if isinstance(snap.get("data"), dict) else None),
                             badge=_badge(now))


@app.post("/api/v1/app/support/{key}/ask")
async def app_support_ask(request: Request, key: str):
    u, d, bad = _app_support_machine(request, key)
    if bad is not None:
        return bad
    body = await _app_body(request)
    if body is None:
        return _app_bad("bad json")
    kind = str(body.get("kind") or "")[:16]
    if kind not in APP_SUPPORT_KINDS:
        return _app_bad("unknown request")
    if u["role"] != "admin" and kind != "health":
        return _app_bad("Viewers can run the health check only.", 403)
    f = {k: str(body[k])[:200] for k in APP_ASK_FIELDS if body.get(k) not in (None, "", False)}
    args = _support_args(kind, f)
    try:
        support.clean_args(kind, args)   # a wrong request never spends the code
    except ValueError as e:
        return _app_bad(str(e))
    if kind in APP_CODE_KINDS and not auth.fresh_code(u["username"], str(body.get("code") or "")[:10], client_ip(request)):
        return _app_bad(APP_CODE_FAILED, 403, code_failed=True)
    try:
        row = support.create(d["key"], kind, args, u["username"], via="app")
    except ValueError as e:
        return _app_bad(str(e))
    store.audit(u["username"], "support_ask", f"{d['key']} {row['summary']}{APP_VIA}", client_ip(request))
    return {"ok": True, "id": row["id"], "summary": row["summary"]}


@app.post("/api/v1/app/support/{key}/save")
async def app_support_save(request: Request, key: str):
    u, d, bad = _app_support_machine(request, key)
    if bad is not None:
        return bad
    if u["role"] != "admin":
        return _app_bad("Admins only.", 403)
    body = await _app_body(request)
    if body is None:
        return _app_bad("bad json")
    sid = str(body.get("strategy") or "").strip().upper()[:20]
    fields = body.get("fields") if isinstance(body.get("fields"), dict) else {}
    done, _sets, _r = _settings_auto_ask(u, d, time.time(), ask=False)
    data = ((done or {}).get("result") or {}).get("data") or {}
    cfg = (data.get("strategies") or {}).get(sid) if done and done.get("status") == "done" else None
    if not isinstance(cfg, dict):
        return _app_bad("Read the settings first (Read again), then save.")
    confirm = body.get("confirm") in (True, 1, "1", "on", "true")
    plan, errors = [], []
    for path, spec in list(fields.items())[:400]:
        raw, vt = (spec[0], spec[1]) if isinstance(spec, (list, tuple)) and len(spec) == 2 else (spec, "str")
        path, raw, vt = str(path)[:80], "" if raw is None else str(raw)[:4000], str(vt or "str")
        if raw == "":
            continue   # the website's form drops an empty field too (parse_qs)
        vt = vt if vt in VTYPES else "str"
        try:
            val = _coerce(vt, raw)
        except ValueError as ex:
            errors.append(f"{path}: {ex}")
            continue
        if _same(pages._pget(cfg, path), val):
            continue
        args = {"strategy": sid, "path": path, "value": val, "vtype": vt, "confirm": confirm}
        try:
            support.clean_args("set", args)
        except ValueError as ex:
            errors.append(f"{path}: {ex}")
            continue
        plan.append(args)
    if errors:
        return _app_bad("; ".join(errors))
    if not plan:
        return _app_bad("Nothing changed.")
    if not auth.fresh_code(u["username"], str(body.get("code") or "")[:10], client_ip(request)):
        return _app_bad(APP_CODE_FAILED, 403, code_failed=True)
    made = []
    for args in plan:
        row = support.create(d["key"], "set", args, u["username"], via="app")
        store.audit(u["username"], "support_ask", f"{d['key']} {row['summary']}{APP_VIA}", client_ip(request))
        made.append(args["path"])
    return {"ok": True, "made": made}

# ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) POST /devices/{key}/membership | relay | enabled removed: the portal has no admin controls.


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("MONSRV_PORT", "9200")),
                proxy_headers=False, access_log=False)
