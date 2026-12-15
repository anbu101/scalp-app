# monitor_server/test_debug_link.py — ── DEBUG_LINK_20261215 ── (TD-238) TC-CLAUDE-0001..0009
# "Debug with Claude": the link under a relayed alert (Telegram button, portal Alerts page), the read-only
# support token, `scalp-support alert <id>`. Real FastAPI app under uvicorn, throw-away databases and HOME.
#   python3 monitor_server/test_debug_link.py
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="dbglink_"))
(TMP / "secrets").mkdir()
(TMP / "home").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
os.environ.pop("MONSRV_DEBUG_LINK", None)
os.environ.pop("MONSRV_DEBUG_REPO", None)
sys.path.insert(0, str(HERE))
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.execute("INSERT INTO licenses VALUES ('SCLP-RAVI-AAAA-BBBB', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)")

import httpx        # noqa: E402
import uvicorn      # noqa: E402
import auth         # noqa: E402
import debug_link   # noqa: E402
import relay        # noqa: E402
import server       # noqa: E402
import store        # noqa: E402
import support      # noqa: E402

relay._ensure_worker = lambda: None
RESULTS = []


def check(tc, ok, what, extra=""):
    RESULTS.append(bool(ok))
    print(("  PASS" if ok else "  FAIL") + f"  {tc} {what}" + ("" if ok else f"  [{extra}]"))


def query(u):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)


TS = 1765772160.0   # 2025-12-15 09:46:00 IST
EV = {"id": 4321, "kind": "CRITICAL", "ts": TS,
      "data": {"codename": "Velvet", "strategy_id": "VET_V1",
               "message": "VET_V1 LIVE entry failed: IP (2a02:4780::1) is not allowed to place orders. access_token=abcd1234efgh "
                          "bot 123456789:AAHfakefakefakefakefakefakefakefake12 key SCLP-RAVI-AAAA-BBBB"}}

# ── TC-CLAUDE-0001 the prompt
p = debug_link.prompt("Ravi VPS", EV)
ok = ("alert #4321" in p and "CRITICAL alert" in p and '"Ravi VPS"' in p and "Velvet" in p and "15 Dec 2025 09:46:00 IST" in p
      and "./scalp-support alert 4321" in p and "CLAUDE.md" in p and "Read only" in p
      and "Known-cause rule kite_ip_not_allowed" in p
      and "SCLP-RAVI" not in p and "abcd1234efgh" not in p and "AAHfake" not in p)
check("TC-CLAUDE-0001", ok, "the Debug prompt names the alert number, kind, machine label, strategy, IST time and known cause, "
      "says read only and how to start; licence key and token-shaped values are hidden", p[:400])

# ── TC-CLAUDE-0002 the link
u = debug_link.url("Ravi VPS", EV)
qs = query(u or "")
big = dict(EV, data=dict(EV["data"], message="x " * 4000))
ub = debug_link.url("Ravi VPS", big)
os.environ["MONSRV_DEBUG_LINK"] = "0"
off = debug_link.url("Ravi VPS", EV)
os.environ.pop("MONSRV_DEBUG_LINK")
ok = (u is not None and u.startswith("https://claude.ai/code/new?") and qs.get("repo") == ["anbu101/scalp-app"]
      and qs.get("q") == [p] and "+" not in u and len(u) <= debug_link.MAX_URL
      and ub is not None and len(ub) <= debug_link.MAX_URL and "./scalp-support alert 4321" in query(ub)["q"][0]
      and off is None and debug_link.url("Ravi VPS", dict(EV, id=None)) is None)
check("TC-CLAUDE-0002", ok, "the link is claude.ai/code/new with repo + the prompt (spaces as %20), stays under the size cap "
      "even for a huge message (the message is cut, the steps stay), and is off with MONSRV_DEBUG_LINK=0 or without an alert id",
      f"{(u or '')[:120]} len={len(u or '')} big={len(ub or '')} off={off}")

# ── TC-CLAUDE-0003 relay: each fresh alert carries the button; notes do not; plan() unchanged
relay._sent.clear()
relay._folded.clear()
dev = {"key": "SCLP-RAVI-AAAA-BBBB", "label": "Ravi VPS", "relay": 1}
now = time.time()
evs = [dict(EV, id=10 + i, ts=now - 5) for i in range(8)] + [dict(EV, id=99, ts=now - 3600)]
items = relay.plan_items(dev, evs, now)
relay._sent.clear()
relay._folded.clear()
texts = relay.plan(dev, evs, now)
alerts_i = [i for i in items if i[0].startswith("🚨")]
btn = alerts_i[0][1]["inline_keyboard"][0][0] if alerts_i and alerts_i[0][1] else {}
ok = (len(alerts_i) == relay.PER_MIN and all(m and len(m["inline_keyboard"]) == 1 for _, m in alerts_i)
      and btn.get("text") == debug_link.BUTTON_TEXT and query(btn.get("url", "")).get("q", [""])[0].count("alert #10") == 1
      and all(m is None for t, m in items if not t.startswith("🚨")) and texts == [t for t, _ in items]
      and "Likely cause" in alerts_i[0][0] and "SCLP-RAVI" not in btn.get("url", ""))
check("TC-CLAUDE-0003", ok, "relay: every fresh alert message carries one 'Debug with Claude' button for its own alert; "
      "the 'reconnected' and 'more alerts' notes carry none; plan() returns the same texts as before",
      f"{len(alerts_i)} {[bool(m) for _, m in items]}")

# ── TC-CLAUDE-0004 delivery: the button goes as reply_markup; refused twice → the alert goes without it
_keep = (relay._send, relay.time.sleep, relay.urllib.request.urlopen)
calls = []
relay.time.sleep = lambda s: None
relay._send = lambda tok, chat, text, mk=None: calls.append(mk) or (mk is None)
relay._deliver(("T", "C", "ALERT", {"inline_keyboard": []}))
refused = list(calls)
calls.clear()
relay._send = lambda tok, chat, text, mk=None: calls.append(mk) or True
relay._deliver(("T", "C", "ALERT", {"inline_keyboard": []}))
fine = list(calls)
relay._send = _keep[0]
posted = []


class _R:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


relay.urllib.request.urlopen = lambda req, timeout=8: posted.append(urllib.parse.parse_qs(req.data.decode())) or _R()
relay._send("T", "C", "ALERT", relay._debug(dev, EV))
relay._send("T", "C", "PLAIN")
relay._send, relay.time.sleep, relay.urllib.request.urlopen = _keep
mk = json.loads(posted[0]["reply_markup"][0]) if posted and "reply_markup" in posted[0] else {}
ok = (refused == [{"inline_keyboard": []}, {"inline_keyboard": []}, None] and fine == [{"inline_keyboard": []}]
      and mk.get("inline_keyboard", [[{}]])[0][0].get("url", "").startswith("https://claude.ai/code/new?")
      and "reply_markup" not in posted[1])
check("TC-CLAUDE-0004", ok, "Telegram: the button is sent as reply_markup; if Telegram refuses the message with its button "
      "twice, the alert is sent again without it (the alert always arrives); plain messages carry no markup",
      f"{refused} {fine} {list(posted[1]) if len(posted) > 1 else posted}")

# ── the live app
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{PORT}"
t0 = time.time() - 120
httpx.post(BASE + "/api/v1/ingest", json={
    "key": "SCLP-RAVI-AAAA-BBBB", "machine_id": "HW-RAVI", "app_version": "12.0.72", "epoch": "E1",
    "events": [{"seq": 1, "ts": t0 - 600, "kind": "CRITICAL", "data": {"message": "feed stalled 40s", "codename": "Velvet"}},
               {"seq": 2, "ts": t0, "kind": "CRITICAL", "data": EV["data"]}]})
with store.conn() as c:
    AID = c.execute("SELECT id FROM events WHERE seq=2").fetchone()[0]
    FIRST = c.execute("SELECT id FROM events WHERE seq=1").fetchone()[0]
sec = auth.add_user("anbu", "admin-pass-12345", "admin")
sess = auth.login("anbu", "admin-pass-12345", auth.totp_at(sec, int(time.time() // 30)), "127.0.0.1")
web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
web.cookies.set(auth.COOKIE, sess["token"])
csrf = auth.session(sess["token"])["csrf"]
vsec = auth.add_user("viewer1", "viewer-pass-12345", "viewer")
vsess = auth.login("viewer1", "viewer-pass-12345", auth.totp_at(vsec, int(time.time() // 30)), "127.0.0.1")
vweb = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
vweb.cookies.set(auth.COOKIE, vsess["token"])

full = support.new_token("anbu", "mac")
read = support.new_token("anbu", "claude-cloud", scope="read")
H = lambda t: {"Authorization": f"Bearer {t}"}   # noqa: E731
api = httpx.Client(base_url=BASE, timeout=10)

# ── TC-CLAUDE-0005 read-only token
r_mach = api.get("/api/v1/support/machines", headers=H(read))
r_dig = api.get("/api/v1/support/digest", headers=H(read))
r_health = api.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers=H(read), json={"kind": "health"})
r_set = api.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers=H(read),
                 json={"kind": "set", "args": {"path": "global.trade_on", "value": "off"}})
r_rst = api.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers=H(read), json={"kind": "restart", "args": {}})
r_rep = api.post("/api/v1/support/report", headers=H(read), json={"day": "2026-12-15", "summary": "x", "machines": []})
f_set = api.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers=H(full),
                 json={"kind": "set", "args": {"path": "global.trade_on", "value": "off"}})
kinds = [q["kind"] for q in support.listing("SCLP-RAVI-AAAA-BBBB", None, limit=20)]
ok = (r_mach.status_code == 200 and r_dig.status_code == 200 and r_health.status_code == 200
      and r_set.status_code == 403 and r_rst.status_code == 403 and r_rep.status_code == 403
      and "read-only" in r_set.json().get("error", "") and f_set.status_code == 200
      and sorted(kinds) == ["health", "set"])
check("TC-CLAUDE-0005", ok, "a read-only support token lists machines, reads the digest and asks for health, but set, restart "
      "and report are refused (403 'read-only') and nothing is queued; a full token can still set",
      f"{r_mach.status_code} {r_dig.status_code} {r_health.status_code} {r_set.status_code} {r_rst.status_code} "
      f"{r_rep.status_code} {f_set.status_code} {kinds}")

# ── TC-CLAUDE-0006 tokens made before this change keep working as full tokens
tmp2 = Path(tempfile.mkdtemp(prefix="dbglink_old_", dir=TMP))
with sqlite3.connect(tmp2 / "old.db") as c2:
    c2.execute("CREATE TABLE support_tokens (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, label TEXT,"
               " created REAL NOT NULL, last_used REAL, revoked_at REAL)")
    c2.execute("INSERT INTO support_tokens VALUES ('h1', 'anbu', 'old', 1, NULL, NULL)")
_db = store.DB_PATH
store.DB_PATH = tmp2 / "old.db"
try:
    support.init()
    support.init()
    with store.conn() as c3:
        scope_old = c3.execute("SELECT scope FROM support_tokens WHERE token_hash='h1'").fetchone()[0]
finally:
    store.DB_PATH = _db
ok = scope_old == "full" and support.check_token(full)["scope"] == "full" and support.check_token(read)["scope"] == "read"
check("TC-CLAUDE-0006", ok, "an existing token database gains the scope column on start (twice is harmless); "
      "tokens made before are full tokens", f"{scope_old}")

# ── TC-CLAUDE-0007 the alert API and `scalp-support alert`
a_none = api.get(f"/api/v1/support/alert/{AID}")
a_read = api.get(f"/api/v1/support/alert/{AID}", headers=H(read))
a_404 = api.get("/api/v1/support/alert/999999", headers=H(read))
j = a_read.json()
env = dict(os.environ, HOME=str(TMP / "home"), SCALP_SUPPORT_URL=BASE, SCALP_SUPPORT_TOKEN=read)
cli = subprocess.run([sys.executable, str(HERE.parent / "scalp-support"), "alert", str(AID)], env=env,
                     capture_output=True, text=True, timeout=60)
cj = json.loads(cli.stdout) if cli.returncode == 0 and cli.stdout.strip().startswith("{") else {}
ok = (a_none.status_code == 401 and a_read.status_code == 200 and a_404.status_code == 404
      and j["machine"]["key"] == "SCLP-RAVI-AAAA-BBBB" and j["machine"]["label"] == "Ravi VPS"
      and (j.get("likely") or {}).get("id") == "kite_ip_not_allowed" and j["log_window"]["day"] == j["time_ist"][:10]
      and [n["id"] for n in j["nearby"]] == [FIRST] and cj.get("id") == AID)
check("TC-CLAUDE-0007", ok, "GET /api/v1/support/alert/{id} (a token, read-only is enough) gives the machine key and label, "
      "the likely cause, a ±10-minute log window and nearby events; unknown id 404, no token 401; "
      "`scalp-support alert <id>` prints it", f"{a_none.status_code} {a_read.status_code} {a_404.status_code} "
      f"{str(j)[:200]} cli={cli.returncode} {cli.stderr[:200]}")

# ── TC-CLAUDE-0008 the Alerts page
pa = web.get("/alerts?days=1").text
pv = vweb.get("/alerts?days=1").text
hrefs = re.findall(r'href="(https://claude\.ai/code/new\?[^"]+)"', pa)
ok = (len(hrefs) == 2 and "Likely cause" in pa and "🛠 Debug with Claude" in pa
      and "Debug with Claude" not in pv and "Likely cause" in pv
      and all("SCLP-RAVI" not in h for h in hrefs))
check("TC-CLAUDE-0008", ok, "the portal's Alerts page shows each alert's likely cause and fix; admins get a "
      "'Debug with Claude' link per alert (no licence key in it), viewers do not", f"{len(hrefs)} viewer_has={'Debug with Claude' in pv}")

# ── TC-CLAUDE-0009 the token form makes a read-only token
made = web.post("/machine/SCLP-RAVI-AAAA-BBBB/support/token",
                data={"csrf": csrf, "action": "new", "label": "claude-cloud-2", "scope": "read"})
tok = re.search(r"(sst_[A-Za-z0-9_-]{20,})", made.text)
page = web.get("/machine/SCLP-RAVI-AAAA-BBBB/support?tab=actions").text
row = re.search(r"<td>claude-cloud-2</td><td>([^<]+)</td>", page)
r_set2 = api.post("/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask", headers=H(tok.group(1) if tok else "x"),
                  json={"kind": "restart", "args": {}})
ok = (tok is not None and row is not None and row.group(1) == "read only" and r_set2.status_code == 403
      and 'name="scope"' in page)
check("TC-CLAUDE-0009", ok, "Support → Actions: New token with Can = read only makes a read-only token; the list shows "
      "'read only'; the portal refuses a restart with it", f"{bool(tok)} {row.group(1) if row else None} {r_set2.status_code}")

uv.should_exit = True
n_ok = sum(RESULTS)
print(f"\n{n_ok} passed, {len(RESULTS) - n_ok} failed")
sys.exit(0 if all(RESULTS) else 1)
