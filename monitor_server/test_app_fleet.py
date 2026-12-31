# monitor_server/test_app_fleet.py — ── FLEET_IN_APP_20261216 ── (TD-260) TC-MONSRV-0148…0155
# ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) TC-MONSRV-0156…0161: Machine, Alerts + Acknowledge, Trades + CSV,
# Timeline for the app, and money sent unrounded (DEF-192)
# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) TC-MONSRV-0162…0166: the Day summary (one day; a period; its seven analytics
# tabs; machines that send their ledger) and Health for the app, each checked against the website's own page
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
_kite_due = pages.kite_attention_due
pages.kite_attention_due = lambda data, now: True   # ── KITE_ATTN_HOURS_20261218 ── the hour gate is TC-MONSRV-0174
html = pages.fleet_page(user, devs, snaps, un, now, today, "Telegram", attention=att, series=ser, feed=feed, min_version="12.0.81")
f = app_fleet.facts(user, devs, snaps, un, now, today, attention=att, series=ser, feed=feed, min_version="12.0.81")
pages.kite_attention_due = _kite_due
t = f["totals"]
check("TC-MONSRV-0150 the app's numbers are the website's: fleet MTM, booked after charges, open legs, risk to stops, "
      "machines online / total, machines out of date and alerts to acknowledge read the same as the Fleet page",
      t["mtm"] == 1100 and pages.money(t["mtm"]) in html and t["booked"] == 880 - 460 and pages.money(t["booked"]) in html
      and t["open_legs"] == 1 and t["risk_to_stops"] == 900 and f"If every stop is hit {pages.money(-900)}" in html   # ── UI_FLEET_20261225 ── was "risk to stops +₹900"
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
      and [{k: v for k, v in x.items() if k not in ("id", "detail")} for x in ravi["strategies"]]   # FLEET_STRAT_DETAIL_20261221: + id, detail (TC-MONSRV-0195)
      == [{"name": "Icarus", "mtm": 1500, "open_legs": 1, "closed_trades": 2, "in_trade": True}]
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

# ── FLEET_HERO_20261218 ── (TD-294) closed / open for the app's big number
check("TC-MONSRV-0182 the fleet's closed and open P&L go to the app when they add up to the fleet MTM "
      "(closed +600 and open +500 make +1,100; a machine that sends no open figure and has no open legs counts as 0); "
      "when a machine sends only its MTM they are left out (None), never a pair that does not make the whole",
      (t["realised"], t["unrealised"]) == (600, 500) and t["realised"] + t["unrealised"] == t["mtm"]
      and f2["totals"]["mtm"] == 1200 and f2["totals"]["realised"] is None and f2["totals"]["unrealised"] is None,
      (t, f2["totals"]))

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

# ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary and Health, as data ─────────────────────────────────────
import json as _json            # noqa: E402
from datetime import datetime as _dtm, timedelta as _td   # noqa: E402

import day_analytics as DA      # noqa: E402
import health as HL             # noqa: E402


def _ago(n):
    return (_dtm.strptime(today, "%Y-%m-%d") - _td(days=n)).strftime("%Y-%m-%d")


def _ts(day, hh, mm):           # an IST time on a day
    return _dtm.strptime(f"{day} {hh:02d}:{mm:02d}", "%Y-%m-%d %H:%M").replace(tzinfo=store.IST).timestamp()


with store.conn() as c:         # six earlier days for Ravi and Anbu (Daily Summaries), Ravi's closed legs on them
    for i, (rr, rc, ar, ac) in enumerate([(1200.5, 40, -300, 20), (-800, 35.5, 450.25, 22), (0, 0, 0, 0),
                                          (2400, 60, -1250.5, 30), (-310.5, 15, 0, 0), (990, 33, 75, 10)], start=1):
        dday = _ago(i)
        c.execute("INSERT OR REPLACE INTO day_summary VALUES (?,?,?,?,?)",
                  ("KEY-RAVI", dday, _ts(dday, 15, 31), _json.dumps({"realised": rr, "charges": rc, "closed_trades": 2 if rr else 0}),
                   _json.dumps([{"id": "IC_V2", "codename": "Icarus", "closed_trades": 2 if rr else 0, "realised": rr},
                                {"id": "TMA_V2", "codename": "Timberwolf", "state": "IDLE"}])))
        c.execute("INSERT OR REPLACE INTO day_summary VALUES (?,?,?,?,?)",
                  ("KEY-ANBU", dday, _ts(dday, 15, 32), _json.dumps({"realised": ar, "charges": ac, "closed_trades": 1 if ar else 0}),
                   _json.dumps([{"id": "VET_V1", "codename": "Velvet", "closed_trades": 1 if ar else 0, "realised": ar}])))
        if rr:
            for j_, (sym, net, reason, hh) in enumerate([("CE", rr / 2 + 7.25, "TP", 9), ("PE", rr / 2 - 7.25, "SL <b>", 13)]):
                ets = _ts(dday, hh, 20 + j_)
                x = {"id": f"OLD:{i}:{j_}", "strategy_id": "IC_V2", "symbol": f"NIFTY{sym}", "short": True, "qty": 75,
                     "entry": 100, "exit": 90, "entry_ts": ets, "exit_ts": ets + 1800 + 30 * j_, "open": False,
                     "net": net, "reason": reason}
                c.execute("INSERT OR REPLACE INTO legs VALUES (?,?,?,?,?,?,?,?,?)",
                          ("KEY-RAVI", x["id"], "IC_V2", dday, int(ets), int(x["exit_ts"]), 0, _json.dumps(x), now))
store.store_ledger("KEY-ANBU", [   # Anbu sends its ledger: its analytics read it (counted on the day CLOSED: STATEMENT_20261224)
    {"trade_id": "L1", "strategy_id": "VET_V1", "symbol": "NIFTY23800PE", "direction": "BUY", "qty": 130, "entry_price": 80,
     "exit_price": 92.5, "gross": 1625, "charges": 61.5, "reason": "Target", "group_id": "G1",
     "entry_ts": _ts(_ago(2), 10, 5), "exit_ts": _ts(_ago(1), 9, 40)},
    {"trade_id": "L2", "strategy_id": "VET_V1", "symbol": "NIFTY23900PE", "direction": "BUY", "qty": 130, "entry_price": 70,
     "exit_price": 60, "gross": -1300, "charges": 58, "reason": "SL", "group_id": "G2",
     "entry_ts": _ts(_ago(4), 11, 15), "exit_ts": _ts(_ago(4), 14, 0)}], now)
devs_d = store.devices()


def _an(d_from, d_to, view, pick=()):
    sums = store.day_summaries_between(d_from, d_to)
    sums = [x for x in sums if x["device_key"] in pick] if pick else sums
    legs = store.legs(d_from, d_to, list(pick), None, limit=50000)
    cov = store.ledger_devices()
    a_s, a_l = DA.merge(sums, legs, store.ledger_between(d_from, d_to, list(pick)), cov)
    return sums, legs, (a_s, a_l, cov)


# 0162 · one day
d1 = api.get("/api/v1/app/day", headers=HA).json()
d1r = api.get("/api/v1/app/day", params=[("day", today), ("device", "KEY-RAVI"), ("device", "KEY-NOPE")], headers=HA).json()
d1v = api.get("/api/v1/app/day", params={"day": _ago(1)}, headers=HV).json()
d1n = api.get("/api/v1/app/day")
html1 = pages.day_page(user, devs_d, store.day_summaries(today), store.event_counts(today), today)
rv = next((c_ for c_ in d1.get("cards", []) if c_["key"] == "KEY-RAVI"), {})
mon = _dtm.strptime(today, "%Y-%m-%d") - _td(days=(_dtm.strptime(today, "%Y-%m-%d").weekday() - 2) % 7)   # ── UI_CHECK_20261228 ── (DEF-358) the expiry week starts on Wednesday
check("TC-MONSRV-0162 the Day summary of one day for the app: the website's fleet booked and after charges, machines "
      "reporting, a card per machine (booked, charges, net, closed, open legs and open P&L, events streamed, strategies "
      "that are not IDLE), the quick picks; ticking a machine keeps only it (an unknown one is dropped); a viewer may read "
      "it; no token → 401",
      d1["mode"] == "day" and d1["day"] == today and d1["live"] is True and d1["totals"]["machines"] == 3
      and pages.money(d1["totals"]["booked"]) in html1 and pages.money(d1["totals"]["net"]) in html1
      and [c_["label"] for c_ in d1["cards"]] == ["Anbu main", "Dhivakar VPS", "Ravi <b>"]
      and rv["realised"] == 5591.4999 and rv["charges"] == 123.45 and rv["net"] == 5591.4999 - 123.45
      and rv["closed_trades"] == 2 and rv["open_legs"] == 1 and rv["unrealised"] == 500
      and rv["strategies"] == [{"name": "Icarus", "closed": 2, "booked": 5591.4999, "open_legs": 1, "unrealised": 500}]
      and all(f'{c_["events"]["entries"]} entries, {c_["events"]["exits"]} exits, {c_["events"]["critical"]} critical' in html1
              for c_ in d1["cards"])
      and rv["events"]["critical"] >= 1 and all(pages.money(c_["net"]) in html1 for c_ in d1["cards"])
      and [q_["label"] for q_ in d1["quick"]] == ["Today", "This week", "This month", "Last 30 days"]
      and d1["quick"][0] == {"label": "Today", "from": today, "to": today}
      and d1["quick"][1]["from"] == mon.strftime("%Y-%m-%d") and d1["quick"][3]["from"] == _ago(29)
      and d1r["filters"]["device"] == ["KEY-RAVI"] and [c_["key"] for c_ in d1r["cards"]] == ["KEY-RAVI"]
      and d1r["totals"]["machines"] == 1 and d1v.get("ok") is True and d1v["live"] is False and d1v["day"] == _ago(1)
      and d1n.status_code == 401,
      (d1.get("totals"), rv, d1r.get("filters"), d1n.status_code))

# 0163 · a period (Summary)
d_from, d_to = _ago(6), today
d2 = api.get("/api/v1/app/day", params={"from": d_to, "to": d_from}, headers=HA).json()   # the wrong way round
s2 = store.day_summaries_between(d_from, d_to)
html2 = pages.day_range_page(user, devs_d, s2, store.event_counts(d_from, d_to), d_from, d_to)
long_ = api.get("/api/v1/app/day", params={"from": "2020-01-01", "to": today}, headers=HA).json()
rc2 = next((c_ for c_ in d2.get("cards", []) if c_["key"] == "KEY-RAVI"), {})
check("TC-MONSRV-0163 a period's Day summary for the app: dates put in order; fleet totals, a card per machine (days, net "
      "per day, strategies by booked) and one row per day, newest first, with the total — the same sums as the website "
      "(pages.range_numbers); a period of over 366 days starts 365 days before its end",
      d2["mode"] == "range" and d2["view"] == "summary" and (d2["from"], d2["to"]) == (d_from, d_to)
      and d2["live"] is True and d2["days_with_summary"] == 7 and f'{d2["days_with_summary"]} day(s) with a summary' in html2
      and pages.money(d2["totals"]["booked"]) in html2 and pages.money(-d2["totals"]["charges"]) in html2
      and pages.money(d2["totals"]["net"]) in html2 and d2["totals"]["machines"] == 3
      and [r_["day"] for r_ in d2["by_day"]] == [today] + [_ago(i) for i in range(1, 7)]
      and all(f'<a href="/day?day={r_["day"]}">{r_["day"]}</a></td><td class="r">{r_["machines"]}</td><td class="r">{r_["closed"]}</td>'
              f'<td class="r">{pages.money(r_["booked"])}</td><td class="r">{pages.money(-r_["charges"])}</td>'
              f'<td class="r">{pages.money(r_["net"])}</td>' in html2 for r_ in d2["by_day"])
      and rc2["days"] == 7 and rc2["net_per_day"] == rc2["net"] / 7 and pages.money(rc2["net_per_day"]) in html2
      and [x["name"] for x in rc2["strategies"]] == ["Icarus"] and rc2["strategies"][0]["booked"] == 5591.4999 + 1200.5 - 800 + 2400 - 310.5 + 990
      and long_["from"] == _ago(365) and long_["to"] == today,
      (d2.get("totals"), d2.get("days_with_summary"), rc2.get("days"), long_.get("from")))

# 0164 · the analytics tabs
an_ok, an_bad = [], []
for v_ in ("kpis", "equity", "strategies", "exits", "time", "weekly", "monthly"):
    j_ = api.get("/api/v1/app/day", params={"from": d_from, "to": d_to, "view": v_}, headers=HA).json()
    sums_, legs_, an_ = _an(d_from, d_to, v_)
    h_ = pages.day_range_page(user, devs_d, sums_, store.event_counts(d_from, d_to), d_from, d_to, legs=legs_, view=v_, an=an_)
    a_, days_, trs_ = j_.get("analytics") or {}, DA.daily(an_[0]), DA.trades(an_[1], d_from, d_to)
    if v_ == "kpis":
        k_, kk = a_.get("kpis") or {}, DA.kpis(days_, trs_)
        good = (k_["net"] == kk["net"] and k_["trades"] == kk["trades"] == len(trs_) and pages.money(k_["net"]) in h_
                and f'{k_["win_day_pct"]:.1f}%' in h_ and f'{k_["t_win_pct"]:.1f}%' in h_ and f'{k_["pf_days"]:.2f}' in h_
                and k_["best"] == {"day": kk["best"]["day"], "net": kk["best"]["net"]} and pages.money(-k_["dd"]) in h_
                and k_["avg_hold_min"] == round(kk["avg_hold"] / 60) and DA._hold(kk["avg_hold"]) in h_
                and k_["median_hold_min"] == round(kk["median_hold"] / 60))
    elif v_ == "equity":
        good = ([e_["day"] for e_ in a_["equity"]] == [d["day"] for d in days_] and a_["end"] == sum(d["net"] for d in days_)
                and f'End: {pages.money(a_["end"])}' in h_)
    elif v_ == "strategies":
        st_ = DA.strategies(an_[0], trs_)
        good = ([x["name"] for x in a_["strategies"]] == [x["name"] for x in st_] and len(st_) >= 2
                and all(pages.money(x["booked"]) in h_ and (x["win_pct"] is None or f'{x["win_pct"]:.1f}%' in h_)
                        for x in a_["strategies"]))
    elif v_ == "exits":
        good = ({x["reason"] for x in a_["exits"]} >= {"TP", "SL <b>", "Target", "SL"}
                and all(pages.money(x["net"]) in h_ and pages.money(x["avg"]) in h_ for x in a_["exits"]))
    elif v_ == "time":
        good = (sum(x["trades"] for x in a_["hours"]) == len(trs_) and all(x["label"] in h_ for x in a_["hours"] + a_["weekdays"])
                and all(pages.money(x["net"]) in h_ for x in a_["hours"]))
    else:
        good = (all(x["label"] in h_ and pages.money(x["cum"]) in h_ for x in a_["periods"])
                and a_["periods"][0]["cum"] == sum(d["net"] for d in days_))
    (an_ok if good and j_.get("view") == v_ else an_bad).append(v_)
odd = api.get("/api/v1/app/day", params={"from": d_from, "to": d_to, "view": "<x>"}, headers=HA).json()
oneday = api.get("/api/v1/app/day", params={"from": today, "to": today, "view": "kpis"}, headers=HA).json()
empty = api.get("/api/v1/app/day", params={"from": "2020-01-01", "to": "2020-01-31", "view": "kpis"}, headers=HA).json()
check("TC-MONSRV-0164 the seven analytics tabs for the app (Advanced KPIs, Equity curve, Strategies, Exit reasons, Time "
      "of day, Weekly, Monthly): the website's numbers from the same inputs (day_analytics), percentages / ratios / hold "
      "times as the website prints them; an unknown tab is the Summary; one day has no tabs; a quiet period says so",
      an_ok == ["kpis", "equity", "strategies", "exits", "time", "weekly", "monthly"] and odd["view"] == "summary"
      and "cards" in odd and oneday["mode"] == "day" and empty["analytics"] == {"empty": "No snapshot or trade in this period."},
      (an_bad, odd.get("view"), oneday.get("mode"), empty.get("analytics")))

# 0165 · machines that send their ledger
d5 = api.get("/api/v1/app/day", params={"from": d_from, "to": d_to, "view": "exits"}, headers=HA).json()
d5r = api.get("/api/v1/app/day", params=[("from", d_from), ("to", d_to), ("view", "kpis"), ("device", "KEY-RAVI")],
              headers=HA).json()
k5 = (api.get("/api/v1/app/day", params=[("from", _ago(2)), ("to", _ago(2)), ("view", "kpis")], headers=HA).json())
k6 = api.get("/api/v1/app/day", params=[("from", _ago(1)), ("to", today), ("view", "kpis"), ("device", "KEY-ANBU")],
             headers=HA).json()   # ── STATEMENT_20261224 ── (DEF-247) L1, entered the day before the period, closed in it
check("TC-MONSRV-0165 a machine that sends its ledger is read from it (named in `source`; the others keep their Daily "
      "Summary), its trades counted on the day CLOSED, as on the website (`ledger_by` says so to the app); ticking only other machines names no ledger",
      d5["source"] == {"ledger": ["Anbu main"], "other": ["Dhivakar VPS", "Ravi <b>"]}
      and {"Target", "SL"} <= {x["reason"] for x in d5["analytics"]["exits"]}
      and d5r["source"] == {"ledger": [], "other": ["Ravi <b>"]} and k5["mode"] == "day" and d5.get("ledger_by") == "exit"
      and k6["analytics"]["kpis"]["trades"] == 1 and k6["analytics"]["kpis"]["t_net"] == 1625 - 61.5,
      (d5.get("source"), d5r.get("source"), (k6.get("analytics") or {}).get("kpis", {}).get("trades")))

# 0166 · Health
h0 = api.get("/api/v1/app/health", headers=HA).json()
HL.save_report(_ago(1), "claude", {"summary": "Two quiet machines.", "machines": [
    {"key": "KEY-RAVI", "status": "ok", "text": "fine"}, {"key": "KEY-DHIV", "status": "ok", "text": "fine"}]}, now - 86400)
HL.save_report(today, "claude", {"summary": "One needs a look <script>x</script>", "machines": [
    {"key": "KEY-RAVI", "status": "ok", "text": "fine"},
    {"key": "KEY-ANBU", "status": "attention", "text": "Kite logged out at 09:20 <b>; log in again"}]}, now)
h1 = api.get("/api/v1/app/health", headers=HV).json()
hh = pages.health_page(user, HL.reports(30))
hn = api.get("/api/v1/app/health")
r1 = (h1.get("reports") or [{}])[0]
check("TC-MONSRV-0166 Health for the app: the nightly reports, newest first, each with its ok / need-attention counts and "
      "the machines that need attention first; texts stay plain; a viewer may read it; none yet → an empty list; no "
      "token → 401",
      h0["reports"] == [] and len(h1["reports"]) == 2 and r1["day"] == today and (r1["ok"], r1["attention"]) == (1, 1)
      and f'{today} · 1 ok, 1 need attention' in hh and r1["summary"] == "One needs a look <script>x</script>"
      and [m_["label"] for m_ in r1["machines"]] == ["Anbu main", "Ravi <b>"] and r1["machines"][0]["status"] == "attention"
      and r1["machines"][0]["key"] == "KEY-ANBU" and r1["author"] == "claude" and h1["reports"][1]["attention"] == 0
      and hn.status_code == 401,
      (h0.get("reports"), [(r_.get("day"), r_.get("ok"), r_.get("attention")) for r_ in h1.get("reports", [])]))


# ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) TC-MONSRV-0167…0172: Support in the app ─────────────────────────
import json                    # noqa: E402
from datetime import datetime, timedelta   # noqa: E402
import support as SUP          # noqa: E402
import support_schema as SCH   # noqa: E402

with store.conn() as c:
    c.execute("UPDATE users SET failed=0, locked_until=0")


def check_all(n, conds, d=""):
    """check() over a list of conditions; a failure names the ones that failed (by position)"""
    check(n, all(conds), (f"failed: {[i for i, c_ in enumerate(conds) if not c_]}", d))


def code_now(user="anbu", secret=None):
    """a code the account has not used yet (the account's last step is moved back, instead of waiting 30 s)"""
    secret = secret or sec
    cur = int(time.time() // 30)
    with store.conn() as c:
        c.execute("UPDATE users SET last_totp_step=? WHERE username=?", (cur - 2, user))
    return auth.totp_at(secret, cur)


def wrong_code():
    cur = int(time.time() // 30)
    good = {auth.totp_at(sec, x) for x in range(cur - 2, cur + 3)}
    return next(x for x in ("000000", "111111", "222222", "333333", "444444", "555555") if x not in good)


def machine_answers(key, mid, answer):
    """the machine's next two calls: it picks up what waits for it, then brings answer(q) for each"""
    b = {"key": key, "machine_id": mid, "app_version": "12.0.80", "epoch": "E1", "events": []}
    got = api.post("/api/v1/ingest", json=b).json().get("support") or []
    res = [dict(id=q["id"], **answer(q)) for q in got]
    if res:
        api.post("/api/v1/ingest", json=dict(b, support_results=res))
    return got


def ask(body, h=None):
    return api.post("/api/v1/app/support/KEY-RAVI/ask", headers=h or HA, json=body)


def tab(t, h=None, **q):
    return api.get(f"/api/v1/app/support/KEY-RAVI?tab={t}" + "".join(f"&{k}={v}" for k, v in q.items()), headers=h or HA)


def user_row(name="anbu"):
    with store.conn() as c:
        return dict(c.execute("SELECT failed, locked_until, last_totp_step FROM users WHERE username=?", (name,)).fetchone())


def audit_of(action):
    with store.conn() as c:
        return [tuple(r) for r in c.execute("SELECT username, detail, ip FROM audit WHERE action=? ORDER BY ts", (action,))]


# 0167 · the Support menu and a machine's Support page
sh0 = api.get("/api/v1/app/support", headers=HA).json()
sp_v = tab("logs", HV).json()
sp_a = tab("logs").json()
sp_j = tab("junk").json()
sp_404 = api.get("/api/v1/app/support/KEY-NOPE", headers=HA)
sp_none = api.get("/api/v1/app/support/KEY-RAVI")
sh_none = api.get("/api/v1/app/support")
opts0 = pages._day_options(now, "")
check("TC-MONSRV-0167 Support for the app: the menu lists every machine (its version, when seen, remote support on); a "
      "machine's page has the website's five tabs for an admin and Health only for a viewer (any other tab → Health); "
      "Logs brings its form's defaults (Today, all lines, 400) and the website's day list; an unknown machine → 404; no "
      "token → 401",
      [m_["key"] for m_ in sh0["machines"]] == [d_["key"] for d_ in store.devices()]
      and all(m_["support_on"] is True for m_ in sh0["machines"]) and sh0["machines"][0]["version"] == "12.0.80"
      and sp_v["tab"] == "health" and [t_["key"] for t_ in sp_v["tabs"]] == ["health"]
      and sp_a["tab"] == "logs" and [(t_["key"], t_["label"]) for t_ in sp_a["tabs"]] == pages.SUPPORT_TABS
      and sp_a["form"] == {"day": "", "show": "all", "grep": "", "from": "", "to": "", "tail": "400"}
      and len(sp_a["days"]) == 11 and sp_a["days"][0] == ["", "Today"] and sp_a["days"][-1] == ["backend", "backend.log (the process log)"]
      and all(f'<option value="{v}"' in opts0 and f">{lbl}</option>" in opts0 for v, lbl in sp_a["days"])
      and sp_a["machine"]["label"] == "Ravi <b>" and sp_a["machine"]["support_on"] is True and sp_j["tab"] == "health"
      and sp_404.status_code == 404 and sp_none.status_code == 401 and sh_none.status_code == 401,
      (sp_a.get("form"), sp_a.get("days", [])[:3], [t_.get("key") for t_ in sp_v.get("tabs", [])], sp_404.status_code))

# 0168 · reading needs no code; the answers in the website's words
a_h = ask({"kind": "health"})
a_hv = ask({"kind": "health"}, HV)
a_lv = ask({"kind": "logs"}, HV)
a_k = ask({"kind": "kill", "confirm": "1"})
a_bad = ask({"kind": "logs", "day": "15/12/2026"})
a_l = ask({"kind": "logs", "show": "errors", "day": "yesterday", "grep": "order", "code": "ignored"})
a_ld = ask({"kind": "logs", "list": "1"})
p_pend = tab("health").json()
yday = (datetime.fromtimestamp(now, store.IST).date() - timedelta(days=1)).isoformat()


def _ans168(q):
    if q["kind"] == "health":
        return {"ok": True, "data": {"uptime_s": 120, "feed": {"ok": True}, "support_on": True, "note": None,
                                     "last_errors": ["ERROR x <b>"]}}
    if q["args"].get("list"):
        return {"ok": False, "error": "no logs folder <i>"}
    return {"ok": True, "data": {"file": f"{yday}.log", "matched": 2, "total_lines": 900, "truncated": True,
                                 "lines": ["09:15 ERROR order refused <script>", "09:16 order placed"]}}


machine_answers("KEY-RAVI", "HW-RAVI", _ans168)
h168 = tab("health").json()
l168 = tab("logs").json()
rh = h168["requests"][-1]
rl = next(r_ for r_ in l168["requests"] if r_["summary"].startswith("logs " + yday))
rf = next(r_ for r_ in l168["requests"] if r_["summary"] == "logs list of days")
web_h, web_l, web_f = (pages._support_result(SUP.get(x["id"]), now) for x in (rh, rl, rf))
asks = [x for x in audit_of("support_ask") if x[1].startswith("KEY-RAVI ")]
check("TC-MONSRV-0168 reading needs no code: a health check, a log read (the quick buttons' fields: errors, yesterday) and "
      "the list of days go to the machine as the website sends them, recorded '(from the Scalp app)'; a viewer may run "
      "the health check only; an unknown kind (kill) and a wrong day are refused; waiting ones show ⏳; the answers "
      "come back with the website's own texts (health values as it prints them, log lines with the error ones marked, "
      "a failure's reason)",
      [x.status_code for x in (a_h, a_hv, a_l, a_ld)] == [200, 200, 200, 200] and a_lv.status_code == 403
      and a_k.status_code == 400 and a_bad.status_code == 400 and "YYYY-MM-DD" in a_bad.json()["error"]
      and a_l.json()["summary"] == f"logs {yday} · errors · grep order"
      and all(r_["status"] == "pending" and r_["mark"] == "⏳" for r_ in p_pend["requests"])
      and [r_["who"] for r_ in h168["requests"]] == ["friend", "anbu"]
      and rh["ok"] is True and rh["data"]["kv"] == [["uptime_s", "120"], ["feed", '{"ok": true}'], ["support_on", "True"], ["note", ""]]
      and all(f"<b>{pages.e(k)}</b><span>{pages.e(v)}</span>" in web_h for k, v in rh["data"]["kv"])
      and rh["data"]["errors"] == ["ERROR x <b>"] and pages.e("ERROR x <b>") in web_h
      and rl["data"]["lines"] == [["09:15 ERROR order refused <script>", True], ["09:16 order placed", False]]
      and f'<b class="bad">{pages.e(rl["data"]["lines"][0][0])}</b>' in web_l
      and (rl["data"]["file"], rl["data"]["matched"], rl["data"]["total"], rl["data"]["truncated"]) == (f"{yday}.log", 2, 900, True)
      and f'{yday}.log · 2 of 900 lines · the last 2 shown' in web_l
      and rf["ok"] is False and rf["error"] == "no logs folder <i>" and pages.e("✗ no logs folder <i>") in web_f
      and l168["form"]["show"] == "errors" and l168["form"]["day"] == yday and l168["form"]["grep"] == "order"
      and any(x[1] == "KEY-RAVI health (from the Scalp app)" and x[0] == "friend" for x in asks)
      and any(x[1] == f"KEY-RAVI logs {yday} · errors · grep order (from the Scalp app)" for x in asks)
      and any(x[2] == "app" and x[1].startswith("KEY-RAVI health → ok") for x in audit_of("support_result")),
      (a_l.text[:200], rh.get("data"), rl.get("data", {}).get("lines"), [x[1] for x in asks][-4:]))

# 0169 · every change needs a fresh code: once only, counted toward the lockout; a wrong request never spends it
with store.conn() as c:
    c.execute("UPDATE users SET failed=0, locked_until=0 WHERE username='anbu'")
n_rst0 = len(SUP.listing("KEY-RAVI", ["restart"], 50))
r_nocode = ask({"kind": "restart"})
r_wrong = ask({"kind": "restart", "code": wrong_code()})
f_wrong = user_row()["failed"]
c1 = code_now()
r_ok = ask({"kind": "restart", "confirm": "1", "code": c1})
r_again = ask({"kind": "restart", "code": c1})
c2 = code_now()
r_inv = ask({"kind": "set", "strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE", "code": c2})
r_after = ask({"kind": "set", "path": "global.trade_on", "value": "off", "code": c2})
r_vrst = ask({"kind": "restart", "code": code_now("friend", sec_v)}, HV)
n_rst1 = SUP.listing("KEY-RAVI", ["restart"], 50)
sets169 = [x for x in SUP.listing("KEY-RAVI", ["set"], 50) if x["args"].get("path") == "global.trade_on"]
for _ in range(5):
    ask({"kind": "restart", "code": wrong_code()})
locked = user_row()
r_locked = ask({"kind": "restart", "code": code_now()})
l_locked = login("anbu", "admin-pass-1234", code_now())
with store.conn() as c:
    c.execute("UPDATE users SET failed=0, locked_until=0 WHERE username='anbu'")
check("TC-MONSRV-0169 a change from the app (restart, a setting, the trading switch) needs a fresh 6-digit code: none or a "
      "wrong one → 403 with the reason (not 401: the app stays signed in) and nothing sent; the right one → sent and "
      "audited; the same code again → 403 (a code works once); a wrong request (LIVE without the tick) → 400 and the "
      "code is not spent; a viewer cannot; 5 wrong codes lock the account for 15 minutes, the website's sign-in too",
      r_nocode.status_code == 403 and r_nocode.json().get("code_failed") is True and r_nocode.json()["error"] == server.APP_CODE_FAILED
      and r_wrong.status_code == 403 and f_wrong == 2 and r_ok.status_code == 200
      and r_ok.json()["summary"] == "restart (confirmed with LIVE legs open)" and r_again.status_code == 403
      and r_inv.status_code == 400 and "confirmation box" in r_inv.json()["error"] and r_after.status_code == 200
      and r_vrst.status_code == 403 and len(n_rst1) == n_rst0 + 1 and n_rst1[0]["by"] == "anbu" and n_rst1[0]["via"] == "app"
      and len(sets169) == 1 and sets169[0]["args"]["value"] is False and sets169[0]["summary"] == "set global.trade_on = False"
      and locked["locked_until"] > now and r_locked.status_code == 403 and l_locked.status_code == 401
      and len([x for x in audit_of("code_failed") if x[0] == "anbu"]) >= 7
      and any(x[1] == "KEY-RAVI restart (confirmed with LIVE legs open) (from the Scalp app)" for x in audit_of("support_ask")),
      (r_nocode.status_code, r_wrong.status_code, f_wrong, r_ok.text[:120], r_again.status_code, r_inv.text[:120],
       r_after.status_code, r_vrst.status_code, locked, r_locked.status_code, l_locked.status_code))

# 0170 · Settings: read on opening, laid out as the app's Settings page; Save sends only what changed, with a code
s170a = tab("settings", opened="1").json()["settings"]
s170b = tab("settings").json()["settings"]
sdata = {"version": "12.0.80", "ui_level": "admin", "global_config": {"trade_on": True}, "app_settings": {"theme": "arcade"},
         "entitlements": {"max_lots": 5, "live_trading": False, "strategies": ["VET_V1", "TMA_V2", "BB_V1", "IC_V4"]},
         "mode_key": "trade_execution_mode", "mode_values": ["OFF", "PAPER", "LIVE", "PAPER_LIVE"],
         "strategies": {"VET_V1": {"trade_execution_mode": "PAPER", "quantity": {"lots": 2}, "exits": {"sl": 100, "tp": 80}},
                        "TMA_V2": {"trade_execution_mode": "LIVE", "s1": {"main": {"lots": 1}}},
                        "BB_V1": {"trade_execution_mode": "OFF", "lots": 1}, "IC_V4": {"trade_execution_mode": "OFF"},
                        "SCALP_V1": {"trade_execution_mode": "PAPER"}}}
machine_answers("KEY-RAVI", "HW-RAVI", lambda q: {"ok": True, "data": sdata} if q["kind"] == "settings" else {"ok": True, "data": {}})
s170 = tab("settings").json()["settings"]
s170v = tab("settings", s="VET_V1").json()["settings"]
sreq, setres, refr = server._settings_auto_ask(user, store.device("KEY-RAVI"), time.time(), ask=False)
web170 = pages._settings_view("KEY-RAVI", "", "/machine/KEY-RAVI/support/ask", sreq, setres, time.time(), refr, "VET_V1")
rail_web = re.findall(r'data-sid="([A-Z0-9_]+)"', web170)
FV = {"trade_execution_mode": ["PAPER", "str"], "quantity.lots": ["3", "int"], "exits.sl": ["120", "int"],
      "exits.tp": ["", "int"], "eod_square": ["true", "bool"], "dte_lot_mult": ['{"0": 0, "4+": 2}', "json"]}
c3 = code_now()
v_same = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "VET_V1", "code": c3,
                  "fields": {"trade_execution_mode": ["PAPER", "str"], "quantity.lots": ["2", "int"], "exits.sl": ["100.0", "float"]}})
v_err = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "VET_V1", "code": c3,
                 "fields": {"exits.sl": ["abc", "int"], "quantity.lots": ["4", "int"]}})
v_nocode = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "VET_V1", "fields": FV})
v_ok = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "VET_V1", "fields": FV, "code": c3})
v_live = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "BB_V1", "code": code_now(),
                  "fields": {"trade_execution_mode": ["LIVE", "str"]}})
v_livec = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "BB_V1", "code": code_now(), "confirm": "1",
                   "fields": {"trade_execution_mode": ["LIVE", "str"]}})
v_view = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HV, json={"strategy": "VET_V1", "fields": FV, "code": "123456"})
v_unk = api.post("/api/v1/app/support/KEY-RAVI/save", headers=HA, json={"strategy": "NOPE_V9", "fields": FV, "code": code_now()})
pend170 = [q for q in machine_answers("KEY-RAVI", "HW-RAVI", lambda q: {"ok": True, "data": {"setting": f"{q['args'].get('strategy')}.{q['args'].get('path')}",
                                                                                            "before": None, "after": q["args"].get("value")}})
           if q["kind"] == "set"]
args170 = sorted((q["args"]["strategy"], q["args"]["path"], json.dumps(q["args"]["value"]), q["args"].get("vtype"), bool(q["args"].get("confirm"))) for q in pend170)
s170c = tab("settings").json()["settings"]
check_all("TC-MONSRV-0170 Settings in the app: opening the tab reads the machine's settings by itself (once); the answer comes "
      "as the website's Settings tab lays it out (the global switch, the licensed strategies in the app's order with two or "
      "more switched off folded into Others, the first one not off picked, its groups from the app's own schema and its "
      "config, the app settings, the licence, the files the licence does not show); Save sends only what differs, typed "
      "as the website does (an empty field is left alone), and needs a fresh code; 'Nothing changed' and a wrong value "
      "do not spend the code; LIVE needs the tick; a viewer cannot save; afterwards the changes are listed",
      [s170a["state"] == "pending" and s170b["state"] == "pending" and s170["state"] == "ok" and s170["trade_on"] is True,
       [r_["sid"] for r_ in s170["rail"]] == sorted(["VET_V1", "TMA_V2", "BB_V1", "IC_V4"], key=SCH.ORDER.index),
       [r_["sid"] for r_ in s170["rail"] if not r_["other"]] + [r_["sid"] for r_ in s170["rail"] if r_["other"]] == rail_web,
       [r_["sid"] for r_ in s170["rail"] if r_["other"]] == [x for x in rail_web if x in ("BB_V1", "IC_V4")],
       '<details class="others"' in web170 and s170["pick"] == next(r_["sid"] for r_ in s170["rail"] if r_["cls"] != "off"),
       s170v["pick"] == "VET_V1" and s170v["strategy"]["groups"] == SCH.SCHEMA["VET_V1"],
       s170v["strategy"]["values"]["quantity.lots"] == ["2", "int"] and s170v["strategy"]["values"]["trade_execution_mode"] == ["PAPER", "str"]
       and s170v["strategy"]["cls"] == "paper" and s170v["mode_text"] == pages.MODE_TEXT,
       f'class="modechip paper">PAPER<' in web170 and s170["hidden"] == ["SCALP_V1"] and "SCALP_V1" in web170,
       s170["app_settings"] == [[pages.humanize_app("theme"), "theme", "arcade"]],
       ["live_trading", "OFF"] in s170["entitlements"] and ["max_lots", "5"] in s170["entitlements"],
       s170["version"] == "12.0.80" and s170["today"] is True,
       v_same.status_code == 400 and v_same.json()["error"] == "Nothing changed.",
       v_err.status_code == 400 and v_err.json()["error"] == "exits.sl: must be a number",
       v_nocode.status_code == 403 and v_ok.status_code == 200,
       v_ok.json()["made"] == ["quantity.lots", "exits.sl", "eod_square", "dte_lot_mult"],
       v_live.status_code == 400 and "confirmation box" in v_live.json()["error"] and v_livec.status_code == 200,
       v_view.status_code == 403 and v_unk.status_code == 400 and v_unk.json()["error"].startswith("Read the settings first"),
       args170 == sorted([("VET_V1", "quantity.lots", "3", "int", False), ("VET_V1", "exits.sl", "120", "int", False),
                             ("VET_V1", "eod_square", "true", "bool", False), ("VET_V1", "dte_lot_mult", '{"0": 0, "4+": 2}', "json", False),
                             ("BB_V1", "trade_execution_mode", '"LIVE"', None, True)]),
       {"set VET_V1.exits.sl = 120", "set BB_V1.trade_execution_mode = 'LIVE' (confirmed)"} <= {r_["summary"] for r_ in s170c["changes"]},
       next(r_ for r_ in s170c["changes"] if r_["summary"] == "set VET_V1.quantity.lots = 3")["data"]
       == {"setting": "VET_V1.quantity.lots", "before": "—", "after": "3", "clamped": False, "backup": ""}],
      (s170a.get("state"), [r_.get("sid") for r_ in s170.get("rail", [])], rail_web, s170.get("pick"), v_same.text[:100],
       v_err.text[:100], v_ok.text[:200], v_live.text[:100], args170, [r_.get("summary") for r_ in s170c.get("changes", [])]))

# 0171 · Actions (update / roll back on a VPS, restart) and Audit
server._latest_cache.update(at=time.time(), v="12.0.90", ok=True)
store.store_snapshot("KEY-RAVI", {"day": today, "market_open": True, "vps": True, "totals": {}, "rows": []}, time.time())
act0 = tab("actions").json()
u_ok = ask({"kind": "update", "code": code_now()})
rb_ok = ask({"kind": "rollback", "confirm": "1", "code": code_now()})
rs_ok = ask({"kind": "restart", "confirm": "1", "code": code_now()})


def _ans171(q):
    if q["kind"] == "restart":
        return {"ok": True, "data": {"boot_id": "b1", "exits_in_s": 3, "open_live_legs": 0, "supervised": "systemd"}}
    if q["kind"] in ("update", "rollback"):
        return {"ok": True, "data": {"from_version": "12.0.80", "to_version": "12.0.90" if q["kind"] == "update" else "12.0.79",
                                     "starts_in_s": 5, "open_live_legs": 0}}
    if q["kind"] == "set":
        return {"ok": True, "data": {"setting": "global.trade_on", "before": True, "after": False}}
    return {"ok": True, "data": {}}


machine_answers("KEY-RAVI", "HW-RAVI", _ans171)
act1 = tab("actions").json()
by = {}
for r_ in act1["requests"]:          # newest first: the newest of each kind
    by.setdefault(r_["summary"], r_)
ru, rr, rs = by["update to Min App Ver"], by["roll back to the previous version (confirmed)"], by["restart (confirmed with LIVE legs open)"]
web_u, web_r = pages._support_result(SUP.get(ru["id"]), now), pages._support_result(SUP.get(rs["id"]), now)
aud = tab("audit").json()
server._latest_cache.update(at=0.0, v=None, ok=False)
check_all("TC-MONSRV-0171 Actions in the app: the update box says the machine is a VPS behind Min App Ver; update and roll-back "
      "(each with a fresh code) go out as the website's; restart, update and set answers come back as the website prints "
      "them; Audit lists who did what on this machine, the machine's key left out of the detail; Actions shows the newest 8",
      [act0["update"] == {"is_vps": True, "version": "12.0.80", "min_version": "12.0.90", "behind": True},
       u_ok.status_code == 200 and rb_ok.status_code == 200 and rs_ok.status_code == 200 and len(act1["requests"]) == 8,
       ru["data"] == {"from_version": "12.0.80", "to_version": "12.0.90", "starts_in_s": "5", "open_live_legs": "0"},
       "v12.0.80 → <b>v12.0.90</b>" in web_u,
       rs["data"] == {"boot_id": "b1", "exits_in_s": "3", "open_live_legs": "0", "supervised": "systemd"},
       "boot b1 exits in 3 s · open LIVE legs: 0 · systemd" in web_r,
       rr["ok"] is True and rr["data"]["to_version"] == "12.0.79",
       any(a_["who"] == "anbu" and a_["what"] == "asked" and a_["detail"] == "update to Min App Ver (from the Scalp app)"
              for a_ in aud["audit"]),
       any(a_["what"] == "answered" and a_["detail"].startswith("restart (confirmed with LIVE legs open) → ok") for a_ in aud["audit"])],
      (act0.get("update"), list(by)[:8], ru.get("data"), [(a_["what"], a_["detail"]) for a_ in aud.get("audit", [])][:6]))

# 0172 · every strategy's form starts as the website's: the same fields, values and types (pages._mirror)
bad172, n172 = [], 0
for sid in SCH.SCHEMA:
    for cfg in ({}, {"trade_execution_mode": "LIVE", "legs": [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 12.5},
                                                              {"id": "L2", "action": "BUY", "opt_type": "PE"}],
                     "quantity": {"lots": 2.0}, "exits": {"sl": 100}, "dte_lot_mult": {"0": 0}}):
        offered = [m for g in SCH.SCHEMA[sid] for it in g["items"] for c in it.get("ctls") or [] if c.get("ctl") == "mode" for m in c.get("options") or []]
        if sid == "BB_V3" and cfg:                             # ── BB3_LIVE_20261229 ── Beacon has LIVE now, but no PAPER + LIVE
            assert offered == ["OFF", "PAPER", "LIVE"], offered
        html = pages._mirror(sid, cfg, "", "/x", "trade_execution_mode", ["OFF", "PAPER", "LIVE", "PAPER_LIVE"])
        groups, values, sfx = app_fleet._form(SCH.SCHEMA[sid], cfg)
        web_paths = list(dict.fromkeys(re.findall(r'name="f\.([^"]+)"', html)))
        if web_paths != list(values):
            bad172.append((sid, "paths", web_paths[:5], list(values)[:5]))
            continue
        for path, (raw, vt) in values.items():
            n172 += 1
            ep, er = pages.e(path), pages.e(raw)
            seen = (f'name="t.{ep}" value="{vt}"' in html) and (
                f'name="f.{ep}" value="{er}"' in html or f'<option value="{er}" selected>' in html
                or (raw == "false" and f'name="f.{ep}" value="true">' in html) or raw == "")
            if not seen:
                bad172.append((sid, path, raw, vt))
        for g in groups:
            for it in g["items"]:
                for r in it.get("rows") or []:
                    if r.get("side_text") and f'<td class="{r["side_cls"]}">{r["side_text"]}</td>' not in html:
                        bad172.append((sid, "side", r["side_text"]))
                if it["kind"] == "field" and pages.e(it["label"]) not in html:
                    bad172.append((sid, "label", it["label"]))
        for path, t in sfx.items():
            if pages.e(t) not in html:
                bad172.append((sid, "suffix", path, t))
check("TC-MONSRV-0172 every strategy's Settings form in the app starts as the website's form: the same fields in the same "
      "order (a repeated leg field drawn once per leg, with its label and helper), each control's starting value and type "
      "as the website's form holds them (defaults, a whole number kept apart from a decimal, yes / no, lists as JSON), "
      "the legs' S·CE / B·PE and the suffix texts",
      not bad172 and n172 > 300, (n172, bad172[:6]))

# ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) the app's Fleet page gets a strategy's legs with the dashboard data
_xk = "KEY-RAVI"
_xnow = time.time()
_xday = pages.now_ist_day(_xnow)
_xsnap = {"day": _xday, "market_open": True, "totals": {"gross": 1774.5, "realised": 0.0, "unrealised": 1774.5, "open_legs": 1},
          "rows": [{"id": "VET_V1", "codename": "Velvet", "gross": 1774.5, "realised": 0.0, "unrealised": 1774.5, "open_legs": 1,
                    "closed_trades": 0, "state": "OPEN"},
                   {"codename": "No id", "gross": -50.0, "open_legs": 0, "closed_trades": 1, "state": "CLOSED"}],
          "legs": [{"id": "LIVE:x1", "strategy_id": "VET_V1", "symbol": "NIFTY26D2225550CE", "short": True, "qty": 65, "entry": 133.05,
                    "entry_ts": int(_xnow) - 600, "open": True, "sl": 199.6, "tp": 66.5}],
          "marks": {"LIVE:x1": [105.75, 0]}}
store.store_snapshot(_xk, _xsnap, _xnow - 2)
_xsn, _xdv = store.snapshots(), store.devices()
_xlegs = store.fleet_legs(_xday)
_xf = app_fleet.facts(user, _xdv, _xsn, {}, _xnow, _xday, legs=_xlegs)
_xf0 = app_fleet.facts(user, _xdv, _xsn, {}, _xnow, _xday)
_xst = {x["name"]: x for x in next(m for m in _xf["machines"] if m["key"] == _xk)["strategies"]}
_xst0 = {x["name"]: x for x in next(m for m in _xf0["machines"] if m["key"] == _xk)["strategies"]}
_xr = api.get("/api/v1/app/fleet", headers=HA).json()
_xrs = {x["name"]: x for x in next(m for m in _xr["machines"] if m["key"] == _xk)["strategies"]}
_xd = _xst["Velvet"]["detail"]
check("TC-MONSRV-0195 the app's Fleet data carries, for each strategy of a machine, its id and the website's own detail "
      "(pages.strategy_detail: open legs with price, stop, target and the bar, closed legs, the whole-strategy bar), so "
      "the app shows the same figures as the website's panel; a row with no strategy id, or a caller that passes no "
      "legs, gets none; the data door sends it",
      _xst["Velvet"]["id"] == "VET_V1"
      and _xd == pages.strategy_detail(_xk, _xsn[_xk], _xsnap["rows"][0], _xlegs[_xk])
      and (_xd["open"][0]["name"], _xd["open"][0]["ltp"], _xd["open"][0]["pnl"], _xd["open"][0]["bar"]["text"])
      == ("NIFTY 25550 CE", 105.75, 1774.5, "39.25 pts to target · 93.85 pts to stop")
      and _xd["prices"] is True and _xd["closed"] == [] and _xd["whole"] is None
      and _xst["No id"]["id"] is None and _xst["No id"]["detail"] is None
      and _xst0["Velvet"]["id"] == "VET_V1" and _xst0["Velvet"]["detail"] is None
      and _xrs["Velvet"]["detail"]["open"][0]["sl"] == 199.6 and _xrs["Velvet"]["detail"]["key"] == _xk,
      (_xst, _xrs.get("Velvet")))

# ── FLEET_STRAT_ONE_20261221 ── (DEF-230, DEF-231) the note for a machine on an older app, and the date on an earlier-day leg
_xsn_old = {k: (dict(v, data={a: b for a, b in v["data"].items() if a != "marks"}) if k == _xk else v) for k, v in _xsn.items()}
_xlegs_old = {_xk: [dict(lg, entry_ts=int(_xnow) - 3 * 86400) for lg in _xlegs[_xk] if lg.get("id") == "LIVE:x1"]}
_xver = next(d for d in _xdv if d["key"] == _xk).get("app_version")
_xfo = app_fleet.facts(user, _xdv, _xsn_old, {}, _xnow, _xday, legs=_xlegs_old)
_xdo = next(x for x in next(m for m in _xfo["machines"] if m["key"] == _xk)["strategies"] if x["name"] == "Velvet")["detail"]
check("TC-MONSRV-0199 the app's Fleet data carries the panel's note for a machine whose app sends no live prices (with "
      "the version that machine runs) and, on a leg entered on an earlier day, that date; with prices the note is empty",
      _xver and _xdo["prices"] is False and _xdo["note"].startswith(f"This machine runs v{_xver}, which does not send live prices")
      and _xdo["note"].endswith("Update its app to v12.0.107 or later to see them.")
      and _xdo["open"][0]["ltp"] is None and re.fullmatch(r"\d{1,2} [A-Z][a-z]{2}", _xdo["open"][0]["entry_day"]) is not None
      and _xd["note"] == "" and _xd["open"][0]["entry_day"] == "",
      (_xver, _xdo.get("note"), _xdo["open"][0].get("entry_day")))

# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the entry charges of legs still open, beside Zerodha's own figure
import importlib.util as _ilu   # noqa: E402
_cs = _ilu.spec_from_file_location("charges_model", Path(__file__).resolve().parents[1] / "backend/app/backtest/charges/charges_model.py")
_cm = _ilu.module_from_spec(_cs)
sys.modules["charges_model"] = _cm
_cs.loader.exec_module(_cm)
_real = [("NIFTY2710525300PE", False, 130, 84.7), ("NIFTY2710525500CE", True, 130, 97.225), ("NIFTY2710526200CE", False, 130, 3.5),
         ("NIFTY2710524450PE", False, 130, 3.85), ("NIFTY2710525200CE", True, 65, 178.0), ("NIFTY2710526300CE", False, 65, 2.8)]
_oe = DA.open_entry({"A": [{"symbol": s_, "short": sh_, "qty": q_, "entry": p_} for s_, sh_, q_, p_ in _real],
                     "B": [{"symbol": "NIFTYX", "short": False, "qty": 65, "entry": None}, {"symbol": "NIFTYY", "short": True, "qty": 65, "entry": 10}]})
_full = _cm._calc(entry_price=100.0, exit_price=80.0, qty=650, direction="SHORT")
_two = DA.entry_charges({"symbol": "NIFTYZ", "short": True, "qty": 650, "entry": 100.0}) + DA.entry_charges({"symbol": "NIFTYZ", "short": False, "qty": 650, "entry": 80.0})
check("TC-MONSRV-0204 the entry charges of open legs: the six legs open on 31 Dec 2026 cost ₹193.56, what Zerodha showed above the "
      "app's figure; the rates are the app's own (a sale and a purchase together = its charges for the round trip), BSE's for a "
      "Sensex option; a leg without a price makes the sum unknown, never too low",
      _oe["A"] == {"legs": 6, "charges": 193.56} and _oe["B"] == {"legs": 2, "charges": None} and abs(_two - _full.total_charges) < 0.01
      and DA.EXCHANGE == _cm.EXCHANGE_RATES and DA.entry_charges({"symbol": "SENSEX26DEC82200PE", "qty": 20, "entry": 400})
      < DA.entry_charges({"symbol": "NIFTY26DEC25000PE", "qty": 20, "entry": 400}), (_oe, _two, _full.total_charges))
_t0, _dy = time.time(), [(_dtm.strptime(today, "%Y-%m-%d") - _td(days=n_)).strftime("%Y-%m-%d") for n_ in range(6)]
with store.conn() as c:
    c.execute("INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) "
              "SELECT 'KEY-OPN', 'Open legs', tier, first_seen, last_seen, epoch, relay, 'in' FROM devices WHERE key='KEY-RAVI'")
    for d_ in (_dy[0], _dy[3]):
        c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES (?,?,?,?,?)",
                  ("KEY-OPN", d_, _t0, _json.dumps({"realised": 100, "charges": 50, "closed_trades": 1, "open_legs": 1, "unrealised": 5}), "[]"))
    for id_, en_, ex_, up_ in (("held", 4, None, _t0), ("later", 4, 1, _t0 - 86400), ("before", 5, 4, _t0 - 4 * 86400),
                               ("lost", 4, None, _t0 - 2 * 86400), ("new", 0, None, _t0)):
        xo = {"id": id_, "symbol": "NIFTYTEST", "short": True, "qty": 65, "entry": 100.0, "open": ex_ is None}
        c.execute("INSERT OR REPLACE INTO legs (device_key, leg_id, strategy_id, day, entry_ts, exit_ts, is_open, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  ("KEY-OPN", id_, "IC_V4", _dy[en_ if ex_ is None else ex_], int(_ts(_dy[en_], 10, 0)), int(_ts(_dy[ex_], 10, 0)) if ex_ is not None else None,
                   int(ex_ is None), _json.dumps(xo), up_))
_ids = [sorted(x["id"] for x in store.legs_open_at(d_, ["KEY-OPN"]).get("KEY-OPN", [])) for d_ in (_dy[0], _dy[3], _dy[5])]
_P = {"day": {"day": today, "device": "KEY-OPN"}, "range": {"from": _dy[5], "to": today, "device": "KEY-OPN"}, "past": {"from": _dy[5], "to": _dy[3], "device": "KEY-OPN"}}
_jo = {k: api.get("/api/v1/app/day", params=v, headers=HA).json()["cards"][0] for k, v in _P.items()}
_one = DA.entry_charges({"symbol": "NIFTYTEST", "short": True, "qty": 65, "entry": 100.0})
_x3 = [store.day_summaries_between(_dy[5], today), store.day_summaries(today)]
_dv = store.devices()
_hr = pages.day_range_page(user, _dv, _x3[0], {}, _dy[5], today, open_entry={"KEY-OPN": {"legs": 1, "charges": 23.6}, "KEY-RAVI": {"legs": 2, "charges": None}})
_hd = pages.day_page(user, _dv, _x3[1], {}, today, open_entry={"KEY-OPN": {"legs": 3, "charges": 193.57}})
check("TC-MONSRV-0205 the Day summary's line 'Entry charges on N open legs', for one day and for a period: the legs open at its end "
      "(now, for today), with one closed later, without one closed before or one the machine stopped reporting; Charges and Net stay "
      "as they were; a machine without open legs has no line, an unknown sum is a dash",
      _ids == [["held", "new"], ["held", "later", "lost"], ["before"]]
      and _jo["day"]["open_entry"] == _jo["range"]["open_entry"] == {"legs": 2, "charges": round(2 * _one, 2)}
      and _jo["past"]["open_entry"] == {"legs": 3, "charges": round(3 * _one, 2)}
      and (_jo["range"]["charges"], _jo["range"]["net"], _jo["day"]["net"]) == (100, 100, 50)
      and "Entry charges on 1 open leg: <b>" + pages.money(-23.6) in _hr and "Entry charges on 2 open legs: <b>—</b>" in _hr
      and _hr.count("Entry charges on ") == 2 and "Entry charges on 3 open legs: <b>" + pages.money(-193.57) in _hd
      and _hd.count("Entry charges on ") == 1, (_ids, {k: v.get("open_entry") for k, v in _jo.items()}, _one))

uv.should_exit = True
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
