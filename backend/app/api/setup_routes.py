# backend/app/api/setup_routes.py — ── SETUP_SCREEN_20261215 ── (TD-232, onboarding piece 3)
#
# The first-run Setup screen (frontend/src/pages/Setup.jsx). Five steps:
#   1 Create your Kite app   the redirect URL and the IP to whitelist, each copyable
#   2 Connect Kite           the API key is checked with Kite's login page before it is saved
#   3 Log in to Kite         the usual login; "Paste the address after login" when the callback never arrives
#   4 Telegram (admin only)  bot token → the chat that sent "hi" is found → test message
#   5 Strategies             the licence's strategies with their lots and mode, editable within the licence
#
#   GET  /api/setup/status            every step's tick, the redirect URL, the public IP, the account name
#   POST /api/setup/kite_app          {"done": true}                       step 1 acknowledged
#   POST /api/setup/kite_keys         {"api_key", "api_secret"}            check the key with Kite, then save
#   POST /api/setup/kite_paste        {"url"}                              the address bar after login, or the token
#   POST /api/setup/telegram          {"bot_token"}                        find the chat, save, send a test
#   POST /api/setup/telegram_skip     {}
#   GET  /api/setup/strategies        the licence's strategies: mode, lots, cap
#   POST /api/setup/strategy          {"strategy_id", "mode", "lots", "confirm_live"}
#   POST /api/setup/complete          refused until steps 1–3 are ticked
#
# An install that already has Kite credentials when this first runs is marked set up (auto), so nobody who
# updates sees the screen. User-facing failures answer 200 {"ok": false, "error": "<a sentence>"}.
# Local UI only; Funnel lets only GET /zerodha/callback through (funnel_guard), so none of this is public.
from __future__ import annotations

import ipaddress
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import requests
from fastapi import APIRouter, Request

from app.config import setup_store
from app.config.lots_whitelist import LOTS_PATHS
from app.config.zerodha_credentials_store import load_credentials, save_credentials
from app.license import license_state

router = APIRouter()

# ── TSG_V2_20261216 ── TSG_V2 after TSG_V1
ORDER = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "BB_V1", "BB_V2", "HA_V1",
         "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "BRK_V1", "EMC_V1", "BB_V3", "SNX_V1"]   # ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ──
MODES = ("OFF", "PAPER", "LIVE")
IST = timezone(timedelta(hours=5, minutes=30))
DESKTOP_REDIRECT = "http://127.0.0.1:47321/zerodha/callback"
_CACHE: dict = {}
_CACHE_S = 600


# ── seams (tests replace these) ─────────────────────────────────────
def _is_vps() -> bool:
    import os
    return os.environ.get("SCALP_SUPERVISED", "") == "systemd"


def _tailscale_dns() -> str:
    """This machine's Tailscale name (scalp-ravi.tail1234.ts.net), or '' when Tailscale is not running."""
    for b in ("tailscale", "/usr/bin/tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):
        exe = shutil.which(b) if "/" not in b else b
        if not exe:
            continue
        try:
            out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=6)
            if out.returncode != 0:
                continue
            return str((json.loads(out.stdout).get("Self") or {}).get("DNSName") or "").rstrip(".")
        except Exception:
            continue
    return ""


def _public_ip() -> str:
    """The IPv4 address Kite sees orders coming from. A VPS has it on its own interface; elsewhere ask ipify."""
    if _is_vps():
        try:
            out = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture_output=True,
                                 text=True, timeout=4).stdout
            for m in re.finditer(r"inet (\d+\.\d+\.\d+\.\d+)/", out):
                ip = ipaddress.ip_address(m.group(1))
                if ip.is_global and ip not in ipaddress.ip_network("100.64.0.0/10"):
                    return str(ip)
        except Exception:
            pass
    try:
        r = requests.get("https://api.ipify.org", timeout=5)
        ip = r.text.strip()
        ipaddress.IPv4Address(ip)
        return ip
    except Exception:
        return ""


def _kite_key_status(api_key: str) -> str:
    """'ok' | 'bad' | 'unreachable' — Kite's login page answers a real key with a redirect and a
    wrong one with 400 "Invalid `api_key`" (checked 15 Dec 2026). The secret can only be checked at login."""
    try:
        r = requests.get("https://kite.zerodha.com/connect/login", params={"v": "3", "api_key": api_key},
                         timeout=8, allow_redirects=False)
    except Exception:
        return "unreachable"
    if r.status_code in (301, 302, 303, 307, 308, 200):
        return "ok"
    if r.status_code == 400 and "api_key" in (r.text or ""):
        return "bad"
    return "unreachable"


def _tg(token: str, method: str, params=None):
    from app.api.telegram_api import _tg_get
    return _tg_get(token, method, params)


def _tg_send(token: str, chat_id: str, text: str) -> bool:
    from app.api.telegram_api import send_telegram_message
    return send_telegram_message(token, chat_id, text)


def _cached(name, fn):
    hit = _CACHE.get(name)
    if hit and time.time() - hit[1] < _CACHE_S:
        return hit[0]
    v = fn()
    _CACHE[name] = (v, time.time())
    return v


# ── helpers ────────────────────────────────────────────────────────
def _hint(key: str) -> str:
    key = key or ""
    return f"{key[:4]}…{key[-4:]}" if len(key) > 10 else ("…" if key else "")


def _logged_in_today(login_at) -> bool:
    if not login_at:
        return False
    try:
        t = datetime.fromisoformat(str(login_at).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
    except Exception:
        return False
    now = datetime.now(IST)
    # Kite's day turns at 06:00 IST: a login before 06:00 today belongs to yesterday's session.
    start = now.replace(hour=6, minute=0, second=0, microsecond=0)
    if now < start:
        start -= timedelta(days=1)
    return t.astimezone(IST) >= start


def _telegram_state() -> dict:
    try:
        from app.api import telegram_api as T
        cfg = T._normalize_config(T.TELEGRAM_CONFIG)
    except Exception:
        return {"configured": False, "chat_title": ""}
    ch = (cfg.get("channels") or [{}])[0]
    ok = bool(cfg.get("bot_token")) and bool(str(ch.get("chat_id") or "").strip())
    return {"configured": ok, "chat_title": setup_store.load_state().get("telegram_chat_title", "") if ok else ""}


def _body(request_json) -> dict:
    return request_json if isinstance(request_json, dict) else {}


async def _json(request: Request) -> dict:
    try:
        return _body(await request.json())
    except Exception:
        return {}


def _first_run_check() -> None:
    """Once per install: credentials already there = an existing user → set up already."""
    if setup_store.state_exists():
        return
    if load_credentials():
        setup_store.mark_completed(auto=True)
    else:
        setup_store.update_state(created_at=setup_store._now())


def _redirect() -> tuple[str, str]:
    dns = _cached("dns", _tailscale_dns)
    if dns:
        return f"https://{dns}/zerodha/callback", ""
    if _is_vps():
        return "", "Tailscale is not running on this server, so Kite cannot send you back to the app. Ask Anbu."
    return DESKTOP_REDIRECT, "Tailscale is not running on this computer, so this address only works on this computer."


# ── routes ──────────────────────────────────────────────────────────
@router.get("/api/setup/status")
def setup_status():
    _first_run_check()
    st = setup_store.load_state()
    creds = load_credentials() or {}
    from app.brokers.zerodha_auth import load_login_time
    login_at = load_login_time() if creds else None
    prof = setup_store.load_profile()
    admin = license_state.ui_level() == "admin"
    redirect, redirect_note = _redirect()
    tg = _telegram_state()
    steps = {
        "kite_app": bool(st.get("kite_app_ack")) or bool(creds),
        "kite_keys": bool(creds),
        "kite_login": bool(login_at),
        "telegram": (tg["configured"] or bool(st.get("telegram_skipped"))) if admin else None,
        "strategies": bool(st.get("completed_at")),
    }
    return {
        "needed": not st.get("completed_at"),
        "completed_at": st.get("completed_at"),
        "auto": bool(st.get("auto")),
        "is_admin": admin,
        "is_vps": _is_vps(),
        "redirect_url": redirect,
        "redirect_note": redirect_note,
        "public_ip": _cached("ip", _public_ip),
        "steps": steps,
        "kite": {"configured": bool(creds), "api_key_hint": _hint(creds.get("api_key", "")),
                 "login_at": login_at, "logged_in_today": _logged_in_today(login_at),
                 "user_id": prof.get("user_id", ""), "user_name": prof.get("user_name", "")},
        "telegram": {**tg, "skipped": bool(st.get("telegram_skipped"))},
    }


@router.post("/api/setup/kite_app")
async def setup_kite_app(request: Request):
    setup_store.update_state(kite_app_ack=bool((await _json(request)).get("done", True)))
    return {"ok": True}


@router.post("/api/setup/kite_keys")
async def setup_kite_keys(request: Request):
    b = await _json(request)
    key, secret = str(b.get("api_key") or "").strip(), str(b.get("api_secret") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{6,64}", key):
        return {"ok": False, "error": "The API key is letters and numbers only. Copy it again from your app's page."}
    if not re.fullmatch(r"[A-Za-z0-9]{10,64}", secret):
        return {"ok": False, "error": "The API secret is letters and numbers only. Copy it again from your app's page."}
    s = _kite_key_status(key)
    if s == "bad":
        return {"ok": False, "error": "Kite does not know this API key. Check it on your app's page at developers.kite.trade."}
    if s != "ok":
        return {"ok": False, "error": "Could not reach Kite to check the key. Check the internet connection and try again."}
    save_credentials(key, secret)
    from app.brokers.zerodha_auth import clear_access_token
    clear_access_token()          # a new key needs a new login
    try:
        from app.api.zerodha_routes import zerodha_manager
        zerodha_manager.refresh()
    except Exception as e:
        print(f"[SETUP] zerodha refresh after new keys: {e}")
    return {"ok": True, "api_key_hint": _hint(key),
            "note": "Kite accepted the key. The secret is checked when you log in, in the next step."}


def parse_login_address(text: str) -> tuple[str, str]:
    """(request_token, error). Accepts the whole address after login or the bare request_token."""
    t = (text or "").strip()
    if not t:
        return "", "Paste the address from the browser's address bar."
    if re.fullmatch(r"[A-Za-z0-9]{16,64}", t):
        return t, ""
    try:
        q = parse_qs(urlparse(t).query)
    except Exception:
        q = {}
    if (q.get("status") or [""])[0] not in ("", "success"):
        return "", "That address says the login did not finish. Log in to Kite again."
    tok = (q.get("request_token") or [""])[0]
    if not re.fullmatch(r"[A-Za-z0-9]{16,64}", tok):
        return "", "That address has no login code in it. Log in again and copy the address once the page has loaded."
    return tok, ""


def friendly_login_error(msg: str) -> str:
    m = (msg or "").lower()
    if "checksum" in m or "api_secret" in m:
        return "Kite refused the API secret. Go back to step 2 and paste the secret again."
    if "token is invalid" in m or "expired" in m:
        return "That login was already used or has expired (Kite allows a few minutes). Log in to Kite again."
    if "api_key" in m:
        return "Kite does not know the saved API key. Go back to step 2."
    return f"Kite refused the login: {msg}"


@router.post("/api/setup/kite_paste")
async def setup_kite_paste(request: Request):
    tok, err = parse_login_address(str((await _json(request)).get("url") or ""))
    if err:
        return {"ok": False, "error": err}
    from app.api.zerodha_routes import complete_login
    try:
        data = complete_login(tok)
    except Exception as e:
        return {"ok": False, "error": friendly_login_error(str(e))}
    return {"ok": True, "user_id": data.get("user_id", ""), "user_name": data.get("user_name", "")}


@router.post("/api/setup/telegram")
async def setup_telegram(request: Request):
    token = str((await _json(request)).get("bot_token") or "").strip()
    if not re.fullmatch(r"\d{5,12}:[A-Za-z0-9_-]{30,60}", token):
        return {"ok": False, "error": "A bot token looks like 7123456789:AAH… Copy the whole line BotFather sent."}
    ok, me = _tg(token, "getMe")
    if not ok:
        return {"ok": False, "error": f"Telegram does not accept this token ({me}). Copy it again from BotFather."}
    bot = "@" + str((me or {}).get("username") or "your bot")
    ok, ups = _tg(token, "getUpdates")
    if not ok:
        return {"ok": False, "error": f"Telegram did not answer ({ups}). Try again in a minute.", "bot": bot}
    chat = None
    for u in reversed(ups or []):
        c = ((u or {}).get("message") or {}).get("chat") or {}
        if c.get("type") == "private" and c.get("id") is not None:
            chat = c
            break
    if not chat:
        return {"ok": False, "waiting": True, "bot": bot,
                "error": f"No message yet. Open {bot} in Telegram and send it: hi"}
    from app.api import telegram_api as T
    title = T._chat_title(chat) or str(chat["id"])
    cfg = T._normalize_config(T.TELEGRAM_CONFIG)
    cfg["bot_token"] = token
    cfg["channels"][0]["chat_id"] = str(chat["id"])
    cfg["channels"][0]["enabled"] = True
    T.TELEGRAM_CONFIG = T._normalize_config(cfg)
    T.save_telegram_config_to_file(T.TELEGRAM_CONFIG)
    setup_store.update_state(telegram_chat_title=title, telegram_skipped=False)
    sent = _tg_send(token, str(chat["id"]), "✅ Scalp Terminal is connected. Alerts will come here.")
    return {"ok": True, "bot": bot, "chat_title": title, "test_sent": bool(sent)}


@router.post("/api/setup/telegram_skip")
def setup_telegram_skip():
    setup_store.update_state(telegram_skipped=True)
    return {"ok": True}


def _cap() -> int:
    """Highest lots a strategy may take here: the licence's max_lots (0 = none set → 999)."""
    try:
        m = int(license_state.ENTITLEMENTS.get("max_lots") or 0)
    except Exception:
        m = 0
    return m if m > 0 else 999


def _path_get(cfg, dotted):
    cur = cfg
    for seg in dotted.split("."):
        if isinstance(cur, list):
            try:
                cur = cur[int(seg)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(seg)
        else:
            return None
    return cur


@router.get("/api/setup/strategies")
def setup_strategies():
    from app.config.strategy_loader import load_strategy_config
    rows = []
    for sid in ORDER:
        if sid not in LOTS_PATHS or not license_state.license_allows_strategy(sid):
            continue
        try:
            cfg = load_strategy_config(sid) or {}
        except Exception:
            cfg = {}
        lots = _path_get(cfg, LOTS_PATHS[sid][0])
        mode = cfg.get("trade_execution_mode") or "OFF"
        rows.append({"id": sid, "mode": "LIVE" if mode == "PAPER_LIVE" else mode,
                     "lots": lots if isinstance(lots, int) and not isinstance(lots, bool) else None})
    return {"strategies": rows, "max_lots": _cap(),
            "live_allowed": bool(license_state.ENTITLEMENTS.get("live_trading", False))}


@router.post("/api/setup/strategy")
async def setup_strategy(request: Request):
    b = await _json(request)
    sid, mode, lots = str(b.get("strategy_id") or ""), str(b.get("mode") or "").upper(), b.get("lots")
    if sid not in LOTS_PATHS or not license_state.license_allows_strategy(sid):
        return {"ok": False, "error": f"{sid or 'That strategy'} is not on your licence."}
    if mode not in MODES:
        return {"ok": False, "error": "The mode is OFF, PAPER or LIVE."}
    if mode == "LIVE":
        if not license_state.ENTITLEMENTS.get("live_trading", False):
            return {"ok": False, "error": "Your licence does not include LIVE trading yet. Ask Anbu."}
        if b.get("confirm_live") is not True:
            return {"ok": False, "error": "LIVE places real orders with real money. Tick the confirmation first."}
    cap = _cap()
    if lots is not None:
        if isinstance(lots, bool) or not isinstance(lots, int) or not 1 <= lots <= cap:
            return {"ok": False, "error": f"Lots must be a whole number from 1 to {cap}."}
    from app.config.strategy_loader import load_strategy_config_ex, save_strategy_config
    from app.routes.config_routes import UNREADABLE, _whitelist_merge
    from app.config.live_change import log_live_change   # ── LIVE_CONFIRM_20261224 ── (TD-340)
    # ── AUDIT_FIXES_20261224 ── (DEF-256) never store the defaults over a file that cannot be read
    current, unreadable = load_strategy_config_ex(sid)
    if unreadable:
        return {"ok": False, "error": UNREADABLE}
    current = current or {}
    # Same merge as the lots-only Settings page: lots paths + mode only, licence clamp, BB_V1 leg split.
    # Lists in the stored config (IC legs) are written in place by index.
    merged = _whitelist_merge(sid, current, _with_lots(current, sid, lots, mode))
    save_strategy_config(sid, merged)
    log_live_change(sid, current, merged, "the Setup screen", request)
    return {"ok": True, "strategy_id": sid, "mode": merged.get("trade_execution_mode"),
            "lots": _path_get(merged, LOTS_PATHS[sid][0])}


def _with_lots(current: dict, sid: str, lots, mode: str) -> dict:
    """_whitelist_merge reads each lots path with list indices; give it the stored shape with the new lots."""
    from copy import deepcopy
    out = deepcopy(current) if isinstance(current, dict) else {}
    if lots is not None:
        for p in LOTS_PATHS[sid]:
            segs = p.split(".")
            cur = out
            ok = True
            for i, s in enumerate(segs[:-1]):
                nxt = segs[i + 1]
                if isinstance(cur, list):
                    try:
                        cur = cur[int(s)]
                    except (ValueError, IndexError):
                        ok = False
                        break
                else:
                    if not isinstance(cur.get(s), (dict, list)):
                        cur[s] = [] if nxt.isdigit() else {}
                    cur = cur[s]
            if not ok:
                continue
            last = segs[-1]
            if isinstance(cur, list):
                try:
                    cur[int(last)] = lots
                except (ValueError, IndexError):
                    pass
            elif isinstance(cur, dict):
                cur[last] = lots
    out["trade_execution_mode"] = mode
    return out


@router.post("/api/setup/complete")
def setup_complete():
    s = setup_status()["steps"]
    missing = [n for k, n in (("kite_app", "1 Create your Kite app"), ("kite_keys", "2 Connect Kite"),
                              ("kite_login", "3 Log in to Kite")) if not s[k]]
    if missing:
        return {"ok": False, "error": "Not done yet: " + ", ".join(missing) + "."}
    st = setup_store.mark_completed(auto=False)
    return {"ok": True, "completed_at": st["completed_at"]}
