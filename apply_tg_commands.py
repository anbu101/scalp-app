#!/usr/bin/env python3
"""TG_COMMANDS_20261215 — TD-236: Telegram commands in the admins' group.

The Fleet Monitor bot reads commands in the chats it posts alerts to: /status [machine], /pause, /resume and
/exitall <machine>, /link CODE, /help. Only Telegram accounts linked to an enabled portal admin are obeyed
(one-time code on Support → Actions). /pause, /resume and /exitall ask first with a button only the sender can press
within 60 s, then go to the machine through the support door (pause/resume = set global.trade_on; exitall = a new
'kill' request, 2-minute life, that runs the app's KILL on every LIVE strategy in the background). The answer and,
after an exit-all, "reports flat" are posted back. App side ships with the next release. Docs: docs/TELEGRAM_COMMANDS.md.
Tests monitor_server/test_tg_commands.py (TC-TGCMD-0001..0011), backend/app/monitor/test_monitor_support.py (TC-SUP-0027).
Usage: python3 apply_tg_commands.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'TG_COMMANDS_20261215'
PARENT = 'DEBUG_LINK_20261215'
PARENT_FILE = 'monitor_server/pages.py'
TESTS = [
 [
  ".",
  [
   "python3",
   "monitor_server/test_tg_commands.py"
  ]
 ],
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
   "monitor_server/test_monitor_server.py"
  ]
 ],
 [
  "backend",
  [
   "env",
   "SCALP_TEST_MODE=1",
   "python3",
   "app/monitor/test_monitor_support.py"
  ]
 ],
 [
  "backend",
  [
   "env",
   "SCALP_TEST_MODE=1",
   "python3",
   "app/monitor/test_monitor_ship.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/monitor/support.py": [
  [
   "KINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\")\n",
   "KINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\")   # ── TG_COMMANDS_20261215 ── kill = /exitall\n",
   1
  ],
  [
   "            \"supervised\": \"systemd\" if body.get(\"launcher_pid\") is None else \"relauncher\"}\n",
   "            \"supervised\": \"systemd\" if body.get(\"launcher_pid\") is None else \"relauncher\"}\n\n\n# ── TG_COMMANDS_20261215 ── (TD-236) /exitall from the admins' Telegram group: the app's own KILL on every LIVE strategy\ndef do_kill(args: Dict[str, Any], by: str) -> Dict[str, Any]:\n    \"\"\"Start the KILL (close all, cancel GTTs, verify flat, then PAPER) for every eligible strategy, or the one named,\n    in the background; answer at once with what was started (the droplet then watches the report for flat).\"\"\"\n    if args.get(\"confirm\") is not True:\n        raise ValueError(\"refused: exit all needs confirm: true\")\n    from app.execution import kill_switch\n    elig = kill_switch.eligibility()\n    want = str(args.get(\"strategy\") or \"\").strip().upper()\n    if want and want not in elig:\n        raise ValueError(f\"unknown strategy {want}\")\n    sids = [s for s, e in elig.items() if e.get(\"eligible\") and not e.get(\"in_flight\") and (not want or s == want)]\n    busy = [s for s, e in elig.items() if e.get(\"eligible\") and e.get(\"in_flight\") and (not want or s == want)]\n    n = _open_live_legs()\n\n    def run() -> None:\n        for sid in sids:\n            try:\n                r = kill_switch.kill(sid)\n                write_audit_log(f\"[SUPPORT] KILL {sid} (exit all by {by}): ok={r.get('ok')} \"\n                                f\"{str(r.get('error') or r.get('detail') or '')[:200]}\")\n            except Exception as e:\n                write_audit_log(f\"[SUPPORT] KILL {sid} (exit all by {by}) failed: {e!r}\"[:300])\n\n    if sids:\n        threading.Thread(target=run, name=\"support-exit-all\", daemon=True).start()\n        write_audit_log(f\"[SUPPORT] exit all requested by support ({by}): KILL {', '.join(sids)}; open LIVE legs: {n}\")\n        try:\n            add_notice(f\"Exit all (KILL) started by support for {', '.join(sids)}\", by)\n        except Exception:\n            pass\n    return {\"started\": sids, \"already_running\": busy, \"open_live_legs\": n,\n            \"note\": \"\" if sids or busy else \"no strategy is LIVE on this machine\"}\n",
   1
  ],
  [
   "        elif kind == \"restart\":\n            data = do_restart(args, by)\n",
   "        elif kind == \"restart\":\n            data = do_restart(args, by)\n        elif kind == \"kill\":   # ── TG_COMMANDS_20261215 ──\n            data = do_kill(args, by)\n",
   1
  ]
 ],
 "backend/app/monitor/test_monitor_support.py": [
  [
   "\nprint()\nif FAILS:",
   "\n# ── TG_COMMANDS_20261215 ── kill: /exitall from the admins' Telegram group runs the app's KILL\nfrom app.execution import kill_switch as KS   # noqa: E402\n_kc = []\n_keep_ks = (KS.eligibility, KS.kill)\nKS.eligibility = lambda: {\"IC_V4\": {\"eligible\": True, \"mode\": \"LIVE\", \"in_flight\": False},\n                          \"VET_V1\": {\"eligible\": False, \"mode\": \"PAPER\", \"in_flight\": False},\n                          \"TMA_V2\": {\"eligible\": True, \"mode\": \"LIVE\", \"in_flight\": True}}\nKS.kill = lambda sid: _kc.append(sid) or {\"ok\": True}\nsupport._open_live_legs = lambda: 3\nk0 = ask(\"kill\", {})\nk1 = ask(\"kill\", {\"confirm\": True})\nfor _ in range(50):\n    if _kc:\n        break\n    time.sleep(0.1)\nk2 = ask(\"kill\", {\"confirm\": True, \"strategy\": \"XX_V9\"})\nKS.eligibility, KS.kill = _keep_ks\nsupport._open_live_legs = lambda: 0\ncheck(\"TC-SUP-0027 kill: needs confirm:true; starts the app's KILL in the background for every LIVE strategy not already \"\n      \"being killed, answers at once with what it started, tells the user (banner); an unknown strategy is refused\",\n      not k0[\"ok\"] and \"confirm\" in k0[\"error\"] and k1[\"ok\"] and k1[\"data\"][\"started\"] == [\"IC_V4\"]\n      and k1[\"data\"][\"already_running\"] == [\"TMA_V2\"] and k1[\"data\"][\"open_live_legs\"] == 3 and _kc == [\"IC_V4\"]\n      and any(\"Exit all\" in n[\"text\"] for n in support.notices()) and not k2[\"ok\"], (k0, k1, k2, _kc))\n\nprint()\nif FAILS:",
   1
  ]
 ],
 "monitor_server/support.py": [
  [
   "KINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\")\n",
   "KINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\")   # ── TG_COMMANDS_20261215 ── kill = /exitall (Telegram)\n",
   1
  ],
  [
   "    if kind == \"restart\":\n        if a.get(\"confirm\") in (True, 1, \"1\", \"on\", \"true\"):\n            out[\"confirm\"] = True\n        return out\n",
   "    if kind == \"restart\":\n        if a.get(\"confirm\") in (True, 1, \"1\", \"on\", \"true\"):\n            out[\"confirm\"] = True\n        return out\n    if kind == \"kill\":   # ── TG_COMMANDS_20261215 ──\n        if a.get(\"confirm\") not in (True, 1, \"1\", \"on\", \"true\"):\n            raise ValueError(\"exit all needs confirm: true\")\n        out[\"confirm\"] = True\n        s = str(a.get(\"strategy\") or \"\").strip().upper()\n        if s:\n            if not re.match(r\"^[A-Z0-9_]{2,20}$\", s):\n                raise ValueError(\"strategy looks wrong\")\n            out[\"strategy\"] = s\n        return out\n",
   1
  ],
  [
   "    if kind == \"settings\":\n        return \"settings\" + (f\" {args['strategy']}\" if args.get(\"strategy\") else \"\")\n    return kind\n",
   "    if kind == \"settings\":\n        return \"settings\" + (f\" {args['strategy']}\" if args.get(\"strategy\") else \"\")\n    if kind == \"kill\":   # ── TG_COMMANDS_20261215 ──\n        return \"exit all (KILL)\" + (f\" {args['strategy']}\" if args.get(\"strategy\") else \"\")\n    return kind\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "import health    # ── LOG_AGENT_20261215 ──\n",
   "import health    # ── LOG_AGENT_20261215 ──\nimport tg_commands   # ── TG_COMMANDS_20261215 ──\n",
   1
  ],
  [
   "    health.init()              # ── LOG_AGENT_20261215 ──\n",
   "    health.init()              # ── LOG_AGENT_20261215 ──\n    tg_commands.init()         # ── TG_COMMANDS_20261215 ──\n",
   1
  ],
  [
   "    if os.environ.get(\"MONSRV_NO_WATCHER\") != \"1\":\n        watcher.start()\n",
   "    if os.environ.get(\"MONSRV_NO_WATCHER\") != \"1\":\n        watcher.start()\n        tg_commands.start()    # ── TG_COMMANDS_20261215 ── (TD-236) the admins' group commands\n",
   1
  ],
  [
   "    if who[\"scope\"] == \"read\" and str(body.get(\"kind\") or \"\") in (\"set\", \"restart\"):",
   "    if who[\"scope\"] == \"read\" and str(body.get(\"kind\") or \"\") in (\"set\", \"restart\", \"kill\"):",
   1
  ],
  [
   "                  auto: bool = True, pick: str = \"\"):",
   "                  auto: bool = True, pick: str = \"\", link_code: str = \"\"):",
   1
  ],
  [
   "                              sreq=sreq, setres=setres, refreshing=refreshing,",
   "                              sreq=sreq, setres=setres, refreshing=refreshing, link_code=link_code,   # ── TG_COMMANDS_20261215 ──\n                              tg_links=(tg_commands.links_for(u[\"username\"]) if (tab == \"actions\" and is_admin) else []),",
   1
  ],
  [
   "    if f.get(\"action\") == \"revoke\" and support.revoke_token(",
   "    if f.get(\"action\") == \"tglink\":   # ── TG_COMMANDS_20261215 ── a one-time code for /link in the admins' group\n        code = tg_commands.new_link_code(u[\"username\"])\n        store.audit(u[\"username\"], \"telegram_link_code\", \"\", client_ip(request))\n        return _support_page(request, u, d, \"actions\", link_code=code)\n    if f.get(\"action\") == \"tgunlink\" and tg_commands.unlink(u[\"username\"], f.get(\"tg_user_id\", \"\")):\n        store.audit(u[\"username\"], \"telegram_unlink\", f.get(\"tg_user_id\", \"\")[:20], client_ip(request))\n    if f.get(\"action\") == \"revoke\" and support.revoke_token(",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None, refreshing=False, pick=None) -> str:",
   "partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None, refreshing=False, pick=None,\n                 link_code: str = \"\", tg_links=()) -> str:",
   1
  ],
  [
   "    if new_token:\n        notes += ('<div class=\"warnbox ok\">Your new support token",
   "    if link_code:   # ── TG_COMMANDS_20261215 ──\n        notes += ('<div class=\"warnbox ok\">Your Telegram link code — 10 minutes, once:<div class=\"tok\">' + e(link_code)\n                  + '</div><span class=\"muted\">In the admins\\' Telegram group send: <code>/link ' + e(link_code) + '</code></span></div>')\n    if new_token:\n        notes += ('<div class=\"warnbox ok\">Your new support token",
   1
  ],
  [
   "                 'give that one to the cloud environment the \"Debug with Claude\" link opens.</p></div></div>')\n",
   "                 'give that one to the cloud environment the \"Debug with Claude\" link opens.</p></div></div>')\n        form += _tg_box(key, csrf, tg_links)   # ── TG_COMMANDS_20261215 ──\n",
   1
  ],
  [
   "def support_page(user, d, tab: str, reqs, audit_rows, tokens, strategies, now: float, badge: int = 0,",
   "# ── TG_COMMANDS_20261215 ── (TD-236) Support → Actions: link a Telegram account for the admins' group commands\ndef _tg_box(key, csrf, links) -> str:\n    rows = \"\".join(f'<tr><td>{e(x.get(\"tg_name\") or x[\"tg_user_id\"])}</td><td class=\"muted\">{dt(x[\"linked\"])}</td>'\n                   f'<td><form class=\"inline\" method=\"post\" action=\"/machine/{e(key)}/support/token\">{csrf}'\n                   f'<input type=\"hidden\" name=\"action\" value=\"tgunlink\"><input type=\"hidden\" name=\"tg_user_id\" value=\"{e(x[\"tg_user_id\"])}\">'\n                   '<button class=\"danger\">Unlink</button></form></td></tr>' for x in links)\n    return ('<div class=\"box mt\"><h4>TELEGRAM COMMANDS <span class=\"muted\">/status · /pause · /resume · /exitall in the '\n            'admins\\' group</span></h4><div class=\"pad\">'\n            + (f'<div class=\"tbl\"><table><tr><th>Your linked Telegram account</th><th>Linked</th><th></th></tr>{rows}</table></div>'\n               if rows else '<p class=\"muted\">No Telegram account is linked to you yet.</p>')\n            + f'<form class=\"filters keep\" method=\"post\" action=\"/machine/{e(key)}/support/token\">{csrf}'\n            '<input type=\"hidden\" name=\"action\" value=\"tglink\"><button class=\"btn\">Get a link code</button></form>'\n            '<p class=\"muted small\">Send <code>/link CODE</code> in the admins\\' group within 10 minutes. Only linked admins are '\n            'obeyed; /pause, /resume and /exitall ask first with a button only you can press.</p></div></div>')\n\n\ndef support_page(user, d, tab: str, reqs, audit_rows, tokens, strategies, now: float, badge: int = 0,",
   1
  ],
  [
   "live=not new_token, badge=badge",
   "live=not (new_token or link_code), badge=badge",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/tg_commands.py": "\"\"\"── TG_COMMANDS_20261215 ── (TD-236) Telegram commands in the admins' group, through the support door.\n\nThe Fleet Monitor bot (the one that posts the fleet's alerts) reads the commands sent to it in the chats it posts\nto (monitor.json telegram_targets) and answers there:\n\n  /status [machine]     every machine in one line each, or one machine's strategies (from its latest report;\n                        nothing is asked of the machine)\n  /pause <machine>      no new entries on that machine (the app's global \"Trading on\" switch off); open\n                        positions keep their stops and exits\n  /resume <machine>     \"Trading on\" back on\n  /exitall <machine>    the app's KILL on every LIVE strategy of that machine: close every live position in\n                        the strategy's own safe order, cancel its GTTs, verify flat, then switch it to PAPER\n  /link CODE            tie your Telegram account to your portal admin (code from Support → Actions)\n  /help\n\nOnly a Telegram account linked to an enabled portal ADMIN is obeyed. /pause, /resume and /exitall ask first with\na button that only the sender can press, within 60 s; the request then goes to the machine like any support\nrequest (signed, audited, refused when the user switched remote support off) and the answer is posted back.\nAn /exitall request lives 2 minutes, not 10: an emergency exit must not fire long after it was asked.\n\nOne poller per bot: this process reads the bot's updates (getUpdates with an offset). No app polls this bot.\nMONSRV_NO_TGCMD=1 turns the poller off (tests).\n\"\"\"\nfrom __future__ import annotations\n\nimport json\nimport os\nimport re\nimport secrets\nimport threading\nimport time\nimport urllib.request\nfrom typing import Any, Callable, Dict, List, Optional, Tuple\n\nimport auth\nimport relay\nimport store\nimport support\n\nCONFIRM_S = 60\nMSG_MAX_AGE_S = 120          # a command older than this (a backlog after a restart) is ignored\nWATCH_S = 150                # how long to wait for the machine's answer\nFLAT_WATCH_S = 180           # after an exit-all: how long to watch the machine's report for flat\nCODE_TTL_S = 600\nKILL_AGE_S = 120             # an exit-all request expires after 2 minutes\nACTIONS = {\"pause\": \"pause new entries on\", \"resume\": \"resume new entries on\", \"exitall\": \"EXIT ALL live positions on\"}\nHELP = (\"<b>Fleet commands</b>\\n\"\n        \"/status — every machine\\n/status <i>machine</i> — its strategies\\n\"\n        \"/pause <i>machine</i> — no new entries (open positions keep their exits)\\n\"\n        \"/resume <i>machine</i> — new entries again\\n\"\n        \"/exitall <i>machine</i> — KILL every LIVE strategy: close all, verify flat, switch to PAPER\\n\"\n        \"A machine is named by a unique part of its portal name, e.g. <code>/status vps</code>.\")\n\nSCHEMA = \"\"\"\nCREATE TABLE IF NOT EXISTS tg_links (tg_user_id TEXT PRIMARY KEY, username TEXT NOT NULL, tg_name TEXT,\n  linked REAL NOT NULL);\nCREATE TABLE IF NOT EXISTS tg_link_codes (code TEXT PRIMARY KEY, username TEXT NOT NULL, exp REAL NOT NULL);\n\"\"\"\n\n_pending: Dict[str, Dict[str, Any]] = {}\n_lock = threading.Lock()\n_me: Dict[str, Any] = {}\n_started = [False]\n\n\ndef init() -> None:\n    with store.conn() as c:\n        c.executescript(SCHEMA)\n\n\n# ── Telegram ─────────────────────────────────────────────────────────\ndef _api(token: str, method: str, params: Optional[dict] = None, timeout: float = 10) -> Tuple[bool, Any]:\n    \"\"\"(ok, result or description). Never raises; never logs the token.\"\"\"\n    try:\n        body = json.dumps(params or {}).encode()\n        req = urllib.request.Request(f\"https://api.telegram.org/bot{token}/{method}\", data=body,\n                                     headers={\"Content-Type\": \"application/json\"})\n        with urllib.request.urlopen(req, timeout=timeout) as r:\n            js = json.loads(r.read().decode() or \"{}\")\n    except Exception as e:\n        try:\n            js = json.loads(e.read().decode())   # an HTTPError carries Telegram's answer\n        except Exception:\n            return False, type(e).__name__\n    return (True, js.get(\"result\")) if js.get(\"ok\") else (False, str(js.get(\"description\") or \"refused\")[:200])\n\n\ndef _say(token: str, chat: str, text: str, reply_to: Optional[int] = None, buttons=None) -> Optional[int]:\n    p: Dict[str, Any] = {\"chat_id\": chat, \"text\": text[:4000], \"parse_mode\": \"HTML\", \"disable_web_page_preview\": True}\n    if reply_to:\n        p[\"reply_to_message_id\"] = reply_to\n        p[\"allow_sending_without_reply\"] = True\n    if buttons:\n        p[\"reply_markup\"] = {\"inline_keyboard\": buttons}\n    ok, res = _api(token, \"sendMessage\", p)\n    return int(res.get(\"message_id\")) if ok and isinstance(res, dict) and res.get(\"message_id\") else None\n\n\ndef _esc(s: Any) -> str:\n    return str(s if s is not None else \"\").replace(\"&\", \"&amp;\").replace(\"<\", \"&lt;\").replace(\">\", \"&gt;\")\n\n\n# ── who may command ─────────────────────────────────────────────────\ndef new_link_code(username: str, now: Optional[float] = None) -> str:\n    now = time.time() if now is None else now\n    code = f\"{secrets.randbelow(10**8):08d}\"\n    with store.conn() as c:\n        c.execute(\"DELETE FROM tg_link_codes WHERE username=? OR exp<?\", (username, now))\n        c.execute(\"INSERT INTO tg_link_codes (code, username, exp) VALUES (?,?,?)\", (code, username, now + CODE_TTL_S))\n    return code\n\n\ndef links_for(username: str) -> List[Dict[str, Any]]:\n    with store.conn() as c:\n        return [dict(r) for r in c.execute(\"SELECT tg_user_id, tg_name, linked FROM tg_links WHERE username=?\"\n                                           \" ORDER BY linked\", (username,)).fetchall()]\n\n\ndef unlink(username: str, tg_user_id: str) -> bool:\n    with store.conn() as c:\n        return c.execute(\"DELETE FROM tg_links WHERE username=? AND tg_user_id=?\",\n                         (username, str(tg_user_id)[:20])).rowcount > 0\n\n\ndef _link(code: str, tg_user: Dict[str, Any], now: float) -> Optional[str]:\n    code = re.sub(r\"\\D\", \"\", code or \"\")\n    if len(code) != 8:\n        return None\n    with store.conn() as c:\n        r = c.execute(\"SELECT username FROM tg_link_codes WHERE code=? AND exp>=?\", (code, now)).fetchone()\n        if r is None:\n            return None\n        c.execute(\"DELETE FROM tg_link_codes WHERE code=?\", (code,))\n        name = \" \".join(str(tg_user.get(k) or \"\") for k in (\"first_name\", \"last_name\")).strip() \\\n            or str(tg_user.get(\"username\") or \"\")\n        c.execute(\"INSERT INTO tg_links (tg_user_id, username, tg_name, linked) VALUES (?,?,?,?)\"\n                  \" ON CONFLICT(tg_user_id) DO UPDATE SET username=excluded.username, tg_name=excluded.tg_name,\"\n                  \" linked=excluded.linked\", (str(tg_user[\"id\"]), r[\"username\"], name[:60], now))\n    return r[\"username\"]\n\n\ndef admin_for(tg_user_id: Any) -> Optional[str]:\n    \"\"\"The portal admin this Telegram account is linked to, while that admin is enabled.\"\"\"\n    with store.conn() as c:\n        r = c.execute(\"SELECT username FROM tg_links WHERE tg_user_id=?\", (str(tg_user_id),)).fetchone()\n    if r is None:\n        return None\n    u = auth.get_user(r[\"username\"])\n    return u[\"username\"] if u and not u[\"disabled\"] and u[\"role\"] == \"admin\" else None\n\n\n# ── machines ─────────────────────────────────────────────────────────\ndef find_machine(word: str) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:\n    \"\"\"(the one machine, []) or (None, the candidates).\"\"\"\n    devs = [d for d in store.devices() if d.get(\"membership\", \"in\") == \"in\" and d.get(\"last_seen\")]\n    w = \" \".join(str(word or \"\").lower().replace(\"-\", \" \").replace(\"_\", \" \").split())\n    if not w:\n        return None, devs\n    exact = [d for d in devs if str(d.get(\"label\") or \"\").lower() == w or str(d[\"key\"]).lower() == w]\n    if len(exact) == 1:\n        return exact[0], []\n    parts = w.split()\n    hits = [d for d in devs if all(p in str(d.get(\"label\") or \"\").lower() for p in parts)]\n    return (hits[0], []) if len(hits) == 1 else (None, hits or devs)\n\n\ndef _money(v: Any) -> str:\n    try:\n        x = float(v)\n    except Exception:\n        return \"–\"\n    return (\"−\" if x < 0 else \"\") + f\"₹{abs(x):,.0f}\"\n\n\ndef _ago(ts: Any, now: float) -> str:\n    try:\n        s = now - float(ts)\n    except Exception:\n        return \"never\"\n    return f\"{int(s)}s ago\" if s < 120 else f\"{int(s // 60)} min ago\" if s < 7200 else f\"{int(s // 3600)} h ago\"\n\n\ndef status_text(word: str, now: Optional[float] = None) -> str:\n    now = time.time() if now is None else now\n    snaps = store.snapshots()\n    if not word:\n        lines = [\"<b>Fleet</b>\"]\n        for d in sorted(store.devices(), key=lambda d: str(d.get(\"label\") or \"\").lower()):\n            if d.get(\"membership\", \"in\") != \"in\" or not d.get(\"last_seen\"):\n                continue\n            s = (snaps.get(d[\"key\"]) or {}).get(\"data\") or {}\n            rows = s.get(\"rows\") or []\n            t = s.get(\"totals\") or {}\n            live = [str(r.get(\"codename\") or r.get(\"id\")) for r in rows if r.get(\"mode\") == \"LIVE\"]\n            lines.append(f\"• <b>{_esc(d.get('label'))}</b> · seen {_ago(d.get('last_seen'), now)} · \"\n                         f\"{int(t.get('open_legs') or 0)} open legs · net today {_money(t.get('net', 0))}\"\n                         + (f\" · LIVE: {_esc(', '.join(live))}\" if live else \"\"))\n        return \"\\n\".join(lines) if len(lines) > 1 else \"No machine in the fleet has reported yet.\"\n    d, cands = find_machine(word)\n    if d is None:\n        return _which(word, cands)\n    s = (snaps.get(d[\"key\"]) or {}).get(\"data\") or {}\n    t = s.get(\"totals\") or {}\n    lines = [f\"<b>{_esc(d.get('label'))}</b> · v{_esc(d.get('app_version'))} · seen {_ago(d.get('last_seen'), now)}\"\n             + (\" · Kite logged in\" if (s.get(\"broker\") or {}).get(\"logged_in\") else \" · Kite NOT logged in\"),\n             f\"Today: net {_money(t.get('net', 0))} (realised {_money(t.get('realised', 0))}, open \"\n             f\"{_money(t.get('unrealised', 0))}) · {int(t.get('open_legs') or 0)} open legs\"]\n    for r in s.get(\"rows\") or []:\n        lines.append(f\"• {_esc(r.get('codename') or r.get('id'))} ({_esc(r.get('id'))}) {_esc(r.get('mode'))} · \"\n                     f\"{_esc(str(r.get('state') or '').lower())} · {int(r.get('open_legs') or 0)} open · \"\n                     f\"net {_money(r.get('net', 0))}\")\n    if not s.get(\"rows\"):\n        lines.append(\"No strategy has traded today.\")\n    return \"\\n\".join(lines)\n\n\ndef _which(word: str, cands: List[Dict[str, Any]]) -> str:\n    names = \", \".join(_esc(c.get(\"label\")) for c in cands[:12]) or \"none\"\n    return (f\"Which machine? “{_esc(word)}” matches {'several' if word else 'nothing given'}: {names}\"\n            if word and len(cands) > 1 else f\"No machine matches “{_esc(word)}”. Machines: {names}\")\n\n\n# ── updates ──────────────────────────────────────────────────────────\ndef _targets(cfg: Dict[str, Any]) -> List[str]:\n    return [str(t.get(\"chat_id\")) for t in cfg.get(\"targets\") or []]\n\n\ndef handle_update(u: Dict[str, Any], cfg: Dict[str, Any], now: Optional[float] = None,\n                  spawn: Callable[..., Any] = None) -> Optional[str]:\n    \"\"\"One Telegram update. Returns what it did (tests read it). Never raises.\"\"\"\n    now = time.time() if now is None else now\n    spawn = spawn or (lambda f, *a: threading.Thread(target=f, args=a, daemon=True).start())\n    token = cfg.get(\"bot_token\") or \"\"\n    try:\n        if isinstance(u.get(\"callback_query\"), dict):\n            return _on_button(u[\"callback_query\"], token, now, spawn)\n        m = u.get(\"message\") if isinstance(u.get(\"message\"), dict) else None\n        if not m or not isinstance(m.get(\"text\"), str) or not m[\"text\"].startswith(\"/\"):\n            return None\n        chat = str((m.get(\"chat\") or {}).get(\"id\"))\n        if chat not in _targets(cfg):\n            return \"ignored: not an alert chat\"\n        if now - float(m.get(\"date\") or 0) > MSG_MAX_AGE_S:\n            return \"ignored: old\"\n        words = m[\"text\"].split()\n        cmd, _, at = words[0][1:].partition(\"@\")\n        if at and _me.get(\"username\") and at.lower() != str(_me[\"username\"]).lower():\n            return \"ignored: another bot\"\n        cmd, arg = cmd.lower(), \" \".join(words[1:])[:60]\n        frm = m.get(\"from\") or {}\n        mid = m.get(\"message_id\")\n        if cmd == \"link\":\n            who = _link(arg, frm, now) if frm.get(\"id\") else None\n            _say(token, chat, f\"✅ Linked to portal admin <b>{_esc(who)}</b>.\" if who else\n                 \"✗ That code is wrong or expired. Get a new one on the portal: any machine → Support → Actions.\", mid)\n            if who:\n                store.audit(who, \"telegram_link\", f\"{frm.get('id')} {frm.get('username') or ''}\"[:120], \"telegram\")\n            return f\"link {'ok' if who else 'refused'}\"\n        if cmd not in (\"status\", \"pause\", \"resume\", \"exitall\", \"help\", \"start\"):\n            return None\n        who = admin_for(frm.get(\"id\"))\n        if not who:\n            _say(token, chat, \"✗ Not linked. A portal admin gets a code on any machine → Support → Actions \"\n                 \"(Telegram commands) and sends <code>/link CODE</code> here.\", mid)\n            return \"refused: not linked\"\n        if cmd in (\"help\", \"start\"):\n            _say(token, chat, HELP, mid)\n            return \"help\"\n        if cmd == \"status\":\n            _say(token, chat, status_text(arg, now), mid)\n            store.audit(who, \"telegram_status\", arg or \"fleet\", \"telegram\")\n            return \"status\"\n        d, cands = find_machine(arg)\n        if d is None:\n            _say(token, chat, _which(arg, cands) + f\"\\nUsage: /{cmd} <i>machine</i>\", mid)\n            return \"refused: machine\"\n        nonce = secrets.token_urlsafe(9)\n        with _lock:\n            for k in [k for k, p in _pending.items() if p[\"exp\"] < now]:\n                _pending.pop(k, None)\n            _pending[nonce] = {\"cmd\": cmd, \"key\": d[\"key\"], \"label\": d.get(\"label\"), \"tg\": str(frm.get(\"id\")),\n                               \"who\": who, \"chat\": chat, \"exp\": now + CONFIRM_S, \"mid\": mid}\n        warn = (\"\\nEvery LIVE strategy on it is KILLed: all its positions closed at market, GTTs cancelled, \"\n                \"checked flat, then switched to PAPER.\" if cmd == \"exitall\" else\n                \"\\nOpen positions keep their stops and exits.\" if cmd == \"pause\" else \"\")\n        _say(token, chat, f\"{'🛑' if cmd == 'exitall' else '⏸' if cmd == 'pause' else '▶️'} \"\n             f\"<b>{_esc(who)}</b>: {ACTIONS[cmd]} <b>{_esc(d.get('label'))}</b>?{warn}\\n\"\n             f\"Only you can answer, within {CONFIRM_S} s.\", mid,\n             buttons=[[{\"text\": \"✅ Yes, \" + (\"exit all\" if cmd == \"exitall\" else cmd), \"callback_data\": f\"tgc:{nonce}:y\"},\n                       {\"text\": \"Cancel\", \"callback_data\": f\"tgc:{nonce}:n\"}]])\n        return f\"asked {cmd}\"\n    except Exception as e:\n        print(f\"[TGCMD] update failed: {type(e).__name__}: {str(e)[:200]}\")\n        return \"error\"\n\n\ndef _on_button(q: Dict[str, Any], token: str, now: float, spawn) -> str:\n    data = str(q.get(\"data\") or \"\")\n    qid = q.get(\"id\")\n    msg = q.get(\"message\") or {}\n    chat, mid = str((msg.get(\"chat\") or {}).get(\"id\")), msg.get(\"message_id\")\n    if not data.startswith(\"tgc:\"):\n        return \"ignored: button\"\n    _, nonce, yn = (data.split(\":\") + [\"\", \"\"])[:3]\n    with _lock:\n        p = _pending.get(nonce)\n        if p and str((q.get(\"from\") or {}).get(\"id\")) != p[\"tg\"]:\n            _api(token, \"answerCallbackQuery\", {\"callback_query_id\": qid, \"text\": f\"Only {p['who']} can answer this.\"})\n            return \"refused: not the asker\"\n        p = _pending.pop(nonce, None)\n    if not p or p[\"exp\"] < now:\n        _api(token, \"answerCallbackQuery\", {\"callback_query_id\": qid, \"text\": \"Expired — send the command again.\"})\n        _api(token, \"editMessageReplyMarkup\", {\"chat_id\": chat, \"message_id\": mid, \"reply_markup\": {\"inline_keyboard\": []}})\n        return \"refused: expired\"\n    if admin_for((q.get(\"from\") or {}).get(\"id\")) != p[\"who\"]:\n        _api(token, \"answerCallbackQuery\", {\"callback_query_id\": qid, \"text\": \"Your link to the portal is gone.\"})\n        return \"refused: not linked\"\n    _api(token, \"answerCallbackQuery\", {\"callback_query_id\": qid})\n    if yn != \"y\":\n        _api(token, \"editMessageText\", {\"chat_id\": chat, \"message_id\": mid, \"parse_mode\": \"HTML\",\n                                         \"text\": f\"Cancelled: {ACTIONS[p['cmd']]} <b>{_esc(p['label'])}</b>.\"})\n        return \"cancelled\"\n    kind, args = ((\"kill\", {\"confirm\": True}) if p[\"cmd\"] == \"exitall\" else\n                  (\"set\", {\"path\": \"global.trade_on\", \"value\": p[\"cmd\"] == \"resume\"}))\n    row = support.create(p[\"key\"], kind, args, p[\"who\"], via=\"telegram\", now=now)\n    if kind == \"kill\":\n        with store.conn() as c:\n            c.execute(\"UPDATE support_requests SET exp=? WHERE id=?\", (now + KILL_AGE_S, row[\"id\"]))\n    store.audit(p[\"who\"], f\"telegram_{p['cmd']}\", f\"{p['key']} {row['summary']} (via Telegram)\", \"telegram\")\n    _api(token, \"editMessageText\", {\"chat_id\": chat, \"message_id\": mid, \"parse_mode\": \"HTML\",\n                                     \"text\": f\"⏳ <b>{_esc(p['who'])}</b>: {ACTIONS[p['cmd']]} <b>{_esc(p['label'])}</b> \"\n                                             \"— sent, waiting for the machine…\"})\n    spawn(_follow, token, chat, mid, p, row[\"id\"])\n    return f\"sent {p['cmd']}\"\n\n\ndef result_text(p: Dict[str, Any], r: Optional[Dict[str, Any]]) -> str:\n    lab = _esc(p[\"label\"])\n    if r is None or r.get(\"status\") == \"expired\" or not r.get(\"result\"):\n        return (f\"⚠️ <b>{lab}</b> did not pick the request up in time (offline or asleep?). Nothing was done there. \"\n                + (\"Exit in the app or the Kite app.\" if p[\"cmd\"] == \"exitall\" else \"\"))\n    res = r[\"result\"]\n    if not res.get(\"ok\"):\n        err = str(res.get(\"error\") or \"refused\")\n        if \"unknown kind\" in err and p[\"cmd\"] == \"exitall\":\n            err = \"this machine's app is too old for /exitall (needs the release after v12.0.72)\"\n        return f\"✗ <b>{lab}</b> refused: {_esc(err[:300])}\"\n    d = res.get(\"data\") or {}\n    if p[\"cmd\"] in (\"pause\", \"resume\"):\n        return (f\"{'⏸' if p['cmd'] == 'pause' else '▶️'} <b>{lab}</b>: Trading on {_esc(d.get('before'))} → \"\n                f\"{_esc(d.get('after'))}. \" + (\"No new entries; open positions keep their exits.\" if p[\"cmd\"] == \"pause\"\n                                                 else \"New entries allowed again.\"))\n    started = d.get(\"started\") or []\n    if not started:\n        return f\"✓ <b>{lab}</b>: nothing LIVE to exit\" + (f\" ({_esc(d.get('note'))})\" if d.get(\"note\") else \"\") + \".\"\n    return (f\"🛑 <b>{lab}</b>: KILL started for {_esc(', '.join(started))} \"\n            f\"({int(d.get('open_live_legs') or 0)} LIVE legs open). I'll say when it reports flat.\")\n\n\ndef _follow(token: str, chat: str, mid: Any, p: Dict[str, Any], rid: str,\n            sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time) -> None:\n    t0 = clock()\n    r = None\n    while clock() - t0 < WATCH_S:\n        r = support.get(rid)\n        if r and (r.get(\"result\") or r.get(\"status\") == \"expired\"):\n            break\n        sleep(2)\n    _say(token, chat, result_text(p, r), mid)\n    if p[\"cmd\"] != \"exitall\" or not r or not (r.get(\"result\") or {}).get(\"ok\") \\\n            or not ((r[\"result\"].get(\"data\") or {}).get(\"started\")):\n        return\n    t1 = clock()\n    legs = None\n    while clock() - t1 < FLAT_WATCH_S:\n        sleep(5)\n        s = (store.snapshots().get(p[\"key\"]) or {})\n        if float(s.get(\"ts\") or 0) > t1:\n            legs = int(((s.get(\"data\") or {}).get(\"totals\") or {}).get(\"open_legs\") or 0)\n            if legs == 0:\n                break\n    _say(token, chat, f\"✅ <b>{_esc(p['label'])}</b> reports flat: 0 open legs.\" if legs == 0 else\n         f\"⚠️ <b>{_esc(p['label'])}</b> still reports {legs if legs is not None else 'unknown'} open legs after \"\n         f\"{FLAT_WATCH_S // 60} min — check the app and Kite now.\", mid)\n\n\n# ── the poller ───────────────────────────────────────────────────────\ndef _loop() -> None:\n    offset: Optional[int] = None\n    warned = \"\"\n    while True:\n        cfg = relay.config()\n        token = cfg.get(\"bot_token\") or \"\"\n        if not token or not cfg.get(\"targets\"):\n            time.sleep(60)\n            continue\n        if not _me:\n            ok, me = _api(token, \"getMe\")\n            if ok and isinstance(me, dict):\n                _me.update(me)\n        p: Dict[str, Any] = {\"timeout\": 25, \"allowed_updates\": [\"message\", \"callback_query\"]}\n        if offset is not None:\n            p[\"offset\"] = offset\n        ok, res = _api(token, \"getUpdates\", p, timeout=35)\n        if not ok:\n            if res != warned:\n                print(f\"[TGCMD] getUpdates refused: {res}\")\n                warned = res\n            time.sleep(60 if (\"webhook\" in str(res).lower() or \"conflict\" in str(res).lower()) else 5)\n            continue\n        warned = \"\"\n        for u in res or []:\n            offset = int(u.get(\"update_id\", 0)) + 1\n            out = handle_update(u, cfg)\n            if out and not out.startswith(\"ignored\"):\n                print(f\"[TGCMD] {out}\")\n\n\ndef start() -> None:\n    if _started[0] or os.environ.get(\"MONSRV_NO_TGCMD\") == \"1\" or os.environ.get(\"MONSRV_NO_WATCHER\") == \"1\":\n        return\n    _started[0] = True\n    threading.Thread(target=_loop, name=\"tg-commands\", daemon=True).start()\n",
 "monitor_server/test_tg_commands.py": "# monitor_server/test_tg_commands.py — ── TG_COMMANDS_20261215 ── (TD-236) TC-TGCMD-0001..0011\n# Telegram commands in the admins' group: /link, /status, /pause, /resume, /exitall with a confirm button, sent to\n# the machine through the support door. Fake Telegram (no network), throw-away databases.\n#   python3 monitor_server/test_tg_commands.py\nimport json\nimport os\nimport re\nimport sqlite3\nimport sys\nimport tempfile\nimport time\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nTMP = Path(tempfile.mkdtemp(prefix=\"tgcmd_\"))\n(TMP / \"secrets\").mkdir()\nos.environ.update(MONSRV_DB=str(TMP / \"monitor.db\"), MONSRV_LICENSE_DB=str(TMP / \"licenses.db\"),\n                  MONSRV_SECRETS_DIR=str(TMP / \"secrets\"), MONSRV_LICENSE_TELEGRAM=str(TMP / \"tg.json\"),\n                  MONSRV_INSECURE_COOKIE=\"1\", MONSRV_NO_WATCHER=\"1\", MONSRV_LATEST_URLS=\"\", MONSRV_NEW_MACHINES=\"auto\")\n(TMP / \"secrets\" / \"monitor.json\").write_text(json.dumps({\"bot_token\": \"1:FAKE\", \"telegram_targets\": [{\"chat_id\": \"-100777\"}]}))\nsys.path.insert(0, str(HERE))\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)\")\n    c.execute(\"INSERT INTO licenses VALUES ('SCLP-RAVI-AAAA-BBBB', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)\")\n    c.execute(\"INSERT INTO licenses VALUES ('SCLP-RAVI-CCCC-DDDD', 'Ravi Mac', 'STANDARD', 'HW-RAVI2', 0)\")\n\nimport socket       # noqa: E402\nimport threading    # noqa: E402\nimport httpx        # noqa: E402\nimport uvicorn      # noqa: E402\nimport auth          # noqa: E402\nimport relay         # noqa: E402\nimport server        # noqa: E402\nimport store         # noqa: E402\nimport support       # noqa: E402\nimport tg_commands as T   # noqa: E402\n\nrelay._ensure_worker = lambda: None\nRESULTS = []\n\n\ndef check(tc, ok, what, extra=\"\"):\n    RESULTS.append(bool(ok))\n    print((\"  PASS\" if ok else \"  FAIL\") + f\"  {tc} {what}\" + (\"\" if ok else f\"  [{str(extra)[:500]}]\"))\n\n\nCALLS = []\n\n\ndef fake_api(token, method, params=None, timeout=10):\n    CALLS.append((method, params or {}))\n    if method == \"sendMessage\":\n        return True, {\"message_id\": 500 + len(CALLS)}\n    return True, True\n\n\nT._api = fake_api\nT._me.update({\"username\": \"ScalpTerminalBot\"})\n_s = socket.socket(); _s.bind((\"127.0.0.1\", 0)); PORT = _s.getsockname()[1]; _s.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=PORT, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\nweb = httpx.Client(base_url=f\"http://127.0.0.1:{PORT}\", timeout=10, follow_redirects=False)\nnow = time.time()\nfor key, mid in ((\"SCLP-RAVI-AAAA-BBBB\", \"HW-RAVI\"), (\"SCLP-RAVI-CCCC-DDDD\", \"HW-RAVI2\")):\n    web.post(\"/api/v1/ingest\", json={\"key\": key, \"machine_id\": mid, \"app_version\": \"12.0.73\", \"epoch\": \"E1\", \"events\": []})\nwith store.conn() as c:\n    c.execute(\"INSERT OR REPLACE INTO snapshot (device_key, ts, data) VALUES (?,?,?)\",\n              (\"SCLP-RAVI-AAAA-BBBB\", now, json.dumps({\"broker\": {\"logged_in\": True}, \"totals\": {\"net\": -1234.5, \"realised\": -2000,\n               \"unrealised\": 765.5, \"open_legs\": 3}, \"rows\": [{\"id\": \"IC_V4\", \"codename\": \"Icefield\", \"mode\": \"LIVE\", \"state\": \"OPEN\",\n               \"open_legs\": 3, \"net\": -1234.5}]})))\nADMIN_SEC = auth.add_user(\"anbu\", \"admin-pass-12345\", \"admin\")\nauth.add_user(\"viewer1\", \"viewer-pass-12345\", \"viewer\")\nCFG = relay.config()\nANBU = {\"id\": 111, \"first_name\": \"Anbu\"}\nSTRANGER = {\"id\": 222, \"first_name\": \"Someone\"}\n_u = [0]\n\n\ndef msg(text, frm=ANBU, chat=\"-100777\", age=0):\n    _u[0] += 1\n    return {\"update_id\": _u[0], \"message\": {\"message_id\": 900 + _u[0], \"date\": int(time.time() - age), \"text\": text,\n                                             \"chat\": {\"id\": int(chat)}, \"from\": frm}}\n\n\ndef press(data, frm=ANBU):\n    _u[0] += 1\n    return {\"update_id\": _u[0], \"callback_query\": {\"id\": f\"cb{_u[0]}\", \"data\": data, \"from\": frm,\n                                                    \"message\": {\"message_id\": 77, \"chat\": {\"id\": -100777}}}}\n\n\ndef said():\n    return [p.get(\"text\", \"\") for m, p in CALLS if m in (\"sendMessage\", \"editMessageText\")]\n\n\nSPAWNED = []\nspawn = lambda f, *a: SPAWNED.append((f, a))   # noqa: E731\n\n# ── TC-TGCMD-0001 not linked → refused; outside the alert chat or old → ignored\nCALLS.clear()\nr1 = T.handle_update(msg(\"/status\"), CFG, spawn=spawn)\nr2 = T.handle_update(msg(\"/exitall vps\", chat=\"-100999\"), CFG, spawn=spawn)\nr3 = T.handle_update(msg(\"/status\", age=600), CFG, spawn=spawn)\nr4 = T.handle_update(msg(\"/status@OtherBot\"), CFG, spawn=spawn)\nok = (r1 == \"refused: not linked\" and \"Not linked\" in said()[0] and r2 == \"ignored: not an alert chat\"\n      and r3 == \"ignored: old\" and r4 == \"ignored: another bot\" and len(said()) == 1)\ncheck(\"TC-TGCMD-0001\", ok, \"a command from a Telegram account not linked to a portal admin is refused with how to link; \"\n      \"commands outside the alert chats, older than 2 minutes or addressed to another bot are ignored\", (r1, r2, r3, r4, said()))\n\n# ── TC-TGCMD-0002 linking: the portal gives a code; /link binds; a wrong or used code fails; a viewer cannot link to commands\ncode = T.new_link_code(\"anbu\")\nCALLS.clear()\nbad = T.handle_update(msg(\"/link 00000000\"), CFG, spawn=spawn)\ngood = T.handle_update(msg(f\"/link {code}\"), CFG, spawn=spawn)\nagain = T.handle_update(msg(f\"/link {code}\", frm=STRANGER), CFG, spawn=spawn)\nvcode = T.new_link_code(\"viewer1\")\nT.handle_update(msg(f\"/link {vcode}\", frm={\"id\": 333, \"first_name\": \"V\"}), CFG, spawn=spawn)\nvstat = T.handle_update(msg(\"/status\", frm={\"id\": 333, \"first_name\": \"V\"}), CFG, spawn=spawn)\nok = (bad == \"link refused\" and good == \"link ok\" and again == \"link refused\" and T.admin_for(111) == \"anbu\"\n      and T.admin_for(222) is None and vstat == \"refused: not linked\" and \"Linked to portal admin <b>anbu</b>\" in \"\\n\".join(said()))\ncheck(\"TC-TGCMD-0002\", ok, \"/link with the portal's one-time code ties the Telegram account to that admin; a wrong or used code \"\n      \"is refused; an account linked to a viewer is not obeyed\", (bad, good, again, vstat))\n\n# ── TC-TGCMD-0003 /status\nCALLS.clear()\nT.handle_update(msg(\"/status\"), CFG, spawn=spawn)\nT.handle_update(msg(\"/status vps\"), CFG, spawn=spawn)\nT.handle_update(msg(\"/status ravi\"), CFG, spawn=spawn)\ns = said()\nok = (len(s) == 3 and \"Ravi VPS\" in s[0] and \"Ravi Mac\" in s[0] and \"3 open legs\" in s[0] and \"LIVE: Icefield\" in s[0]\n      and \"−₹1,234\" in s[0] and \"Icefield (IC_V4) LIVE\" in s[1] and \"Kite logged in\" in s[1] and \"Which machine?\" in s[2])\ncheck(\"TC-TGCMD-0003\", ok, \"/status lists every machine (seen, open legs, net today, LIVE strategies); /status <machine> its \"\n      \"strategies; an ambiguous name asks which machine\", s)\n\n# ── TC-TGCMD-0004 /pause asks with buttons; only the asker can press; Yes sends set global.trade_on off\nCALLS.clear()\nT.handle_update(msg(\"/pause vps\"), CFG, spawn=spawn)\nask_p = [p for m, p in CALLS if m == \"sendMessage\"][-1]\nbtns = ask_p[\"reply_markup\"][\"inline_keyboard\"][0]\nnonce = btns[0][\"callback_data\"].split(\":\")[1]\nother = T.handle_update(press(btns[0][\"callback_data\"], frm=STRANGER), CFG, spawn=spawn)\nSPAWNED.clear()\nyes = T.handle_update(press(btns[0][\"callback_data\"]), CFG, spawn=spawn)\nreqs = support.listing(\"SCLP-RAVI-AAAA-BBBB\", None, limit=5)\nok = (\"pause new entries on <b>Ravi VPS</b>\" in ask_p[\"text\"] and \"keep their stops\" in ask_p[\"text\"]\n      and other == \"refused: not the asker\" and yes == \"sent pause\" and len(reqs) == 1\n      and reqs[0][\"kind\"] == \"set\" and reqs[0][\"args\"] == {\"path\": \"global.trade_on\", \"value\": False}\n      and reqs[0][\"via\"] == \"telegram\" and reqs[0][\"by\"] == \"anbu\" and len(SPAWNED) == 1)\ncheck(\"TC-TGCMD-0004\", ok, \"/pause <machine> asks first with Yes / Cancel; another member's press is refused; Yes queues \"\n      \"'set global.trade_on = off' for that machine as the linked admin, via telegram\", (ask_p.get(\"text\"), other, yes, reqs[:1]))\n\n# ── TC-TGCMD-0005 the answer is posted back\nf, a = SPAWNED[0]\nrid = a[4]\nsupport.store_results(\"SCLP-RAVI-AAAA-BBBB\", [{\"id\": rid, \"ok\": True, \"kind\": \"set\", \"ts\": time.time(),\n                                                \"data\": {\"setting\": \"global.trade_on\", \"before\": True, \"after\": False}}])\nCALLS.clear()\nf(*a, sleep=lambda s: None)\nok = said() and \"Trading on True → False\" in said()[-1] and \"open positions keep their exits\" in said()[-1]\ncheck(\"TC-TGCMD-0005\", ok, \"the machine's answer is posted back under the command: 'Trading on True → False'\", said())\n\n# ── TC-TGCMD-0006 Cancel and expiry\nCALLS.clear()\nT.handle_update(msg(\"/resume vps\"), CFG, spawn=spawn)\ncb = [p for m, p in CALLS if m == \"sendMessage\"][-1][\"reply_markup\"][\"inline_keyboard\"][0]\ncancel = T.handle_update(press(cb[1][\"callback_data\"]), CFG, spawn=spawn)\nT.handle_update(msg(\"/resume vps\"), CFG, spawn=spawn)\ncb2 = [p for m, p in CALLS if m == \"sendMessage\"][-1][\"reply_markup\"][\"inline_keyboard\"][0]\nlate = T.handle_update(press(cb2[0][\"callback_data\"]), CFG, now=time.time() + 61, spawn=spawn)\nn_req = len(support.listing(\"SCLP-RAVI-AAAA-BBBB\", None, limit=10))\nok = cancel == \"cancelled\" and late == \"refused: expired\" and n_req == 1\ncheck(\"TC-TGCMD-0006\", ok, \"Cancel sends nothing; a Yes pressed after 60 s is refused as expired and sends nothing\", (cancel, late, n_req))\n\n# ── TC-TGCMD-0007 /exitall: the warning, a 'kill' request that lives 2 minutes, flat watch\nCALLS.clear()\nSPAWNED.clear()\nT.handle_update(msg(\"/exitall vps\"), CFG, spawn=spawn)\nask_x = [p for m, p in CALLS if m == \"sendMessage\"][-1]\nT.handle_update(press(ask_x[\"reply_markup\"][\"inline_keyboard\"][0][0][\"callback_data\"]), CFG, spawn=spawn)\nkr = [r for r in support.listing(\"SCLP-RAVI-AAAA-BBBB\", [\"kill\"], limit=5)]\nf, a = SPAWNED[0]\nsupport.store_results(\"SCLP-RAVI-AAAA-BBBB\", [{\"id\": kr[0][\"id\"], \"ok\": True, \"kind\": \"kill\", \"ts\": time.time(),\n                                                \"data\": {\"started\": [\"IC_V4\"], \"open_live_legs\": 3}}])\nwith store.conn() as c:\n    c.execute(\"UPDATE snapshot SET ts=?, data=? WHERE device_key=?\", (time.time() + 5, json.dumps({\"totals\": {\"open_legs\": 0}, \"rows\": []}),\n                                                                      \"SCLP-RAVI-AAAA-BBBB\"))\nCALLS.clear()\nf(*a, sleep=lambda s: None)\nok = (\"EXIT ALL live positions on <b>Ravi VPS</b>\" in ask_x[\"text\"] and \"switched to PAPER\" in ask_x[\"text\"]\n      and len(kr) == 1 and kr[0][\"args\"] == {\"confirm\": True} and kr[0][\"exp\"] - kr[0][\"created\"] <= 121\n      and \"KILL started for IC_V4\" in said()[0] and \"reports flat\" in said()[-1])\ncheck(\"TC-TGCMD-0007\", ok, \"/exitall warns what KILL does, queues one confirmed 'kill' request that expires in 2 minutes, \"\n      \"posts 'KILL started for …' and then 'reports flat' once the machine's report shows 0 open legs\",\n      (ask_x.get(\"text\"), kr[:1], said()))\n\n# ── TC-TGCMD-0008 answers for an old app, an offline machine, nothing LIVE\np = {\"cmd\": \"exitall\", \"label\": \"Ravi VPS\"}\nt_old = T.result_text(p, {\"status\": \"done\", \"result\": {\"ok\": False, \"error\": \"unknown kind 'kill'\"}})\nt_off = T.result_text(p, {\"status\": \"expired\", \"result\": None})\nt_none = T.result_text(p, {\"status\": \"done\", \"result\": {\"ok\": True, \"data\": {\"started\": []}}})\nt_off2 = T.result_text(p, {\"status\": \"done\", \"result\": {\"ok\": False, \"error\": \"remote support is switched off on this machine\"}})\nok = (\"too old for /exitall\" in t_old and \"did not pick the request up\" in t_off and \"Kite app\" in t_off\n      and \"nothing LIVE to exit\" in t_none and \"remote support is switched off\" in t_off2)\ncheck(\"TC-TGCMD-0008\", ok, \"the answer says so when the machine's app is too old for /exitall, did not pick the request up \"\n      \"in time, had nothing LIVE, or has remote support switched off\", (t_old, t_off, t_none, t_off2))\n\n# ── TC-TGCMD-0009 the portal: link code (page does not live-refresh), linked list, unlink; kill refused for read-only tokens\nsess = auth.login(\"anbu\", \"admin-pass-12345\", auth.totp_at(ADMIN_SEC, int(time.time() // 30)), \"127.0.0.1\")\nok9 = False\nextra = \"\"\nif sess:\n    web.cookies.set(auth.COOKIE, sess[\"token\"])\n    csrf = auth.session(sess[\"token\"])[\"csrf\"]\n    pg = web.post(\"/machine/SCLP-RAVI-AAAA-BBBB/support/token\", data={\"csrf\": csrf, \"action\": \"tglink\"})\n    m = re.search(r'<div class=\"tok\">(\\d{8})</div>', pg.text)\n    actions = web.get(\"/machine/SCLP-RAVI-AAAA-BBBB/support?tab=actions\").text\n    un = web.post(\"/machine/SCLP-RAVI-AAAA-BBBB/support/token\", data={\"csrf\": csrf, \"action\": \"tgunlink\", \"tg_user_id\": \"111\"})\n    ro = support.new_token(\"anbu\", \"cloud\", scope=\"read\")\n    k_ro = web.post(\"/api/v1/support/SCLP-RAVI-AAAA-BBBB/ask\", headers={\"Authorization\": f\"Bearer {ro}\"},\n                    json={\"kind\": \"kill\", \"args\": {\"confirm\": True}})\n    ok9 = (m is not None and \"<main data-live\" not in pg.text and \"TELEGRAM COMMANDS\" in actions and \"Anbu\" in actions\n           and un.status_code == 303 and T.admin_for(111) is None and k_ro.status_code == 403)\n    extra = (bool(m), \"<main data-live\" in pg.text, \"TELEGRAM COMMANDS\" in actions, un.status_code, T.admin_for(111), k_ro.status_code)\ncheck(\"TC-TGCMD-0009\", ok9, \"Support → Actions: 'Get a link code' shows an 8-digit code on a page that does not live-refresh; \"\n      \"the box lists the linked Telegram account and Unlink removes it; a read-only token cannot ask for 'kill'\", extra)\n\n# ── TC-TGCMD-0010 kill requests: confirm required; the summary; the poller stays off in tests\ntry:\n    support.clean_args(\"kill\", {})\n    no_confirm = False\nexcept ValueError:\n    no_confirm = True\nok = (no_confirm and support.clean_args(\"kill\", {\"confirm\": True}) == {\"confirm\": True}\n      and support.summary(\"kill\", {\"confirm\": True}).startswith(\"exit all\") and T._started[0] is False)\ncheck(\"TC-TGCMD-0010\", ok, \"a 'kill' request needs confirm: true; it reads 'exit all (KILL)'; the Telegram poller does not \"\n      \"start in tests (MONSRV_NO_WATCHER)\", (no_confirm, T._started[0]))\n\n# ── TC-TGCMD-0011 the poller: getUpdates with the offset after each update; a refusal (e.g. another reader) backs off\nclass _Stop(Exception):\n    pass\n\n\nT.handle_update(msg(f\"/link {T.new_link_code('anbu')}\"), CFG, spawn=spawn)   # TC-0009 unlinked it\npolls = []\n_seq = [msg(\"/status\")]\n\n\ndef loop_api(token, method, params=None, timeout=10):\n    CALLS.append((method, params or {}))\n    if method == \"getUpdates\":\n        polls.append(dict(params or {}))\n        if len(polls) == 1:\n            return True, list(_seq)\n        if len(polls) == 2:\n            return False, \"Conflict: terminated by other getUpdates request\"\n        raise _Stop()\n    if method == \"sendMessage\":\n        return True, {\"message_id\": 1}\n    return True, {\"username\": \"ScalpTerminalBot\"}\n\n\nnaps = []\n_keep_loop = (T._api, T.time.sleep)\nT._api = loop_api\nT.time.sleep = lambda s: naps.append(s)\nCALLS.clear()\ntry:\n    T._loop()\nexcept _Stop:\n    pass\nT._api, T.time.sleep = _keep_loop\nok = (len(polls) == 3 and \"offset\" not in polls[0] and polls[1].get(\"offset\") == _seq[0][\"update_id\"] + 1\n      and polls[2].get(\"offset\") == _seq[0][\"update_id\"] + 1 and polls[0][\"timeout\"] == 25\n      and polls[0][\"allowed_updates\"] == [\"message\", \"callback_query\"]\n      and any(m == \"sendMessage\" and \"Fleet\" in p.get(\"text\", \"\") for m, p in CALLS) and 60 in naps)\ncheck(\"TC-TGCMD-0011\", ok, \"the poller long-polls getUpdates (25 s, messages and button presses only), confirms each update \"\n      \"with the next offset, answers the command, and backs off 60 s when Telegram says another reader has the bot\",\n      (polls, naps))\n\nuv.should_exit = True\nn_ok = sum(RESULTS)\nprint(f\"\\n{n_ok} passed, {len(RESULTS) - n_ok} failed\")\nsys.exit(0 if all(RESULTS) else 1)\n",
 "docs/TELEGRAM_COMMANDS.md": "# Telegram commands (TD-236, TG_COMMANDS_20261215)\n\nThe Fleet Monitor bot answers commands in the admins' Telegram group, the chat where it posts the\nfleet's alerts. Commands go to a machine through the support door: signed and audited, and refused\nwhen the user has switched remote support off.\n\n| Command | What it does |\n|---|---|\n| `/status` | Every machine on one line: last seen, open legs, net today, LIVE strategies |\n| `/status vps` | One machine: its strategies, mode, state, open legs, net; Kite logged in or not |\n| `/pause vps` | No new entries on that machine (the app's global \"Trading on\" off). Open positions keep their stops and exits |\n| `/resume vps` | \"Trading on\" back on |\n| `/exitall vps` | The app's KILL on every LIVE strategy of that machine: close every live position in the strategy's own safe order, cancel its GTTs, check flat, then switch it to PAPER |\n| `/help` | The list |\n\nA machine is named by a unique part of its portal name (`vps`, `dhivakar mac`). When a name\nmatches several machines, the bot asks which one.\n\n## Who is obeyed\n\nOnly a Telegram account linked to an enabled portal **admin**. To link yours:\n\n1. Portal → any machine → Support → Actions → *Telegram commands* → **Get a link code**.\n2. Within 10 minutes, send `/link <the 8 digits>` in the admins' group.\n\nUnlink in the same box. A Telegram account linked to a viewer, or not linked, is refused.\n\n## Confirmation and timing\n\n`/pause`, `/resume` and `/exitall` first ask with **Yes / Cancel**. Only the sender can press, and\nonly within 60 seconds. The machine then picks the request up on its next report:\n\n- about 5 s while it has open positions\n- up to 30 s when idle\n\nAn `/exitall` request expires after 2 minutes, so an emergency exit never fires long after it was\nasked. The bot posts the machine's answer. After an exit-all it also posts when the machine\nreports 0 open legs, or warns after 3 minutes if it still has some.\n\n`/exitall` needs the app release after v12.0.72 on the machine. An older app answers that it is too\nold, and nothing happens there.\n\n## Notes\n\n- One reader per bot: the Fleet Monitor reads this bot's messages. The bot is also the app's bot on\n  Anbu's Mac. The app's \"send hi to find your chat\" (Setup screen, Telegram settings) no longer sees\n  new chats for this bot; type the chat id instead.\n- Every command and answer is on the portal's audit trail and on the machine's Support → Audit tab.\n- `MONSRV_NO_TGCMD=1` in the scalp-monitor service environment turns the commands off.\n"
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
