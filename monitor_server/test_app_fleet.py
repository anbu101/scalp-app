# monitor_server/test_app_fleet.py — ── FLEET_IN_APP_20261216 ── (TD-260) TC-MONSRV-0148…0154
#
# The Fleet page inside the Scalp app: its sign-in, its data door and its sign-out, end to end on the real FastAPI
# app under uvicorn on a free local port (no Starlette TestClient), a throw-away monitor.db and a fake licenses.db.
#   python3 monitor_server/test_app_fleet.py
import atexit
import os
import re
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="monsrv_app_"))
(TMP / "secrets").mkdir()
atexit.register(shutil.rmtree, TMP, True)   # the throw-away db goes with the run
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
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
        ("KEY-DHIV", "Dhivakar VPS", "ADMIN", "HW-DHIV", 0)])

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import app_fleet  # noqa: E402
import auth       # noqa: E402
import pages      # noqa: E402
import relay      # noqa: E402
import server     # noqa: E402
import store      # noqa: E402

relay._ensure_worker = lambda: None          # nothing is sent

s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
api = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=10)
now = time.time()
today = store.ist_day(now)


def ingest(key, mid, events=(), snapshot=None):
    b = {"key": key, "machine_id": mid, "app_version": "12.0.80", "epoch": "E1", "events": list(events)}
    if snapshot is not None:
        b["snapshot"] = snapshot
    return api.post("/api/v1/ingest", json=b)


# ── a small fleet: Ravi in a trade (+ an unacknowledged critical), Anbu flat with Kite logged out, Dhivakar gone quiet
ingest("KEY-RAVI", "HW-RAVI", [{"seq": 1, "ts": now, "kind": "CRITICAL",
                                "data": {"codename": "Icarus", "message": "exit not confirmed <script>x</script>"}},
                               {"seq": 2, "ts": now, "kind": "TRADE_ENTRY", "data": {"codename": "Icarus", "symbol": "NIFTY"}}],
       snapshot={"day": today, "market_open": True,
                 "totals": {"gross": 1500, "realised": 1000, "unrealised": 500, "charges": 120, "open_legs": 1,
                            "closed_trades": 2, "stops_known": True, "risk_to_stops": 900},
                 "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "open_legs": 1, "closed_trades": 2,
                           "gross": 1500}],
                 "broker": {"trade_ready": True, "logged_in": True, "checked_at": now}})
ingest("KEY-ANBU", "HW-ANBU", snapshot={"day": today, "market_open": True,
                                        "totals": {"gross": -400, "realised": -400, "charges": 60, "closed_trades": 1},
                                        "rows": [{"id": "VET_V1", "codename": "Velvet", "state": "FLAT",
                                                  "closed_trades": 1, "gross": -400}],
                                        "broker": {"trade_ready": False, "logged_in": False, "checked_at": now}})
ingest("KEY-DHIV", "HW-DHIV", snapshot={"day": today, "market_open": True, "totals": {}, "rows": []})
with store.conn() as c:
    c.execute("UPDATE devices SET last_seen=? WHERE key='KEY-DHIV'", (now - 3600,))
store.store_snapshot("KEY-RAVI", {"day": today, "market_open": True,
                                  "totals": {"gross": 1500, "realised": 1000, "unrealised": 500, "charges": 120,
                                             "open_legs": 1, "closed_trades": 2, "stops_known": True, "risk_to_stops": 900},
                                  "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "open_legs": 1,
                                            "closed_trades": 2, "gross": 1500}],
                                  "broker": {"trade_ready": True, "logged_in": True, "checked_at": now}}, now)

sec = auth.add_user("anbu", "admin-pass-1234", "admin")
sec_v = auth.add_user("friend", "viewer-pass-123")
step = int(now // 30)


def login(user, pw, code):
    return api.post("/api/v1/app/login", json={"username": user, "password": pw, "code": code})


bad = login("anbu", "admin-pass-1234", "000000" if auth.totp_at(sec, step) != "000000" else "111111")
no_json = api.post("/api/v1/app/login", content=b"not json", headers={"content-type": "application/json"})
good = login("anbu", "admin-pass-1234", auth.totp_at(sec, step))
again = login("anbu", "admin-pass-1234", auth.totp_at(sec, step))
j = good.json()
TOKEN = j.get("token", "")
with store.conn() as c:
    acts = [r[0] for r in c.execute("SELECT action FROM audit WHERE username='anbu' ORDER BY ts")]
check("TC-MONSRV-0148 the app signs in with the website's three fields: right password + a fresh 6-digit code → a "
      "session token, the username and the role; a wrong code → 401 with the website's message; the same code twice → 401 "
      "(a code works once); not JSON → 400; the audit says it came from the app",
      good.status_code == 200 and j.get("ok") is True and len(TOKEN) > 30 and j.get("username") == "anbu"
      and j.get("role") == "admin" and bad.status_code == 401 and bad.json()["error"] == server.APP_SIGNIN_FAILED
      and again.status_code == 401 and no_json.status_code == 400 and "app_login" in acts and "login" in acts,
      (good.text, bad.text, again.status_code, no_json.status_code, acts))

H = {"Authorization": f"Bearer {TOKEN}"}
r_none = api.get("/api/v1/app/fleet")
r_junk = api.get("/api/v1/app/fleet", headers={"Authorization": "Bearer nope"})
r_cookie = api.get("/api/v1/app/fleet", cookies={auth.COOKIE: TOKEN})
r_sst = api.get("/api/v1/app/fleet", headers={"Authorization": "Bearer sst_" + "a" * 40})
r = api.get("/api/v1/app/fleet", headers=H)
d = r.json()
check("TC-MONSRV-0149 the data door wants that token as a Bearer header: none, a wrong one, an sst_ support token or the "
      "token as a cookie → 401; the right one → the Fleet data, no-store, and the dashboard's own page still needs its login",
      [x.status_code for x in (r_none, r_junk, r_cookie, r_sst)] == [401, 401, 401, 401] and r.status_code == 200
      and d.get("ok") is True and d["user"] == {"username": "anbu", "role": "admin"}
      and r.headers.get("cache-control") == "no-store" and api.get("/", headers=H).status_code in (303, 307),
      ([x.status_code for x in (r_none, r_junk, r_cookie, r_sst)], r.status_code, r.text[:200]))

# the same inputs through the website's Fleet page and through app_fleet.facts
devs, snaps, un = store.devices(), store.snapshots(), store.unacked_counts(now - 7 * 86400)
att, ser, feed = store.alerts(None, True, now - 7 * 86400, limit=50), store.mtm_series(today), store.events(today, None, store.KNOWN_KINDS, limit=12)
user = {"username": "anbu", "role": "admin", "csrf": "x"}
html = pages.fleet_page(user, devs, snaps, un, now, today, "Telegram", attention=att, series=ser, feed=feed, min_version="12.0.81")
f = app_fleet.facts(user, devs, snaps, un, now, today, attention=att, series=ser, feed=feed, min_version="12.0.81")
t = f["totals"]
check("TC-MONSRV-0150 the app's numbers are the website's: fleet MTM, booked after charges, open legs, risk to stops, "
      "machines online / total, machines out of date and alerts to acknowledge read the same as the Fleet page",
      t["mtm"] == 1100 and pages.money(t["mtm"]) in html and t["booked"] == 880 - 460 and pages.money(t["booked"]) in html
      and t["open_legs"] == 1 and t["risk_to_stops"] == 900 and f"risk to stops {pages.inr(900)}" in html
      and (t["online"], t["machines"]) == (2, 3) and f'{t["online"]} <span class="muted">/ {t["machines"]}</span>' in html
      and t["out_of_date"] == 3 and "3 out of date" in html and t["unacked"] == 1 and t["not_reporting"] == ["Dhivakar VPS"],
      t)

names = [m["label"] for m in f["machines"]]
ravi = next(m for m in f["machines"] if m["key"] == "KEY-RAVI")
anbu = next(m for m in f["machines"] if m["key"] == "KEY-ANBU")
kinds = [(a["kind"], a["key"]) for a in f["attention"]]
crit = next(a for a in f["attention"] if a["kind"] == "CRITICAL")
check("TC-MONSRV-0151 machines come problem-first, each with status, version, 'update to', Kite state, alerts, MTM, booked "
      "and its strategies; Needs attention lists the unacknowledged critical (with its id), the quiet machine and the Kite "
      "log-out in the website's words; texts stay plain (no HTML), the app escapes them",
      names[0] in ("Anbu main", "Dhivakar VPS", "Ravi <b>") and ravi["label"] == "Ravi <b>" and ravi["unacked"] == 1
      and ravi["mtm"] == 1500 and ravi["booked"] == 880 and ravi["kite"]["state"] == "ok" and ravi["update_to"] == "12.0.81"
      and ravi["strategies"] == [{"name": "Icarus", "mtm": 1500, "open_legs": 1, "closed_trades": 2, "in_trade": True}]
      and anbu["kite"]["state"] == "out" and ("CRITICAL", "KEY-RAVI") in kinds and ("OFFLINE", "KEY-DHIV") in kinds
      and ("KITE", "KEY-ANBU") in kinds and isinstance(crit["alert_id"], int) and crit["codename"] == "Icarus"
      and "<script>" in crit["text"] and "&lt;" not in crit["text"]
      and next(a for a in f["attention"] if a["kind"] == "KITE")["text"] == "Kite not logged in; it cannot take trades"
      and all(m["problem"] for m in f["machines"]),
      (names, kinds, ravi, crit))

check("TC-MONSRV-0152 the strategy totals and the feed match the website: Icarus +1,500 on 1 machine, Velvet −400 on 1; "
      "the feed carries today's events with their icons",
      f["strategies"] == [{"name": "Icarus", "machines": 1, "mtm": 1500}, {"name": "Velvet", "machines": 1, "mtm": -400}]
      and any(x["kind"] == "TRADE_ENTRY" and x["icon"] == "➕" and x["machine"] == "Ravi <b>" for x in f["feed"])
      and all(set(x) == {"ts", "icon", "kind", "key", "machine", "text"} for x in f["feed"]),
      (f["strategies"], f["feed"][:3]))

store.store_snapshot("KEY-RAVI", {"day": today, "market_open": True, "totals": {"gross": 1600, "open_legs": 1}, "rows": []},
                     now + 60)
f2 = app_fleet.facts(user, store.devices(), store.snapshots(), un, now + 60, today,
                     series={"KEY-RAVI": [(600, 100.0), (601, 200.0)], "KEY-ANBU": [(600, -50.0)]})
check("TC-MONSRV-0153 the fleet line keeps its minutes: each machine is carried forward from its last point "
      "(the website's _fleet_series), one machine's line rides with it",
      f2["fleet_series"] == [[600, 50.0], [601, 150.0]]
      and next(m for m in f2["machines"] if m["key"] == "KEY-RAVI")["series"] == [[600, 100.0], [601, 200.0]],
      (f2["fleet_series"],))

out = api.post("/api/v1/app/logout", headers=H)
after = api.get("/api/v1/app/fleet", headers=H)
v_tok = login("friend", "viewer-pass-123", auth.totp_at(sec_v, step)).json().get("token", "")
v_data = api.get("/api/v1/app/fleet", headers={"Authorization": f"Bearer {v_tok}"})
auth.drop_sessions("friend")
v_after = api.get("/api/v1/app/fleet", headers={"Authorization": f"Bearer {v_tok}"})
check("TC-MONSRV-0154 sign-out ends the session (the token then gets 401); a viewer account reads the same data "
      "(the app, not the portal, decides who sees the page); a disabled or reset account's token stops working",
      out.status_code == 200 and after.status_code == 401 and v_data.status_code == 200
      and v_data.json()["user"]["role"] == "viewer" and v_after.status_code == 401,
      (out.status_code, after.status_code, v_data.status_code, v_after.status_code))

src = (HERE / "app_fleet.py").read_text(encoding="utf-8")
check("TC-MONSRV-0155 the data door builds no HTML (no tags, no pages.e escaping) and the app routes are not under "
      "/internal (Caddy forwards them)",
      not re.search(r"<(b|div|span|a)[ >]", src) and "pages.e(" not in src
      and all(p.startswith("/api/v1/app/") for p in ("/api/v1/app/login", "/api/v1/app/fleet", "/api/v1/app/logout"))
      and "respond /internal/* 404" in (HERE / "Caddyfile").read_text(encoding="utf-8"))

uv.should_exit = True
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
