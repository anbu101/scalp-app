"""
test_setup_routes.py — SETUP_SCREEN_20261215 (TD-232) TC-SETUP-0001…0010

The first-run Setup screen's server side (app/api/setup_routes.py) and the shared Kite login
(zerodha_routes.complete_login). Route functions are called directly with a throw-away HOME; Kite,
Telegram, Tailscale and the public-IP lookup are replaced, so nothing leaves this machine.

Run:  cd backend && PYTHONPATH=. python3 app/api/test_setup_routes.py
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="setup_routes_")
os.environ["HOME"] = TMP

from app.license import license_state as LS                 # noqa: E402
from app.license.license_state import LicenseStatus          # noqa: E402
import app.api.setup_routes as S                             # noqa: E402
import app.api.zerodha_routes as Z                           # noqa: E402
import app.api.telegram_api as T                             # noqa: E402
from app.config import setup_store                           # noqa: E402
from app.config.zerodha_credentials_store import load_credentials, save_credentials, clear_credentials   # noqa: E402
from app.config.lots_whitelist import LOTS_PATHS             # noqa: E402

assert str(setup_store.STATE_FILE).startswith(TMP), setup_store.STATE_FILE

fails, N = [], [0]


def check(tc, cond, msg, detail=""):
    N[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + f"{tc} {msg}" + ("" if cond else f"  [{str(detail)[:600]}]"))
    if not cond:
        fails.append(tc)


class Req:
    def __init__(self, body):
        self._b = body

    async def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


def post(fn, body=None):
    return asyncio.run(fn(Req({} if body is None else body)))


# ── seams ───────────────────────────────────────────────────────────
SEAM = {"vps": True, "dns": "scalp-ravi.tail1234.ts.net", "ip": "203.0.113.25", "kite": "ok"}
S._is_vps = lambda: SEAM["vps"]
S._tailscale_dns = lambda: SEAM["dns"]
S._public_ip = lambda: SEAM["ip"]
S._kite_key_status = lambda key: SEAM["kite"]
Z.zerodha_manager.refresh = lambda: None
Z.enable_trading = lambda: None          # the real one asks Kite whether the new token works


def fresh_cache():
    S._CACHE.clear()


LS.LICENSE_STATUS = LicenseStatus.VALID
LS.ENTITLEMENTS = {"strategies": ["IC_V4", "VET_V1"], "max_lots": 5, "live_trading": False, "ui_level": "standard"}

KEY, SECRET = "dummy1234efgh5678", "dummyS3cr3tS3cr3tXYZ"   # made-up test values

# ── 0001 first run ──────────────────────────────────────────────────
st = S.setup_status()
check("TC-SETUP-0001", st["needed"] is True and st["auto"] is False and st["steps"] == {
          "kite_app": False, "kite_keys": False, "kite_login": False, "telegram": None, "strategies": False}
      and st["is_admin"] is False,
      "a fresh install (no Kite keys yet) needs Setup with nothing ticked; a standard user has no Telegram step", st)

setup_store.STATE_FILE.unlink()
save_credentials(KEY, SECRET)
st_old = S.setup_status()
check("TC-SETUP-0002", st_old["needed"] is False and st_old["auto"] is True and st_old["steps"]["kite_app"] is True,
      "an install that already had Kite keys when Setup first runs is marked set up (auto), so nobody who updates sees it", st_old)
setup_store.STATE_FILE.unlink()
clear_credentials()
S.setup_status()

# ── 0003 redirect URL and IP ────────────────────────────────────────
fresh_cache()
a = S.setup_status()
SEAM.update(dns="")
fresh_cache()
b = S.setup_status()
SEAM.update(vps=False)
fresh_cache()
c = S.setup_status()
SEAM.update(vps=True, dns="scalp-ravi.tail1234.ts.net")
fresh_cache()
check("TC-SETUP-0003",
      a["redirect_url"] == "https://scalp-ravi.tail1234.ts.net/zerodha/callback" and a["public_ip"] == "203.0.113.25"
      and a["is_vps"] is True and b["redirect_url"] == "" and "Tailscale is not running on this server" in b["redirect_note"]
      and c["redirect_url"] == "http://127.0.0.1:47321/zerodha/callback" and "only works on this computer" in c["redirect_note"],
      "step 1 shows the Tailscale callback address and the server's IP; a VPS without Tailscale says so; a computer "
      "without Tailscale falls back to the local address", (a["redirect_url"], b, c["redirect_url"]))

# ── 0004 connect Kite ───────────────────────────────────────────────
r_fmt = post(S.setup_kite_keys, {"api_key": "ab-cd", "api_secret": SECRET})
SEAM["kite"] = "bad"
r_bad = post(S.setup_kite_keys, {"api_key": KEY, "api_secret": SECRET})
SEAM["kite"] = "unreachable"
r_net = post(S.setup_kite_keys, {"api_key": KEY, "api_secret": SECRET})
nothing_saved = load_credentials() is None
SEAM["kite"] = "ok"
from app.brokers import zerodha_auth as ZA   # noqa: E402
ZA.save_access_token("OLDTOKEN")
r_ok = post(S.setup_kite_keys, {"api_key": KEY, "api_secret": SECRET})
check("TC-SETUP-0004",
      not r_fmt["ok"] and "letters and numbers" in r_fmt["error"] and not r_bad["ok"] and "does not know this API key" in r_bad["error"]
      and not r_net["ok"] and "Could not reach Kite" in r_net["error"] and nothing_saved
      and r_ok["ok"] and r_ok["api_key_hint"] == "dumm…5678" and load_credentials()["api_key"] == KEY
      and ZA.load_access_token() is None and S.setup_status()["steps"]["kite_keys"] is True
      and KEY not in json.dumps(S.setup_status()) and SECRET not in json.dumps(S.setup_status()),
      "Connect Kite: a malformed key, a key Kite does not know, or no answer from Kite saves nothing; a good key is saved, "
      "the old login is cleared, and the status shows only a hint of the key and never the secret",
      (r_fmt, r_bad, r_net, r_ok))

# ── 0005 the login, by callback and by paste ────────────────────────
class FakeKite:
    mode = "ok"

    def __init__(self, api_key):
        self.api_key = api_key

    def generate_session(self, request_token, api_secret):
        if FakeKite.mode == "checksum":
            raise Exception("Invalid `checksum`.")
        if FakeKite.mode == "used":
            raise Exception("Token is invalid or has expired.")
        assert api_secret == SECRET
        return {"access_token": "ACC" + request_token[:4], "user_id": "RA1234", "user_name": "Ravi K"}


Z.KiteConnect = FakeKite
TOK = "AbCdEf0123456789XyZ0123456789abc"
page = Z.callback(None, request_token=TOK, state="")
st5 = S.setup_status()
check("TC-SETUP-0005",
      b"Login Successful" in page.body and st5["steps"]["kite_login"] is True and st5["kite"]["logged_in_today"] is True
      and st5["kite"]["user_id"] == "RA1234" and st5["kite"]["user_name"] == "Ravi K" and ZA.load_access_token() == "ACCAbCd",
      "the usual Kite callback still logs in and shows its page, and now also keeps the account id and name for Setup", st5["kite"])

ZA.clear_access_token()
r_p_bad = post(S.setup_kite_paste, {"url": "https://scalp-ravi.tail1234.ts.net/zerodha/callback?status=cancelled"})
FakeKite.mode = "checksum"
r_p_sum = post(S.setup_kite_paste, {"url": f"https://x.ts.net/zerodha/callback?status=success&request_token={TOK}"})
FakeKite.mode = "used"
r_p_used = post(S.setup_kite_paste, {"url": TOK})
FakeKite.mode = "ok"
r_p_ok = post(S.setup_kite_paste, {"url": f"https://scalp-ravi.tail1234.ts.net/zerodha/callback?action=login&type=login&status=success&request_token={TOK}"})
check("TC-SETUP-0006",
      not r_p_bad["ok"] and "did not finish" in r_p_bad["error"] and not r_p_sum["ok"] and "API secret" in r_p_sum["error"]
      and not r_p_used["ok"] and "already used or has expired" in r_p_used["error"]
      and r_p_ok == {"ok": True, "user_id": "RA1234", "user_name": "Ravi K"} and ZA.load_access_token() == "ACCAbCd",
      "'Paste the address after login' logs in from the pasted address; a cancelled login, a wrong secret and a used code "
      "each get a sentence saying what to do", (r_p_bad, r_p_sum, r_p_used, r_p_ok))

# ── 0007 Telegram ───────────────────────────────────────────────────
TG = {"getMe": (True, {"username": "ravi_scalp_bot"}), "getUpdates": (True, [])}
SENT = []
S._tg = lambda token, method, params=None: TG[method]
S._tg_send = lambda token, chat, text: SENT.append((token, chat, text)) or True
BOT = "7123456789:AAH" + "x" * 32
t_fmt = post(S.setup_telegram, {"bot_token": "nope"})
TG["getMe"] = (False, "Unauthorized")
t_auth = post(S.setup_telegram, {"bot_token": BOT})
TG["getMe"] = (True, {"username": "ravi_scalp_bot"})
t_wait = post(S.setup_telegram, {"bot_token": BOT})
TG["getUpdates"] = (True, [{"message": {"chat": {"id": -100, "type": "group", "title": "G"}}},
                           {"message": {"chat": {"id": 555, "type": "private", "first_name": "Ravi", "last_name": "K"}}}])
t_ok = post(S.setup_telegram, {"bot_token": BOT})
saved = json.loads(T.CONFIG_FILE.read_text())
LS.ENTITLEMENTS["ui_level"] = "admin"
st7 = S.setup_status()
LS.ENTITLEMENTS["ui_level"] = "standard"
check("TC-SETUP-0007",
      not t_fmt["ok"] and "7123456789:AAH" in t_fmt["error"] and not t_auth["ok"] and "does not accept" in t_auth["error"]
      and t_wait.get("waiting") is True and "@ravi_scalp_bot" in t_wait["error"] and "hi" in t_wait["error"]
      and t_ok["ok"] and t_ok["chat_title"] == "Ravi K" and t_ok["test_sent"] is True and SENT == [(BOT, "555", SENT[0][2])]
      and saved["bot_token"] == BOT and saved["channels"][0]["chat_id"] == "555" and saved["channels"][0]["enabled"] is True
      and st7["steps"]["telegram"] is True and st7["telegram"]["chat_title"] == "Ravi K",
      "Telegram: a malformed or refused token gets a sentence; before 'hi' it says which bot to message; after, the private "
      "chat is found, saved as channel 1, sent a test message, and the step is ticked for an admin user",
      (t_fmt, t_auth, t_wait, t_ok, saved.get("channels", [{}])[0]))

T.TELEGRAM_CONFIG = T._normalize_config({})
S.setup_telegram_skip()
LS.ENTITLEMENTS["ui_level"] = "admin"
st7b = S.setup_status()
LS.ENTITLEMENTS["ui_level"] = "standard"
check("TC-SETUP-0008", st7b["steps"]["telegram"] is True and st7b["telegram"]["skipped"] is True,
      "Skip for now ticks the Telegram step without a bot", st7b["telegram"])

# ── 0009 strategies ─────────────────────────────────────────────────
from app.config.strategy_loader import load_strategy_config   # noqa: E402
g = S.setup_strategies()
s_off = post(S.setup_strategy, {"strategy_id": "TMA_V2", "mode": "PAPER"})
s_cap = post(S.setup_strategy, {"strategy_id": "IC_V4", "mode": "PAPER", "lots": 6})
s_live = post(S.setup_strategy, {"strategy_id": "IC_V4", "mode": "LIVE", "lots": 1, "confirm_live": True})
s_ok = post(S.setup_strategy, {"strategy_id": "IC_V4", "mode": "PAPER", "lots": 3})
ic = load_strategy_config("IC_V4")
ic_lots = [S._path_get(ic, p) for p in LOTS_PATHS["IC_V4"]]
LS.ENTITLEMENTS["live_trading"] = True
s_noconf = post(S.setup_strategy, {"strategy_id": "VET_V1", "mode": "LIVE", "lots": 2})
s_conf = post(S.setup_strategy, {"strategy_id": "VET_V1", "mode": "LIVE", "lots": 2, "confirm_live": True})
vet = load_strategy_config("VET_V1")
g2 = S.setup_strategies()
check("TC-SETUP-0009",
      [r["id"] for r in g["strategies"]] == ["IC_V4", "VET_V1"] and g["max_lots"] == 5 and g["live_allowed"] is False
      and not s_off["ok"] and "not on your licence" in s_off["error"] and not s_cap["ok"] and "1 to 5" in s_cap["error"]
      and not s_live["ok"] and "does not include LIVE" in s_live["error"]
      and s_ok["ok"] and ic_lots == [3] * 6 and ic["trade_execution_mode"] == "PAPER"
      and not s_noconf["ok"] and "confirmation" in s_noconf["error"] and s_conf["ok"]
      and vet["trade_execution_mode"] == "LIVE" and S._path_get(vet, "quantity.lots") == 2
      and {r["id"]: (r["mode"], r["lots"]) for r in g2["strategies"]} == {"IC_V4": ("PAPER", 3), "VET_V1": ("LIVE", 2)},
      "Strategies: only the licence's strategies are listed and changed; lots above the licence cap are refused; every lots "
      "field of the strategy takes the new number; LIVE needs the licence's LIVE right and the confirmation tick",
      (g, s_off, s_cap, s_live, s_ok, ic_lots, s_noconf, s_conf, g2))

# ── 0010 finish ─────────────────────────────────────────────────────
ZA.clear_access_token()
f_miss = S.setup_complete()
post(S.setup_kite_app, {"done": True})
post(S.setup_kite_paste, {"url": TOK})
f_ok = S.setup_complete()
st10 = S.setup_status()
old = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
now = datetime.now(timezone.utc).isoformat()
check("TC-SETUP-0010",
      not f_miss["ok"] and "3 Log in to Kite" in f_miss["error"] and f_ok["ok"] and st10["needed"] is False
      and st10["auto"] is False and S._logged_in_today(now) is True and S._logged_in_today(old) is False
      and S._logged_in_today(None) is False,
      "Finish setup is refused until steps 1–3 are ticked, naming what is left; once finished Setup is no longer shown; "
      "'logged in today' means since 06:00 IST", (f_miss, f_ok, st10["needed"]))

# ── static: wiring ──────────────────────────────────────────────────
REPO = Path(__file__).resolve().parents[3]
srv = (REPO / "backend" / "app" / "api_server.py").read_text()
app_jsx = (REPO / "frontend" / "src" / "App.jsx").read_text()
conn = (REPO / "frontend" / "src" / "pages" / "Connections.jsx").read_text()
fg = (REPO / "backend" / "app" / "utils" / "funnel_guard.py").read_text()
check("TC-SETUP-0015",
      "app.include_router(setup_router)" in srv and "<SetupGate>" in app_jsx and 'path="/setup"' in app_jsx
      and 'href="#/setup"' in conn and 'ALLOWED = frozenset({("GET", CALLBACK_PATH)})' in fg and 'CALLBACK_PATH = "/zerodha/callback"' in fg,
      "the setup routes are served, the app shows Setup through SetupGate and at #/setup, Connections links to it, and "
      "Funnel still lets only the Kite callback through", "")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{N[0] - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
