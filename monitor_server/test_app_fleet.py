# monitor_server/test_app_fleet.py — ── FLEET_IN_APP_20261216 ── (TD-260) TC-MONSRV-0148…0155
# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) TC-MONSRV-0156…0161: Machine, Alerts + Acknowledge, Trades + CSV,
# Timeline for the app, and money sent unrounded (DEF-192)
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

# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) the website's Machine, Alerts, Trades and Timeline pages, as data ──────
import app_fleet as AF   # noqa: E402

TOK = login("anbu", "admin-pass-1234", auth.totp_at(sec, step + 1)).json().get("token", "")
HA = {"Authorization": f"Bearer {TOK}"}
VTOK = login("friend", "viewer-pass-123", auth.totp_at(sec_v, step + 1)).json().get("token", "")
HV = {"Authorization": f"Bearer {VTOK}"}
ravi_snap = {"day": today, "market_open": True,
             "totals": {"gross": 6091.4999, "realised": 5591.4999, "unrealised": 500, "charges": 123.45, "open_legs": 1,
                        "closed_trades": 2, "stops_known": True, "risk_to_stops": 900, "marks_stale": True},
             "rows": [{"id": "IC_V2", "codename": "Icarus", "state": "OPEN", "open_legs": 1, "closed_trades": 2,
                       "realised": 5591.4999, "unrealised": 500, "gross": 6091.4999}],
             "broker": {"trade_ready": True, "logged_in": True, "checked_at": now},
             "legs": [{"id": "LIVE:1", "strategy_id": "IC_V2", "symbol": "NIFTY26D2324000CE", "short": True, "qty": 75,
                       "entry": 100.125, "exit": 90.5, "entry_ts": now - 900, "exit_ts": now - 120, "open": False,
                       "gross": 721.875, "charges": 30.4, "net": 691.475, "reason": "TP <b>"},
                      {"id": "LIVE:2", "strategy_id": "IC_V2", "symbol": "=HYPERLINK(1)", "short": False, "qty": 75,
                       "entry": 5.05, "entry_ts": now - 300, "open": True}]}
store.store_snapshot("KEY-RAVI", ravi_snap, now)
ingest("KEY-ANBU", "HW-ANBU", [{"seq": 5, "ts": now - 60, "kind": "ORDER_REJECTED",
                                "data": {"codename": "Velvet", "message": "RMS:Margin Exceeds, required margin 1.2L"}},
                               {"seq": 6, "ts": now - 30, "kind": "SYSTEM_ALERT",
                                "data": {"message": "feed stalled: no NIFTY tick for 40s"}}])
n0 = time.time()
td0 = pages.now_ist_day(n0)

# 0156 · one machine
mr = api.get("/api/v1/app/machine/KEY-RAVI", headers=HA)
m = mr.json()
m_none = api.get("/api/v1/app/machine/KEY-RAVI")
m_404 = api.get("/api/v1/app/machine/KEY-NOPE", headers=HA)
dv = store.device("KEY-RAVI")
mhtml = pages.machine_page(user, dv, store.snapshots().get("KEY-RAVI"), n0, td0, relay.target_label(),
                           store.alerts("KEY-RAVI", False, n0 - 86400, limit=100), store.open_legs("KEY-RAVI"),
                           store.events(td0, "KEY-RAVI", store.KNOWN_KINDS, limit=40), [], min_version=None)
mt = m.get("totals", {})
check("TC-MONSRV-0156 one machine for the app: the website's Machine page as data. The five numbers (MTM, booked after "
      "charges, realised, open P&L, charges) read as on the page, the strategies today, the open positions (the closed leg "
      "is not one), today's events, the stale-marks note and its unacknowledged count; no token → 401, a machine not in the "
      "fleet → 404 with a plain message",
      mr.status_code == 200 and m["machine"]["label"] == "Ravi <b>" and m["machine"]["unacked"] == 1
      and m_none.status_code == 401 and m_404.status_code == 404 and m_404.json()["error"] == "No such machine in the fleet."
      and all(pages.money(v) in mhtml for v in (mt["mtm"], mt["booked"], mt["realised"], mt["unrealised"]))
      and pages.money(-mt["charges"]) in mhtml and mt["risk_to_stops"] == 900 and mt["open_legs"] == 1
      and m["strategies"] == [{"name": "Icarus", "state": "OPEN", "open_legs": 1, "closed_trades": 2, "realised": 5591.4999,
                               "unrealised": 500.0, "mtm": 6091.4999}]
      and [x["symbol"] for x in m["positions"]] == ["=HYPERLINK(1)"] and m["positions"][0]["entry"] == 5.05
      and m["positions"][0]["side"] == "BUY" and m["notes"] == ["Some marks are approximate or stale."]
      and any(x["kind"] == "CRITICAL" for x in m["feed"]) and m["machine"]["channel"] == relay.target_label(),
      (mr.status_code, m_404.status_code, mt, m.get("strategies"), m.get("positions"), m.get("notes")))

# 0157 · alerts with the website's filters
a_all = api.get("/api/v1/app/alerts", params={"days": 7}, headers=HA).json()
a_un = api.get("/api/v1/app/alerts", params={"days": 7, "unacked": "1"}, headers=HA).json()
a_dev = api.get("/api/v1/app/alerts", params={"days": 7, "device": "KEY-ANBU", "strategy": "Velvet"}, headers=HA).json()
a_odd = api.get("/api/v1/app/alerts", params={"days": 5}, headers=HA).json()
a_view = api.get("/api/v1/app/alerts", params={"days": 7}, headers=HV).json()
kinds_all = sorted(x["kind"] for x in a_all["alerts"])
rej = next(x for x in a_all["alerts"] if x["kind"] == "ORDER_REJECTED")
sysal = next(x for x in a_all["alerts"] if x["kind"] == "SYSTEM_ALERT")
crit = next(x for x in a_all["alerts"] if x["kind"] == "CRITICAL")
check("TC-MONSRV-0157 alerts for the app with the website's filters (machine, 1/7/30/90 days, strategy, unacknowledged "
      "only): each with the website's likely cause and fix, 'Debug with Claude' for an admin account only, a system alert "
      "that cannot be acknowledged; an odd period falls back to 1 day; texts stay plain",
      kinds_all == ["CRITICAL", "ORDER_REJECTED", "SYSTEM_ALERT"]
      and sorted(x["kind"] for x in a_un["alerts"]) == ["CRITICAL", "ORDER_REJECTED"]
      and [x["kind"] for x in a_dev["alerts"]] == ["ORDER_REJECTED"] and a_dev["filters"]["device"] == "KEY-ANBU"
      and a_odd["filters"]["days"] == 1 and a_all["strategies"] == ["Icarus", "Velvet"]
      and rej["cause"] and "margin" in rej["cause"].lower() and rej["fix"] and rej["can_ack"] is True
      and sysal["can_ack"] is False and sysal["cause"] and crit["machine"] == "Ravi <b>" and "<script>" in crit["text"]
      and (rej["debug_url"] or "").startswith("https://claude.ai/code/new?")
      and all(x["debug_url"] is None for x in a_view["alerts"]) and a_all["badge"] == 2
      and {"key": "KEY-RAVI", "label": "Ravi <b>"} in a_all["machines"],
      (kinds_all, a_dev.get("filters"), a_odd.get("filters"), rej, sysal.get("can_ack")))

# 0158 · acknowledge
ack_v = api.post(f"/api/v1/app/alerts/{rej['id']}/ack", json={"note": "added funds " + "x" * 400}, headers=HV)
ack_a = api.post(f"/api/v1/app/alerts/{rej['id']}/ack", json={"note": "second"}, headers=HA)
ack_none = api.post(f"/api/v1/app/alerts/{crit['id']}/ack", json={})
ack_404 = api.post("/api/v1/app/alerts/999999/ack", json={}, headers=HA)
ack_nojson = api.post(f"/api/v1/app/alerts/{crit['id']}/ack", content=b"x", headers=HA)
after_a = api.get("/api/v1/app/alerts", params={"days": 7}, headers=HA).json()
r_rej = next(x for x in after_a["alerts"] if x["id"] == rej["id"])
r_crit = next(x for x in after_a["alerts"] if x["id"] == crit["id"])
with store.conn() as c:
    ack_audit = [tuple(r) for r in c.execute("SELECT username, detail FROM audit WHERE action='ack' ORDER BY ts")]
check("TC-MONSRV-0158 Acknowledge from the app is the website's: any signed-in account (viewer too), an optional note "
      "kept to 300 characters, the website's audit line; the first acknowledgement stays; no token → 401, an unknown "
      "alert → 404; the count to acknowledge drops",
      ack_v.status_code == 200 and ack_a.status_code == 200 and ack_none.status_code == 401 and ack_404.status_code == 404
      and ack_nojson.status_code == 200 and r_rej["ack"]["user"] == "friend" and len(r_rej["ack"]["note"]) == 300
      and r_rej["can_ack"] is False and r_crit["ack"]["user"] == "anbu" and r_crit["ack"]["note"] == ""
      and ("friend", str(rej["id"])) in ack_audit and ("anbu", str(crit["id"])) in ack_audit
      and after_a["badge"] == 0 and ack_nojson.json()["badge"] == 0,
      (ack_v.status_code, ack_a.status_code, ack_none.status_code, ack_404.status_code, r_rej.get("ack"), ack_audit))

# 0159 · trades + CSV
tq = [("device", "KEY-RAVI"), ("device", "KEY-ANBU"), ("strategy", "ic_v2"), ("from", today), ("to", "2020-01-01")]
tr = api.get("/api/v1/app/trades", params=tq, headers=HA).json()
t_csv = api.get("/api/v1/app/trades", params=tq + [("csv", "1")], headers=HA).json()
w_csv = api.get("/trades.csv", params=tq, cookies={auth.COOKIE: TOK})   # the website's own download, same session
legs_w = store.legs("2020-01-01", today, ["KEY-RAVI", "KEY-ANBU"], "IC_V2")
thtml = pages.trades_page(user, store.devices(), legs_w, {"device": ["KEY-RAVI", "KEY-ANBU"], "strategy": "IC_V2",
                                                          "from": "2020-01-01", "to": today})
closed = next(x for x in tr["legs"] if not x["open"])
openl = next(x for x in tr["legs"] if x["open"])
check("TC-MONSRV-0159 Trades for the app with the website's filters (several machines, strategy in capitals, dates "
      "swapped into order): legs, open and net of closed legs read as on the Trades page, oldest first, prices to paise "
      "as the page prints them; csv=1 gives the website's own CSV byte for byte (formula-looking cells defused)",
      tr["filters"] == {"device": ["KEY-RAVI", "KEY-ANBU"], "strategy": "IC_V2", "from": "2020-01-01", "to": today}
      and tr["totals"]["legs"] == 2 and tr["totals"]["open"] == 1 and tr["totals"]["net"] == 691.475
      and pages.money(691.475) in thtml and f'{pages.num(100.125)}' in thtml and closed["entry"] == round(100.125, 2)
      and pages.num(closed["entry"]) == pages.num(100.125) and closed["exit"] == 90.5 and closed["net"] == 691.475
      and closed["side"] == "SELL" and closed["reason"] == "TP <b>" and openl["net"] is None and openl["exit"] is None
      and [x["open"] for x in tr["legs"]] == [False, True]
      and t_csv["ok"] is True and t_csv["rows"] == 2 and w_csv.status_code == 200 and t_csv["csv"] == w_csv.text
      and "'=HYPERLINK(1)" in t_csv["csv"] and t_csv["filename"] == f"fleet-trades-2020-01-01-{today}.csv",
      (tr.get("filters"), tr.get("totals"), closed, w_csv.status_code, t_csv.get("rows")))

# 0160 · timeline
tl = api.get("/api/v1/app/timeline", headers=HA).json()
tl_dev = api.get("/api/v1/app/timeline", params={"device": "KEY-ANBU", "day": today}, headers=HA).json()
tl_old = api.get("/api/v1/app/timeline", params={"day": "2020-01-01"}, headers=HA).json()
tl_bad = api.get("/api/v1/app/timeline", params={"day": "16/12/2026"}, headers=HA).json()
tl_none = api.get("/api/v1/app/timeline")
check("TC-MONSRV-0160 the Timeline for the app: today's events of every machine, newest first, each with its time on the "
      "machine and when it arrived; one machine; another day (not live); a bad date falls back to today; no token → 401",
      tl["day"] == today and tl["live"] is True and len(tl["events"]) >= 4
      and all(set(x) == {"ts", "icon", "kind", "key", "machine", "text", "received_at"} for x in tl["events"])
      and [x["ts"] for x in tl["events"]] == sorted((x["ts"] for x in tl["events"]), reverse=True)
      and {x["key"] for x in tl_dev["events"]} == {"KEY-ANBU"} and tl_old["live"] is False and tl_old["events"] == []
      and tl_bad["day"] == today and tl_none.status_code == 401,
      (tl.get("day"), len(tl.get("events", [])), tl_old.get("live"), tl_bad.get("day")))

# 0161 · DEF-192 money unrounded
f3 = api.get("/api/v1/app/fleet", headers=HA).json()
r3 = next(x for x in f3["machines"] if x["key"] == "KEY-RAVI")
html3 = pages.fleet_page(user, store.devices(), store.snapshots(), store.unacked_counts(n0 - 7 * 86400), n0, td0, "Telegram",
                         min_version=None)
check("TC-MONSRV-0161 money goes to the app as the machine sent it (DEF-192): a 6,091.4999 MTM stays 6,091.4999, not "
      "6,091.50, so the app's rupee rounding gives +₹6,091 like the website (rounding to paise first gave +₹6,092)",
      r3["mtm"] == 6091.4999 and m["totals"]["mtm"] == 6091.4999 and pages.inr(r3["mtm"]) == "+₹6,091"
      and pages.inr(round(6091.4999, 2)) == "+₹6,092" and "+₹6,091" in html3 and AF._num(float("nan")) is None
      and AF._num("x") is None and AF._price(100.125) == 100.12,
      (r3.get("mtm"), m["totals"].get("mtm")))

uv.should_exit = True
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
