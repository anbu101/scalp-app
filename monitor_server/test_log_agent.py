# monitor_server/test_log_agent.py — ── LOG_AGENT_20261215 ── (TD-235) TC-LOGAG-0001…0010
#
# The log-watching agent's droplet half. Layer 1: fixed rules put a likely cause
# and fix next to an alert in the Telegram message (known_causes.py). Layer 2:
# a scheduled Claude task (Anbu's plan) reads a digest of every machine's alerts
# and VPS day-log errors and writes a report back; it is kept for the portal's
# Health page and sent to the Telegram targets (health.py). The real FastAPI app
# under uvicorn, a throw-away monitor.db, fake licences, Telegram queue read.
#   python3 monitor_server/test_log_agent.py
import gzip
import hashlib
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="logagent_"))
(TMP / "secrets").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="",
                  MONSRV_NEW_MACHINES="auto", MONSRV_VPS_LOGS=str(TMP / "vps_logs"))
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
        ("KEY-RAVI", "Ravi VPS", "STANDARD", "HW-RAVI", 0), ("KEY-ANBU", "Anbu main", "ADMIN", "HW-ANBU", 0)])
(TMP / "tg.json").write_text('{"bot_token": "123:abc", "chat_id": "-100777"}')

import httpx         # noqa: E402
import uvicorn       # noqa: E402
import auth          # noqa: E402
import known_causes  # noqa: E402
import health        # noqa: E402
import relay         # noqa: E402
import server        # noqa: E402
import store         # noqa: E402
import support       # noqa: E402

relay._ensure_worker = lambda: None


def drain():
    out = []
    while not relay._q.empty():
        out.append(relay._q.get_nowait())
    return out


s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{PORT}"
api = httpx.Client(base_url=BASE, timeout=10)
NOW = time.time()
DAY = store.ist_day(NOW)


def ingest(key, mid, events):
    return api.post("/api/v1/ingest", json={"key": key, "machine_id": mid, "app_version": "12.0.72", "epoch": "E1",
                                            "events": events})


# ── 0001 the rules, on the alert texts the fleet really sent (90 days to 15 Dec 2026) ──
REAL = [
    ("CRITICAL", {"message": 'IC_V2 LIVE entry failed — L1 BUY NIFTY26D16CE was NOT PLACED by Zerodha: "IP (2a01:4f8:1:cf00::1) is not allowed to place orders'}, "kite_ip_not_allowed"),
    ("CRITICAL", {"title": "RELAY_DOWN", "message": "All order relays are DOWN — live orders cannot reach the broker. Auto-recovery is attempting..."}, "relay_down"),
    ("SYSTEM_ALERT", {"title": "KITE LOGIN", "message": "Good morning — Kite is not logged in yet (08:45). Log in before 09:15"}, "kite_not_logged_in"),
    ("SYSTEM_ALERT", {"message": "VET_V1: no NIFTY tick for 45s — forcing a WebSocket reconnect (auto-heal)"}, "feed_stall"),
    ("CRITICAL", {"message": "TMA_V2: SL GTT on NIFTY26D16PE triggered; its buy-back order 2512 has not filled yet (price past its limit)."}, "gtt_unfilled"),
    ("CRITICAL", {"message": "IC_V2: refusing to restore a 3-day-old carry snapshot. Check Kite positions NOW."}, "stale_carry"),
    ("CRITICAL", {"message": "VET_V1: data connection is not up (120s) — no candles, no decisions."}, "feed_down"),
    ("SYSTEM_ALERT", {"message": "TMA2: rebuild failed (Kite returned 0 candles, none covering 10:01→10:05) — signals suppressed"}, "rebuild_failed"),
    ("ORDER_REJECTED", {"message": "Insufficient funds. Required margin is 145000.00 but available margin is 12000.00"}, "margin_short"),
    ("CRITICAL", {"message": "Incorrect `api_key` or `access_token`."}, "kite_session"),
    ("ORDER_REJECTED", {"message": "Price is outside the circuit limit"}, "order_rejected_other"),
    ("CRITICAL", {"message": "OSError: [Errno 28] No space left on device"}, "disk_full"),
]
QUIET = [("SYSTEM_ALERT", {"message": "Kite logged in at 08:51 — session ready for the open."}),
         ("SYSTEM_ALERT", {"message": "VET_V1: spot feed back 3s after an automatic WebSocket reconnect"}),
         ("CRITICAL", {"title": "KILL_SWITCH", "message": "VET_V1: KILL pressed — closing all live exposure"}),
         ("SYSTEM_ALERT", {"title": "Settings changed by support", "message": "IC_V2 trade_execution_mode: 'PAPER' → 'LIVE'"}),
         ("TRADE_ENTRY", {"message": "access_token"})]
got = [(known_causes.diagnose(k, d) or {}).get("id") for k, d, _ in REAL]
quiet = [known_causes.diagnose(k, d) for k, d in QUIET]
check("TC-LOGAG-0001 the known-cause rules name the right cause for each kind of alert the fleet has really sent "
      "(Kite IP whitelist, relays down, Kite not logged in, feed stall / down, GTT buy-back unfilled, old carry, "
      "rebuild failed, margin, Kite session, other rejection, disk full); notes that need nothing (logged in, feed "
      "back, KILL, a support change) and non-alerts get no diagnosis",
      got == [w for _, _, w in REAL] and quiet == [None] * len(QUIET), list(zip(got, [w for _, _, w in REAL])))

# ── 0002 layer 1 in the Telegram message ─────────────────────────────
drain()
r = ingest("KEY-RAVI", "HW-RAVI", [
    {"seq": 1, "ts": NOW - 300, "kind": "CRITICAL", "data": REAL[0][1]},
    {"seq": 2, "ts": NOW - 200, "kind": "SYSTEM_ALERT", "data": QUIET[0][1]}])
msgs = [it[2] for it in drain()]   # ── DEBUG_LINK_20261215 ── an alert now queues (token, chat, text, button)
ip_msg = next((m for m in msgs if "not allowed" in m), "")
li_msg = next((m for m in msgs if "Kite logged in" in m), "")
check("TC-LOGAG-0002 an alert a rule knows reaches Telegram within the same minute with 'Likely cause' and 'Fix' lines "
      "under it; an alert no rule knows is sent as before, with nothing added",
      r.status_code == 200 and "💡" in ip_msg and "Likely cause" in ip_msg and "IP whitelist" in ip_msg
      and "🔧" in ip_msg and "developers.kite.trade" in ip_msg and li_msg and "Likely cause" not in li_msg, msgs)

# ── a VPS day log on the droplet ─────────────────────────────────────
slot = hashlib.sha256(b"KEY-RAVI").hexdigest()[:16]
(TMP / "vps_logs" / slot).mkdir(parents=True)
log = "".join([
    "[09:15:00] [APS][OK] job\n", "[09:15:01] [VET] placing entry\n",
    "[09:15:02] [VET][ERROR] order placement failed: Insufficient funds\n",
    "[09:20:00] [BB_SIGNAL] close=1 action=None reject=CE:CE_NOT_ABOVE\n",
    "[09:21:00] [HA][REJECT] CANDLE_GAP_RESET current=5 last=3\n",
    *[f"[10:0{i}:00] [TVX][ERROR] relay poll failed: timeout {i}\n" for i in range(5)],
    "[11:00:00] [APS][OK] job\n"])
(TMP / "vps_logs" / slot / f"{DAY}.log.gz").write_bytes(gzip.compress(log.encode()))

# ── tokens ───────────────────────────────────────────────────────────
auth.add_user("anbu", "admin-pass-12345", "admin")
vsec = auth.add_user("friend", "viewer-pass-123", "viewer")
TOK = support.new_token("anbu", "nightly health")
H = {"Authorization": f"Bearer {TOK}"}
VTOK = support.new_token("friend", "x")      # a viewer's token is not an admin token

# ── 0003 the digest ──────────────────────────────────────────────────
ingest("KEY-ANBU", "HW-ANBU", [{"seq": 1, "ts": NOW - 100, "kind": "CRITICAL", "data": REAL[1][1]}])
dg = api.get(f"/api/v1/support/digest?day={DAY}", headers=H).json()
by = {m["key"]: m for m in dg.get("machines", [])}
rv, an = by.get("KEY-RAVI", {}), by.get("KEY-ANBU", {})
dl = rv.get("day_log", {})
lines = {x["line"][11:40]: x for x in dl.get("distinct", [])}
tvx = next((x for x in dl.get("distinct", []) if "TVX" in x["line"]), {})
check("TC-LOGAG-0003 the digest has every machine seen in the last week: version, last seen, the day's alerts in "
      "order with their diagnosis, and from the VPS day log each distinct error line once with how often, first and "
      "last time and the two lines before it; signal filter lines ('reject=', HA REJECT) are left out",
      dg.get("ok") and dg.get("day") == DAY and rv.get("app_version") == "12.0.72"
      and [a["diagnosis"]["id"] if a["diagnosis"] else None for a in rv.get("alerts", [])] == ["kite_ip_not_allowed", None]
      and dl.get("lines") == 11 and dl.get("error_lines") == 6 and len(dl.get("distinct", [])) == 2
      and tvx.get("count") == 5 and tvx.get("first") == "10:00:00" and tvx.get("last") == "10:04:00"
      and any("Insufficient funds" in x["line"] and x["before"][-1].endswith("placing entry") for x in dl["distinct"])
      and not any("reject=" in x["line"] or "HA][REJECT" in x["line"] for x in dl["distinct"]),
      json.dumps(rv)[:600])
check("TC-LOGAG-0004 a machine with no day log on the droplet (a desktop) is in the digest with its alerts and a "
      "pointer to read its log through the support door",
      an.get("alerts") and an["alerts"][0]["diagnosis"]["id"] == "relay_down"
      and "scalp-support logs" in an.get("day_log", {}).get("none", ""), an)

# ── 0005 who may read and write ──────────────────────────────────────
codes = [api.get("/api/v1/support/digest").status_code,
         api.get("/api/v1/support/digest", headers={"Authorization": f"Bearer {VTOK}"}).status_code,
         api.post("/api/v1/support/report", json={"day": DAY, "summary": "x", "machines": []}).status_code]
check("TC-LOGAG-0005 the digest and the report need a portal admin's personal token (none, or a viewer's: 401)",
      codes == [401, 401, 401], codes)

# ── 0006 the report ──────────────────────────────────────────────────
drain()
REPORT = {"day": DAY, "summary": "1 machine needs attention: Ravi's VPS could not place an order (margin).",
          "machines": [{"key": "KEY-RAVI", "status": "attention",
                        "text": "09:15 Velvet entry refused: insufficient funds. Fix: add funds or lower lots to 1."},
                       {"key": "KEY-ANBU", "status": "ok", "text": "Relays dropped once at 09:30 and recovered."}]}
rr = api.post("/api/v1/support/report", json=REPORT, headers=H).json()
tg = drain()
with store.conn() as c:
    aud = [r[0] for r in c.execute("SELECT action FROM audit WHERE username='anbu' ORDER BY id")]
check("TC-LOGAG-0006 a report is kept and sent once to each Telegram target (the admins' group): a header with how "
      "many are ok / need attention, the summary, and each machine that needs attention; audited under the token's owner",
      rr.get("ok") and rr.get("telegram") == 1 and len(tg) == 1 and tg[0][1] == "-100777"
      and "Nightly health" in tg[0][2] and "1 ok, 1 need attention" in tg[0][2] and "Ravi VPS" in tg[0][2]
      and "insufficient funds" in tg[0][2] and "Relays dropped" not in tg[0][2]
      and "health_digest" in aud and "health_report" in aud, (rr, tg, aud))

bad = [api.post("/api/v1/support/report", json=b, headers=H).status_code for b in (
    {**REPORT, "day": "today"}, {**REPORT, "summary": " "},
    {**REPORT, "machines": [{"key": "KEY-NOPE", "status": "ok", "text": "x"}]},
    {**REPORT, "machines": [{"key": "KEY-RAVI", "status": "fine", "text": "x"}]})]
api.post("/api/v1/support/report", content=b"not json", headers={**H, "Content-Type": "application/json"})
quiet_r = api.post("/api/v1/support/report", json={**REPORT, "send": False}, headers=H).json()
check("TC-LOGAG-0007 a report with a bad day, no summary, a machine not in the fleet or a status other than "
      "ok / attention is refused (400) and not kept; send: false keeps it without Telegram",
      bad == [400] * 4 and quiet_r.get("telegram") == 0 and not drain()
      and len(health.reports()) == 2, (bad, quiet_r))

big = {**REPORT, "machines": [{"key": "KEY-RAVI", "status": "attention", "text": "x" * 1500}] * 5}
api.post("/api/v1/support/report", json=big, headers=H)
long_tg = drain()
check("TC-LOGAG-0008 a long report is cut to fit one Telegram message and points to the portal's Health page",
      long_tg and len(long_tg[0][2]) <= 4096 and "Health page" in long_tg[0][2], [len(m[2]) for m in long_tg])

# ── 0009 the Health page ─────────────────────────────────────────────
web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
anon = web.get("/health")
sess = auth.login("friend", "viewer-pass-123", auth.totp_at(vsec, int(time.time() // 30)), "127.0.0.1")
web.cookies.set(auth.COOKIE, sess["token"])
hp = web.get("/health")
check("TC-LOGAG-0009 the portal's Health page (signed-in users; a 'Health' tab) lists the reports newest first, "
      "machines needing attention first, text escaped; signed out → login",
      anon.status_code == 303 and hp.status_code == 200 and 'href="/health"' in hp.text
      and "Ravi VPS" in hp.text and "need attention" in hp.text
      and hp.text.index("Ravi VPS") < hp.text.index("Anbu main"), hp.status_code)

# ── 0010 the command, deploy and nothing acts ────────────────────────
repo = HERE.parent
cli = (repo / "scalp-support").read_text()
dep = (HERE / "deploy-monitor.command").read_text()
env = {**os.environ, "SCALP_SUPPORT_TOKEN": TOK, "SCALP_SUPPORT_URL": BASE, "HOME": str(TMP)}
p_dg = subprocess.run([sys.executable, str(repo / "scalp-support"), "digest", "--day", DAY], env=env,
                      capture_output=True, text=True, timeout=60)
rep_file = TMP / "rep.json"
rep_file.write_text(json.dumps({**REPORT, "summary": "from the command"}))
p_rp = subprocess.run([sys.executable, str(repo / "scalp-support"), "report", str(rep_file), "--no-telegram"],
                      env=env, capture_output=True, text=True, timeout=60)
src = (HERE / "health.py").read_text() + (HERE / "known_causes.py").read_text()
check("TC-LOGAG-0010 scalp-support digest / report work with the token; deploy-monitor copies the new modules (it "
      "takes every *.py); the agent's code never asks a machine to change anything (no support requests made)",
      p_dg.returncode == 0 and '"KEY-RAVI"' in p_dg.stdout and p_rp.returncode == 0 and "saved" in p_rp.stdout
      and "scalp-support digest" in cli and "ls *.py" in dep and "support.create" not in src
      and health.reports(1)[0]["summary"] == "from the command", (p_dg.stderr[-300:], p_rp.stdout, p_rp.stderr[-300:]))

uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
