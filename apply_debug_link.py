#!/usr/bin/env python3
"""DEBUG_LINK_20261215 — TD-238: a "Debug with Claude" button under every relayed alert.

Telegram alerts from Fleet Monitor get a button (and the portal's Alerts page a link, for admins) that opens a new
Claude Code session in the Claude app on the phone, on the GitHub repository, with a short prompt filled in (not sent):
the alert, the machine by its label, and the steps to debug it through the support door. The session runs in
Anthropic's cloud and uses a READ-ONLY support token (new: a token is "read and change" or "read only"; read only
can never change a setting, restart or post a report). New: `scalp-support alert <id>` and
GET /api/v1/support/alert/{id}. The Alerts page also shows the likely cause and fix. If Telegram refuses the button
the alert is sent without it. Setup steps: docs/DEBUG_WITH_CLAUDE.md. Tests monitor_server/test_debug_link.py.
Usage: python3 apply_debug_link.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'DEBUG_LINK_20261215'
PARENT = 'SUPPORT_TOKEN_STAYS_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_debug_link.py"
  ]
 ],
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
   "monitor_server/test_support_token_page.py"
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
   "from typing import Any, Dict, List\n",
   "from typing import Any, Dict, List, Optional, Tuple\n",
   1
  ],
  [
   "import known_causes   # ── LOG_AGENT_20261215 ──\n",
   "import known_causes   # ── LOG_AGENT_20261215 ──\nimport debug_link     # ── DEBUG_LINK_20261215 ── (TD-238)\n",
   1
  ],
  [
   "def plan(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> List[str]:\n    \"\"\"The messages to send for this batch (pure; tests call it).\"\"\"\n",
   "def plan(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> List[str]:\n    \"\"\"The messages to send for this batch (pure; tests call it).\"\"\"\n    return [t for t, _ in plan_items(dev, new_events, now)]\n\n\ndef _debug(dev: Dict[str, Any], ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:\n    try:\n        return debug_link.markup(str(dev.get(\"label\") or \"install\"), ev)\n    except Exception as e:\n        print(f\"[RELAY] debug link skipped: {type(e).__name__}\")\n        return None\n\n\n# ── DEBUG_LINK_20261215 ── (TD-238) each fresh alert carries its \"Debug with Claude\" button (Telegram reply_markup)\ndef plan_items(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> List[Tuple[str, Optional[dict]]]:\n    \"\"\"plan() with each message's reply_markup (None for the reconnect and \"more alerts\" notes).\"\"\"\n",
   1
  ],
  [
   "    out: List[str] = []\n    if stale:\n",
   "    out: List[Tuple[str, Optional[dict]]] = []\n    if stale:\n",
   1
  ],
  [
   "        out.append(f\"🕘 <b>{escape(str(dev.get('label') or 'install'))}</b> reconnected with \"\n                   f\"{len(stale)} older alert(s) ({crit} critical) — see the Fleet Monitor portal\")",
   "        out.append((f\"🕘 <b>{escape(str(dev.get('label') or 'install'))}</b> reconnected with \"\n                    f\"{len(stale)} older alert(s) ({crit} critical) — see the Fleet Monitor portal\", None))",
   1
  ],
  [
   "            out.append(_text(dev, e))\n",
   "            out.append((_text(dev, e), _debug(dev, e)))\n",
   1
  ],
  [
   "        out.append(f\"➕ {_folded.pop(key)} more alert(s) from <b>{escape(str(dev.get('label') or 'install'))}</b>\"\n                   \" — see the Fleet Monitor portal\")",
   "        out.append((f\"➕ {_folded.pop(key)} more alert(s) from <b>{escape(str(dev.get('label') or 'install'))}</b>\"\n                    \" — see the Fleet Monitor portal\", None))",
   1
  ],
  [
   "        msgs = plan(dev, new_events, time.time())\n",
   "        msgs = plan_items(dev, new_events, time.time())\n",
   1
  ],
  [
   "            for m in msgs:\n                try:\n                    _q.put_nowait((cfg[\"bot_token\"], str(t[\"chat_id\"]), m))",
   "            for m, mk in msgs:\n                try:\n                    _q.put_nowait((cfg[\"bot_token\"], str(t[\"chat_id\"]), m) + ((mk,) if mk else ()))",
   1
  ],
  [
   "    else:\n        token, chat_id, text = item\n    if not _send(token, chat_id, text):",
   "    elif len(item) == 4:   # ── DEBUG_LINK_20261215 ── a message with its Debug button: the alert must arrive even if the button is refused\n        token, chat_id, text, mk = item\n        if _send(token, chat_id, text, mk):\n            return\n        time.sleep(2)\n        if _send(token, chat_id, text, mk):\n            return\n        print(\"[RELAY] message with its Debug button refused twice — sending it without the button\")\n        _send(token, chat_id, text)\n        return\n    else:\n        token, chat_id, text = item\n    if not _send(token, chat_id, text):",
   1
  ],
  [
   "def _send(token: str, chat_id: str, text: str) -> bool:\n    try:\n        data = urllib.parse.urlencode({\"chat_id\": chat_id, \"text\": text, \"parse_mode\": \"HTML\",\n                                       \"disable_web_page_preview\": \"true\"}).encode()",
   "def _send(token: str, chat_id: str, text: str, markup: Optional[dict] = None) -> bool:\n    try:\n        form = {\"chat_id\": chat_id, \"text\": text, \"parse_mode\": \"HTML\", \"disable_web_page_preview\": \"true\"}\n        if markup:   # ── DEBUG_LINK_20261215 ──\n            form[\"reply_markup\"] = json.dumps(markup, separators=(\",\", \":\"))\n        data = urllib.parse.urlencode(form).encode()",
   1
  ],
  [
   "    except Exception as e:\n        print(f\"[RELAY] send failed: {type(e).__name__}\")",
   "    except Exception as e:\n        why = \"\"\n        try:   # ── DEBUG_LINK_20261215 ── say what Telegram refused (its description; never the URL, which holds the bot token)\n            why = \" \" + str(json.loads(e.read().decode()).get(\"description\") or \"\")[:200] if hasattr(e, \"read\") else \"\"\n        except Exception:\n            pass\n        print(f\"[RELAY] send failed: {type(e).__name__}{why}\")",
   1
  ]
 ],
 "monitor_server/support.py": [
  [
   "def init() -> None:\n    with store.conn() as c:\n        c.executescript(SCHEMA)\n",
   "def init() -> None:\n    with store.conn() as c:\n        c.executescript(SCHEMA)\n        # ── DEBUG_LINK_20261215 ── (TD-238) a token is \"full\" (read and change) or \"read\" (read only: a cloud Claude session)\n        if \"scope\" not in {r[1] for r in c.execute(\"PRAGMA table_info(support_tokens)\")}:\n            c.execute(\"ALTER TABLE support_tokens ADD COLUMN scope TEXT NOT NULL DEFAULT 'full'\")\n",
   1
  ],
  [
   "def new_token(username: str, label: str = \"\", now: Optional[float] = None) -> str:\n    now = time.time() if now is None else now\n    tok = TOKEN_PREFIX + secrets.token_urlsafe(32)\n    with store.conn() as c:\n        c.execute(\"INSERT INTO support_tokens (token_hash, username, label, created) VALUES (?,?,?,?)\",\n                  (_th(tok), username, str(label or \"\")[:60], now))",
   "def new_token(username: str, label: str = \"\", now: Optional[float] = None, scope: str = \"full\") -> str:\n    now = time.time() if now is None else now\n    tok = TOKEN_PREFIX + secrets.token_urlsafe(32)\n    with store.conn() as c:\n        c.execute(\"INSERT INTO support_tokens (token_hash, username, label, created, scope) VALUES (?,?,?,?,?)\",\n                  (_th(tok), username, str(label or \"\")[:60], now, \"read\" if scope == \"read\" else \"full\"))",
   1
  ],
  [
   "    return {\"username\": r[\"username\"], \"label\": r[\"label\"], \"token_hash\": r[\"token_hash\"]}",
   "    return {\"username\": r[\"username\"], \"label\": r[\"label\"], \"token_hash\": r[\"token_hash\"],\n            \"scope\": \"read\" if r[\"scope\"] == \"read\" else \"full\"}   # ── DEBUG_LINK_20261215 ──",
   1
  ],
  [
   "        rows = c.execute(\"SELECT token_hash, label, created, last_used FROM support_tokens WHERE username=?\"",
   "        rows = c.execute(\"SELECT token_hash, label, created, last_used, scope FROM support_tokens WHERE username=?\"",
   1
  ],
  [
   "    return [{\"id\": r[\"token_hash\"][:12], \"label\": r[\"label\"], \"created\": r[\"created\"], \"last_used\": r[\"last_used\"]}",
   "    return [{\"id\": r[\"token_hash\"][:12], \"label\": r[\"label\"], \"created\": r[\"created\"], \"last_used\": r[\"last_used\"],\n             \"scope\": \"read\" if r[\"scope\"] == \"read\" else \"full\"}",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "import health",
   "import debug_link   # ── DEBUG_LINK_20261215 ──\nimport health",
   1
  ],
  [
   "    if f.get(\"action\") == \"new\":\n        tok = support.new_token(u[\"username\"], f.get(\"label\", \"\")[:60])\n        store.audit(u[\"username\"], \"support_token_new\", f\"{f.get('label', '')[:60]}\", client_ip(request))\n",
   "    if f.get(\"action\") == \"new\":\n        scope = \"read\" if f.get(\"scope\") == \"read\" else \"full\"   # ── DEBUG_LINK_20261215 ──\n        tok = support.new_token(u[\"username\"], f.get(\"label\", \"\")[:60], scope=scope)\n        store.audit(u[\"username\"], \"support_token_new\", f\"{f.get('label', '')[:60]} ({'read only' if scope == 'read' else 'full'})\", client_ip(request))\n",
   1
  ],
  [
   "    return {\"username\": u[\"username\"], \"label\": t[\"label\"]}\n",
   "    return {\"username\": u[\"username\"], \"label\": t[\"label\"], \"scope\": t.get(\"scope\", \"full\")}   # ── DEBUG_LINK_20261215 ──\n\n\nREAD_ONLY = \"this support token is read-only: it reads logs, settings, health and alerts, but cannot change settings, restart or post reports\"\n",
   1
  ],
  [
   "    try:\n        row = support.create(d[\"key\"], str(body.get(\"kind\") or \"\"), body.get(\"args\"), who[\"username\"], via=\"cli\")",
   "    if who[\"scope\"] == \"read\" and str(body.get(\"kind\") or \"\") in (\"set\", \"restart\"):   # ── DEBUG_LINK_20261215 ──\n        return JSONResponse({\"ok\": False, \"error\": READ_ONLY}, status_code=403)\n    try:\n        row = support.create(d[\"key\"], str(body.get(\"kind\") or \"\"), body.get(\"args\"), who[\"username\"], via=\"cli\")",
   1
  ],
  [
   "@app.post(\"/api/v1/support/report\")\nasync def support_report(request: Request):\n    who = _token_admin(request)\n    if not who:\n        return _token_refused()\n",
   "# ── DEBUG_LINK_20261215 ── (TD-238) `scalp-support alert <id>`: what a \"Debug with Claude\" session starts from\n@app.get(\"/api/v1/support/alert/{event_id}\")\ndef support_alert_api(request: Request, event_id: int):\n    if not _token_admin(request):\n        return _token_refused()\n    out = debug_link.alert_detail(event_id)\n    if out is None:\n        return JSONResponse({\"ok\": False, \"error\": \"no such alert\"}, status_code=404)\n    return out\n\n\n@app.post(\"/api/v1/support/report\")\nasync def support_report(request: Request):\n    who = _token_admin(request)\n    if not who:\n        return _token_refused()\n    if who[\"scope\"] == \"read\":   # ── DEBUG_LINK_20261215 ──\n        return JSONResponse({\"ok\": False, \"error\": READ_ONLY}, status_code=403)\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "import support_schema   # ── SUPPORT_MIRROR_20261215 ──\n",
   "import support_schema   # ── SUPPORT_MIRROR_20261215 ──\nimport debug_link       # ── DEBUG_LINK_20261215 ──\nimport known_causes     # ── DEBUG_LINK_20261215 ──\n",
   1
  ],
  [
   "        trs = \"\".join(f'<tr><td>{e(t.get(\"label\") or \"(no label)\")}</td><td class=\"muted\">{dt(t[\"created\"])}</td>'",
   "        trs = \"\".join(f'<tr><td>{e(t.get(\"label\") or \"(no label)\")}</td><td>{\"read only\" if t.get(\"scope\") == \"read\" else \"read and change\"}</td>'   # ── DEBUG_LINK_20261215 ──\n                      f'<td class=\"muted\">{dt(t[\"created\"])}</td>'",
   1
  ],
  [
   "<table><tr><th>Label</th><th>Made</th><th>Last used</th><th></th></tr>{trs}</table>",
   "<table><tr><th>Label</th><th>Can</th><th>Made</th><th>Last used</th><th></th></tr>{trs}</table>",
   1
  ],
  [
   "                 '<label>Label<input name=\"label\" placeholder=\"Anbu MacBook\" maxlength=\"60\"></label><button class=\"btn\">New token</button></form>'\n                 '<p class=\"muted small\">A token acts as you on every machine; it is shown once. Revoke it when a laptop is lost.</p></div></div>')",
   "                 '<label>Label<input name=\"label\" placeholder=\"Anbu MacBook\" maxlength=\"60\"></label>'\n                 '<label>Can<select name=\"scope\"><option value=\"full\">read and change</option>'   # ── DEBUG_LINK_20261215 ──\n                 '<option value=\"read\">read only (cloud Claude sessions)</option></select></label><button class=\"btn\">New token</button></form>'\n                 '<p class=\"muted small\">A token acts as you on every machine; it is shown once. Revoke it when a laptop is lost. '\n                 'A read-only token reads logs, settings, health and alerts but can never change a setting or restart: '\n                 'give that one to the cloud environment the \"Debug with Claude\" link opens.</p></div></div>')",
   1
  ],
  [
   "                   f'<td>{e(r.get(\"codename\") or \"\")}</td><td>{e(r.get(\"summary\"))}</td><td>{ack}</td></tr>')",
   "                   f'<td>{e(r.get(\"codename\") or \"\")}</td><td>{e(r.get(\"summary\"))}{_alert_extra(user, labels, r)}</td><td>{ack}</td></tr>')",
   1
  ],
  [
   "def alerts_page(user, devs, rows, device, unacked_only, days, strategy: str = \"\", names=(),",
   "# ── DEBUG_LINK_20261215 ── (TD-238) under an alert: the likely cause and fix (as on Telegram) and, for admins, \"Debug with Claude\"\ndef _alert_extra(user, labels, r) -> str:\n    try:\n        d = json.loads(r[\"data\"]) if isinstance(r.get(\"data\"), str) else (r.get(\"data\") or {})\n        dg = known_causes.diagnose(r[\"kind\"], d if isinstance(d, dict) else {})\n        out = \"\"\n        if dg:\n            out += (f'<div class=\"muted small\">💡 Likely cause: {e(dg[\"cause\"])}</div>'\n                    f'<div class=\"muted small\">🔧 Fix: {e(dg[\"fix\"])}</div>')\n        u = debug_link.url(labels.get(r[\"device_key\"], \"a machine\"), r) if user.get(\"role\") == \"admin\" else None\n        if u:\n            out += f'<div><a class=\"btn\" href=\"{e(u)}\" target=\"_blank\" rel=\"noopener\">🛠 Debug with Claude</a></div>'\n        return out\n    except Exception:\n        return \"\"\n\n\ndef alerts_page(user, devs, rows, device, unacked_only, days, strategy: str = \"\", names=(),",
   1
  ]
 ],
 "scalp-support": [
  [
   "  ── LOG_AGENT_20261215 ── (TD-235) the nightly health check",
   "  scalp-support alert 1234                       one alert: machine, likely cause, log window, nearby\n                                                 events (what a \"Debug with Claude\" session starts from)\n  ── LOG_AGENT_20261215 ── (TD-235) the nightly health check",
   1
  ],
  [
   "    if cmd == \"result\":\n        if len(args) < 2:",
   "    if cmd == \"alert\":   # ── DEBUG_LINK_20261215 ── (TD-238)\n        if not args or not args[0].isdigit():\n            die(\"usage: scalp-support alert <alert id>   (the number in the Debug with Claude prompt)\")\n        print(json.dumps(call(\"GET\", f\"/api/v1/support/alert/{int(args[0])}\", base=base), indent=1, ensure_ascii=False))\n        return\n    if cmd == \"result\":\n        if len(args) < 2:",
   1
  ]
 ],
 "monitor_server/test_log_agent.py": [
  [
   "msgs = [m for _, _, m in drain()]\n",
   "msgs = [it[2] for it in drain()]   # ── DEBUG_LINK_20261215 ── an alert now queues (token, chat, text, button)\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/debug_link.py": "\"\"\"── DEBUG_LINK_20261215 ── (TD-238) \"Debug with Claude\" under each relayed alert.\n\nA link (a button under the alert on Telegram, and next to the alert on the portal's Alerts page) that opens a\nNEW Claude Code session — in the Claude app on a phone, in the browser elsewhere — on the GitHub repository,\nwith a short prompt filled in but not sent. You read it and press send only when the alert needs more digging.\nThe session runs in Anthropic's cloud on a copy of the repository (not on a Mac); it reaches the machine\nthrough the support door with a READ-ONLY support token kept in its cloud environment (docs/DEBUG_WITH_CLAUDE.md).\n\nThe link names the machine by its portal label, never its licence key, and carries only the alert id: the\nsession runs `./scalp-support alert <id>` for the rest (alert_detail below). Token-shaped values in the alert\nmessage are hidden before it goes into the link.\n\nLink format (documented by Anthropic, \"Start a session from a link\"):\n  https://claude.ai/code/new?repo=<owner/name>&q=<prompt>\nMONSRV_DEBUG_LINK=0 turns the link off; MONSRV_DEBUG_REPO picks the repository (default anbu101/scalp-app).\n\"\"\"\nfrom __future__ import annotations\n\nimport json\nimport os\nimport re\nimport urllib.parse\nfrom datetime import datetime, timedelta, timezone\nfrom typing import Any, Dict, Optional\n\nimport known_causes\nimport store\n\nIST = timezone(timedelta(hours=5, minutes=30))\nNEW_URL = \"https://claude.ai/code/new\"\nMAX_URL = 1800           # whole link; a Telegram button URL stays well inside what Telegram takes\nBUTTON_TEXT = \"🛠 Debug with Claude\"\nKIND_WORD = {\"CRITICAL\": \"CRITICAL alert\", \"ORDER_REJECTED\": \"order rejection\", \"SYSTEM_ALERT\": \"system alert\"}\n\n_SECRETS = [\n    (re.compile(r\"(?<!\\d)\\d{6,12}:[A-Za-z0-9_-]{30,}\"), \"<hidden>\"),                       # Telegram bot token\n    (re.compile(r\"\\bSCLP(?:-[A-Z0-9]{4}){3,4}\\b\"), \"<licence>\"),                            # licence key\n    (re.compile(r\"\\bsst_[A-Za-z0-9_-]{10,}\"), \"<hidden>\"),                                   # support token\n    (re.compile(r\"\\b[0-9a-fA-F]{32,}\\b\"), \"<hidden>\"),                                       # long hex (secrets, hashes)\n    (re.compile(r\"(?i)\\b(access_token|request_token|api_key|api_secret|password|passwd|totp|secret|authorization)\"\n                r\"(\\s*[=:]\\s*)(\\S+)\"), r\"\\1\\2<hidden>\"),\n]\n\n\ndef repo() -> str:\n    return (os.environ.get(\"MONSRV_DEBUG_REPO\") or \"anbu101/scalp-app\").strip()\n\n\ndef enabled() -> bool:\n    return (os.environ.get(\"MONSRV_DEBUG_LINK\", \"1\").strip() != \"0\"\n            and re.fullmatch(r\"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\", repo()) is not None)\n\n\ndef scrub(text: str) -> str:\n    t = str(text or \"\")\n    for rx, rep in _SECRETS:\n        t = rx.sub(rep, t)\n    return t\n\n\ndef _data(ev: Dict[str, Any]) -> Dict[str, Any]:\n    d = ev.get(\"data\")\n    if isinstance(d, str):\n        try:\n            d = json.loads(d)\n        except Exception:\n            d = {}\n    return d if isinstance(d, dict) else {}\n\n\ndef prompt(label: str, ev: Dict[str, Any], msg_cap: int = 300, with_cause: bool = True) -> str:\n    \"\"\"The text filled into the new session (pure; tests call it).\"\"\"\n    d = _data(ev)\n    kind = str(ev.get(\"kind\") or \"\")\n    when = datetime.fromtimestamp(float(ev.get(\"ts\") or 0), IST)\n    strat = str(d.get(\"codename\") or d.get(\"strategy_id\") or ev.get(\"codename\") or \"\").strip()\n    msg = \" \".join(scrub(d.get(\"message\") or d.get(\"title\") or ev.get(\"summary\") or \"\").split())\n    if len(msg) > msg_cap:\n        msg = msg[:msg_cap].rstrip() + \"…\"\n    head = (f\"Debug Fleet Monitor alert #{int(ev.get('id') or 0)}: {KIND_WORD.get(kind, kind)} on \"\n            f\"\\\"{' '.join(str(label or 'a machine').split())[:60]}\\\"\" + (f\", strategy {strat[:40]}\" if strat else \"\")\n            + f\", {when:%d %b %Y %H:%M:%S} IST.\")\n    lines = [head, f\"Message: \\\"{msg}\\\"\"]\n    dg = known_causes.diagnose(kind, d) if with_cause else None\n    if dg:\n        lines.append(f\"Known-cause rule {dg['id']} says: {dg['cause']}\")\n    lines += [\n        \"\",\n        f\"1. Run `./scalp-support alert {int(ev.get('id') or 0)}` (full alert, machine key, log window, nearby events).\",\n        \"2. Read that machine's log around it (`./scalp-support logs <key> --day <day> --from HH:MM --to HH:MM`), \"\n        \"its health, and the strategy's settings.\",\n        \"3. Read CLAUDE.md and REPO_MAP.md, find the cause in the code, and tell me whether it is the machine, \"\n        \"the broker or our code, with the log lines that show it.\",\n        \"4. If our code needs a fix, write it the CLAUDE.md way (one apply script, with a test) on a new branch.\",\n        \"Read only: never change settings or restart the machine; tell me what to do instead.\",\n    ]\n    return \"\\n\".join(lines)\n\n\ndef url(label: str, ev: Dict[str, Any]) -> Optional[str]:\n    \"\"\"The link, or None when it is off or the alert has no id. Shortens the message to fit MAX_URL.\"\"\"\n    if not enabled() or not ev.get(\"id\"):\n        return None\n    for cap, cause in ((300, True), (160, True), (80, False), (0, False)):\n        q = urllib.parse.urlencode({\"repo\": repo(), \"q\": prompt(label, ev, cap, cause)}, quote_via=urllib.parse.quote)\n        u = f\"{NEW_URL}?{q}\"\n        if len(u) <= MAX_URL:\n            return u\n    return None\n\n\ndef markup(label: str, ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:\n    \"\"\"Telegram reply_markup with the one button, or None.\"\"\"\n    u = url(label, ev)\n    return {\"inline_keyboard\": [[{\"text\": BUTTON_TEXT, \"url\": u}]]} if u else None\n\n\ndef alert_detail(event_id: int) -> Optional[Dict[str, Any]]:\n    \"\"\"What `scalp-support alert <id>` shows: the alert, its machine, the likely cause, the log window and\n    the machine's other events from 60 minutes before to 30 after.\"\"\"\n    with store.conn() as c:\n        r = c.execute(\"SELECT e.*, a.username AS ack_user, a.ts AS ack_ts, a.note AS ack_note FROM events e\"\n                      \" LEFT JOIN acks a ON a.event_id=e.id WHERE e.id=?\", (int(event_id),)).fetchone()\n        if r is None:\n            return None\n        ev = dict(r)\n        dev = c.execute(\"SELECT key, label, app_version, last_seen, membership FROM devices WHERE key=?\",\n                        (ev[\"device_key\"],)).fetchone()\n        near = c.execute(\"SELECT id, ts, kind, codename, summary FROM events WHERE device_key=? AND ts BETWEEN ? AND ?\"\n                         \" AND id<>? ORDER BY ts LIMIT 40\",\n                         (ev[\"device_key\"], float(ev[\"ts\"]) - 3600, float(ev[\"ts\"]) + 1800, ev[\"id\"])).fetchall()\n    d = _data(ev)\n    t = datetime.fromtimestamp(float(ev[\"ts\"]), IST)\n    hm = lambda x: x.strftime(\"%H:%M\")   # noqa: E731\n    return {\n        \"ok\": True, \"id\": ev[\"id\"], \"kind\": ev[\"kind\"], \"time_ist\": t.strftime(\"%Y-%m-%d %H:%M:%S\"),\n        \"machine\": ({\"key\": dev[\"key\"], \"label\": dev[\"label\"], \"app_version\": dev[\"app_version\"],\n                     \"membership\": dev[\"membership\"],\n                     \"last_seen_ist\": datetime.fromtimestamp(float(dev[\"last_seen\"]), IST).strftime(\"%Y-%m-%d %H:%M:%S\")\n                     if dev[\"last_seen\"] else None} if dev else {\"key\": ev[\"device_key\"]}),\n        \"strategy\": ev.get(\"strategy_id\"), \"codename\": ev.get(\"codename\"), \"summary\": ev.get(\"summary\"),\n        \"data\": d, \"likely\": known_causes.diagnose(ev[\"kind\"], d),\n        \"acknowledged\": ({\"by\": ev[\"ack_user\"], \"note\": ev[\"ack_note\"],\n                          \"at_ist\": datetime.fromtimestamp(float(ev[\"ack_ts\"]), IST).strftime(\"%Y-%m-%d %H:%M:%S\")}\n                         if ev.get(\"ack_user\") else None),\n        \"log_window\": {\"day\": t.strftime(\"%Y-%m-%d\"), \"from\": hm(t - timedelta(minutes=10)),\n                       \"to\": hm(t + timedelta(minutes=10))},\n        \"nearby\": [{\"id\": n[\"id\"], \"time_ist\": datetime.fromtimestamp(float(n[\"ts\"]), IST).strftime(\"%H:%M:%S\"),\n                    \"kind\": n[\"kind\"], \"codename\": n[\"codename\"], \"summary\": n[\"summary\"]} for n in near],\n    }\n",
 "monitor_server/test_debug_link.py": "# monitor_server/test_debug_link.py — ── DEBUG_LINK_20261215 ── (TD-238) TC-CLAUDE-0001..0009\n# \"Debug with Claude\": the link under a relayed alert (Telegram button, portal Alerts page), the read-only\n# support token, `scalp-support alert <id>`. Real FastAPI app under uvicorn, throw-away databases and HOME.\n#   python3 monitor_server/test_debug_link.py\nimport json\nimport os\nimport re\nimport socket\nimport sqlite3\nimport subprocess\nimport sys\nimport tempfile\nimport threading\nimport time\nimport urllib.parse\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nTMP = Path(tempfile.mkdtemp(prefix=\"dbglink_\"))\n(TMP / \"secrets\").mkdir()\n(TMP / \"home\").mkdir()\nos.environ.update(MONSRV_DB=str(TMP / \"monitor.db\"), MONSRV_LICENSE_DB=str(TMP / \"licenses.db\"),\n                  MONSRV_SECRETS_DIR=str(TMP / \"secrets\"), MONSRV_LICENSE_TELEGRAM=str(TMP / \"tg.json\"),\n                  MONSRV_INSECURE_COOKIE=\"1\", MONSRV_NO_WATCHER=\"1\", MONSRV_LATEST_URLS=\"\", MONSRV_NEW_MACHINES=\"auto\")\nos.environ.pop(\"MONSRV_DEBUG_LINK\", None)\nos.environ.pop(\"MONSRV_DEBUG_REPO\", None)\nsys.path.insert(0, str(HERE))\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)\")\n    c.execute(\"INSERT INTO licenses VALUES ('SCLP-RAVI-AAAA-BBBB', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)\")\n\nimport httpx        # noqa: E402\nimport uvicorn      # noqa: E402\nimport auth         # noqa: E402\nimport debug_link   # noqa: E402\nimport relay        # noqa: E402\nimport server       # noqa: E402\nimport store        # noqa: E402\nimport support      # noqa: E402\n\nrelay._ensure_worker = lambda: None\nRESULTS = []\n\n\ndef check(tc, ok, what, extra=\"\"):\n    RESULTS.append(bool(ok))\n    print((\"  PASS\" if ok else \"  FAIL\") + f\"  {tc} {what}\" + (\"\" if ok else f\"  [{extra}]\"))\n\n\ndef query(u):\n    return urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)\n\n\nTS = 1765772160.0   # 2025-12-15 09:46:00 IST\nEV = {\"id\": 4321, \"kind\": \"CRITICAL\", \"ts\": TS,\n      \"data\": {\"codename\": \"Velvet\", \"strategy_id\": \"VET_V1\",\n               \"message\": \"VET_V1 LIVE entry failed: IP (2a02:4780::1) is not allowed to place orders. access_token=abcd1234efgh \"\n                          \"bot 123456789:AAHfakefakefakefakefakefakefakefake12 key SCLP-RAVI-AAAA-BBBB\"}}\n\n# ── TC-CLAUDE-0001 the prompt\np = debug_link.prompt(\"Ravi VPS\", EV)\nok = (\"alert #4321\" in p and \"CRITICAL alert\" in p and '\"Ravi VPS\"' in p and \"Velvet\" in p and \"15 Dec 2025 09:46:00 IST\" in p\n      and \"./scalp-support alert 4321\" in p and \"CLAUDE.md\" in p and \"Read only\" in p\n      and \"Known-cause rule kite_ip_not_allowed\" in p\n      and \"SCLP-RAVI\" not in p and \"abcd1234efgh\" not in p and \"AAHfake\" not in p)\ncheck(\"TC-CLAUDE-0001\", ok, \"the Debug prompt names the alert number, kind, machine label, strategy, IST time and known cause, \"\n      \"says read only and how to start; licence key and token-shaped values are hidden\", p[:400])\n\n# ── TC-CLAUDE-0002 the link\nu = debug_link.url(\"Ravi VPS\", EV)\nqs = query(u or \"\")\nbig = dict(EV, data=dict(EV[\"data\"], message=\"x \" * 4000))\nub = debug_link.url(\"Ravi VPS\", big)\nos.environ[\"MONSRV_DEBUG_LINK\"] = \"0\"\noff = debug_link.url(\"Ravi VPS\", EV)\nos.environ.pop(\"MONSRV_DEBUG_LINK\")\nok = (u is not None and u.startswith(\"https://claude.ai/code/new?\") and qs.get(\"repo\") == [\"anbu101/scalp-app\"]\n      and qs.get(\"q\") == [p] and \"+\" not in u and len(u) <= debug_link.MAX_URL\n      and ub is not None and len(ub) <= debug_link.MAX_URL and \"./scalp-support alert 4321\" in query(ub)[\"q\"][0]\n      and off is None and debug_link.url(\"Ravi VPS\", dict(EV, id=None)) is None)\ncheck(\"TC-CLAUDE-0002\", ok, \"the link is claude.ai/code/new with repo + the prompt (spaces as %20), stays under the size cap \"\n      \"even for a huge message (the message is cut, the steps stay), and is off with MONSRV_DEBUG_LINK=0 or without an alert id\",\n      f\"{(u or '')[:120]} len={len(u or '')} big={len(ub or '')} off={off}\")\n\n# ── TC-CLAUDE-0003 relay: each fresh alert carries the button; notes do not; plan() unchanged\nrelay._sent.clear()\nrelay._folded.clear()\ndev = {\"key\": \"SCLP-RAVI-AAAA-BBBB\", \"label\": \"Ravi VPS\", \"relay\": 1}\nnow = time.time()\nevs = [dict(EV, id=10 + i, ts=now - 5) for i in range(8)] + [dict(EV, id=99, ts=now - 3600)]\nitems = relay.plan_items(dev, evs, now)\nrelay._sent.clear()\nrelay._folded.clear()\ntexts = relay.plan(dev, evs, now)\nalerts_i = [i for i in items if i[0].startswith(\"🚨\")]\nbtn = alerts_i[0][1][\"inline_keyboard\"][0][0] if alerts_i and alerts_i[0][1] else {}\nok = (len(alerts_i) == relay.PER_MIN and all(m and len(m[\"inline_keyboard\"]) == 1 for _, m in alerts_i)\n      and btn.get(\"text\") == debug_link.BUTTON_TEXT and query(btn.get(\"url\", \"\")).get(\"q\", [\"\"])[0].count(\"alert #10\") == 1\n      and all(m is None for t, m in items if not t.startswith(\"🚨\")) and texts == [t for t, _ in items]\n      and \"Likely cause\" in alerts_i[0][0] and \"SCLP-RAVI\" not in btn.get(\"url\", \"\"))\ncheck(\"TC-CLAUDE-0003\", ok, \"relay: every fresh alert message carries one 'Debug with Claude' button for its own alert; \"\n      \"the 'reconnected' and 'more alerts' notes carry none; plan() returns the same texts as before\",\n      f\"{len(alerts_i)} {[bool(m) for _, m in items]}\")\n\n# ── TC-CLAUDE-0004 delivery: the button goes as reply_markup; refused twice → the alert goes without it\n_keep = (relay._send, relay.time.sleep, relay.urllib.request.urlopen)\ncalls = []\nrelay.time.sleep = lambda s: None\nrelay._send = lambda tok, chat, text, mk=None: calls.append(mk) or (mk is None)\nrelay._deliver((\"T\", \"C\", \"ALERT\", {\"inline_keyboard\": []}))\nrefused = list(calls)\ncalls.clear()\nrelay._send = lambda tok, chat, text, mk=None: calls.append(mk) or True\nrelay._deliver((\"T\", \"C\", \"ALERT\", {\"inline_keyboard\": []}))\nfine = list(calls)\nrelay._send = _keep[0]\nposted = []\n\n\nclass _R:\n    status = 200\n\n    def __enter__(self):\n        return self\n\n    def __exit__(self, *a):\n        return False\n\n\nrelay.urllib.request.urlopen = lambda req, timeout=8: posted.append(urllib.parse.parse_qs(req.data.decode())) or _R()\nrelay._send(\"T\", \"C\", \"ALERT\", relay._debug(dev, EV))\nrelay._send(\"T\", \"C\", \"PLAIN\")\nrelay._send, relay.time.sleep, relay.urllib.request.urlopen = _keep\nmk = json.loads(posted[0][\"reply_markup\"][0]) if posted and \"reply_markup\" in posted[0] else {}\nok = (refused == [{\"inline_keyboard\": []}, {\"inline_keyboard\": []}, None] and fine == [{\"inline_keyboard\": []}]\n      and mk.get(\"inline_keyboard\", [[{}]])[0][0].get(\"url\", \"\").startswith(\"https://claude.ai/code/new?\")\n      and \"reply_markup\" not in posted[1])\ncheck(\"TC-CLAUDE-0004\", ok, \"Telegram: the button is sent as reply_markup; if Telegram refuses the message with its button \"\n      \"twice, the alert is sent again without it (the alert always arrives); plain messages carry no markup\",\n      f\"{refused} {fine} {list(posted[1]) if len(posted) > 1 else posted}\")\n\n# ── the live app\ns = socket.socket(); s.bind((\"127.0.0.1\", 0)); PORT = s.getsockname()[1]; s.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=PORT, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\nBASE = f\"http://127.0.0.1:{PORT}\"\nt0 = time.time() - 120\nhttpx.post(BASE + \"/api/v1/ingest\", json={\n    \"key\": \"SCLP-RAVI-AAAA-BBBB\", \"machine_id\": \"HW-RAVI\", \"app_version\": \"12.0.72\", \"epoch\": \"E1\",\n    \"events\": [{\"seq\": 1, \"ts\": t0 - 600, \"kind\": \"CRITICAL\", \"data\": {\"message\": \"feed stalled 40s\", \"codename\": \"Velvet\"}},\n               {\"seq\": 2, \"ts\": t0, \"kind\": \"CRITICAL\", \"data\": EV[\"data\"]}]})\nwith store.conn() as c:\n    AID = c.execute(\"SELECT id FROM events WHERE seq=2\").fetchone()[0]\n    FIRST = c.execute(\"SELECT id FROM events WHERE seq=1\").fetchone()[0]\nsec = auth.add_user(\"anbu\", \"admin-pass-12345\", \"admin\")\nsess = auth.login(\"anbu\", \"admin-pass-12345\", auth.totp_at(sec, int(time.time() // 30)), \"127.0.0.1\")\nweb = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)\nweb.cookies.set(auth.COOKIE, sess[\"token\"])\ncsrf = auth.session(sess[\"token\"])[\"csrf\"]\nvsec = auth.add_user(\"viewer1\", \"viewer-pass-12345\", \"viewer\")\nvsess = auth.login(\"viewer1\", \"viewer-pass-12345\", auth.totp_at(vsec, int(time.time() // 30)), \"127.0.0.1\")\nvweb = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)\nvweb.cookies.set(auth.COOKIE, vsess[\"token\"])\n\nfull = support.new_token(\"anbu\", \"mac\")\nread = support.new_token(\"anbu\", \"claude-cloud\", scope=\"read\")\nH = lambda t: {\"Authorization\": f\"Bearer {t}\"}   # noqa: E731\napi = httpx.Client(base_url=BASE, timeout=10)\n\n# ── TC-CLAUDE-0005 read-only token\nr_mach = api.get(\"/api/v1/support/machines\", headers=H(read))\nr_dig = api.get(\"/api/v1/support/digest\", headers=H(read))\nr_health = api.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers=H(read), json={\"kind\": \"health\"})\nr_set = api.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers=H(read),\n                 json={\"kind\": \"set\", \"args\": {\"path\": \"global.trade_on\", \"value\": \"off\"}})\nr_rst = api.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers=H(read), json={\"kind\": \"restart\", \"args\": {}})\nr_rep = api.post(\"/api/v1/support/report\", headers=H(read), json={\"day\": \"2026-12-15\", \"summary\": \"x\", \"machines\": []})\nf_set = api.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers=H(full),\n                 json={\"kind\": \"set\", \"args\": {\"path\": \"global.trade_on\", \"value\": \"off\"}})\nkinds = [q[\"kind\"] for q in support.listing(\"SCLP-RAVI-AAAA-BBBB\", None, limit=20)]\nok = (r_mach.status_code == 200 and r_dig.status_code == 200 and r_health.status_code == 200\n      and r_set.status_code == 403 and r_rst.status_code == 403 and r_rep.status_code == 403\n      and \"read-only\" in r_set.json().get(\"error\", \"\") and f_set.status_code == 200\n      and sorted(kinds) == [\"health\", \"set\"])\ncheck(\"TC-CLAUDE-0005\", ok, \"a read-only support token lists machines, reads the digest and asks for health, but set, restart \"\n      \"and report are refused (403 'read-only') and nothing is queued; a full token can still set\",\n      f\"{r_mach.status_code} {r_dig.status_code} {r_health.status_code} {r_set.status_code} {r_rst.status_code} \"\n      f\"{r_rep.status_code} {f_set.status_code} {kinds}\")\n\n# ── TC-CLAUDE-0006 tokens made before this change keep working as full tokens\ntmp2 = Path(tempfile.mkdtemp(prefix=\"dbglink_old_\", dir=TMP))\nwith sqlite3.connect(tmp2 / \"old.db\") as c2:\n    c2.execute(\"CREATE TABLE support_tokens (token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, label TEXT,\"\n               \" created REAL NOT NULL, last_used REAL, revoked_at REAL)\")\n    c2.execute(\"INSERT INTO support_tokens VALUES ('h1', 'anbu', 'old', 1, NULL, NULL)\")\n_db = store.DB_PATH\nstore.DB_PATH = tmp2 / \"old.db\"\ntry:\n    support.init()\n    support.init()\n    with store.conn() as c3:\n        scope_old = c3.execute(\"SELECT scope FROM support_tokens WHERE token_hash='h1'\").fetchone()[0]\nfinally:\n    store.DB_PATH = _db\nok = scope_old == \"full\" and support.check_token(full)[\"scope\"] == \"full\" and support.check_token(read)[\"scope\"] == \"read\"\ncheck(\"TC-CLAUDE-0006\", ok, \"an existing token database gains the scope column on start (twice is harmless); \"\n      \"tokens made before are full tokens\", f\"{scope_old}\")\n\n# ── TC-CLAUDE-0007 the alert API and `scalp-support alert`\na_none = api.get(f\"/api/v1/support/alert/{AID}\")\na_read = api.get(f\"/api/v1/support/alert/{AID}\", headers=H(read))\na_404 = api.get(\"/api/v1/support/alert/999999\", headers=H(read))\nj = a_read.json()\nenv = dict(os.environ, HOME=str(TMP / \"home\"), SCALP_SUPPORT_URL=BASE, SCALP_SUPPORT_TOKEN=read)\ncli = subprocess.run([sys.executable, str(HERE.parent / \"scalp-support\"), \"alert\", str(AID)], env=env,\n                     capture_output=True, text=True, timeout=60)\ncj = json.loads(cli.stdout) if cli.returncode == 0 and cli.stdout.strip().startswith(\"{\") else {}\nok = (a_none.status_code == 401 and a_read.status_code == 200 and a_404.status_code == 404\n      and j[\"machine\"][\"key\"] == \"SCLP-RAVI-AAAA-BBBB\" and j[\"machine\"][\"label\"] == \"Ravi VPS\"\n      and (j.get(\"likely\") or {}).get(\"id\") == \"kite_ip_not_allowed\" and j[\"log_window\"][\"day\"] == j[\"time_ist\"][:10]\n      and [n[\"id\"] for n in j[\"nearby\"]] == [FIRST] and cj.get(\"id\") == AID)\ncheck(\"TC-CLAUDE-0007\", ok, \"GET /api/v1/support/alert/{id} (a token, read-only is enough) gives the machine key and label, \"\n      \"the likely cause, a ±10-minute log window and nearby events; unknown id 404, no token 401; \"\n      \"`scalp-support alert <id>` prints it\", f\"{a_none.status_code} {a_read.status_code} {a_404.status_code} \"\n      f\"{str(j)[:200]} cli={cli.returncode} {cli.stderr[:200]}\")\n\n# ── TC-CLAUDE-0008 the Alerts page\npa = web.get(\"/alerts?days=1\").text\npv = vweb.get(\"/alerts?days=1\").text\nhrefs = re.findall(r'href=\"(https://claude\\.ai/code/new\\?[^\"]+)\"', pa)\nok = (len(hrefs) == 2 and \"Likely cause\" in pa and \"🛠 Debug with Claude\" in pa\n      and \"Debug with Claude\" not in pv and \"Likely cause\" in pv\n      and all(\"SCLP-RAVI\" not in h for h in hrefs))\ncheck(\"TC-CLAUDE-0008\", ok, \"the portal's Alerts page shows each alert's likely cause and fix; admins get a \"\n      \"'Debug with Claude' link per alert (no licence key in it), viewers do not\", f\"{len(hrefs)} viewer_has={'Debug with Claude' in pv}\")\n\n# ── TC-CLAUDE-0009 the token form makes a read-only token\nmade = web.post(\"/machine/SCLP-RAVI-AAAA-BBBB/support/token\",\n                data={\"csrf\": csrf, \"action\": \"new\", \"label\": \"claude-cloud-2\", \"scope\": \"read\"})\ntok = re.search(r\"(sst_[A-Za-z0-9_-]{20,})\", made.text)\npage = web.get(\"/machine/SCLP-RAVI-AAAA-BBBB/support?tab=actions\").text\nrow = re.search(r\"<td>claude-cloud-2</td><td>([^<]+)</td>\", page)\nr_set2 = api.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers=H(tok.group(1) if tok else \"x\"),\n                  json={\"kind\": \"restart\", \"args\": {}})\nok = (tok is not None and row is not None and row.group(1) == \"read only\" and r_set2.status_code == 403\n      and 'name=\"scope\"' in page)\ncheck(\"TC-CLAUDE-0009\", ok, \"Support → Actions: New token with Can = read only makes a read-only token; the list shows \"\n      \"'read only'; the portal refuses a restart with it\", f\"{bool(tok)} {row.group(1) if row else None} {r_set2.status_code}\")\n\nuv.should_exit = True\nn_ok = sum(RESULTS)\nprint(f\"\\n{n_ok} passed, {len(RESULTS) - n_ok} failed\")\nsys.exit(0 if all(RESULTS) else 1)\n",
 "docs/DEBUG_WITH_CLAUDE.md": "# Debug with Claude (TD-238, DEBUG_LINK_20261215)\n\nEvery alert Fleet Monitor relays to Telegram carries a **🛠 Debug with Claude** button. The portal's\nAlerts page has the same link next to each alert (admins only), under the likely cause and fix.\n\nTapping it opens a **new Claude Code session** in the Claude app on your phone (a browser tab\nelsewhere), on the `anbu101/scalp-app` repository, with a prompt filled in but **not sent**:\n\n- which alert it was (its number), on which machine (by its portal label, never the licence key),\n  which strategy, and when\n- the alert message (token-shaped values hidden) and the known-cause rule, if one matched\n- the steps: `./scalp-support alert <number>`, read the log around it, read CLAUDE.md and\n  REPO_MAP.md, find the cause in the code, write any fix as an apply script on a new branch\n- read only: never change settings or restart the machine\n\nRead it, add anything you know, and press send only when the alert needs digging.\n\n## Where the session runs\n\nIn Anthropic's cloud, on a fresh copy of the GitHub repository, not on your Mac. It reaches\nthe machine through the support door (`scalp-support`) with a **read-only support token** kept in\nits cloud environment. That token can read logs, settings, health and alerts. The portal refuses\n`set`, `restart` and `report` for it. Any fix still goes through you: as a branch with an apply\nscript, or with your own full token.\n\nThe repository is public, so a branch the session pushes is public too.\n\n## One-time setup\n\n1. **Make a read-only token.** On the portal (https://139-59-8-202.sslip.io) open any machine →\n   Support → Actions. Under *Your support tokens*, set the label to `claude-cloud`, set **Can** to\n   *read only (cloud Claude sessions)* and press **New token**. Copy the `sst_…` value. It is\n   shown once and stays on the page until you leave it.\n2. **Let Claude Code on the web use the repository.** On https://claude.ai/code, connect GitHub\n   and install the Claude GitHub App for `anbu101/scalp-app` if you are asked to.\n3. **Make the cloud environment.** In claude.ai/code, open the environment settings (the\n   environment picker → add or edit an environment):\n   - Name: `scalp-debug`\n   - Network access: *Custom*, add `139-59-8-202.sslip.io` (keep the default package hosts)\n   - Environment variables: `SCALP_SUPPORT_TOKEN=<the read-only sst_… token>`\n\n   Paste the token there yourself. Never paste it in a chat or a prompt.\n4. **Pick `scalp-debug`** in the session's environment picker before you press send. The link\n   cannot choose the environment itself. If the app does not remember your last pick, choose it\n   each time: without the token, `scalp-support` answers \"a valid admin token is required\".\n\n## Check it\n\nOn the phone, start any session on the repository in `scalp-debug` and send\n`run ./scalp-support machines`. It should list the fleet. Then try\n`./scalp-support set <machine> global.trade_on off`; it must answer *this support token is read-only*.\n\n## Turning it off\n\nOn the droplet, set `MONSRV_DEBUG_LINK=0` in the scalp-monitor service environment and restart it.\n`MONSRV_DEBUG_REPO=owner/name` picks another repository. To cut the cloud session off, revoke the\n`claude-cloud` token on the portal.\n"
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
