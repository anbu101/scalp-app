# backend/app/monitor/test_monitor_ship.py — ── FLEET_MONITOR_20261127 ── (TD-110) TC-MON-0001…0027
#                                           ── FLEET_OPEN_CADENCE_20261127 ── (TD-119) TC-MON-0028
#                                           ── KITE_STATUS_PORTAL_20261127 ── (TD-112) TC-MON-0029…0030
#                                           ── FLEET_LEDGER_20261215 ── (TD-244) TC-MON-0035…0036
#
# The app half of the Fleet Monitor: the outbox, the LIVE-only taps in
# api/telegram_api.py, the snapshot, the shipper's cadence / ack / back-off,
# and the TLS transport (bare IP + SNI name, verified). Hermetic: a temp
# outbox, stubbed Telegram fan-out, a fake poster, and a local HTTPS server
# with a throw-away CA for the transport check. No network.
#
#   cd backend && python3 app/monitor/test_monitor_ship.py
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))          # .../backend
os.environ.setdefault("SCALP_TEST_MODE", "1")
TMP = Path(tempfile.mkdtemp(prefix="mon_ship_"))
os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / "outbox.db")

from app.monitor import outbox, shipper, snapshot, tap   # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:300]}]"))
    if not cond:
        FAILS.append(name)


def fresh(name):
    os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / f"{name}.db")
    outbox._reset_for_tests()


def kinds():
    return [r["kind"] for r in outbox.pending(1000)]


# ── outbox ───────────────────────────────────────────────────────────
fresh("o1")
a = outbox.enqueue("TRADE_ENTRY", {"x": 1})
b = outbox.enqueue("CRITICAL", {"x": 2})
p = outbox.pending(10)
check("TC-MON-0001 outbox keeps events in order with rising seq",
      a and b and b > a and [r["seq"] for r in p] == [a, b] and p[1]["data"] == {"x": 2}, p)
outbox.mark_sent(a)
check("TC-MON-0002 mark_sent(seq) clears only rows up to that seq", [r["seq"] for r in outbox.pending(10)] == [b])
ep = outbox.epoch()
check("TC-MON-0003 the outbox epoch is stable for a file and new for a new file",
      ep == outbox.epoch() and len(ep) == 32 and (fresh("o1b") or outbox.epoch() != ep))

os.environ["SCALP_MONITOR_OUTBOX"] = "/dev/null/cannot/exist.db"
outbox._reset_for_tests()
check("TC-MON-0004 enqueue never raises: an unwritable outbox returns None", outbox.enqueue("X", {}) is None)

fresh("o2")
old_max = outbox.MAX_UNSENT
outbox.MAX_UNSENT = 2
for i in range(5):
    outbox.enqueue("TRADE_ENTRY", {"i": i})
s1 = outbox.enqueue("TRADE_ENTRY", {"i": 5})
outbox.mark_sent(s1 - 3)                       # i0..i2 sent
outbox.prune(now=10 ** 10)                     # far future: every sent row is past 7 days
left = [r["data"]["i"] for r in outbox.pending(10)]
check("TC-MON-0005 prune drops sent rows past 7 days and caps unsent rows, oldest first, counting the drop",
      left == [4, 5] and outbox.dropped_total() == 1, (left, outbox.dropped_total()))
outbox.MAX_UNSENT = old_max

fresh("o3")
big = outbox.enqueue("CRITICAL", {"message": "x" * 50000})
check("TC-MON-0006 an oversized payload is truncated, not lost",
      big and outbox.pending(1)[0]["data"].get("truncated") is True)

# ── taps: LIVE only, allowlisted ─────────────────────────────────────
fresh("t1")
tap.trade("TRADE_ENTRY", {"strategy_id": "IC_V2", "symbol": "NIFTY", "mode": "paper", "entry_price": 1})
tap.trade("TRADE_ENTRY", {"strategy_id": "IC_V2", "symbol": "NIFTY", "mode": "live", "entry_price": 100.5,
                          "quantity": 75, "access_token": "SECRET", "buttons": [{"url": "https://x"}]})
tap.trade("TRADE_EXIT", {"strategy_id": "TMA_V2", "symbol": "BANKNIFTY", "exit_price": 9, "pnl": -12})
rows = outbox.pending(10)
check("TC-MON-0007 a paper trade event never leaves the machine; live and unmarked (live) ones do",
      [r["kind"] for r in rows] == ["TRADE_ENTRY", "TRADE_EXIT"], rows)
blob = json.dumps(rows)
check("TC-MON-0008 trade payloads are allowlisted: no token, button or URL is shipped",
      "SECRET" not in blob and "https://x" not in blob and rows[0]["data"]["qty"] == 75
      and rows[0]["data"]["entry_price"] == 100.5, blob)

fresh("t2")
tap.alert("CRITICAL", {"message": "paper boom"}, mode="PAPER")
tap.alert("CRITICAL", {"message": "live boom", "buttons": [{"text": "Log in", "url": "https://kite"}]}, mode="LIVE")
tap.alert("CRITICAL", {"message": "off but holding"}, mode="OFF")
tap.alert("SYSTEM_ALERT", {"message": "relay down", "title": "RELAY", "severity": "warning"})
tap.alert("ORDER_REJECTED", {"status_message": "margin", "symbol": "NIFTY", "order_id": "123"}, mode="LIVE")
rows = outbox.pending(10)
check("TC-MON-0009 a PAPER critical stays home; LIVE / OFF criticals, system alerts and rejections ship",
      [r["data"].get("message") for r in rows] == ["live boom", "off but holding", "relay down", "margin"], rows)
check("TC-MON-0010 alert payloads carry no login URL or button", "https://kite" not in json.dumps(rows))

fresh("t3")
tap.group("GROUP_EXIT", {"strategy_id": "IC_V2", "mode": "live", "reason": "SL",
                         "legs": [{"symbol": f"S{i}", "action": "SELL", "qty": 75, "entry_price": 10, "secret": "x"}
                                  for i in range(20)]}, pnl=-1500)
tap.group("GROUP_ENTRY", {"strategy_id": "TSG_V1", "mode": "paper", "legs": [{"symbol": "A"}]})
rows = outbox.pending(10)
check("TC-MON-0011 basket events: live only, legs allowlisted and capped at 12, basket P&L kept",
      len(rows) == 1 and len(rows[0]["data"]["legs"]) == 12 and rows[0]["data"]["pnl"] == -1500
      and "secret" not in json.dumps(rows), rows)

# ── telegram_api calls the taps ──────────────────────────────────────
import app.api.telegram_api as T   # noqa: E402
T._fanout = lambda *a, **k: 0
T.send_telegram_message = lambda *a, **k: False
fresh("t4")
T.notify_trade_entry({"strategy_id": "IC_V2", "symbol": "NIFTY", "side": "SELL", "mode": "live",
                      "entry_price": 101, "quantity": 75})
T.notify_trade_entry({"strategy_id": "IC_V2", "symbol": "NIFTY", "mode": "paper", "entry_price": 1})
T.notify_tp_exit({"strategy_id": "TMA_V2", "symbol": "X", "mode": "live", "pnl": 500, "exit_price": 2})
T.notify_sl_exit({"strategy_id": "TMA_V2", "symbol": "X", "mode": "live", "pnl": -300, "exit_price": 1})
T.notify_manual_exit({"strategy_id": "IC_V2", "symbol": "Y", "mode": "live", "pnl": 50, "reason": "EOD"})
T.notify_critical({"message": "unprotected", "severity": "error", "mode": "LIVE", "strategy_id": "IC_V2"})
T.notify_critical({"message": "paper only", "severity": "error", "mode": "PAPER", "strategy_id": "IC_V2"})
T.notify_order_rejection({"symbol": "NIFTY", "status_message": "RMS", "order_id": "9"})
T.notify_system_alert({"message": "Kite not logged in", "severity": "warning", "title": "KITE LOGIN",
                       "buttons": [{"text": "Log in", "url": "https://kite.zerodha.com/connect/login?api_key=k"}]})
rows = outbox.pending(20)
check("TC-MON-0012 every notify_* reaches the outbox (live only): entry, TP, SL, manual exit, critical, rejection, system",
      [r["kind"] for r in rows] == ["TRADE_ENTRY", "TRADE_EXIT", "TRADE_EXIT", "TRADE_EXIT", "CRITICAL",
                                    "ORDER_REJECTED", "SYSTEM_ALERT"], [r["kind"] for r in rows])
check("TC-MON-0013 exit reasons travel: TP, SL and the manual exit's own reason",
      [r["data"].get("reason") for r in rows[1:4]] == ["TP", "SL", "EOD"], [r["data"] for r in rows[1:4]])
check("TC-MON-0014 the Kite login URL (api_key) in a system alert is never shipped",
      "api_key" not in json.dumps(rows))

fresh("t5")
T.notify_group_exit({"strategy_id": "IC_V2", "mode": "live", "reason": "TP", "expiry": "2026-12-02",
                     "legs": [{"symbol": "NIFTY26D0224000CE", "action": "SELL", "qty": 75,
                               "entry_price": 20, "exit_price": 10}]})
rows = outbox.pending(5)
check("TC-MON-0015 notify_group_exit ships the basket with the P&L it computed",
      len(rows) == 1 and rows[0]["kind"] == "GROUP_EXIT" and rows[0]["data"]["pnl"] == 750.0, rows)

orig_tap = tap.trade
tap.trade = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    T.notify_trade_entry({"strategy_id": "IC_V2", "symbol": "N", "mode": "live", "entry_price": 1})
    ok = True
except Exception as e:      # noqa: BLE001
    ok = repr(e)
tap.trade = orig_tap
check("TC-MON-0016 a tap that raises never breaks the notify call", ok is True, ok)

# ── snapshot ─────────────────────────────────────────────────────────
import app.api.fleet_today_routes as F   # noqa: E402
import app.api.closed_recent_routes as CR   # noqa: E402
_real = (F.get_fleet_today, F._legs_for, CR._day_start)
DAY0 = 1_800_000_000
F.get_fleet_today = lambda: {"ok": True, "day": "2027-01-15", "session": {"market_open": True},
                             "totals": {"LIVE": {"net": 1200, "open_legs": 2}, "PAPER": {"net": 99}},
                             "strategies": [{"id": "IC_V2", "book": "LIVE", "state": "OPEN", "net": 1200,
                                             "last_event": {"ts": 1, "kind": "entry", "text": "t"}},
                                            {"id": "IC_V2", "book": "PAPER", "state": "OPEN", "net": 99}]}
F._legs_for = lambda sid, w: [
    {"id": "LIVE:1", "book": "LIVE", "open": True, "entry_ts": DAY0 - 86400, "symbol": "A"},
    {"id": "LIVE:2", "book": "LIVE", "open": False, "entry_ts": DAY0 + 100, "exit_ts": DAY0 + 200, "symbol": "B"},
    {"id": "LIVE:3", "book": "LIVE", "open": False, "entry_ts": DAY0 - 86400, "exit_ts": DAY0 - 80000, "symbol": "C"},
    {"id": "PAPER:4", "book": "PAPER", "open": True, "entry_ts": DAY0 + 1, "symbol": "D"}]
CR._day_start = lambda now: DAY0
snap = snapshot.build()
check("TC-MON-0017 snapshot: LIVE book only (rows, totals); legs = open or touched today; paper never included",
      [r["id"] for r in snap["rows"]] == ["IC_V2"] and snap["totals"]["net"] == 1200
      and sorted(x["id"] for x in snap["legs"]) == ["LIVE:1", "LIVE:2"] and snap["market_open"] is True
      and "99" not in json.dumps(snap["totals"]), snap)
# ── KITE_ATTN_HOURS_20261218 ── the app's own NSE calendar goes with the snapshot
import app.utils.market_hours as MH   # noqa: E402
_real_td = MH.is_trading_day
MH.is_trading_day = lambda d=None: False
td_holiday = snapshot.build().get("trading_day")
MH.is_trading_day = lambda d=None: (_ for _ in ()).throw(RuntimeError("calendar gone"))
td_broken = snapshot.build()
MH.is_trading_day = _real_td
check("TC-MON-0038 snapshot carries trading_day from the app's NSE calendar (today's answer; a holiday → False); "
      "a calendar that fails → None and the snapshot is still built",
      snap.get("trading_day") is _real_td() and td_holiday is False
      and td_broken.get("trading_day") is None and "rows" in td_broken, (snap.get("trading_day"), td_holiday, td_broken))
# ── FLEET_WEB_HERO_20261218 ── (TD-296) the index prices go with the snapshot, read from memory (no broker call)
import app.marketdata.market_indices_state as MIS   # noqa: E402
_real_mis = MIS.MarketIndicesState.snapshot
MIS.MarketIndicesState.snapshot = classmethod(lambda cls: {
    "NIFTY": {"ltp": 25744.684, "prev_close": 25660.0, "change": 84.68, "change_pct": 0.33},
    "BANKNIFTY": {"ltp": None, "prev_close": 63581.0, "change": None, "change_pct": None},
    "SENSEX": {"ltp": 73900.504, "prev_close": 73800.0},   # ── SENSEX_TICKER_20261230 ──
    "MIDCAP": {"ltp": 1.0, "prev_close": 1.0}})
ix_ok = snapshot.build().get("indices")
MIS.MarketIndicesState.snapshot = classmethod(lambda cls: {"NIFTY": {"ltp": True, "prev_close": 25660.0},
                                                            "BANKNIFTY": {"ltp": 0, "prev_close": 63581.0}})
ix_junk = snapshot.build().get("indices")
MIS.MarketIndicesState.snapshot = classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError("state gone")))
ix_broken = snapshot.build()
MIS.MarketIndicesState.snapshot = _real_mis
check("TC-MON-0052 snapshot carries NIFTY / BANKNIFTY / SENSEX last price and previous close as the app's badges hold them "
      "(rounded to paise); an index with a missing, zero or non-number price is left out, other indices are never "
      "sent, and an index state that fails gives {} while the snapshot is still built",
      ix_ok == {"NIFTY": {"ltp": 25744.68, "prev_close": 25660.0}, "SENSEX": {"ltp": 73900.5, "prev_close": 73800.0}} and ix_junk == {}
      and ix_broken.get("indices") == {} and "rows" in ix_broken, (ix_ok, ix_junk, ix_broken))
# ── STILL_WORKING_20261224 ── (TD-343) what the still-working watcher sees now goes with the snapshot
import app.services.still_working as SW   # noqa: E402
_bad = {"text": "Velvet has not checked the market since 10:42.", "kind": "loop", "live": True, "since": 1_800_000_000}
SW._problems = [_bad, {"text": "Ember (paper) has not checked the market since 10:40.", "kind": "loop", "live": False, "since": 1}]
sw_bad = snapshot.build()
SW._problems = []
sw_ok = snapshot.build()
_real_p, SW.problems = SW.problems, lambda: (_ for _ in ()).throw(RuntimeError("broken"))
sw_broken = snapshot.build()
SW.problems = _real_p
check("TC-BEAT-0153 snapshot carries `trouble`: the LIVE problems of the still-working watcher (paper stays home), [] when "
      "all is well; a watcher that fails gives [] and the snapshot is still built",
      sw_bad.get("trouble") == [_bad] and sw_ok.get("trouble") == [] and sw_broken.get("trouble") == [] and "rows" in sw_broken,
      (sw_bad.get("trouble"), sw_ok.get("trouble"), sw_broken))
F.get_fleet_today = lambda: (_ for _ in ()).throw(RuntimeError("db gone"))
check("TC-MON-0018 a snapshot that fails reports {'error'} instead of raising", "error" in snapshot.build())
F.get_fleet_today, F._legs_for, CR._day_start = _real

# ── shipper ──────────────────────────────────────────────────────────
fresh("s1")
clock = [1000.0]
sent = []


class R:
    def __init__(self, code, data):
        self.status_code, self._d = code, data

    def json(self):
        return self._d


replies = []


def poster(body):
    sent.append(body)
    r = replies.pop(0) if replies else ("ok",)
    if r[0] == "raise":
        raise OSError("down")
    if r[0] == "code":
        return R(r[1], {})
    if r[0] == "paused":
        return R(200, {"ok": True, "acked": max([e["seq"] for e in body["events"]] or [0]) or None, "enabled": False})
    return R(200, {"ok": True, "acked": max([e["seq"] for e in body["events"]] or [0]) or None, "enabled": True})


ident = {"key": "K", "machine_id": "M", "app_version": "12.0.22"}
sh = shipper.Shipper(clock=lambda: clock[0], poster=poster, snap=lambda: {"market_open": True, "totals": {}},
                     ident=lambda: dict(ident))
check("TC-MON-0019 no license key: the shipper idles and sends nothing",
      shipper.Shipper(clock=lambda: 0, poster=poster, ident=lambda: None).step() == 60.0 and not sent)
outbox.enqueue("TRADE_ENTRY", {"a": 1})
outbox.enqueue("CRITICAL", {"a": 2})
w = sh.step()
check("TC-MON-0020 first step sends the queued events + a snapshot; the acked rows are marked sent",
      len(sent) == 1 and len(sent[0]["events"]) == 2 and "snapshot" in sent[0] and sent[0]["epoch"]
      and outbox.unsent_count() == 0 and w == shipper.TICK_S, (sent, w))
clock[0] += 2
check("TC-MON-0021 nothing queued and no snapshot due: no POST at all", sh.step() == shipper.TICK_S and len(sent) == 1)
clock[0] += 3
sh.step()
check("TC-MON-0022 market open: the snapshot (heartbeat) goes every 5 s, even with no events (FLEET_LIVE_5S_20261127)",
      len(sent) == 2 and "snapshot" in sent[1] and sent[1]["events"] == [])
outbox.enqueue("CRITICAL", {"a": 3})
replies[:] = [("raise",), ("raise",), ("code", 500), ("code", 401)]
w1 = sh.step()
w2 = sh.step()
w3 = sh.step()
check("TC-MON-0023 unreachable / 5xx: events kept, back-off doubles; refused key waits 30 min",
      (w1, w2, w3) == (10.0, 20.0, 40.0) and outbox.unsent_count() == 1 and sh.step() == shipper.REFUSED_WAIT_S,
      (w1, w2, w3))
replies[:] = [("paused",)]
w = sh.step()
check("TC-MON-0024 the server can pause an install: it waits 10 min, events stay acked as sent",
      w == shipper.PAUSED_WAIT_S and outbox.unsent_count() == 0, w)

# ── transport: bare IP + SNI name, certificate verified ──────────────
ossl = shutil.which("openssl")
if not ossl:
    print("  SKIP  TC-MON-0025 (no openssl on this machine)")
else:
    d = TMP / "tls"
    d.mkdir()

    def run(*a):
        subprocess.run([ossl, *a], cwd=d, check=True, capture_output=True)
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
        "-subj", "/CN=Test CA")
    (d / "ext.cnf").write_text("subjectAltName=DNS:monitor.test\nbasicConstraints=CA:FALSE\n")
    run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "srv.key", "-out", "srv.csr", "-subj", "/CN=monitor.test")
    run("x509", "-req", "-in", "srv.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out", "srv.pem",
        "-days", "2", "-extfile", "ext.cnf")
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            seen["host"] = self.headers.get("host")
            seen["sni"] = getattr(self.connection, "server_hostname", None) or seen.get("sni_cb")
            seen["body"] = json.loads(self.rfile.read(n))
            out = json.dumps({"ok": True, "acked": None, "enabled": True}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "srv.pem", d / "srv.key")
    ctx.sni_callback = lambda sock, name, c: seen.__setitem__("sni_cb", name)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    os.environ.update(SCALP_MONITOR_URL=f"https://127.0.0.1:{port}", SCALP_MONITOR_SNI="monitor.test",
                      SCALP_MONITOR_CA=str(d / "ca.pem"))
    r = shipper.post({"k": 1})
    good = r.status_code == 200 and seen.get("sni_cb") == "monitor.test" and seen.get("host") == "monitor.test"
    os.environ["SCALP_MONITOR_SNI"] = "evil.test"
    try:
        shipper.post({"k": 2})
        refused = False
    except Exception as e:      # noqa: BLE001
        refused = "certificate" in repr(e).lower() or "ssl" in repr(e).lower() or "hostname" in repr(e).lower()
    srv.shutdown()
    check("TC-MON-0025 transport: HTTPS to the bare IP with the name as SNI + Host, verified; a wrong name is refused",
          good and refused, (seen, refused))
    for k in ("SCALP_MONITOR_URL", "SCALP_MONITOR_SNI", "SCALP_MONITOR_CA"):
        os.environ.pop(k, None)

url, host, verify = shipper.endpoint()
check("TC-MON-0026 default endpoint: https://139.59.8.202 with SNI 139-59-8-202.sslip.io and the public CA bundle",
      url == "https://139.59.8.202/api/v1/ingest" and host == "139-59-8-202.sslip.io" and verify is True,
      (url, host, verify))

from datetime import datetime as _dtm, timedelta as _td, timezone as _tz  # noqa: E402
_ist = _tz(_td(hours=5, minutes=30))


def _at(y, mo, d, h, mi):
    return _dtm(y, mo, d, h, mi, tzinfo=_ist).timestamp()


def _next_after_snapshot(t):
    fresh("cad")
    sh2 = shipper.Shipper(clock=lambda: t, poster=lambda b: R(200, {"ok": True, "acked": None, "enabled": True}),
                          snap=lambda: {"market_open": False, "totals": {}}, ident=lambda: dict(ident))
    sh2.step()
    return round(sh2.next_snap - t)


got = [_next_after_snapshot(_at(2026, 11, 27, 9, 12)), _next_after_snapshot(_at(2026, 11, 27, 15, 40)),
       _next_after_snapshot(_at(2026, 11, 27, 8, 0)), _next_after_snapshot(_at(2026, 11, 27, 15, 50)),
       _next_after_snapshot(_at(2026, 11, 28, 10, 0))]
check("TC-MON-0028 a snapshot that says 'market closed' is followed 5 s later inside 09:10–15:45 IST on a weekday "
      "(FLEET_LIVE_5S_20261127; the open is never late); 300 s before 09:10, after 15:45 and on a Saturday (TD-119)",
      got == [5, 5, 300, 300, 300], got)

# ── FLEET_LIVE_5S_20261127 ── the leg list goes only when it changed, or 60 s after the last one
LEG = {"id": "LIVE:1", "strategy_id": "IC_V2", "symbol": "NIFTY", "short": True, "qty": 75, "entry": 20.0,
       "entry_ts": 1, "open": True, "gross": 100.0}
_legs = {"v": [dict(LEG)]}
_sent = []
_code = {"v": 200}
_clock = {"t": _at(2026, 11, 27, 11, 0)}


def _post(b):
    _sent.append(b.get("snapshot"))
    return R(_code["v"], {"ok": True, "acked": None, "enabled": True})


fresh("legs")
sh3 = shipper.Shipper(clock=lambda: _clock["t"], poster=_post,
                      snap=lambda: {"market_open": True, "totals": {"gross": 1}, "legs": [dict(x) for x in _legs["v"]]},
                      ident=lambda: dict(ident))


def _tick(dt=5):
    _clock["t"] += dt
    sh3.step()
    return _sent[-1] if _sent else None


first = _tick(0)
same = _tick()
_legs["v"][0]["gross"] = 250.0                 # an open leg's P&L moves every tick: not a change
moved = _tick()
_legs["v"][0].update(open=False, exit=10.0, exit_ts=99, net=700.0)   # the leg closed: a change
closed = _tick()
again = _tick()
check("TC-MON-0031 snapshots every 5 s carry the leg list only when a leg opened, closed or changed (an open leg's "
      "moving P&L is not a change); otherwise legs_same and no list",
      "legs" in first and "legs" not in same and same.get("legs_same") is True and "legs" not in moved
      and "legs" in closed and closed["legs"][0]["open"] is False and "legs" not in again,
      [sorted(x) for x in (first, same, moved, closed, again)])
late = _tick(61)
_code["v"] = 500
_legs["v"].append(dict(LEG, id="LIVE:2"))
failed = _tick(sh3.backoff)
_code["v"] = 200
retry = _tick(sh3.backoff)
check("TC-MON-0032 the full leg list is re-sent 60 s after the last one (a server that lost it heals within a "
      "minute); a list the server did not take (HTTP 500) is sent again on the next try",
      "legs" in late and "legs" in failed and "legs" in retry and len(retry["legs"]) == 2,
      [("legs" in x) for x in (late, failed, retry)])

import app.jobs.broker_session_watch as BSW   # noqa: E402
BSW.LAST.clear()
_real_chip = snapshot._header_chip_status
snapshot._header_chip_status = lambda: None          # ── KITE_STATUS_ANYTIME_20261130 ── no header chip either
snapshot._CHIP.clear()
none_yet = snapshot.broker_status(1_800_000_000)
BSW.record_status(True, False, ts=1_800_000_000)
fresh_b = snapshot.broker_status(1_800_000_000 + 120)
stale_b = snapshot.broker_status(1_800_000_000 + 660)
check("TC-MON-0029 the snapshot carries the Kite session the 2-minute broker watch last saw (logged in / trading on), "
      "while fresh (≤ 10 min); nothing when neither the watch nor the header chip can say",
      none_yet is None and fresh_b == {"logged_in": True, "trade_ready": False, "checked_at": 1_800_000_000}
      and stale_b is None and '"broker": broker_status(' in (HERE.parent / "snapshot.py").read_text(), (none_yet, fresh_b, stale_b))

# ── KITE_STATUS_ANYTIME_20261130 ── (TD-137) outside the watch's hours the header chip's own answer is sent (cached 30 s)
_calls = []
snapshot._header_chip_status = lambda: _calls.append(1) or {"logged_in": False, "trade_ready": False}
snapshot._CHIP.clear()
BSW.LAST.clear()
early = snapshot.broker_status(1_800_100_000)                    # e.g. 07:16, no watch yet
again = snapshot.broker_status(1_800_100_020)                    # 20 s later: cached
later = snapshot.broker_status(1_800_100_040)                    # 40 s: asked again
BSW.record_status(True, True, ts=1_800_100_050)
watch_wins = snapshot.broker_status(1_800_100_060)
snapshot._header_chip_status = _real_chip
check("TC-MON-0033 before 08:30 / after the close (no fresh broker watch) the snapshot still says whether Kite is "
      "logged in — the app header chip's own answer, asked at most every 30 s; a fresh watch answer wins (TD-137)",
      early == {"logged_in": False, "trade_ready": False, "checked_at": 1_800_100_000} and again == early
      and later["checked_at"] == 1_800_100_040 and len(_calls) == 2
      and watch_wins == {"logged_in": True, "trade_ready": True, "checked_at": 1_800_100_050}, (early, again, later, watch_wins))


class _FakeDT(BSW.datetime):
    @classmethod
    def now(cls, tz=None):
        return BSW.datetime(2026, 11, 27, 10, 0, tzinfo=tz)


class _Mgr:
    def get_kite(self):
        return None

    def is_trade_ready(self):
        return True


import app.utils.market_hours as _MH   # noqa: E402
_real_dt, _real_td, _real_emit = BSW.datetime, _MH.is_trading_day, BSW._emit
BSW.datetime, _MH.is_trading_day, BSW._emit = _FakeDT, (lambda d=None: True), (lambda *a, **k: None)
BSW.LAST.clear()
try:
    BSW.broker_session_watch_job(_Mgr())
finally:
    BSW.datetime, _MH.is_trading_day, BSW._emit = _real_dt, _real_td, _real_emit
check("TC-MON-0030 a broker-watch run in its window records the answer (trade-ready session → logged in + trading on)",
      BSW.LAST.get("logged_in") is True and BSW.LAST.get("trade_ready") is True and BSW.LAST.get("ts"), dict(BSW.LAST))

src = (HERE.parents[1] / "api_server.py").read_text(encoding="utf-8")
check("TC-MON-0027 api_server starts the ship loop under _supervise, next to the liveness ping",
      "monitor_ship_loop()" in src and '"fleet monitor"' in src)

# ── KITE_CHANGE_NOW_20261130 (TD-141): a Kite login / logout goes to the portal at the next tick, at any hour ──
sent34 = []
kite = [{"logged_in": False, "trade_ready": False}]
asks = [0]


def poster34(body):
    sent34.append(body)
    return R(200, {"ok": True, "acked": None, "enabled": True})


def broker34(now):
    return dict(kite[0], checked_at=int(now))


def ready34(now):
    asks[0] += 1
    return kite[0]["trade_ready"]


from datetime import datetime, timedelta, timezone  # noqa: E402
import inspect  # noqa: E402
clk = [datetime(2026, 11, 30, 7, 50, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp()]
sh34 = shipper.Shipper(clock=lambda: clk[0], poster=poster34, ident=lambda: dict(ident), broker=ready34,
                       snap=lambda: {"market_open": False, "totals": {}, "broker": broker34(clk[0])})
sh34.step()                                   # 07:50: first snapshot (not logged in); next one due 07:55
n_first = len(sent34)
clk[0] += 5
sh34.step()                                   # 07:50:05 same status: nothing sent
n_same = len(sent34)
kite[0] = {"logged_in": True, "trade_ready": True}
snapshot._CHIP.update(at=clk[0], st={"logged_in": False, "trade_ready": False})   # a 30-s-old chip answer
clk[0] += 5
sh34.step()                                   # 07:50:10 logged in: a snapshot goes now, not at 07:55
chip_cleared = not snapshot._CHIP
n_change = len(sent34)
went = (sent34[-1].get("snapshot") or {}).get("broker") or {}
clk[0] += 5
sh34.step()                                   # same again: quiet
n_after = len(sent34)
kite[0] = {"logged_in": True, "trade_ready": False}
clk[0] += 5
sh34.step()                                   # trading switched off: goes now too
n_off = len(sent34)
asks_before = asks[0]
clk[0] += 5
sh34.step()                                   # unchanged again: asked, nothing sent
n_quiet2, asked_each_tick = len(sent34), asks[0] == asks_before + 1
sh_none = shipper.Shipper(clock=lambda: clk[0], poster=poster34, ident=lambda: dict(ident),
                          broker=lambda now: (_ for _ in ()).throw(RuntimeError("no broker")),
                          snap=lambda: {"market_open": False, "totals": {}, "broker": None})
sh_none.step()
clk[0] += 5
quiet = sh_none.step()                        # no status was ever sent: the broker is never asked, nothing raises
check("TC-MON-0034 before 09:10 (snapshot every 5 min), a Kite login / logout / trading-off goes to the portal at the "
      "next 5 s tick instead of waiting for the 5-min snapshot; an unchanged status sends nothing extra; a machine "
      "with no Kite status never asks again and never raises; the per-tick check is the local trade-ready answer, "
      "never a token check with Kite (TD-141)",
      (n_first, n_same, n_change, n_after, n_off, n_quiet2) == (1, 1, 2, 2, 3, 3) and asked_each_tick and chip_cleared
      and "is_token_valid" not in inspect.getsource(snapshot.trade_ready_now)
      and shipper.Shipper().ready_now is snapshot.trade_ready_now and went.get("logged_in") is True
      and went.get("trade_ready") is True and quiet == shipper.TICK_S and len(sent34) == 4,
      (n_first, n_same, n_change, n_after, n_off, went, quiet, len(sent34)))


# ── FLEET_LEDGER_20261215 ── (TD-244) the trade ledger: every closed LIVE leg, as Analytics reads it, sent to the Fleet Monitor
from app.monitor import ledger  # noqa: E402
hist = [{"trade_id": "vet_trades:7", "strategy_id": "VET_V1", "tradingsymbol": "NIFTY25DEC24000CE", "state": "CLOSED",
         "trade_direction": "SHORT", "qty": 75, "entry_price": 100.0, "exit_price": 80.0, "pnl_value": 1500.0,
         "total_charges": 61.234, "net_pnl": 1438.77, "charges_est": False, "entry_time": 1765000000,
         "exit_time": 1765090000, "exit_reason": "TP", "group_id": "G1"},
        {"trade_id": "T9", "strategy_id": "IC_V4", "symbol": "X", "state": "CLOSED", "qty": 65, "entry_price": 10,
         "exit_price": 12, "pnl_value": 130.0, "entry_time": 1765000100, "exit_time": 1765000200},
        {"trade_id": "T10", "strategy_id": "IC_V4", "state": "OPEN", "entry_time": 1765000300, "pnl_value": None},
        {"trade_id": None, "id": 4, "strategy_id": "BB_V1", "state": "CLOSED", "pnl_value": -20.0, "entry_time": 1765000400}]
r0 = ledger.row_of(hist[0])
mapped = [ledger.row_of(h) for h in hist]
reads = [0]
book = [list(m for m in mapped if m)]


def reader35():
    reads[0] += 1
    return [dict(r) for r in book[0]]


L = ledger.Ledger(reader=reader35)
t1 = L.take(1000.0)
L.acked(t1)
t2 = L.take(1010.0)                      # sent, scan not due: nothing, no read
book[0][1] = dict(book[0][1], exit_price=12.5, gross=162.5)
t3 = L.take(1010.0 + ledger.SCAN_S)      # next scan: only the changed row
L.refused(1400.0)
t4 = L.take(1401.0)                      # refused: not again before the next scan
import inspect as _insp  # noqa: E402
src35 = _insp.getsource(ledger.read_all)
check("TC-MON-0035 the ledger is every closed LIVE leg as the app's Analytics page reads it (/trades/history: "
      "_query_trades + _with_charges): gross, charges, net, times, reason, group; open rows skipped; a row without a "
      "trade id gets one; after the droplet acks, only new or changed rows go, at the next 5-min scan; a refused batch "
      "waits for the next scan (TD-244)",
      r0["trade_id"] == "vet_trades:7" and r0["gross"] == 1500.0 and r0["charges"] == 61.23 and r0["net"] == 1438.77
      and r0["direction"] == "SHORT" and r0["entry_ts"] == 1765000000 and r0["exit_ts"] == 1765090000
      and r0["reason"] == "TP" and r0["group_id"] == "G1" and r0["symbol"] == "NIFTY25DEC24000CE"
      and mapped[1]["net"] == 130.0 and mapped[1]["charges"] is None and mapped[2] is None
      and mapped[3]["trade_id"] == "BB_V1:4:1765000400"
      and len(t1) == 3 and t2 == [] and [r["trade_id"] for r in t3] == ["T9"] and t4 == [] and reads[0] == 2
      and "_query_trades" in src35 and "_with_charges" in src35,
      (r0, mapped, t1, t2, t3, t4, reads))

big = [{"trade_id": f"L{i}", "strategy_id": "TMA_V2", "net": float(i)} for i in range(350)]
posts36 = []
mode36 = ["ack"]


def poster36(body):
    posts36.append(body)
    n = len(body.get("ledger") or [])
    return R(200, {"ok": True, "acked": None, "enabled": True, **({"ledger_acked": n} if mode36[0] == "ack" else {})})


clk36 = [datetime(2026, 12, 13, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp()]
sh36 = shipper.Shipper(clock=lambda: clk36[0], poster=poster36, ident=lambda: dict(ident), broker=lambda now: None,
                       snap=lambda: {"market_open": False, "totals": {}}, ledger=ledger.Ledger(reader=lambda: big))
w1 = sh36.step()
n1 = len(posts36[-1].get("ledger") or [])
clk36[0] += w1
w2 = sh36.step()
n2 = len(posts36[-1].get("ledger") or [])
np36 = len(posts36)
clk36[0] += 5
sh36.step()                                     # all acked, no scan due: no ledger in any POST
quiet36 = all("ledger" not in b for b in posts36[np36:])
old = shipper.Shipper(clock=lambda: clk36[0], poster=poster36, ident=lambda: dict(ident), broker=lambda now: None,
                      snap=lambda: {"market_open": False, "totals": {}}, ledger=ledger.Ledger(reader=lambda: big[:5]))
mode36[0] = "old"
old.step()
k = len(posts36)
for _ in range(3):
    clk36[0] += 5
    old.step()
again = sum(1 for b in posts36[k:] if b.get("ledger"))
check("TC-MON-0036 the shipper sends the ledger with its normal POST: 300 rows, the rest 2 s later (inside the "
      "droplet's 60 a minute), nothing more once all are acked; a droplet that does not answer ledger_acked (older "
      "server) is not sent the rows again every tick (TD-244)",
      n1 == 300 and w1 == 2.0 and n2 == 50 and w2 != 2.0 and quiet36 and again == 0
      and shipper.Shipper().ledger.reader is None,
      (n1, w1, n2, w2, quiet36, again))

# ── TRADE_SIDE_20261216 ── (TD-253) BUY / SELL travels with a single-leg trade
fresh("side")
for d in ({"action": "buy"}, {"trade_direction": "SHORT"}, {"side": "SELL"}, {"side": "L2A"}):
    tap.trade("TRADE_ENTRY", {"strategy_id": "IC_V4", "symbol": "NIFTY26D2225450PE", "mode": "live", **d})
acts = [r["data"].get("action") for r in outbox.pending(10)]
check("TC-MON-0037 a single-leg trade carries action BUY / SELL (from action, trade_direction LONG/SHORT or a BUY/SELL side); "
      "a leg name like L2A gives none",
      acts == ["BUY", "SELL", "SELL", ""], acts)

# ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) an open leg carries its live price, stop and target; Tigris its MTM level
import sqlite3 as _sq   # noqa: E402
import threading as _th   # noqa: E402
import time as _tm   # noqa: E402
import app.api.trade_history_routes as TH   # noqa: E402
import app.engine.tsg.tsg_runtime as TR   # noqa: E402
_keep = (F.get_fleet_today, F._legs_for, CR._day_start, F._mark, F._db_path, TH._query_tma_live, TR.get_tsg_manager, TR.get_tsg2_manager)
_dbf = os.path.join(TMP, "detail.db")
with _sq.connect(_dbf) as _c:
    _c.execute("CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, sl_price REAL, tp_price REAL, exit_time INTEGER)")
    _c.execute("CREATE TABLE paper_trades (paper_trade_id TEXT, strategy_name TEXT, sl_price REAL, tp_price REAL, state TEXT, trade_mode TEXT)")
    _c.executemany("INSERT INTO trades VALUES (?,?,?,?,?)", [("t1", "IC_V4", 199.6, 66.5, None), ("t2", "IC_V4", 0.0, 0.0, None),
                                                              ("t9", "IC_V4", 50.0, 10.0, 123)])
    _c.executemany("INSERT INTO paper_trades VALUES (?,?,?,?,?,?)", [("p1", "IC_V4", 12.5, 0, "OPEN", "live"), ("p2", "IC_V4", 77, 7, "OPEN", "PAPER")])
F._db_path = lambda: _dbf
F.get_fleet_today = lambda: {"ok": True, "day": "2027-01-15", "session": {"market_open": True}, "totals": {"LIVE": {}},
                             "strategies": [{"id": "IC_V4", "book": "LIVE", "state": "OPEN", "open_legs": 4},
                                            {"id": "VET_V1", "book": "LIVE", "state": "OPEN", "open_legs": 1},
                                            {"id": "TSG_V2", "book": "LIVE", "state": "OPEN", "open_legs": 1},
                                            {"id": "TSG_V1", "book": "LIVE", "state": "CLOSED", "open_legs": 0}]}
_L = {"IC_V4": [{"id": "LIVE:t1", "book": "LIVE", "open": True, "entry_ts": DAY0 + 1, "symbol": "A"},
                {"id": "LIVE:t2", "book": "LIVE", "open": True, "entry_ts": DAY0 + 2, "symbol": "B"},
                {"id": "LIVE:p1", "book": "LIVE", "open": True, "entry_ts": DAY0 + 3, "symbol": "C"},
                {"id": "LIVE:t0", "book": "LIVE", "open": True, "entry_ts": DAY0 + 4, "symbol": "NOMARK"},
                {"id": "LIVE:t9", "book": "LIVE", "open": False, "entry_ts": DAY0 + 5, "exit_ts": DAY0 + 6, "symbol": "A"}],
      "VET_V1": [{"id": "LIVE:vet_trades:7", "book": "LIVE", "open": True, "entry_ts": DAY0 + 7, "symbol": "V"}],
      "TSG_V2": [{"id": "LIVE:g1", "book": "LIVE", "open": True, "entry_ts": DAY0 + 8, "symbol": "BOOM"}], "TSG_V1": []}
F._legs_for = lambda sid, w: [dict(x) for x in _L[sid]]
CR._day_start = lambda now: DAY0
def _fake_mark(sym, now):
    if sym == "BOOM":
        raise RuntimeError("mark gone")
    return {"A": (105.754, now, False), "B": (2.6, now - 900, True), "C": (9.0, now, False), "V": (41.0, now, False)}.get(sym, (None, None, False))
F._mark = _fake_mark
TH._query_tma_live = lambda a, b, table=None, strategy_id=None: (
    [{"trade_id": f"{table}:7", "state": "OPEN", "sl_price": 60.25, "tp_price": None},
     {"trade_id": f"{table}:8", "state": "CLOSED", "sl_price": 1, "tp_price": 2}] if table == "vet_trades" else [])
class _Core:
    mtm_target = 0.0; bank_target = 7000.0; bank_base = 3500.0; bank_max = 2; banks = 1; bank_cutoff = "23:59"; post_sl = False; stopped = False
    def open_ids(self): return ["x"]
    def noon_mtm(self, eff): return -250.0
class _Tsg2Mgr:   # ── TWICE_NAMED_20270102 ── was _Mgr, the name of the broker watch's stand-in above
    def __init__(self, core): self._core, self._lock = core, _th.RLock()
_core2 = _Core()
TR.get_tsg2_manager = lambda: _Tsg2Mgr(_core2)
TR.get_tsg_manager = lambda: None
snap = snapshot.build()
_lg = {x["id"]: x for x in snap["legs"]}
_rw = {r["id"]: r for r in snap["rows"]}
_mk = snap.get("marks")
check("TC-MON-0053 the snapshot carries `marks`, the Dashboard feed's own mark of every OPEN LIVE leg by leg id "
      "(1 when that mark is old); an open leg carries the stop and target its trade row holds, from the trades "
      "table, the LIVE rows of paper_trades and a private table; a 0 or missing level is left out; a leg with no "
      "mark has none; a closed leg and a PAPER row carry nothing; a mark that raises leaves the leg as it was; no "
      "leg carries a live price of its own (the leg list is not sent every tick)",
      _mk == {"LIVE:t1": [105.75, 0], "LIVE:t2": [2.6, 1], "LIVE:p1": [9.0, 0], "LIVE:vet_trades:7": [41.0, 0]}
      and (_lg["LIVE:t1"].get("sl"), _lg["LIVE:t1"].get("tp")) == (199.6, 66.5)
      and "sl" not in _lg["LIVE:t2"] and "tp" not in _lg["LIVE:t2"]
      and (_lg["LIVE:p1"].get("sl"), "tp" in _lg["LIVE:p1"]) == (12.5, False)
      and "sl" not in _lg["LIVE:t0"] and not ({"sl", "tp"} & set(_lg["LIVE:t9"]))
      and (_lg["LIVE:vet_trades:7"].get("sl"), "tp" in _lg["LIVE:vet_trades:7"]) == (60.25, False)
      and "LIVE:g1" in _lg and len(_lg) == 7 and not any("ltp" in x for x in _lg.values()), (_mk, _lg))
_h0 = shipper._legs_hash([{"id": "a", "open": True, "sl": 10.0}])
check("TC-MON-0055 a moved stop or target changes the leg list's fingerprint, so the list is sent again; the live "
      "price is not part of it",
      _h0 != shipper._legs_hash([{"id": "a", "open": True, "sl": 11.0}])
      and _h0 != shipper._legs_hash([{"id": "a", "open": True, "sl": 10.0, "tp": 5.0}])
      and _h0 == shipper._legs_hash([{"id": "a", "open": True, "sl": 10.0, "ltp": 99}]), _h0)
_t_bank = _rw["TSG_V2"].get("target")
_core2.mtm_target = 9000.0
_t_tgt = snapshot._target_for("TSG_V2", _tm.time())
_core2.mtm_target = 0.0
_core2.banks = 2
_t_max = snapshot._target_for("TSG_V2", _tm.time())
_core2.banks, _core2.post_sl = 0, True
_t_sl = snapshot._target_for("TSG_V2", _tm.time())
_core2.post_sl, _core2.bank_cutoff = False, "00:00"
_t_cut = snapshot._target_for("TSG_V2", _tm.time())
_core2.bank_cutoff = "23:59"
_held = _Tsg2Mgr(_core2)
_held._lock = _th.Lock()
_held._lock.acquire()
TR.get_tsg2_manager = lambda: _held
_t0 = _tm.time()
_t_busy = snapshot._target_for("TSG_V2", _tm.time())
_t_wait = _tm.time() - _t0
TR.get_tsg2_manager = lambda: (_ for _ in ()).throw(RuntimeError("no manager"))
_snap_broken = snapshot.build()
check("TC-MON-0054 a strategy that exits on its whole MTM sends the day-MTM level it books at: Tigris 2's next bank "
      "(bank + what is already banked + the noon buy's own P&L) while a bank can still happen, the MTM target when "
      "one is set; none after the last allowed bank, after the basket stop, past the bank cutoff, for a strategy "
      "with no open leg or of another kind; a manager that cannot be read gives none and the snapshot is still built; "
      "while the engine holds its lock the level is skipped within a second, never waited for",
      _t_bank == {"kind": "bank", "at": 10250.0} and _t_tgt == {"kind": "target", "at": 9000.0}
      and _t_max is None and _t_sl is None and _t_cut is None and _t_busy is None and _t_wait < 1.0
      and "target" not in _rw["TSG_V1"] and _rw["IC_V4"].get("target") is None and _rw["VET_V1"].get("target") is None
      and {r["id"]: r.get("target") for r in _snap_broken["rows"]}["TSG_V2"] is None and len(_snap_broken["legs"]) == 7,
      (_t_bank, _t_tgt, _t_max, _t_sl, _t_cut, _snap_broken.get("error")))
# ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of a condor's adjustment buy travels on every tick
import app.engine.ic.ic_runtime as IR   # noqa: E402
_keep_ic = IR.get_ic_manager
_tv = {"armed": True, "high": 160.0, "arm_at": 151.81, "sl": 120.0, "arm_pct": 75.0, "give_pct": 25.0}
class _ICMgr:
    paper = False
    def current_group(self): return type("G", (), {"legs": {"L1": 1, "L1A": 1, "L2A": 1}})()
    def is_paper(self): return self.paper
    def trail_view(self, lid): return dict(_tv) if lid in ("L1A", "L2A") else None
    def leg_runtime(self, lid): return {"db_id": {"L1": "t1", "L1A": "t2"}.get(lid)}   # L2A: no trade row yet
_icm = _ICMgr()
IR.get_ic_manager = lambda sid: _icm if sid == "IC_V4" else None
_tr1 = snapshot.build()
_tv.update(high=200.0, sl=150.0)
_tr2 = snapshot.build()
_icm.paper = True
_tr3 = snapshot.build()
IR.get_ic_manager = lambda sid: (_ for _ in ()).throw(RuntimeError("no manager"))
_tr4 = snapshot.build()
IR.get_ic_manager = _keep_ic
check("TC-MON-0056 the snapshot carries `trails`, the high and the trailing SL of a condor's open LIVE adjustment buy by leg id; "
      "a new high and its SL go out together in the next report while the leg list's fingerprint stays the same (the list "
      "is not sent again); a leg with no trail or no trade row, and a paper group, send none; an engine that cannot be "
      "read gives none and the snapshot is still built",
      _tr1["trails"] == {"LIVE:t2": dict(_tv, high=160.0, sl=120.0)} and _tr2["trails"] == {"LIVE:t2": _tv}
      and shipper._legs_hash(_tr1["legs"]) == shipper._legs_hash(_tr2["legs"]) and _tr3["trails"] == {}
      and _tr4["trails"] == {} and len(_tr4["legs"]) == 7, (_tr1.get("trails"), _tr2.get("trails"), _tr3.get("trails"), _tr4.get("error")))
(F.get_fleet_today, F._legs_for, CR._day_start, F._mark, F._db_path, TH._query_tma_live, TR.get_tsg_manager, TR.get_tsg2_manager) = _keep

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({41 - len(FAILS)}/41)")   # ── FLEET_STRAT_DETAIL_20261221 ── +3
sys.exit(1 if FAILS else 0)
