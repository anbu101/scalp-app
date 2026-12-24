# backend/app/utils/test_local_api_guard.py — ── LOCAL_API_GUARD_20261224 ── (DEF-252, DEF-254) TC-APIGRD-0001…
# Who may change things through the app's own API: this computer and Tailscale always, a device on the
# same Wi-Fi only when the user allowed it on this computer, another web page never. Everybody who worked
# before (the app's window, the phone and the car over Tailscale, scripts, the Kite login) still works.
#   cd backend && PYTHONPATH=$PWD python3 app/utils/test_local_api_guard.py
import asyncio
import contextlib
import http.client
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


os.environ["HOME"] = tempfile.mkdtemp(prefix="apigrd_")
import app.api_server as API                                # noqa: E402
from app.event_bus.audit_logger import audit_muted          # noqa: E402

MAC, TS, WIFI = "127.0.0.1", "100.101.102.103", "192.168.1.23"
HOST = {MAC: "127.0.0.1:47321", TS: "100.90.80.70:47321", WIFI: "192.168.1.5:47321"}
SERVER = {MAC: "127.0.0.1", TS: "100.90.80.70", WIFI: "192.168.1.5"}


def call(method, path, peer=MAC, headers=None, body=None, client=Ellipsis, server=Ellipsis, app=None):
    """One request through the REAL app (every middleware), as a caller at `peer`. → (status, json|text, headers)"""
    h = {"host": HOST.get(peer, "127.0.0.1:47321"), "content-type": "application/json"}
    h.update(headers or {})
    raw = b"" if body is None else json.dumps(body).encode()
    path, q = (path.split("?", 1) + [""])[:2]
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": q.encode(), "root_path": "",
             "headers": [(k.lower().encode(), v.encode()) for k, v in h.items() if v is not None],
             "client": (peer, 50000) if client is Ellipsis else client,
             "server": (SERVER.get(peer, "127.0.0.1"), 47321) if server is Ellipsis else server}
    sent = []

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(m):
        sent.append(m)
    with audit_muted(), contextlib.redirect_stdout(io.StringIO()):
        asyncio.run((app or API.app)(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    out = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    try:
        parsed = json.loads(out)
    except ValueError:
        parsed = out.decode("utf-8", "replace")
    return start["status"], parsed, {k.decode().lower(): v.decode() for k, v in start["headers"]}


def refused(r):
    return r[0] == 403 and isinstance(r[1], dict) and r[1].get("code") == "control_refused"


SWITCH = ("POST", "/api/global_config")
OFF = {"trade_on": False}

print("── 1. who may change something (the real app)")
r = call(*SWITCH, peer=WIFI, body=OFF)
check("TC-APIGRD-0001 a device on the same Wi-Fi cannot switch trading on or off, and is told how to allow it",
      refused(r) and "Allow control from other devices on my Wi-Fi" in r[1]["detail"] and "Tailscale" in r[1]["detail"], r)
live = {"strategy_id": "SCALP_V1", "config": {"trade_execution_mode": "LIVE", "lots": 5}}
r1, r2 = call("POST", "/api/save_config", peer=WIFI, body=live), call("POST", "/api/kill/SCALP_V1", peer=WIFI)
check("TC-APIGRD-0002 a device on the same Wi-Fi cannot set a strategy LIVE, change its lots or KILL it",
      refused(r1) and refused(r2), (r1, r2))
r = [call("GET", p, peer=WIFI) for p in ("/status", "/api/global_config", "/api/kill/eligibility", "/api/config?strategy_id=SCALP_V1")]
check("TC-APIGRD-0003 the same device still sees every page: the GET reads answer 200", [x[0] for x in r] == [200] * 4, r)
r = {p: call(*SWITCH, peer=p, body=OFF)[0] for p in (MAC, TS)}
check("TC-APIGRD-0004 this computer and a phone over Tailscale change settings as before", r == {MAC: 200, TS: 200}, r)

print("── 2. another web page")
EVIL = {"origin": "https://evil.example", "sec-fetch-site": "cross-site"}
r1, r2 = call(*SWITCH, body=OFF, headers=EVIL), call(*SWITCH, body=OFF, headers={"origin": "null"})
check("TC-APIGRD-0005 a web page open in a browser on this computer cannot change anything", refused(r1) and refused(r2), (r1, r2))
r = call(*SWITCH, peer=TS, body=OFF, headers=EVIL)
check("TC-APIGRD-0006 nor can a web page open on the phone that reaches the app over Tailscale", refused(r), r)
app_pages = {
    "the Mac window": (MAC, {"origin": "tauri://localhost"}),
    "the Windows window": (MAC, {"origin": "http://tauri.localhost"}),
    "the Windows window (https)": (MAC, {"origin": "https://tauri.localhost"}),
    "the browser on this computer": (MAC, {"origin": "http://localhost:47321", "host": "localhost:47321"}),
    "the dev server": (MAC, {"origin": "http://127.0.0.1:3000"}),
    "the dev server by name": (MAC, {"origin": "http://localhost:3000"}),
    "the phone / the car display": (TS, {"origin": "http://100.90.80.70:47321"}),
    "the phone by its Tailscale name": (TS, {"origin": "http://my-mac.tail1234.ts.net:47321", "host": "my-mac.tail1234.ts.net:47321"}),
    "the VPS by its short name": (TS, {"origin": "http://scalp-vps:47321", "host": "scalp-vps:47321"}),
    "the dev server on the phone": (TS, {"origin": "http://100.90.80.70:3000"}),
    "a script (no Origin)": (MAC, {}),
}
bad = {n: call(*SWITCH, peer=p, body=OFF, headers=h)[:2] for n, (p, h) in app_pages.items()}
bad = {n: v for n, v in bad.items() if v[0] != 200}
check(f"TC-APIGRD-0007 the app's own pages and scripts all still save ({len(app_pages)} kinds of caller)", not bad, bad)
r = call(*SWITCH, body=OFF, headers={"host": "evil.example:47321", "origin": "http://evil.example:47321"})
check("TC-APIGRD-0008 a web page whose own name was pointed at this computer cannot change anything", refused(r), r)
names = ["127.0.0.1:47321", "localhost:47321", "[::1]:47321", "my-mac.tail1234.ts.net:47321", "MY-MAC.local:47321",
         "scalp-vps:47321", "my-mac.lan", "", None]
bad = [n for n in names if call(*SWITCH, body=OFF, headers={"host": n})[0] != 200]
check("TC-APIGRD-0009 every name the app is opened by today is known: IP, localhost, Tailscale name, short name, .local", not bad, bad)

print("── 3. reads by other web pages (CORS)")
r = {o: call("GET", "/api/config?strategy_id=SCALP_V1", headers={"origin": o})[2].get("access-control-allow-origin")
     for o in ("https://evil.example", "tauri://localhost", "http://tauri.localhost", "http://localhost:3000", "http://192.168.1.5:3000")}
check("TC-APIGRD-0010 another web page can no longer read the app's answers; the app's window and the dev server can",
      r.pop("https://evil.example") is None and all(v == k for k, v in r.items()), r)
pre = {"access-control-request-method": "POST", "access-control-request-headers": "content-type"}
r1 = call("OPTIONS", "/api/save_config", headers={"origin": "tauri://localhost", **pre})
r2 = call("OPTIONS", "/api/save_config", headers={"origin": "https://evil.example", **pre})
check("TC-APIGRD-0011 the browser's permission question before a save: yes for the app's window, no for another page",
      r1[0] == 200 and r1[2].get("access-control-allow-origin") == "tauri://localhost" and "access-control-allow-origin" not in r2[2], (r1, r2))
r = {o: call("GET", "/api/config?strategy_id=SCALP_V1", peer=TS, headers={"origin": o})[2].get("access-control-allow-origin")
     for o in ("http://my-mac.tail1234.ts.net:3000", "http://my-mac:3000", "http://evil.example:3000", "http://my-mac.ts.net.evil.example:3000",
               "https://my-mac.tail1234.ts.net")}
check("TC-APIGRD-0040 the dev server opened by the computer's Tailscale name can read the answers, as before; no other name can",
      list(r.values()) == ["http://my-mac.tail1234.ts.net:3000", "http://my-mac:3000", None, None, None], r)
r = call(*SWITCH, peer=WIFI, body=OFF, headers={"origin": "http://192.168.1.5:3000"})
check("TC-APIGRD-0012 the refusal sentence reaches the page also when the page comes from the dev server",
      refused(r) and r[2].get("access-control-allow-origin") == "http://192.168.1.5:3000", r)

print("── 4. reads that hold a secret or do something")
from app.api import telegram_api as TG                       # noqa: E402
TG.TELEGRAM_CONFIG = {**TG._normalize_config({}), "bot_token": "TEST-TOKEN"}
r1, r2 = call("GET", "/api/telegram/config", peer=WIFI), call("GET", "/api/telegram/config", headers=EVIL)
check("TC-APIGRD-0013 the Telegram settings (they hold the bot token) are not given to a Wi-Fi device or another web page",
      refused(r1) and refused(r2) and "TEST-TOKEN" not in json.dumps([r1[1], r2[1]]), (r1, r2))
r1, r2 = call("GET", "/api/telegram/config", headers={"origin": "tauri://localhost", "sec-fetch-site": "cross-site"}), call("GET", "/api/telegram/config", peer=TS)
check("TC-APIGRD-0014 the app's window and the phone over Tailscale still load the Telegram settings",
      r1[0] == r2[0] == 200 and r1[1]["bot_token"] == r2[1]["bot_token"] == "TEST-TOKEN", (r1, r2))
ran = []
API.app.state.telegram_scheduler = type("S", (), {"run_daily_summary_now": lambda s: ran.append("day"), "run_expiry_summary_now": lambda s: ran.append("expiry")})()
DBG = ("/api/telegram/debug/run-daily-summary", "/api/telegram/debug/run-expiry-summary")
bad = [call("GET", p, peer=WIFI) for p in DBG] + [call("GET", p, headers={"sec-fetch-site": "cross-site"}) for p in DBG]
good = [call("GET", p, headers={"sec-fetch-site": "none"})[0] for p in DBG]
check("TC-APIGRD-0015 the two links that send a Telegram summary count as a change: refused for a Wi-Fi device and for a picture or "
      "link in another web page, still fine typed into the browser on this computer",
      all(refused(x) for x in bad) and good == [200, 200] and ran == ["day", "expiry"], (bad, good, ran))
r = call("GET", "/zerodha/callback?request_token=x", peer=WIFI, headers={"sec-fetch-site": "cross-site"})
check("TC-APIGRD-0016 the Kite login still comes back to the app from any device", r[0] == 200 and "Not Configured" in r[1], r)

print("── 5. the setting: Allow control from other devices on my Wi-Fi")
ST, SET = ("GET", "/api/local-access/status"), ("POST", "/api/local-access/wifi")
r = call(*ST)
check("TC-APIGRD-0017 it is OFF until the user turns it on, and only this computer may change it",
      r[0] == 200 and r[1].get("allow_wifi") is False and r[1].get("can_change") is True
      and call(*ST, peer=TS)[1].get("can_change") is False and call(*ST, peer=WIFI)[1].get("can_change") is False, r)
r1, r2 = call(*SET, peer=WIFI, body={"allow": True}), call(*SET, peer=TS, body={"allow": True})
r3 = call(*SET, body={"allow": True}, headers=EVIL)
check("TC-APIGRD-0018 a Wi-Fi device, a phone over Tailscale and another web page cannot turn it on",
      r1[0] == r2[0] == r3[0] == 403 and call(*ST)[1].get("allow_wifi") is False, (r1, r2, r3))
r = [call(*SET, body=b)[0] for b in ({}, {"allow": "yes"}, {"allow": 1}, [True])]
check("TC-APIGRD-0019 anything but true or false is refused and changes nothing", r == [400] * 4 and call(*ST)[1].get("allow_wifi") is False, r)
r1 = call(*SET, body={"allow": True})
r2, r3 = call(*SWITCH, peer=WIFI, body=OFF), call(*SWITCH, peer=WIFI, body=OFF, headers=EVIL)
r4 = call(*SWITCH, peer="203.0.113.9", body=OFF)
check("TC-APIGRD-0020 with it ON a Wi-Fi device can change things; another web page and an address on the internet still cannot",
      r1[0] == 200 and r2[0] == 200 and refused(r3) and refused(r4), (r1, r2, r3, r4))
f = Path(os.environ["HOME"]) / ".scalp-app" / "state" / "local_access.json"
vals = []
for text in ("{not json", "[]", '{"allow_wifi": "true"}', "{}", None):
    f.write_text(text) if text is not None else f.unlink()
    vals.append(call(*ST)[1].get("allow_wifi"))
check("TC-APIGRD-0021 a damaged, old or missing settings file means OFF, and the app runs on", vals == [False] * 5, vals)
r = call(*SET, body={"allow": True})[0], call(*SET, body={"allow": False})[0], call(*SWITCH, peer=WIFI, body=OFF)
check("TC-APIGRD-0022 turned OFF again it applies at once, without a restart", r[0] == r[1] == 200 and refused(r[2]), r)

print("── 6. where a caller is (the rule by itself)")
from app.utils import local_api_guard as G                   # noqa: E402


def where(client, headers=(), server=("0.0.0.0", 47321)):
    return G.caller({"client": client, "server": server, "headers": [(k.encode(), v.encode()) for k, v in headers]})


want = {"127.0.0.1": G.HERE, "127.8.9.1": G.HERE, "::1": G.HERE, "::ffff:127.0.0.1": G.HERE,
        "100.64.0.0": G.TAILSCALE, "100.127.255.255": G.TAILSCALE, "::ffff:100.100.1.1": G.TAILSCALE, "fd7a:115c:a1e0::1": G.TAILSCALE,
        "100.63.255.255": G.OTHER, "100.128.0.0": G.OTHER, "192.168.1.9": G.WIFI, "10.0.0.4": G.WIFI, "172.16.0.1": G.WIFI,
        "172.32.0.1": G.OTHER, "169.254.7.7": G.WIFI, "fe80::1%en0": G.WIFI, "fd00::5": G.WIFI, "::ffff:192.168.1.9": G.WIFI,
        "8.8.8.8": G.OTHER, "fd7a:115c:a1e1::1": G.WIFI, "0.0.0.0": G.OTHER, "::": G.OTHER, "": G.OTHER, "evil": G.OTHER, "testclient": G.OTHER}
got = {a: where((a, 1)) for a in want}
check(f"TC-APIGRD-0023 {len(want)} addresses are sorted right: this computer, Tailscale, the local network, elsewhere",
      got == want, {a: (got[a], want[a]) for a in want if got[a] != want[a]})
check("TC-APIGRD-0024 a request whose sender is not known is refused, never taken for this computer",
      where(None) == where((None, 0)) == G.OTHER and refused(call(*SWITCH, client=None, body=OFF)), where(None))
check("TC-APIGRD-0025 this computer opened by its own Wi-Fi address is this computer; the neighbour is not",
      where(("192.168.1.5", 1), server=("192.168.1.5", 47321)) == G.HERE and where(("192.168.1.6", 1), server=("192.168.1.5", 47321)) == G.WIFI)
XF = "x-forwarded-for"
got = [where(("127.0.0.1", 1), [(XF, v)]) for v in ("192.168.1.9", "100.90.1.1", "127.0.0.1", "8.8.8.8, 127.0.0.1", "garbage", "")]
check("TC-APIGRD-0026 a forwarded address on a request from this computer can only make it stricter",
      got == [G.WIFI, G.TAILSCALE, G.HERE, G.OTHER, G.OTHER, G.HERE], got)
got = [where((p, 1), [(XF, "127.0.0.1")]) for p in ("192.168.1.9", "8.8.8.8")] + [where(("127.0.0.1", 1), [(XF, "127.0.0.1"), (XF, "192.168.1.9")])]
check("TC-APIGRD-0027 a Wi-Fi device cannot call itself this computer with a forwarded address", got == [G.WIFI, G.OTHER, G.WIFI], got)

said = []
real, G._audit = G._audit, said.append
g = G.LocalApiGuard(None)
g_send = lambda m: asyncio.sleep(0)                          # noqa: E731
asyncio.run(g({"type": "http", "method": "POST", "path": "/x\n[10:00:00] [KILL] made up\r" + "y" * 5000, "headers": [], "client": (WIFI, 1)}, None, g_send))
G._audit = real
check("TC-APIGRD-0041 a refused request is one short line in the log: a Wi-Fi device cannot write lines of its own into it",
      len(said) == 1 and "\n" not in said[0] and "\r" not in said[0] and len(said[0]) < 300 and "from 192.168.1.23: wifi" in said[0], said)

print("── 7. through a real web server on a throw-away port")
import uvicorn                                               # noqa: E402
from fastapi import FastAPI                                  # noqa: E402
tiny = FastAPI()
tiny.add_middleware(G.LocalApiGuard)


@tiny.post("/change")
def _change():
    return {"ok": True}


s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
srv = uvicorn.Server(uvicorn.Config(tiny, log_level="critical", access_log=False, lifespan="off"))
th = threading.Thread(target=lambda: asyncio.run(srv.serve(sockets=[s])), daemon=True)
th.start()
for _ in range(200):
    if srv.started:
        break
    time.sleep(0.05)


def post(headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", "/change", body=b"{}", headers=headers)
    r_ = c.getresponse()
    b_ = r_.read()
    c.close()
    return r_.status, b_


with audit_muted():
    got = [post(h)[0] for h in ({}, {"X-Forwarded-For": "127.0.0.1"}, {"X-Forwarded-For": "100.90.1.1"},
                                {"X-Forwarded-For": "192.168.1.9"}, {"X-Forwarded-For": "8.8.8.8"}, {"Origin": "https://evil.example"})]
srv.should_exit = True
th.join(10)
check("TC-APIGRD-0028 behind the web server the app really uses: this computer saves, a proxied outside address does not",
      got == [200, 200, 200, 403, 403, 403], got)

print("── 8. every route of the app")
open_, sockets = [], []
for rt in API.app.routes:
    if type(rt).__name__ == "APIWebSocketRoute":
        sockets.append(rt.path)
    for m in sorted(getattr(rt, "methods", None) or ()):
        if m in ("GET", "HEAD", "OPTIONS"):
            continue
        scope = {"type": "http", "method": m, "path": rt.path, "headers": [(b"host", b"192.168.1.5:47321")],
                 "client": (WIFI, 1), "server": ("192.168.1.5", 47321)}
        if G.refusal(scope, lambda: False) is None:
            open_.append(f"{m} {rt.path}")
n = sum(1 for rt in API.app.routes for m in (getattr(rt, "methods", None) or ()) if m not in ("GET", "HEAD", "OPTIONS"))
check(f"TC-APIGRD-0029 all {n} routes that change something refuse a Wi-Fi device; only the margin preview (a read) stays open",
      n > 80 and open_ == ["POST /api/backtest/margin-estimate"], (n, open_))
check("TC-APIGRD-0030 the app takes no commands over a WebSocket (one added later needs the same guard)", sockets == [], sockets)
kinds = [m.cls.__name__ for m in API.app.user_middleware]
check("TC-APIGRD-0031 order: the Funnel guard outermost, then CORS, then this guard", kinds[-3:] == ["FunnelGuard", "CORSMiddleware", "LocalApiGuard"], kinds)

reads = {rt.path for rt in API.app.routes if "GET" in (getattr(rt, "methods", None) or ()) and G.refusal(
    {"type": "http", "method": "GET", "path": rt.path, "headers": [], "client": (WIFI, 1), "server": None}, lambda: False)}
check("TC-APIGRD-0039 the only reads a Wi-Fi device does not get are the Telegram ones (token, chats, the two send-now links)",
      reads == {"/api/telegram/" + x for x in ("config", "bot-info", "chat-info", "known-chats", "debug/run-daily-summary",
                                               "debug/run-expiry-summary")}, reads)

print("── 9. the old settings route (DEF-254) and the credentials log")
from app.config import strategy_loader as SL                 # noqa: E402
SL.save_strategy_config("SCALP_V1", {**SL.load_strategy_config("SCALP_V1"), "trade_execution_mode": "PAPER"})
before = SL.load_strategy_config("SCALP_V1")
r1 = call("POST", "/strategies/SCALP_V1/config", body={"trade_execution_mode": "LIVE", "lots": 999})
r2 = call("GET", "/strategies/SCALP_V1/config")
check("TC-APIGRD-0032 the old settings route answers 'retired' and changes nothing", r1[0] == r2[0] == 410
      and "Settings" in r1[1]["detail"] and SL.load_strategy_config("SCALP_V1") == before, (r1, r2))
from app.api import zerodha_routes as ZR                     # noqa: E402
saved = []
ZR.save_credentials = lambda k, s_: saved.append((k, s_))
ZR.zerodha_manager.refresh = lambda: None
out = io.StringIO()
with contextlib.redirect_stdout(out):
    ans = ZR.configure({"api_key": "TESTKEY-ABC", "api_secret": "TESTSECRET-XYZ"})
check("TC-APIGRD-0033 saving the Kite keys writes neither the key nor the secret to the log",
      saved == [("TESTKEY-ABC", "TESTSECRET-XYZ")] and ans == {"configured": True}
      and "TESTSECRET" not in out.getvalue() and "TESTKEY" not in out.getvalue() and "credentials received" in out.getvalue(), out.getvalue())

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
