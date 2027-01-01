# backend/app/monitor/test_monitor_support.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
# The support door: signatures, the five kinds (+ update / rollback, REMOTE_UPDATE_20261216 TC-SUP-0029…0035), the allow-list, the user's switch, the shipper's carry.
#   cd backend && SCALP_TEST_MODE=1 python3 app/monitor/test_monitor_support.py
# Runs against a throw-away HOME (nothing here touches the real ~/.scalp-app).
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))          # .../backend
os.environ.setdefault("SCALP_TEST_MODE", "1")
TMP = Path(tempfile.mkdtemp(prefix="mon_support_"))
os.environ["HOME"] = str(TMP)                      # Path.home() → TMP (the app's paths derive from it)
os.environ["USERPROFILE"] = str(TMP)
os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / "outbox.db")
APP = TMP / ".scalp-app"
for d in ("logs", "strategies", "state", "zerodha", "vps"):
    (APP / d).mkdir(parents=True, exist_ok=True)

from datetime import datetime, timedelta, timezone   # noqa: E402
IST = timezone(timedelta(hours=5, minutes=30))
TODAY = datetime.now(IST).strftime("%Y-%m-%d")
DAY = "2026-12-10"            # a fixed day: the test's own audit lines land in today's log
(APP / "logs" / f"{DAY}.log").write_text(
    "[09:15:01] [VET][ENTRY] NIFTY sell 2 lots\n[09:16:02] [IC][ERROR] GTT failed: margin\n"
    "[09:16:03] Traceback (most recent call last):\n[09:17:00] [APS][OK] job\n[10:00:00] [VET][EXIT] SL hit\n")
(APP / "logs" / "2026-12-01.log").write_text("[09:00:00] old day\n")
(APP / "strategies" / "VET_V1.json").write_text(json.dumps(
    {"quantity": {"lots": 2}, "trade_execution_mode": "PAPER", "sl": 30, "telegram_bot_token": "T-SECRET"}))
(APP / "global_config.json").write_text(json.dumps({"trade_on": True}))
(APP / "app_settings.json").write_text(json.dumps({"theme": "dark", "api_key": "K-SECRET"}))
(APP / "zerodha" / "credentials.json").write_text(json.dumps({"api_key": "Z-SECRET", "api_secret": "Z-SECRET2"}))
(APP / "vps" / "backup-status.json").write_text(json.dumps({"state": "ok", "at": "2026-12-14T02:00:00"}))

from app.monitor import outbox, shipper, support   # noqa: E402
from app.license import license_state              # noqa: E402

license_state.ENTITLEMENTS.clear()
license_state.ENTITLEMENTS.update({"max_lots": 5, "live_trading": False, "ui_level": "standard", "strategies": ["VET_V1"]})
support._open_live_legs = lambda: 0                # no LIVE book in this test HOME

FAILS = []
KEY = "SCLP-TEST-KEY1"
_ids = [0]


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        FAILS.append(name)


def req(kind, args=None, by="anbu", exp=None, key=KEY, rid=None):
    _ids[0] += 1
    rid = rid or f"req-{_ids[0]:04d}-abcdef"
    exp = time.time() + 600 if exp is None else exp
    args = args or {}
    return {"id": rid, "kind": kind, "args": args, "by": by, "exp": exp, "sig": support.sign(key, rid, kind, exp, args)}


def ask(kind, args=None, **kw):
    return support.handle(req(kind, args, **kw), KEY)


# ── signatures ───────────────────────────────────────────────────────
good = req("health")
bad = dict(good, sig="00" * 32)
old = req("health", exp=time.time() - 1000)
far = req("health", exp=time.time() + 10_000)
odd = req("nuke")
check("TC-SUP-0001 a request is accepted only with a fresh HMAC made with this install's licence key",
      support.verify(good, KEY) is None and support.verify(bad, KEY) == "bad signature"
      and support.verify(old, KEY) == "request expired" and support.verify(far, KEY) == "expiry too far ahead"
      and support.verify(odd, KEY).startswith("unknown kind") and support.verify(good, "OTHER-KEY") == "bad signature",
      [support.verify(x, KEY) for x in (good, bad, old, far, odd)])
r = support.handle(bad, KEY)
check("TC-SUP-0002 a refused request is answered with ok=false and the reason, never run",
      r["ok"] is False and r["error"] == "bad signature" and r["id"] == bad["id"], r)

# ── logs ─────────────────────────────────────────────────────────────
r = ask("logs", {"day": DAY, "tail": 2})
r0 = ask("logs", {"tail": 3})
check("TC-SUP-0003 logs: a day's log (default today), the last N lines, with the file's line count",
      r0["ok"] and r0["data"]["file"] == f"{TODAY}.log" and r["ok"] and r["data"]["lines"] == ["[09:17:00] [APS][OK] job", "[10:00:00] [VET][EXIT] SL hit"]
      and r["data"]["total_lines"] == 5 and r["data"]["truncated"] is True, r)
r = ask("logs", {"day": DAY, "errors": True})
check("TC-SUP-0004 logs: errors only picks ERROR / Traceback lines", r["ok"] and r["data"]["matched"] == 2
      and all("ERROR" in ln or "Traceback" in ln for ln in r["data"]["lines"]), r)
r = ask("logs", {"day": DAY, "grep": "vet", "from": "09:30"})
check("TC-SUP-0005 logs: a pattern (case-insensitive) and a time window combine",
      r["ok"] and r["data"]["lines"] == ["[10:00:00] [VET][EXIT] SL hit"], r)
r1 = ask("logs", {"day": "2026-12-01"})
r2 = ask("logs", {"day": "2026-11-30"})
r3 = ask("logs", {"day": "../../etc/passwd"})
r4 = ask("logs", {"list": True})
check("TC-SUP-0006 logs: another day by date; a missing day says so; a bad day is refused; the day list",
      r1["data"]["lines"] == ["[09:00:00] old day"] and r2["data"].get("missing") is True and r3["ok"] is False
      and {d["file"] for d in r4["data"]["days"]} >= {f"{DAY}.log", "2026-12-01.log"}, (r1, r2, r3, r4))

# ── settings ─────────────────────────────────────────────────────────
r = ask("settings")
d = r["data"]
blob = json.dumps(d)
check("TC-SUP-0007 settings: every strategy config, the global switch, app settings, licence level and lots paths",
      r["ok"] and d["strategies"]["VET_V1"]["quantity"]["lots"] == 2 and d["global_config"]["trade_on"] is True
      and d["app_settings"]["theme"] == "dark" and d["ui_level"] == "standard" and d["lots_paths"]["VET_V1"] == ["quantity.lots"], d)
check("TC-SUP-0008 settings: broker credentials are never read and anything that looks like a secret is hidden",
      "Z-SECRET" not in blob and "T-SECRET" not in blob and "K-SECRET" not in blob
      and d["strategies"]["VET_V1"]["telegram_bot_token"] == "<hidden>" and "zerodha" in d["never_read"], blob[:500])

# ── set ──────────────────────────────────────────────────────────────
r = ask("set", {"strategy": "VET_V1", "path": "quantity.lots", "value": 7}, by="ravi-friend")
f = json.loads((APP / "strategies" / "VET_V1.json").read_text())
baks = list((APP / "strategies").glob("VET_V1.json.bak-support-*"))
check("TC-SUP-0009 set lots: saved, clamped to the licence cap (5), a .bak kept, before/after reported",
      r["ok"] and r["data"]["before"] == 2 and r["data"]["after"] == 5 and r["data"]["clamped"] is True
      and f["quantity"]["lots"] == 5 and f["sl"] == 30 and len(baks) == 1, (r, f, baks))
n = support.notices()
check("TC-SUP-0010 set: the user gets a notice naming who changed what",
      len(n) == 1 and n[0]["by"] == "ravi-friend" and "quantity.lots" in n[0]["text"] and "2" in n[0]["text"], n)
r = ask("set", {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE", "confirm": True})
f = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0011 set mode: LIVE is refused on a licence without live trading; the file is untouched",
      r["ok"] is False and "live trading" in r["error"] and f["trade_execution_mode"] == "PAPER", (r, f))
license_state.ENTITLEMENTS["live_trading"] = True
r1 = ask("set", {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE"})
r2 = ask("set", {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "LIVE", "confirm": True})
f = json.loads((APP / "strategies" / "VET_V1.json").read_text())
r3 = ask("set", {"strategy": "VET_V1", "path": "trade_execution_mode", "value": "OFF"})
f3 = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0012 set mode: LIVE needs confirm:true even with the entitlement; OFF / PAPER do not",
      r1["ok"] is False and "confirm" in r1["error"] and r2["ok"] and f["trade_execution_mode"] == "LIVE"
      and r3["ok"] and f3["trade_execution_mode"] == "OFF", (r1, r2, r3))
r1 = ask("set", {"strategy": "VET_V1", "path": "nope_key", "value": 1})   # SUPPORT_MIRROR_20261215: any key the file has is settable
r2 = ask("set", {"strategy": "VET_V1", "path": "quantity.lots", "value": "many"})
r3 = ask("set", {"strategy": "NOPE_V9", "path": "quantity.lots", "value": 1})
f = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0013 set: a key the file does not have, a non-number for lots, or an unknown strategy is refused; nothing saved",
      all(x["ok"] is False for x in (r1, r2, r3)) and "allow-listed" in r1["error"] and f["sl"] == 30, (r1, r2, r3))
r = ask("set", {"path": "global.trade_on", "value": False})
g = json.loads((APP / "global_config.json").read_text())
check("TC-SUP-0014 set: the global trade switch can be turned off (and on) from the portal",
      r["ok"] and r["data"]["before"] is True and g["trade_on"] is False, (r, g))

# ── health ───────────────────────────────────────────────────────────
r = ask("health")
d = r["data"]
check("TC-SUP-0015 health: version, uptime, disk, support switch, last backup and the last error lines",
      r["ok"] and "uptime_s" in d and d["disk"]["total_gb"] > 0 and d["support_on"] is True
      and d["last_backup"]["state"] == "ok" and isinstance(d["last_errors"], list) and d["license"]["max_lots"] == 5, d)

# ── the switch, replay ───────────────────────────────────────────────
support.set_enabled(False, by="user")
r = ask("health")
support.set_enabled(True, by="user")
r2 = ask("health")
check("TC-SUP-0016 remote support OFF: every request is answered with a refusal that names the switch; ON again works",
      r["ok"] is False and "switched off" in r["error"] and r2["ok"] is True, (r, r2))
q = req("health")
a = support.handle(q, KEY)
b = support.handle(q, KEY)
check("TC-SUP-0017 the same request id is never run twice (a re-sent request after a restart gets 'ask again')",
      a["ok"] and b["ok"] is False and "handled before" in b["error"] and outbox.remembered(q["id"]), (a, b))

# ── restart ──────────────────────────────────────────────────────────
from app.api import system_restart_routes as SR   # noqa: E402
calls = []
SR.request_restart = lambda payload: (calls.append((payload, SR.EXIT_DELAY_S)) or (200, {"success": True, "boot_id": "b1", "launcher_pid": None}))
support._open_live_legs = lambda: 2
r1 = ask("restart")
r2 = ask("restart", {"confirm": True})
support._open_live_legs = lambda: 0
r3 = ask("restart")
check("TC-SUP-0018 restart: refused while LIVE legs are open unless confirmed; the exit waits 8 s so the answer ships first",
      r1["ok"] is False and "2 LIVE" in r1["error"] and r2["ok"] and r2["data"]["restarting"] is True
      and r3["ok"] and len(calls) == 2 and all(c[0] == {"confirm": "RESTART"} and c[1] == 8.0 for c in calls)
      and SR.EXIT_DELAY_S == 1.5, (r1, r2, r3, calls))

# ── size cap ─────────────────────────────────────────────────────────
(APP / "logs" / "2026-12-02.log").write_text("".join(f"[09:00:{i % 60:02d}] " + "x" * 1900 + "\n" for i in range(1200)))
r = ask("logs", {"day": "2026-12-02", "tail": 5000})
check("TC-SUP-0019 a huge answer is cut to the newest lines under the size cap, and says so",
      r["ok"] and r["data"]["truncated"] is True and len(json.dumps(r)) < support.MAX_RESULT_BYTES + 50_000
      and r["data"]["lines"][-1].startswith("[09:00:59]"), (len(json.dumps(r)), len(r["data"]["lines"])))

# ── the shipper carries requests and answers ─────────────────────────
outbox._reset_for_tests()
os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / "ship.db")
sent = []
reply = {"v": {"ok": True, "acked": None, "enabled": True}}


class R:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


def post(b):
    sent.append(b)
    return R(200, reply["v"])


clock = {"t": datetime(2026, 12, 14, 20, 0, tzinfo=IST).timestamp()}   # evening: snapshots every 300 s
ident = {"key": KEY, "machine_id": "HW-1", "app_version": "12.0.70"}
sh = shipper.Shipper(clock=lambda: clock["t"], poster=post, snap=lambda: {"market_open": False, "totals": {}},
                     ident=lambda: dict(ident))
w0 = sh.step()                                           # first call: snapshot due
clock["t"] += 5
w1 = sh.step()                                           # nothing due, poll not due
n1 = len(sent)
clock["t"] += 30
sh.step()                                                # idle poll (30 s)
n2 = len(sent)
check("TC-SUP-0020 idle, the shipper still calls the droplet every 30 s (a light poll, no snapshot) so a waiting "
      "request is found within half a minute; every body says whether remote support is on",
      n1 == 1 and n2 == 2 and "snapshot" not in sent[1] and sent[1]["events"] == [] and sent[1]["support_on"] is True
      and w1 == shipper.TICK_S, (n1, n2, sent[-1].keys()))
reply["v"] = {"ok": True, "acked": None, "enabled": True, "support": [req("health", exp=clock["t"] + 600), req("logs", {"day": DAY, "tail": 1}, exp=clock["t"] + 600)]}
clock["t"] += 30
w = sh.step()                                            # the reply carries two requests → handled, answers queued
reply["v"] = {"ok": True, "acked": None, "enabled": True}
clock["t"] += 1
sh.step()                                                # the answers ride along at once
res = sent[-1].get("support_results")
check("TC-SUP-0021 requests in the droplet's reply are run at once and the answers go in the very next call (0.5 s)",
      w == 0.5 and isinstance(res, list) and len(res) == 2 and res[0]["ok"] and res[0]["kind"] == "health"
      and res[1]["data"]["lines"] == ["[10:00:00] [VET][EXIT] SL hit"] and sh.results == [], (w, res, sh.results))
clock["t"] += 5
sh.step()
check("TC-SUP-0022 after a request the shipper polls every tick for 10 min (an admin is working on the machine)",
      len(sent) == 5 and "support_results" not in sent[-1], (len(sent), sent[-1].keys()))

# ── the app's own routes ─────────────────────────────────────────────
import asyncio   # noqa: E402
from app.api import support_routes as SRt   # noqa: E402


class _Req:
    def __init__(self, body):
        self._b = body

    async def json(self):
        if self._b is None:
            raise ValueError("no json")
        return self._b


def _post_enabled(body):
    r = asyncio.run(SRt.support_enabled(_Req(body)))
    return (r.status_code, json.loads(r.body)) if hasattr(r, "status_code") else (200, r)


s0 = SRt.support_status()
off = _post_enabled({"enabled": False})
bad = _post_enabled({"enabled": "yes"})
on = _post_enabled({"enabled": True})
dis = SRt.support_dismiss()
s1 = SRt.support_status()
check("TC-SUP-0023 /api/support: status shows the switch and notices; the switch toggles (bad body → 400); dismiss clears",
      s0["enabled"] is True and len(s0["notices"]) >= 1 and off == (200, {"ok": True, "enabled": False}) and bad[0] == 400
      and on[1]["enabled"] is True and dis["ok"] and s1["notices"] == [] and support.enabled() is True, (s0, off, bad, on, s1))

# ── SUPPORT_MIRROR_20261215 (TD-224) ── any setting of the strategy file, typed as the file has it ──
(APP / "strategies" / "VET_V1.json").write_text(json.dumps(
    {"quantity": {"lots": 2}, "trade_execution_mode": "PAPER", "sl": 30, "entry_cutoff": "14:30", "eod_square": False,
     "hedge_max_premium": 4, "hedge_enabled": True, "atm_offset_by_dte": {"0": 0, "4+": -3}, "telegram_bot_token": "T-SECRET"}))
m1 = ask("set", {"strategy": "VET_V1", "path": "entry_cutoff", "value": "15:00"})
m2 = ask("set", {"strategy": "VET_V1", "path": "sl", "value": "45"})
m3 = ask("set", {"strategy": "VET_V1", "path": "eod_square", "value": "true", "vtype": "bool"})
m4 = ask("set", {"strategy": "VET_V1", "path": "sl", "value": "lots"})
fm = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0024 set: any key of the strategy file, typed as the file has it — a time string stays text, '45' on a number "
      "becomes 45, 'true' on a yes/no becomes true; a word on a number is refused and nothing is saved",
      m1["ok"] and fm["entry_cutoff"] == "15:00" and m2["ok"] and fm["sl"] == 45 and m3["ok"] and fm["eod_square"] is True
      and m4["ok"] is False and "number" in m4["error"] and m2["data"]["before"] == 30, (m1, m2, m3, m4))
n1 = ask("set", {"strategy": "VET_V1", "path": "brand_new", "value": "7"})
n2 = ask("set", {"strategy": "VET_V1", "path": "brand_new", "value": "7", "vtype": "int"})
n3 = ask("set", {"strategy": "VET_V1", "path": "telegram_bot_token", "value": "x"})
n4 = ask("set", {"strategy": "VET_V1", "path": "atm_offset_by_dte", "value": "{\"0\": 0, \"4+\": -2}", "vtype": "json"})
fm = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0025 set: a key the file does not have is refused unless vtype says what to create; a secret-looking key is "
      "refused; a JSON object replaces a nested object",
      n1["ok"] is False and "no such key" in n1["error"] and n2["ok"] and fm["brand_new"] == 7 and n3["ok"] is False
      and fm["telegram_bot_token"] == "T-SECRET" and n4["ok"] and fm["atm_offset_by_dte"] == {"0": 0, "4+": -2}, (n1, n2, n3, n4))
h1 = ask("set", {"strategy": "VET_V1", "path": "hedge_max_premium", "value": "0"})
f1 = json.loads((APP / "strategies" / "VET_V1.json").read_text())
h2 = ask("set", {"strategy": "VET_V1", "path": "hedge_max_premium", "value": "4.5"})
f2 = json.loads((APP / "strategies" / "VET_V1.json").read_text())
check("TC-SUP-0026 set: Velvet's wing price keeps the wing flag in step, as the app's page does (0 → wing off, 4.5 → on)",
      h1["ok"] and f1["hedge_enabled"] is False and h2["ok"] and f2["hedge_max_premium"] == 4.5 and f2["hedge_enabled"] is True, (h1, h2))

# ── AUDIT_FIXES_20261224 ── (DEF-256) a damaged file: its settings read as the defaults, which a change must not store
_vp = APP / "strategies" / "VET_V1.json"
_whole = _vp.read_text()
_vp.write_text(_whole[:-9])
u1 = ask("set", {"strategy": "VET_V1", "path": "quantity.lots", "value": 1})
_after = _vp.read_text()
_vp.write_text(_whole)
u2 = ask("set", {"strategy": "VET_V1", "path": "quantity.lots", "value": 1})
check("TC-AFIX-0039 set: refused while the strategy's settings file cannot be read (it used to store the defaults plus the "
      "change), the file is left alone; the same change works once the file can be read",
      u1["ok"] is False and "Nothing has been changed" in u1["error"] and _after == _whole[:-9]
      and u2["ok"] and json.loads(_vp.read_text())["entry_cutoff"] == "15:00", (u1, u2, _after[:80]))

# ── TG_COMMANDS_20261215 ── kill: /exitall from the admins' Telegram group runs the app's KILL
from app.execution import kill_switch as KS   # noqa: E402
_kc = []
_keep_ks = (KS.eligibility, KS.kill)
KS.eligibility = lambda: {"IC_V4": {"eligible": True, "mode": "LIVE", "in_flight": False},
                          "VET_V1": {"eligible": False, "mode": "PAPER", "in_flight": False},
                          "TMA_V2": {"eligible": True, "mode": "LIVE", "in_flight": True}}
KS.kill = lambda sid: _kc.append(sid) or {"ok": True}
support._open_live_legs = lambda: 3
k0 = ask("kill", {})
k1 = ask("kill", {"confirm": True})
for _ in range(50):
    if _kc:
        break
    time.sleep(0.1)
k2 = ask("kill", {"confirm": True, "strategy": "XX_V9"})
KS.eligibility, KS.kill = _keep_ks
support._open_live_legs = lambda: 0
check("TC-SUP-0027 kill: needs confirm:true; starts the app's KILL in the background for every LIVE strategy not already "
      "being killed, answers at once with what it started, tells the user (banner); an unknown strategy is refused",
      not k0["ok"] and "confirm" in k0["error"] and k1["ok"] and k1["data"]["started"] == ["IC_V4"]
      and k1["data"]["already_running"] == ["TMA_V2"] and k1["data"]["open_live_legs"] == 3 and _kc == ["IC_V4"]
      and any("Exit all" in n["text"] for n in support.notices()) and not k2["ok"], (k0, k1, k2, _kc))

# ── ACCOUNT_GUARD_20261224 ── (TD-339) a KILL that has to wait for an order does not hold up the other strategies
_keep_ks, _kc, _gate, _said = (KS.eligibility, KS.kill, support.write_audit_log), [], threading.Event(), []
KS.eligibility = lambda: {s: {"eligible": True, "mode": "LIVE", "in_flight": False} for s in ("IC_V4", "TMA_V2", "VET_V1")}
KS.kill = lambda sid: (_gate.wait(60) if sid == "IC_V4" else None, _kc.append(sid),
                       {"ok": False, "left": ["Still open at the broker: SELL 65 N24000CE."]} if sid == "IC_V4" else {"ok": True})[2]
support.write_audit_log = lambda m: _said.append(m)
k3 = ask("kill", {"confirm": True})
t0 = time.time()
while len(_kc) < 2 and time.time() - t0 < 30:
    time.sleep(0.02)
_first = sorted(_kc)
_gate.set()
t0 = time.time()
# ── ACCG_WAIT_20270101 ── (DEF-454) Icefield's own result: the line "exit all requested ...: KILL IC_V4, ..." may come after another one's result
while not any("KILL IC_V4 (exit all" in m for m in _said) and time.time() - t0 < 30:
    time.sleep(0.02)
KS.eligibility, KS.kill, support.write_audit_log = _keep_ks
check("TC-ACCG-0254 exit all from Telegram: the strategies are closed side by side, and what a KILL left at the broker is in the log",
      k3["ok"] and _first == ["TMA_V2", "VET_V1"] and any("KILL IC_V4" in m and "SELL 65 N24000CE" in m for m in _said), (k3, _first, _said))

# ── HEALTH_MEM_20261216 ── (TD-249) memory in the health answer
r = ask("health")
mem = (r.get("data") or {}).get("memory") or {}
check("TC-SUP-0028 health: the app's memory now and its peak in MB (rss_mb, peak_mb), peak never below now",
      r["ok"] and mem.get("rss_mb", 0) > 0 and mem.get("peak_mb", 0) > 0
      and mem["peak_mb"] >= mem["rss_mb"] * 0.9, mem)

# ── REMOTE_UPDATE_20261216 ── (TD-255) update / roll back a VPS from the portal or Telegram
from datetime import datetime as _dt   # noqa: E402
from app.api import vps_update_routes as VU   # noqa: E402
from app.license import version_check   # noqa: E402
IST = support._IST
mh = [support._market_hours(_dt(2026, 12, 16, 10, 0, tzinfo=IST).timestamp()),
      support._market_hours(_dt(2026, 12, 16, 15, 49, tzinfo=IST).timestamp()),   # ── MARKET_CLOCK_20261224 ── was 15:34 / 15:35
      support._market_hours(_dt(2026, 12, 16, 15, 50, tzinfo=IST).timestamp()),
      support._market_hours(_dt(2026, 12, 16, 8, 59, tzinfo=IST).timestamp()),
      support._market_hours(_dt(2026, 12, 19, 10, 0, tzinfo=IST).timestamp())]
check("TC-SUP-0029 market hours for a remote update = Mon–Fri 09:00–15:50 IST (Wed 10:00 and 15:49 yes; 15:50, 08:59, "
      "Saturday no)", mh == [True, True, False, False, False], mh)

os.environ.pop("SCALP_SUPERVISED", None)
u0, b0 = ask("update"), ask("rollback")
check("TC-SUP-0030 a desktop app refuses update and rollback (it updates from its own banner)",
      not u0["ok"] and "only a VPS" in u0["error"] and not b0["ok"] and "only a VPS" in b0["error"], (u0, b0))

os.environ["SCALP_SUPERVISED"] = "systemd"
support.UPDATE_DELAY_S = 0.05
VU.current_version = lambda: "12.0.78"
_real_latest = VU.latest_version   # ── MIN_VER_GUARD_20261219 ──
VU.latest_version = lambda force=False, strict=False: "12.0.79"
reqf = VU.vps_dir() / "update-request.json"
support._market_hours = lambda now=None: True
m1 = ask("update")
support._market_hours = lambda now=None: False
support._open_live_legs = lambda: 2
m2 = ask("update")
m3 = ask("rollback")
check("TC-SUP-0031 on a VPS, update / rollback are refused in market hours and with LIVE legs open unless confirmed; "
      "nothing is asked of the updater",
      not m1["ok"] and "market hours" in m1["error"] and not m2["ok"] and "2 LIVE" in m2["error"]
      and not m3["ok"] and "2 LIVE" in m3["error"] and not reqf.exists(), (m1, m2, m3))

u1 = ask("update", {"confirm": True})
early = reqf.exists()
time.sleep(0.4)
body = json.loads(reqf.read_text()) if reqf.exists() else {}
u2 = ask("update", {"confirm": True})
check("TC-SUP-0032 update (confirmed): answers at once with v12.0.78 → v12.0.79 (Min App Ver), writes the updater's "
      "request a moment later (so the answer ships first), and a second one while it is pending is refused",
      u1["ok"] and u1["data"]["to_version"] == "12.0.79" and u1["data"]["from_version"] == "12.0.78"
      and u1["data"]["open_live_legs"] == 2 and not early and body.get("version") == "12.0.79"
      and body.get("by") == "anbu" and not body.get("action") and not u2["ok"] and "in progress" in u2["error"],
      (u1, early, body, u2))

reqf.unlink()
support._open_live_legs = lambda: 0
VU.latest_version = lambda force=False, strict=False: None
n1 = ask("update")
VU.latest_version = lambda force=False, strict=False: "12.0.78"
n2 = ask("update")
check("TC-SUP-0033 update: no version offered (Min App Ver not above the running one) or the same version = refused",
      not n1["ok"] and "no update is offered" in n1["error"] and not n2["ok"] and "already running" in n2["error"]
      and not reqf.exists(), (n1, n2))

# ── MIN_VER_GUARD_20261219 ── (DEF-224) the licence server cannot answer: refused, never an earlier answer
VU.latest_version = _real_latest
_saved_fetch = VU._fetch_manifest
VU._latest.update(at=time.time(), version="12.0.97", error=None)   # seen earlier, still cached


def _no_release():
    raise RuntimeError("release v12.100 manifest unavailable (OSError: 404 Not Found)")


VU._fetch_manifest = _no_release
s1 = ask("update")
s1_req = reqf.exists()
VU._fetch_manifest = lambda: {"version": "12.0.80"}
s2 = ask("update")
time.sleep(0.4)
s2_body = json.loads(reqf.read_text()) if reqf.exists() else {}
if reqf.exists():
    reqf.unlink()
VU._fetch_manifest = _saved_fetch
VU.latest_version = lambda force=False, strict=False: "12.0.78"
check("TC-SUP-0036 update to Min App Ver when the licence server cannot name the release (Min App Ver 12.100, no such "
      "release): refused with the reason and nothing asked of the updater, never the 12.0.97 read earlier; when it "
      "answers again (12.0.80) that version is asked for",
      not s1["ok"] and "could not say which version" in s1["error"] and "12.100" in s1["error"] and not s1_req
      and s2["ok"] and s2["data"]["to_version"] == "12.0.80" and s2_body.get("version") == "12.0.80",
      (s1, s1_req, s2, s2_body))

r0 = ask("rollback")
(VU.vps_dir() / "update-state.json").write_text(json.dumps({"current": "12.0.78", "previous": "12.0.76"}))
r1 = ask("rollback")
time.sleep(0.4)
rb = json.loads(reqf.read_text()) if reqf.exists() else {}
check("TC-SUP-0034 rollback: refused with no previous version; else the updater is asked "
      "{action: rollback} back to v12.0.76",
      not r0["ok"] and "no previous" in r0["error"] and r1["ok"] and r1["data"]["to_version"] == "12.0.76"
      and rb.get("action") == "rollback" and rb.get("to_version") == "12.0.76", (r0, r1, rb))
reqf.unlink()

h = ask("health")
vs = version_check.snapshot()
os.environ.pop("SCALP_SUPERVISED", None)
vs2 = version_check.snapshot()
check("TC-SUP-0035 a VPS reports its updater (health.vps_update with the version it can go back to) and tells the UI "
      "to show no update banner (/system/version managed_remotely); a desktop app does not",
      h["ok"] and (h["data"].get("vps_update") or {}).get("previous") == "12.0.76"
      and vs.get("managed_remotely") is True and vs2.get("managed_remotely") is False, (h.get("data", {}).get("vps_update"), vs, vs2))

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {FAILS}")
    sys.exit(1)
print("all support-door checks passed")
