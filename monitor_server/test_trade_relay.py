# monitor_server/test_trade_relay.py — ── TRADES_CHANNEL_20261216 ── (TD-252) TC-FLTRD-0001…0010
# The fleet's LIVE trades in the channel: one line per machine + strategy, one message a minute, silent,
# a per-machine switch. Real FastAPI app under uvicorn, throw-away databases; Telegram is never called
# (the relay queue is read; the sender thread never starts under MONSRV_NO_WATCHER).
#   python3 monitor_server/test_trade_relay.py
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="trrelay_"))
(TMP / "secrets").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
sys.path.insert(0, str(HERE))
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [("KEY-VPS", "Dhivakar VPS", "ADMIN", "HW-VPS", 0),
                                                              ("KEY-RAVI", "Ravi <b>", "STANDARD", "HW-RAVI", 0)])
(TMP / "tg.json").write_text('{"bot_token": "123:abc", "chat_id": "999"}')

import httpx         # noqa: E402
import uvicorn       # noqa: E402
import relay         # noqa: E402
import server        # noqa: E402
import store         # noqa: E402
import trade_relay   # noqa: E402

relay._ensure_worker = lambda: None
FAILS, OK = [], [0]


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


NOW = 1797392880.0   # 16 Dec 2026 09:18 IST
IC = {"kind": "GROUP_ENTRY", "ts": NOW, "data": {"strategy_id": "IC_V4", "codename": "Icefield", "legs": [
    {"action": "SELL", "symbol": "NIFTY26D2226100CE", "qty": 130, "entry_price": 93.0},
    {"action": "SELL", "symbol": "NIFTY26D2225650PE", "qty": 130, "entry_price": 96.45},
    {"action": "BUY", "symbol": "NIFTY26D2227000CE", "qty": 130, "entry_price": 3.95},
    {"action": "BUY", "symbol": "NIFTY26D2224700PE", "qty": 130, "entry_price": 3.95}]}}
VET = {"kind": "GROUP_ENTRY", "ts": NOW + 2, "data": {"strategy_id": "VET_V1", "codename": "Velvet", "lots": 1, "legs": [
    {"action": "SELL", "symbol": "NIFTY26D2225650CE", "qty": 65, "entry_price": 312.6},
    {"action": "BUY", "symbol": "NIFTY26D2227050CE", "qty": 65, "entry_price": 3.55}]}}
TMA = {"kind": "TRADE_ENTRY", "ts": NOW + 1, "data": {"strategy_id": "TMA_V2", "codename": "Timberwolf",
                                                      "symbol": "NIFTY26D2225900PE", "qty": 65, "entry_price": 101.2}}
IC_EXITS = [{"kind": "TRADE_EXIT", "ts": NOW + 9, "data": {"strategy_id": "IC_V4", "codename": "Icefield",
                                                           "reason": r, "pnl": p}}
            for r, p in (("SL", -5200.0), ("SL", 1100.5), ("TP", 30.0), ("SL", 17.5))]
VPS = {"key": "KEY-VPS", "label": "Dhivakar VPS"}
RAVI = {"key": "KEY-RAVI", "label": "Ravi <b>"}

# ── the lines ─────────────────────────────────────────────────────────
trade_relay._reset_for_tests()
trade_relay.add(VPS, [IC, VET, TMA], NOW)
early = trade_relay.take(NOW + 30)
msgs = trade_relay.take(NOW + 61)
ent = msgs[0].split("\n") if msgs else []
check("TC-FLTRD-0001 entries: one line per machine + strategy, never per leg — an IC basket shows its sold strikes and "
      "net credit (×quantity when no lots are given), VET its lots, a single leg its price; in the order they traded",
      len(msgs) == 1 and ent[0] == "🟢 <b>09:18 · LIVE entries</b>"
      and ent[1:] == ["Dhivakar VPS · Icefield ×130 · 26100CE / 25650PE · ₹181.55 credit",
                      "Dhivakar VPS · Timberwolf ×65 · 25900PE @ 101.20",
                      "Dhivakar VPS · Velvet 1L · 25650CE · ₹309.05 credit"], msgs)
check("TC-FLTRD-0002 one message a minute: nothing is posted before the first trade has waited 60 s; then the whole "
      "batch goes and the buffer is empty",
      early == [] and trade_relay.take(NOW + 200) == [], early)

trade_relay.add(VPS, IC_EXITS, NOW + 10)
trade_relay.add(RAVI, [dict(IC, ts=NOW + 3)], NOW + 10)
msgs = trade_relay.take(NOW + 75)
check("TC-FLTRD-0003 exits: a basket's leg exits fold into ONE line — reasons once each, P&L summed (−₹4,052); "
      "entries and exits are separate messages; a machine's name is HTML-escaped",
      len(msgs) == 2 and msgs[0].endswith("Ravi &lt;b&gt; · Icefield ×130 · 26100CE / 25650PE · ₹181.55 credit")
      and msgs[1] == "⚪ <b>09:18 · LIVE exits</b>\nDhivakar VPS · Icefield · SL/TP · −₹4,052", msgs)

trade_relay.add(VPS, [{"kind": "GROUP_EXIT", "ts": NOW, "data": {"strategy_id": "VET_V1", "codename": "Velvet",
                                                                 "reason": "FLIP", "pnl": 2597.4, "legs": []}},
                      {"kind": "GROUP_EXIT", "ts": NOW, "data": {"strategy_id": "TMA_V2", "codename": "Timberwolf",
                                                                 "reason": "EOD", "legs": [{"pnl": None}]}}], NOW)
msgs = trade_relay.take(NOW, force=True)
check("TC-FLTRD-0004 a basket exit carries its own P&L (+₹2,597); no P&L known says 'P&L n/a', never ₹0",
      msgs == ["⚪ <b>09:18 · LIVE exits</b>\nDhivakar VPS · Velvet · FLIP · +₹2,597\n"
               "Dhivakar VPS · Timberwolf · EOD · P&amp;L n/a"], msgs)

for i in range(11):
    trade_relay.add({"key": f"K{i}", "label": f"M{i}"}, [dict(TMA, ts=NOW + i)], NOW)
msgs = trade_relay.take(NOW, force=True)
ls = msgs[0].split("\n") if msgs else []
check("TC-FLTRD-0005 at most 8 lines a message; the rest is '+N more — see the Fleet Monitor portal'",
      len(ls) == 10 and ls[8].startswith("M7 ·") and ls[9] == "+3 more — see the Fleet Monitor portal", ls)

n_off = trade_relay.add(dict(VPS, trades=0), [IC], NOW)
n_old = trade_relay.add(VPS, [dict(IC, ts=NOW - relay.STALE_S - 5), dict(TMA, ts=NOW - relay.STALE_S - 1)], NOW)
n_skip = trade_relay.add(VPS, [{"kind": "CRITICAL", "ts": NOW, "data": {}}], NOW)
msgs = trade_relay.take(NOW + 61)
check("TC-FLTRD-0006 a machine whose trades switch is off posts nothing; trades older than 30 min (a machine catching "
      "up) become one 'older trade(s)' line; alerts are not trades",
      n_off == 0 and n_old == 2 and n_skip == 0
      and msgs == ["🕘 <b>Trades while offline</b>\nDhivakar VPS · 2 older trade(s) — see the Fleet Monitor portal"], msgs)
check("TC-FLTRD-0007 symbols shorten to strike + CE/PE (weekly, monthly, BANKNIFTY, SENSEX); anything else unchanged",
      [trade_relay.short(s) for s in ("NIFTY26D2226100CE", "NIFTY26DEC26100PE", "BANKNIFTY26D2364000CE",
                                      "SENSEX26D1885000PE", "NIFTY")] == ["26100CE", "26100PE", "64000CE", "85000PE", "NIFTY"])

# ── TRADE_SIDE_20261216 ── (TD-253) single-leg lines say BUY or SELL
trade_relay._reset_for_tests()
adj = {"kind": "TRADE_ENTRY", "ts": NOW, "data": {"strategy_id": "IC_V4", "codename": "Icefield", "side": "L2A",
                                                  "action": "BUY", "symbol": "NIFTY26D2225450PE", "qty": 130,
                                                  "entry_price": 82.35}}
old = dict(adj, data={k: v for k, v in adj["data"].items() if k != "action"})
tma_short = dict(TMA, data=dict(TMA["data"], side="SHORT"))
trade_relay.add(VPS, [adj], NOW)
trade_relay.add(RAVI, [old], NOW)
trade_relay.add({"key": "K9", "label": "Arun"}, [tma_short], NOW)
msgs = trade_relay.take(NOW, force=True)
check("TC-FLTRD-0011 a single-leg line says BUY or SELL (the app's action, or a side that says it); an older app "
      "that sent neither shows no word",
      msgs == ["🟢 <b>09:18 · LIVE entries</b>\nDhivakar VPS · Icefield ×130 · BUY 25450PE @ 82.35\n"
               "Ravi &lt;b&gt; · Icefield ×130 · 25450PE @ 82.35\nArun · Timberwolf ×65 · SELL 25900PE @ 101.20"], msgs)

# ── silent send ───────────────────────────────────────────────────────
sent = []


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(req, timeout=0):
    sent.append(dict(urllib.parse.parse_qsl(req.data.decode())))
    return _Resp()


real_urlopen = relay.urllib.request.urlopen
relay.urllib.request.urlopen = _fake_urlopen
try:
    while not relay._q.empty():
        relay._q.get_nowait()
    q = relay.broadcast_silent("🟢 <b>09:18 · LIVE entries</b>\nx")
    item = relay._q.get_nowait()
    relay._deliver(item)
    relay._send("123:abc", "999", "alert")
finally:
    relay.urllib.request.urlopen = real_urlopen
check("TC-FLTRD-0008 trade posts go to every target WITHOUT a sound (disable_notification); alerts keep their sound",
      q == 1 and isinstance(item, dict) and item["chat_id"] == "999" and len(sent) == 2
      and sent[0].get("disable_notification") == "true" and sent[0]["chat_id"] == "999"
      and "disable_notification" not in sent[1], (q, item, sent))

# ── end to end: ingest → buffer; the switch; the migration ────────────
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
IH = {"X-Internal-Token": (TMP / "secrets" / "internal_token.txt").read_text().strip()}


def ingest(key, mid, events, epoch="E1"):
    return api.post("/api/v1/ingest", json={"key": key, "machine_id": mid, "app_version": "12.0.76",
                                            "epoch": epoch, "events": events})


trade_relay._reset_for_tests()
t = time.time()
r1 = ingest("KEY-VPS", "HW-VPS", [{"seq": 1, "ts": t, "kind": "GROUP_ENTRY", "data": IC["data"]}])
buffered = len(trade_relay._buf)
off = api.post("/internal/fleet/KEY-VPS", headers=IH, json={"trades": 0})
both = api.post("/internal/fleet/KEY-VPS", headers=IH, json={"trades": 1, "relay": 1})
r2 = ingest("KEY-VPS", "HW-VPS", [{"seq": 2, "ts": t, "kind": "TRADE_ENTRY", "data": TMA["data"]}])
after_off = len(trade_relay._buf)
st = api.get("/internal/fleet", headers=IH).json()
check("TC-FLTRD-0009 a LIVE trade a machine reports is buffered for the channel; License Admin's trades switch (trades 0/1, "
      "alone — with another change 400) stops it; the fleet list shows it",
      r1.status_code == 200 and buffered == 1 and off.status_code == 200 and both.status_code == 400
      and r2.status_code == 200 and after_off == 1 and st["fleet"]["KEY-VPS"]["trades"] == 0
      and off.json()["fleet"]["trades"] == 0, (r1.text, buffered, off.text, both.text, after_off, st))

ingest("KEY-RAVI", "HW-RAVI", [])
with store.conn() as c:
    c.execute("UPDATE devices SET relay=0 WHERE key='KEY-VPS'")
    c.execute("UPDATE devices SET relay=1 WHERE key='KEY-RAVI'")
    c.execute("ALTER TABLE devices DROP COLUMN trades")
store.init_db()
fl = store.fleet_statuses()
check("TC-FLTRD-0010 the new switch starts as each machine's alert switch is (relay off → trades off), new machines ON",
      fl["KEY-VPS"]["trades"] == 0 and fl["KEY-RAVI"]["trades"] == 1, {k: v.get("trades") for k, v in fl.items()})

uv.should_exit = True
import shutil   # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
