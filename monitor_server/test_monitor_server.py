# monitor_server/test_monitor_server.py — ── FLEET_MONITOR_20261127 ── (TD-110) TC-MONSRV-0001…0027
#                                        ── FLEET_MONITOR_FIX_20261127 ── (DEF-108, DEF-109) TC-MONSRV-0028…0030
#                                        ── PORTAL_USERS_ADMIN_20261127 ── (TD-113) TC-MONSRV-0031…0040
#                                        ── MONITOR_DEPLOY_FILES_20261127 ── (DEF-110) TC-MONSRV-0041
#                                        ── PORTAL_COPY_FIX_20261127 ── TC-MONSRV-0042
#                                        ── FLEET_RELAY_PER_MACHINE_20261127 ── (TD-116, TD-117) TC-MONSRV-0006/0007 rewritten, 0043…0046
#                                        ── FLEET_OPEN_CADENCE_20261127 ── (TD-119) TC-MONSRV-0047…0048
#                                        ── FLEET_WATCH_20261127 ── (TD-112) TC-MONSRV-0049…0056
#                                        ── FLEET_SWITCH_LABEL_20261127 ── TC-MONSRV-0044 reworded, 0057
#                                        ── KITE_STATUS_PORTAL_20261127 ── (TD-112) TC-MONSRV-0058
#                                        ── LICENSE_HTTPS_20261127 ── (TD-111) TC-MONSRV-0059
#                                        ── ALERT_STRATEGY_INFER_20261127 ── TC-MONSRV-0060…0064
#                                        ── FLEET_MEMBERSHIP_20261127 ── TC-MONSRV-0065…0070
#                                        ── FLEET_FROM_LICENSE_ADMIN_20261127 ── TC-MONSRV-0071…0073
#                                        ── FLEET_MTM_AND_SUMMARY_20261127 ── 0019/0047/0053 reworded (MTM; booked-first summary), 0074
#                                        ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) TC-MONSRV-0133…0134
#                                        ── FLEET_DAY_MACHINES_20261215 ── (TD-240) TC-MONSRV-0135
#                                        ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) TC-MONSRV-0136
#                                        ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242, DEF-181) TC-MONSRV-0137…0138, 0134/0136 reworded
#                                        ── FLEET_LEDGER_20261215 ── (TD-244) TC-MONSRV-0139…0140
#
# The Fleet Monitor service end to end: the real FastAPI app under uvicorn on
# a free local port (no Starlette TestClient), a throw-away monitor.db and a
# fake licenses.db. Telegram is never called: the relay queue is read.
#   python3 monitor_server/test_monitor_server.py
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="monsrv_"))
(TMP / "secrets").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1",
                  MONSRV_LATEST_URLS="",   # ── FLEET_OUTDATED_WIDE_20261130 ── no network: 0093 serves its own
                  MONSRV_NEW_MACHINES="auto")   # the older checks expect new machines straight in; 0065+ set "approval"
sys.path.insert(0, str(HERE))
FAILS, OK = [], [0]


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:300]}]")


with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [
        ("KEY-RAVI", "Ravi <b>", "STANDARD", "HW-RAVI", 0),
        ("KEY-ANBU", "Anbu main", "ADMIN", "HW-ANBU", 0),
        ("KEY-OLD", "Old Mac", "STANDARD", "MAC-OLD", 1)])
(TMP / "tg.json").write_text('{"bot_token": "123:abc", "chat_id": "999"}')

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import accounts   # noqa: E402
import auth       # noqa: E402
import pages      # noqa: E402
import relay      # noqa: E402
import server     # noqa: E402
import store      # noqa: E402

relay._ensure_worker = lambda: None          # nothing is sent; the queue is read below


def drain():
    out = []
    while not relay._q.empty():
        out.append(relay._q.get_nowait())
    return out


s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
cfg = uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning")
uv = uvicorn.Server(cfg)
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{PORT}"
api = httpx.Client(base_url=BASE, timeout=10)


def ingest(key, mid, events=(), snapshot=None, legacy=None, epoch="E1"):
    b = {"key": key, "machine_id": mid, "app_version": "12.0.22", "epoch": epoch, "events": list(events)}
    if legacy:
        b["legacy_machine_id"] = legacy
    if snapshot is not None:
        b["snapshot"] = snapshot
    return api.post("/api/v1/ingest", json=b)


now = time.time()
ev = lambda seq, kind, **d: {"seq": seq, "ts": now, "kind": kind, "data": d}   # noqa: E731

# ── ingest ───────────────────────────────────────────────────────────
r1 = ingest("KEY-NOPE", "X")
r2 = ingest("KEY-RAVI", "HW-WRONG")
r3 = ingest("key-old", "HW-NEW", legacy="MAC-OLD")
check("TC-MONSRV-0001 unknown key or wrong machine → 401; the legacy (MAC) id and a revoked licence still report",
      r1.status_code == 401 and r2.status_code == 401 and r3.status_code == 200, (r1.text, r2.text, r3.text))

r = ingest("KEY-RAVI", "HW-RAVI", [ev(1, "TRADE_ENTRY", codename="Icarus", symbol="NIFTY", qty=75, entry_price=100),
                                   ev(2, "CRITICAL", codename="Icarus", message="exit not confirmed <script>x</script>",
                                      severity="error"),
                                   ev(3, "WHATEVER", x=1)])
j = r.json()
with store.conn() as c:
    n1 = c.execute("SELECT COUNT(*) FROM events WHERE device_key='KEY-RAVI'").fetchone()[0]
r = ingest("KEY-RAVI", "HW-RAVI", [ev(1, "TRADE_ENTRY", symbol="NIFTY"), ev(2, "CRITICAL", message="again")])
with store.conn() as c:
    n2 = c.execute("SELECT COUNT(*) FROM events WHERE device_key='KEY-RAVI'").fetchone()[0]
check("TC-MONSRV-0002 events stored once: acked = highest seq; a resend is de-duplicated; unknown kinds acked, not stored",
      j == {"ok": True, "acked": 3, "enabled": True} and n1 == 2 and n2 == 2 and r.json()["acked"] == 2, (j, n1, n2))
r = ingest("KEY-RAVI", "HW-RAVI", [ev(1, "TRADE_ENTRY", symbol="NEW EPOCH")], epoch="E2")
with store.conn() as c:
    n3 = c.execute("SELECT COUNT(*) FROM events WHERE device_key='KEY-RAVI'").fetchone()[0]
check("TC-MONSRV-0003 a new outbox epoch with seq 1 again is a new event, not a duplicate", n3 == 3, n3)

today = store.ist_day(now)
snap = {"day": today, "market_open": True,
        "totals": {"net": 1500, "gross": 1500, "realised": 1000, "unrealised": 500, "open_legs": 1, "closed_trades": 2},
        "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "open_legs": 1, "closed_trades": 2, "net": 1500}],
        "legs": [{"id": "LIVE:1", "strategy_id": "IC_V2", "symbol": "NIFTY26D0224000CE", "short": True, "qty": 75,
                  "entry": 20, "exit": 10, "entry_ts": now - 600, "exit_ts": now - 60, "open": False, "net": 700,
                  "reason": "TP"},
                 {"id": "LIVE:2", "strategy_id": "IC_V2", "symbol": "=HYPERLINK(1)", "short": False, "qty": 75,
                  "entry": 5, "entry_ts": now - 300, "open": True}]}
ingest("KEY-RAVI", "HW-RAVI", snapshot=snap)
snap["legs"][1].update(open=False, exit=6, exit_ts=now, net=70)
ingest("KEY-RAVI", "HW-RAVI", snapshot=snap)
legs = store.legs(today, today, "KEY-RAVI", None)
check("TC-MONSRV-0004 snapshot legs are kept by leg id and updated in place (open → closed); day summary kept",
      len(legs) == 2 and {lg["leg_id"]: lg["is_open"] for lg in legs} == {"LIVE:1": 0, "LIVE:2": 0}
      and store.day_summaries(today)[0]["totals"]["net"] == 1500, legs)

# ── relay ────────────────────────────────────────────────────────────
drain()
relay._reset_for_tests()
ingest("KEY-RAVI", "HW-RAVI", [ev(10, "CRITICAL", message="m10"), ev(11, "TRADE_EXIT", symbol="X")])
q = drain()
check("TC-MONSRV-0005 a new critical from a friend's install goes to the default chat; trade events are not relayed",
      len(q) == 1 and q[0][1] == "999" and "m10" in q[0][2] and "Ravi &lt;b&gt;" in q[0][2], q)
ingest("KEY-ANBU", "HW-ANBU", [ev(1, "CRITICAL", message="anbu mac")])
q = drain()
check("TC-MONSRV-0006 an install on an ADMIN licence is relayed by default (a friend can hold one: TD-117)",
      len(q) == 1 and "anbu mac" in q[0][2], q)
(TMP / "secrets" / "monitor.json").write_text(
    '{"telegram_targets": [{"chat_id": "111", "admin_devices": false}, {"chat_id": "-100222", "admin_devices": true}]}')
ingest("KEY-ANBU", "HW-ANBU", [ev(2, "ORDER_REJECTED", message="RMS")])
q = drain()
check("TC-MONSRV-0007 monitor.json targets: every listed chat gets the alert; an old admin_devices key is ignored",
      sorted(x[1] for x in q) == ["-100222", "111"], q)
relay._reset_for_tests()
ingest("KEY-RAVI", "HW-RAVI", [ev(100 + i, "CRITICAL", message=f"c{i}") for i in range(10)])
q = [x for x in drain() if x[1] == "111"]
check("TC-MONSRV-0008 a burst is capped at 6 messages a minute per install; the rest fold into one '+N more' line",
      len(q) == 6 and all("CRITICAL" in x[2] for x in q), [x[2][:30] for x in q])
relay._sent.clear()
ingest("KEY-RAVI", "HW-RAVI", [ev(200, "SYSTEM_ALERT", message="later", title="RELAY")])
q = [x for x in drain() if x[1] == "111"]
check("TC-MONSRV-0009 the folded count is sent with the next message: '+4 more alert(s)'",
      len(q) == 2 and "➕ 4 more" in q[1][2], [x[2][:40] for x in q])
relay._reset_for_tests()
ingest("KEY-RAVI", "HW-RAVI", [{"seq": 300 + i, "ts": now - 7200, "kind": "CRITICAL", "data": {"message": "old"}}
                               for i in range(5)])
q = [x for x in drain() if x[1] == "111"]
check("TC-MONSRV-0010 a backlog (older than 30 min on arrival) becomes ONE 'reconnected with N older alerts' line",
      len(q) == 1 and "reconnected with 5 older alert(s)" in q[0][2], q)
(TMP / "secrets" / "monitor.json").unlink()
(TMP / "tg.json").unlink()
ingest("KEY-RAVI", "HW-RAVI", [ev(400, "CRITICAL", message="nobody")])
check("TC-MONSRV-0011 no bot token / no target: relay is off, ingest still works", drain() == [])

# ── auth ─────────────────────────────────────────────────────────────
check("TC-MONSRV-0012 TOTP matches RFC 6238 (SHA-1 test vector, T=59 → 287082)",
      auth.totp_at("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1) == "287082")
h = auth.hash_password("correct horse battery")
check("TC-MONSRV-0013 passwords: scrypt hash, right one accepted, wrong one refused, hash never the password",
      h.startswith("scrypt$") and auth.check_password("correct horse battery", h)
      and not auth.check_password("wrong", h) and "horse" not in h)
sec_v = auth.add_user("ravi", "viewer-pass-123")
sec_a = auth.add_user("anbu", "admin-pass-1234", "admin")


def code(sec, dt=0):
    return auth.totp_at(sec, int((time.time() + dt) // 30))


web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
guarded = ["/", "/alerts", "/trades", "/trades.csv", "/timeline", "/day"]
check("TC-MONSRV-0014 every portal page needs a login (303 → /login)",
      all(web.get(p).status_code == 303 and web.get(p).headers["location"] == "/login" for p in guarded))
bad1 = web.post("/login", data={"username": "ravi", "password": "nope-nope-nope", "code": code(sec_v)})
bad2 = web.post("/login", data={"username": "ravi", "password": "viewer-pass-123", "code": "000000"})
check("TC-MONSRV-0015 a wrong password or a wrong code is refused (401) with the same message",
      bad1.status_code == 401 and bad2.status_code == 401 and "Sign-in failed" in bad1.text and bad1.text == bad2.text)
os.environ.pop("MONSRV_INSECURE_COOKIE")
c1 = code(sec_v, -30)
ok = web.post("/login", data={"username": "ravi", "password": "viewer-pass-123", "code": c1})
setc = ok.headers.get("set-cookie", "").lower()
os.environ["MONSRV_INSECURE_COOKIE"] = "1"
check("TC-MONSRV-0016 a good login sets an HttpOnly, Secure, SameSite=Strict session cookie",
      ok.status_code == 303 and "httponly" in setc and "secure" in setc and "samesite=strict" in setc, setc)
web.cookies.clear()
rep = web.post("/login", data={"username": "ravi", "password": "viewer-pass-123", "code": c1})
check("TC-MONSRV-0017 an authenticator code works once (a replay is refused)", rep.status_code == 401)
for _ in range(5):
    web.post("/login", data={"username": "anbu", "password": "wrong-wrong-wrong", "code": "123456"})
locked = web.post("/login", data={"username": "anbu", "password": "admin-pass-1234", "code": code(sec_a)})
with store.conn() as c:
    c.execute("UPDATE users SET locked_until=0, failed=0 WHERE username='anbu'")
check("TC-MONSRV-0018 five failed logins lock the account for 15 min, even with the right password",
      locked.status_code == 401)

viewer = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
viewer.post("/login", data={"username": "ravi", "password": "viewer-pass-123", "code": code(sec_v)})
admin = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
admin.post("/login", data={"username": "anbu", "password": "admin-pass-1234", "code": code(sec_a, 30)})
fleet = viewer.get("/")
check("TC-MONSRV-0019 Fleet page: the friend's install with its LIVE MTM; device text is escaped",
      fleet.status_code == 200 and "Ravi &lt;b&gt;" in fleet.text and "+₹1,500" in fleet.text
      and "Ravi <b>" not in fleet.text, fleet.text[:400])
al = viewer.get("/alerts?days=1")
check("TC-MONSRV-0020 Alerts page lists criticals with the message escaped (no live <script>)",
      al.status_code == 200 and "&lt;script&gt;" in al.text and "<script>x" not in al.text
      and al.text.count("<script") == 1 and re.search(r'<script src="/static/app\.js\?v=[0-9a-f]{10}" defer></script>', al.text))
with store.conn() as c:
    eid = c.execute("SELECT id FROM events WHERE kind='CRITICAL' AND device_key='KEY-RAVI' ORDER BY id LIMIT 1").fetchone()[0]
csrf = auth.session(viewer.cookies.get(auth.COOKIE))["csrf"]
no = viewer.post(f"/alerts/{eid}/ack", data={"note": "x"})
yes = viewer.post(f"/alerts/{eid}/ack", data={"note": "called Ravi", "csrf": csrf},
                  headers={"referer": f"{BASE}/alerts?days=7&unacked=1"})
with store.conn() as c:
    ack = c.execute("SELECT username, note FROM acks WHERE event_id=?", (eid,)).fetchone()
check("TC-MONSRV-0021 acknowledge needs the form's CSRF token; it records who and the note, and keeps the filters",
      no.status_code == 403 and yes.status_code == 303 and yes.headers["location"] == "/alerts?days=7&unacked=1"
      and tuple(ack) == ("ravi", "called Ravi"), (no.status_code, yes.headers, ack))
# ── FLEET_ADMIN_IN_LICENSE_20261130 ── (TD-136) Pause is a License Admin action (internal API); the portal has no /devices route
a_csrf = auth.session(admin.cookies.get(auth.COOKIE))["csrf"]
IH0 = {"X-Internal-Token": (TMP / "secrets" / "internal_token.txt").read_text().strip()}
pv = admin.post("/devices/KEY-RAVI/enabled", data={"csrf": a_csrf, "enabled": "0"})
pn = api.post("/internal/fleet/KEY-RAVI", json={"enabled": 0})
pa = api.post("/internal/fleet/KEY-RAVI", headers=IH0, json={"enabled": 0})
after = ingest("KEY-RAVI", "HW-RAVI").json()
api.post("/internal/fleet/KEY-RAVI", headers=IH0, json={"enabled": 1})
check("TC-MONSRV-0022 Pause is done from License Admin (internal API, token required) — the portal has no such route "
      "even for an admin; the install is told enabled=false on its next ingest",
      pv.status_code in (404, 405) and pn.status_code == 403 and pa.status_code == 200 and pa.json()["fleet"]["enabled"] == 0
      and after["enabled"] is False, (pv.status_code, pn.status_code, pa.text, after))
csv_txt = viewer.get(f"/trades.csv?from={today}&to={today}").text
tr = viewer.get(f"/trades?from={today}&to={today}")
check("TC-MONSRV-0023 Trades page + CSV show the legs; a cell starting with '=' is neutralised in the CSV",
      tr.status_code == 200 and "NIFTY26D0224000CE" in tr.text and "'=HYPERLINK(1)" in csv_txt, csv_txt[:300])
hdr = viewer.get("/").headers
check("TC-MONSRV-0024 security headers: strict CSP (only the portal's own script, no inline), nosniff, no-store, DENY "
      "frames; no /docs",
      "default-src 'none'" in hdr.get("content-security-policy", "") and "script-src 'self'" in hdr.get("content-security-policy", "")
      and "unsafe-inline" not in hdr.get("content-security-policy", "") and hdr.get("x-content-type-options") == "nosniff"
      and hdr.get("cache-control") == "no-store" and hdr.get("x-frame-options") == "DENY"
      and api.get("/docs").status_code == 404)
for _ in range(server.INGEST_PER_MIN + 1):
    last = ingest("KEY-OLD", "MAC-OLD")
check("TC-MONSRV-0025 ingest is rate-limited per licence (429 past 60 a minute)", last.status_code == 429)
lo = viewer.post("/logout", data={"csrf": csrf})
check("TC-MONSRV-0026 log out ends the session", lo.status_code == 303 and viewer.get("/").status_code == 303)
day = admin.get("/day")
tl = admin.get(f"/timeline?day={today}")
check("TC-MONSRV-0027 Day summary and Timeline pages render for a signed-in user",
      day.status_code == 200 and "Ravi &lt;b&gt;" in day.text and tl.status_code == 200 and "TRADE ENTRY" in tl.text)


# ── portal accounts from the License Admin page (PORTAL_USERS_ADMIN_20261127) ──
TOK = (TMP / "secrets" / "internal_token.txt").read_text().strip()
IH = {"X-Internal-Token": TOK}
r0 = api.get("/internal/users")
r1 = api.get("/internal/users", headers={"X-Internal-Token": "wrong" * 8})
r2 = api.get("/internal/users", headers=IH)
check("TC-MONSRV-0031 internal user API: no token or a wrong token → 403; the token file (0600) opens it",
      r0.status_code == 403 and r1.status_code == 403 and r2.status_code == 200 and r2.json()["ok"]
      and oct((TMP / "secrets" / "internal_token.txt").stat().st_mode & 0o777) == "0o600", (r0.text, r2.text))
cf = (HERE / "Caddyfile").read_text()
check("TC-MONSRV-0032 Caddy answers /internal/* with 404 before it proxies anything (never reachable from outside)",
      "respond /internal/* 404" in cf and cf.index("respond /internal/* 404") < cf.index("reverse_proxy"))
bad = api.post("/internal/users/invite", headers=IH, json={"username": "Bad Name!", "role": "viewer"})
dup = api.post("/internal/users/invite", headers=IH, json={"username": "ravi", "role": "viewer"})
inv = api.post("/internal/users/invite", headers=IH, json={"username": "Kumar", "role": "viewer"}).json()
tok1 = inv["url"].rsplit("/", 1)[1]
lst = api.get("/internal/users", headers=IH).json()
check("TC-MONSRV-0033 invite: a bad name or an existing account is refused with a reason; a good one returns a "
      "48 h HTTPS setup link and shows as pending",
      bad.status_code == 400 and "Username" in bad.json()["error"] and dup.status_code == 400
      and "already has an account" in dup.json()["error"] and inv["url"].startswith("https://139-59-8-202.sslip.io/setup/")
      and inv["username"] == "kumar" and 47.9 * 3600 < inv["expires"] - time.time() <= 48 * 3600
      and [i["username"] for i in lst["invites"]] == ["kumar"], (bad.text, dup.text, inv, lst))
anon = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
pg = anon.get(f"/setup/{tok1}")
secret_k = accounts.pending(tok1)["totp_secret"]
try:
    import qrcode  # noqa: F401
    has_qr = True
except Exception:
    has_qr = False
check("TC-MONSRV-0034 the setup page opens without a login: the name, the setup key, a tap-to-add link, a QR code "
      "(when qrcode is installed), still no scripts allowed",
      pg.status_code == 200 and "kumar" in pg.text and secret_k in pg.text and 'href="otpauth://totp/' in pg.text
      and (("<svg" in pg.text) == has_qr) and "default-src 'none'" in pg.headers.get("content-security-policy", ""),
      pg.text[:300])
e1 = anon.post(f"/setup/{tok1}", data={"password": "longpassword1", "password2": "longpassword2", "code": "000000"})
e2 = anon.post(f"/setup/{tok1}", data={"password": "short", "password2": "short", "code": "000000"})
e3 = anon.post(f"/setup/{tok1}", data={"password": "longpassword1", "password2": "longpassword1", "code": "000000"})
check("TC-MONSRV-0035 setup mistakes (passwords differ, too short, wrong code) say what is wrong and keep the link",
      e1.status_code == 400 and "different" in e1.text and e2.status_code == 400 and "10 characters" in e2.text
      and e3.status_code == 400 and "authenticator code" in e3.text and accounts.pending(tok1) is not None)
ok = anon.post(f"/setup/{tok1}", data={"password": "kumar-pass-123", "password2": "kumar-pass-123",
                                        "code": auth.totp_at(secret_k, int(time.time() // 30))})
home = anon.get("/")
again = anon.get(f"/setup/{tok1}")
u = auth.get_user("kumar")
check("TC-MONSRV-0036 a good setup creates the account (role from the invite), signs them in, and the link is spent",
      ok.status_code == 303 and home.status_code == 200 and again.status_code == 410
      and u and u["role"] == "viewer" and auth.check_password("kumar-pass-123", u["pw_hash"]), (ok.status_code, home.status_code))
rs = api.post("/internal/users/kumar/reset", headers=IH).json()
tok2 = rs["url"].rsplit("/", 1)[1]
still = auth.check_password("kumar-pass-123", auth.get_user("kumar")["pw_hash"])
sec2 = accounts.pending(tok2)["totp_secret"]
time.sleep(0.01)
done2 = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False).post(
    f"/setup/{tok2}", data={"password": "kumar-new-pass", "password2": "kumar-new-pass",
                            "code": auth.totp_at(sec2, int(time.time() // 30))})
u2 = auth.get_user("kumar")
check("TC-MONSRV-0037 reset: the old login works until the link is used; then the new password + authenticator "
      "replace it and every old session ends",
      rs["mode"] == "reset" and still and done2.status_code == 303 and u2["totp_secret"] == sec2 != secret_k
      and auth.check_password("kumar-new-pass", u2["pw_hash"]) and anon.get("/").status_code == 303, (rs, done2.status_code))
a1 = api.post("/internal/users/invite", headers=IH, json={"username": "late", "role": "admin"}).json()
a2 = api.post("/internal/users/invite", headers=IH, json={"username": "late", "role": "admin"}).json()
old_gone = anon.get(f"/setup/{a1['url'].rsplit('/', 1)[1]}").status_code
with store.conn() as c:
    c.execute("UPDATE invites SET expires=? WHERE username='late'", (time.time() - 1,))
exp_gone = anon.get(f"/setup/{a2['url'].rsplit('/', 1)[1]}").status_code
check("TC-MONSRV-0038 a new link replaces the unused one; an expired link is refused (410)",
      old_gone == 410 and exp_gone == 410, (old_gone, exp_gone))
b = api.post("/internal/users/invite", headers=IH, json={"username": "burn", "role": "viewer"}).json()
tb = b["url"].rsplit("/", 1)[1]
for _ in range(accounts.MAX_TRIES):
    accounts.complete(tb, "longpassword1", "longpassword1", "000000", "10.9.9.9")
check("TC-MONSRV-0039 ten wrong tries burn the link", accounts.pending(tb) is None)
kc = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
kc.post("/login", data={"username": "kumar", "password": "kumar-new-pass", "code": auth.totp_at(sec2, int(time.time() // 30) + 1)})
d1 = api.post("/internal/users/kumar/disable", headers=IH)
after_dis = kc.get("/").status_code
with store.conn() as c:
    c.execute("UPDATE users SET locked_until=? WHERE username='kumar'", (time.time() + 600,))
locked = [x for x in api.get("/internal/users", headers=IH).json()["users"] if x["username"] == "kumar"][0]["status"]
d2 = api.post("/internal/users/kumar/enable", headers=IH)
d3 = api.post("/internal/users/kumar/unlock", headers=IH)
st = [x for x in api.get("/internal/users", headers=IH).json()["users"] if x["username"] == "kumar"][0]
d4 = api.post("/internal/users/kumar/remove", headers=IH)
d5 = api.post("/internal/users/kumar/remove", headers=IH)
d6 = api.post("/internal/users/kumar/explode", headers=IH)
d7 = api.post("/internal/users/burn/cancel_invite", headers=IH)
check("TC-MONSRV-0040 disable signs them out; enable / unlock restore; remove deletes; repeat → 404; unknown action → 400",
      d1.status_code == 200 and after_dis == 303 and locked == "disabled" and d2.status_code == 200
      and d3.status_code == 200 and st["status"] == "active" and st["last_login"]
      and d4.status_code == 200 and auth.get_user("kumar") is None and d5.status_code == 404
      and d6.status_code == 400 and d7.status_code == 404,
      (d1.text, after_dis, locked, st, d4.text, d5.status_code, d6.status_code, d7.text))

# ── deploy scripts (FLEET_MONITOR_FIX_20261127) ──────────────────────
import shutil      # noqa: E402
import subprocess  # noqa: E402


def cron_block(path):
    """The deploy script's crontab block, from its `crontab -l` line to its check line."""
    lines = Path(path).read_text().splitlines()
    i = next(k for k, ln in enumerate(lines) if "crontab -l 2>/dev/null" in ln)
    j = next(k for k in range(i, len(lines)) if lines[k].startswith("crontab -l | grep -q"))
    return "\n".join(lines[i:j + 1])


def run_cron(block, existing):
    d = Path(tempfile.mkdtemp(prefix="cron_"))
    (d / "bin").mkdir()
    fake = d / "bin" / "crontab"
    fake.write_text('#!/bin/bash\nF="$CT_FILE"\nif [ "$1" = "-l" ]; then [ -f "$F" ] || { echo "no crontab for root" >&2; exit 1; }; '
                    'cat "$F"; exit 0; fi\nif [ "$1" = "-" ]; then D=$(cat); printf "%s\\n" "$D" > "$F"; exit 0; fi\nexit 2\n')
    fake.chmod(0o755)
    ct = d / "ct"
    if existing is not None:
        ct.write_text(existing)
    env = dict(os.environ, PATH=f"{d / 'bin'}:{os.environ['PATH']}", CT_FILE=str(ct))
    r = subprocess.run(["bash", "-c", "set -e\nDIR=/opt/x\n" + block + "\necho DONE"], env=env,
                       capture_output=True, text=True)
    out = ct.read_text() if ct.exists() else ""
    shutil.rmtree(d, ignore_errors=True)
    return r.returncode, r.stdout, out


ROOT = HERE.parent
for tc, path, marker in (("TC-MONSRV-0028", ROOT / "monitor_server" / "deploy-monitor.command", "scalp-monitor-backup"),
                         ("TC-MONSRV-0029", ROOT / "license_server" / "deploy-license-server.command", "scalp-license-backup")):
    blk = cron_block(path)
    rc0, so0, empty = run_cron(blk, None)
    rc1, so1, kept = run_cron(blk, "5 5 * * * other-job\n")
    rc2, so2, again = run_cron(blk, kept)
    check(f"{tc} {path.name}: backup cron installs on an EMPTY crontab under set -e, keeps other jobs, "
          f"and a re-run does not duplicate it (DEF-109)",
          rc0 == 0 and "DONE" in so0 and empty.count(marker) == 1
          and rc1 == 0 and "other-job" in kept and kept.count(marker) == 1
          and rc2 == 0 and again.count(marker) == 1 and "other-job" in again,
          (rc0, empty, rc1, kept, rc2, again))
dep = (ROOT / "monitor_server" / "deploy-monitor.command").read_text()
iv = dep.index("caddy validate --config")
ic = dep.find("chown -R caddy:caddy /var/log/caddy", iv)
ir = dep.find("systemctl reload caddy", iv)
check("TC-MONSRV-0030 deploy-monitor: the Caddy log folder is given back to caddy AFTER `caddy validate` "
      "(which runs as root and creates the log file) and before Caddy reloads (DEF-108)",
      iv < ic < ir, (iv, ic, ir))

fl = subprocess.run(["bash", "-c", next(ln for ln in dep.splitlines() if ln.startswith("FILES=")) + '\necho "$FILES"'],
                    cwd=HERE, capture_output=True, text=True).stdout.split()
mods = sorted(p.name for p in HERE.glob("*.py") if not p.name.startswith("test_"))
imported = sorted(m + ".py" for m in re.findall(r"^import (\w+)", (HERE / "server.py").read_text(), re.M)
                  if (HERE / (m + ".py")).exists())
check("TC-MONSRV-0041 deploy-monitor copies every server module (built from *.py: accounts.py, users.py …), "
      "every module server.py imports, and no test file (DEF-110)",
      set(mods) <= set(fl) and set(imported) <= set(fl) and "accounts.py" in fl
      and not any(x.startswith("test_") for x in fl) and {"requirements.txt", "Caddyfile"} <= set(fl), (fl, mods))

inv9 = accounts.invite("iphone", "viewer")
p9 = httpx.get(f"{BASE}/setup/{inv9['url'].rsplit('/', 1)[1]}").text
check("TC-MONSRV-0042 the setup page tells iPhone users the link opens Passwords: tap + for a new entry, then "
      "come back for the code", "opens <b>Passwords</b>" in p9 and "<b>+</b>" in p9 and "6-digit code" in p9)

# ── per-machine Telegram switch + Online window (FLEET_RELAY_PER_MACHINE_20261127) ──
(TMP / "tg.json").write_text('{"bot_token": "123:abc", "chat_id": "999"}')
relay._reset_for_tests()
drain()
store.set_relay("KEY-RAVI", False)
ingest("KEY-RAVI", "HW-RAVI", [ev(900, "CRITICAL", message="muted")])
off_q = drain()
store.set_relay("KEY-RAVI", True)
ingest("KEY-RAVI", "HW-RAVI", [ev(901, "CRITICAL", message="loud")])
on_q = drain()
check("TC-MONSRV-0043 a machine switched off sends nothing to Telegram (still stored for the portal); back on, it does",
      off_q == [] and len(on_q) == 1 and "loud" in on_q[0][2]
      and any(a["summary"] == "muted" for a in store.alerts("KEY-RAVI", False, now - 60)), (off_q, on_q))
vw = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
ad = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
auth.add_user("relayview", "relay-view-pass-1")
auth.add_user("relayadmin", "relay-admin-pass-1", "admin")
for cl, nm, pw in ((vw, "relayview", "relay-view-pass-1"), (ad, "relayadmin", "relay-admin-pass-1")):
    cl.post("/login", data={"username": nm, "password": pw,
                            "code": auth.totp_at(auth.get_user(nm)["totp_secret"], int(time.time() // 30))})
vcs = auth.session(vw.cookies.get(auth.COOKIE))["csrf"]
acs = auth.session(ad.cookies.get(auth.COOKIE))["csrf"]
r_v = ad.post("/devices/KEY-ANBU/relay", data={"csrf": acs, "relay": "0"})       # ── FLEET_ADMIN_IN_LICENSE_20261130 ── no portal route
r_n = api.post("/internal/fleet/KEY-ANBU", json={"relay": 0})
r_a = api.post("/internal/fleet/KEY-ANBU", headers=IH, json={"relay": 0})
card = ad.get("/machine/KEY-ANBU").text      # ── FLEET_PORTAL_REDESIGN_20261127 ── the switches live on the machine page
vcard = vw.get("/machine/KEY-ANBU").text
check("TC-MONSRV-0044 the machine's channel switch is a License Admin action: no portal route (even for an admin), "
      "the internal API needs its token and turns it off; everyone sees 'not sent to Telegram' (machine page and Fleet "
      "row); no switch button on the portal",
      r_v.status_code in (404, 405) and r_n.status_code == 403 and r_a.status_code == 200
      and store.device("KEY-ANBU")["relay"] == 0 and "not sent to Telegram" in vcard and "not sent to Telegram" in vw.get("/").text
      and "Send to Telegram<" not in card and "Stop sending to" not in card and "Send to Telegram<" not in vcard
      and "Stop sending to" not in vcard, (r_v.status_code, r_n.status_code, r_a.status_code))
old_db = TMP / "old.db"
with sqlite3.connect(old_db) as c:
    c.execute("CREATE TABLE devices (key TEXT PRIMARY KEY, machine_id TEXT, label TEXT, tier TEXT, app_version TEXT,"
              " first_seen REAL, last_seen REAL, last_ip TEXT, epoch TEXT, enabled INTEGER NOT NULL DEFAULT 1,"
              " dropped INTEGER NOT NULL DEFAULT 0)")
    c.execute("INSERT INTO devices (key, label) VALUES ('K-OLD', 'Old')")
_keep = store.DB_PATH
store.DB_PATH = old_db
store.init_db()
with store.conn() as c:
    migrated = dict(c.execute("SELECT key, relay FROM devices").fetchone())
store.DB_PATH = _keep
check("TC-MONSRV-0045 an existing monitor.db gains the switch on start-up, every machine ON", migrated == {"key": "K-OLD", "relay": 1}, migrated)
from datetime import datetime as _dt  # noqa: E402
t_open = _dt(2026, 11, 27, 11, 0, tzinfo=store.IST).timestamp()      # a Friday, in market hours
t_pre = _dt(2026, 11, 27, 8, 30, tzinfo=store.IST).timestamp()       # before the open
dv = {"enabled": 1}
st = [pages.status(dict(dv, last_seen=t_pre - 240), {"market_open": 0}, t_pre)[1],
      pages.status(dict(dv, last_seen=t_pre - 500), {"market_open": 0}, t_pre)[1],
      pages.status(dict(dv, last_seen=t_open - 240), {"market_open": 1}, t_open)[1],
      pages.status(dict(dv, last_seen=t_open - 1200), {"market_open": 1}, t_open)[0]]
check("TC-MONSRV-0046 Online follows the machine's check-in cadence: market closed 4 min → Online (8 min → Late); "
      "market open 4 min → Late; 20 min in market hours → Offline (red) (TD-116)",
      st == ["Online", "Late", "Late", "bad"], st)

(TMP / "secrets" / "monitor.json").write_text('{"telegram_targets": [{"chat_id": "-100", "name": "Market Makers channel"}]}')
named = ad.get("/machine/KEY-ANBU").text + ad.get("/machine/KEY-RAVI").text
fl57 = api.get("/internal/fleet", headers=IH).json()
(TMP / "secrets" / "monitor.json").unlink()
check("TC-MONSRV-0057 the switch names where it sends: the portal says 'sent to / not sent to Market Makers channel'; "
      "License Admin gets the channel name and each machine's switch from the internal fleet list (── FLEET_ADMIN_IN_LICENSE_20261130 ──)",
      "not sent to Market Makers channel" in named and "sent to Market Makers channel" in named
      and "Telegram alerts" not in named and fl57["channel"] == "Market Makers channel"
      and fl57["fleet"]["KEY-ANBU"]["relay"] == 0 and fl57["fleet"]["KEY-RAVI"]["relay"] == 1, named[:200])

chips = [pages.kite_chip(None, now), pages.kite_chip({"logged_in": True, "trade_ready": True, "checked_at": now}, now),
         pages.kite_chip({"logged_in": True, "trade_ready": False, "checked_at": now}, now),
         pages.kite_chip({"logged_in": False, "trade_ready": False, "checked_at": now}, now)]
ingest("KEY-RAVI", "HW-RAVI", snapshot=dict(snap, broker={"logged_in": False, "trade_ready": False, "checked_at": now}))
kc_page = ad.get("/").text
check("TC-MONSRV-0058 Kite status on the card: ✓ / trading off / NOT logged in (red), with the check time; nothing "
      "when the machine sent no fresh answer (older app, outside 08:30–15:45)",
      chips[0] == "" and "b-ok" in chips[1] and "Kite ✓" in chips[1] and "Kite: trading off" in chips[2]
      and "b-bad" in chips[3] and "NOT logged in" in chips[3] and "checked" in chips[1]
      and "Kite: NOT logged in" in kc_page, chips)

# ── Charges on the card, carried legs dated (FLEET_OPEN_CADENCE_20261127) ──
snap2 = dict(snap, totals={"net": 5796, "gross": 6240, "realised": -12542, "unrealised": 18782, "charges": 444,
                           "open_legs": 8, "closed_trades": 5})
y_entry = now - 86400 - 3600
snap2["legs"] = [{"id": "LIVE:carry", "strategy_id": "VET_V1", "symbol": "NIFTY26D0126000PE", "short": True, "qty": 65,
                  "entry": 198.75, "exit": 276.8, "entry_ts": y_entry, "exit_ts": now - 60, "open": False, "net": -5153,
                  "reason": "FLIP"}]
ingest("KEY-RAVI", "HW-RAVI", snapshot=snap2)
cardp = ad.get("/machine/KEY-RAVI").text
fl47 = ad.get("/").text
check("TC-MONSRV-0047 the machine leads with MTM like the app (+₹6,240 = realised + open), then 'Booked after "
      "charges' (−₹12,986) and Charges; no 'Net today'; the Fleet row shows the same MTM",
      '<small>MTM today</small><div class="v"><span class="pos">+₹6,240</span>' in cardp and "−₹444" in cardp
      and '<small>Booked after charges</small><div class="v"><span class="neg">−₹12,986</span>' in cardp and "Net today" not in cardp
      and '<span class="wh-live">LIVE</span>Fleet MTM today' in fl47   # ── FLEET_WEB_HERO_20261218 ── the top's label (was a box)
      and '<div class="wh-big" data-testid="fleet-hero-figure"><span class="pos">+₹6,240</span>' in fl47,
      cardp[cardp.find("MTM today") - 50: cardp.find("MTM today") + 400])
trp = ad.get(f"/trades?from={today}&to={today}&device=KEY-RAVI").text
yday = pages.datetime.fromtimestamp(y_entry, store.IST).strftime("%d %b")
check("TC-MONSRV-0048 a leg carried from yesterday shows its entry DATE in Trades (row dated by its exit)",
      f"{yday} " in trp and "NIFTY26D0126000PE" in trp, yday)

# ── watcher: offline / daily summary / reminders (FLEET_WATCH_20261127) ──
import json as _json      # noqa: E402
import watcher            # noqa: E402
from datetime import datetime as _wdt  # noqa: E402
_keep_db = store.DB_PATH
store.DB_PATH = TMP / "watch.db"
store.init_db()
watcher.init()


def T(h, m, day=27):
    return _wdt(2026, 11, day, h, m, tzinfo=store.IST).timestamp()


def dev(key, label, relay_on, last_seen):
    with store.conn() as c:
        c.execute("INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay) "
                  "VALUES (?,?,?,?,?,?,?)", (key, label, "STANDARD", last_seen, last_seen, "E", 1 if relay_on else 0))


def snapw(key, ts, market_open, totals=None, rows=None):
    day = store.ist_day(ts)
    with store.conn() as c:
        c.execute("INSERT OR REPLACE INTO snapshot (device_key, ts, day, market_open, data) VALUES (?,?,?,?,?)",
                  (key, ts, day, 1 if market_open else 0, "{}"))
        if totals is not None:
            c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES (?,?,?,?,?)",
                      (key, day, ts, _json.dumps(totals), _json.dumps(rows or [])))


dev("WA", "Ravi", True, T(10, 59))
dev("WB", "Anbu - main", False, T(10, 59))
dev("WC", "Kumar", True, T(15, 44, day=26))
no_td = watcher.trading_day(T(11, 0))
snapw("WB", T(9, 16), True)           # only the switched-OFF machine says "open": still makes it a trading day
check("TC-MONSRV-0049 trading day = any machine's snapshot said the market is open (holiday-aware, no list); "
      "market hours 09:15–15:45 IST of such a day",   # ── MARKET_CLOCK_20261224 ── to the options close (was 15:30)
      no_td is False and watcher.trading_day(T(11, 0)) and not watcher.market_hours(T(9, 10))
      and watcher.market_hours(T(11, 0)) and watcher.market_hours(T(15, 35)) and not watcher.market_hours(T(15, 46)), no_td)
dev("WA", "Ravi", True, T(10, 56))
m1 = watcher.check_offline(T(11, 0))
m2 = watcher.check_offline(T(11, 1))
check("TC-MONSRV-0050 offline: a switched-ON machine silent > 3 min in market hours → ONE alert (a machine switched "
      "OFF never alerts); a machine that never started today counts, with its last-seen date",
      len(m1) == 2 and any("OFFLINE</b> · Ravi" in x and "last seen 10:56" in x for x in m1)
      and any("Kumar" in x and "26 Nov 15:44" in x for x in m1) and not any("Anbu" in x for x in m1) and m2 == [], m1)
dev("WA", "Ravi", True, T(11, 4))
b1 = watcher.check_offline(T(11, 5))
b2 = watcher.check_offline(T(11, 6))
check("TC-MONSRV-0051 back online: one '✅ BACK ONLINE' when it checks in again, then nothing",
      len(b1) == 1 and "BACK ONLINE</b> · Ravi" in b1[0] and b2 == [], (b1, b2))
dev("WA", "Ravi", True, T(15, 40))
check("TC-MONSRV-0052 no offline alerts outside market hours (after 15:45, before 09:15)",
      watcher.check_offline(T(16, 0)) == [] and watcher.check_offline(T(9, 0)) == [])
# ── MARKET_CLOCK_20261224 ── (DEF-251) options trade until 15:45: a machine that drops out after 15:30 is still reported
dev("WA", "Ravi", True, T(15, 32))
late22 = [x for x in watcher.check_offline(T(15, 40)) if "Ravi" in x]
dev("WA", "Ravi", True, T(15, 43))
back22 = [x for x in watcher.check_offline(T(15, 44)) if "Ravi" in x]
dev("WA", "Ravi", True, T(15, 40))
none22 = watcher.check_offline(T(15, 46))
check("TC-CLOCK-0022 a machine silent since 15:32 is reported offline at 15:40 and back at 15:44; from 15:46, after the "
      "options close, nothing",
      len(late22) == 1 and "OFFLINE" in late22[0] and "last seen 15:32" in late22[0]
      and len(back22) == 1 and "BACK ONLINE" in back22[0] and none22 == [], (late22, back22, none22))
gone23 = {"enabled": 1, "last_seen": T(15, 0)}
st23 = [pages.status(gone23, {"market_open": 0}, T(15, 40)), pages.status(gone23, {"market_open": 0}, T(15, 46))]
check("TC-CLOCK-0023 the portal shows a machine that has gone quiet in red until 15:45, then in grey",
      st23 == [("bad", "Offline"), ("idle", "Offline")], st23)
snapw("WA", T(15, 45), False, {"net": 5796, "gross": 6240, "realised": -12542, "unrealised": 18782, "charges": 443.6,
                                "closed_trades": 5, "open_legs": 8},
      [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "realised": -2779, "closed_trades": 1, "open_legs": 4, "net": 5367},
       {"id": "TMA_V2", "codename": "Timberwolf", "state": "OPEN", "realised": -4686, "closed_trades": 2, "open_legs": 2, "net": -2114},
       {"id": "VET_V1", "codename": "Velvet", "state": "IDLE", "realised": 0, "net": 0}])
snapw("WB", T(15, 45), False, {"net": 999, "realised": 999, "closed_trades": 1})
early = watcher.daily_summary(T(15, 49))
summ = watcher.daily_summary(T(15, 50))
again = watcher.daily_summary(T(15, 55))
check("TC-MONSRV-0053 daily summary like the app's: BOOKED (realised) P&L is the result, then charges and net after "
      "charges; open legs and their P&L apart as 'not booked'; per-strategy booked; once at 15:50; switched-off left out",
      early is None and summ and "FLEET SUMMARY" in summ and "Live −₹12,542 booked · 5 trades" in summ
      and "Charges −₹444 · net after charges −₹12,986" in summ and "Open: 8 leg(s), +₹18,782 (not booked)" in summ
      and "Icarus: −₹2,779 · 1 trade · 4 leg(s) open" in summ and "Timberwolf: −₹4,686 · 2 trades · 2 leg(s) open" in summ
      and "+₹5,796" not in summ and "+₹6,240" not in summ and "Velvet" not in summ and "Anbu" not in summ
      and "Fleet: −₹12,542 booked · −₹12,986 after charges" in summ and again is None, summ)
check("TC-MONSRV-0054 no summary on a day no machine reported the market open (holiday / weekend)",
      watcher.daily_summary(T(15, 50, day=28)) is None)
with store.conn() as c:
    for i, (k, kind, ts) in enumerate((("WA", "CRITICAL", T(11, 0)), ("WA", "CRITICAL", T(11, 1)),
                                       ("WB", "CRITICAL", T(11, 0)), ("WA", "SYSTEM_ALERT", T(11, 0)),
                                       ("WA", "ORDER_REJECTED", T(8, 0)))):
        c.execute("INSERT INTO events (device_key, epoch, seq, ts, received_at, kind, summary, data) VALUES (?,?,?,?,?,?,?,?)",
                  (k, "E", 100 + i, ts, ts, kind, f"msg{i}", "{}"))
    acked_id = c.execute("SELECT id FROM events WHERE summary='msg1'").fetchone()[0]
store.ack(acked_id, "anbu", "on it")
r1 = watcher.reminders(T(11, 12))
r2 = watcher.reminders(T(11, 20))
check("TC-MONSRV-0055 reminder: a critical unacknowledged after 10 min is posted ONCE with the Alerts link; not when "
      "acknowledged, not for a switched-OFF machine, not for system alerts, not when older than 2 h",
      len(r1) == 1 and "Still waiting</b> for 12 min · Ravi" in r1[0] and "msg0" in r1[0]
      and "/alerts?unacked=1" in r1[0] and r2 == [], (r1, r2))
relay._reset_for_tests()
drain()
dev("WA", "Ravi", True, T(13, 0))
store_n = watcher.tick(T(13, 10))
q = drain()
srv_src = (HERE / "server.py").read_text()
check("TC-MONSRV-0056 tick() sends the notices to the Telegram targets; the monitor starts the watcher at start-up",
      store_n == len(q) >= 1 and all(x[1] == "999" for x in q) and "watcher.start()" in srv_src, (store_n, q))
# ── FLEET_SUMMARY_CARD_20261127 ── (TD-126) the 15:50 summary as one matrix card
import fleet_card as FC   # noqa: E402


def _m(name, st, chg=0.0, ol=0, un=0.0):
    return {"name": name, "strategies": st, "booked": sum(v[0] for v in st.values()), "charges": chg,
            "trades": sum(v[1] for v in st.values()), "open_legs": ol, "unrealised": un}


_S5 = ["Icarus", "Velvet", "Scalpel", "Timberwolf", "Ember"]
CASES = {
    "1x1": [_m("Anbu", {"Icarus": (7450, 1)}, 85)],
    "1x5": [_m("Anbu", {s: (1000 * (i + 1) * (-1 if i == 2 else 1), i + 1) for i, s in enumerate(_S5)}, 900)],
    "3x1": [_m("Anbu", {"Icarus": (7750, 5)}, 400), _m("Ravi", {"Icarus": (-8200, 5)}, 400, 2, -1150),
            _m("Dhivakar", {"Icarus": (7950, 1)}, 80)],
    "3x5": [_m("Anbu", {s: (2000 + i * 900, 2) for i, s in enumerate(_S5)}, 700), _m("Ravi", {"Velvet": (3900, 5)}, 300),
            _m("Dhivakar", {"Icarus": (2300, 3), "Scalpel": (1300, 5)}, 250, 2, -1150)],
    "10x5": [_m(f"M{i:02d}", {s: ((i * 3700 + j * 2100) % 23000 - 6000, 1 + (i + j) % 5) for j, s in enumerate(_S5)
                               if (i + j) % 3}, 500) for i in range(9)] + [_m("Idle", {})],
    "9strat": [_m("Anbu", {f"S{j}": (1000 + j, 1) for j in range(9)}, 100), _m("Ravi", {"S0": (500, 1), "S8": (700, 2)}, 50)],
}
for _k in CASES:
    for _r in CASES[_k]:
        _r["machines_case"] = _k
L = {k: FC.layout({"machines": v, "week": 184300, "month": 312950}) for k, v in CASES.items()}
check("TC-MONSRV-0075 the fleet card adapts: 1 machine → no Fleet row, '<name> booked', best/worst strategy; "
      "1 strategy → Trades + P/L bar (no bar for 1×1), '<strategy> only'; ≥2×≥2 → full grid with a Fleet row; "
      "> 6 strategies → 5 + Others; best machine first, no-trade machines last; boxes = booked, net, Week, Month",
      L["1x1"]["mode"] == "bar" and not L["1x1"]["bar"] and not L["1x1"]["fleet_row"]
      and [b[0] for b in L["1x1"]["boxes"]] == ["Anbu booked", "Net after charges", "Week", "Month"]
      and [f[0] for f in L["1x1"]["foot"]] == ["Open at close", "Charges"]
      and L["1x5"]["mode"] == "grid" and len(L["1x5"]["cols"]) == 5 and not L["1x5"]["fleet_row"]
      and [f[0] for f in L["1x5"]["foot"]][:2] == ["Best strategy", "Worst strategy"]
      and L["3x1"]["mode"] == "bar" and L["3x1"]["bar"] and L["3x1"]["fleet_row"]
      and L["3x1"]["header_sub"] == "3 machines · Icarus only"
      and [r["name"] for r in L["3x1"]["machines"]] == ["Dhivakar", "Anbu", "Ravi"]
      and [f[0] for f in L["3x1"]["foot"]][:2] == ["Best machine", "Worst machine"]
      and L["3x5"]["mode"] == "grid" and len(L["3x5"]["cols"]) == 5 and L["3x5"]["fleet_row"]
      and L["3x5"]["header_sub"] == "3 machines · 5 strategies"
      and [b[0] for b in L["3x5"]["boxes"]] == ["Fleet booked", "Net after charges", "Week", "Month"]
      and L["10x5"]["machines"][-1]["name"] == "Idle"
      and len(L["9strat"]["cols"]) == 5 and len(L["9strat"]["others"]) == 4 and L["9strat"]["cols"][0] in ("S0", "S8"),
      {k: (v["mode"], v["cols"], [f[0] for f in v["foot"]]) for k, v in L.items()})
PNG = {k: FC.render({"date": "Mon 30 Nov 2026", "time": "15:50", "week": 184300, "month": None, "machines": v})
       for k, v in CASES.items()}
import struct as _struct   # noqa: E402
_dims = {k: _struct.unpack(">II", v[16:24]) if v else None for k, v in PNG.items()}
check("TC-MONSRV-0076 every combination draws a PNG card (1840 px wide; taller with more machines); a broken input "
      "returns None (then the text summary is sent) instead of raising",
      all(v and v[:8] == b"\x89PNG\r\n\x1a\n" for v in PNG.values()) and all(d[0] == 1840 for d in _dims.values())
      and _dims["1x1"][1] < _dims["3x5"][1] < _dims["10x5"][1]
      and FC.render({"machines": [{"name": "x", "strategies": {"a": ("bad", "x")}}]}) is None, _dims)
_lo = FC.layout({"machines": [_m("A", {"X": (500, 1)}), _m("B", {"X": (200, 1)})]})
_none = FC.layout({"machines": CASES["1x1"], "week": None, "month": None})
check("TC-MONSRV-0077 numbers as the app prints them: ₹1,28,667 (Indian grouping), −₹450, cells +9.8k / +1.11L; "
      "'Lowest machine' when nobody lost; Week / Month '—' when no machine reported them",
      FC.inr(128667) == "+₹1,28,667" and FC.inr(-450) == "−₹450" and FC.inr(0) == "₹0" and FC.inr(10000000) == "+₹1,00,00,000"
      and FC.short(9800) == "+9.8k" and FC.short(111000) == "+1.11L" and FC.short(-450) == "−450"
      and _lo["foot"][1][0] == "Lowest machine"
      and _none["boxes"][2][1:] == ("—", FC.MUTED, "not reported") and _none["boxes"][3][1] == "—",
      (_lo["foot"], _none["boxes"]))

snapw("WA", T(15, 45, day=30), True, {"realised": 8200, "charges": 410, "closed_trades": 4, "open_legs": 2,
                                       "unrealised": -1150, "week_net": 51000, "month_net": 120000},
      [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "realised": 6100, "closed_trades": 3, "open_legs": 2},
       {"id": "TMA_V2", "codename": "Timberwolf", "state": "FLAT", "realised": 2100, "closed_trades": 1},
       {"id": "VET_V1", "codename": "Velvet", "state": "IDLE", "realised": 0, "closed_trades": 0}])
snapw("WC", T(15, 45, day=30), True, {"realised": -900, "charges": 120, "closed_trades": 2, "week_net": -3000,
                                       "month_net": 15000},
      [{"id": "IC_V2", "codename": "Icarus", "state": "FLAT", "realised": -900, "closed_trades": 2}])
snapw("WB", T(15, 45, day=30), True, {"realised": 99999, "closed_trades": 9, "week_net": 99999})
msg_early = watcher.daily_summary_msg(T(15, 49, day=30))
msg = watcher.daily_summary_msg(T(15, 50, day=30))
msg_again = watcher.daily_summary_msg(T(15, 52, day=30))
cd = watcher.card_data(T(15, 50, day=30), {d["key"]: d for d in store.devices()},
                       [r for r in store.day_summaries("2026-11-30") if r["device_key"] in ("WA", "WC")])
check("TC-MONSRV-0078 at 15:50, once: the card (PNG) + caption 'booked · after charges · N machines' + the text "
      "summary as fallback; per machine booked/charges/trades/open legs, per strategy only what closed or booked "
      "today (IDLE left out); Week / Month = sum of the machines' own; a switched-off machine is left out",
      msg_early is None and msg and msg["png"] and msg["png"][:4] == b"\x89PNG" and msg_again is None
      and "Fleet summary</b> · Mon 30 Nov" in msg["caption"] and "+₹7,300 booked · +₹6,770 after charges · 2 machines" in msg["caption"]
      and "/day" in msg["caption"] and "FLEET SUMMARY" in msg["text"] and "Anbu" not in msg["text"]
      and sorted(m["name"] for m in cd["machines"]) == ["Kumar", "Ravi"]
      and next(m for m in cd["machines"] if m["name"] == "Ravi")["strategies"] == {"Icarus": (6100.0, 3), "Timberwolf": (2100.0, 1)}
      and next(m for m in cd["machines"] if m["name"] == "Ravi")["open_legs"] == 2 and [m["as_of"] for m in cd["machines"]] == ["", ""]
      and cd["week"] == 48000 and cd["month"] == 135000 and cd["date"] == "Mon 30 Nov 2026", (msg and msg["caption"], cd))

# ── UI_CHECK_20261228 ── Mon 30 Nov 2026: the week began on Wed 25, the month on the 1st
_lab = {d["key"]: d for d in store.devices()}
_row = lambda k, **t: {"device_key": k, "ts": T(15, 45, day=30), "rows": [], "totals": {"week_net": 1.0, "month_net": 2.0, **t}}
_new = dict(week_from="2026-11-25", month_from="2026-11-01")
_subs = lambda *rows: tuple(b[3] for b in FC.layout(watcher.card_data(T(15, 50, day=30), _lab, list(rows)))["boxes"][2:]) if hasattr(FC, "layout") else tuple(watcher.card_data(T(15, 50, day=30), _lab, list(rows))[k] for k in ("week_sub", "month_sub"))
check("TC-MONSRV-0202 the card names the days of Week and Month only when every machine counts them so; an older app counts other days",
      _subs(_row("WA", **_new), _row("WC", **_new)) == ("Wed to Tue · net", "from the 1st · net") and "Wed" not in _subs(_row("WA", **_new), _row("WC"))[0]
      and "1st" not in _subs(_row("WA"))[1], _subs(_row("WA", **_new), _row("WC")))

relay._reset_for_tests()
drain()
_d1 = _wdt(2026, 12, 1, 15, 50, tzinfo=store.IST).timestamp()
_d2 = _wdt(2026, 12, 2, 15, 50, tzinfo=store.IST).timestamp()


def _day_snap(ts):   # the snapshot table keeps one row per machine: write each day's just before its tick
    snapw("WA", ts - 300, True, {"realised": 100, "charges": 10, "closed_trades": 1},
          [{"id": "IC_V2", "codename": "Icarus", "realised": 100, "closed_trades": 1}])


_day_snap(_d1)
n_card = watcher.tick(_d1)
q_card = drain()
_keep_render = FC.render
watcher.fleet_card.render = lambda data: None
_day_snap(_d2)
n_text = watcher.tick(_d2)
q_text = drain()
watcher.fleet_card.render = _keep_render
check("TC-MONSRV-0079 tick() at 15:50 queues the card for every target (photo + caption + text fallback); when the "
      "card cannot be drawn it queues the text summary instead",
      n_card == len(q_card) == 1 and len(q_card[0]) == 5 and q_card[0][1] == "999" and q_card[0][3][:4] == b"\x89PNG"
      and "Fleet summary" in q_card[0][4] and "FLEET SUMMARY" in q_card[0][2]
      and n_text == len(q_text) == 1 and len(q_text[0]) == 3 and "FLEET SUMMARY" in q_text[0][2],
      ([len(x) for x in q_card], [len(x) for x in q_text]))

_calls = []
_keep = (relay._send_photo, relay._send, relay.time.sleep)
relay.time.sleep = lambda s: None
relay._send = lambda tok, chat, text: _calls.append(("text", text)) or True
relay._send_photo = lambda tok, chat, png, cap: _calls.append(("photo", cap)) or True
relay._deliver(("t", "1", "TEXT", b"png", "CAP"))
ok_calls = list(_calls)
_calls.clear()
relay._send_photo = lambda tok, chat, png, cap: _calls.append(("photo", cap)) or False
relay._deliver(("t", "1", "TEXT", b"png", "CAP"))
fail_calls = list(_calls)
_calls.clear()
relay._deliver(("t", "1", "PLAIN"))
plain_calls = list(_calls)
relay._send_photo, relay._send, relay.time.sleep = _keep
body, ctype = relay._multipart({"chat_id": "1", "caption": "C"}, "photo", "fleet-summary.png", b"PNGDATA", "image/png")
check("TC-MONSRV-0080 relay: the card goes as sendPhoto (multipart, image/png, caption); refused twice → the text "
      "summary goes instead (never lost); plain notices unchanged",
      ok_calls == [("photo", "CAP")] and fail_calls == [("photo", "CAP"), ("photo", "CAP"), ("text", "TEXT")]
      and plain_calls == [("text", "PLAIN")] and ctype.startswith("multipart/form-data; boundary=")
      and b'name="photo"; filename="fleet-summary.png"' in body and b"Content-Type: image/png" in body
      and b"PNGDATA" in body and b'name="caption"' in body and "sendPhoto" in (HERE / "relay.py").read_text(),
      (ok_calls, fail_calls, plain_calls))
# ── FLEET_CARD_LABEL_FIT_20261127 ── a real name ("Dhivakar Arunachalam booked") ran into the next box
_drawn = []
_orig_text = FC._Pen.text


def _rec_text(self, x, y, s, size, fill, bold=False, right=False):
    _drawn.append((x, y, s, self.w(s, size, bold), right))
    return _orig_text(self, x, y, s, size, fill, bold, right)


FC._Pen.text = _rec_text
_long_png = FC.render({"date": "Fri 27 Nov 2026", "time": "15:50", "week": -19221.5, "month": -45905,
                       "machines": [_m("Dhivakar Arunachalam Kandasamy", {"Icarus": (-2779, 1), "Timberwolf": (-4686, 2)}, 444, 8, 18782)]})
FC._Pen.text = _orig_text
_bw = (FC.W - 2 * FC.PAD - 3 * 12) / 4
_box_labels = [d for d in _drawn if d[1] == 142]
check("TC-MONSRV-0082 a long machine name never runs out of its box: the top box labels are shortened (…) to fit "
      "inside their box",
      _long_png and len(_box_labels) == 4 and _box_labels[0][2].endswith("…")
      and all(d[0] + d[3] <= FC.PAD + i * (_bw + 12) + _bw - 16 + 0.5 for i, d in enumerate(_box_labels)),
      [(d[2], round(d[0] + d[3])) for d in _box_labels])
_req = (HERE / "requirements.txt").read_text()
_dep = (HERE / "deploy-monitor.command").read_text()
check("TC-MONSRV-0081 the droplet gets what the card needs: Pillow in requirements.txt (installed by the deploy), "
      "fleet_card.py deployed (FILES = every non-test *.py), fonts from the droplet's DejaVu folder",
      re.search(r"^pillow>=", _req, re.M) is not None and "pip install --quiet -r requirements.txt" in _dep
      and "ls *.py | grep -v '^test_'" in _dep and "/usr/share/fonts/truetype/dejavu" in FC.FONT_DIRS
      and FC._font_paths()[0] is not None)
store.DB_PATH = _keep_db

cf2 = (HERE / "Caddyfile").read_text()
lic_block = cf2[cf2.index("139-59-8-202.sslip.io:8443 {"):]
dep2 = (HERE / "deploy-monitor.command").read_text()
check("TC-MONSRV-0059 Caddy serves the LICENCE server over HTTPS on :8443 (same name and certificate, its own "
      "origin) → 127.0.0.1:9100; the deploy opens 8443 and checks /health there (TD-111)",
      "reverse_proxy 127.0.0.1:9100" in lic_block and "reverse_proxy 127.0.0.1:9200" not in lic_block
      and "ufw allow 8443/tcp" in dep2 and ':8443/health' in dep2
      and cf2.index("respond /internal/* 404") < cf2.index("reverse_proxy 127.0.0.1:9200"), lic_block[:120])

# ── strategy on alerts (ALERT_STRATEGY_INFER_20261127) ──
import strategies   # noqa: E402
inf = [strategies.infer("TMA_V2: SL GTT on NIFTY26D0126000PE triggered"),
       strategies.infer("Velvet: no NIFTY tick for 30s — forcing a WebSocket reconnect"),
       strategies.infer("Kite logged in at 08:46 — session ready for the open."),
       strategies.infer("the circuit Breaker tripped"), strategies.infer("Exit order for IC_V2 not confirmed")]
check("TC-MONSRV-0060 strategy read from an alert's text: an id anywhere, a codename that starts it; nothing for a "
      "plain sentence or a codename-like word mid-text",
      inf == [("TMA_V2", "Timberwolf"), ("VET_V1", "Velvet"), (None, None), (None, None), ("IC_V2", "Icarus")], inf)
ingest("KEY-RAVI", "HW-RAVI", [ev(5000, "CRITICAL", message="TMA_V2: SL GTT triggered; buy-back not filled", severity="error"),
                               ev(5001, "CRITICAL", strategy_id="IC_V2", message="named by the app"),
                               ev(5002, "SYSTEM_ALERT", message="Kite logged in at 08:46", severity="info")])
with store.conn() as c:
    got = {r["seq"]: (r["strategy_id"], r["codename"]) for r in c.execute(
        "SELECT seq, strategy_id, codename FROM events WHERE device_key='KEY-RAVI' AND seq IN (5000,5001,5002)")}
check("TC-MONSRV-0061 on arrival: an alert without a strategy gets the one its text names; one the app named gets "
      "its codename; a general system alert stays without one",
      got == {5000: ("TMA_V2", "Timberwolf"), 5001: ("IC_V2", "Icarus"), 5002: (None, None)}, got)
with store.conn() as c:
    c.execute("INSERT INTO events (device_key, epoch, seq, ts, received_at, kind, summary, data) VALUES (?,?,?,?,?,?,?,?)",
              ("KEY-RAVI", "OLD", 1, now, now, "CRITICAL", "Velvet: old one", '{"message": "Velvet: old one"}'))
n_bf = store.backfill_strategies()
n_bf2 = store.backfill_strategies()
with store.conn() as c:
    old_row = tuple(c.execute("SELECT strategy_id, codename FROM events WHERE epoch='OLD'").fetchone())
check("TC-MONSRV-0062 start-up backfill names the strategy on alerts stored before this change; a second run changes nothing",
      n_bf >= 1 and n_bf2 == 0 and old_row == ("VET_V1", "Velvet") and "store.backfill_strategies()" in (HERE / "server.py").read_text(),
      (n_bf, n_bf2, old_row))

# ── VET_TIMELINE_LEGS_20261218 ── (TD-285) Velvet's basket in Timberwolf's words (the 17 Dec payloads)
VET_IN = {"strategy_id": "VET_V1", "codename": "Velvet", "expiry": "2026-12-22", "lots": 1, "reason": None, "pnl": None,
          "legs": [{"leg_id": "L1", "action": "SELL", "opt_type": "PE", "symbol": "NIFTY26D2225750PE", "qty": 65,
                    "entry_price": 205.5, "exit_price": None},
                   {"leg_id": "L2", "action": "BUY", "opt_type": "PE", "symbol": "NIFTY26D2224700PE", "qty": 65,
                    "entry_price": 4.0, "exit_price": None}]}
VET_OUT = {"strategy_id": "VET_V1", "codename": "Velvet", "expiry": "2026-12-22", "reason": "FLIP", "pnl": 9776.0,
           "legs": [{"leg_id": "L1", "action": "SELL", "opt_type": "CE", "symbol": "NIFTY26D2225650CE", "qty": 65,
                     "entry_price": 312.6, "exit_price": 160.35},
                    {"leg_id": "L2", "action": "BUY", "opt_type": "CE", "symbol": "NIFTY26D2227050CE", "qty": 65,
                     "entry_price": 3.55, "exit_price": 1.7}]}
ICE = {"strategy_id": "IC_V4", "codename": "Icefield", "legs": [{"leg_id": f"L{i}", "action": "SELL", "symbol": "X"} for i in range(4)]}
s_in, s_out = store._summary("GROUP_ENTRY", VET_IN), store._summary("GROUP_EXIT", VET_OUT)
s_main_only = store._summary("GROUP_EXIT", {**VET_OUT, "legs": VET_OUT["legs"][:1]})
with store.conn() as c:
    c.execute("INSERT INTO events (device_key, epoch, seq, ts, received_at, kind, strategy_id, codename, summary, data)"
              " VALUES (?,?,?,?,?,?,?,?,?,?)", ("KEY-RAVI", "OLDV", 1, now, now, "GROUP_EXIT", "VET_V1", "Velvet",
                                                 "Velvet 2-leg exit FLIP · P&L +9,776", _json.dumps(VET_OUT)))
n_vs, n_vs2 = store.backfill_summaries(), store.backfill_summaries()
with store.conn() as c:
    old_vet = c.execute("SELECT summary FROM events WHERE epoch='OLDV'").fetchone()[0]
check("TC-MONSRV-0175 Velvet's basket reads like Timberwolf: entry names the sold leg, qty and price and its hedge; "
      "exit names the main leg's exit price and reason, the hedge's exit and the P&L; a stored line is rewritten once "
      "at start-up; another basket (Icefield) keeps its N-leg line",
      s_in == "Velvet entry SELL NIFTY26D2225750PE 65 @ 205.50 · hedge BUY NIFTY26D2224700PE 65 @ 4.00"
      and s_out == "Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · hedge exit @1.70 · P&L +9,776"
      and s_main_only == "Velvet exit SELL NIFTY26D2225650CE 65 @ 160.35 FLIP · P&L +9,776"
      and store._summary("GROUP_ENTRY", ICE) == "Icefield 4-leg entry"
      and n_vs >= 1 and n_vs2 == 0 and old_vet == s_out and "store.backfill_summaries()" in (HERE / "server.py").read_text(),
      (s_in, s_out, s_main_only, n_vs, n_vs2, old_vet))
al_all = ad.get("/alerts?days=1").text
al_tw = ad.get("/alerts?days=1&strategy=Timberwolf").text
check("TC-MONSRV-0063 Alerts: the Strategy column shows the codename; the Strategy filter lists the codenames seen and "
      "narrows the list",
      "<td>Timberwolf</td>" in al_all and '<option value="Timberwolf">' in al_all and "Icarus" in al_all
      and "<td>Timberwolf</td>" in al_tw and "named by the app" not in al_tw, al_tw[:200])
sys.path.insert(0, str(HERE.parent / "backend"))
from app.config.strategy_display import STRATEGY_DISPLAY   # noqa: E402
check("TC-MONSRV-0064 the portal's codename table matches the app's STRATEGY_DISPLAY (drift guard)",
      strategies.CODENAMES == {k: v[1] for k, v in STRATEGY_DISPLAY.items()})

# ── fleet membership: approval, remove, add back (FLEET_MEMBERSHIP_20261127) ──
mig_db = TMP / "old_mem.db"
with sqlite3.connect(mig_db) as c:
    c.execute("CREATE TABLE devices (key TEXT PRIMARY KEY, machine_id TEXT, label TEXT, tier TEXT, app_version TEXT,"
              " first_seen REAL, last_seen REAL, last_ip TEXT, epoch TEXT, enabled INTEGER NOT NULL DEFAULT 1,"
              " dropped INTEGER NOT NULL DEFAULT 0, relay INTEGER NOT NULL DEFAULT 1)")
    c.execute("INSERT INTO devices (key, label) VALUES ('K-WAS', 'Was reporting')")
_k = store.DB_PATH
store.DB_PATH = mig_db
store.init_db()
with store.conn() as c:
    mig = dict(c.execute("SELECT key, membership FROM devices").fetchone())
store.DB_PATH = _k
check("TC-MONSRV-0065 machines already reporting stay in the fleet when this change starts (membership 'in')",
      mig == {"key": "K-WAS", "membership": "in"}, mig)

with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-NEW', 'Newbie', 'STANDARD', 'HW-NEW', 0)")
store.NEW_MACHINES = "approval"
relay._reset_for_tests()
drain()
r_new = ingest("KEY-NEW", "HW-NEW", [ev(1, "CRITICAL", message="newbie boom"), ev(2, "TRADE_ENTRY", symbol="X")],
               snapshot=dict(snap, totals={"net": 777}))
with store.conn() as c:
    kept = c.execute("SELECT COUNT(*) FROM events WHERE device_key='KEY-NEW'").fetchone()[0] + \
        c.execute("SELECT COUNT(*) FROM snapshot WHERE device_key='KEY-NEW'").fetchone()[0]
check("TC-MONSRV-0066 a NEW install waits for approval: told to hold off (enabled false, its events acked), nothing "
      "it sent is kept, nothing goes to Telegram",
      r_new.json() == {"ok": True, "acked": 2, "enabled": False} and store.device("KEY-NEW")["membership"] == "pending"
      and kept == 0 and drain() == [], (r_new.json(), kept))

vw_page, ad_page = vw.get("/").text, ad.get("/").text
pages_v = [vw.get(u).text for u in ("/alerts?days=1", f"/trades?from={today}&to={today}", f"/timeline?day={today}", "/day")]
fl67 = api.get("/internal/fleet", headers=IH).json()["fleet"]
check("TC-MONSRV-0067 a waiting machine is on no portal page, for viewers AND admins (── FLEET_ADMIN_IN_LICENSE_20261130 ──: approving is a "
      "License Admin action); License Admin's fleet list shows it as pending",
      "Newbie" not in vw_page and "Waiting for approval" not in vw_page and all("Newbie" not in t for t in pages_v)
      and "Newbie" not in ad_page and "Waiting for approval" not in ad_page and "Add to fleet" not in ad_page
      and fl67["KEY-NEW"]["membership"] == "pending", ad_page[:300])

vcs2 = auth.session(vw.cookies.get(auth.COOKIE))["csrf"]
acs2 = auth.session(ad.cookies.get(auth.COOKIE))["csrf"]
deny = ad.post("/devices/KEY-NEW/membership", data={"csrf": acs2, "membership": "in"}).status_code   # ── FLEET_ADMIN_IN_LICENSE_20261130 ── gone
nocsrf = api.post("/internal/fleet/KEY-NEW", json={"membership": "in"}).status_code
okay = api.post("/internal/fleet/KEY-NEW", headers=IH, json={"membership": "in"}).status_code
r_after = ingest("KEY-NEW", "HW-NEW", [ev(3, "CRITICAL", message="now counted")], snapshot=dict(snap, totals={"net": 777}))
check("TC-MONSRV-0068 Add to fleet is a License Admin action (internal API, token required; no portal route): from "
      "its next report the machine is stored and shown",
      deny in (404, 405) and nocsrf == 403 and okay == 200 and store.device("KEY-NEW")["membership"] == "in"
      and r_after.json()["enabled"] is True and "Newbie" in vw.get("/").text
      and any(a["summary"] == "now counted" for a in store.alerts("KEY-NEW", False, now - 600)), (deny, nocsrf, okay, r_after.json()))

api.post("/internal/fleet/KEY-RAVI", headers=IH, json={"membership": "out"})
hidden_v = [vw.get(u).text for u in ("/", "/alerts?days=1", f"/trades?from={today}&to={today}", f"/timeline?day={today}", "/day")]
r_out = ingest("KEY-RAVI", "HW-RAVI", [ev(9000, "CRITICAL", message="from a removed machine")])
ad_out = ad.get("/").text
check("TC-MONSRV-0069 Remove from fleet (License Admin): the machine and its earlier data vanish from every page for "
      "everyone (admins too); it is told to hold off and nothing new is kept; License Admin's list shows it as out",
      all("Ravi &lt;b&gt;" not in t for t in hidden_v) and r_out.json()["enabled"] is False
      and not any(a["summary"] == "from a removed machine" for a in store.alerts(None, False, now - 600))
      and "Ravi &lt;b&gt;" not in ad_out and "Not in the fleet" not in ad_out
      and api.get("/internal/fleet", headers=IH).json()["fleet"]["KEY-RAVI"]["membership"] == "out",
      [("Ravi" in t) for t in hidden_v])
api.post("/internal/fleet/KEY-RAVI", headers=IH, json={"membership": "in"})
back = vw.get("/alerts?days=1").text
check("TC-MONSRV-0070 Add back restores the machine with its earlier data; the channel watcher never counts a "
      "machine that is waiting or removed",
      "Ravi &lt;b&gt;" in vw.get("/").text and "Ravi &lt;b&gt;" in back
      and not watcher._on({"membership": "pending"}) and not watcher._on({"membership": "out"})
      and watcher._on({"membership": "in"}))
store.NEW_MACHINES = "auto"

# ── fleet from License Admin (FLEET_FROM_LICENSE_ADMIN_20261127) ──
f0 = api.get("/internal/fleet").status_code
fl = api.get("/internal/fleet", headers=IH).json()
check("TC-MONSRV-0071 internal fleet list: token required; every known machine by licence key with its status",
      f0 == 403 and fl["ok"] and fl["fleet"]["KEY-RAVI"]["membership"] == "in"
      and fl["fleet"]["KEY-NEW"]["membership"] == "in", fl)
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-PRE', 'Preapproved Pal', 'STANDARD', 'HW-PRE', 0)")
store.NEW_MACHINES = "approval"
pre = api.post("/internal/fleet/key-pre", headers=IH, json={"membership": "in"})   # ── NO_PREAPPROVE_20261128 ── (DEF-121)
pre_row = store.device("KEY-PRE")
first = ingest("KEY-PRE", "HW-PRE", [ev(1, "CRITICAL", message="pre first")])
waiting = store.device("KEY-PRE")
check("TC-MONSRV-0072 no pre-approval (DEF-121): Add to fleet for a licence that never reported is refused (409 'has not "
      "reported yet') and nothing is stored; its first report waits for approval like any new machine (nothing kept, "
      "nothing on any page)",
      pre.status_code == 409 and "not reported" in pre.json()["error"] and pre_row is None
      and first.json()["enabled"] is False and waiting["membership"] == "pending" and waiting["first_seen"]
      and "Preapproved Pal" not in vw.get("/").text
      and not any(a["summary"] == "pre first" for a in store.alerts("KEY-PRE", False, now - 600)), (pre.text, first.json()))
add = api.post("/internal/fleet/KEY-PRE", headers=IH, json={"membership": "in"})
after_add = ingest("KEY-PRE", "HW-PRE", [ev(2, "CRITICAL", message="pre second")])
o1 = api.post("/internal/fleet/KEY-PRE", headers=IH, json={"membership": "out"})
gone = "Preapproved Pal" not in vw.get("/").text
b1 = api.post("/internal/fleet/bad key!", headers=IH, json={"membership": "in"}).status_code
b2 = api.post("/internal/fleet/KEY-NOPE", headers=IH, json={"membership": "in"}).status_code
b3 = api.post("/internal/fleet/KEY-PRE", headers=IH, json={"membership": "maybe"}).status_code
api.post("/internal/fleet/KEY-PRE", headers=IH, json={"membership": "in"})
check("TC-MONSRV-0073 once it has reported, Add to fleet (Anbu) brings it in and its reports are kept; remove / add "
      "through the same API; a malformed key 400, an unknown licence 404, a bad status 400",
      add.status_code == 200 and add.json()["fleet"]["membership"] == "in" and after_add.json()["enabled"] is True
      and o1.status_code == 200 and gone and b1 in (400, 404) and b2 == 404 and b3 == 400, (add.text, o1.text, b1, b2, b3))
store.NEW_MACHINES = "auto"

dayp = ad.get(f"/day?day={today}").text
check("TC-MONSRV-0074 Day summary page: booked (realised) P&L first with charges and net after charges; open legs and "
      "their P&L shown apart, not added to the day's result",
      "Fleet booked (LIVE)" in dayp and "<small>Booked (realised)</small>" in dayp and "<small>Net after charges</small>" in dayp
      and "Open P&amp;L (not booked)" in dayp and "Open legs are not counted in it" in dayp, dayp[:300])

# ── live 5-s numbers + the redesigned portal (FLEET_LIVE_5S_20261127 / FLEET_PORTAL_REDESIGN_20261127, TD-127) ──
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-LIVE', 'Livia', 'STANDARD', 'HW-LIVE', 0)")
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-DOWN', 'Downey', 'STANDARD', 'HW-DOWN', 0)")
t0 = time.time()
lsnap = {"day": today, "market_open": True,
         "totals": {"gross": 2500, "realised": 2000, "unrealised": 500, "charges": 100, "open_legs": 2, "closed_trades": 3},
         "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "open_legs": 2, "closed_trades": 2, "gross": 3100,
                   "realised": 2600, "unrealised": 500},
                  {"id": "VET_V1", "codename": "Velvet", "state": "FLAT", "open_legs": 0, "closed_trades": 1, "gross": -600,
                   "realised": -600},
                  {"id": "TMA_V2", "codename": "Timberwolf", "state": "IDLE"}],
         "legs": [{"id": "L:1", "strategy_id": "IC_V2", "symbol": "NIFTY OPEN CE", "short": True, "qty": 75, "entry": 50,
                   "entry_ts": t0 - 600, "open": True},
                  {"id": "L:2", "strategy_id": "IC_V2", "symbol": "NIFTY STALE PE", "short": True, "qty": 75, "entry": 40,
                   "entry_ts": t0 - 600, "open": True}],
         "broker": {"logged_in": True, "trade_ready": True, "checked_at": t0}}
ingest("KEY-LIVE", "HW-LIVE", [{"seq": 1, "ts": t0, "kind": "CRITICAL", "data": {"codename": "Icarus", "message": "live boom"}}],
       snapshot=lsnap)
lite = {k: v for k, v in lsnap.items() if k != "legs"}
lite["legs_same"] = True
lite["totals"] = dict(lsnap["totals"], gross=2600)
ingest("KEY-LIVE", "HW-LIVE", snapshot=lite)
legs_kept = [lg["leg_id"] for lg in store.open_legs("KEY-LIVE")]
ser = store.mtm_series(today).get("KEY-LIVE") or []
with store.conn() as c:
    c.execute("INSERT INTO mtm_points VALUES ('KEY-LIVE', '2020-01-01', 600, 1.0)")
    c.execute("UPDATE legs SET updated_at = updated_at - 1000 WHERE device_key='KEY-LIVE' AND leg_id='L:2'")
store.housekeeping()
with store.conn() as c:
    old_pts = c.execute("SELECT COUNT(*) FROM mtm_points WHERE day='2020-01-01'").fetchone()[0]
legs_fresh = [lg["leg_id"] for lg in store.open_legs("KEY-LIVE")]
check("TC-MONSRV-0083 a 5-s snapshot without its leg list (legs_same) keeps the stored legs; MTM is kept once a "
      "minute per machine (the day line), old days cleared; an open leg the app stopped sending is not shown as open",
      sorted(legs_kept) == ["L:1", "L:2"] and ser and ser[-1][1] == 2600.0 and len(ser) <= 2 and old_pts == 0
      and legs_fresh == ["L:1"], (legs_kept, ser, old_pts, legs_fresh))

ingest("KEY-DOWN", "HW-DOWN", snapshot={"day": today, "market_open": True, "totals": {"gross": 100}, "rows": [],
                                        "broker": {"logged_in": False, "trade_ready": False, "checked_at": t0}})
with store.conn() as c:
    c.execute("UPDATE devices SET last_seen=? WHERE key='KEY-DOWN'", (t0 - 1200,))
    eid_live = c.execute("SELECT id FROM events WHERE device_key='KEY-LIVE' AND kind='CRITICAL'").fetchone()[0]
fp = vw.get("/").text
pr = vw.get("/", headers={"X-Partial": "1"})
js = httpx.get(f"{BASE}/static/app.js")
tr_full = vw.get(f"/trades?from={today}&to={today}").text
tl_old = vw.get("/timeline?day=2020-01-01").text
check("TC-MONSRV-0084 live pages refresh themselves: <main data-live> + the portal's script; the refresh gets <main> only "
      "(no page shell) with the alert count for the menu; app.js re-fetches every 3 s with X-Partial and not while you type; "
      "Trades and a past Timeline day stay still",
      "<main data-live>" in fp and 'id="live"' in fp and pr.status_code == 200 and "<html" not in pr.text
      and 'id="nbv"' in pr.text and 'class="nb"' in fp and js.headers.get("content-type", "").startswith("text/javascript")
      and "X-Partial" in js.text and "3000" in js.text and "typing()" in js.text and "/login" in js.text
      and "<main data-live>" not in tr_full and "<main data-live>" not in tl_old, pr.text[:200])

vcs3 = auth.session(vw.cookies.get(auth.COOKIE))["csrf"]
_kite_due = pages.kite_attention_due
pages.kite_attention_due = lambda data, now: True   # ── KITE_ATTN_HOURS_20261218 ── the hour gate is TC-MONSRV-0174
fp = vw.get("/").text
att_before = f'action="/alerts/{eid_live}/ack"' in fp
ack_r = vw.post(f"/alerts/{eid_live}/ack", data={"csrf": vcs3, "note": ""}, headers={"referer": f"{BASE}/"})
fp2 = vw.get("/").text
empty = pages.fleet_page({"role": "viewer", "csrf": "x", "username": "u"}, [], {}, {}, t0, today)
check("TC-MONSRV-0085 Needs attention: an unacknowledged critical with Got it (CSRF form) — acking from the Fleet "
      "page returns to the Fleet page and the item goes; an offline machine and a Kite not logged in are listed with "
      "Open (its machine page); nothing to show → no strip",
      "NEEDS ATTENTION" in fp and att_before and "live boom" in fp and ack_r.status_code == 303 and ack_r.headers["location"] == "/"
      and f'action="/alerts/{eid_live}/ack"' not in fp2 and "Downey</b> — offline" in fp and 'href="/machine/KEY-DOWN"' in fp
      and "Kite not logged in; it cannot take trades" in fp and "NEEDS ATTENTION" not in empty, (att_before, ack_r.headers))
pages.kite_attention_due = _kite_due

# ── KITE_ATTN_HOURS_20261218 ── the Kite item waits for 08:30 IST on a trading day
import app_fleet   # noqa: E402


def _ist_ts(day, hm):
    return _dt.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=store.IST).timestamp()


def _kite_page(day, hm, td):
    now_k = _ist_ts(day, hm)
    data = {"totals": {"gross": 0}, "rows": [], "broker": {"logged_in": False, "trade_ready": False, "checked_at": now_k}}
    if td is not None:
        data["trading_day"] = td
    dv = {"key": "K", "label": "Kilo", "enabled": 1, "relay": 1, "last_seen": now_k}
    html = pages.fleet_page({"role": "viewer", "csrf": "x", "username": "u"}, [dv],
                            {"K": {"day": day, "ts": now_k, "market_open": 0, "data": data}}, {}, now_k, day)
    att = app_fleet.facts({"username": "u", "role": "viewer"}, [dv],
                          {"K": {"day": day, "ts": now_k, "market_open": 0, "data": data}}, {}, now_k, day)["attention"]
    return ("Kite not logged in; it cannot take trades" in html, any(a["kind"] == "KITE" for a in att),
            "Kite: NOT logged in" in html)


k_cases = {"Fri 04:30": _kite_page("2026-12-18", "04:30", True), "Fri 08:29": _kite_page("2026-12-18", "08:29", True),
           "Fri 08:30": _kite_page("2026-12-18", "08:30", True), "Fri 14:00": _kite_page("2026-12-18", "14:00", True),
           "Sat 10:00": _kite_page("2026-12-19", "10:00", None), "Sat 10:00 app says yes": _kite_page("2026-12-19", "10:00", True),
           "holiday 10:00": _kite_page("2026-12-25", "10:00", False), "Fri 10:00 old app": _kite_page("2026-12-18", "10:00", None)}
check("TC-MONSRV-0174 Kite not logged in is on Needs attention (website and app) only from 08:30 IST on a trading day: "
      "not at 04:30 or 08:29, yes at 08:30 and 14:00; not on a holiday the app's calendar names; an app too old to say "
      "→ Monday to Friday; the machine card's Kite chip still shows NOT logged in at any hour",
      [k_cases[k][:2] for k in k_cases] == [(False, False), (False, False), (True, True), (True, True), (False, False),
                                            (True, True), (False, False), (True, True)]
      and all(v[2] for v in k_cases.values()), k_cases)

U = {"role": "viewer", "csrf": "x", "username": "u"}
dv_ok = {"key": "A", "label": "Alpha", "enabled": 1, "relay": 1, "last_seen": t0}
dv_bad = {"key": "B", "label": "Bravo", "enabled": 1, "relay": 1, "last_seen": t0 - 2000}
mk = lambda g: {"day": today, "ts": t0, "market_open": 1, "data": {"totals": {"gross": g}, "rows": [  # noqa: E731
    {"codename": "Icarus", "state": "FLAT", "gross": g, "closed_trades": 1}]}}
order_page = pages.fleet_page(U, [dv_ok, dv_bad], {"A": mk(9000), "B": mk(100)}, {}, t0, today)
mx = order_page[order_page.index('class="mx"'):]
check("TC-MONSRV-0086 machines × strategies: a column per strategy traded today (IDLE left out), each cell its MTM in a "
      "profit/loss shade with ● while in a trade and its trades; a Fleet row per strategy; machines with a problem "
      "first; on a phone the same as machine rows with strategy chips",
      "<th>Icarus</th>" in fp and "<th>Velvet</th>" in fp and "<th>Timberwolf</th>" not in fp
      and re.search(r'<td class="h-p3">(<a class="cx" data-live-nav href="[^"]*" title="[^"]*">)?\+₹3,100 <span class="live-dot">●</span>', fp)   # FLEET_STRAT_DETAIL_20261221: the box is a link when the row has a strategy id
      and re.search(r'<td class="h-n1">(<a class="cx" data-live-nav href="[^"]*" title="[^"]*">)?−₹600<small>1 tr</small>', fp)
      and "mach.</small>" in fp and 'class="mlist"' in fp and 'class="mrow"' in fp
      and mx.index("Bravo") < mx.index("Alpha"), fp[fp.find('class="mx"'):fp.find('class="mx"') + 300])

mp = vw.get("/machine/KEY-LIVE").text
mpa = ad.get("/machine/KEY-LIVE").text
anon2 = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
check("TC-MONSRV-0087 machine page: its numbers and day line, strategies, open positions (not the stale leg), today's "
      "events; no Pause / channel / Remove for anyone (── FLEET_ADMIN_IN_LICENSE_20261130 ──: License Admin); an unknown machine is 404; it needs a login",
      "Livia" in mp and "STRATEGIES TODAY" in mp and "Icarus" in mp and "NIFTY OPEN CE" in mp and "NIFTY STALE PE" not in mp
      and "live boom" in mp and "<svg" in mp and "Pause sending" not in mp and "Remove from fleet" not in mp
      and "Pause sending" not in mpa and "Remove from fleet" not in mpa and "Stop sending to" not in mpa
      and vw.get("/machine/NOPE").status_code == 404 and anon2.get("/machine/KEY-LIVE").status_code == 303, mp[:300])

pages_all = [vw.get(u).text for u in ("/", "/machine/KEY-LIVE", "/alerts?days=7", f"/trades?from={today}&to={today}",
                                      f"/timeline?day={today}", "/day")] + [anon2.get("/login").text]
check("TC-MONSRV-0088 no inline style attribute and no inline script on any page (the CSP would drop them): colours "
      "are classes, the only script is /static/app.js",
      all(' style="' not in t and "<script>" not in t for t in pages_all),
      [i for i, t in enumerate(pages_all) if ' style="' in t or "<script>" in t])

# ── the app's Arcade theme (FLEET_PORTAL_ARCADE_20261127, TD-128) ──
APP_CSS = (HERE.parent / "frontend" / "src" / "index.css").read_text()
arc = APP_CSS[APP_CSS.index(':root[data-theme="arcade"] {'):]
arc = arc[:arc.index("}")]
css_p = httpx.get(f"{BASE}/static/app.css").text
fo = httpx.get(f"{BASE}/static/fonts/orbitron.woff2")
fs = httpx.get(f"{BASE}/static/fonts/space-grotesk.woff2")
fbad = httpx.get(f"{BASE}/static/fonts/nope.woff2")
app_fonts = HERE.parent / "frontend" / "src" / "fonts"
tokens = ["#0b0621", "#160c3a", "#1d1148", "#3b2a6e", "#f2e9ff", "#cdbff0", "#a493d6", "#39ff8c", "#ff4d6d", "#ff3cac", "#ffd23f"]
check("TC-MONSRV-0089 the portal wears the app's Arcade theme: its colour tokens (violet page and cards, magenta "
      "primary, neon-green profit, hot-pink loss, yellow warning), the magenta grid horizon, Orbitron headings and "
      "Space Grotesk text — the fonts byte-for-byte the app's, served by the portal (CSP font-src 'self')",
      all(t in arc for t in tokens) and all(t in css_p for t in tokens) and "Orbitron" in css_p and "Space Grotesk" in css_p
      and "rgba(255,60,172,.22) 1px" in css_p and fo.status_code == 200 and fo.headers["content-type"] == "font/woff2"
      and fo.content == (app_fonts / "orbitron-latin-wght-normal.woff2").read_bytes()
      and fs.content == (app_fonts / "space-grotesk-latin-wght-normal.woff2").read_bytes() and fbad.status_code == 404
      and "font-src 'self'" in httpx.get(f"{BASE}/login").headers.get("content-security-policy", ""),
      [t for t in tokens if t not in css_p])

# ── versioned assets (FLEET_ASSET_VERSION_20261127, TD-129) ──
import hashlib as _hl   # noqa: E402
pg90 = vw.get("/").text
css_v = re.search(r'href="/static/app\.css\?v=([0-9a-f]{10})"', pg90)
js_v = re.search(r'src="/static/app\.js\?v=([0-9a-f]{10})"', pg90)
c_new = httpx.get(f"{BASE}/static/app.css?v={css_v.group(1)}") if css_v else None
c_old = httpx.get(f"{BASE}/static/app.css?v=0000000000")
j_new = httpx.get(f"{BASE}/static/app.js?v={js_v.group(1)}") if js_v else None
_keep_css = pages.CSS
pages.CSS = pages.CSS + "/* changed */"
changed = pages._ver(pages.CSS) != css_v.group(1) if css_v else False
pages.CSS = _keep_css
check("TC-MONSRV-0090 the page asks for app.css / app.js by a fingerprint of their content: a deploy that changes the "
      "look or the script is fetched at once; the current version may be cached for a year, any other for a minute",
      css_v and js_v and css_v.group(1) == _hl.sha256(c_new.text.encode()).hexdigest()[:10]
      and js_v.group(1) == _hl.sha256(j_new.text.encode()).hexdigest()[:10]
      and "immutable" in c_new.headers.get("cache-control", "") and "immutable" in j_new.headers.get("cache-control", "")
      and c_old.headers.get("cache-control") == "max-age=60" and changed,
      (css_v and css_v.group(1), c_new and c_new.headers.get("cache-control"), c_old.headers.get("cache-control")))

# ── NO_PREAPPROVE_20261128 (DEF-121): rows pre-approved before the change are undone at start-up ──
pa_db = TMP / "preapproved.db"
_kp = store.DB_PATH
store.DB_PATH = pa_db
store.init_db()
with store.conn() as c:
    c.execute("INSERT INTO devices (key, label, membership) VALUES ('K-NEVER', 'Never reported', 'in')")
    c.execute("INSERT INTO devices (key, label, membership, last_seen) VALUES ('K-KARTHIK', 'Joined by pre-approval', 'in', 1795000000)")
    c.execute("INSERT INTO devices (key, label, membership, first_seen, last_seen) VALUES ('K-ADDED', 'Added by Anbu', 'in', 1794000000, 1795000000)")
store.init_db()
rows = {r["key"]: r for r in store.devices(include_all=True)}
store.init_db()
again = {r["key"]: (r["membership"], r["first_seen"]) for r in store.devices(include_all=True)}
store.upsert_device({"key": "K-ADDED", "label": "Added by Anbu"}, "M", "12.0.30", "", "E", 0, 1796000000)
kept_first = store.device("K-ADDED")["first_seen"]
store.DB_PATH = _kp
check("TC-MONSRV-0091 start-up undoes pre-approval (DEF-121): a never-reported placeholder is dropped; a machine that "
      "joined only through it goes back to 'Waiting for approval'; a machine Anbu added stays in; running it again "
      "changes nothing; a later report keeps the first-seen time",
      "K-NEVER" not in rows and rows["K-KARTHIK"]["membership"] == "pending" and rows["K-KARTHIK"]["first_seen"] == 1795000000
      and rows["K-ADDED"]["membership"] == "in" and again == {k: (r["membership"], r["first_seen"]) for k, r in rows.items()}
      and kept_first == 1794000000, {k: (r["membership"], r["first_seen"]) for k, r in rows.items()})

# ── FLEET_ADMIN_IN_LICENSE_20261130 (TD-136): the portal has no admin controls; License Admin does them through the internal API ──
acs92 = auth.session(ad.cookies.get(auth.COOKIE))["csrf"]
routes92 = [ad.post(f"/devices/KEY-LIVE/{a}", data={"csrf": acs92, a: "0"}).status_code for a in ("enabled", "relay", "membership")]
pages92 = [ad.get(u).text for u in ("/", "/machine/KEY-LIVE", "/alerts?days=7", f"/trades?from={today}&to={today}",
                                    f"/timeline?day={today}", "/day")]
two = api.post("/internal/fleet/KEY-LIVE", headers=IH, json={"relay": 0, "enabled": 0})
bad = api.post("/internal/fleet/KEY-LIVE", headers=IH, json={"relay": "yes"})
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-SILENT', 'Never ran', 'STANDARD', 'HW-S', 0)")
unrep = api.post("/internal/fleet/KEY-SILENT", headers=IH, json={"relay": 0})
off = api.post("/internal/fleet/KEY-LIVE", headers=IH, json={"relay": 0})
on = api.post("/internal/fleet/KEY-LIVE", headers=IH, json={"relay": 1})
with store.conn() as c:
    acts = [r[0] for r in c.execute("SELECT action FROM audit WHERE detail='KEY-LIVE' ORDER BY id DESC LIMIT 2")]
check("TC-MONSRV-0092 the portal has no admin controls, even for an admin: no /devices routes, no form posting to them, "
      "no approval list; License Admin's internal API takes ONE change per call (membership / relay / enabled), "
      "refuses a machine that never reported, and audits each change (TD-136)",
      all(c in (404, 405) for c in routes92) and all('action="/devices/' not in t and "Waiting for approval" not in t for t in pages92)
      and two.status_code == 400 and bad.status_code == 400 and unrep.status_code == 409
      and off.status_code == 200 and off.json()["fleet"]["relay"] == 0 and on.json()["fleet"]["relay"] == 1
      and acts == ["relay_on", "relay_off"], (routes92, two.text, bad.text, unrep.text, acts))

# ── FLEET_OUTDATED_WIDE_20261130 (TD-138): a machine on an old version shows an "Update" tag; the latest comes from the release ──
import http.server   # noqa: E402
_vers = {"/gh.json": b'{"version": "12.0.34", "platforms": {}}', "/min": b'{"min_version": "12.0.33"}'}


class _VH(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = _vers.get(self.path)
        self.send_response(200 if body else 404)
        self.end_headers()
        self.wfile.write(body or b"")

    def log_message(self, *a):
        pass


_vs = http.server.HTTPServer(("127.0.0.1", 0), _VH)
threading.Thread(target=_vs.serve_forever, daemon=True).start()
_vb = f"http://127.0.0.1:{_vs.server_port}"
_orig_urls, _orig_mv = server.LATEST_URLS, server._min_version
server.LATEST_URLS = [f"{_vb}/gh.json", f"{_vb}/min"]
server._latest_cache.update(at=0.0, v=None, ok=False)
both = server._min_version(5000.0)
_vers["/gh.json"] = b'{"version": "12.0.35"}'
cached = server._min_version(5030.0)          # within a minute: still the cached number (MIN_VER_GUARD_20261219)
fresh = server._min_version(5061.0)           # after a minute: read again
server.LATEST_URLS = [f"{_vb}/missing", f"{_vb}/min"]
server._latest_cache.update(at=0.0, v=None, ok=False)
only_min = server._min_version(5000.0)
server.LATEST_URLS = [f"{_vb}/missing"]
kept = server._min_version(5100.0)            # a failed read keeps the last good number
server._latest_cache.update(at=0.0, v=None, ok=False)
unknown = server._min_version(5000.0)
server.LATEST_URLS = _orig_urls
lv = store.device("KEY-LIVE")["app_version"]
server._min_version = lambda now=None: "999.0.0"
old_fleet, old_mach = ad.get("/").text, ad.get("/machine/KEY-LIVE").text
server._min_version = lambda now=None: lv
cur_fleet, cur_mach = ad.get("/").text, ad.get("/machine/KEY-LIVE").text
server._min_version = lambda now=None: None
none_fleet = ad.get("/").text
server._min_version = _orig_mv
cmp93 = [pages.out_of_date(a, b) for a, b in (("12.0.32", "12.0.33"), ("12.0.33", "12.0.33"), ("12.0.34", "12.0.33"),
                                              ("12.0", "12.0.1"), ("12.0.9", "12.0.10"), ("v12.1", "12.0.99"),
                                              (None, "12.0.1"), ("12.0.1", None), ("junk", "12.0.1"))]
n_in = len(store.devices())
check("TC-MONSRV-0093 a machine on an older app version than the latest release shows an amber 'Update available · v<latest>' tag on the "
      "fleet (desktop and phone rows) and on its own page, and 'Machines online' counts how many are out of date; a "
      "machine on the latest shows none; when the latest cannot be read nothing is marked; the latest is the higher of "
      "the release manifest and the licence server's min_version, read at most once a minute, keeping the last good one",
      both == "12.0.34" and cached == "12.0.34" and fresh == "12.0.35" and only_min == "12.0.33" and kept == "12.0.33"
      and unknown is None
      and old_fleet.count("Update available · v999.0.0") >= 2 and "Update available · v999.0.0" in old_mach   # ── REMOTE_UPDATE_20261216 ──
      and "out of date" in old_fleet
      and f"{n_in} out of date" in old_fleet
      and "Update available" not in cur_fleet + cur_mach and "out of date" not in cur_fleet
      and "Update available" not in none_fleet and "out of date" not in none_fleet
      and cmp93 == [True, False, False, True, True, False, False, False, False],
      (both, cached, fresh, only_min, kept, unknown, lv, n_in, cmp93))

# ── FLEET_OUTDATED_WIDE_20261130 (TD-139): the page fills wide screens and scales up on big ones ──
css94 = ad.get(re.search(r'href="(/static/app\.css[^"]*)"', ad.get("/").text).group(1)).text
zooms = re.findall(r"@media \(min-width:(\d+)px\)\{html\{zoom:([\d.]+)\}\}", css94)
check("TC-MONSRV-0094 the portal fills the screen at any width (no max-width on the page body) and big screens scale "
      "everything up in steps (1800 / 2200 / 2800 / 3400 px wide), so a 13-inch laptop and a 23 to 43-inch screen "
      "both look full; the tablet and phone layouts below 1100 / 700 px are unchanged",
      not re.search(r"main\{[^}]*max-width", css94)
      and [(int(w), float(z)) for w, z in zooms] == [(1800, 1.1), (2200, 1.25), (2800, 1.5), (3400, 1.8)]
      and "@media (max-width:1100px)" in css94 and "@media (max-width:700px)" in css94, zooms)

# ── SUPPORT_DOOR_20261214 (TD-176 piece 6): the support door on the portal ──────────────────────────
import support as SUP   # noqa: E402
import subprocess as _sp   # noqa: E402


def ingest2(key, mid, **extra):
    b = {"key": key, "machine_id": mid, "app_version": "12.0.70", "epoch": "E9", "events": [], **extra}
    return api.post("/api/v1/ingest", json=b)


sup_csrf = auth.session(admin.cookies.get(auth.COOKIE))["csrf"]
viewer = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)   # ravi was logged out above
viewer.post("/login", data={"username": "ravi", "password": "viewer-pass-123", "code": code(sec_v, 30)})
v_csrf = auth.session(viewer.cookies.get(auth.COOKIE))["csrf"]
r95 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "logs", "day": "2026-12-10", "errors": "1",
                                                        "grep": "GTT", "tail": "50"})
page95 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
carried = ingest2("KEY-RAVI", "HW-RAVI").json()
other = ingest2("KEY-ANBU", "HW-ANBU").json()
q95 = (carried.get("support") or [{}])[0]
check("TC-MONSRV-0095 an admin's request waits on the portal ('waiting for the machine') and rides out in THAT machine's next "
      "ingest reply, signed with its licence key; another machine's reply carries nothing",
      r95.status_code == 303 and r95.headers["location"].endswith("/support?tab=logs") and "waiting for the machine" in page95
      and len(carried.get("support") or []) == 1 and q95["kind"] == "logs"
      and q95["args"] == {"day": "2026-12-10", "errors": True, "grep": "GTT", "tail": 50} and q95["by"] == "anbu"
      and q95["sig"] == SUP.sign("KEY-RAVI", q95["id"], "logs", q95["exp"], q95["args"])
      and q95["exp"] - time.time() > 500 and "support" not in other, (r95.status_code, carried, other))

ans = {"id": q95["id"], "ok": True, "ts": time.time(), "kind": "logs",
       "data": {"file": "2026-12-10.log", "total_lines": 5, "matched": 2, "tail": 50, "truncated": False,
                "lines": ["[09:16:02] [IC][ERROR] GTT failed: margin <script>", "[09:16:03] GTT retry ok"]}}
a1 = ingest2("KEY-RAVI", "HW-RAVI", support_results=[ans]).json()
page96 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
a2 = ingest2("KEY-RAVI", "HW-RAVI", support_results=[dict(ans, data={"lines": ["LATER"]})]).json()
page96b = admin.get("/machine/KEY-RAVI/support?tab=logs").text
with store.conn() as c:
    au96 = [dict(r) for r in c.execute("SELECT action, username, detail FROM audit WHERE detail LIKE 'KEY-RAVI logs%' ORDER BY id")]
check("TC-MONSRV-0096 the machine's answer in its next POST is stored once and shown (error lines in red, HTML escaped); "
      "the ask and the answer are on the audit trail with the admin's name; a second answer for the same id is ignored",
      "support" not in a1 and "GTT failed: margin &lt;script&gt;" in page96 and '<b class="bad">[09:16:02]' in page96
      and "2 of 5 lines" in page96 and "LATER" not in page96b
      and [x["action"] for x in au96] == ["support_ask", "support_result"] and all(x["username"] == "anbu" for x in au96)
      and "logs 2026-12-10 · errors · grep GTT → ok" in au96[1]["detail"], (a1, au96, page96[:300]))

vp = viewer.get("/machine/KEY-RAVI/support?tab=actions").text
v1 = viewer.post("/machine/KEY-RAVI/support/ask", data={"csrf": v_csrf, "kind": "logs"})
v2 = viewer.post("/machine/KEY-RAVI/support/ask", data={"csrf": v_csrf, "kind": "health"})
pend97 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
check("TC-MONSRV-0097 a viewer sees the Health tab only (no Logs / Settings / Actions / Audit), may run the health check and "
      "nothing else (403)",
      "Run health check" in vp and "tab=actions\"" not in vp and "tab=logs\"" not in vp and v1.status_code == 403
      and v2.status_code == 303 and [q["kind"] for q in pend97] == ["health"] and pend97[0]["by"] == "ravi", (v1.status_code, v2.status_code, pend97))
ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": pend97[0]["id"], "ok": True, "data": {"version": "12.0.70", "uptime_s": 5}}])

s1 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "strategy": "VET_V1",
                                                       "path": "trade_execution_mode", "value": "LIVE"})
s2 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "strategy": "VET_V1",
                                                       "path": "quantity.lots", "value": "two"})
s3 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "strategy": "VET_V1",
                                                       "path": "trade_execution_mode", "value": "LIVE", "confirm": "1"})
s4 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "restart", "confirm": "1"})
s5 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "path": "global.trade_on", "value": "off"})
pend98 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
kinds98 = [(q["kind"], q["args"]) for q in pend98]
check("TC-MONSRV-0098 Actions: a LIVE switch without the confirmation box and a non-number lots value are refused on the "
      "portal (400, the reason shown); a confirmed LIVE switch, a restart and the global trade switch go to the machine",
      s1.status_code == 400 and "confirmation box" in s1.text and s2.status_code == 400 and "whole number" in s2.text
      and s3.status_code == 303 and s4.status_code == 303 and s5.status_code == 303
      and kinds98 == [("set", {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE", "confirm": True}),
                      ("restart", {"confirm": True}), ("set", {"path": "global.trade_on", "value": False})], (s1.status_code, s2.status_code, kinds98))
for q in pend98:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": q["kind"] == "set", "error": "refused: 2 LIVE leg(s) open",
                                                     "data": {"setting": "VET_V1.trade_execution_mode", "before": "PAPER", "after": "LIVE"}}])
page98 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
check("TC-MONSRV-0099 the Actions tab shows each answer: a change as before → after, a refusal in red with the machine's reason",
      "PAPER → <b>LIVE</b>" in page98 and "✗ refused: 2 LIVE leg(s) open" in page98, page98[:400])

old = SUP.create("KEY-RAVI", "health", {}, "anbu", now=time.time() - 700)
pend100 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
page100 = admin.get("/machine/KEY-RAVI/support?tab=health").text
check("TC-MONSRV-0100 a request the machine did not pick up within 10 minutes expires: it is never sent and the page says so",
      old["id"] not in [q["id"] for q in pend100] and SUP.get(old["id"])["status"] == "expired"
      and "did not answer within 10 minutes" in page100, (pend100, SUP.get(old["id"])["status"]))

ingest2("KEY-RAVI", "HW-RAVI", support_on=False)
off_page = admin.get("/machine/KEY-RAVI/support").text
off_fleet = store.fleet_statuses()["KEY-RAVI"]["support_on"]
ingest2("KEY-RAVI", "HW-RAVI", support_on=True)
on_page = admin.get("/machine/KEY-RAVI/support").text
with store.conn() as c:
    sw = [r[0] for r in c.execute("SELECT detail FROM audit WHERE action='support_switch' ORDER BY id")]
check("TC-MONSRV-0101 the machine reports its own Remote-support switch in every POST: OFF shows a warning on the Support page "
      "and on the licence admin's fleet status; each flip is audited once",
      "switched remote support off" in off_page and off_fleet == 0 and "switched remote support off" not in on_page
      and "remote support <b>ON</b>" in on_page and sw == ["KEY-RAVI remote support off", "KEY-RAVI remote support on"], (off_fleet, sw))

noauth = api.get("/api/v1/support/machines")
vtok = viewer.post("/machine/KEY-RAVI/support/token", data={"csrf": v_csrf, "action": "new", "label": "x"})
tpage = admin.post("/machine/KEY-RAVI/support/token", data={"csrf": sup_csrf, "action": "new", "label": "Anbu MacBook"}).text
tok = re.search(r"(sst_[A-Za-z0-9_-]{20,})", tpage).group(1)
H = {"Authorization": f"Bearer {tok}"}
ms = api.get("/api/v1/support/machines", headers=H).json()
ask = api.post("/api/v1/support/KEY-RAVI/ask", json={"kind": "settings", "args": {"strategy": "VET_V1"}}, headers=H).json()
pend102 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
r_before = api.get(f"/api/v1/support/KEY-RAVI/result/{ask['id']}", headers=H).json()
ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": ask["id"], "ok": True, "data": {"strategies": {"VET_V1": {"quantity": {"lots": 2}}}}}])
r_after = api.get(f"/api/v1/support/KEY-RAVI/result/{ask['id']}", headers=H).json()
badask = api.post("/api/v1/support/KEY-RAVI/ask", json={"kind": "set", "args": {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE"}}, headers=H).json()
nomach = api.post("/api/v1/support/KEY-NOPE/ask", json={"kind": "health"}, headers=H).status_code
with store.conn() as c:
    cli_audit = c.execute("SELECT detail FROM audit WHERE action='support_ask' AND detail LIKE '%via Claude / CLI%'").fetchone()[0]
check("TC-MONSRV-0102 a personal admin token (made on the Actions tab, shown once) drives the same door over the API: machines, "
      "ask, result (pending → done); no token → 401; a viewer cannot make one; the LIVE rule holds; the audit says 'via Claude / CLI'",
      noauth.status_code == 401 and vtok.status_code == 403 and tok.startswith("sst_") and "shown once" in tpage
      and [m["key"] for m in ms["machines"]] and any(m["key"] == "KEY-RAVI" and m["support_on"] == 1 for m in ms["machines"])
      and ask["ok"] and [q["id"] for q in pend102] == [ask["id"]] and pend102[0]["by"] == "anbu"
      and r_before["status"] == "pending" and r_after["status"] == "done" and r_after["result"]["data"]["strategies"]["VET_V1"]["quantity"]["lots"] == 2
      and badask["ok"] is False and "confirmation" in badask["error"] and nomach == 404
      and cli_audit.startswith("KEY-RAVI settings VET_V1"), (noauth.status_code, vtok.status_code, ask, r_before.get("status"), badask, nomach))

tid = re.search(r'name="token_id" value="([0-9a-f]{12})"', admin.get("/machine/KEY-RAVI/support?tab=actions").text).group(1)
admin.post("/machine/KEY-RAVI/support/token", data={"csrf": sup_csrf, "action": "revoke", "token_id": tid})
revoked = api.get("/api/v1/support/machines", headers=H).status_code
check("TC-MONSRV-0103 a revoked token is refused at once", revoked == 401, revoked)

# the scalp-support command, end to end (the test plays the machine)
tok2 = re.search(r"(sst_[A-Za-z0-9_-]{20,})", admin.post("/machine/KEY-RAVI/support/token",
                                                          data={"csrf": sup_csrf, "action": "new", "label": "cli"}).text).group(1)
cli = str(HERE.parent / "scalp-support")
env = dict(os.environ, SCALP_SUPPORT_URL=BASE, SCALP_SUPPORT_TOKEN=tok2, HOME=str(TMP))
m_out = _sp.run([sys.executable, cli, "machines"], env=env, capture_output=True, text=True, timeout=30)
p = _sp.Popen([sys.executable, cli, "health", "ravi", "--wait", "20"], env=env, stdout=_sp.PIPE, stderr=_sp.PIPE, text=True)
answered = False
for _ in range(60):
    time.sleep(0.25)
    for q in ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []:
        if q["kind"] == "health" and q["by"] == "anbu":
            ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {
                "version": "12.0.70", "uptime_s": 42, "disk": {"free_gb": 50.0}, "last_errors": ["[09:16] [IC][ERROR] GTT"]}}])
            answered = True
    if answered:
        break
out, err = p.communicate(timeout=40)
bad_cli = _sp.run([sys.executable, cli, "set", "ravi", "VET_V1.trade_execution_mode", "LIVE"], env=env, capture_output=True, text=True, timeout=30)
check("TC-MONSRV-0104 scalp-support: 'machines' lists the fleet; 'health ravi' finds the machine by name, asks, waits for the "
      "answer and prints it; a LIVE switch without --confirm is refused by the portal with the reason",
      m_out.returncode == 0 and "KEY-RAVI" in m_out.stdout and "support on" in m_out.stdout
      and p.returncode == 0 and answered and "version        12.0.70" in out and "uptime_s       42" in out and "GTT" in out
      and bad_cli.returncode == 2 and "confirmation" in bad_cli.stderr, (m_out.stdout[:200], m_out.stderr[:200], out[:300], err[:300], bad_cli.stderr[:200]))

mpage = admin.get("/machine/KEY-RAVI").text
js105 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', mpage).group(1)).text
caddy = (HERE / "Caddyfile").read_text()
deploy = (HERE / "deploy-monitor.command").read_text()
check("TC-MONSRV-0105 the machine page links to Support; the live refresh leaves a half-filled support form alone (.keep); the "
      "droplet takes 4 MB a POST (Caddy and the server) so a log answer fits; support.py reaches the droplet with the deploy script",
      'href="/machine/KEY-RAVI/support">Support →</a>' in mpage and ".keep input" in js105 and "max_size 4MB" in caddy
      and server.MAX_BODY == 4_000_000 and 'FILES="$(ls *.py' in deploy, None)

# ── SUPPORT_REFRESH_FIX_20261215 (DEF-166) ──
logs106 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
js106 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', logs106).group(1)).text
check("TC-MONSRV-0106 the Logs form starts with Lines = 400, and the live refresh counts a field as typing only when its "
      "value differs from its default (DEF-166: the Logs tab never refreshed, so an answer looked like 'waiting' until a reload)",
      'name="tail"' in logs106 and 'selected>' in logs106 and "n[i].value!==n[i].defaultValue" in js106
      and "k[j].checked!==k[j].defaultChecked" in js106 and "if(n[i].value)return true" not in js106, None)

# ── SUPPORT_UX_20261215 (TD-221): a Support menu, one answer at a time, simple Logs, readable Settings, named audit ──
from datetime import datetime as _dt, timedelta as _td   # noqa: E402
fleet107 = admin.get("/").text
home107 = admin.get("/support").text
vhome107 = viewer.get("/support").text
anon107 = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False).get("/support")
check("TC-MONSRV-0107 Support is a menu of its own: the top bar links to /support for admins and viewers; the page lists every "
      "machine with its app version, its remote-support switch and its last request, with Open; it needs a login",
      'href="/support"' in fleet107 and "Ravi" in home107 and "Open →" in home107 and "v12.0.70" in home107
      and 'Remote support' in home107 and "✓ health" in home107 and "Ravi" in vhome107
      and anon107.status_code == 303, (home107[:300], anon107.status_code))

go108 = admin.get("/support/go?key=key-ravi&tab=logs")
page108 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
check("TC-MONSRV-0108 the machine picker on a Support page switches machine (keeps the tab); the page links back to Support "
      "and to the machine page",
      go108.status_code == 303 and go108.headers["location"] == "/machine/KEY-RAVI/support?tab=logs"
      and 'name="key"' in page108 and 'value="KEY-RAVI" selected' in page108 and "← Support" in page108
      and 'href="/machine/KEY-RAVI">machine page →' in page108, go108.headers.get("location"))

yday = (_dt.now(store.IST).date() - _td(days=1)).isoformat()
q1 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "logs", "show": "errors"})
q2 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "logs", "day": "yesterday", "show": "errors"})
q3 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "logs", "day": "", "show": "all", "grep": "",
                                                       "from": "09:15", "to": "09:30", "tail": "1000"})
pend110 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
args110 = [q["args"] for q in pend110]
for q in pend110:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"file": "x.log", "lines": [], "total_lines": 0, "matched": 0}}])
check("TC-MONSRV-0110 the Logs tab is simple: quick buttons (errors today, errors yesterday, market open, list days) and a form with a "
      "day list, All / Errors only, an optional pattern, a time window and a line count — each maps to the machine's request",
      q1.status_code == q2.status_code == q3.status_code == 303 and 'name="day"' in page108 and "Yesterday" in page108
      and "Errors today" in page108 and "List log days" in page108 and 'name="tail"' in page108
      and args110 == [{"errors": True}, {"day": yday, "errors": True}, {"from": "09:15", "to": "09:30", "tail": 1000}], args110)

page109 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
check("TC-MONSRV-0109 only the newest request is shown in full; the earlier ones fold away under 'Earlier requests (n)', "
      "one line each, so the page no longer grows into a long list",
      page109.count("Earlier requests (") == 1 and page109.index('class="rbox"') < page109.index('class="hist"')
      and 'class="hitem"' in page109, page109.count("Earlier requests ("))

s111 = admin.get("/machine/KEY-RAVI/support?tab=settings").text
pend111 = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
auto = [q for q in pend111 if q["kind"] == "settings"]
sdata = {"version": "12.0.70", "ui_level": "standard", "support_on": True, "entitlements": {"max_lots": 5, "live_trading": False, "strategies": ["VET_V1", "TMA_V2"]},
         "global_config": {"trade_on": True}, "app_settings": {"theme": "arcade"}, "mode_key": "trade_execution_mode",
         "mode_values": ["OFF", "PAPER", "LIVE", "PAPER_LIVE"], "lots_paths": {"VET_V1": ["quantity.lots"], "TMA_V2": ["s1.main.lots"]},
         "strategies": {"VET_V1": {"trade_execution_mode": "PAPER", "quantity": {"lots": 2}, "exits": {"sl": 100, "tp": 80}},
                        "TMA_V2": {"trade_execution_mode": "PAPER", "cut_neg_mtm_eod": False, "s1": {"main": {"lots": 1}}},
                        "BB_V1": {"trade_execution_mode": "OFF", "lots": 1}}}
for q in auto:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata}])
s111b = admin.get("/machine/KEY-RAVI/support?tab=settings&s=VET_V1").text   # SUPPORT_RAIL_20261215: one strategy at a time
pend111b = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
chg = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "strategy": "VET_V1", "path": "quantity.lots", "value": "3"})
pend111c = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
for q in pend111c:
    if q["kind"] == "set":
        ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"setting": "VET_V1.quantity.lots", "before": 2, "after": 3}}])
s111c = admin.get("/machine/KEY-RAVI/support?tab=settings").text
pend111d = ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []
check("TC-MONSRV-0111 Settings tab: opening it reads the machine's settings by itself ('Reading the settings…'); the answer "
      "shows one card per strategy with its codename, laid out as the app's Settings page (SUPPORT_ONE2ONE_20261215: the app's mode "
      "toggle, lots box, nothing the app's page does not show); the global trading switch with Turn off; a fresh copy is not re-read; "
      "a change goes out as a set request and lands on the Settings tab, and after its answer the settings are read again",
      "Reading the settings" in s111 and len(auto) == 1 and auto[0]["by"] == "anbu"
      and "VET_V1 · Velvet" in s111b and 'name="f.trade_execution_mode" value="PAPER" checked' in s111b and 'name="f.quantity.lots" value="2"' in s111b
      and "Other settings in the file" not in s111b and "Trading switch" in s111b and "Turn off" in s111b
      and "App settings (1)" in s111b and not [q for q in pend111b if q["kind"] == "settings"]
      and chg.status_code == 303 and chg.headers["location"].endswith("tab=settings")
      and [q["kind"] for q in pend111c] == ["set"] and "2 → <b>3</b>" in s111c
      and [q["kind"] for q in pend111d] == ["settings"], (len(auto), chg.headers.get("location"), [q["kind"] for q in pend111d]))
for q in pend111d:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata}])

aud112 = admin.get("/machine/KEY-RAVI/support?tab=audit").text
check("TC-MONSRV-0112 the Audit tab names the machine, not its licence key, and says what happened in words (asked / answered)",
      "KEY-RAVI" not in aud112.split("<table>", 1)[1] and "<td>asked</td>" in aud112 and "<td>answered</td>" in aud112
      and "WHO DID WHAT" in aud112, None)

js113 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', aud112).group(1)).text
check("TC-MONSRV-0113 a log answer opens scrolled to its newest lines (app.js scrolls pre.log[data-tail] to the bottom after each render)",
      "data-tail" in js113 and "scrollTop=p[i].scrollHeight" in js113, None)


# ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) 0115, 0119, 0123: the page's own words changed (group titles, a help text, the line under a name); what is checked is the same
# ── SUPPORT_UX2_20261215 (TD-222): licensed strategies only, the app's field names, sections that stay open, Day that stays ──
s114 = admin.get("/machine/KEY-RAVI/support?tab=settings&s=VET_V1").text
s115 = admin.get("/machine/KEY-RAVI/support?tab=settings&s=TMA_V2").text   # SUPPORT_RAIL_20261215
check("TC-MONSRV-0114 the Settings tab shows only the strategies the licence names (the app's own rule: no list → all); the "
      "other strategy files on the machine are named in one line, not shown as cards",
      "VET_V1 · Velvet" in s114 and "TMA_V2 · Timberwolf" in s114 and "BB_V1 · Bobbin" not in s114
      and "1 other strategy file on the machine is not in this licence and is not shown: BB_V1." in s114, None)

check("TC-MONSRV-0115 settings are named as in the app's Settings page (cut_neg_mtm_eod → 'At end of day, daily', s1.main.lots → "
      "'Spread 1 · main leg · Lots'; SUPPORT_ONE2ONE_20261215: a key the app's page does not show is not drawn at all), and a "
      "yes/no shows as the app's words; the label table comes from scripts/gen_support_labels.py and is current",
      "At end of day, daily" in s115 and 'class="mtitle">Mode and size<' in s115 and "Exits · Stop loss" not in s114
      and 'name="f.cut_neg_mtm_eod"' in s115 and '<option value="false" selected>Carry all overnight</option>' in s115
      and _sp.run([sys.executable, os.path.join(HERE, "..", "scripts", "gen_support_labels.py"), "--check"],
                  capture_output=True, text=True).returncode == 0, None)

js116 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', s114).group(1)).text
check("TC-MONSRV-0116 the live refresh keeps every opened section open (details keyed by data-k, re-opened after each render) "
      "and holds off while a drop-down (Day, Show, Lines, Mode, the machine picker) is away from its default — so 'All "
      "settings' no longer folds while you read it and Day no longer jumps back to Today",
      'class="mir keep"' in s114
      and "details[open][data-k]" in js116 and "el.open=true" in js116 and ".keep select" in js116
      and "defaultSelected" in js116, None)


# ── SUPPORT_UX3_20261215 (DEF-169, DEF-168 second look): the Settings tab is never re-read on a timer, a re-read after a change keeps the cards on screen; the Logs form keeps the last read ──
chg117 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "set", "strategy": "VET_V1", "path": "quantity.lots", "value": "4"})
for q in ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []:
    if q["kind"] == "set":
        ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"setting": "VET_V1.quantity.lots", "before": 3, "after": 4}}])
s117 = admin.get("/machine/KEY-RAVI/support?tab=settings").text
pend117 = [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]
s117b = admin.get("/machine/KEY-RAVI/support?tab=settings").text
pend117b = [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]
for q in pend117:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata}])
s117c = admin.get("/machine/KEY-RAVI/support?tab=settings").text
check("TC-MONSRV-0117 after a change the settings are read again, but the cards you are looking at stay on screen with a "
      "'reading again' note until the fresh answer lands (no flip to 'Reading…', so an open section is not lost); the re-read "
      "is asked once (a later ingest re-sends the same one), and a copy is never re-read on a timer",
      chg117.status_code == 303 and "VET_V1 · Velvet" in s117 and "reading the settings again" in s117 and "3 → <b>4</b>" in s117
      and len(pend117) == 1 and {q["id"] for q in pend117b} <= {q["id"] for q in pend117} and "reading the settings again" in s117b
      and "reading the settings again" not in s117c and "VET_V1 · Velvet" in s117c, (len(pend117), len(pend117b)))

q118 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "logs", "day": "yesterday", "show": "errors",
                                                         "grep": "VET", "from": "09:15", "to": "09:30", "tail": "1000"})
l118 = admin.get("/machine/KEY-RAVI/support?tab=logs").text
for q in ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"file": "x.log", "lines": [], "total_lines": 0, "matched": 0}}])
check("TC-MONSRV-0118 the Logs form keeps the last read as its defaults (day, errors only, pattern, time window, lines), so "
      "the live refresh leaves them and the next read starts from them",
      q118.status_code == 303 and f'<option value="{yday}" selected>' in l118 and '<option value="errors" selected>' in l118
      and 'name="grep" value="VET"' in l118 and 'name="from" type="time" step="60" value="09:15"' in l118
      and 'name="to" type="time" step="60" value="09:30"' in l118 and '<option value="1000" selected>' in l118, None)

# ── SUPPORT_MIRROR_20261215 (TD-224): the Settings tab mirrors the app's Settings page; every field editable, one Save per strategy ──
admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "settings"})   # Read again; the answer carries an Ionic too
_leg = lambda i, a, o: {"id": f"L{i}", "action": a, "opt_type": o, "lots": 10, "premium_max": 60, "sl_val": 100, "sl_mode": "pct", "tp_val": 50, "tp_mode": "pct"}
sdata2 = dict(sdata, entitlements={"max_lots": 50, "live_trading": True, "strategies": ["VET_V1", "TMA_V2", "IC_V4"]},
              strategies=dict(sdata["strategies"], IC_V4={"trade_execution_mode": "PAPER", "entry_time": "09:18", "exit_mode": "NEXT_OPEN",
                                                          "legs": [_leg(1, "SELL", "CE"), _leg(2, "SELL", "PE"), _leg(3, "BUY", "CE"), _leg(4, "BUY", "PE")]}))
for q in [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata2}])
s119 = admin.get("/machine/KEY-RAVI/support?tab=settings&s=IC_V4").text
ic119 = s119[s119.index('name="strategy" value="IC_V4"'):]   # the Ionic card and what follows it
check("TC-MONSRV-0119 the Settings tab lays a strategy out as the app's Settings page does: the same groups in order (Mode and size, "
      "Entry and exit, Adjustment after a stop, Sizes and orders), the same labels and helper texts, a legs table with sides, every value filled in; the "
      "schema is generated from Settings.jsx and is current",
      ic119.index('class="mtitle">Mode and size<') < ic119.index('class="mtitle">Entry and exit<') < ic119.index('class="mtitle">Adjustment after a stop<')
      < ic119.index('class="mtitle">Sizes and orders<')
      and "<b>Entry Time</b>" in s119 and "All four options are traded at this time, once a day." in s119
      and '<td class="sell">S·CE</td>' in s119 and 'name="f.legs.0.lots" value="10"' in s119 and "<th>Prem ≤ ₹</th>" in s119
      and 'name="f.entry_time" value="09:18"' in s119 and '<option value="NEXT_OPEN" selected>' in s119 and 'class="mir keep"' in s119
      and _sp.run([sys.executable, os.path.join(HERE, "..", "scripts", "gen_support_schema.py"), "--check"],
                  capture_output=True, text=True).returncode == 0, None)

sv120 = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "VET_V1", "f.trade_execution_mode": "PAPER",
                                                           "t.trade_execution_mode": "str", "f.quantity.lots": "2", "t.quantity.lots": "int",
                                                           "f.exits.sl": "120", "t.exits.sl": "int", "f.eod_square": "true", "t.eod_square": "bool",
                                                           "f.dte_lot_mult": '{"0": 0, "4+": 2}', "t.dte_lot_mult": "json"})
pend120 = [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "set"]
args120 = sorted(((q["args"]["path"], q["args"]["value"], q["args"].get("vtype")) for q in pend120))
check("TC-MONSRV-0120 Save changes sends only what differs from the machine's last answer, one typed set request per field "
      "(unchanged mode and lots are not sent; a number, a new yes/no and a DTE table as JSON are)",
      sv120.status_code == 303 and args120 == [("dte_lot_mult", {"0": 0, "4+": 2}, "json"), ("eod_square", True, "bool"), ("exits.sl", 120, "int")],
      (sv120.status_code, args120))
for q in pend120:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"setting": f"VET_V1.{q['args']['path']}", "before": None, "after": q["args"]["value"]}}])
s120 = admin.get("/machine/KEY-RAVI/support?tab=settings").text
pend120b = [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]
for q in pend120b:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata}])
check("TC-MONSRV-0121 after the machine confirms, the changes are listed on the Settings tab and the settings are read again",
      "VET_V1.exits.sl" in s120 and "VET_V1.eod_square" in s120 and "VET_V1.dte_lot_mult" in s120 and "reading the settings again" in s120
      and len(pend120b) == 1, len(pend120b))

sv122 = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "VET_V1", "f.quantity.lots": "2", "t.quantity.lots": "int"})
sv122b = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "VET_V1", "f.trade_execution_mode": "LIVE", "t.trade_execution_mode": "str"})
sv122c = viewer.post("/machine/KEY-RAVI/support/save", data={"csrf": v_csrf, "strategy": "VET_V1", "f.quantity.lots": "3", "t.quantity.lots": "int"})
check("TC-MONSRV-0122 Save with nothing changed says so (400); a LIVE mode without the confirm box is refused with the reason; "
      "a viewer cannot save (403)",
      sv122.status_code == 400 and "Nothing changed." in sv122.text and sv122b.status_code == 400 and "confirmation box" in sv122b.text
      and sv122c.status_code == 403, (sv122.status_code, sv122b.status_code, sv122c.status_code))

# ── SUPPORT_RAIL_20261215: the app's Settings rail — one strategy at a time ──
server._ingest_hits.pop("KEY-RAVI", None)   # the suite's ingests are far past the per-minute limit by now
admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "settings"})   # the Ionic answer again (0121 answered with sdata)
for q in [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata2}])
s123 = admin.get("/machine/KEY-RAVI/support?tab=settings").text
rail123 = s123[s123.index('<nav class="srail">'): s123.index("</nav>", s123.index('<nav class="srail">'))]
names123 = re.findall(r'<span class="nm">([^<]*)</span>', rail123)
s123v = admin.get("/machine/KEY-RAVI/support?tab=settings&s=VET_V1").text
check("TC-MONSRV-0123 the Settings tab has the app's rail on the left (the licensed strategies in the app's order, each with its "
      "name, id · codename · mode and a mode dot) and ONE strategy's settings on the right: by default the first in rail order that is "
      "not OFF, else ?s=<id>; the rail row of the shown strategy is marked; the header is the app's (id chip, name, sub, mode chip)",
      names123 == ["Iron Condor V4", "TMA V2", "VET V1"] and 'class="sr on" data-sid="IC_V4" href="/machine/KEY-RAVI/support?tab=settings&s=IC_V4"' in rail123
      and "IC_V4 · Icefield · PAPER" in rail123 and '<span class="dot paper"></span>' in rail123
      and 'name="strategy" value="IC_V4"' in s123 and 'name="strategy" value="VET_V1"' not in s123
      and 'name="strategy" value="VET_V1"' in s123v and 'name="strategy" value="IC_V4"' not in s123v
      and '<span class="idchip">VET_V1</span><b class="nm">VET V1</b><span class="muted small">NIFTY 5m trend · Velvet</span>' in s123v
      and '<span class="modechip paper">PAPER</span>' in s123v, (names123, rail123[:300]))
server._ingest_hits.pop("KEY-RAVI", None)
admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "settings"})
sdata3 = dict(sdata2, strategies=dict(sdata2["strategies"], VET_V1=dict(sdata2["strategies"]["VET_V1"], trade_execution_mode="OFF"),
                                       TMA_V2=dict(sdata2["strategies"]["TMA_V2"], trade_execution_mode="OFF")))
for q in [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "settings"]:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": sdata3}])
s124 = admin.get("/machine/KEY-RAVI/support?tab=settings").text
s124v = admin.get("/machine/KEY-RAVI/support?tab=settings&s=VET_V1").text
sv124 = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "VET_V1", "f.quantity.lots": "4", "t.quantity.lots": "int"})
check("TC-MONSRV-0124 two or more switched-off strategies fold into an Others group (n switched off) that opens when the shown "
      "strategy is inside it, as the app's rail does; Save comes back to the same strategy",
      '<details class="others" data-k="others"><summary><span class="nm">Others</span><span class="sub">2 switched off</span>' in s124
      and '<details class="others" data-k="others" open>' in s124v and '<span class="dot off"></span>' in s124v
      and sv124.status_code == 303 and sv124.headers["location"].endswith("tab=settings&s=VET_V1"), (sv124.status_code, sv124.headers.get("location")))

# ── SUPPORT_RAIL_FIX_20261215 (DEF-170): the rail sticks only in the two-column layout ──
css125 = httpx.get(f"{BASE}/static/app.css").text
check("TC-MONSRV-0125 the Settings rail is sticky only beside the settings (min-width 901px); in the one-column layout it scrolls "
      "with the page instead of sitting over the strategy's fields",
      "@media(min-width:901px){.srail{position:sticky;top:62px}}" in css125 and "gap:4px;position:sticky" not in css125, None)

# ── SUPPORT_ONE2ONE_20261215 (DEF-171): the Settings tab is the app's Settings page, field for field ──
import html as _html      # noqa: E402
import importlib.util as _ilu      # noqa: E402
_gs = _ilu.spec_from_file_location("gen_support_schema", os.path.join(HERE, "..", "scripts", "gen_support_schema.py"))
_g = _ilu.module_from_spec(_gs)
_gs.loader.exec_module(_g)
_jsx = open(os.path.join(HERE, "..", "frontend", "src", "pages", "Settings.jsx"), encoding="utf-8").read()
_sch = _g.extract(_jsx)
_lab = lambda sid: [it["label"] for g in _sch[sid] for it in g["items"] if it["kind"] == "field"]
_page_labels = lambda s, sid: [_html.unescape(x) for x in re.findall(r'<div class="ml"><b>(.*?)</b>', s[s.index(f'name="strategy" value="{sid}"'):s.index("</form>", s.index(f'name="strategy" value="{sid}"'))])]
s126 = admin.get("/machine/KEY-RAVI/support?tab=settings&s=IC_V4").text
s126b = admin.get("/machine/KEY-RAVI/support?tab=settings&s=TMA_V2").text
ic126 = s126[s126.index('name="strategy" value="IC_V4"'):]
_hid = re.search(r'<div class="mfield ind" data-when=\'([^\']*)\' hidden><div class="ml"><b>Exit Time</b>', ic126)
js126 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', s126).group(1)).text
check("TC-MONSRV-0126 one strategy on the Settings tab shows exactly the fields the app's Settings page shows, in the app's order "
      "(Ionic: 25 of the page's 26 Field tags — the Icarus-only Exit Time is not drawn; Timberwolf: 14 since the expiry-day gap row, TMA2_EXPIRY_GAP_20261227), nothing else — no 'Other "
      "settings in the file' fold; the app's yes/no boxes (Margin Guard, Adjust on Stop, Close Hedges When Flat) sit in their "
      "groups; Mode is the app's segmented toggle; a field the app hides (legacy Exit Time while Exit Mode is NEXT_OPEN) is hidden "
      "with its rule on data-when; a field the app greys out (Delay (s) while Adjust on Stop is off) is disabled with its rule on "
      "data-dis (a disabled field is not posted, so Save leaves it as it is); app.js re-judges both rules on every change",
      _page_labels(s126, "IC_V4") == _lab("IC_V4") and len(_lab("IC_V4")) == 25 and _page_labels(s126b, "TMA_V2") == _lab("TMA_V2") and len(_lab("TMA_V2")) == 14
      and "Other settings in the file" not in s126 and "Other settings in the file" not in s126b
      and 'name="f.margin_guard"' in ic126 and 'name="f.adjust_on_sl"' in ic126 and 'name="f.hedge_close_when_flat"' in ic126
      and '<label class="segb PAPER"><input type="radio" name="f.trade_execution_mode" value="PAPER" checked>' in ic126
      and _hid is not None and _json.loads(_html.unescape(_hid.group(1))) == [["exit_mode", "ne", "NEXT_OPEN", "NEXT_OPEN"]]
      and 'name="f.adjust_delay_s" value="60" min="0" disabled>' in ic126 and "data-dis='[[&quot;adjust_on_sl&quot;, &quot;falsy&quot;]]'" in ic126
      and "data-when" in js126 and "data-dis" in js126 and "data-multi" in js126 and "conds()" in js126,
      (_page_labels(s126, "IC_V4"), _lab("IC_V4"), _page_labels(s126b, "TMA_V2"), bool(_hid)))

_bad1 = re.sub(r'(<Field label="Entry Time"[^>]*>\s*)<Input', r"\1<Foo", _jsx, count=1)
_bad2 = _jsx.replace("{!!scalpConfig.ema_gate?.enabled && (<>", "{weird() && (<>", 1)
def _fails(src):
    try:
        _g.extract(src)
        return ""
    except SystemExit as ex:
        return str(ex)
check("TC-MONSRV-0127 the schema generator refuses to leave the portal short of the app: a Field it cannot bind to a control, or a "
      "show/hide condition it cannot read around fields, stops the run with the field named (so a Settings page change that the "
      "portal would not mirror fails the build instead of passing silently); --check on the committed schema passes",
      "cannot bind the field 'Entry Time'" in _fails(_bad1) and "cannot read the condition" in _fails(_bad2) and _fails(_jsx) == "", (_fails(_bad1), _fails(_bad2)))

_eod = re.findall(r'<div class="mfield[^"]*" data-when=\'[^\']*\'( hidden)?><div class="ml"><b>At end of day, daily</b>', s126b)
_multi = pages._ctl({"ctl": "multi", "path": "entry_conditions", "options": [["COND1", "COND1"], ["COND2", "COND2"]]}, {"entry_conditions": ["COND2"]})
check("TC-MONSRV-0128 either/or fields follow the app: Timberwolf's 'At end of day, daily' exists twice (Positional drop-down / Intraday "
      "sentence) and exactly one is hidden for the file's trade_mode; the trend-rule boxes are disabled while Trend rules is off; "
      "a pick-many control (Entry Conditions) is one button per option behind a JSON field, and the server judges or / lt / eq "
      "rules as the page does",
      len(_eod) == 2 and _eod.count(" hidden") == 1 and "data-dis='[[&quot;trend_rules.enabled&quot;, &quot;falsy&quot;]]'" in s126b
      and 'data-opt="COND2" checked' in _multi and 'data-opt="COND1">' in _multi and 'value="[&quot;COND2&quot;]"' in _multi
      and pages._cond_ok({"a": 0, "b": {"enabled": True}}, [["or", [[["a", "truthy"]], [["b.enabled", "truthy"]]]]])
      and not pages._cond_ok({"lots": 1}, [["lots", "ge", 2]]) and pages._cond_ok({}, [["exit_mode", "eq", "NEXT_OPEN", "NEXT_OPEN"]])
      and not pages._cond_ok({"x": "SELL"}, [["x", "ne", "SELL"]]), (_eod, _multi[:200]))

css129 = httpx.get(f"{BASE}/static/app.css").text
check("TC-MONSRV-0129 the rail's per-strategy accent colours are stylesheet rules (.sr[data-sid=…]{--ac:…}), not inline styles — "
      "the portal's CSP (style-src 'self') blocked style=\"--ac:…\", so every rail row drew the same colour (DEF-172)",
      ".sr[data-sid=IC_V4]{--ac:" in css129 and ".sr[data-sid=TMA_V2]{--ac:" in css129 and 'data-sid="IC_V4"' in s126 and 'style="--ac' not in s126, None)

# ── SUPPORT_SAVE_ERR_20261215 (DEF-173): a refused Save stays on the strategy that was being saved, on a page address that lives ──
sv130 = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "IC_V4", "f.trade_execution_mode": "LIVE", "t.trade_execution_mode": "str"})
js130 = admin.get(re.search(r'src="(/static/app\.js[^"]*)"', sv130.text).group(1)).text
sv130b = admin.post("/machine/KEY-RAVI/support/save", data={"csrf": sup_csrf, "strategy": "IC_V4", "f.trade_execution_mode": "LIVE", "t.trade_execution_mode": "str", "confirm": "1"})
pend130 = [q for q in (ingest2("KEY-RAVI", "HW-RAVI").json().get("support") or []) if q["kind"] == "set" and q["args"].get("strategy") == "IC_V4"]
check("TC-MONSRV-0130 a Save the portal refuses (LIVE without the confirm box) comes back with the reason on the SAME strategy "
      "(Ionic stays picked in the rail and shown), and the page names its real address (#pgurl) so app.js puts it in the "
      "address bar and refreshes from it instead of GETting /support/save (no 'Reconnecting…'); the same Save with the "
      "confirm box ticked goes to the machine as a confirmed LIVE set",
      sv130.status_code == 400 and "confirmation box" in sv130.text and 'name="strategy" value="IC_V4"' in sv130.text
      and 'class="sr on" data-sid="IC_V4"' in sv130.text and 'id="pgurl" data-url="/machine/KEY-RAVI/support?tab=settings&amp;s=IC_V4"' in sv130.text
      and "function purl()" in js130 and "history.replaceState(null,'',pu)" in js130 and "fetch(purl()," in js130
      and sv130b.status_code == 303 and [(q["args"]["strategy"], q["args"]["value"], q["args"]["confirm"]) for q in pend130] == [("IC_V4", "LIVE", True)],
      (sv130.status_code, [(q["args"]) for q in pend130]))
for q in pend130:
    ingest2("KEY-RAVI", "HW-RAVI", support_results=[{"id": q["id"], "ok": True, "data": {"setting": "IC_V4.trade_execution_mode", "before": "PAPER", "after": "LIVE"}}])

# ── PORTAL_ROLE_20261215 (TD-229): viewer ↔ admin in place, from the License Admin page's Make admin / Make viewer ──
ck131 = viewer.cookies.get(auth.COOKIE)
r131a = api.post("/internal/users/ravi/make_admin", headers=IH)
role_live = (auth.session(ck131) or {}).get("role")
lst131 = [x for x in api.get("/internal/users", headers=IH).json()["users"] if x["username"] == "ravi"][0]["role"]
r131b = api.post("/internal/users/ravi/make_viewer", headers=IH)
role_back = (auth.session(ck131) or {}).get("role")
r131c = api.post("/internal/users/nobody131/make_admin", headers=IH)
with store.conn() as c:
    aud131 = [r["detail"] for r in c.execute("SELECT detail FROM audit WHERE action='role' ORDER BY ts")]
    admins131 = [r["username"] for r in c.execute("SELECT username FROM users WHERE role='admin' AND disabled=0 ORDER BY username")]
for a in admins131[1:]:
    accounts.set_role(a, "viewer", "test")
last131 = api.post(f"/internal/users/{admins131[0]}/make_viewer", headers=IH)
still131 = auth.get_user(admins131[0])["role"]
for a in admins131[1:]:
    accounts.set_role(a, "admin", "test")
check("TC-MONSRV-0131 Make admin / Make viewer change a portal account's role in place: the user's live session sees the "
      "new role at once (no new password or authenticator), the list shows it, each change is audited; an unknown user → "
      "404; demoting the last active admin is refused (400) and nothing changes",
      r131a.status_code == 200 and role_live == "admin" and lst131 == "admin" and r131b.status_code == 200
      and role_back == "viewer" and r131c.status_code == 404 and aud131[-2:] == ["ravi → admin", "ravi → viewer"]
      and len(admins131) >= 1 and last131.status_code == 400 and "last active admin" in last131.text and still131 == "admin",
      (r131a.text, role_live, lst131, r131b.text, role_back, r131c.status_code, aud131[-2:], admins131, last131.text, still131))


# ── VPS_ONBOARD_20261215 ── (TD-231) License Admin's onboarding run asks a new machine through the support door
r132a = api.post("/internal/support/KEY-RAVI", json={"kind": "set", "args": {}}, headers={"X-Internal-Token": "wrong" * 8})
r132b = api.post("/internal/support/KEY-NOPE", json={"kind": "set", "args": {"strategy": "IC_V4", "path": "trade_execution_mode",
                                                                         "value": "PAPER"}}, headers=IH)
r132c = api.post("/internal/support/KEY-RAVI", json={"kind": "logs", "args": {}}, headers=IH)
store.set_membership("KEY-RAVI", "in")
r132d = api.post("/internal/support/KEY-RAVI", json={"kind": "set", "args": {"strategy": "IC_V4", "path": "trade_execution_mode",
                                                                         "value": "LIVE"}}, headers=IH)
r132e = api.post("/internal/support/KEY-RAVI", json={"kind": "set", "args": {"strategy": "IC_V4", "path": "trade_execution_mode",
                                                                         "value": "PAPER"}, "by": "x"}, headers=IH)
rid132 = (r132e.json().get("request") or {}).get("id", "")
g132a = api.get(f"/internal/support/KEY-RAVI/{rid132}", headers=IH).json()["request"]
import support as _sup132   # noqa: E402
_sup132.store_results("KEY-RAVI", [{"id": rid132, "ok": True, "data": {"ok": 1}}])
g132b = api.get(f"/internal/support/KEY-RAVI/{rid132}", headers=IH).json()["request"]
g132c = api.get("/internal/support/KEY-ANBU/" + rid132, headers=IH)
aud132 = [r["detail"] for r in store.audit_for("KEY-RAVI")]
check("TC-MONSRV-0132 the onboarding door: only with the internal token (403 otherwise); only for a machine that has reported "
      "(400); only set / restart / health / settings (logs → 400); a LIVE switch without confirm is refused as on the portal; "
      "a set becomes a pending request by 'onboarding' via license-admin, audited, and reads back done with the machine's "
      "answer; another machine's key cannot read it (404)",
      r132a.status_code == 403 and r132b.status_code == 400 and r132c.status_code == 400 and r132d.status_code == 400
      and "confirm" in r132d.text and r132e.status_code == 200 and g132a["status"] == "pending" and g132a["by"] == "onboarding"
      and g132a["via"] == "license-admin" and g132b["status"] == "done" and g132b["result"]["ok"] is True
      and g132c.status_code == 404 and any("set IC_V4.trade_execution_mode = 'PAPER'" in a for a in aud132),
      (r132a.status_code, r132b.text, r132c.text, r132d.text, r132e.text, g132a, g132b, g132c.status_code, aud132[-3:]))


# ── FLEET_DAY_RANGE_20261215 ── (TD-239, DEF-180) Day summary for a period; Trades in entry order
dev("RGA", "Range A", False, time.time())
dev("RGB", "Range B", False, time.time())
with store.conn() as c:
    c.execute("UPDATE devices SET membership='in' WHERE key IN ('RGA', 'RGB')")
    for k, d, tot, rows in [
            ("RGA", "2026-10-05", {"realised": 1000, "charges": 100, "closed_trades": 2},
             [{"id": "IC_V4", "codename": "Icefield", "realised": 1000, "closed_trades": 2}]),
            ("RGA", "2026-10-06", {"realised": -400, "charges": 50, "closed_trades": 1},
             [{"id": "IC_V4", "codename": "Icefield", "realised": -400, "closed_trades": 1},
              {"id": "VET_V1", "codename": "Velvet", "state": "IDLE", "realised": 0, "closed_trades": 0}]),
            ("RGA", "2026-10-08", {"realised": 300, "charges": 20, "closed_trades": 1},
             [{"id": "VET_V1", "codename": "Velvet", "realised": 300, "closed_trades": 1}]),
            ("RGB", "2026-10-06", {"realised": 2000, "charges": 200, "closed_trades": 3},
             [{"id": "IC_V4", "codename": "Icefield", "realised": 2000, "closed_trades": 3}]),
            ("RGA", "2026-10-09", {"realised": 5000, "charges": 1, "closed_trades": 9}, [])]:
        c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES (?,?,?,?,?)",
                  (k, d, time.time(), _json.dumps(tot), _json.dumps(rows)))
rg = admin.get("/day?from=2026-10-05&to=2026-10-08")
rg_rev = admin.get("/day?from=2026-10-08&to=2026-10-05")
rg_one = admin.get("/day?day=2026-10-06")
rg_long = admin.get("/day?from=2020-01-01&to=2026-10-08")
cardA = rg.text[rg.text.find("<h3>Range A</h3>"):rg.text.find("<h3>Range B</h3>")]
check("TC-MONSRV-0133 Day summary for a period (From / To): booked, charges and net after charges added up over "
      "the days for the fleet, each machine (with its strategies) and one row per day newest first linking to that "
      "day; a day outside the period is left out; From after To is swapped; one day still shows open legs; a span "
      "past a year is cut to 366 days",
      rg.status_code == 200 and "Fleet booked (LIVE)" in rg.text and "+₹2,900" in rg.text and "+₹2,530" in rg.text
      and "2026-10-05 to 2026-10-08" in rg.text and "3 day(s) with a summary" in rg.text
      and "3 day(s) reported" in cardA and "<b>Icefield</b></td><td class=\"r\">3</td>" in cardA and "+₹600" in cardA
      and "<b>Velvet</b>" in cardA and "+₹5,000" not in rg.text
      and rg.text.find('href="/day?day=2026-10-08"') < rg.text.find('href="/day?day=2026-10-06"')
      < rg.text.find('href="/day?day=2026-10-05"') and "BY DAY" in rg.text
      and rg_rev.text.count("+₹2,900") == rg.text.count("+₹2,900")
      and rg_one.status_code == 200 and "Open P&amp;L (not booked)" in rg_one.text and "BY DAY" not in rg_one.text
      and 'name="from" value="2026-10-06"' in rg_one.text and 'name="to" value="2026-10-06"' in rg_one.text
      and "2025-10-08 to 2026-10-08" in rg_long.text,
      (rg.status_code, rg.text[-2500:], rg_long.text[:200]))

E0 = 1789000000   # a fixed epoch: legs entered at E0 + n minutes
with store.conn() as c:
    c.execute("INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) "
              "VALUES ('ORD', 'Order Mac', 'STANDARD', ?, ?, 'E', 0, 'in')", (time.time(), time.time()))
store.store_snapshot("ORD", {"day": store.ist_day(E0), "totals": {}, "rows": [], "legs": [
    {"id": "L1", "strategy_id": "VET_V1", "symbol": "A1", "entry_ts": E0, "exit_ts": E0 + 9000, "net": -1},
    {"id": "L2", "strategy_id": "IC_V4", "symbol": "B1", "entry_ts": E0 + 600, "exit_ts": E0 + 1200, "net": 2},
    {"id": "L3", "strategy_id": "IC_V4", "symbol": "B2", "entry_ts": E0 + 600, "open": True},
    {"id": "L4", "strategy_id": "TMA_V2", "symbol": "C1", "entry_ts": E0 + 300, "exit_ts": E0 + 400, "net": 3},
    {"id": "L5", "strategy_id": "VET_V1", "symbol": "D1", "entry_ts": E0 - 86400, "exit_ts": E0 + 60, "net": 4}]},
    time.time())
od = [r["data"]["symbol"] for r in store.legs(store.ist_day(E0), store.ist_day(E0), "ORD", None)]
tp = admin.get(f"/trades?device=ORD&from={store.ist_day(E0)}&to={store.ist_day(E0)}").text
check("TC-MONSRV-0134 Trades are listed in the order entered, oldest first (the In column; FLEET_DAY_ANALYTICS_20261215, DEF-181), "
      "a trade's legs together with its open legs last; a leg carried from the day before comes first; the page "
      "and the CSV follow the same order",
      od == ["D1", "A1", "C1", "B1", "B2"]
      # ── UI_FLEET_20261225 ── (TD-358) the contract column reads "Bought D1" (was the symbol alone)
      and tp.find(">Bought D1<") < tp.find(">Bought A1<") < tp.find(">Bought C1<") < tp.find(">Bought B1<") < tp.find(">Bought B2<") and tp.find(">Bought D1<") > 0
      and "In the order entered, oldest first" in tp, (od, tp[-1500:]))


# ── FLEET_DAY_MACHINES_20261215 ── (TD-240) Day summary: pick machines (several), none ticked = all
m1 = admin.get("/day?from=2026-10-05&to=2026-10-08&device=RGB")
m2 = admin.get("/day?from=2026-10-05&to=2026-10-08&device=RGA&device=RGB")
m3 = admin.get("/day?day=2026-10-06&device=RGA")
m4 = admin.get("/day?from=2026-10-05&to=2026-10-08&device=NOPE")
check("TC-MONSRV-0135 Day summary machine filter: a tick box per machine; one ticked shows only that machine's card and "
      "totals; several ticked add up those; works for one day too; the ticks stay ticked and the quick picks keep them; "
      "an unknown machine is ignored (all shown)",
      m1.status_code == 200 and "<h3>Range B</h3>" in m1.text and "<h3>Range A</h3>" not in m1.text
      and "+₹2,000" in m1.text and "+₹2,900" not in m1.text and 'value="RGB" checked' in m1.text
      and 'value="RGA" checked' not in m1.text and 'type="checkbox" name="device" value="RGA"' in m1.text
      and "device=RGB" in m1.text[m1.text.find(">Show<"):m1.text.find("</form>", m1.text.find(">Show<"))]
      and "<h3>Range A</h3>" in m2.text and "<h3>Range B</h3>" in m2.text and "+₹2,900" in m2.text
      and 'value="RGA" checked' in m2.text and 'value="RGB" checked' in m2.text
      and m3.status_code == 200 and "<h3>Range A</h3>" in m3.text and "<h3>Range B</h3>" not in m3.text
      and "Open P&amp;L (not booked)" in m3.text and 'value="RGA" checked' in m3.text
      and m4.status_code == 200 and "+₹2,900" in m4.text,
      (m1.text[-2500:], m3.text[:300]))


# ── FLEET_TRADES_MACHINES_20261215 ── (TD-241) Trades: pick machines (several), none ticked = all; the CSV follows the ticks
with store.conn() as c:
    c.execute("INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) "
              "VALUES ('ORD2', 'Order Two', 'STANDARD', ?, ?, 'E', 0, 'in')", (time.time(), time.time()))
store.store_snapshot("ORD2", {"day": store.ist_day(E0), "totals": {}, "rows": [], "legs": [
    {"id": "M1", "strategy_id": "IC_V4", "symbol": "Z9", "entry_ts": E0 + 700, "exit_ts": E0 + 800, "net": 7}]}, time.time())
q136 = f"from={store.ist_day(E0)}&to={store.ist_day(E0)}"
t1 = admin.get(f"/trades?device=ORD2&{q136}").text
t2 = admin.get(f"/trades?device=ORD&device=ORD2&{q136}").text
t3 = admin.get(f"/trades?{q136}").text
c2 = admin.get(f"/trades.csv?device=ORD&device=ORD2&{q136}").text
c1 = admin.get(f"/trades.csv?device=ORD2&{q136}").text
check("TC-MONSRV-0136 Trades machine filter: a tick box per machine; one ticked shows only its legs; two ticked show "
      "both, newest entry first; none ticked shows every machine; the ticks stay ticked and Download CSV carries "
      "every ticked machine; the CSV follows the same machines",
      ">Bought Z9<" in t1 and ">Bought B2<" not in t1 and 'value="ORD2" checked' in t1   # ── UI_FLEET_20261225 ── "Bought Z9" (was "Z9")
       and 'value="ORD" checked' not in t1
      and 'type="checkbox" name="device" value="ORD"' in t1 and "<select name=\"device\">" not in t1
      and t2.find(">Bought B2<") < t2.find(">Bought Z9<") and t2.find(">Bought B2<") > 0 and ">Bought D1<" in t2   # FLEET_DAY_ANALYTICS_20261215: oldest first
      and 'value="ORD" checked' in t2 and 'value="ORD2" checked' in t2 and "device=ORD&device=ORD2" in t2
      and ">Bought Z9<" in t3 and ">Bought B2<" in t3 and 'checked' not in t3[t3.find('<form class="filters"'):t3.find(">Show<")]
      and ",Z9," in c2 and ",B2," in c2 and ",Z9," in c1 and ",B2," not in c1,
      (t2[-1500:], c2[:500]))


# ── FLEET_DAY_ANALYTICS_20261215 ── (TD-242) Day summary analytics tabs for a period + machines; (DEF-181) Trades oldest entry first
import day_analytics as _da   # noqa: E402
from datetime import datetime as _dtm   # noqa: E402


def _ist(s):
    return int(_dtm.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=store.IST).timestamp())


with store.conn() as c:
    for lid, day, ets, xts, net, why in [("A1", "2026-10-05", "2026-10-05 10:00", "2026-10-05 10:30", 500, "TP"),
                                         ("A2", "2026-10-05", "2026-10-05 10:00", "2026-10-05 11:00", -100, "SL"),
                                         ("A3", "2026-10-06", "2026-10-06 14:00", "2026-10-06 14:20", -300, "SL")]:
        d = {"id": lid, "symbol": "S" + lid, "entry_ts": _ist(ets), "exit_ts": _ist(xts), "net": net, "reason": why}
        c.execute("INSERT OR REPLACE INTO legs (device_key, leg_id, strategy_id, day, entry_ts, exit_ts, is_open, data,"
                  " updated_at) VALUES ('RGA', ?, 'IC_V4', ?, ?, ?, 0, ?, ?)",
                  (lid, day, d["entry_ts"], d["exit_ts"], _json.dumps(d), time.time()))
P137 = "/day?from=2026-10-05&to=2026-10-08&device=RGA&view="
v = {k: admin.get(P137 + k).text for k in ("kpis", "equity", "strategies", "exits", "time", "weekly", "monthly", "bogus")}
all_k = admin.get("/day?from=2026-10-05&to=2026-10-08&view=kpis").text
summ = admin.get("/day?from=2026-10-05&to=2026-10-08&device=RGA").text
check("TC-MONSRV-0137 Day summary analytics tabs for a period and the ticked machines: Advanced KPIs by day (net after "
      "charges, win days, best / worst day, profit factor, max drawdown with its days, return ÷ max DD) and by trade "
      "(legs entered together = one trade: trades, win rate, expectancy, win/loss size, largest win / loss, holds); "
      "equity curve + drawdown chart; strategies; exit reasons; time of day + weekday; weekly; monthly; the tabs keep "
      "the filters; an unknown tab is the Summary; no machine ticked = all machines",
      "+₹730" in v["kpis"] and "66.7%" in v["kpis"] and "+₹900" in v["kpis"] and "−₹450" in v["kpis"]
      and "2026-10-05 → 2026-10-06" in v["kpis"] and "2.62" in v["kpis"] and "1.62" in v["kpis"]
      and "50.0%" in v["kpis"] and "+₹50" in v["kpis"] and "+₹400" in v["kpis"] and "−₹300" in v["kpis"]
      and "1.33" in v["kpis"] and "40m" in v["kpis"] and "BY TRADE" in v["kpis"]
      and '<svg class="eqc"' in v["equity"] and "End: <span class=\"pos\">+₹730</span>" in v["equity"]
      and "DRAWDOWN" in v["equity"]
      and "<b>Icefield</b></td><td class=\"r\">3</td><td class=\"r\"><span class=\"pos\">+₹600</span>" in v["strategies"]
      and "<b>Velvet</b>" in v["strategies"] and "+₹100" in v["strategies"]
      and "<b>TP</b></td><td class=\"r\">1</td>" in v["exits"] and "<b>SL</b></td><td class=\"r\">2</td>" in v["exits"]
      and "−₹400" in v["exits"]
      and "10:00–10:59" in v["time"] and "14:00–14:59" in v["time"] and "<b>Mon</b>" in v["time"] and "<b>Tue</b>" in v["time"]
      and "Week of 30 Sep 2026" in v["weekly"] and "+₹730" in v["weekly"] and "<b>Oct 2026</b>" in v["monthly"]
      and "BY DAY" in v["bogus"] and 'class=on>Summary<' in v["bogus"]
      and "view=kpis&device=RGA" in summ and "BY DAY" in summ and "+₹2,530" in all_k,
      ({k: x[-600:] for k, x in v.items() if k in ("kpis", "strategies")}))
check("TC-MONSRV-0138 analytics with no Daily Summary and no trade in the period say so instead of empty tiles",
      "No snapshot or trade in this period" in admin.get("/day?from=2026-09-01&to=2026-09-03&view=kpis").text
      and _da.view_of("x") == "summary" and _da.periods([], "weekly") == [])


# ── FLEET_LEDGER_20261215 ── (TD-244) each machine's trade ledger: stored by trade id, read by the analytics as the app's Analytics
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("INSERT OR REPLACE INTO licenses VALUES ('KEY-LEDG', 'Ledger Mac', 'STANDARD', 'HW-LEDG', 0)")
LR = [{"trade_id": "vet_trades:1", "strategy_id": "VET_V1", "entry_ts": _ist("2026-10-05 10:00"),
       "exit_ts": _ist("2026-10-05 11:00"), "gross": 400, "charges": 20, "net": 380, "reason": "TP", "group_id": "G1"},
      {"trade_id": "vet_trades:2", "strategy_id": "VET_V1", "entry_ts": _ist("2026-10-05 10:00"),
       "exit_ts": _ist("2026-10-05 11:00"), "gross": -100, "charges": 10, "net": -110, "reason": "TP", "group_id": "G1"},
      {"trade_id": "ic4:9", "strategy_id": "IC_V4", "entry_ts": _ist("2026-10-04 15:00"),
       "exit_ts": _ist("2026-10-05 10:00"), "gross": 1000, "charges": 50, "net": 950, "reason": "SC"},
      {"trade_id": "tma2_trades:3", "strategy_id": "TMA_V2", "entry_ts": _ist("2026-10-08 14:00"),
       "exit_ts": _ist("2026-10-12 09:20"), "gross": -400, "charges": 30, "net": -430, "reason": "SL"},
      {"strategy_id": "BAD"}, "junk"]
store.NEW_MACHINES = "approval"
r139a = ingest2("KEY-LEDG", "HW-LEDG", ledger=LR)                 # a new machine waits for approval: nothing kept
store.NEW_MACHINES = "auto"
n139a = len(store.ledger_between("2026-10-01", "2026-10-31", ["KEY-LEDG"]))
with store.conn() as c:
    c.execute("UPDATE devices SET membership='in' WHERE key='KEY-LEDG'")
    c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES ('KEY-LEDG', '2026-10-06', ?,"
              " ?, '[]')", (time.time(), _json.dumps({"realised": 99999, "charges": 1, "closed_trades": 5})))
r139b = ingest2("KEY-LEDG", "HW-LEDG", ledger=LR)
LR[3] = dict(LR[3], gross=-500, net=-530)
r139c = ingest2("KEY-LEDG", "HW-LEDG", ledger=[LR[3]])            # changed on the machine: replaced, not doubled
r139d = ingest2("KEY-LEDG", "HW-LEDG")                            # no ledger: no ledger_acked
got = store.ledger_between("2026-10-05", "2026-10-08", ["KEY-LEDG"])
check("TC-MONSRV-0139 the ingest keeps each machine's trade ledger by trade id: a resend replaces the row, a malformed "
      "row is skipped but counted (ledger_acked = rows read, so the machine stops sending it), a machine not in the "
      "fleet keeps nothing and gets no ledger_acked; rows are found by the day they CLOSED (TD-244; STATEMENT_20261224, DEF-247)",
      r139a.status_code == 200 and "ledger_acked" not in r139a.json() and n139a == 0
      and r139b.json().get("ledger_acked") == 6 and r139c.json().get("ledger_acked") == 1
      and "ledger_acked" not in r139d.json()
      and sorted(g["trade_id"] for g in got) == ["ic4:9", "vet_trades:1", "vet_trades:2"]   # ── STATEMENT_20261224 ── by exit day
      and [g["data"]["net"] for g in store.ledger_between("2026-10-12", "2026-10-12", ["KEY-LEDG"])] == [-530.0]
      and len(store.ledger_between("2026-10-01", "2026-10-31", ["KEY-LEDG"])) == 4
      and "KEY-LEDG" in store.ledger_devices() and "RGA" not in store.ledger_devices(),
      (r139a.json(), r139b.json(), r139c.json(), r139d.json(), got))

P140 = "/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG&view="
k140 = admin.get(P140 + "kpis").text
s140 = admin.get(P140 + "strategies").text
x140 = admin.get(P140 + "exits").text
mix = admin.get("/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG&device=RGA&view=kpis").text
sum140 = admin.get("/day?from=2026-10-05&to=2026-10-08&device=KEY-LEDG").text
rga140 = admin.get("/day?from=2026-10-05&to=2026-10-08&device=RGA&view=kpis").text
check("TC-MONSRV-0140 the analytics tabs read a machine's trade ledger when it sends one, as the app's Analytics: "
      "trades counted on the day they CLOSED (one entered the day before the period is in, one closed after "
      "it is out; STATEMENT_20261224, DEF-247), net = gross − charges, a group's legs are one trade, its Daily Summary is not used there; the note "
      "names the machines on the ledger and those on an older app; the Summary tab and a machine with no ledger are "
      "as before (TD-244)",
      "+₹1,220" in k140 and "+₹1,300" in k140 and "own trade database" in k140 and "Ledger Mac" in k140
      and "on the day it <b>closed</b>" in k140
      and "99,999" not in k140 and ">2<" in k140.split("BY TRADE")[1][:400]
      and "<b>Velvet</b>" in s140 and "<b>Icefield</b>" in s140 and "Timberwolf" not in s140
      and "own trade database" in s140 and "<b>SC</b>" in x140 and "<b>SL</b>" not in x140
      and "Range A: no ledger yet" in mix and "+₹1,950" in mix
      and "99,999" in sum140 and "own trade database" not in sum140
      and "+₹730" in rga140 and "own trade database" not in rga140,
      (k140[-1500:], mix[-800:]))


# ── REMOTE_UPDATE_20261216 (TD-255) update / roll back a VPS from Support → Actions; each machine's version on the fleet ──
lv141 = store.device("KEY-RAVI")["app_version"]
_mv141 = server._min_version
server._min_version = lambda now=None: "999.0.0"
store.store_snapshot("KEY-RAVI", {"rows": [], "totals": {}, "legs": [], "vps": True}, time.time())
fl141 = admin.get("/").text
act142 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
u142 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "update", "confirm": "1", "version": "1.2.3"})
rows142 = SUP.listing("KEY-RAVI", ["update"], limit=5)
b142 = admin.post("/machine/KEY-RAVI/support/ask", data={"csrf": sup_csrf, "kind": "rollback"})
rowsb142 = SUP.listing("KEY-RAVI", ["rollback"], limit=5)
vw142 = viewer.post("/machine/KEY-RAVI/support/ask", data={"csrf": v_csrf, "kind": "update"})
ro142 = SUP.new_token("anbu", "cloud", scope="read")
api142 = api.post("/api/v1/support/KEY-RAVI/ask", json={"kind": "update", "args": {}},
                  headers={"Authorization": f"Bearer {ro142}"})
store.store_snapshot("KEY-RAVI", {"rows": [], "totals": {}, "legs": [], "vps": False}, time.time())
desk142 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
store.store_snapshot("KEY-RAVI", {"rows": [], "totals": {}, "legs": [], "vps": True}, time.time())
server._min_version = lambda now=None: lv141
cur142 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
server._min_version = _mv141
check("TC-MONSRV-0141 the fleet shows each machine's app version in its row, and a machine below Min App Ver an amber "
      "'Update available · v<Min App Ver>' tag that opens its Support → Actions",
      f"v{lv141} · " in fl141 and "Update available · v999.0.0" in fl141
      and '/machine/KEY-RAVI/support?tab=actions"><span class="tag t-warn"' in fl141, fl141[:300])
check("TC-MONSRV-0142 Support → Actions on a VPS: 'UPDATE THE APP' with the running version and Min App Ver, 'Update to "
      "v<Min App Ver> and restart' only when behind, 'Roll back'; a request carries only the confirm tick (the version is the "
      "app's Min App Ver, never the form's); viewers and read-only tokens are refused; a desktop app shows a note, no buttons",
      "UPDATE THE APP" in act142 and "Update to v999.0.0 and restart" in act142 and "Roll back to the previous version" in act142
      and u142.status_code == 303 and u142.headers["location"].endswith("tab=actions#answers")   # ── ACTIONS_ANSWER_20261216 ──
      and rows142 and rows142[0]["args"] == {"confirm": True} and rows142[0]["summary"] == "update to Min App Ver (confirmed)"
      and b142.status_code == 303 and rowsb142 and rowsb142[0]["args"] == {}
      and rowsb142[0]["summary"] == "roll back to the previous version"
      and vw142.status_code == 403 and api142.status_code == 403
      and "desktop app" in desk142 and "Update to v" not in desk142 and "Roll back to the previous" not in desk142
      and "up to date" in cur142 and "Update to v" not in cur142 and "Roll back to the previous version" in cur142,
      (u142.status_code, rows142[:1], rowsb142[:1], vw142.status_code, api142.status_code))
ans143 = {"id": rows142[0]["id"], "ok": True, "ts": time.time(), "kind": "update",
          "data": {"requested": True, "action": "update", "from_version": "12.0.78", "to_version": "12.0.79",
                   "starts_in_s": 8, "open_live_legs": 0}}
ingest2("KEY-RAVI", "HW-RAVI", support_results=[ans143])
pg143 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
check("TC-MONSRV-0143 the machine's answer to an update shows on Support → Actions: 'update v12.0.78 → v12.0.79 asked', "
      "when the updater starts, and that the Fleet page shows the new version when it is back",
      "update v12.0.78 → <b>v12.0.79</b> asked" in pg143 and "the updater starts in 8 s" in pg143, pg143[-2000:])

# ── ACTIONS_ANSWER_20261216 (DEF-193, in FLEET_APP_SUPPORT_20261216) a refused update showed nothing: its answer was drawn below the tokens and Telegram ──
row173 = SUP.create("KEY-RAVI", "update", {}, "anbu")
SUP.store_results("KEY-RAVI", [{"id": row173["id"], "ok": False, "ts": time.time(),
                                "error": "refused: 5 LIVE leg(s) open on this machine; send confirm: true to update anyway"}])
pg173 = admin.get("/machine/KEY-RAVI/support?tab=actions").text
i_rst, i_ans = pg173.find("RESTART THE APP"), pg173.find('<div id="answers">')
i_err = pg173.find("refused: 5 LIVE leg(s) open")
i_tok, i_tg = pg173.find("YOUR SUPPORT TOKENS"), pg173.find("TELEGRAM COMMANDS")
check("TC-MONSRV-0173 Support → Actions shows the machine's answer right under the Update and Restart buttons, above "
      "the tokens and Telegram boxes (DEF-193: a refused update was drawn at the foot of the page and looked like nothing "
      "happened); a refusal for want of the tick says to tick the box beside its button and press it again; a press "
      "lands back on the answers",
      0 < i_rst < i_ans < i_err < i_tok < i_tg
      and "To go ahead anyway, tick the box beside its button and press it again." in pg173[i_ans:i_tok]
      and pages.refusal_hint("set", "send confirm: true") == "" and pages.refusal_hint("restart", "LIVE legs open") == "",
      (i_rst, i_ans, i_err, i_tok, i_tg))

# ── SETTINGS_FRESH_20261216 (DEF-187) the Settings tab re-reads a stale answer: on open after 5 min, and when the
# machine's report shows a mode the answer does not (VET / TMA2 set LIVE in the app); the date when not today ──
def _sf_reset(result_age, mode="PAPER"):
    with store.conn() as c:
        c.execute("DELETE FROM support_requests WHERE device_key='KEY-RAVI' AND kind IN ('settings', 'set')")
    row = SUP.create("KEY-RAVI", "settings", {}, "anbu")
    SUP.store_results("KEY-RAVI", [{"id": row["id"], "ok": True, "kind": "settings", "ts": time.time(),
                                    "data": {"version": "12.0.76", "ui_level": "admin", "global_config": {"trade_on": True},
                                             "mode_key": "trade_execution_mode",
                                             "strategies": {"VET_V1": {"trade_execution_mode": mode}}}}])
    with store.conn() as c:
        c.execute("UPDATE support_requests SET result_at=? WHERE id=?", (time.time() - result_age, row["id"]))
    return row


def _sf_pending():
    return [r for r in SUP.listing("KEY-RAVI", ["settings"], limit=20) if r["status"] == "pending"]


SFP = {"x-partial": "1"}
store.store_snapshot("KEY-RAVI", {"rows": [{"id": "VET_V1", "mode": "PAPER"}], "totals": {}, "legs": []}, time.time() - 3600)
_sf_reset(60)
admin.get("/machine/KEY-RAVI/support?tab=settings")
fresh_open = len(_sf_pending())
_sf_reset(600)
admin.get("/machine/KEY-RAVI/support?tab=settings", headers=SFP)
old_refresh = len(_sf_pending())
admin.get("/machine/KEY-RAVI/support?tab=settings")
old_open = len(_sf_pending())
check("TC-MONSRV-0144 opening Support → Settings re-reads the machine when its answer is over 5 minutes old (not when "
      "fresh, and not on the page's own live refresh)",
      fresh_open == 0 and old_refresh == 0 and old_open == 1, (fresh_open, old_refresh, old_open))

_sf_reset(60)
store.store_snapshot("KEY-RAVI", {"rows": [{"id": "VET_V1", "mode": "LIVE"}], "totals": {}, "legs": []}, time.time())
admin.get("/machine/KEY-RAVI/support?tab=settings", headers=SFP)
drift = len(_sf_pending())
_sf_reset(60, mode="LIVE")
store.store_snapshot("KEY-RAVI", {"rows": [{"id": "VET_V1", "mode": "LIVE"}], "totals": {}, "legs": []}, time.time())
admin.get("/machine/KEY-RAVI/support?tab=settings", headers=SFP)
same = len(_sf_pending())
check("TC-MONSRV-0145 when the machine's report (newer than the settings answer) shows a strategy in another mode — "
      "VET_V1 LIVE, answer PAPER: set in the app — the machine is asked again, even on a live refresh; same mode: not",
      drift == 1 and same == 0 and server._mode_drift(None, None) == [], (drift, same))

r146 = _sf_reset(86400 + 120)
pg146 = admin.get("/machine/KEY-RAVI/support?tab=settings", headers=SFP).text
ra146 = SUP.get(r146["id"])["result_at"]
r146b = _sf_reset(30)
pg146b = admin.get("/machine/KEY-RAVI/support?tab=settings", headers=SFP).text
rb146 = SUP.get(r146b["id"])["result_at"]
check("TC-MONSRV-0146 the Settings answer says 'as of <day> <time> IST' when it is not from today, 'as of <time>' when it is",
      f"as of {pages.dt(ra146)} IST" in pg146 and f"as of {pages.hms(rb146)} IST" in pg146b
      and f"as of {pages.dt(rb146)}" not in pg146b, (pages.dt(ra146), pages.hms(rb146)))

# ── RAIL_LIVE_DOT_20261216 (DEF-188) a LIVE row in the Settings rail stays left-aligned ──
rail147 = pages._rail(["IC_V4", "IC_V2"], {"IC_V4": {"trade_execution_mode": "LIVE"}, "IC_V2": {"trade_execution_mode": "PAPER"}},
                      "IC_V4", "trade_execution_mode", "?tab=settings")
check("TC-MONSRV-0147 the Settings rail's mode dot has its own margin (.sr .dot{margin:0…}), so a LIVE row's dot.live "
      "does not take the top bar's .live{margin-left:auto} and push the dot and name to the right (DEF-188)",
      '<span class="dot live">' in rail147 and ".sr .dot{margin:0;" in pages.CSS and ".live{margin-left:auto" in pages.CSS,
      rail147[:300])

# ── FLEET_WEB_HERO_20261218 ── (TD-296) the Fleet page's top, as the app's: index points, the top, the chart, the picks ──
from datetime import datetime as _dt   # noqa: E402
_ixd = "2020-01-06"
_ix_at = lambda h, mi, sec=0: _dt(2020, 1, 6, h, mi, sec, tzinfo=store.IST).timestamp()   # noqa: E731
_ixs = lambda ix: {"day": _ixd, "totals": {"gross": 1}, "rows": [], "indices": ix}   # noqa: E731
store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25600.0, "prev_close": 25660.0},
                                   "BANKNIFTY": {"ltp": 63500.0, "prev_close": 63581.0}}), _ix_at(10, 0, 5))
store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25610.25, "prev_close": 25660.0}}), _ix_at(10, 0, 50))   # same minute: the last wins
store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25650.0, "prev_close": 25660.0},
                                   "SENSEX": {"ltp": 80100.0, "prev_close": 80000.0},   # ── SENSEX_TICKER_20261230 ── kept as the other two
                                   "MIDCAP": {"ltp": 12000.0, "prev_close": 12000.0}}), _ix_at(10, 1))   # another index: never kept
for _bad in ({"ltp": 0, "prev_close": 25660.0}, {"ltp": True, "prev_close": 25660.0}, {"ltp": "25700", "prev_close": 25660.0},
             {"ltp": 25700.0}, {"ltp": 31000.0, "prev_close": 25660.0}, {"ltp": float("nan"), "prev_close": 25660.0}, "x", None):
    store.store_snapshot("IX-T", _ixs({"NIFTY": _bad}), _ix_at(10, 2))   # a bad reading adds nothing
store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), _ix_at(9, 14))    # before 09:15
store.store_snapshot("IX-T", _ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), _ix_at(15, 31))   # after 15:30
store.store_snapshot("IX-T", dict(_ixs({"NIFTY": {"ltp": 25500.0, "prev_close": 25660.0}}), day="2020-01-03"), _ix_at(10, 3))   # not today
store.store_snapshot("IX-T", {"day": _ixd, "totals": {"gross": 1}, "rows": []}, _ix_at(10, 4))   # an app older than v12.0.97
store.store_snapshot("IX-T", dict(_ixs({"NIFTY": {"ltp": 25700.0, "prev_close": 25660.0}}), error="feed down"), _ix_at(10, 5))
ixser = store.index_series(_ixd)
store.housekeeping()
ixgone = store.index_series(_ixd)
check("TC-MONSRV-0183 the portal keeps NIFTY / BANKNIFTY / SENSEX one point a minute from the machines' reports, 09:15–15:30 IST and "
      "today only, the last report in a minute winning; the ticker is the last point; another index, a zero, non-number "
      "or missing price, a price more than 20% from the previous close, a report from an older app or one that failed "
      "adds nothing; old days are cleared with the MTM points",
      ixser == {"NIFTY": {"path": [(600, 25610.25), (601, 25650.0)], "ltp": 25650.0, "prev_close": 25660.0},
                "BANKNIFTY": {"path": [(600, 63500.0)], "ltp": 63500.0, "prev_close": 63581.0},
                "SENSEX": {"path": [(601, 80100.0)], "ltp": 80100.0, "prev_close": 80000.0}} and ixgone == {},
      (ixser, ixgone))

_hnow = _dt(2027, 1, 15, 11, 0, tzinfo=store.IST).timestamp()
_hday = "2027-01-15"
_hdev = lambda k, lab: {"key": k, "label": lab, "enabled": 1, "relay": 1, "last_seen": _hnow}   # noqa: E731
_hsnap = lambda g, r, u: {"day": _hday, "ts": _hnow, "market_open": 1, "data": {"totals": dict(   # noqa: E731
    {"gross": g, "realised": r, "open_legs": 0}, **({} if u is None else {"unrealised": u})), "rows": []}}
h_devs = [_hdev("K/1 ?", "Ravi <b>"), _hdev("K-2", "Anbu"), _hdev("K-3", "Idle")]
h_snaps = {"K/1 ?": _hsnap(-2000, 3090.5, -5090.5), "K-2": _hsnap(-2791.5, 3000, -5791.5)}
h_ser = {"K/1 ?": [(600, 500.0), (601, 1500.0), (602, -2000.0)], "K-2": [(600, 500.5), (601, 999.0), (602, -2791.5)]}
h_ix = {"NIFTY": {"path": [(600, 25600.0), (601, 25650.0), (602, 25744.5)], "ltp": 25744.5, "prev_close": 25660.0},
        "BANKNIFTY": {"path": [(600, 63500.0), (601, 63700.0), (602, 63816.1)], "ltp": 63816.1, "prev_close": 63581.0}}
hp = lambda picks=None, devs=h_devs, snaps=h_snaps, ser=h_ser, ix=h_ix: pages.fleet_page(   # noqa: E731
    U, devs, snaps, {}, _hnow, _hday, "Telegram", series=ser, indices=ix, picks=picks)
_top = lambda html: html[html.index('<section class="wh"'):html.index("</section>") + 10]   # noqa: E731
_part = lambda html, pid: (re.search(r'data-part="%s"[^>]*>(.*?)</span>' % pid, html) or [None, None])[1]   # noqa: E731
h0 = hp()
h_old = hp(snaps={"K/1 ?": _hsnap(-2000, 3090.5, None), "K-2": _hsnap(-2791.5, 3000, -5791.5)})
h_one = hp(devs=h_devs[1:2], snaps={"K-2": _hsnap(999, 999, 0)}, ser={"K-2": [(600, 500.0), (601, 999.0)]})
h_none = hp(ser={}, ix={})
check("TC-MONSRV-0184 the Fleet page's top is the app's hero for the fleet: the fleet MTM as the big number labelled with "
      "the number of machines, then Closed / Open / From high (the high from the fleet's line), rupees rounded as "
      "elsewhere on the site; the four other figures sit in a strip under it (Alerts waiting opens Alerts); "
      "the five boxes are gone; Closed / Open are left out when they do not add up to the MTM; with one machine at "
      "its high it reads 'At today's high'; with nothing yet the chart says the line starts at the first order",
      '<div class="wh-big" data-testid="fleet-hero-figure"><span class="neg">−₹4,792</span></div>' in h0
      and '<span class="wh-live">LIVE</span>Fleet MTM today · all 3 machines' in h0
      and _part(h0, "closed") == '<small>Closed</small><i class="pos">▲</i><b class="pos">₹6,090</b>'
      and _part(h0, "open") == '<small>Open</small><i class="neg">▼</i><b class="neg">₹10,882</b>'
      and _part(h0, "high") == '<small>From high</small><i class="g">▼</i><b class="g2">₹7,290</b>'
      and re.sub(r"<[^>]+>", " ", _top(h0)[_top(h0).index('data-testid="fleet-hero-strip">') + 31:]).split()[:16]
      == ["Booked", "after", "charges", "+₹6,090", "closed", "trades", "Open", "legs", "0", "across", "the", "fleet",
          "Machines", "online", "3", "/"]
      and '<a class="ws" href="/alerts?unacked=1&amp;days=7"><small>Alerts waiting</small>' in h0   # ── UI_FLEET_20261225 ── was "Alerts to acknowledge"
      and 'class="hero"' not in h0 and "k big" not in h0
      and _part(h_old, "closed") is None and _part(h_old, "open") is None and _part(h_old, "high") is not None
      and "Fleet MTM today · 1 machine<" in h_one and _part(h_one, "high") == "<small>At today's high</small>"
      and "fleet-hero-machines" not in h_one
      and "The day's line starts at the first order." in h_none and "wh-ticks" not in h_none and "<svg class=\"wh-c" not in h_none,
      (_part(h0, "closed"), _part(h0, "open"), _part(h0, "high"), _part(h_one, "high"), _top(h0)[-900:]))
_t0 = _top(h0)
_tk = lambda html, n: re.search(r'<a class="wh-t[^"]*" data-index="%s"[^>]*>.*?</a>' % n, html).group(0)   # noqa: E731
_chip = lambda html, k: re.search(r'<(a|span) class="wh-m[^"]*" data-machine="%s"[^>]*>' % re.escape(pages.e(k)), html).group(0)   # noqa: E731
_txt = lambda h: re.sub(r"<[^>]+>", "", h)   # noqa: E731
h_pick = _top(hp({"m": ["K/1 ?", "K-2"], "ix": ["NIFTY", "BANKNIFTY"]}))
h_noix = _top(hp({"m": [], "ix": []}))
h_noprice = _top(hp(ix={}))
check("TC-MONSRV-0185 the Fleet page's chart, as the app's: at first the fleet's line only, NIFTY dashed on a right-hand % "
      "scale and its ticker pressed, each ticker with its price and % from yesterday's close; a chip per machine in name "
      "order, a machine with no line today not pickable; picked machines add their own lines with their names at the "
      "ends (plain text); each chip and ticker links to the same page with that one choice switched; no index line "
      "when none is picked or no machine sends prices; the chart is drawn wide and narrow (phone)",
      _t0.count('data-line="fleet"') == 2 and 'data-line="m:' not in _t0 and "data-end-label" not in _t0
      and _t0.count('data-overlay="NIFTY"') == 2 and 'data-overlay="BANKNIFTY"' not in _t0
      and 'data-chart="wide"' in _t0 and 'data-chart="nar"' in _t0
      and _txt(_tk(_t0, "NIFTY")) == "NIFTY25,744.50+0.33%" and 'aria-pressed="true" href="/?ix=none"' in _tk(_t0, "NIFTY")
      and _txt(_tk(_t0, "BANKNIFTY")) == "BANKNIFTY63,816.10+0.37%"
      and 'aria-pressed="false" href="/?ix=NIFTY%2CBANKNIFTY"' in _tk(_t0, "BANKNIFTY")
      and [m for m in re.findall(r'data-machine="([^"]+)"', _t0)] == ["K-2", "K-3", "K/1 ?"]
      and _chip(_t0, "K-3").startswith('<span class="wh-m off"')
      and 'href="/?m=K%2F1+%3F"' in _chip(_t0, "K/1 ?") and "<b>Ravi &lt;b&gt;</b>" in _t0
      and h_pick.count('data-line="m:K/1 ?"') == 2 and h_pick.count('data-line="m:K-2"') == 2
      and 'stroke="#FB923C"' in h_pick and 'stroke="#9B8AFB"' in h_pick
      and sorted(re.findall(r'data-end-label="([^"]+)"[^>]*>([^<]*)<', h_pick)) == sorted(
          [("fleet", "Fleet"), ("m:K/1 ?", "Ravi &lt;b&gt;"), ("m:K-2", "Anbu")] * 2)
      and 'aria-pressed="true" href="/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY"' in _chip(h_pick, "K/1 ?")
      and 'href="/?m=K%2F1+%3F&amp;m=K-2&amp;ix=BANKNIFTY"' in _tk(h_pick, "NIFTY")
      and h_pick.count("data-overlay=") == 4
      and "data-overlay" not in h_noix and 'aria-pressed="false" href="/"' in _tk(h_noix, "NIFTY")
      and "data-overlay" not in h_noprice and "wh-ticks" not in h_noprice and h_noprice.count('data-line="fleet"') == 2,
      (_tk(_t0, "NIFTY"), _chip(_t0, "K/1 ?"), _chip(h_pick, "K/1 ?"), re.findall(r'data-end-label="([^"]+)"[^>]*>([^<]*)<', h_pick)))

# ── SENSEX_TICKER_20261230 ── (TD-429) the Sensex beside the other two
_s3 = _top(hp(ix=dict(h_ix, SENSEX={"path": [(600, 73800.0), (602, 73900.5)], "ltp": 73900.5, "prev_close": 73800.0}), picks={"m": [], "ix": ["NIFTY", "SENSEX"]}))
check("TC-MONSRV-0203 a third ticker for the Sensex after NIFTY and BANKNIFTY, with its price and % and a line of its own colour when "
      "it is picked; from machines on an older app, which send none, the two others stand alone",
      re.findall(r'<a class="wh-t[^"]*" data-index="(\w+)"', _s3) == ["NIFTY", "BANKNIFTY", "SENSEX"] and _txt(_tk(_s3, "SENSEX")) == "SENSEX73,900.50+0.14%"
      and _s3.count('data-overlay="SENSEX"') == 2 and pages.INDEX_COLOR["SENSEX"] in _s3 and 'data-index="SENSEX"' not in _t0, _s3[:900])
# ── TWICE_NAMED_20270102 ── (TD-459, DEF-498) the ticker's own number format, which a later helper of the same name had replaced
_s4 = _top(hp(ix={"NIFTY": {"path": [], "ltp": 99999.994, "prev_close": 99000.0}, "BANKNIFTY": {"path": [], "ltp": 100000.0, "prev_close": 100500.0},
                  "SENSEX": {"path": [], "ltp": 1234567.8, "prev_close": 1230000.0}}))
check("TC-MONSRV-0206 an index at 1 lakh or more is shown in the ticker with Indian grouping, as the app shows it (1,00,000.00, not 100,000.00); "
      "just below 1 lakh it is as before",
      [_txt(_tk(_s4, n)) for n in ("NIFTY", "BANKNIFTY", "SENSEX")] == ["NIFTY99,999.99+1.01%", "BANKNIFTY1,00,000.00−0.50%", "SENSEX12,34,567.80+0.37%"],
      [_txt(_tk(_s4, n)) for n in ("NIFTY", "BANKNIFTY", "SENSEX")])

with store.conn() as _c:   # today's NIFTY as the machines' reports would have left it at 10:00–10:02
    for _m, _p in ((600, 25600.0), (601, 25650.0), (602, 25744.5)):
        _c.execute("INSERT OR REPLACE INTO index_points (idx, day, minute, price, prev_close) VALUES (?,?,?,?,?)",
                   ("NIFTY", today, _m, _p, 25660.0))
_keys = [d["key"] for d in store.devices()]
r186 = {q: admin.get("/" + q).text for q in ("", "?ix=none", "?ix=banknifty,nifty", "?m=NOPE&m=" + _keys[0] + "&m=" + _keys[0])}
r186p = admin.get("/?ix=none", headers={"X-Partial": "1"}).text
csp = admin.get("/").headers.get("content-security-policy", "")
check("TC-MONSRV-0186 the chart's choices come from the page address (m = a machine in the fleet, repeatable; ix = the "
      "index lines, 'none' for none; anything else ignored), so the live refresh, which asks for the same address, "
      "keeps them; the index line is read from what the machines sent today; the top writes no inline script or style "
      "(the site's CSP allows neither)",
      pages.hero_picks(None, None, h_devs) == {"m": [], "ix": ["NIFTY"], "x": []}
      and pages.hero_picks(["K-2", "NOPE", "K-2", "K-3"], "none", h_devs) == {"m": ["K-2", "K-3"], "ix": [], "x": []}
      and pages.hero_picks([], " banknifty ,x,NIFTY", h_devs) == {"m": [], "ix": ["NIFTY", "BANKNIFTY"], "x": []}
      and pages.hero_picks([], "", h_devs)["ix"] == []
      and 'data-index="NIFTY" aria-pressed="true"' in r186[""] and 'data-overlay="NIFTY"' in r186[""]
      and 'data-index="NIFTY" aria-pressed="false"' in r186["?ix=none"] and "data-overlay" not in r186["?ix=none"]
      and "data-overlay" not in r186p and 'data-overlay="NIFTY"' in r186["?ix=banknifty,nifty"]
      and r186["?m=NOPE&m=" + _keys[0] + "&m=" + _keys[0]].count("NOPE") == 0
      and all(" style=" not in _top(h) and "<script" not in _top(h) for h in (h0, hp({"m": ["K-2"], "ix": ["NIFTY"]})))
      and "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0],
      ({k: v[v.find('data-index="NIFTY"'):v.find('data-index="NIFTY"') + 60] for k, v in r186.items()}, csp))
# ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the Fleet page on one screen: the top as wide as the table, the feed beside both
_ix187 = lambda html, *marks: [html.index(m) for m in marks]   # noqa: E731
h_att = hp(devs=[dict(h_devs[0], last_seen=_hnow - 4000)] + h_devs[1:])
_o0 = _ix187(h0, '<div class="side fl"><div class="side-l"><section class="wh"', '<div class="wh-row"><div class="wh-big"',
             '<div class="wh-split">', '<div class="wh-ticks">', 'data-testid="fleet-hero-machines"', 'data-chart="wide"',
             'data-testid="fleet-hero-strip"', "MACHINES × STRATEGIES", "LIVE FEED")
_mx = h0[h0.index('<div class="mx">'):h0.index('<div class="legend">')]
_bk = [re.sub(r"<[^>]+>", "", c) for c in re.findall(r'data-col="booked">(.*?)</td>', _mx)]
check("TC-MONSRV-0187 the Fleet page's layout: the top, Needs attention and the machines table share the left column and "
      "the live feed sits beside all of it; in the top the big number, Closed / Open / From high and the tickers are "
      "one row, then the machine chips, the chart across the section (drawn low, 900 × 170) and the strip; no "
      "'Dashed:' note; the table has a 'Booked after charges' column (closed trades minus charges, '—' for a machine "
      "with no report) with the fleet's sum in the last row, and the MTM cell no longer carries it",
      _o0 == sorted(_o0) and "wh-note" not in h0 and "Dashed:" not in h0 and 'viewBox="0 0 900 194"' in h0
      and h_att.index('<section class="wh"') < h_att.index("NEEDS ATTENTION") < h_att.index("MACHINES × STRATEGIES") < h_att.index("LIVE FEED")
      and re.search(r'<th>MTM today</th><th class="bk" title="[^"]+">Booked after charges</th></tr>', _mx) is not None   # FLEET_FEED_SCROLL_20261218: no Today column
      and _bk == ["—", "+₹3,090", "+₹3,000", "+₹6,090"] and "<small>booked" not in _mx
      and "@media (max-width:1100px){.side.fl{grid-template-columns:1fr}" in pages.CSS,   # FLEET_FEED_SCROLL_20261218: the rule also caps the feed
      (_o0, _bk, "NEEDS ATTENTION" in h_att))
# ── FLEET_FEED_SCROLL_20261218 ── (TD-301) no Today column; the live feed scrolls on its own and keeps its place
_heads = re.findall(r"<th[^>]*>(.*?)</th>", _mx)
_rows = re.findall(r'<tr[^>]*>(.*?)</tr>', _mx, re.S)
_feed = h0[h0.index("LIVE FEED"):]
check("TC-MONSRV-0188 the machines table has no Today column (the last column is Booked after charges, every row has "
      "as many cells as the header, no line drawn in the table); the Fleet page's live feed box is as tall as the left "
      "column and its list scrolls on its own with the bar hidden until hovered; on a narrow screen the list is capped "
      "instead; the live refresh puts a scrolled list back where it was",
      _heads[-1] == "Booked after charges" and "Today" not in _heads and "<svg" not in _mx
      and all(len(re.findall(r"<t[dh][ >]", r)) == len(_heads) for r in _rows if "<t" in r)
      and '<div class="feed" data-keep-scroll="feed">' in _feed
      and ".side.fl>.box>.feed{flex:1 1 0;min-height:0;contain:size;overflow-y:auto;scrollbar-width:thin;scrollbar-color:transparent transparent}" in pages.CSS
      and ".side.fl>.box>.feed:hover" in pages.CSS
      and ".side.fl>.box>.feed{contain:none;max-height:480px}" in pages.CSS
      and "ks=kept();m.innerHTML=t;" in pages.APP_JS and "rekeep(ks);" in pages.APP_JS
      and "[data-keep-scroll]" in pages.APP_JS,
      (_heads, [len(re.findall(r"<t[dh][ >]", r)) for r in _rows]))
# ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy's box opens its legs under the machine's row
_xt = lambda h, m: int(_dt(2027, 1, 15, h, m, tzinfo=store.IST).timestamp())   # noqa: E731
_xl = lambda i, sid, sym, short, qty, entry, t, **k: dict(   # noqa: E731
    {"id": f"LIVE:{i}", "strategy_id": sid, "symbol": sym, "short": short, "qty": qty, "entry": entry, "entry_ts": t, "open": True}, **k)
x_legs = [_xl(1, "VET_V1", "NIFTY26D2225550CE", True, 65, 133.05, _xt(9, 20), sl=199.6, tp=66.5),
          _xl(2, "VET_V1", "NIFTY26D2226200CE", False, 65, 3.95, _xt(9, 20)),
          _xl(3, "VET_V1", "NIFTY26D2225900PE", True, 65, 200.6, _xt(9, 16), open=False, exit=294.75, exit_ts=_xt(9, 20), reason="FLIP <b>", gross=-6119.75),
          _xl(4, "IC_V4", "BANKNIFTY26DEC63200PE", True, 30, 100.0, _xt(9, 18), sl=200.0),
          _xl(5, "IC_V4", "NIFTY26O1325000CE", False, 30, 50.0, _xt(9, 18), tp=80.0),
          _xl(6, "IC_V4", "ODD SYMBOL", False, 30, 50.0, _xt(9, 19), sl=40.0, tp=80.0),
          _xl(7, "TSG_V2", "NIFTY26D2225700CE", True, 130, 62.4, _xt(9, 16)),
          _xl(8, "OTHER", "NIFTY26D2225700CE", True, 130, 62.4, _xt(9, 16)),
          _xl(9, "TMA_V2", "NIFTY26D2225450CE", False, 65, 165.7, _xt(10, 21), open=False, exit=145.65, exit_ts=_xt(10, 31), reason="SL", gross=-1303.25)]
x_rows = [{"id": "VET_V1", "codename": "Velvet", "gross": -4459.0, "realised": -6146.0, "unrealised": 1687.0, "open_legs": 2, "closed_trades": 2, "state": "OPEN"},
          {"id": "IC_V4", "codename": "Icefield", "gross": 500.0, "realised": 0.0, "unrealised": 500.0, "open_legs": 3, "closed_trades": 0, "state": "OPEN"},
          {"id": "TSG_V2", "codename": "Tigris 2", "gross": 1495.0, "realised": 0.0, "unrealised": 1495.0, "open_legs": 1, "closed_trades": 0,
           "state": "OPEN", "stop": -7000.0, "target": {"kind": "bank", "at": 7000.0}},
          {"id": "TMA_V2", "codename": "Timberwolf", "gross": -1303.0, "realised": -1303.0, "unrealised": 0.0, "open_legs": 0, "closed_trades": 1, "state": "CLOSED"}]
x_marks = {"LIVE:1": [105.75, 0], "LIVE:2": [2.6, 1], "LIVE:4": [150.0, 0], "LIVE:5": [65.0, 0], "LIVE:6": [39.0, 0], "LIVE:7": [55.1, 0]}
x_snap = {"day": _hday, "ts": _hnow - 2, "market_open": 1,
          "data": {"totals": {"gross": -3767.0, "realised": -7449.0, "unrealised": 3682.0, "open_legs": 6}, "rows": x_rows, "marks": x_marks}}
xd = {r["id"]: pages.strategy_detail("K-2", x_snap, r, x_legs) for r in x_rows}
xd_old = pages.strategy_detail("K-2", {"ts": _hnow, "data": {"rows": x_rows}}, x_rows[0], x_legs)
_xo = lambda sid, i: xd[sid]["open"][i]   # noqa: E731
_wb = lambda **k: pages._whole_bar(dict({"gross": 1495.0}, **k))   # noqa: E731
check("TC-MONSRV-0189 a strategy's detail is read from the machine's own report: each OPEN leg with BUY / SELL, the strike "
      "and expiry read from the symbol (weekly and monthly; an unknown symbol as it is), quantity, entry, the "
      "machine's latest mark (flagged when old), P&L from that mark, its stop and target, and where the price stands "
      "between them (0 = the target, 1 = the stop, also for a bought leg; from the entry when it has a stop only; "
      "clipped at the ends; no bar without a level or a price); today's closed legs with exit, reason and P&L; a leg of "
      "another strategy is not shown. A report without marks (an older app) gives legs with no price",
      (_xo("VET_V1", 0)["side"], _xo("VET_V1", 0)["name"], _xo("VET_V1", 0)["expiry"], _xo("VET_V1", 0)["qty"]) == ("SELL", "NIFTY 25550 CE", "22 Dec", 65)
      and (_xo("VET_V1", 0)["ltp"], _xo("VET_V1", 0)["pnl"], _xo("VET_V1", 0)["sl"], _xo("VET_V1", 0)["tp"]) == (105.75, 1774.5, 199.6, 66.5)
      and _xo("VET_V1", 0)["bar"] == {"pos": 0.2949, "mark": 0.5, "left": "target", "right": "stop", "text": "39.25 pts to target · 93.85 pts to stop"}
      and (_xo("VET_V1", 1)["side"], _xo("VET_V1", 1)["stale"], _xo("VET_V1", 1)["pnl"], _xo("VET_V1", 1)["bar"]) == ("BUY", True, -87.75, None)
      and [(v["name"], v["exit"], v["reason"], v["pnl"]) for v in xd["VET_V1"]["closed"]] == [("NIFTY 25900 PE", 294.75, "FLIP <b>", -6119.75)]
      and (_xo("IC_V4", 0)["name"], _xo("IC_V4", 0)["expiry"]) == ("BANKNIFTY 63200 PE", "Dec")
      and _xo("IC_V4", 0)["bar"] == {"pos": 0.5, "mark": None, "left": "entry", "right": "stop", "text": "50.00 pts to stop"}
      and (_xo("IC_V4", 1)["name"], _xo("IC_V4", 1)["expiry"]) == ("NIFTY 25000 CE", "13 Oct")
      and _xo("IC_V4", 1)["bar"] == {"pos": 0.5, "mark": None, "left": "target", "right": "entry", "text": "15.00 pts to target"}
      and (_xo("IC_V4", 2)["name"], _xo("IC_V4", 2)["expiry"]) == ("ODD SYMBOL", "")
      and (_xo("IC_V4", 2)["bar"]["pos"], _xo("IC_V4", 2)["bar"]["text"]) == (1.0, "at or past the stop")
      and len(xd["TSG_V2"]["open"]) == 1 and xd["TMA_V2"]["open"] == [] and xd["TMA_V2"]["whole"] is None
      and xd["VET_V1"]["prices"] is True and xd["VET_V1"]["asof"] == _hnow - 2
      and xd_old["prices"] is False and [(v["ltp"], v["pnl"], v["bar"]) for v in xd_old["open"]] == [(None, None, None)] * 2
      and pages._leg_bar(100.0, 10.0, 200.0, 50.0)["pos"] == 0.0 and pages._leg_bar(100.0, None, 200.0, 50.0) is None,
      (xd["VET_V1"], xd["IC_V4"]["open"]))
check("TC-MONSRV-0201 a sold leg whose stop moved to its entry price keeps its bar and its distance to the stop; a bought one has none",   # ── UI_CHECK_20261228 ──
      pages._leg_bar(100.0, 95.0, 100.0, None, True) == {"pos": 0.95, "mark": None, "left": "zero", "right": "stop", "text": "5.00 pts to stop"}
      and pages._leg_bar(100.0, 101.0, 100.0, None, True)["text"] == "at or past the stop" and pages._leg_bar(100.0, 95.0, 100.0, None) is None)
check("TC-MONSRV-0190 a strategy that exits on its whole MTM gets one bar for the strategy: today's MTM between the level it "
      "books at (the app's `target`, a bank or a target) and its stop, with the rupees left to each; with a stop only, "
      "from ₹0 to the stop; none for a strategy with neither, or with no open leg",
      xd["TSG_V2"]["whole"] == {"stop": -7000.0, "target": 7000.0, "kind": "bank", "pos": 0.3932, "mark": 0.5,
                                "text": "₹5,505 to the bank · ₹8,495 above the stop"}
      and _wb(stop=-7000.0) == {"stop": -7000.0, "target": None, "kind": "target", "pos": 0.0, "mark": None, "text": "₹8,495 above the stop"}
      and _wb(stop=-7000.0, gross=-3500.0)["pos"] == 0.5
      and _wb(stop=-7000.0, target={"kind": "target", "at": 1000.0})["text"] == "at or past the target"
      and _wb(stop=-7000.0, gross=-7100.0, target={"kind": "bank", "at": 7000.0})["text"] == "at or past the stop"
      and _wb() is None and _wb(stop=None, target={"kind": "bank", "at": "x"}) is None and xd["VET_V1"]["whole"] is None,
      (xd["TSG_V2"]["whole"], _wb(stop=-7000.0)))
x_devs = [_hdev("K/1 ?", "Ravi <b>"), _hdev("K-2", "Anbu")]
xp = lambda x, legs=True: pages.fleet_page(   # noqa: E731
    U, x_devs, {"K-2": x_snap}, {}, _hnow, _hday, "Telegram", series={}, indices=h_ix,
    picks=pages.hero_picks(["K-2"], "NIFTY,BANKNIFTY", x_devs, x), legs={"K-2": x_legs} if legs else None)
x0, x1 = xp([]), xp(["K-2|VET_V1"])   # FLEET_STRAT_ONE_20261221 (TD-312): one box open at a time
x1t, x1m, x3 = xp(["K-2|TSG_V2"]), xp(["K-2|TMA_V2"]), xp(["K-2|VET_V1", "K-2|TSG_V2", "K-2|TMA_V2"])
_xmx = lambda h: h[h.index('<div class="mx">'):h.index('<div class="legend">')]   # noqa: E731
_xml = lambda h: h[h.index('<div class="mlist">'):h.index("LIVE FEED")]   # noqa: E731
_xa = lambda h, name: re.search(r'<td class="([^"]*)"><a class="cx" data-live-nav href="([^"]*)" title="(\w+) %s&#39;s legs">' % name, h).groups()   # noqa: E731
_xpan = re.findall(r'<div class="xd" data-x="([^"]*)">', _xmx(x1))
_xrow = re.search(r'<tr class="xp"><td colspan="(\d+)">', _xmx(x1))
_xv = x1[x1.index('<div class="xd" data-x="K-2|VET_V1">'):]
_xv = _xv[:_xv.index('<div class="xd"', 10)] if '<div class="xd"' in _xv[10:] else _xv
check("TC-MONSRV-0191 on the Fleet page a strategy's box is a link that opens its legs under that machine's row (and under "
      "its card on a phone); the open box is marked and its link closes "
      "it; the open box is in the page address (x), which the chart's chips keep and which keeps the chart's choices; "
      "the panel shows the header figures, a Trades link for that machine and strategy, Close, the open legs table "
      "with a distance bar, the whole-strategy bar, Closed today, and when the prices were reported; a strategy with "
      "closed legs only opens to Closed today alone; text from the machine is escaped; no inline style or script",
      'class="xd"' not in x0 and 'class="xp"' not in x0
      and _xa(x0, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CVET_V1", "Show")
      and "sel" not in _xa(x0, "Velvet")[0].split()
      and _xa(x1, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY", "Close")
      and "sel" in _xa(x1, "Velvet")[0].split()
      and _xpan == ["K-2|VET_V1"] and _xrow.group(1) == str(len(re.findall(r"<th[ >]", _xmx(x1)[:_xmx(x1).index("</tr>")])))
      and re.findall(r'<div class="xd" data-x="([^"]*)">', _xml(x1)) == _xpan
      and '<a class="cx h-n3 sel" data-live-nav href=' in _xml(x1).replace("h-n4", "h-n3").replace("h-n2", "h-n3").replace("h-n1", "h-n3")
      and 'data-index="BANKNIFTY" aria-pressed="true" href="/?m=K-2&amp;x=K-2%7CVET_V1"' in x1
      and '<b class="n">Velvet</b>' in _xv and '<a href="/trades?device=K-2&strategy=VET_V1">Trades →</a>' in _xv.replace("&amp;", "&")
      and ">Close ✕</a>" in _xv and "2 legs open · 1 closed today" in _xv
      and "<th>OPEN LEGS</th><th>ENTERED</th><th>ENTRY</th><th>LTP</th><th>P&amp;L</th><th>TARGET</th><th>STOP</th><th class=\"w\">TARGET ← PRICE → STOP</th>" in _xv
      and '<span class="sd s">SELL</span><b>NIFTY 25550 CE</b><small>22 Dec · 65 qty</small>' in _xv
      and '<td data-l="LTP"><b>105.75</b></td>' in _xv and '<td data-l="LTP"><b>2.60</b><small>old</small></td>' in _xv
      and '<td data-l="Target">66.50</td><td data-l="Stop">199.60</td>' in _xv and '<td data-l="Target" class=na>—</td>' in _xv
      and '<rect class="xb-p" x="57.5" y="0" width="3" height="14"/>' in _xv and "39.25 pts to target · 93.85 pts to stop" in _xv
      and "<h5>CLOSED TODAY</h5>" in _xv and "FLIP &lt;b&gt;" in _xv and "FLIP <b>" not in _xv
      and "Prices as this machine reported them at 10:59:58" in _xv
      and "Whole strategy: bank at" in x1t and "₹5,505 to the bank · ₹8,495 above the stop" in x1t
      and all(" style=" not in h and "<script" not in h for h in (_xmx(x1), _xml(x1)))
      and "Click a strategy box for its legs" in x0 and "Click a machine for its positions" not in x0,
      (_xpan, _xa(x0, "Velvet"), _xa(x1, "Velvet"), _xrow and _xrow.group(1), _xv[:1500]))
_xtma = x1m[x1m.index('<div class="xd" data-x="K-2|TMA_V2">'):]
_xtma = _xtma[:_xtma.index('<div class="xd"', 10)]
x_noprice = pages.fleet_page(U, x_devs, {"K-2": {"day": _hday, "ts": _hnow, "market_open": 1, "data": {"totals": x_snap["data"]["totals"], "rows": x_rows}}},
                             {}, _hnow, _hday, "Telegram", series={}, indices=h_ix, picks=pages.hero_picks([], None, x_devs, ["K-2|VET_V1"]),
                             legs={"K-2": x_legs})
check("TC-MONSRV-0192 the open box in the address is checked: a machine not in the fleet and a strategy id that is not an id "
      "are dropped, and of several the last one counts; a machine key with odd characters works; a box of a strategy the "
      "machine no longer reports opens nothing; a strategy with no legs of today says so, one with closed legs only "
      "opens to Closed today alone; a machine on an older app "
      "(no marks) shows its legs with — for the price and says the app needs updating",
      pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K-2|VET_V1", "K-2", "|X", "K/1 ?|IC_V4"], x_devs) == ["K/1 ?|IC_V4"]
      and pages.x_picks(["K/1 ?|IC_V4", "K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id"], x_devs) == ["K-2|VET_V1"]
      and pages.x_picks([f"K-2|S{i}" for i in range(30)], x_devs) == ["K-2|S29"]
      and pages.hero_picks(None, None, x_devs)["x"] == []
      and 'class="xd"' not in xp(["K-2|GONE_V9", "K/1 ?|VET_V1"])
      and "No legs of today reported for this strategy yet." in xp(["K-2|TMA_V2"], legs=False)
      and "<th>OPEN LEGS</th>" not in _xtma and "Whole strategy" not in _xtma and "<h5>CLOSED TODAY</h5>" in _xtma
      and "10:21 → 10:31" in _xtma and "165.70 → 145.65" in _xtma and "1 closed today" in _xtma and "Prices as" not in _xtma
      and '<td data-l="LTP"><b>—</b></td>' in x_noprice and "does not send live prices, stops and targets yet" in x_noprice
      and "Prices as this machine reported" not in x_noprice and "TARGET ← PRICE → STOP" not in x_noprice,
      (pages.x_picks(["K-2|VET_V1", "NOPE|VET_V1", "K-2|bad id", "K/1 ?|IC_V4"], x_devs), _xtma[:600]))
# ── FLEET_STRAT_ONE_20261221 ── (TD-312, DEF-230, DEF-231) one box at a time; the date on a leg from an earlier day; the old-app note
_x3 = re.findall(r'<div class="xd" data-x="([^"]*)">', x3)
_yl = [_xl(21, "IC_V4", "NIFTY26D2225650CE", True, 130, 97.7, _xt(9, 18), sl=195.4),
       _xl(22, "IC_V4", "NIFTY26D2225150PE", False, 130, 3.85, _xt(9, 18) - 3 * 86400),
       _xl(23, "IC_V4", "NIFTY26D2225450PE", True, 130, 83.2, _xt(9, 18) - 86400, open=False, exit=26.0, exit_ts=_xt(9, 16), reason="NEXT_OPEN", gross=7436.0),
       _xl(24, "IC_V4", "NIFTY26D2225650PE", True, 130, 95.17, _xt(9, 18), open=False, exit=137.35, exit_ts=_xt(10, 15), reason="SL", gross=-5483.0)]
_ysn = lambda **k: {"day": _hday, "ts": _hnow - 2, "market_open": 1, "data": dict({"totals": {}, "rows": x_rows}, **k)}   # noqa: E731
_yd = pages.strategy_detail("K-2", _ysn(marks={"LIVE:21": [90.0, 0], "LIVE:22": [4.0, 0]}), x_rows[1], _yl, "12.0.107")
_yo = pages.strategy_detail("K-2", _ysn(), x_rows[1], _yl, "12.0.106")
_yu = pages.strategy_detail("K-2", _ysn(), x_rows[1], _yl)
_yc = pages.strategy_detail("K-2", _ysn(), x_rows[3], x_legs, "12.0.106")
_yh, _yoh = pages._detail_html(_yd, "/"), pages._detail_html(_yo, "/")
check("TC-MONSRV-0196 a leg entered on an earlier day shows that date before its time, open or closed today (carried "
      "overnight: '14 Jan 09:18 → 09:16'); a leg entered today shows the time alone",
      [(v["name"], v["entry_day"]) for v in _yd["open"]] == [("NIFTY 25150 PE", "12 Jan"), ("NIFTY 25650 CE", "")]
      and [(v["name"], v["entry_day"]) for v in _yd["closed"]] == [("NIFTY 25450 PE", "14 Jan"), ("NIFTY 25650 PE", "")]
      and '<td data-l="Entered">12 Jan 09:18</td>' in _yh and '<td data-l="Entered">09:18</td>' in _yh
      and '<td data-l="In → out">14 Jan 09:18 → 09:16</td>' in _yh and '<td data-l="In → out">09:18 → 10:15</td>' in _yh,
      (_yd["open"], _yd["closed"]))
check("TC-MONSRV-0197 only one strategy's legs are open at a time: an address with several x opens the last one alone, an "
      "open box's link closes it, and every other box's link opens that box in its place (never two)",
      _x3 == ["K-2|TMA_V2", "K-2|TMA_V2"] and pages.X_MAX == 1
      and pages._x_toggled(["K-2|VET_V1"], "K-2|TSG_V2") == ["K-2|TSG_V2"] and pages._x_toggled(["K-2|VET_V1"], "K-2|VET_V1") == []
      and pages._x_toggled([], "K-2|VET_V1") == ["K-2|VET_V1"]
      and _xa(x1, "Tigris 2")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CTSG_V2", "Show")
      and _xa(x3, "Velvet")[1:] == ("/?m=K-2&amp;ix=NIFTY%2CBANKNIFTY&amp;x=K-2%7CVET_V1", "Show")
      and not re.search(r'href="[^"]*(?:\?|amp;)x=[^"]*amp;x=', x1 + x3),
      (_x3, _xa(x1, "Tigris 2"), _xa(x3, "Velvet")))
check("TC-MONSRV-0198 a machine whose app sends no live prices says why at the top of the panel, before the legs: the "
      "version it runs and the version to update to; with prices there is no such note and the last line says when "
      "they were reported; a strategy with closed legs only has no note",
      _yo["note"] == "This machine runs v12.0.106, which does not send live prices, stops and targets yet. Update its app to v12.0.107 or later to see them."
      and _yu["note"] == "This machine's app does not send live prices, stops and targets yet. Update its app to v12.0.107 or later to see them."
      and _yd["note"] == "" and _yc["note"] == "" and pages.PRICES_FROM == "12.0.107"
      and '<div class="xw">This machine runs v12.0.106, which does not send' in _yoh
      and _yoh.index('<div class="xw">') < _yoh.index("<th>OPEN LEGS</th>") and 'class="xf"' not in _yoh
      and 'class="xw"' not in _yh and "Prices as this machine reported them at" in _yh
      and 'class="xw"' not in pages._detail_html(_yc, "/")
      and ".xw{font-size:12.5px;color:var(--amb)" in pages.CSS,
      (_yo["note"], _yu["note"], _yoh[:400]))
# the store and the route: today's legs by machine, and the page the server sends for an address with x
_xk = _keys[0]
_xnow = time.time()
_xday = pages.now_ist_day(_xnow)
_xts = int(_xnow) - 600
_xs = lambda legs, **k: dict({"day": _xday, "market_open": True, "totals": {"gross": 10.0, "realised": 0.0, "unrealised": 10.0, "open_legs": 1},   # noqa: E731
                             "rows": [{"id": "VET_V1", "codename": "Velvet", "gross": 10.0, "realised": 0.0, "unrealised": 10.0,
                                       "open_legs": 1, "closed_trades": 1, "state": "OPEN"}], "legs": legs}, **k)
store.store_snapshot(_xk, _xs([_xl("gone", "VET_V1", "NIFTY26D2225000CE", True, 65, 10.0, _xts),
                               _xl("old", "VET_V1", "NIFTY26D2225100CE", True, 65, 10.0, _xts - 5 * 86400, open=False, exit=5.0, exit_ts=_xts - 5 * 86400 + 60)]),
                     _xnow - 400)
store.store_snapshot(_xk, _xs([_xl("a", "VET_V1", "NIFTY26D2225550CE", True, 65, 133.05, _xts, sl=199.6, tp=66.5),
                               _xl("b", "VET_V1", "NIFTY26D2225900PE", True, 65, 200.6, _xts - 300, open=False, exit=294.75, exit_ts=_xts, reason="FLIP", gross=-6119.75)],
                              marks={"LIVE:a": [105.75, 0]}), _xnow - 4)
store.store_snapshot(_xk, {k: v for k, v in _xs(None, marks={"LIVE:a": [104.0, 0]}, legs_same=True).items() if k != "legs"}, _xnow - 1)
_fl = store.fleet_legs(_xday)
_xq = "?x=" + httpx.QueryParams({"x": _xk + "|VET_V1"})["x"].replace("|", "%7C")
r_x = admin.get("/", params=[("x", _xk + "|VET_V1"), ("x", "NOPE|VET_V1")])
r_xp = admin.get("/", params=[("x", _xk + "|VET_V1")], headers={"X-Partial": "1"})
r_x0 = admin.get("/")
check("TC-MONSRV-0193 the portal reads today's legs by machine for the open boxes: a leg closed today and each leg still open "
      "in the machine's latest leg list, in the order entered; an open leg the machine stopped sending and a leg "
      "closed on another day are left out. The Fleet page the server sends for an address with x holds that panel, "
      "with the price from the machine's latest report (marks arrive every tick, also when the leg list does not), "
      "and so does the part the live refresh fetches; without x there is no panel",
      [lg["id"] for lg in _fl.get(_xk, [])] == ["LIVE:b", "LIVE:a"]
      and r_x.status_code == 200 and r_x.text.count('<div class="xd" data-x=') == 2 and "NOPE" not in r_x.text
      and '<td data-l="LTP"><b>104.00</b></td>' in r_x.text and "NIFTY 25550 CE" in r_x.text and "FLIP" in r_x.text
      and "NIFTY 25000 CE" not in r_x.text and "NIFTY 25100 CE" not in r_x.text
      and '<td data-l="LTP"><b>104.00</b></td>' in r_xp.text and "<html" not in r_xp.text
      and 'class="xd"' not in r_x0.text and 'data-live-nav href="/?x=' in r_x0.text,
      ([lg["id"] for lg in _fl.get(_xk, [])], r_x.status_code, r_x.text.count('class="xd"')))
check("TC-MONSRV-0194 a click on a strategy box or its Close swaps the page in place (the address is replaced and the live "
      "refresh fetches it at once, so the page keeps its place); a click with a modifier key, or with no history "
      "support, follows the link as usual; the panel's styles are in the stylesheet, the phone layout stacks a leg's "
      "figures under its name",
      "a[data-live-nav]" in pages.APP_JS and "history.replaceState(null,'',a.getAttribute('href'))" in pages.APP_JS
      and "ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey" in pages.APP_JS and "if(busy)again=true;else poll();" in pages.APP_JS
      and "if(again){again=false;poll();}" in pages.APP_JS
      and ".mx td.sel{outline:2px solid var(--fg)" in pages.CSS and ".mx tr.xp>td{" in pages.CSS and ".xb-p{fill:var(--fg)}" in pages.CSS
      and ".mrow .xd .xt td[data-l]::before{content:attr(data-l) \" \"" in pages.CSS and ".mrow .xd .xt td.na{display:none}" in pages.CSS,
      pages.APP_JS[-700:])
# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of an Icefield adjustment buy: the high and the SL it gives
_tl = [_xl(31, "IC_V4", "NIFTY26D2225550PE", False, 130, 86.75, _xt(9, 20), sl=60.72), _xl(32, "IC_V4", "NIFTY26D2225500CE", True, 130, 85.5, _xt(9, 18), sl=121.41)]
_tw = {"armed": False, "high": 143.25, "arm_at": 151.81, "sl": None, "arm_pct": 75.0, "give_pct": 25.0}
_ton = dict(_tw, armed=True, high=160.0, sl=120.0)
def _td(ltp, tr, app="12.0.111"):   # noqa: E302
    return pages.strategy_detail("K-2", _ysn(marks={"LIVE:31": [ltp, 0], "LIVE:32": [12.85, 0]}, **({"trails": {"LIVE:31": tr}} if tr is not None else {})),
                                 x_rows[1], _tl, app)
_tleg = lambda d: next(v for v in d["open"] if v["side"] == "BUY")   # noqa: E731
_t1, _t2, _t3 = _td(143.25, _tw), _td(150.0, _ton), _td(190.0, dict(_ton, high=200.0, sl=150.0))
_t0 = _td(143.25, None, "12.0.110")
_th1, _th2, _th3, _th0 = (pages._detail_html(d, "/") for d in (_t1, _t2, _t3, _t0))
check("TC-MONSRV-0200 an Icefield adjustment buy shows its trailing SL under the bar: before it starts, the level where it "
      "starts and the high so far, the bar running from that level to the stop with the entry marked; once started, "
      "the SL and the high, the bar running from the high to the SL; a new high moves both; the sold leg and a "
      "machine on an app that sends no trail are drawn as before; a malformed trail is left out",
      _tleg(_t1)["trail"] == dict(_tw) and _tleg(_t1)["bar"] == {"pos": 0.094, "mark": 0.7142, "left": "trail", "right": "stop",
                                                                   "text": "8.56 pts to trailing start · 82.53 pts to stop"}
      and "Trailing SL starts at <b>151.81</b> (+75%) · high <b>143.25</b>" in _th1 and '<small class="tr">' in _th1
      and _tleg(_t2)["bar"] == {"pos": 0.25, "mark": None, "left": "high", "right": "stop", "text": "30.00 pts to trailing SL"}
      and '<small class="tr on">Trailing SL <b>120.00</b> · high <b>160.00</b></small>' in _th2
      and "Trailing SL <b>150.00</b> · high <b>200.00</b>" in _th3 and '<td data-l="Stop">60.72</td>' in _th3
      and _tleg(_td(155.0, _tw))["bar"]["text"] == "starts if this minute closes here · 94.28 pts to stop"
      and _tleg(_td(119.0, _ton))["bar"]["text"] == "at or past the trailing SL"
      and _tleg(_td(None, _ton))["bar"] is None and "Trailing SL <b>120.00</b>" in pages._detail_html(_td(None, _ton), "/")
      and _tleg(_t0)["trail"] is None and _tleg(_t0)["bar"] == pages._leg_bar(86.75, 143.25, 60.72, None) and "Trailing" not in _th0
      and [v["trail"] for v in _t2["open"] if v["side"] == "SELL"] == [None] and _th2.count("Trailing SL") == 1
      and _tleg(_td(143.25, "x"))["trail"] is None and _tleg(_td(143.25, {"armed": True, "high": "?"}))["trail"] is None,
      (_tleg(_t1), _tleg(_t2), _tleg(_t3), _tleg(_t0)))
uv.should_exit = True
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
