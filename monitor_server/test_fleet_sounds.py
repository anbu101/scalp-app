# monitor_server/test_fleet_sounds.py — ── FLEET_SOUNDS_20261217 ── (TD-265) TC-MONSRV-0174…0180
#
# The Fleet Monitor's alert sounds (sounds.py): which sound an event gets (entries, positive / negative exits, criticals;
# none for an Iron Condor's wings), the feed both doors answer (the cursor, the fleet's machines only, no catch-up
# replays, offline notices), the two routes (website session / app token), and the website's ♪ on every signed-in page.
# The events are the shapes the machines really sent (monitor.db, 15–16 Dec 2026). The website's player itself runs in
# jsdom in frontend/scripts/test_fleet_sounds.mjs (TC-MONSRV-0181).
# Real FastAPI app under uvicorn on a free local port, a throw-away monitor.db and a fake licenses.db.
#   python3 monitor_server/test_fleet_sounds.py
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
TMP = Path(tempfile.mkdtemp(prefix="monsrv_snd_"))
(TMP / "secrets").mkdir()
atexit.register(shutil.rmtree, TMP, True)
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
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [
        ("KEY-DHIV", "Dhivakar VPS", "ADMIN", "HW-DHIV", 0),
        ("KEY-RAVI", "Ravi", "STANDARD", "HW-RAVI", 0),
        ("KEY-GONE", "Left the fleet", "STANDARD", "HW-GONE", 0)])

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import auth       # noqa: E402
import pages      # noqa: E402
import relay      # noqa: E402
import server     # noqa: E402
import sounds     # noqa: E402
import store      # noqa: E402
import trade_relay  # noqa: E402

relay._ensure_worker = lambda: None          # nothing is sent
trade_relay.add = lambda *a, **k: 0

# ── the events as the machines sent them (monitor.db, 15–16 Dec 2026) ─────────────────────────────────────────────────
IC4_ENTRY = {"strategy_id": "IC_V4", "codename": "Icefield", "expiry": "2026-12-22", "lots": None, "legs": [
    {"leg_id": "L1", "action": "SELL", "opt_type": "CE", "symbol": "NIFTY26D2226100CE", "qty": 130, "entry_price": 93.0},
    {"leg_id": "L2", "action": "SELL", "opt_type": "PE", "symbol": "NIFTY26D2225650PE", "qty": 130, "entry_price": 96.45},
    {"leg_id": "L3", "action": "BUY", "opt_type": "CE", "symbol": "NIFTY26D2227000CE", "qty": 130, "entry_price": 3.95},
    {"leg_id": "L4", "action": "BUY", "opt_type": "PE", "symbol": "NIFTY26D2224700PE", "qty": 130, "entry_price": 3.95}]}


def leg_exit(sid, side, pnl, reason="SL"):
    return {"strategy_id": sid, "codename": "Icefield", "symbol": "NIFTY26D1525650PE", "side": side, "qty": 65,
            "entry_price": 3.65, "exit_price": 0.1, "pnl": pnl, "reason": reason, "note": None}


VET_EXIT = {"strategy_id": "VET_V1", "codename": "Velvet", "expiry": "2026-12-15", "reason": "FLIP", "pnl": -1495.0, "legs": [
    {"leg_id": "L1", "action": "SELL", "opt_type": "CE", "symbol": "NIFTY26D1525850CE", "entry_price": 62.25, "exit_price": 85.7},
    {"leg_id": "L2", "action": "BUY", "opt_type": "CE", "symbol": "NIFTY26D1526150CE", "entry_price": 3.9, "exit_price": 4.35}]}
TW_EXIT = {"strategy_id": "TMA_V2", "codename": "Timberwolf", "symbol": "NIFTY26D1525850CE", "side": "CE", "qty": None,
           "entry_price": 196.5, "exit_price": 124.35, "pnl": 4371.68, "reason": "XOVER · spread net incl hedge · hedge exit @1.75"}
TW_KICKER = {"strategy_id": "TMA_V2", "codename": "Timberwolf", "symbol": "NIFTY26D2226000PE", "side": "PE", "qty": 130,
             "entry_price": 61.2, "action": "BUY", "note": "weekend kicker · no stop · sold on the next session (09:20 candle)"}

C = sounds.classify
cases = {
    "IC entry basket (4 legs, wings inside)": (C("GROUP_ENTRY", "IC_V4", None, IC4_ENTRY), "entry"),
    "Icefield L1 exit +5,210": (C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L1", 5209.75, "EOD_MTC")), "win"),
    "Icefield L2 exit −6,988": (C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L2", -6987.5)), "loss"),
    "Icefield L2A (a re-entry, bought) entry": (C("TRADE_ENTRY", "IC_V4", None, leg_exit("IC_V4", "L2A", None)), "entry"),
    "Icefield L2A exit −3,211": (C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L2A", -3211.0)), "loss"),
    "Velvet 2-leg exit −1,495 (its wing inside)": (C("GROUP_EXIT", "VET_V1", None, VET_EXIT), "loss"),
    "Velvet 2-leg exit +6,636": (C("GROUP_EXIT", "VET_V1", None, {**VET_EXIT, "pnl": 6636.0}), "win"),
    "Timberwolf spread exit +4,372": (C("TRADE_EXIT", "TMA_V2", None, TW_EXIT), "win"),
    "Timberwolf weekend kicker (a BUY, not a wing)": (C("TRADE_ENTRY", "TMA_V2", None, TW_KICKER), "entry"),
    "an exit at exactly zero": (C("TRADE_EXIT", "TMA_V2", None, {**TW_EXIT, "pnl": 0}), "loss"),
    "an exit with no P&L": (C("TRADE_EXIT", "TMA_V2", None, {**TW_EXIT, "pnl": None}), "loss"),
    "a basket exit with no P&L of its own: its legs' sum (+40)": (
        C("GROUP_EXIT", "TSG_V2", None, {"legs": [{"leg_id": "L1", "pnl": 100}, {"leg_id": "L2", "pnl": -60}]}), "win"),
    "a basket exit with no P&L anywhere": (C("GROUP_EXIT", "TSG_V2", None, {"legs": [{"leg_id": "L1"}]}), "loss"),
}
bad174 = {k: v for k, v in cases.items() if v[0] != v[1]}
check("TC-MONSRV-0174 the sound an entry or exit gets: an entry (a basket is one entry) → Entries; an exit above zero → "
      "Positive exits; zero, below zero or not known → Negative exits; a basket without its own P&L sums its legs'; "
      "Velvet's and Timberwolf's exits (their wing closed inside) sound by the spread's P&L", not bad174, bad174)

wings = {
    "Icefield L4 exit −231 (EOD)": C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L4", -230.75, "EOD")),
    "Icefield L3 exit −247 (EOD)": C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L3", -247.0, "EOD")),
    "Icarus L4 exit +224 (NEXT_OPEN)": C("TRADE_EXIT", "IC_V2", None, leg_exit("IC_V2", "L4", 224.25, "NEXT_OPEN")),
    "Ionic L3 wing bought alone": C("TRADE_ENTRY", "IC_V3", None, leg_exit("IC_V3", "l3", None)),
    "an IC wing re-entry L4A": C("TRADE_EXIT", "IC_V4", None, leg_exit("IC_V4", "L4A", -12.0)),
    "an IC basket of only wings": C("GROUP_EXIT", "IC_V2", None, {"pnl": -300, "legs": [{"leg_id": "L3"}, {"leg_id": "L4"}]}),
}
not_wings = {
    "a non-IC strategy's leg called L3": C("TRADE_EXIT", "SCALP_V3", None, leg_exit("SCALP_V3", "L3", 50.0)),
    "an IC leg L1A": C("TRADE_EXIT", "IC_V2", None, leg_exit("IC_V2", "L1A", -1882.0)),
    "an IC basket with a short leg and its wings": C("GROUP_EXIT", "IC_V2", None,
                                                     {"pnl": 900, "legs": [{"leg_id": "L1"}, {"leg_id": "L3"}]}),
}
check("TC-MONSRV-0175 no sound for a wing: an Iron Condor's (Icarus, Ionic, Icefield) leg L3 or L4, or its re-entry, "
      "entered or closed on its own, whatever its P&L, or a basket of only those legs; an IC short (L1, L1A …), an IC "
      "basket with a short in it, and another strategy's leg named L3 still sound",
      all(v is None for v in wings.values()) and all(v is not None for v in not_wings.values()), (wings, not_wings))

crit = {
    ("CRITICAL", "error"): "critical", ("CRITICAL", "warning"): "critical", ("CRITICAL", None): "critical",
    ("CRITICAL", "info"): None, ("ORDER_REJECTED", "error"): "critical", ("ORDER_REJECTED", None): "critical",
    ("SYSTEM_ALERT", "info"): None, ("SYSTEM_ALERT", "warning"): None, ("SYSTEM_ALERT", "error"): "critical",
    ("SYSTEM_ALERT", "critical"): "critical", ("SOMETHING_NEW", "error"): None,
}
got = {k: C(k[0], "IC_V4", k[1], {"message": "x"}) for k in crit}
check("TC-MONSRV-0176 the critical sound: a CRITICAL or an order rejected (not the info ones, such as the 15:51 parity "
      "report), a system alert of severity error; the Kite reminders (info / warning) and unknown kinds make none",
      got == crit, {k: (got[k], crit[k]) for k in crit if got[k] != crit[k]})

# ── the feed ──────────────────────────────────────────────────────────────────────────────────────────────────────────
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
SEQ = {"n": 0}


def ingest(key, mid, events):
    evs = []
    for ts, kind, data in events:
        SEQ["n"] += 1
        evs.append({"seq": SEQ["n"], "ts": ts, "kind": kind, "data": data})
    return api.post("/api/v1/ingest", json={"key": key, "machine_id": mid, "app_version": "12.0.85", "epoch": "E1",
                                            "events": evs})


now = time.time()
ingest("KEY-DHIV", "HW-DHIV", [(now - 600, "GROUP_ENTRY", IC4_ENTRY)])     # before any page opened
ingest("KEY-GONE", "HW-GONE", [(now - 5, "TRADE_ENTRY", TW_KICKER)])
store.set_membership("KEY-GONE", "out")
first = sounds.feed("", "", time.time())
c0 = first["after"]
t0 = time.time()
ingest("KEY-DHIV", "HW-DHIV", [(t0 - 2, "GROUP_ENTRY", IC4_ENTRY),
                               (t0 - 1, "TRADE_EXIT", leg_exit("IC_V4", "L3", -247.0, "EOD")),
                               (t0 - 1, "TRADE_EXIT", leg_exit("IC_V4", "L1", 5209.75, "EOD_MTC")),
                               (t0 - 1, "CRITICAL", {"severity": "info", "message": "🧪 Parity · 16 Dec"}),
                               (t0, "CRITICAL", {"severity": "error", "message": "RELAY_DOWN: All order relays are DOWN"}),
                               (t0 - 900, "TRADE_EXIT", leg_exit("IC_V4", "L2", -6987.5))])   # caught up late: no sound
ingest("KEY-RAVI", "HW-RAVI", [(t0, "GROUP_EXIT", VET_EXIT)])
ingest("KEY-GONE", "HW-GONE", [(t0, "TRADE_EXIT", TW_EXIT)])                 # not in the fleet: no sound
f1 = sounds.feed(c0, first["t"], time.time())
f2 = sounds.feed(f1["after"], f1["t"], time.time())
reset = sounds.feed(f1["after"] + 1000, f1["t"], time.time())
got1 = [(x["machine"], x["sound"]) for x in f1["sounds"]]
old_max, sounds.MAX_ROWS = sounds.MAX_ROWS, 2
pages_read, cur, paged = [], {"after": c0, "t": first["t"]}, []
for _ in range(8):                       # 2 events a page: the gap is read page by page until it has caught up
    cur = sounds.feed(cur["after"], cur["t"], time.time())
    pages_read.append(cur["after"])
    paged += [x["sound"] for x in cur["sounds"]]
    if cur["after"] == f1["after"]:
        break
sounds.MAX_ROWS = old_max
check("TC-MONSRV-0177 the feed: a page just opened gets the cursor only (nothing from before, nothing replayed); then "
      "each new event of a machine in the fleet once, with its machine and summary: the basket entry, the IC L1 win, "
      "the relays-down critical, Velvet's loss; not the wing, not the info parity report, not an event that happened "
      "15 min before it arrived, not a machine out of the fleet; the next ask brings nothing twice; a cursor past the "
      "last event starts afresh; a long gap is read in pages and goes on from where it stopped",
      first["sounds"] == [] and first["after"] >= 2
      and got1 == [("Dhivakar VPS", "entry"), ("Dhivakar VPS", "win"), ("Dhivakar VPS", "critical"), ("Ravi", "loss")]
      and all(x["id"].startswith("e") and x["key"] in ("KEY-DHIV", "KEY-RAVI") for x in f1["sounds"])
      and "Icefield exit NIFTY26D1525650PE L1" in f1["sounds"][1]["text"] and "RELAY_DOWN" in f1["sounds"][2]["text"]
      and f2["sounds"] == [] and f2["after"] == f1["after"] and reset["sounds"] == [] and reset["after"] == f1["after"]
      and pages_read[0] == c0 + 2 and len(pages_read) >= 3 and pages_read[-1] == f1["after"]
      and paged == ["entry", "win", "critical", "loss"],
      (first, got1, f1["sounds"][:2], f2, reset, c0, pages_read, paged))

# offline notices (the watcher's table): sound once, in-fleet machines only, not old ones
watcher_rows = [("offline:KEY-RAVI", time.time()), ("offline:KEY-GONE", time.time()),
                ("offline:KEY-DHIV", time.time() - 900), ("summary:2026-12-17", time.time())]
o0 = sounds.feed(f1["after"], f1["t"], time.time())
with store.conn() as c:
    c.executemany("INSERT OR REPLACE INTO notices (key, ts, detail) VALUES (?,?,'')", watcher_rows)
time.sleep(0.01)
o1 = sounds.feed(o0["after"], o0["t"] - 0.005, time.time())
o2 = sounds.feed(o1["after"], o1["t"], time.time())
check("TC-MONSRV-0178 a machine going offline in market hours (the watcher's offline notice) sounds critical once, "
      "for a machine in the fleet; not again on the next ask, not one recorded long ago, not other notices",
      [(x["machine"], x["sound"]) for x in o1["sounds"]] == [("Ravi", "critical")]
      and o1["sounds"][0]["id"].startswith("oKEY-RAVI:") and "Offline" in o1["sounds"][0]["text"] and o2["sounds"] == [],
      (o1, o2))

# ── the routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
sec = auth.add_user("anbu", "admin-pass-1234", "admin")
sec_v = auth.add_user("friend", "viewer-pass-123")
step = int(time.time() // 30)
web = auth.login("anbu", "admin-pass-1234", auth.totp_at(sec, step), "127.0.0.1")
app_tok = api.post("/api/v1/app/login", json={"username": "friend", "password": "viewer-pass-123",
                                              "code": auth.totp_at(sec_v, step)}).json().get("token", "")
q = {"after": str(c0), "t": str(first["t"])}
w_none = api.get("/api/v1/sounds", params=q)
w_ok = api.get("/api/v1/sounds", params=q, cookies={auth.COOKIE: web["token"]})
w_bearer = api.get("/api/v1/sounds", params=q, headers={"Authorization": f"Bearer {app_tok}"})
a_none = api.get("/api/v1/app/sounds", params=q)
a_cookie = api.get("/api/v1/app/sounds", params=q, cookies={auth.COOKIE: app_tok})
a_ok = api.get("/api/v1/app/sounds", params=q, headers={"Authorization": f"Bearer {app_tok}"})
a_junk = api.get("/api/v1/app/sounds", params={"after": "x' OR 1=1", "t": "nan"}, headers={"Authorization": f"Bearer {app_tok}"})
check("TC-MONSRV-0179 the website asks with its session cookie (/api/v1/sounds), the app with its Bearer token "
      "(/api/v1/app/sounds), a viewer account too; the other way round, or nothing → 401; both give the same sounds; "
      "a cursor that is not a number gets the cursor only",
      [x.status_code for x in (w_none, w_bearer, a_none, a_cookie)] == [401, 401, 401, 401]
      and w_ok.status_code == 200 and a_ok.status_code == 200
      and [x["id"] for x in w_ok.json()["sounds"]] == [x["id"] for x in a_ok.json()["sounds"]]
      and [x["sound"] for x in a_ok.json()["sounds"]][:4] == ["entry", "win", "critical", "loss"]
      and a_junk.status_code == 200 and a_junk.json()["sounds"] == [],
      ([x.status_code for x in (w_none, w_ok, w_bearer, a_none, a_cookie, a_ok)], a_ok.text[:300], a_junk.text[:200]))

# ── the website's ♪ ─────────────────────────────────────────────────────────────────────────────────────────────────
ck = {auth.COOKIE: web["token"]}
paths = ["/", "/alerts", "/trades", "/timeline", "/day", "/support", "/health"]
htmls = {p: api.get(p, cookies=ck) for p in paths}
login_html = api.get("/login").text
js_url = re.search(r'src="(/static/app\.js\?v=[0-9a-f]+)"', htmls["/"].text)
js = api.get(js_url.group(1)).text if js_url else ""
css_url = re.search(r'href="(/static/app\.css\?v=[0-9a-f]+)"', htmls["/"].text)
css = api.get(css_url.group(1)).text if css_url else ""
fe = (HERE.parent / "frontend" / "src" / "pages" / "fleetSoundKit.js").read_text(encoding="utf-8")
fe_tones = fe.split("/*TONES*/")[1].split("/*END*/")[0]
panel = sounds.panel_html()
m_t = re.search(r"var T=(\{.*?\}),ORDER=", js)
web_tones = json.loads(m_t.group(1)) if m_t else None
check("TC-MONSRV-0180 every signed-in page of the website has the ♪ in its header with the panel (Play sounds; "
      "Entries, Positive exits, Negative exits, Critical alerts, each with a Test) and the box that shows what played; "
      "the sign-in page has none; the page's script plays the same four tones as the app (its copy in "
      "fleetSoundKit.js is the portal's, character for character) and asks /api/v1/sounds; no inline style (the CSP)",
      all(r.status_code == 200 and 'id="snd"' in r.text and 'id="sndp"' in r.text and 'id="sndt"' in r.text
          and r.text.count('data-test="') == 4 for r in htmls.values())
      and 'id="snd"' not in login_html and "FLEET_SOUNDS_20261217" in js and "/api/v1/sounds" in js
      and web_tones == sounds.TONES and fe_tones == json.dumps(sounds.TONES, separators=(",", ":"))
      and ".sndp{" in css and " style=" not in panel,
      ({p: r.status_code for p, r in htmls.items()}, bool(js_url), web_tones == sounds.TONES, fe_tones[:80]))

uv.should_exit = True
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
