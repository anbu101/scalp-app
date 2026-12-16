#!/usr/bin/env python3
"""TRADES_CHANNEL_20261216 — TD-252: the fleet's LIVE entries and exits in the Market Makers channel, short and batched.

The Fleet Monitor portal already receives every machine's LIVE trade events (paper never leaves the app). New
monitor_server/trade_relay.py posts them to the relay's Telegram targets:
  * one line per machine + strategy (an IC basket is one line; its four leg exits fold into one line, P&L summed);
  * one message per minute for the whole fleet, entries and exits apart, at most 8 lines ("+N more — see the portal");
  * silent (disable_notification) — alerts stay loud; a machine catching up after being offline is one line;
  * per machine "Trades to <channel>" switch (devices.trades) in License Admin; new machines ON, machines already in
    the fleet start as their alert switch is.
Files: monitor_server/{trade_relay.py (new), relay.py (broadcast_silent, silent send), server.py (ingest + startup +
/internal/fleet trades), store.py (trades column, set_trades)}, license_server/{server.py, admin_ui.html}.
The apps do not change. Deploy: the monitor and the licence server on the droplet.
Tests monitor_server/test_trade_relay.py (TC-FLTRD-0001…0010), license_server/test_portal_users.py (TC-LICPU-0015),
monitor_server/test_monitor_server.py.
Run: python3 apply_trades_channel.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'TRADES_CHANNEL_20261216'
PARENT = 'FLEET_RELAY_PER_MACHINE_20261127'
PARENT_FILE = 'monitor_server/relay.py'
TESTS = [
 [
  "monitor_server",
  [
   "python3",
   "test_trade_relay.py"
  ]
 ],
 [
  "monitor_server",
  [
   "python3",
   "test_monitor_server.py"
  ]
 ],
 [
  "license_server",
  [
   "python3",
   "test_portal_users.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "monitor_server/relay.py": [
  [
   "def _send(token: str, chat_id: str, text: str, markup: Optional[dict] = None) -> bool:\n    try:\n        form = {\"chat_id\": chat_id, \"text\": text, \"parse_mode\": \"HTML\", \"disable_web_page_preview\": \"true\"}\n",
   "def _send(token: str, chat_id: str, text: str, markup: Optional[dict] = None, silent: bool = False) -> bool:\n    try:\n        form = {\"chat_id\": chat_id, \"text\": text, \"parse_mode\": \"HTML\", \"disable_web_page_preview\": \"true\"}\n        if silent:   # ── TRADES_CHANNEL_20261216 ── (TD-252) trade posts never buzz a phone; alerts stay loud\n            form[\"disable_notification\"] = \"true\"\n",
   1
  ],
  [
   "def _deliver(item: tuple) -> None:\n    \"\"\"One queued item: a text message, or a photo that falls back to its text.\"\"\"\n",
   "def _deliver(item: tuple) -> None:\n    \"\"\"One queued item: a text message, or a photo that falls back to its text.\"\"\"\n    if isinstance(item, dict):   # ── TRADES_CHANNEL_20261216 ── (TD-252) a silent trade post: one retry, no fallback\n        if not _send(item[\"token\"], item[\"chat_id\"], item[\"text\"], silent=True):\n            time.sleep(2)\n            _send(item[\"token\"], item[\"chat_id\"], item[\"text\"], silent=True)\n        return\n",
   1
  ],
  [
   "def broadcast_photo(png: bytes, caption: str, fallback_text: str) -> int:\n",
   "def broadcast_silent(text: str) -> int:\n    \"\"\"# ── TRADES_CHANNEL_20261216 ── (TD-252) one fleet trade post (trade_relay.py) to every target, without a sound\n    (Telegram disable_notification). The caller has already applied each machine's trades switch.\n    Queue item: a dict. Returns how many were queued; never raises.\"\"\"\n    try:\n        cfg = config()\n        if not cfg[\"bot_token\"] or not cfg[\"targets\"]:\n            return 0\n        n = 0\n        for t in cfg[\"targets\"]:\n            try:\n                _q.put_nowait({\"token\": cfg[\"bot_token\"], \"chat_id\": str(t[\"chat_id\"]), \"text\": text})\n                n += 1\n            except queue.Full:\n                print(\"[RELAY] queue full — trade post dropped\")\n        _ensure_worker()\n        return n\n    except Exception as e:\n        print(f\"[RELAY] broadcast_silent failed: {e!r}\")\n        return 0\n\n\ndef broadcast_photo(png: bytes, caption: str, fallback_text: str) -> int:\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "import relay\nimport store\n",
   "import relay\nimport store\nimport trade_relay   # ── TRADES_CHANNEL_20261216 ── (TD-252) LIVE trades to the channel, batched\n",
   1
  ],
  [
   "        relay.submit(dev, res[\"new\"])\n",
   "        relay.submit(dev, res[\"new\"])\n        trade_relay.add(dev, res[\"new\"], now)   # ── TRADES_CHANNEL_20261216 ──\n",
   1
  ],
  [
   "        tg_commands.start()    # ── TG_COMMANDS_20261215 ── (TD-236) the admins' group commands\n",
   "        tg_commands.start()    # ── TG_COMMANDS_20261215 ── (TD-236) the admins' group commands\n        trade_relay.start()    # ── TRADES_CHANNEL_20261216 ── (TD-252) the minute batcher's sender\n",
   1
  ],
  [
   "    given = [k for k in (\"membership\", \"relay\", \"enabled\") if k in body]\n    if len(given) != 1:\n        return JSONResponse({\"ok\": False, \"error\": \"send exactly one of membership / relay / enabled\"}, status_code=400)\n",
   "    given = [k for k in (\"membership\", \"relay\", \"enabled\", \"trades\") if k in body]   # ── TRADES_CHANNEL_20261216 ── trades\n    if len(given) != 1:\n        return JSONResponse({\"ok\": False, \"error\": \"send exactly one of membership / relay / enabled / trades\"}, status_code=400)\n",
   1
  ],
  [
   "            store.audit(_by(request), \"relay_on\" if on else \"relay_off\", key)\n        else:\n",
   "            store.audit(_by(request), \"relay_on\" if on else \"relay_off\", key)\n        elif given[0] == \"trades\":   # ── TRADES_CHANNEL_20261216 ── (TD-252) the machine's \"Trades to <channel>\" switch\n            store.set_trades(key, on)\n            store.audit(_by(request), \"trades_on\" if on else \"trades_off\", key)\n        else:\n",
   1
  ],
  [
   "  POST /internal/fleet/{key}             ONE of {membership: in|out} | {relay: 0|1} | {enabled: 0|1} for a machine that has\n",
   "  POST /internal/fleet/{key}             ONE of {membership: in|out} | {relay: 0|1} | {enabled: 0|1} | {trades: 0|1} (── TRADES_CHANNEL_20261216 ──) for a machine that has\n",
   1
  ]
 ],
 "monitor_server/store.py": [
  [
   "        if \"support_on\" not in cols:      # ── SUPPORT_DOOR_20261214 ──",
   "        if \"trades\" not in cols:   # ── TRADES_CHANNEL_20261216 ── (TD-252) \"Trades to <channel>\": machines already in the fleet start\n            # as their alert switch is (Anbu's own Macs stay quiet); new machines start ON\n            c.execute(\"ALTER TABLE devices ADD COLUMN trades INTEGER NOT NULL DEFAULT 1\")\n            if \"relay\" in cols:\n                c.execute(\"UPDATE devices SET trades=relay\")\n        if \"support_on\" not in cols:      # ── SUPPORT_DOOR_20261214 ──",
   1
  ],
  [
   "                       \"relay\": int(d.get(\"relay\", 1) or 0), \"enabled\": int(d.get(\"enabled\", 1) or 0),   # ── FLEET_ADMIN_IN_LICENSE_20261130 ──\n",
   "                       \"relay\": int(d.get(\"relay\", 1) or 0), \"enabled\": int(d.get(\"enabled\", 1) or 0),   # ── FLEET_ADMIN_IN_LICENSE_20261130 ──\n                       \"trades\": int(d.get(\"trades\", 1) if d.get(\"trades\") is not None else 1),   # ── TRADES_CHANNEL_20261216 ──\n",
   1
  ],
  [
   "def set_relay(key: str, on: bool) -> None:   # ── FLEET_RELAY_PER_MACHINE_20261127 ──\n",
   "def set_trades(key: str, on: bool) -> None:   # ── TRADES_CHANNEL_20261216 ── (TD-252)\n    with conn() as c:\n        c.execute(\"UPDATE devices SET trades=? WHERE key=?\", (1 if on else 0, key))\n\n\ndef set_relay(key: str, on: bool) -> None:   # ── FLEET_RELAY_PER_MACHINE_20261127 ──\n",
   1
  ]
 ],
 "license_server/server.py": [
  [
   "    enabled: bool | None = None     # ── FLEET_ADMIN_IN_LICENSE_20261130 ── Pause / Resume its sending\n",
   "    enabled: bool | None = None     # ── FLEET_ADMIN_IN_LICENSE_20261130 ── Pause / Resume its sending\n    trades: bool | None = None      # ── TRADES_CHANNEL_20261216 ── (TD-252) its LIVE trades to <channel>\n",
   1
  ],
  [
   "    given = {k: v for k, v in ((\"membership\", req.membership), (\"relay\", req.relay), (\"enabled\", req.enabled)) if v is not None}\n    if len(given) != 1:\n        raise HTTPException(400, \"send exactly one of membership / relay / enabled\")\n",
   "    given = {k: v for k, v in ((\"membership\", req.membership), (\"relay\", req.relay), (\"enabled\", req.enabled),\n                               (\"trades\", req.trades)) if v is not None}   # ── TRADES_CHANNEL_20261216 ──\n    if len(given) != 1:\n        raise HTTPException(400, \"send exactly one of membership / relay / enabled / trades\")\n",
   1
  ],
  [
   "POST /admin/portal/fleet     {key, ONE of membership: in|out | relay: bool | enabled: bool}",
   "POST /admin/portal/fleet     {key, ONE of membership: in|out | relay: bool | enabled: bool | trades: bool (── TRADES_CHANNEL_20261216 ──)}",
   1
  ]
 ],
 "license_server/admin_ui.html": [
  [
   "    const on = f.relay !== 0, live = f.enabled !== 0;\n",
   "    const on = f.relay !== 0, live = f.enabled !== 0, tr = f.trades !== 0;   /* ── TRADES_CHANNEL_20261216 ── */\n",
   1
  ],
  [
   "        + `<button class=\"small\" ${k} onclick=\"fleetSwitch(this.dataset.k,'enabled',${live ? 0 : 1})\">${live ? \"Pause sending\" : \"Resume sending\"}</button>`;\n",
   "        + `<button class=\"small\" ${k} onclick=\"fleetSwitch(this.dataset.k,'trades',${tr ? 0 : 1})\">${tr ? \"Stop trades to \" : \"Send trades to \"}${esc(fleetChannel)}</button>`   /* ── TRADES_CHANNEL_20261216 ── */\n        + `<button class=\"small\" ${k} onclick=\"fleetSwitch(this.dataset.k,'enabled',${live ? 0 : 1})\">${live ? \"Pause sending\" : \"Resume sending\"}</button>`;\n",
   1
  ],
  [
   "  const notes = m === \"in\" ? [f.relay === 0 ? \"not sent to \" + fleetChannel : \"\", f.enabled === 0 ? \"paused\" : \"\"].filter(Boolean) : [];\n",
   "  const notes = m === \"in\" ? [f.relay === 0 ? \"not sent to \" + fleetChannel : \"\", f.trades === 0 ? \"trades not sent\" : \"\",   /* ── TRADES_CHANNEL_20261216 ── */\n                              f.enabled === 0 ? \"paused\" : \"\"].filter(Boolean) : [];\n",
   1
  ]
 ],
 "license_server/test_portal_users.py": [
  [
   "# ── PORTAL_ROLE_20261215 ── TC-LICPU-0014\n",
   "# ── PORTAL_ROLE_20261215 ── TC-LICPU-0014\n# ── TRADES_CHANNEL_20261216 ── TC-LICPU-0015\n",
   1
  ],
  [
   "# ── PORTAL_ROLE_20261215 ── (TD-229) Make admin / Make viewer\n",
   "# ── TRADES_CHANNEL_20261216 ── (TD-252) the machine's \"Trades to <channel>\" switch\nn3 = len(SEEN)\ntrd = status_of(lambda: server.admin_portal_fleet_set(server.PortalFleetRequest(key=\"SCLP-AB12\", trades=False), x_admin_secret=A))\ntrd2 = status_of(lambda: server.admin_portal_fleet_set(server.PortalFleetRequest(key=\"SCLP-AB12\", trades=True, relay=True), x_admin_secret=A))\ncheck(\"TC-LICPU-0015 License Admin sends a machine's trades switch to the monitor (trades 0/1, alone; with another change → 400); the page shows Send trades to / Stop trades to <channel> and 'trades not sent' (TD-252)\",\n      trd[0] == 200 and trd2[0] == 400 and [x[\"body\"] for x in SEEN[n3:]] == [{\"trades\": 0}]\n      and all(t in (HERE / \"admin_ui.html\").read_text() for t in (\"fleetSwitch(this.dataset.k,'trades'\", \"Stop trades to \",\n                                                                  \"Send trades to \", \"trades not sent\")),\n      (trd, trd2, SEEN[n3:]))\n\n# ── PORTAL_ROLE_20261215 ── (TD-229) Make admin / Make viewer\n",
   1
  ]
 ]
}

NEW_FILES = {
 "monitor_server/trade_relay.py": "\"\"\"\nmonitor_server/trade_relay.py — ── TRADES_CHANNEL_20261216 ── (TD-252)\n\nLIVE entries and exits from the fleet, posted to the relay's Telegram targets (the \"Market Makers\"\nchannel) in a short, batched form, so 3–4 machines trading at 09:18 make ONE message, not a flood:\n\n  * one line per machine + strategy + entry/exit, never one per leg (an IC entry is one line; an IC\n    exit's four leg exits fold into one line with the summed P&L);\n  * one message per minute for the whole fleet (WINDOW_S after the first trade waiting), entries and\n    exits in separate messages, at most MAX_LINES lines each (\"+N more — see the Fleet Monitor portal\");\n  * silent (Telegram disable_notification): trades never buzz a phone; alerts stay loud (relay.py);\n  * LIVE only — the app's tap never sends a paper trade;\n  * each machine's own switch, devices.trades (\"Trades to <channel>\" in License Admin); new machines\n    start ON, machines already in the fleet start as their alert switch (relay) is;\n  * a trade older than relay.STALE_S when it arrives (a machine catching up after being offline) is\n    not posted; the machine's catch-up is one line.\n\nPure helpers (render, lines) for tests; add() buffers; take() empties the buffer when due; start() (the\nportal's startup, like the watcher; never under MONSRV_NO_WATCHER) runs a daemon thread that calls take()\nevery TICK_S and queues the messages through relay.broadcast_silent(). Never raises.\n\"\"\"\n\nfrom __future__ import annotations\n\nimport re\nimport threading\nimport time\nfrom datetime import datetime\nfrom html import escape\nfrom typing import Any, Dict, List, Optional, Tuple\nfrom zoneinfo import ZoneInfo\n\nimport relay\n\nIST = ZoneInfo(\"Asia/Kolkata\")\nWINDOW_S = 60\nMAX_LINES = 8\nTICK_S = 5\nENTRY_KINDS = (\"TRADE_ENTRY\", \"GROUP_ENTRY\")\nEXIT_KINDS = (\"TRADE_EXIT\", \"GROUP_EXIT\")\n\n_lock = threading.Lock()\n_buf: List[Dict[str, Any]] = []          # {\"label\", \"key\", \"kind\", \"data\", \"ts\", \"arrived\"}\n_stale: Dict[str, int] = {}              # label -> trades too old to post (catch-up)\n_started = [False]\n\n\ndef _f(v: Any) -> Optional[float]:\n    try:\n        return None if v is None or v == \"\" else float(v)\n    except Exception:\n        return None\n\n\ndef _num(v: float) -> str:\n    \"\"\"12.5 -> '12.50', 181.55 -> '181.55', 1234.5 -> '1,234.50'.\"\"\"\n    return f\"{v:,.2f}\"\n\n\ndef _rupees(v: float) -> str:\n    \"\"\"Signed whole rupees: +₹2,597 / −₹4,052.\"\"\"\n    r = round(v)\n    return (\"+\" if r >= 0 else \"−\") + f\"₹{abs(r):,}\"\n\n\ndef short(symbol: Any) -> str:\n    \"\"\"NIFTY26D2226100CE -> 26100CE; anything else unchanged.\"\"\"\n    s = str(symbol or \"\")\n    # NSE/BSE option symbols: UNDERLYING + YY + (weekly M DD | monthly MMM) + STRIKE + CE/PE\n    m = re.match(r\"^[A-Z&-]+\\d{2}(?:[A-Z]{3}|[1-9OND]\\d{2})(\\d+(?:\\.\\d+)?)(CE|PE)$\", s)\n    return m.group(1) + m.group(2) if m else s\n\n\ndef _size(items: List[Dict[str, Any]]) -> str:\n    for it in items:\n        lots = (it[\"data\"] or {}).get(\"lots\")\n        if isinstance(lots, (int, float)) and lots > 0:\n            return f\" {int(lots)}L\"\n    for it in items:   # no lots given (IC baskets, single legs): the quantity, ×130\n        d = it[\"data\"] or {}\n        qs = [d.get(\"qty\")] + [lg.get(\"qty\") for lg in (d.get(\"legs\") or [])]\n        qs = [q for q in qs if isinstance(q, (int, float)) and q > 0]\n        if qs:\n            return f\" ×{int(max(qs))}\"\n    return \"\"\n\n\ndef _entry_detail(items: List[Dict[str, Any]]) -> str:\n    \"\"\"'26100CE / 25650PE · ₹181.55 credit' for baskets; '25650CE @ 312.60' for a single leg.\"\"\"\n    sold, bought, net, known = [], [], 0.0, True\n    singles = []\n    for it in items:\n        d = it[\"data\"] or {}\n        legs = d.get(\"legs\") if it[\"kind\"] == \"GROUP_ENTRY\" else None\n        if legs:\n            for lg in legs:\n                act = str(lg.get(\"action\") or \"\").upper()\n                px = _f(lg.get(\"entry_price\"))\n                (sold if act == \"SELL\" else bought).append(short(lg.get(\"symbol\")))\n                if px is None:\n                    known = False\n                else:\n                    net += px if act == \"SELL\" else -px\n        else:\n            px = _f(d.get(\"entry_price\"))\n            singles.append(short(d.get(\"symbol\")) + (f\" @ {_num(px)}\" if px is not None else \"\"))\n    parts = []\n    if sold or bought:\n        names = sold or bought\n        tail = \"\"\n        if known:\n            tail = f\" · ₹{_num(abs(net))} {'credit' if net >= 0 else 'debit'}\"\n        parts.append(\" / \".join(dict.fromkeys(names)) + tail)\n    parts += singles\n    return \" · \".join(parts)\n\n\ndef _exit_detail(items: List[Dict[str, Any]]) -> str:\n    \"\"\"'SL · −₹4,052': the reasons (each once) and the summed P&L.\"\"\"\n    reasons, pnl, any_pnl = [], 0.0, False\n    for it in items:\n        d = it[\"data\"] or {}\n        r = str(d.get(\"reason\") or \"\").strip()\n        if r and r not in reasons:\n            reasons.append(r)\n        p = _f(d.get(\"pnl\"))\n        if p is None and it[\"kind\"] == \"GROUP_EXIT\":\n            p = sum(x for x in (_f(lg.get(\"pnl\")) for lg in (d.get(\"legs\") or [])) if x is not None) \\\n                if any(_f(lg.get(\"pnl\")) is not None for lg in (d.get(\"legs\") or [])) else None\n        if p is not None:\n            pnl += p\n            any_pnl = True\n    bits = [\"/\".join(reasons)] if reasons else []\n    bits.append(_rupees(pnl) if any_pnl else \"P&L n/a\")\n    return \" · \".join(bits)\n\n\ndef lines(items: List[Dict[str, Any]], entries: bool) -> List[str]:\n    \"\"\"One line per machine + strategy, in the order each first traded.\"\"\"\n    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}\n    for it in sorted(items, key=lambda x: (x[\"ts\"], x[\"arrived\"])):\n        sid = str((it[\"data\"] or {}).get(\"strategy_id\") or \"\")\n        groups.setdefault((it[\"key\"], sid), []).append(it)\n    out = []\n    for (_k, sid), its in groups.items():\n        d0 = its[0][\"data\"] or {}\n        name = str(d0.get(\"codename\") or sid or \"strategy\")\n        head = f\"{escape(its[0]['label'])} · {escape(name)}\"\n        if entries:\n            detail = _entry_detail(its)\n            out.append(head + _size(its) + (f\" · {escape(detail)}\" if detail else \"\"))\n        else:\n            out.append(f\"{head} · {escape(_exit_detail(its))}\")\n    return out\n\n\ndef _message(icon: str, title: str, ls: List[str], first_ts: float) -> str:\n    hhmm = datetime.fromtimestamp(first_ts, IST).strftime(\"%H:%M\")\n    shown = ls[:MAX_LINES]\n    if len(ls) > MAX_LINES:\n        shown.append(f\"+{len(ls) - MAX_LINES} more — see the Fleet Monitor portal\")\n    return f\"{icon} <b>{hhmm} · {title}</b>\\n\" + \"\\n\".join(shown)\n\n\ndef render(items: List[Dict[str, Any]], stale: Dict[str, int]) -> List[str]:\n    \"\"\"The messages for one batch (pure): entries, exits, catch-up — each only if it has lines.\"\"\"\n    out = []\n    ent = [i for i in items if i[\"kind\"] in ENTRY_KINDS]\n    ext = [i for i in items if i[\"kind\"] in EXIT_KINDS]\n    if ent:\n        out.append(_message(\"🟢\", \"LIVE entries\", lines(ent, True), min(i[\"ts\"] for i in ent)))\n    if ext:\n        out.append(_message(\"⚪\", \"LIVE exits\", lines(ext, False), min(i[\"ts\"] for i in ext)))\n    if stale:\n        out.append(\"🕘 <b>Trades while offline</b>\\n\" + \"\\n\".join(\n            f\"{escape(lb)} · {n} older trade(s) — see the Fleet Monitor portal\" for lb, n in stale.items()))\n    return out\n\n\ndef add(dev: Dict[str, Any], new_events: List[Dict[str, Any]], now: float) -> int:\n    \"\"\"Buffer this machine's new trade events (its trades switch decides). Returns how many were buffered.\"\"\"\n    try:\n        if int(dev.get(\"trades\", 1) if dev.get(\"trades\") is not None else 1) == 0:\n            return 0\n        label = str(dev.get(\"label\") or \"machine\")\n        n = 0\n        with _lock:\n            for e in new_events:\n                if e.get(\"kind\") not in ENTRY_KINDS + EXIT_KINDS:\n                    continue\n                ts = float(e.get(\"ts\") or now)\n                if now - ts > relay.STALE_S:\n                    _stale[label] = _stale.get(label, 0) + 1\n                else:\n                    _buf.append({\"label\": label, \"key\": str(dev.get(\"key\") or label), \"kind\": e[\"kind\"],\n                                 \"data\": e.get(\"data\") or {}, \"ts\": ts, \"arrived\": now})\n                n += 1\n        return n\n    except Exception as e:\n        print(f\"[TRADES] add failed: {e!r}\")\n        return 0\n\n\ndef take(now: float, force: bool = False) -> List[str]:\n    \"\"\"When the oldest waiting trade has waited WINDOW_S (or force), empty the buffer into messages.\"\"\"\n    with _lock:\n        if not _buf and not _stale:\n            return []\n        oldest = min([i[\"arrived\"] for i in _buf] or [now])\n        if not force and _buf and now - oldest < WINDOW_S:\n            return []\n        items, stale = list(_buf), dict(_stale)\n        _buf.clear()\n        _stale.clear()\n    try:\n        return render(items, stale)\n    except Exception as e:\n        print(f\"[TRADES] render failed: {e!r}\")\n        return []\n\n\ndef _worker() -> None:\n    while True:\n        time.sleep(TICK_S)\n        try:\n            for m in take(time.time()):\n                relay.broadcast_silent(m)\n        except Exception as e:\n            print(f\"[TRADES] flush failed: {e!r}\")\n\n\ndef start() -> None:\n    if not _started[0]:\n        _started[0] = True\n        threading.Thread(target=_worker, name=\"trade-relay\", daemon=True).start()\n\n\ndef _reset_for_tests() -> None:\n    with _lock:\n        _buf.clear()\n        _stale.clear()\n",
 "monitor_server/test_trade_relay.py": "# monitor_server/test_trade_relay.py — ── TRADES_CHANNEL_20261216 ── (TD-252) TC-FLTRD-0001…0010\n# The fleet's LIVE trades in the channel: one line per machine + strategy, one message a minute, silent,\n# a per-machine switch. Real FastAPI app under uvicorn, throw-away databases; Telegram is never called\n# (the relay queue is read; the sender thread never starts under MONSRV_NO_WATCHER).\n#   python3 monitor_server/test_trade_relay.py\nimport os\nimport socket\nimport sqlite3\nimport sys\nimport tempfile\nimport threading\nimport time\nimport urllib.parse\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nTMP = Path(tempfile.mkdtemp(prefix=\"trrelay_\"))\n(TMP / \"secrets\").mkdir()\nos.environ.update(MONSRV_DB=str(TMP / \"monitor.db\"), MONSRV_LICENSE_DB=str(TMP / \"licenses.db\"),\n                  MONSRV_SECRETS_DIR=str(TMP / \"secrets\"), MONSRV_LICENSE_TELEGRAM=str(TMP / \"tg.json\"),\n                  MONSRV_INSECURE_COOKIE=\"1\", MONSRV_NO_WATCHER=\"1\", MONSRV_LATEST_URLS=\"\", MONSRV_NEW_MACHINES=\"auto\")\nsys.path.insert(0, str(HERE))\nwith sqlite3.connect(TMP / \"licenses.db\") as c:\n    c.execute(\"CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)\")\n    c.executemany(\"INSERT INTO licenses VALUES (?,?,?,?,?)\", [(\"KEY-VPS\", \"Dhivakar VPS\", \"ADMIN\", \"HW-VPS\", 0),\n                                                              (\"KEY-RAVI\", \"Ravi <b>\", \"STANDARD\", \"HW-RAVI\", 0)])\n(TMP / \"tg.json\").write_text('{\"bot_token\": \"123:abc\", \"chat_id\": \"999\"}')\n\nimport httpx         # noqa: E402\nimport uvicorn       # noqa: E402\nimport relay         # noqa: E402\nimport server        # noqa: E402\nimport store         # noqa: E402\nimport trade_relay   # noqa: E402\n\nrelay._ensure_worker = lambda: None\nFAILS, OK = [], [0]\n\n\ndef check(n, c, d=\"\"):\n    if c:\n        OK[0] += 1\n        print(f\"  PASS  {n}\")\n    else:\n        FAILS.append(n)\n        print(f\"  FAIL  {n}  [{str(d)[:400]}]\")\n\n\nNOW = 1797392880.0   # 16 Dec 2026 09:18 IST\nIC = {\"kind\": \"GROUP_ENTRY\", \"ts\": NOW, \"data\": {\"strategy_id\": \"IC_V4\", \"codename\": \"Icefield\", \"legs\": [\n    {\"action\": \"SELL\", \"symbol\": \"NIFTY26D2226100CE\", \"qty\": 130, \"entry_price\": 93.0},\n    {\"action\": \"SELL\", \"symbol\": \"NIFTY26D2225650PE\", \"qty\": 130, \"entry_price\": 96.45},\n    {\"action\": \"BUY\", \"symbol\": \"NIFTY26D2227000CE\", \"qty\": 130, \"entry_price\": 3.95},\n    {\"action\": \"BUY\", \"symbol\": \"NIFTY26D2224700PE\", \"qty\": 130, \"entry_price\": 3.95}]}}\nVET = {\"kind\": \"GROUP_ENTRY\", \"ts\": NOW + 2, \"data\": {\"strategy_id\": \"VET_V1\", \"codename\": \"Velvet\", \"lots\": 1, \"legs\": [\n    {\"action\": \"SELL\", \"symbol\": \"NIFTY26D2225650CE\", \"qty\": 65, \"entry_price\": 312.6},\n    {\"action\": \"BUY\", \"symbol\": \"NIFTY26D2227050CE\", \"qty\": 65, \"entry_price\": 3.55}]}}\nTMA = {\"kind\": \"TRADE_ENTRY\", \"ts\": NOW + 1, \"data\": {\"strategy_id\": \"TMA_V2\", \"codename\": \"Timberwolf\",\n                                                      \"symbol\": \"NIFTY26D2225900PE\", \"qty\": 65, \"entry_price\": 101.2}}\nIC_EXITS = [{\"kind\": \"TRADE_EXIT\", \"ts\": NOW + 9, \"data\": {\"strategy_id\": \"IC_V4\", \"codename\": \"Icefield\",\n                                                           \"reason\": r, \"pnl\": p}}\n            for r, p in ((\"SL\", -5200.0), (\"SL\", 1100.5), (\"TP\", 30.0), (\"SL\", 17.5))]\nVPS = {\"key\": \"KEY-VPS\", \"label\": \"Dhivakar VPS\"}\nRAVI = {\"key\": \"KEY-RAVI\", \"label\": \"Ravi <b>\"}\n\n# ── the lines ─────────────────────────────────────────────────────────\ntrade_relay._reset_for_tests()\ntrade_relay.add(VPS, [IC, VET, TMA], NOW)\nearly = trade_relay.take(NOW + 30)\nmsgs = trade_relay.take(NOW + 61)\nent = msgs[0].split(\"\\n\") if msgs else []\ncheck(\"TC-FLTRD-0001 entries: one line per machine + strategy, never per leg — an IC basket shows its sold strikes and \"\n      \"net credit (×quantity when no lots are given), VET its lots, a single leg its price; in the order they traded\",\n      len(msgs) == 1 and ent[0] == \"🟢 <b>09:18 · LIVE entries</b>\"\n      and ent[1:] == [\"Dhivakar VPS · Icefield ×130 · 26100CE / 25650PE · ₹181.55 credit\",\n                      \"Dhivakar VPS · Timberwolf ×65 · 25900PE @ 101.20\",\n                      \"Dhivakar VPS · Velvet 1L · 25650CE · ₹309.05 credit\"], msgs)\ncheck(\"TC-FLTRD-0002 one message a minute: nothing is posted before the first trade has waited 60 s; then the whole \"\n      \"batch goes and the buffer is empty\",\n      early == [] and trade_relay.take(NOW + 200) == [], early)\n\ntrade_relay.add(VPS, IC_EXITS, NOW + 10)\ntrade_relay.add(RAVI, [dict(IC, ts=NOW + 3)], NOW + 10)\nmsgs = trade_relay.take(NOW + 75)\ncheck(\"TC-FLTRD-0003 exits: a basket's leg exits fold into ONE line — reasons once each, P&L summed (−₹4,052); \"\n      \"entries and exits are separate messages; a machine's name is HTML-escaped\",\n      len(msgs) == 2 and msgs[0].endswith(\"Ravi &lt;b&gt; · Icefield ×130 · 26100CE / 25650PE · ₹181.55 credit\")\n      and msgs[1] == \"⚪ <b>09:18 · LIVE exits</b>\\nDhivakar VPS · Icefield · SL/TP · −₹4,052\", msgs)\n\ntrade_relay.add(VPS, [{\"kind\": \"GROUP_EXIT\", \"ts\": NOW, \"data\": {\"strategy_id\": \"VET_V1\", \"codename\": \"Velvet\",\n                                                                 \"reason\": \"FLIP\", \"pnl\": 2597.4, \"legs\": []}},\n                      {\"kind\": \"GROUP_EXIT\", \"ts\": NOW, \"data\": {\"strategy_id\": \"TMA_V2\", \"codename\": \"Timberwolf\",\n                                                                 \"reason\": \"EOD\", \"legs\": [{\"pnl\": None}]}}], NOW)\nmsgs = trade_relay.take(NOW, force=True)\ncheck(\"TC-FLTRD-0004 a basket exit carries its own P&L (+₹2,597); no P&L known says 'P&L n/a', never ₹0\",\n      msgs == [\"⚪ <b>09:18 · LIVE exits</b>\\nDhivakar VPS · Velvet · FLIP · +₹2,597\\n\"\n               \"Dhivakar VPS · Timberwolf · EOD · P&amp;L n/a\"], msgs)\n\nfor i in range(11):\n    trade_relay.add({\"key\": f\"K{i}\", \"label\": f\"M{i}\"}, [dict(TMA, ts=NOW + i)], NOW)\nmsgs = trade_relay.take(NOW, force=True)\nls = msgs[0].split(\"\\n\") if msgs else []\ncheck(\"TC-FLTRD-0005 at most 8 lines a message; the rest is '+N more — see the Fleet Monitor portal'\",\n      len(ls) == 10 and ls[8].startswith(\"M7 ·\") and ls[9] == \"+3 more — see the Fleet Monitor portal\", ls)\n\nn_off = trade_relay.add(dict(VPS, trades=0), [IC], NOW)\nn_old = trade_relay.add(VPS, [dict(IC, ts=NOW - relay.STALE_S - 5), dict(TMA, ts=NOW - relay.STALE_S - 1)], NOW)\nn_skip = trade_relay.add(VPS, [{\"kind\": \"CRITICAL\", \"ts\": NOW, \"data\": {}}], NOW)\nmsgs = trade_relay.take(NOW + 61)\ncheck(\"TC-FLTRD-0006 a machine whose trades switch is off posts nothing; trades older than 30 min (a machine catching \"\n      \"up) become one 'older trade(s)' line; alerts are not trades\",\n      n_off == 0 and n_old == 2 and n_skip == 0\n      and msgs == [\"🕘 <b>Trades while offline</b>\\nDhivakar VPS · 2 older trade(s) — see the Fleet Monitor portal\"], msgs)\ncheck(\"TC-FLTRD-0007 symbols shorten to strike + CE/PE (weekly, monthly, BANKNIFTY, SENSEX); anything else unchanged\",\n      [trade_relay.short(s) for s in (\"NIFTY26D2226100CE\", \"NIFTY26DEC26100PE\", \"BANKNIFTY26D2364000CE\",\n                                      \"SENSEX26D1885000PE\", \"NIFTY\")] == [\"26100CE\", \"26100PE\", \"64000CE\", \"85000PE\", \"NIFTY\"])\n\n# ── silent send ───────────────────────────────────────────────────────\nsent = []\n\n\nclass _Resp:\n    status = 200\n\n    def __enter__(self):\n        return self\n\n    def __exit__(self, *a):\n        return False\n\n\ndef _fake_urlopen(req, timeout=0):\n    sent.append(dict(urllib.parse.parse_qsl(req.data.decode())))\n    return _Resp()\n\n\nreal_urlopen = relay.urllib.request.urlopen\nrelay.urllib.request.urlopen = _fake_urlopen\ntry:\n    while not relay._q.empty():\n        relay._q.get_nowait()\n    q = relay.broadcast_silent(\"🟢 <b>09:18 · LIVE entries</b>\\nx\")\n    item = relay._q.get_nowait()\n    relay._deliver(item)\n    relay._send(\"123:abc\", \"999\", \"alert\")\nfinally:\n    relay.urllib.request.urlopen = real_urlopen\ncheck(\"TC-FLTRD-0008 trade posts go to every target WITHOUT a sound (disable_notification); alerts keep their sound\",\n      q == 1 and isinstance(item, dict) and item[\"chat_id\"] == \"999\" and len(sent) == 2\n      and sent[0].get(\"disable_notification\") == \"true\" and sent[0][\"chat_id\"] == \"999\"\n      and \"disable_notification\" not in sent[1], (q, item, sent))\n\n# ── end to end: ingest → buffer; the switch; the migration ────────────\ns = socket.socket()\ns.bind((\"127.0.0.1\", 0))\nPORT = s.getsockname()[1]\ns.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=PORT, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\napi = httpx.Client(base_url=f\"http://127.0.0.1:{PORT}\", timeout=10)\nIH = {\"X-Internal-Token\": (TMP / \"secrets\" / \"internal_token.txt\").read_text().strip()}\n\n\ndef ingest(key, mid, events, epoch=\"E1\"):\n    return api.post(\"/api/v1/ingest\", json={\"key\": key, \"machine_id\": mid, \"app_version\": \"12.0.76\",\n                                            \"epoch\": epoch, \"events\": events})\n\n\ntrade_relay._reset_for_tests()\nt = time.time()\nr1 = ingest(\"KEY-VPS\", \"HW-VPS\", [{\"seq\": 1, \"ts\": t, \"kind\": \"GROUP_ENTRY\", \"data\": IC[\"data\"]}])\nbuffered = len(trade_relay._buf)\noff = api.post(\"/internal/fleet/KEY-VPS\", headers=IH, json={\"trades\": 0})\nboth = api.post(\"/internal/fleet/KEY-VPS\", headers=IH, json={\"trades\": 1, \"relay\": 1})\nr2 = ingest(\"KEY-VPS\", \"HW-VPS\", [{\"seq\": 2, \"ts\": t, \"kind\": \"TRADE_ENTRY\", \"data\": TMA[\"data\"]}])\nafter_off = len(trade_relay._buf)\nst = api.get(\"/internal/fleet\", headers=IH).json()\ncheck(\"TC-FLTRD-0009 a LIVE trade a machine reports is buffered for the channel; License Admin's trades switch (trades 0/1, \"\n      \"alone — with another change 400) stops it; the fleet list shows it\",\n      r1.status_code == 200 and buffered == 1 and off.status_code == 200 and both.status_code == 400\n      and r2.status_code == 200 and after_off == 1 and st[\"fleet\"][\"KEY-VPS\"][\"trades\"] == 0\n      and off.json()[\"fleet\"][\"trades\"] == 0, (r1.text, buffered, off.text, both.text, after_off, st))\n\ningest(\"KEY-RAVI\", \"HW-RAVI\", [])\nwith store.conn() as c:\n    c.execute(\"UPDATE devices SET relay=0 WHERE key='KEY-VPS'\")\n    c.execute(\"UPDATE devices SET relay=1 WHERE key='KEY-RAVI'\")\n    c.execute(\"ALTER TABLE devices DROP COLUMN trades\")\nstore.init_db()\nfl = store.fleet_statuses()\ncheck(\"TC-FLTRD-0010 the new switch starts as each machine's alert switch is (relay off → trades off), new machines ON\",\n      fl[\"KEY-VPS\"][\"trades\"] == 0 and fl[\"KEY-RAVI\"][\"trades\"] == 1, {k: v.get(\"trades\") for k, v in fl.items()})\n\nuv.should_exit = True\nimport shutil   # noqa: E402\nshutil.rmtree(TMP, ignore_errors=True)\nprint(f\"\\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})\")\nsys.exit(1 if FAILS else 0)\n"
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
