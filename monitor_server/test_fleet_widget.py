# monitor_server/test_fleet_widget.py — ── FLEET_WIDGET_20261223 ── (TD-330) TC-WIDGET-0001..0005
# The iPhone widget's address and its key, end to end on the real FastAPI app under uvicorn on a free local port, with
# throw-away databases.   python3 monitor_server/test_fleet_widget.py
import atexit
import json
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
TMP = Path(tempfile.mkdtemp(prefix="monsrv_widget_"))
(TMP / "secrets").mkdir()
atexit.register(shutil.rmtree, TMP, True)
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
sys.path.insert(0, str(HERE))
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [("KEY-RAVI", "Ravi VPS", "STANDARD", "HW-RAVI", 0),
                                                              ("KEY-DHIV", "Dhivakar VPS", "ADMIN", "HW-DHIV", 0)])

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import auth       # noqa: E402
import pages      # noqa: E402
import relay      # noqa: E402
import server     # noqa: E402
import support    # noqa: E402

relay._ensure_worker = lambda: None          # nothing is sent
FAILS, OK = [], [0]


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(200):
    if uv.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{PORT}"


def row(sid, name, gross, legs):
    return {"id": sid, "codename": name, "state": "OPEN" if legs else "CLOSED", "gross": gross, "open_legs": legs, "closed_trades": 1}


def ingest(key, hw, totals, rows, broker, events=()):
    r = httpx.post(BASE + "/api/v1/ingest", json={
        "key": key, "machine_id": hw, "app_version": "12.0.116", "epoch": "E1", "events": list(events),
        "snapshot": {"day": pages.now_ist_day(), "market_open": True, "totals": totals, "rows": rows, "broker": broker}})
    assert r.status_code == 200, r.text


ingest("KEY-DHIV", "HW-DHIV", {"gross": -8391.5, "realised": -12000.0, "unrealised": 3608.5, "charges": 800.0, "open_legs": 5},
       [row("IC_V4", "Icefield", -8456.5, 5), row("VET_V1", "Velvet", 65.0, 0)], {"logged_in": True, "trade_ready": True, "checked_at": time.time()})
ingest("KEY-RAVI", "HW-RAVI", {"gross": 1000.25, "realised": 0.0, "unrealised": 1000.25, "charges": 0.0, "open_legs": 2},
       [row("VET_V1", "Velvet", 1000.25, 2)], {"logged_in": False, "trade_ready": False, "checked_at": time.time()})

sec = auth.add_user("anbu", "admin-pass-12345", "admin")
sess = auth.login("anbu", "admin-pass-12345", auth.totp_at(sec, int(time.time() // 30)), "127.0.0.1")
web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
web.cookies.set(auth.COOKIE, sess["token"])
csrf = auth.session(sess["token"])["csrf"]


def bearer(tok):
    return {"Authorization": "Bearer " + tok}


def make(scope):
    r = web.post("/machine/KEY-DHIV/support/token", data={"csrf": csrf, "action": "new", "label": "iPhone", "scope": scope})
    return re.search(r"(s[sw]t_[A-Za-z0-9_-]{20,})", r.text).group(1), r.text


wtok, wpage = make("widget")
rtok, rpage = make("read")
ftok, _ = make("full")

# ── TC-WIDGET-0001 the key on Support → Actions
form = web.get("/machine/KEY-DHIV/support?tab=actions").text
check("TC-WIDGET-0001 Support → Actions offers 'phone widget (fleet summary only)'; its key starts with swt_, is shown once with where "
      "to paste it, and is listed as 'phone widget'; the other two kinds keep their sst_ key and their words",
      wtok.startswith("swt_") and rtok.startswith("sst_") and ftok.startswith("sst_") and 'value="widget"' in form
      and "Scalp Fleet in Scriptable" in wpage and "scalp-support token save" not in wpage and "scalp-support token save" in rpage
      and wtok not in form and "<td>phone widget</td>" in form and "<td>read only</td>" in form and "<td>read and change</td>" in form, wtok[:4])

# ── TC-WIDGET-0002 what it answers: the website's own numbers, nothing private
j = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok))
d = j.json()
app = httpx.get(BASE + "/api/v1/app/fleet", headers=bearer(sess["token"])).json()
blob = json.dumps(d)
check("TC-WIDGET-0002 the answer carries the Fleet page's own totals, machines (a problem first), strategies with their open legs, the day's "
      "line and what needs attention, and no licence key, account name or legs",
      j.status_code == 200 and d["ok"] and all(d["totals"][k] == app["totals"][k] for k in d["totals"]) and d["totals"]["open_legs"] == 7
      and [m["label"] for m in d["machines"]] == ["Ravi VPS", "Dhivakar VPS"] and d["machines"][0]["kite"] == "out"
      and {x["name"]: x["open_legs"] for x in d["strategies"]} == {"Velvet": 2, "Icefield": 5} and d["series"] == app["fleet_series"]
      and d["attention_count"] == len(app["attention"]) + app["attention_more"] and j.headers.get("cache-control") == "no-store"
      and not re.search(r"KEY-|HW-|anbu|detail|username", blob), blob)

# ── TC-WIDGET-0003 the key opens nothing else
doors = [("GET", "/api/v1/app/fleet"), ("GET", "/api/v1/support/machines"), ("GET", "/api/v1/support/digest"), ("GET", "/api/v1/app/trades"),
         ("POST", "/api/v1/support/KEY-DHIV/ask"), ("POST", "/api/v1/support/report"), ("GET", "/api/v1/app/support/KEY-DHIV")]
codes = {p: httpx.request(m, BASE + p, headers=bearer(wtok), json={"kind": "logs"} if m == "POST" else None).status_code for m, p in doors}
home = httpx.get(BASE + "/", headers=bearer(wtok), follow_redirects=False)
check("TC-WIDGET-0003 the widget key is refused by every other address (support, settings, restart, logs, the app's pages, the website)",
      all(c == 401 for c in codes.values()) and home.status_code in (302, 303, 307), (codes, home.status_code))

# ── TC-WIDGET-0004 who is refused
other = {n: httpx.get(BASE + "/api/v1/widget", headers=h).status_code for n, h in {
    "none": {}, "junk": bearer("swt_" + "x" * 40), "read": bearer(rtok), "full": bearer(ftok), "session": bearer(sess["token"])}.items()}
old = support.check_token(wtok)              # what every door did before this change: only an sst_ key is looked up
tid = next(t["id"] for t in support.list_tokens("anbu") if t["scope"] == "widget")
web.post("/machine/KEY-DHIV/support/token", data={"csrf": csrf, "action": "revoke", "token_id": tid})
gone = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok)).status_code
wtok2, _ = make("widget")
live = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code
with sqlite3.connect(TMP / "monitor.db") as c:
    c.execute("UPDATE users SET disabled=1 WHERE username='anbu'")
off = httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code
with sqlite3.connect(TMP / "monitor.db") as c:
    c.execute("UPDATE users SET disabled=0 WHERE username='anbu'")
check("TC-WIDGET-0004 the address refuses no key, a made-up key, a support token and a website sign-in; a revoked key and the key of a "
      "switched-off account stop working at once", all(v == 401 for v in other.values()) and old is None and gone == 401 and live == 200 and off == 401,
      (other, old, gone, live, off))

# ── TC-WIDGET-0005 a runaway phone
hits = [httpx.get(BASE + "/api/v1/widget", headers=bearer(wtok2)).status_code for _ in range(server.INGEST_PER_MIN + 3)]
check("TC-WIDGET-0005 more than 60 requests a minute with one key answer 429", hits[0] == 200 and hits[-1] == 429, hits[-5:])

if "--answer" in sys.argv:                   # the widget's own test data can be checked against a real answer
    print("ANSWER " + blob)
uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
