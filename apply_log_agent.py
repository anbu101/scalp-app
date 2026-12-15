#!/usr/bin/env python3
"""LOG_AGENT_20261215 — TD-235, onboarding piece 8 of 9: the log-watching agent, droplet half.

Decided by Anbu on 15 Dec 2026: the subscription route (a scheduled Claude task on his own plan, no API cost) and
reports to the admins' Telegram group (Fleet Monitor's Telegram targets).
Layer 1 (monitor_server/known_causes.py): fixed rules, built from the 90 days of real alerts, add a likely cause and
the fix under an alert in the Telegram message, within the minute it arrives (relay.py).
Layer 2 base (monitor_server/health.py, server.py, pages.py, scalp-support): GET /api/v1/support/digest gives a
scheduled Claude task every machine's alerts with their diagnosis and the VPS day-log errors (TD-234); POST
/api/v1/support/report keeps its report for a new Health page and sends it to the Telegram targets;
`scalp-support digest` / `scalp-support report`. Nothing here changes a machine.
Tests monitor_server/test_log_agent.py (TC-LOGAG-0001..0010).
Usage: python3 apply_log_agent.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'LOG_AGENT_20261215'
PARENT = 'SUPPORT_DOOR_20261214'
PARENT_FILE = 'scalp-support'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_log_agent.py"
  ]
 ],
 [
  ".",
  [
   "python3",
   "monitor_server/test_monitor_server.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/relay.py": [
  [
   "from zoneinfo import ZoneInfo\n",
   "from zoneinfo import ZoneInfo\n\nimport known_causes   # ── LOG_AGENT_20261215 ──\n",
   1
  ],
  [
   "    lines.append(escape(str(d.get(\"message\") or \"\"))[:900])\n",
   "    lines.append(escape(str(d.get(\"message\") or \"\"))[:900])\n    dg = known_causes.diagnose(ev[\"kind\"], d)   # ── LOG_AGENT_20261215 ── (TD-235 layer 1) likely cause + fix\n    if dg:\n        lines += [f\"💡 <i>Likely cause:</i> {escape(dg['cause'])}\", f\"🔧 <i>Fix:</i> {escape(dg['fix'])}\"]\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "  POST /machine/{key}/support/ask    a request (kind + fields) → waits for the machine's shipper (its ingest reply carries it)\n",
   "  POST /machine/{key}/support/ask    a request (kind + fields) → waits for the machine's shipper (its ingest reply carries it)\n  ── LOG_AGENT_20261215 ── (TD-235) the nightly health check, done by a scheduled Claude task on Anbu's plan\n  GET  /api/v1/support/digest?day=   every machine's alerts (with the known-cause diagnosis) + VPS day-log errors (admin token)\n  POST /api/v1/support/report        the report it writes back → the Health page + the Telegram targets\n  GET  /health                       the reports\n",
   1
  ],
  [
   "import support   # ── SUPPORT_DOOR_20261214 ──\n",
   "import support   # ── SUPPORT_DOOR_20261214 ──\nimport health    # ── LOG_AGENT_20261215 ──\n",
   1
  ],
  [
   "    support.init()             # ── SUPPORT_DOOR_20261214 ──\n",
   "    support.init()             # ── SUPPORT_DOOR_20261214 ──\n    health.init()              # ── LOG_AGENT_20261215 ──\n",
   1
  ],
  [
   "\n\ndef _trade_filters(request: Request) -> dict:",
   "\n\n# ── LOG_AGENT_20261215 ── (TD-235 layer 2) the nightly health check: a scheduled Claude task on Anbu's plan\n# reads the digest, writes the report back; the report goes to the Health page and the Telegram targets.\n@app.get(\"/api/v1/support/digest\")\ndef support_digest(request: Request, day: str = \"\"):\n    who = _token_admin(request)\n    if not who:\n        return _token_refused()\n    d = _day(day, pages.now_ist_day())\n    store.audit(who[\"username\"], \"health_digest\", d, client_ip(request))\n    return {\"ok\": True, **health.digest(d)}\n\n\n@app.post(\"/api/v1/support/report\")\nasync def support_report(request: Request):\n    who = _token_admin(request)\n    if not who:\n        return _token_refused()\n    try:\n        body = await request.json()\n        assert isinstance(body, dict)\n    except Exception:\n        return JSONResponse({\"ok\": False, \"error\": \"bad json\"}, status_code=400)\n    try:\n        rep = health.save_report(str(body.get(\"day\") or \"\"), who[\"username\"], body)\n    except ValueError as e:\n        return JSONResponse({\"ok\": False, \"error\": str(e)}, status_code=400)\n    sent = relay.broadcast(health.telegram_text(rep)) if body.get(\"send\", True) else 0\n    store.audit(who[\"username\"], \"health_report\", f\"{rep['day']} #{rep['id']} (via Claude / CLI)\", client_ip(request))\n    return {\"ok\": True, \"id\": rep[\"id\"], \"telegram\": sent}\n\n\n@app.get(\"/health\", response_class=HTMLResponse)\ndef health_page(request: Request):\n    u = _user(request)\n    if not u:\n        return _to_login()\n    return pages.health_page(u, health.reports(30), badge=_badge())\n\n\ndef _trade_filters(request: Request) -> dict:",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "(\"/day\", \"Day summary\", \"▤\"), (\"/support\", \"Support\", \"✚\")]   # ── SUPPORT_UX_20261215 ──",
   "(\"/day\", \"Day summary\", \"▤\"), (\"/support\", \"Support\", \"✚\"),\n       (\"/health\", \"Health\", \"♥\")]   # ── SUPPORT_UX_20261215 ── ── LOG_AGENT_20261215 ── Health",
   1
  ],
  [
   "\n\ndef now_ist_day(",
   "\n\n# ── LOG_AGENT_20261215 ── (TD-235) the nightly health reports written by the scheduled Claude task\ndef health_page(user, reports, badge: int = 0) -> str:\n    if not reports:\n        body = ('<div class=\"box\"><p class=\"empty\">No health report yet. Each evening after the close a scheduled '\n                'Claude task reads every machine\\'s alerts and day log and writes one here.</p></div>')\n    else:\n        body = \"\"\n        for r in reports:\n            att = [m for m in r[\"machines\"] if m[\"status\"] == \"attention\"]\n            rows = \"\".join(\n                f'<tr><td><b>{e(m[\"label\"])}</b></td><td><span class=\"chip k-{\"CRITICAL\" if m[\"status\"] == \"attention\" else \"TRADE_EXIT\"}\">'\n                f'{\"attention\" if m[\"status\"] == \"attention\" else \"ok\"}</span></td><td>{e(m[\"text\"])}</td></tr>'\n                for m in sorted(r[\"machines\"], key=lambda m: (m[\"status\"] != \"attention\", m[\"label\"])))\n            body += (f'<div class=\"box\"><h4>{e(r[\"day\"])} · {len(r[\"machines\"]) - len(att)} ok, {len(att)} need attention'\n                     f' <span class=\"muted\">· by {e(r[\"author\"])} at {e(dt(r[\"created\"]))}</span></h4>'\n                     f'<p>{e(r[\"summary\"])}</p>'\n                     + (f'<div class=\"tbl stack\"><table><tr><th>Machine</th><th>Status</th><th>What happened · cause · fix</th></tr>'\n                        f'{rows}</table></div>' if rows else \"\") + '</div>')\n    note = ('<p class=\"foot\">Written by a scheduled Claude task from each machine\\'s alerts and day log. It never changes '\n            'a machine: a fix is applied by an admin through the machine\\'s Support page.</p>')\n    return layout(\"Health\", '<h1>Health</h1>' + body + note, user, \"/health\", badge=badge)\n\n\ndef now_ist_day(",
   1
  ]
 ],
 "scalp-support": [
  [
   "  scalp-support restart ravi [--confirm]         --confirm: also with LIVE legs open\n",
   "  scalp-support restart ravi [--confirm]         --confirm: also with LIVE legs open\n  ── LOG_AGENT_20261215 ── (TD-235) the nightly health check\n  scalp-support digest [--day 2026-12-15]        every machine's alerts (with likely cause) + VPS day-log errors\n  scalp-support report FILE|- [--no-telegram]   save the night's report {day, summary, machines:[{key, status:\n                                                 ok|attention, text}]} → portal Health page + the admins' Telegram\n",
   1
  ],
  [
   "    if cmd == \"result\":\n",
   "    # ── LOG_AGENT_20261215 ── (TD-235) the nightly health check (a scheduled Claude task runs these)\n    if cmd == \"digest\":\n        day = flag(args, \"--day\", \"\") or \"\"\n        out = call(\"GET\", \"/api/v1/support/digest\" + (f\"?day={day}\" if day else \"\"), base=base)\n        print(json.dumps(out, indent=1, ensure_ascii=False))\n        return\n    if cmd == \"report\":\n        no_tg = bool(flag(args, \"--no-telegram\", False, has_value=False))\n        src = args[0] if args else \"-\"\n        try:\n            body = json.loads(sys.stdin.read() if src == \"-\" else Path(src).read_text())\n            assert isinstance(body, dict)\n        except Exception as e:\n            die(f\"report: not a JSON object ({e})\")\n        if no_tg:\n            body[\"send\"] = False\n        out = call(\"POST\", \"/api/v1/support/report\", body, base=base)\n        print(json.dumps(out) if raw else f\"report #{out.get('id')} saved; Telegram messages queued: {out.get('telegram')}\")\n        return\n    if cmd == \"result\":\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/known_causes.py": "\"\"\"\nmonitor_server/known_causes.py — ── LOG_AGENT_20261215 ── (TD-235, layer 1)\n\nFixed rules that put a likely cause and the fix next to an alert, within the\nminute the alert arrives: no AI, no cost. Each rule matches the alert's kind\nand its title + message (the texts the app really sends; the list was built from\nthe 90 days of alerts on this droplet, 15 Dec 2026). The first rule that matches\nwins; an alert no rule knows gets nothing added. The nightly report (layer 2,\na scheduled Claude task on Anbu's plan) reads the same diagnosis in the digest.\n\nA rule never acts: it only says what is likely wrong and what an admin or the\nuser should do.\n\"\"\"\n\nfrom __future__ import annotations\n\nimport re\nfrom typing import Any, Dict, List, Optional\n\nALERTS = (\"CRITICAL\", \"ORDER_REJECTED\", \"SYSTEM_ALERT\")\n\n# (id, kinds, pattern, cause, fix). Patterns run on \"<title> | <message>\", case-insensitive.\nRULES: List[tuple] = [\n    (\"kite_ip_not_allowed\", ALERTS, r\"IP \\(.*?\\) is not allowed to place orders|not allowed to place orders\",\n     \"Kite refused the order: the address it came from is not on the Kite app's IP whitelist.\",\n     \"Add the machine's static IP on developers.kite.trade (the Kite app → IP whitelist). \"\n     \"On a VPS the app sends orders over IPv4; the IP is on the user's welcome sheet.\"),\n    (\"kite_session\", ALERTS, r\"TokenException|access_token|api_key.{0,20}access_token|session expired|\"\n                             r\"Incorrect `?api_key`? or `?access_token|invalid session\",\n     \"The Kite session has ended (Kite logs every session out each morning, and on a password change).\",\n     \"The user logs in to Kite again in the app (Connections → Kite → Login). Nothing trades until then.\"),\n    (\"kite_not_logged_in\", (\"SYSTEM_ALERT\", \"CRITICAL\"), r\"Kite is not logged in\",\n     \"The user has not logged in to Kite today.\",\n     \"Remind the user to log in to Kite in the app before the open; the app picks the session up by itself.\"),\n    (\"margin_short\", ALERTS, r\"insufficient (funds|margin)|margin (is )?(short|not enough|exceeds)|\"\n                             r\"required margin|RMS:Margin\",\n     \"Not enough margin in the Kite account for this order.\",\n     \"The user adds funds in Kite or lowers the strategy's lots (Settings). Check Kite positions: a \"\n     \"half-placed entry may need closing.\"),\n    (\"relay_down\", ALERTS, r\"order relays are DOWN|relays? (is |are )?down\",\n     \"The app lost its order connection to Kite (internet or Kite trouble on that machine).\",\n     \"It recovers by itself. If it is not back within 2 minutes: check the machine's internet, then \"\n     \"restart the app (support door → Restart). Live orders cannot go out meanwhile.\"),\n    (\"gtt_unfilled\", (\"CRITICAL\", \"ORDER_REJECTED\"), r\"GTT .*triggered.*has not filled|buy-back order .*not filled\",\n     \"A stop-loss fired but its buy-back order did not fill: the price ran past the order's limit.\",\n     \"Open the Kite order book now: modify that order to market or exit the leg in Kite.\"),\n    (\"stale_carry\", (\"CRITICAL\",), r\"refusing to restore a .*old carry snapshot\",\n     \"The app found an old saved position and would not trust it.\",\n     \"Compare the Kite positions with the app's Dashboard now and close anything the app does not know about.\"),\n    (\"unwound_entry\", (\"CRITICAL\",), r\"entry failed|IC_UNWOUND|unwound\",\n     \"A live entry failed part-way, so the app unwound the legs that had filled.\",\n     \"Check Kite positions are flat for that strategy; the reason for the failure is in the alert text.\"),\n    (\"feed_down\", (\"CRITICAL\",), r\"data connection is not up|no NIFTY spot candle yet\",\n     \"The market-data connection is down, so the strategy cannot decide.\",\n     \"It retries by itself. If it lasts past 2 minutes: check the machine's internet and the Kite login, \"\n     \"then restart the app.\"),\n    (\"feed_stall\", (\"SYSTEM_ALERT\",), r\"no NIFTY tick for \\d+s|no spot candle for \\d+s\",\n     \"The market-data feed stalled; the app reconnects by itself.\",\n     \"Nothing, unless no \\\"feed back\\\" note follows within 2 minutes; then restart the app.\"),\n    (\"rebuild_failed\", (\"SYSTEM_ALERT\", \"CRITICAL\"), r\"rebuild failed \\(Kite returned\",\n     \"Kite's history did not cover the gap, so the strategy's signals are held back while it retries.\",\n     \"Nothing at first; if signals are still held after 10 minutes, restart the app.\"),\n    (\"disk_full\", ALERTS, r\"No space left on device|disk (is )?(full|nearly full)|low on disk\",\n     \"The machine's disk is full.\",\n     \"Free space: `sudo scalp-backup list` and remove old backups, or clear old recordings; then restart the app.\"),\n    (\"order_rejected_other\", (\"ORDER_REJECTED\",), r\".\",\n     \"Kite rejected the order; the reason is in the alert text.\",\n     \"Check the reason (price band, freeze quantity, market closed …) and Kite positions; if a strategy \"\n     \"is left half in, close it in Kite.\"),\n]\n_COMPILED = [(rid, kinds, re.compile(pat, re.I | re.S), cause, fix) for rid, kinds, pat, cause, fix in RULES]\n\n\ndef diagnose(kind: str, data: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:\n    \"\"\"{id, cause, fix} for the first rule that matches this alert, else None. Never raises.\"\"\"\n    try:\n        if kind not in ALERTS:\n            return None\n        d = data or {}\n        text = f\"{d.get('title') or ''} | {d.get('message') or ''}\"\n        for rid, kinds, rx, cause, fix in _COMPILED:\n            if kind in kinds and rx.search(text):\n                return {\"id\": rid, \"cause\": cause, \"fix\": fix}\n    except Exception:\n        return None\n    return None\n",
 "monitor_server/health.py": "\"\"\"\nmonitor_server/health.py — ── LOG_AGENT_20261215 ── (TD-235, layer 2 base)\n\nThe nightly health check of every machine, done by a scheduled Claude task on\nAnbu's own Claude plan (no API cost; decided 15 Dec 2026). This droplet only\nprepares and keeps:\n\n  digest(day)   one compact bundle per machine for Claude to read: label, version,\n                last seen, the day's alerts with the known-cause diagnosis\n                (known_causes.py), and the day's error lines from the VPS day log\n                the licence server keeps (vps_logs, 14 days): each distinct line once,\n                with how often and first/last time, and the two lines before its first\n                time. Desktop machines send no day log: Claude reads theirs through the\n                support door (scalp-support logs <machine> --errors).\n  save_report   the report Claude writes: a summary and, per machine, ok / attention\n                and a short text. Kept here (the portal's Health page) and sent to the\n                Telegram targets (the admins' group).\n\nNothing here changes a machine. A suggested fix is applied by an admin through\nthe support door, which records it on the audit trail.\n\"\"\"\n\nfrom __future__ import annotations\n\nimport gzip\nimport hashlib\nimport json\nimport os\nimport re\nimport time\nfrom datetime import datetime\nfrom pathlib import Path\nfrom typing import Any, Dict, List, Optional\n\nimport known_causes\nimport store\nfrom store import IST\n\nVPS_LOGS = Path(os.environ.get(\"MONSRV_VPS_LOGS\", \"/opt/scalp-license/data/vps_logs\"))\nERROR_RE = re.compile(r\"ERROR|CRITICAL|Traceback|Exception|\\[ERR|REJECTED|FAILED\", re.I)\nNOISE_RE = re.compile(r\"reject=|rejection=|\\[HA\\]\\[REJECT\\]\")      # signal filters, not faults\nMAX_DISTINCT = 30            # distinct error lines per machine in the digest\nMAX_LINE = 300\nMAX_RAW_READ = 200 * 1024 * 1024\nKEEP_REPORT_DAYS = 120\nTG_MAX = 3800                # Telegram allows 4096 characters\n\nSCHEMA = \"\"\"\nCREATE TABLE IF NOT EXISTS health_reports (\n  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, created REAL NOT NULL, author TEXT NOT NULL,\n  summary TEXT NOT NULL, machines TEXT NOT NULL);\nCREATE INDEX IF NOT EXISTS health_reports_day ON health_reports (day);\n\"\"\"\n\n\ndef init() -> None:\n    with store.conn() as c:\n        c.executescript(SCHEMA)\n\n\ndef _slot(key: str) -> str:\n    return hashlib.sha256(key.strip().upper().encode()).hexdigest()[:16]\n\n\ndef _norm(line: str) -> str:\n    return re.sub(r\"\\d+(\\.\\d+)?\", \"#\", line)[:160]\n\n\ndef log_errors(key: str, day: str) -> Optional[Dict[str, Any]]:\n    \"\"\"The day's error lines from the VPS day log kept on this droplet, or None when there is none.\"\"\"\n    p = VPS_LOGS / _slot(key) / f\"{day}.log.gz\"\n    if not p.is_file():\n        return None\n    seen: Dict[str, Dict[str, Any]] = {}\n    prev: List[str] = []\n    total = read = 0\n    try:\n        with gzip.open(p, \"rt\", encoding=\"utf-8\", errors=\"replace\") as f:\n            for line in f:\n                read += len(line)\n                if read > MAX_RAW_READ:\n                    break\n                line = line.rstrip(\"\\n\")\n                total += 1\n                if ERROR_RE.search(line) and not NOISE_RE.search(line):\n                    k = _norm(line[11:] if line[:1] == \"[\" else line)\n                    t = line[1:9] if line[:1] == \"[\" else \"\"\n                    s = seen.get(k)\n                    if s:\n                        s[\"count\"] += 1\n                        s[\"last\"] = t\n                    elif len(seen) < MAX_DISTINCT:\n                        seen[k] = {\"line\": line[:MAX_LINE], \"count\": 1, \"first\": t, \"last\": t,\n                                   \"before\": [x[:MAX_LINE] for x in prev[-2:]]}\n                    else:\n                        seen.setdefault(\"__more__\", {\"line\": \"(more distinct errors not listed)\", \"count\": 0})\n                        seen[\"__more__\"][\"count\"] += 1\n                prev.append(line)\n                if len(prev) > 2:\n                    prev.pop(0)\n    except Exception as e:\n        return {\"file\": p.name, \"unreadable\": f\"{type(e).__name__}\"}\n    rows = sorted(seen.values(), key=lambda r: -r[\"count\"])\n    return {\"file\": p.name, \"lines\": total, \"error_lines\": sum(r[\"count\"] for r in rows), \"distinct\": rows}\n\n\ndef digest(day: str, now: Optional[float] = None) -> Dict[str, Any]:\n    now = time.time() if now is None else now\n    out = []\n    for d in store.devices():\n        if not d.get(\"last_seen\") or now - float(d[\"last_seen\"]) > 7 * 86400:\n            continue\n        alerts = []\n        for ev in reversed(store.events(day, d[\"key\"], store.ALERT_KINDS, limit=300)):\n            try:\n                data = json.loads(ev.get(\"data\") or \"{}\")\n            except Exception:\n                data = {}\n            alerts.append({\"time\": datetime.fromtimestamp(float(ev[\"ts\"]), IST).strftime(\"%H:%M:%S\"),\n                           \"kind\": ev[\"kind\"], \"strategy\": ev.get(\"codename\") or ev.get(\"strategy_id\") or \"\",\n                           \"title\": str(data.get(\"title\") or \"\")[:120],\n                           \"message\": str(data.get(\"message\") or ev.get(\"summary\") or \"\")[:600],\n                           \"diagnosis\": known_causes.diagnose(ev[\"kind\"], data)})\n        logs = log_errors(d[\"key\"], day)\n        out.append({\"key\": d[\"key\"], \"label\": d.get(\"label\") or d[\"key\"][:8], \"app_version\": d.get(\"app_version\"),\n                    \"last_seen\": datetime.fromtimestamp(float(d[\"last_seen\"]), IST).strftime(\"%Y-%m-%d %H:%M\"),\n                    \"support_on\": int(d.get(\"support_on\", 1) or 0), \"alerts\": alerts,\n                    \"day_log\": logs if logs is not None else\n                    {\"none\": \"no day log on the droplet (a desktop, or a VPS before the release that sends it): \"\n                             \"read it with scalp-support logs <machine> --day \" + day + \" --errors\"}})\n    return {\"day\": day, \"made_at\": datetime.fromtimestamp(now, IST).strftime(\"%Y-%m-%d %H:%M IST\"), \"machines\": out}\n\n\ndef _clean(s: Any, n: int) -> str:\n    return re.sub(r\"[\\x00-\\x08\\x0b-\\x1f]\", \"\", str(s or \"\")).strip()[:n]\n\n\ndef save_report(day: str, author: str, body: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:\n    \"\"\"Keep a report. body = {summary, machines: [{key, status: ok|attention, text}]}. Raises ValueError.\"\"\"\n    now = time.time() if now is None else now\n    if not re.match(r\"^\\d{4}-\\d{2}-\\d{2}$\", day or \"\"):\n        raise ValueError(\"day must be YYYY-MM-DD\")\n    summary = _clean(body.get(\"summary\"), 2000)\n    if not summary:\n        raise ValueError(\"summary is required\")\n    known = {d[\"key\"]: d.get(\"label\") or d[\"key\"][:8] for d in store.devices()}\n    machines = []\n    for m in (body.get(\"machines\") or [])[:200]:\n        if not isinstance(m, dict):\n            continue\n        key = _clean(m.get(\"key\"), 64).upper()\n        status = m.get(\"status\") if m.get(\"status\") in (\"ok\", \"attention\") else None\n        if key not in known or not status:\n            raise ValueError(f\"each machine needs a fleet key and status ok|attention (got {key or '?'})\")\n        machines.append({\"key\": key, \"label\": known[key], \"status\": status, \"text\": _clean(m.get(\"text\"), 1500)})\n    with store.conn() as c:\n        cur = c.execute(\"INSERT INTO health_reports (day, created, author, summary, machines) VALUES (?,?,?,?,?)\",\n                        (day, now, author[:64], summary, json.dumps(machines)))\n        rid = cur.lastrowid\n        c.execute(\"DELETE FROM health_reports WHERE created < ?\", (now - KEEP_REPORT_DAYS * 86400,))\n    return {\"id\": rid, \"day\": day, \"summary\": summary, \"machines\": machines}\n\n\ndef reports(limit: int = 30) -> List[Dict[str, Any]]:\n    rows = store._rows(\"SELECT * FROM health_reports ORDER BY created DESC LIMIT ?\", (int(limit),))\n    for r in rows:\n        try:\n            r[\"machines\"] = json.loads(r[\"machines\"])\n        except Exception:\n            r[\"machines\"] = []\n    return rows\n\n\ndef telegram_text(rep: Dict[str, Any]) -> str:\n    from html import escape\n    att = [m for m in rep[\"machines\"] if m[\"status\"] == \"attention\"]\n    head = (f\"🩺 <b>Nightly health · {escape(rep['day'])}</b>\\n\"\n            f\"{len(rep['machines']) - len(att)} ok, {len(att)} need attention\\n\\n{escape(rep['summary'])}\")\n    parts = [head] + [f\"\\n\\n⚠️ <b>{escape(m['label'])}</b>\\n{escape(m['text'])}\" for m in att]\n    text = \"\"\n    for p in parts:\n        if len(text) + len(p) > TG_MAX:\n            text += \"\\n\\n… more on the portal's Health page\"\n            break\n        text += p\n    return text\n",
 "monitor_server/test_log_agent.py": "# monitor_server/test_log_agent.py — ── LOG_AGENT_20261215 ── (TD-235) TC-LOGAG-0001…0010\n#\n# The log-watching agent's droplet half. Layer 1: fixed rules put a likely cause\n# and fix next to an alert in the Telegram message (known_causes.py). Layer 2:\n# a scheduled Claude task (Anbu's plan) reads a digest of every machine's alerts\n# and VPS day-log errors and writes a report back; it is kept for the portal's\n# Health page and sent to the Telegram targets (health.py). The real FastAPI app\n# under uvicorn, a throw-away monitor.db, fake licences, Telegram queue read.\n#   python3 monitor_server/test_log_agent.py\nimport gzip\nimport hashlib\nimport json\nimport os\nimport re\nimport socket\nimport sqlite3\nimport subprocess\nimport sys\nimport tempfile\nimport threading\nimport time\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nTMP = Path(tempfile.mkdtemp(prefix=\"logagent_\"))\n(TMP / \"secrets\").mkdir()\nos.environ.update(MONSRV_DB=str(TMP / \"monitor.db\"), MONSRV_LICENSE_DB=str(TMP / \"licenses.db\"),\n                  MONSRV_SECRETS_DIR=str(TMP / \"secrets\"), MONSRV_LICENSE_TELEGRAM=str(TMP / \"tg.json\"),\n                  MONSRV_INSECURE_COOKIE=\"1\", MONSRV_NO_WATCHER=\"1\", MONSRV_LATEST_URLS=\"\",\n                  MONSRV_NEW_MACHINES=\"auto\", MONSRV_VPS_LOGS=str(TMP / \"vps_logs\"))\nsys.path.insert(0, str(HERE))\nFAILS, OK = [], [0]\n\n\ndef check(n, c, d=\"\"):\n    if c:\n        OK[0] += 1\n        print(f\"  PASS  {n}\")\n    else:\n        FAILS.append(n)\n        print(f\"  FAIL  {n}  [{str(d)[:400]}]\")\n\n\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)\")\n    c.executemany(\"INSERT INTO licenses VALUES (?,?,?,?,?)\", [\n        (\"KEY-RAVI\", \"Ravi VPS\", \"STANDARD\", \"HW-RAVI\", 0), (\"KEY-ANBU\", \"Anbu main\", \"ADMIN\", \"HW-ANBU\", 0)])\n(TMP / \"tg.json\").write_text('{\"bot_token\": \"123:abc\", \"chat_id\": \"-100777\"}')\n\nimport httpx         # noqa: E402\nimport uvicorn       # noqa: E402\nimport auth          # noqa: E402\nimport known_causes  # noqa: E402\nimport health        # noqa: E402\nimport relay         # noqa: E402\nimport server        # noqa: E402\nimport store         # noqa: E402\nimport support       # noqa: E402\n\nrelay._ensure_worker = lambda: None\n\n\ndef drain():\n    out = []\n    while not relay._q.empty():\n        out.append(relay._q.get_nowait())\n    return out\n\n\ns = socket.socket(); s.bind((\"127.0.0.1\", 0)); PORT = s.getsockname()[1]; s.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=PORT, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\nBASE = f\"http://127.0.0.1:{PORT}\"\napi = httpx.Client(base_url=BASE, timeout=10)\nNOW = time.time()\nDAY = store.ist_day(NOW)\n\n\ndef ingest(key, mid, events):\n    return api.post(\"/api/v1/ingest\", json={\"key\": key, \"machine_id\": mid, \"app_version\": \"12.0.72\", \"epoch\": \"E1\",\n                                            \"events\": events})\n\n\n# ── 0001 the rules, on the alert texts the fleet really sent (90 days to 15 Dec 2026) ──\nREAL = [\n    (\"CRITICAL\", {\"message\": 'IC_V2 LIVE entry failed — L1 BUY NIFTY26D16CE was NOT PLACED by Zerodha: \"IP (2a01:4f8:1:cf00::1) is not allowed to place orders'}, \"kite_ip_not_allowed\"),\n    (\"CRITICAL\", {\"title\": \"RELAY_DOWN\", \"message\": \"All order relays are DOWN — live orders cannot reach the broker. Auto-recovery is attempting...\"}, \"relay_down\"),\n    (\"SYSTEM_ALERT\", {\"title\": \"KITE LOGIN\", \"message\": \"Good morning — Kite is not logged in yet (08:45). Log in before 09:15\"}, \"kite_not_logged_in\"),\n    (\"SYSTEM_ALERT\", {\"message\": \"VET_V1: no NIFTY tick for 45s — forcing a WebSocket reconnect (auto-heal)\"}, \"feed_stall\"),\n    (\"CRITICAL\", {\"message\": \"TMA_V2: SL GTT on NIFTY26D16PE triggered; its buy-back order 2512 has not filled yet (price past its limit).\"}, \"gtt_unfilled\"),\n    (\"CRITICAL\", {\"message\": \"IC_V2: refusing to restore a 3-day-old carry snapshot. Check Kite positions NOW.\"}, \"stale_carry\"),\n    (\"CRITICAL\", {\"message\": \"VET_V1: data connection is not up (120s) — no candles, no decisions.\"}, \"feed_down\"),\n    (\"SYSTEM_ALERT\", {\"message\": \"TMA2: rebuild failed (Kite returned 0 candles, none covering 10:01→10:05) — signals suppressed\"}, \"rebuild_failed\"),\n    (\"ORDER_REJECTED\", {\"message\": \"Insufficient funds. Required margin is 145000.00 but available margin is 12000.00\"}, \"margin_short\"),\n    (\"CRITICAL\", {\"message\": \"Incorrect `api_key` or `access_token`.\"}, \"kite_session\"),\n    (\"ORDER_REJECTED\", {\"message\": \"Price is outside the circuit limit\"}, \"order_rejected_other\"),\n    (\"CRITICAL\", {\"message\": \"OSError: [Errno 28] No space left on device\"}, \"disk_full\"),\n]\nQUIET = [(\"SYSTEM_ALERT\", {\"message\": \"Kite logged in at 08:51 — session ready for the open.\"}),\n         (\"SYSTEM_ALERT\", {\"message\": \"VET_V1: spot feed back 3s after an automatic WebSocket reconnect\"}),\n         (\"CRITICAL\", {\"title\": \"KILL_SWITCH\", \"message\": \"VET_V1: KILL pressed — closing all live exposure\"}),\n         (\"SYSTEM_ALERT\", {\"title\": \"Settings changed by support\", \"message\": \"IC_V2 trade_execution_mode: 'PAPER' → 'LIVE'\"}),\n         (\"TRADE_ENTRY\", {\"message\": \"access_token\"})]\ngot = [(known_causes.diagnose(k, d) or {}).get(\"id\") for k, d, _ in REAL]\nquiet = [known_causes.diagnose(k, d) for k, d in QUIET]\ncheck(\"TC-LOGAG-0001 the known-cause rules name the right cause for each kind of alert the fleet has really sent \"\n      \"(Kite IP whitelist, relays down, Kite not logged in, feed stall / down, GTT buy-back unfilled, old carry, \"\n      \"rebuild failed, margin, Kite session, other rejection, disk full); notes that need nothing (logged in, feed \"\n      \"back, KILL, a support change) and non-alerts get no diagnosis\",\n      got == [w for _, _, w in REAL] and quiet == [None] * len(QUIET), list(zip(got, [w for _, _, w in REAL])))\n\n# ── 0002 layer 1 in the Telegram message ─────────────────────────────\ndrain()\nr = ingest(\"KEY-RAVI\", \"HW-RAVI\", [\n    {\"seq\": 1, \"ts\": NOW - 300, \"kind\": \"CRITICAL\", \"data\": REAL[0][1]},\n    {\"seq\": 2, \"ts\": NOW - 200, \"kind\": \"SYSTEM_ALERT\", \"data\": QUIET[0][1]}])\nmsgs = [m for _, _, m in drain()]\nip_msg = next((m for m in msgs if \"not allowed\" in m), \"\")\nli_msg = next((m for m in msgs if \"Kite logged in\" in m), \"\")\ncheck(\"TC-LOGAG-0002 an alert a rule knows reaches Telegram within the same minute with 'Likely cause' and 'Fix' lines \"\n      \"under it; an alert no rule knows is sent as before, with nothing added\",\n      r.status_code == 200 and \"💡\" in ip_msg and \"Likely cause\" in ip_msg and \"IP whitelist\" in ip_msg\n      and \"🔧\" in ip_msg and \"developers.kite.trade\" in ip_msg and li_msg and \"Likely cause\" not in li_msg, msgs)\n\n# ── a VPS day log on the droplet ─────────────────────────────────────\nslot = hashlib.sha256(b\"KEY-RAVI\").hexdigest()[:16]\n(TMP / \"vps_logs\" / slot).mkdir(parents=True)\nlog = \"\".join([\n    \"[09:15:00] [APS][OK] job\\n\", \"[09:15:01] [VET] placing entry\\n\",\n    \"[09:15:02] [VET][ERROR] order placement failed: Insufficient funds\\n\",\n    \"[09:20:00] [BB_SIGNAL] close=1 action=None reject=CE:CE_NOT_ABOVE\\n\",\n    \"[09:21:00] [HA][REJECT] CANDLE_GAP_RESET current=5 last=3\\n\",\n    *[f\"[10:0{i}:00] [TVX][ERROR] relay poll failed: timeout {i}\\n\" for i in range(5)],\n    \"[11:00:00] [APS][OK] job\\n\"])\n(TMP / \"vps_logs\" / slot / f\"{DAY}.log.gz\").write_bytes(gzip.compress(log.encode()))\n\n# ── tokens ───────────────────────────────────────────────────────────\nauth.add_user(\"anbu\", \"admin-pass-12345\", \"admin\")\nvsec = auth.add_user(\"friend\", \"viewer-pass-123\", \"viewer\")\nTOK = support.new_token(\"anbu\", \"nightly health\")\nH = {\"Authorization\": f\"Bearer {TOK}\"}\nVTOK = support.new_token(\"friend\", \"x\")      # a viewer's token is not an admin token\n\n# ── 0003 the digest ──────────────────────────────────────────────────\ningest(\"KEY-ANBU\", \"HW-ANBU\", [{\"seq\": 1, \"ts\": NOW - 100, \"kind\": \"CRITICAL\", \"data\": REAL[1][1]}])\ndg = api.get(f\"/api/v1/support/digest?day={DAY}\", headers=H).json()\nby = {m[\"key\"]: m for m in dg.get(\"machines\", [])}\nrv, an = by.get(\"KEY-RAVI\", {}), by.get(\"KEY-ANBU\", {})\ndl = rv.get(\"day_log\", {})\nlines = {x[\"line\"][11:40]: x for x in dl.get(\"distinct\", [])}\ntvx = next((x for x in dl.get(\"distinct\", []) if \"TVX\" in x[\"line\"]), {})\ncheck(\"TC-LOGAG-0003 the digest has every machine seen in the last week: version, last seen, the day's alerts in \"\n      \"order with their diagnosis, and from the VPS day log each distinct error line once with how often, first and \"\n      \"last time and the two lines before it; signal filter lines ('reject=', HA REJECT) are left out\",\n      dg.get(\"ok\") and dg.get(\"day\") == DAY and rv.get(\"app_version\") == \"12.0.72\"\n      and [a[\"diagnosis\"][\"id\"] if a[\"diagnosis\"] else None for a in rv.get(\"alerts\", [])] == [\"kite_ip_not_allowed\", None]\n      and dl.get(\"lines\") == 11 and dl.get(\"error_lines\") == 6 and len(dl.get(\"distinct\", [])) == 2\n      and tvx.get(\"count\") == 5 and tvx.get(\"first\") == \"10:00:00\" and tvx.get(\"last\") == \"10:04:00\"\n      and any(\"Insufficient funds\" in x[\"line\"] and x[\"before\"][-1].endswith(\"placing entry\") for x in dl[\"distinct\"])\n      and not any(\"reject=\" in x[\"line\"] or \"HA][REJECT\" in x[\"line\"] for x in dl[\"distinct\"]),\n      json.dumps(rv)[:600])\ncheck(\"TC-LOGAG-0004 a machine with no day log on the droplet (a desktop) is in the digest with its alerts and a \"\n      \"pointer to read its log through the support door\",\n      an.get(\"alerts\") and an[\"alerts\"][0][\"diagnosis\"][\"id\"] == \"relay_down\"\n      and \"scalp-support logs\" in an.get(\"day_log\", {}).get(\"none\", \"\"), an)\n\n# ── 0005 who may read and write ──────────────────────────────────────\ncodes = [api.get(\"/api/v1/support/digest\").status_code,\n         api.get(\"/api/v1/support/digest\", headers={\"Authorization\": f\"Bearer {VTOK}\"}).status_code,\n         api.post(\"/api/v1/support/report\", json={\"day\": DAY, \"summary\": \"x\", \"machines\": []}).status_code]\ncheck(\"TC-LOGAG-0005 the digest and the report need a portal admin's personal token (none, or a viewer's: 401)\",\n      codes == [401, 401, 401], codes)\n\n# ── 0006 the report ──────────────────────────────────────────────────\ndrain()\nREPORT = {\"day\": DAY, \"summary\": \"1 machine needs attention: Ravi's VPS could not place an order (margin).\",\n          \"machines\": [{\"key\": \"KEY-RAVI\", \"status\": \"attention\",\n                        \"text\": \"09:15 Velvet entry refused: insufficient funds. Fix: add funds or lower lots to 1.\"},\n                       {\"key\": \"KEY-ANBU\", \"status\": \"ok\", \"text\": \"Relays dropped once at 09:30 and recovered.\"}]}\nrr = api.post(\"/api/v1/support/report\", json=REPORT, headers=H).json()\ntg = drain()\nwith store.conn() as c:\n    aud = [r[0] for r in c.execute(\"SELECT action FROM audit WHERE username='anbu' ORDER BY id\")]\ncheck(\"TC-LOGAG-0006 a report is kept and sent once to each Telegram target (the admins' group): a header with how \"\n      \"many are ok / need attention, the summary, and each machine that needs attention; audited under the token's owner\",\n      rr.get(\"ok\") and rr.get(\"telegram\") == 1 and len(tg) == 1 and tg[0][1] == \"-100777\"\n      and \"Nightly health\" in tg[0][2] and \"1 ok, 1 need attention\" in tg[0][2] and \"Ravi VPS\" in tg[0][2]\n      and \"insufficient funds\" in tg[0][2] and \"Relays dropped\" not in tg[0][2]\n      and \"health_digest\" in aud and \"health_report\" in aud, (rr, tg, aud))\n\nbad = [api.post(\"/api/v1/support/report\", json=b, headers=H).status_code for b in (\n    {**REPORT, \"day\": \"today\"}, {**REPORT, \"summary\": \" \"},\n    {**REPORT, \"machines\": [{\"key\": \"KEY-NOPE\", \"status\": \"ok\", \"text\": \"x\"}]},\n    {**REPORT, \"machines\": [{\"key\": \"KEY-RAVI\", \"status\": \"fine\", \"text\": \"x\"}]})]\napi.post(\"/api/v1/support/report\", content=b\"not json\", headers={**H, \"Content-Type\": \"application/json\"})\nquiet_r = api.post(\"/api/v1/support/report\", json={**REPORT, \"send\": False}, headers=H).json()\ncheck(\"TC-LOGAG-0007 a report with a bad day, no summary, a machine not in the fleet or a status other than \"\n      \"ok / attention is refused (400) and not kept; send: false keeps it without Telegram\",\n      bad == [400] * 4 and quiet_r.get(\"telegram\") == 0 and not drain()\n      and len(health.reports()) == 2, (bad, quiet_r))\n\nbig = {**REPORT, \"machines\": [{\"key\": \"KEY-RAVI\", \"status\": \"attention\", \"text\": \"x\" * 1500}] * 5}\napi.post(\"/api/v1/support/report\", json=big, headers=H)\nlong_tg = drain()\ncheck(\"TC-LOGAG-0008 a long report is cut to fit one Telegram message and points to the portal's Health page\",\n      long_tg and len(long_tg[0][2]) <= 4096 and \"Health page\" in long_tg[0][2], [len(m[2]) for m in long_tg])\n\n# ── 0009 the Health page ─────────────────────────────────────────────\nweb = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)\nanon = web.get(\"/health\")\nsess = auth.login(\"friend\", \"viewer-pass-123\", auth.totp_at(vsec, int(time.time() // 30)), \"127.0.0.1\")\nweb.cookies.set(auth.COOKIE, sess[\"token\"])\nhp = web.get(\"/health\")\ncheck(\"TC-LOGAG-0009 the portal's Health page (signed-in users; a 'Health' tab) lists the reports newest first, \"\n      \"machines needing attention first, text escaped; signed out → login\",\n      anon.status_code == 303 and hp.status_code == 200 and 'href=\"/health\"' in hp.text\n      and \"Ravi VPS\" in hp.text and \"need attention\" in hp.text\n      and hp.text.index(\"Ravi VPS\") < hp.text.index(\"Anbu main\"), hp.status_code)\n\n# ── 0010 the command, deploy and nothing acts ────────────────────────\nrepo = HERE.parent\ncli = (repo / \"scalp-support\").read_text()\ndep = (HERE / \"deploy-monitor.command\").read_text()\nenv = {**os.environ, \"SCALP_SUPPORT_TOKEN\": TOK, \"SCALP_SUPPORT_URL\": BASE, \"HOME\": str(TMP)}\np_dg = subprocess.run([sys.executable, str(repo / \"scalp-support\"), \"digest\", \"--day\", DAY], env=env,\n                      capture_output=True, text=True, timeout=60)\nrep_file = TMP / \"rep.json\"\nrep_file.write_text(json.dumps({**REPORT, \"summary\": \"from the command\"}))\np_rp = subprocess.run([sys.executable, str(repo / \"scalp-support\"), \"report\", str(rep_file), \"--no-telegram\"],\n                      env=env, capture_output=True, text=True, timeout=60)\nsrc = (HERE / \"health.py\").read_text() + (HERE / \"known_causes.py\").read_text()\ncheck(\"TC-LOGAG-0010 scalp-support digest / report work with the token; deploy-monitor copies the new modules (it \"\n      \"takes every *.py); the agent's code never asks a machine to change anything (no support requests made)\",\n      p_dg.returncode == 0 and '\"KEY-RAVI\"' in p_dg.stdout and p_rp.returncode == 0 and \"saved\" in p_rp.stdout\n      and \"scalp-support digest\" in cli and \"ls *.py\" in dep and \"support.create\" not in src\n      and health.reports(1)[0][\"summary\"] == \"from the command\", (p_dg.stderr[-300:], p_rp.stdout, p_rp.stderr[-300:]))\n\nuv.should_exit = True\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")\nsys.exit(1 if FAILS else 0)\n"
}

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend")) or not os.path.isdir(os.path.join(repo, "monitor_server")):
    die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")


def rp(rel):
    return os.path.join(repo, rel)


def read(rel):
    with open(rp(rel), encoding="utf-8") as f:
        return f.read()


def write(rel, s):
    os.makedirs(os.path.dirname(rp(rel)), exist_ok=True)
    with open(rp(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def bak(rel):
    return rp(rel) + f".bak-{FENCE}"


def mirror(rel, s):
    """The desktop build copy (git-ignored), when that tree exists."""
    for src, dst in BUILD_COPIES.items():
        if rel.startswith(src) and os.path.isdir(rp(dst)):
            write(dst + rel[len(src):], s)


TARGETS = sorted(set(EDITS) | set(SPANS))

if "--rollback" in args:
    n = 0
    for rel in TARGETS:
        if os.path.exists(bak(rel)):
            shutil.move(bak(rel), rp(rel))
            mirror(rel, read(rel))
            n += 1
    for rel in NEW_FILES:
        if os.path.exists(rp(rel)):
            os.remove(rp(rel))
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

if PARENT and PARENT not in read(PARENT_FILE):
    die(f"parent fence {PARENT} not found in {PARENT_FILE}")
if all(FENCE in read(rel) for rel in TARGETS) and all(os.path.exists(rp(rel)) for rel in NEW_FILES):
    say("already applied — nothing to do")
    sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + TARGETS + list(NEW_FILES), cwd=repo, capture_output=True, text=True).stdout
dirty = [ln for ln in st.splitlines() if ln[:2].strip() and ln[:2] != "??"]
if dirty and "--force" not in args:
    die("uncommitted changes in a target file (an M is a stop sign):\n" + "\n".join(dirty) + "\n  commit or stash them, or --force")
for rel, spans in SPANS.items():
    s = read(rel)
    if FENCE in s:
        continue
    for start, end, _new in spans:
        if s.count(start) != 1 or s.count(end) != 1 or s.index(start) > s.index(end):
            die(f"{rel}: the block to replace is not where expected ({s.count(start)} start / {s.count(end)} end markers)")
for rel, eds in EDITS.items():
    s = read(rel)
    for old, new, count in eds:
        if new in s:
            continue
        if s.count(old) != count:
            die(f"{rel}: expected {count} occurrence(s) of an anchor, found {s.count(old)}:\n{old[:200]}")
say("preflight ok")

for rel in TARGETS:
    s = read(rel)
    if not os.path.exists(bak(rel)):
        shutil.copy2(rp(rel), bak(rel))
    if rel in SPANS and FENCE not in s:
        for start, end, new in SPANS[rel]:
            a, b = s.index(start), s.index(end)
            s = s[:a] + new + s[b:]
    for old, new, count in EDITS.get(rel, []):
        if new not in s:
            s = s.replace(old, new)
    write(rel, s)
    mirror(rel, s)
    say(f"  ✓ {rel}")
for rel, content in NEW_FILES.items():
    write(rel, content)
    mirror(rel, content)
    if rel.startswith("scripts/"):
        os.chmod(rp(rel), 0o755)
    say(f"  ✓ {rel} (new)")

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="apply_" + FENCE.lower() + "_home_")
    env = dict(os.environ, HOME=home, USERPROFILE=home, SCALP_TEST_MODE="1", TMPDIR=home)
    failed = []
    for cwd, cmd in TESTS:
        say(f"  test {' '.join(cmd)}  (in {cwd})")
        env["PYTHONPATH"] = rp(cwd)
        r = subprocess.run([sys.executable if c == "python3" else c for c in cmd], cwd=rp(cwd), env=env,
                           capture_output=True, text=True, timeout=1200)
        if r.returncode != 0:
            failed.append(" ".join(cmd))
            say(r.stdout[-4000:] + r.stderr[-2000:])
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        die("tests failed: " + ", ".join(failed) + "  (files are patched; --rollback undoes)")
    say("tests passed")

say(f"\n✓ {FENCE} applied.")
