#!/usr/bin/env python3
"""REMOTE_UPDATE_20261216 — TD-255: update, roll back and restart a VPS from the Fleet portal and Telegram.

App (backend/app/monitor/support.py): support-door kinds 'update' (install the version Min App Ver names, through
scalp-updater) and 'rollback' (back to the version before) — VPS only; refused in market hours (Mon–Fri 09:00–15:35
IST) or with a LIVE leg open unless confirm: true; the answer ships first, the updater's request is written 8 s later.
Health shows vps_update; the snapshot says vps; /system/version says managed_remotely and the UI's Update banner is
gone on a VPS (frontend/src/components/UpdateBanner.jsx). The desktop app is unchanged.
Updater (vps/scalp_vps_update.py): serve-request also takes {"action": "rollback"}.
Portal: Fleet rows show each machine's version and an 'Update available · v<Min App Ver>' tag (Min App Ver only, no
longer GitHub's latest) linking to Support → Actions, which gets 'Update the app': Update to v… and restart / Roll back.
Telegram: /update, /rollback, /restart <machine> (add 'force'), with Yes / Cancel; after /update the bot says when the
machine is back on the new version. Docs: docs/TELEGRAM_COMMANDS.md, docs/VPS_MODE.md (10a-2).
Release the app (machines) and redeploy the Fleet Monitor. A VPS needs one update by hand to get this.
Tests TC-SUP-0029..0035, TC-VPS-0033, TC-MONSRV-0141..0143 (0093 text), TC-TGCMD-0015..0018 (0014 menu).
Run: python3 apply_remote_update.py   ·   --rollback undoes."""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'REMOTE_UPDATE_20261216'
PARENT = 'TG_COMMANDS_20261215'
PARENT_FILE = 'monitor_server/tg_commands.py'
TESTS = [
 [
  "backend",
  [
   "python3",
   "app/monitor/test_monitor_support.py"
  ]
 ],
 [
  "vps",
  [
   "python3",
   "test_vps_update.py"
  ]
 ],
 [
  "monitor_server",
  [
   "python3",
   "test_tg_commands.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "backend/app/license/version_check.py": [
  [
   "        \"message\": version_state.MESSAGE,\n    }",
   "        \"message\": version_state.MESSAGE,\n        # ── REMOTE_UPDATE_20261216 ── (TD-255) a VPS is updated from the Fleet portal / Telegram: no banner\n        \"managed_remotely\": os.getenv(\"SCALP_SUPERVISED\", \"\").strip().lower() == \"systemd\",\n    }",
   1
  ]
 ],
 "backend/app/monitor/snapshot.py": [
  [
   "\nimport time\n",
   "\nimport os   # ── REMOTE_UPDATE_20261216 ──\nimport time\n",
   1
  ],
  [
   "                \"rows\": rows, \"legs\": legs[:MAX_LEGS],\n                \"warnings\": [str(w)[:200] for w in (list(feed.get(\"warnings\") or []) + warns)][:20]}\n    except Exception as e:\n",
   "                \"rows\": rows, \"legs\": legs[:MAX_LEGS],\n                \"warnings\": [str(w)[:200] for w in (list(feed.get(\"warnings\") or []) + warns)][:20],\n                \"vps\": os.getenv(\"SCALP_SUPERVISED\", \"\").strip().lower() == \"systemd\"}   # ── REMOTE_UPDATE_20261216 ──\n    except Exception as e:\n",
   1
  ]
 ],
 "backend/app/monitor/support.py": [
  [
   "#             laptop). Refused while a LIVE leg is open unless \"confirm\": true.\n#\n",
   "#             laptop). Refused while a LIVE leg is open unless \"confirm\": true.\n#   update    # ── REMOTE_UPDATE_20261216 ── (TD-255) VPS only: install the version\n#             the licence server offers (Min App Ver) and restart, through\n#             scalp-updater. Refused in market hours (Mon–Fri 09:00–15:35 IST)\n#             or with a LIVE leg open unless \"confirm\": true. A desktop app\n#             refuses: it updates from its own banner.\n#   rollback  VPS only: back to the version installed before; same guards.\n#\n",
   1
  ],
  [
   "\nKINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\")   # ── TG_COMMANDS_20261215 ── kill = /exitall\nMAX_AGE_S = 600                 # a request expires 10 min after the portal made it\n",
   "\nKINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\",   # ── TG_COMMANDS_20261215 ── kill = /exitall\n         \"update\", \"rollback\")                                  # ── REMOTE_UPDATE_20261216 ── VPS only\nMAX_AGE_S = 600                 # a request expires 10 min after the portal made it\n",
   1
  ],
  [
   "    out[\"memory\"] = _memory()   # ── HEALTH_MEM_20261216 ──\n    try:\n",
   "    out[\"memory\"] = _memory()   # ── HEALTH_MEM_20261216 ──\n    try:   # ── REMOTE_UPDATE_20261216 ── a VPS: the last update / roll-back and whether one can go back\n        from app.api import vps_update_routes as VU\n        if VU.supervised():\n            st = VU.read_status()\n            prev = (_read_json(VU.vps_dir() / \"update-state.json\", {}) or {}).get(\"previous\")\n            out[\"vps_update\"] = {\"state\": st.get(\"state\"), \"message\": str(st.get(\"message\") or \"\")[:200],\n                                 \"to_version\": st.get(\"to_version\"), \"previous\": prev}\n    except Exception:\n        pass\n    try:\n",
   1
  ],
  [
   "\n# ── TG_COMMANDS_20261215 ── (TD-236) /exitall from the admins' Telegram group: the app's own KILL on every LIVE strategy\n",
   "\n# ── REMOTE_UPDATE_20261216 ── (TD-255) update / roll back a VPS from the portal or Telegram\nMARKET_OPEN_IST = (9, 0)\nMARKET_CLOSE_IST = (15, 35)\n\n\ndef _market_hours(now: Optional[float] = None) -> bool:\n    t = datetime.fromtimestamp(time.time() if now is None else now, _IST)\n    return t.weekday() < 5 and MARKET_OPEN_IST <= (t.hour, t.minute) < MARKET_CLOSE_IST\n\n\ndef _update_guard(args: Dict[str, Any], what: str) -> Optional[int]:\n    \"\"\"Refuses (ValueError) off a VPS, while an update runs, in market hours or with LIVE legs open unless\n    confirmed; returns the open LIVE legs.\"\"\"\n    from app.api import vps_update_routes as VU\n    if not VU.supervised():\n        raise ValueError(f\"refused: only a VPS install can {what} remotely; a desktop app updates from its own banner\")\n    if (VU.vps_dir() / \"update-request.json\").exists() or VU.read_status().get(\"state\") in VU.RUNNING_STATES:\n        raise ValueError(\"refused: an update is already in progress on this server\")\n    confirm = args.get(\"confirm\") is True\n    n = _open_live_legs()\n    if not confirm and _market_hours():\n        raise ValueError(f\"refused: market hours (09:00–15:35 IST) — {what} restarts the app and its strategies; \"\n                         \"send confirm: true to do it anyway\")\n    if n and not confirm:\n        raise ValueError(f\"refused: {n} LIVE leg(s) open on this machine; send confirm: true to {what} anyway\")\n    return n\n\n\ndef _write_request_later(body: Dict[str, Any], by: str, what: str) -> None:\n    \"\"\"The request file starts scalp-updater at once (it restarts the app): write it a few seconds on, so this\n    answer ships first.\"\"\"\n    from app.api import vps_update_routes as VU\n\n    def go() -> None:\n        try:\n            d = VU.vps_dir()\n            d.mkdir(parents=True, exist_ok=True)\n            tmp = d / f\".update-request.{os.getpid()}\"\n            tmp.write_text(json.dumps(body))\n            os.replace(tmp, d / \"update-request.json\")\n            write_audit_log(f\"[SUPPORT][VPS_UPDATE] {what} requested by support ({by}): {json.dumps(body)}\"[:400])\n        except Exception as e:\n            write_audit_log(f\"[SUPPORT][VPS_UPDATE] {what} request could not be written: {e!r}\"[:300])\n\n    t = threading.Timer(UPDATE_DELAY_S, go)\n    t.daemon = True\n    t.start()\n\n\nUPDATE_DELAY_S = RESTART_DELAY_S\n\n\ndef do_update(args: Dict[str, Any], by: str) -> Dict[str, Any]:\n    \"\"\"Install the version the licence server offers (Min App Ver), or the one named.\"\"\"\n    from app.api import vps_update_routes as VU\n    n = _update_guard(args, \"update\")\n    cur = VU.current_version()\n    want = str(args.get(\"version\") or \"\").strip().lstrip(\"vV\") or VU.latest_version(force=True)\n    if not want:\n        raise ValueError(f\"refused: no update is offered — Min App Ver (License Admin) is not above v{cur}\")\n    if VU._vtuple(want) is None:\n        raise ValueError(f\"not a version: {want!r}\")\n    if want == cur:\n        raise ValueError(f\"refused: already running v{cur}\")\n    _write_request_later({\"version\": want, \"requested_at\": datetime.now(_IST).strftime(\"%Y-%m-%dT%H:%M:%S%z\"),\n                          \"from_version\": cur, \"by\": by}, by, f\"update to v{want}\")\n    try:\n        add_notice(f\"Updating to v{want}: the app restarts in a few minutes (asked by support)\", by)\n    except Exception:\n        pass\n    return {\"requested\": True, \"action\": \"update\", \"from_version\": cur, \"to_version\": want,\n            \"starts_in_s\": UPDATE_DELAY_S, \"open_live_legs\": n}\n\n\ndef do_rollback(args: Dict[str, Any], by: str) -> Dict[str, Any]:\n    \"\"\"Back to the version installed before this one (scalp-update rollback).\"\"\"\n    from app.api import vps_update_routes as VU\n    n = _update_guard(args, \"roll back\")\n    cur = VU.current_version()\n    st = _read_json(VU.vps_dir() / \"update-state.json\", {}) or {}\n    prev = str(st.get(\"previous\") or \"\")\n    if not prev or prev == cur:\n        raise ValueError(\"refused: there is no previous version on this server\")\n    _write_request_later({\"action\": \"rollback\", \"requested_at\": datetime.now(_IST).strftime(\"%Y-%m-%dT%H:%M:%S%z\"),\n                          \"from_version\": cur, \"to_version\": prev, \"by\": by}, by, f\"roll back to v{prev}\")\n    try:\n        add_notice(f\"Going back to v{prev}: the app restarts in a minute (asked by support)\", by)\n    except Exception:\n        pass\n    return {\"requested\": True, \"action\": \"rollback\", \"from_version\": cur, \"to_version\": prev,\n            \"starts_in_s\": UPDATE_DELAY_S, \"open_live_legs\": n}\n\n\n# ── TG_COMMANDS_20261215 ── (TD-236) /exitall from the admins' Telegram group: the app's own KILL on every LIVE strategy\n",
   1
  ],
  [
   "            data = do_kill(args, by)\n        else:\n",
   "            data = do_kill(args, by)\n        elif kind == \"update\":   # ── REMOTE_UPDATE_20261216 ──\n            data = do_update(args, by)\n        elif kind == \"rollback\":   # ── REMOTE_UPDATE_20261216 ──\n            data = do_rollback(args, by)\n        else:\n",
   1
  ]
 ],
 "backend/app/monitor/test_monitor_support.py": [
  [
   "# backend/app/monitor/test_monitor_support.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)\n# The support door: signatures, the five kinds, the allow-list, the user's switch, the shipper's carry.\n#   cd backend && SCALP_TEST_MODE=1 python3 app/monitor/test_monitor_support.py\n",
   "# backend/app/monitor/test_monitor_support.py — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)\n# The support door: signatures, the five kinds (+ update / rollback, REMOTE_UPDATE_20261216 TC-SUP-0029…0035), the allow-list, the user's switch, the shipper's carry.\n#   cd backend && SCALP_TEST_MODE=1 python3 app/monitor/test_monitor_support.py\n",
   1
  ],
  [
   "\nprint()\n",
   "\n# ── REMOTE_UPDATE_20261216 ── (TD-255) update / roll back a VPS from the portal or Telegram\nfrom datetime import datetime as _dt   # noqa: E402\nfrom app.api import vps_update_routes as VU   # noqa: E402\nfrom app.license import version_check   # noqa: E402\nIST = support._IST\nmh = [support._market_hours(_dt(2026, 12, 16, 10, 0, tzinfo=IST).timestamp()),\n      support._market_hours(_dt(2026, 12, 16, 15, 34, tzinfo=IST).timestamp()),\n      support._market_hours(_dt(2026, 12, 16, 15, 35, tzinfo=IST).timestamp()),\n      support._market_hours(_dt(2026, 12, 16, 8, 59, tzinfo=IST).timestamp()),\n      support._market_hours(_dt(2026, 12, 19, 10, 0, tzinfo=IST).timestamp())]\ncheck(\"TC-SUP-0029 market hours for a remote update = Mon–Fri 09:00–15:35 IST (Wed 10:00 and 15:34 yes; 15:35, 08:59, \"\n      \"Saturday no)\", mh == [True, True, False, False, False], mh)\n\nos.environ.pop(\"SCALP_SUPERVISED\", None)\nu0, b0 = ask(\"update\"), ask(\"rollback\")\ncheck(\"TC-SUP-0030 a desktop app refuses update and rollback (it updates from its own banner)\",\n      not u0[\"ok\"] and \"only a VPS\" in u0[\"error\"] and not b0[\"ok\"] and \"only a VPS\" in b0[\"error\"], (u0, b0))\n\nos.environ[\"SCALP_SUPERVISED\"] = \"systemd\"\nsupport.UPDATE_DELAY_S = 0.05\nVU.current_version = lambda: \"12.0.78\"\nVU.latest_version = lambda force=False: \"12.0.79\"\nreqf = VU.vps_dir() / \"update-request.json\"\nsupport._market_hours = lambda now=None: True\nm1 = ask(\"update\")\nsupport._market_hours = lambda now=None: False\nsupport._open_live_legs = lambda: 2\nm2 = ask(\"update\")\nm3 = ask(\"rollback\")\ncheck(\"TC-SUP-0031 on a VPS, update / rollback are refused in market hours and with LIVE legs open unless confirmed; \"\n      \"nothing is asked of the updater\",\n      not m1[\"ok\"] and \"market hours\" in m1[\"error\"] and not m2[\"ok\"] and \"2 LIVE\" in m2[\"error\"]\n      and not m3[\"ok\"] and \"2 LIVE\" in m3[\"error\"] and not reqf.exists(), (m1, m2, m3))\n\nu1 = ask(\"update\", {\"confirm\": True})\nearly = reqf.exists()\ntime.sleep(0.4)\nbody = json.loads(reqf.read_text()) if reqf.exists() else {}\nu2 = ask(\"update\", {\"confirm\": True})\ncheck(\"TC-SUP-0032 update (confirmed): answers at once with v12.0.78 → v12.0.79 (Min App Ver), writes the updater's \"\n      \"request a moment later (so the answer ships first), and a second one while it is pending is refused\",\n      u1[\"ok\"] and u1[\"data\"][\"to_version\"] == \"12.0.79\" and u1[\"data\"][\"from_version\"] == \"12.0.78\"\n      and u1[\"data\"][\"open_live_legs\"] == 2 and not early and body.get(\"version\") == \"12.0.79\"\n      and body.get(\"by\") == \"anbu\" and not body.get(\"action\") and not u2[\"ok\"] and \"in progress\" in u2[\"error\"],\n      (u1, early, body, u2))\n\nreqf.unlink()\nsupport._open_live_legs = lambda: 0\nVU.latest_version = lambda force=False: None\nn1 = ask(\"update\")\nVU.latest_version = lambda force=False: \"12.0.78\"\nn2 = ask(\"update\")\ncheck(\"TC-SUP-0033 update: no version offered (Min App Ver not above the running one) or the same version = refused\",\n      not n1[\"ok\"] and \"no update is offered\" in n1[\"error\"] and not n2[\"ok\"] and \"already running\" in n2[\"error\"]\n      and not reqf.exists(), (n1, n2))\n\nr0 = ask(\"rollback\")\n(VU.vps_dir() / \"update-state.json\").write_text(json.dumps({\"current\": \"12.0.78\", \"previous\": \"12.0.76\"}))\nr1 = ask(\"rollback\")\ntime.sleep(0.4)\nrb = json.loads(reqf.read_text()) if reqf.exists() else {}\ncheck(\"TC-SUP-0034 rollback: refused with no previous version; else the updater is asked \"\n      \"{action: rollback} back to v12.0.76\",\n      not r0[\"ok\"] and \"no previous\" in r0[\"error\"] and r1[\"ok\"] and r1[\"data\"][\"to_version\"] == \"12.0.76\"\n      and rb.get(\"action\") == \"rollback\" and rb.get(\"to_version\") == \"12.0.76\", (r0, r1, rb))\nreqf.unlink()\n\nh = ask(\"health\")\nvs = version_check.snapshot()\nos.environ.pop(\"SCALP_SUPERVISED\", None)\nvs2 = version_check.snapshot()\ncheck(\"TC-SUP-0035 a VPS reports its updater (health.vps_update with the version it can go back to) and tells the UI \"\n      \"to show no update banner (/system/version managed_remotely); a desktop app does not\",\n      h[\"ok\"] and (h[\"data\"].get(\"vps_update\") or {}).get(\"previous\") == \"12.0.76\"\n      and vs.get(\"managed_remotely\") is True and vs2.get(\"managed_remotely\") is False, (h.get(\"data\", {}).get(\"vps_update\"), vs, vs2))\n\nprint()\n",
   1
  ]
 ],
 "docs/TELEGRAM_COMMANDS.md": [
  [
   "| `/exitall vps` | The app's KILL on every LIVE strategy of that machine: close every live position in the strategy's own safe order, cancel its GTTs, check flat, then switch it to PAPER |\n| `/help` | The list |\n",
   "| `/exitall vps` | The app's KILL on every LIVE strategy of that machine: close every live position in the strategy's own safe order, cancel its GTTs, check flat, then switch it to PAPER |\n| `/update vps` | A VPS installs the version Min App Ver names (License Admin) and restarts; the bot says when it reports the new version (REMOTE_UPDATE_20261216, TD-255) |\n| `/rollback vps` | A VPS goes back to the version it ran before |\n| `/restart vps` | The app restarts (systemd on a VPS, the relauncher on a laptop) |\n| `/help` | The list |\n",
   1
  ],
  [
   "\n`/exitall` needs the app release after v12.0.72 on the machine. An older app answers that it is too\n",
   "\n`/update`, `/rollback` and `/restart` ask the same way. `/update` and `/rollback` are refused in market\nhours (Mon–Fri 09:00–15:35 IST) or with a LIVE leg open, and `/restart` with a LIVE leg open; add\n`force` (`/update vps force`) to do it anyway. A desktop app refuses `/update` and `/rollback`: it\nupdates from its own banner. After `/update` the bot waits up to 20 minutes for the machine to report\nthe new version. They need the app release after v12.0.78 on the machine.\n\n`/exitall` needs the app release after v12.0.72 on the machine. An older app answers that it is too\n",
   1
  ]
 ],
 "docs/VPS_MODE.md": [
  [
   "\n### 10a. What phases 1–3 built (VPS_UPDATER_20261208, TD-171)\n",
   "\n### 10a-2. Updates from the Fleet portal (REMOTE_UPDATE_20261216, TD-255)\n\nFrom the release after v12.0.78 a VPS is updated by an admin, not by its user:\n\n- **Fleet page**: every machine shows its version; one below **Min App Ver** (License Admin) has an\n  amber *Update available · v…* tag that opens its Support → Actions.\n- **Support → Actions → Update the app**: *Update to v… and restart* (only when behind) and *Roll back\n  to the previous version*. The app checks again: VPS only, the version is Min App Ver, and it refuses\n  in market hours (Mon–Fri 09:00–15:35 IST) or with a LIVE leg open unless the box is ticked. It answers\n  first, then writes `update-request.json` (`{\"action\": \"rollback\"}` for a roll-back) for\n  `scalp-updater`, which installs, restarts, checks health and goes back by itself on a failure.\n- **Telegram**: `/update vps`, `/rollback vps`, `/restart vps` (add `force` to override the guards).\n- The app's **Update banner is gone on a VPS** (`/system/version` says `managed_remotely`). The desktop\n  app is unchanged.\n- Health (Support → Health) shows `vps_update`: the last update's state and the version it can go back to.\n\n### 10a. What phases 1–3 built (VPS_UPDATER_20261208, TD-171)\n",
   1
  ]
 ],
 "frontend/src/components/UpdateBanner.jsx": [
  [
   "\n  // >>> MIN_VERSION_GATE_20260826 BEGIN <<<\n",
   "\n  // >>> REMOTE_UPDATE_20261216 BEGIN <<<\n  // (TD-255) An app on a VPS is updated from the Fleet portal (Support → Actions) or Telegram (/update): no banner\n  // here. The backend says so on /system/version (managed_remotely) before the VPS check answers, so it never flashes.\n  if (vps || (advisory && advisory.managed_remotely)) return null;\n  // >>> REMOTE_UPDATE_20261216 END <<<\n\n  // >>> MIN_VERSION_GATE_20260826 BEGIN <<<\n",
   1
  ]
 ],
 "monitor_server/pages.py": [
  [
   "\ndef update_tag(ver: Optional[str], minimum: Optional[str]) -> str:\n    \"\"\"── FLEET_OUTDATED_WIDE_20261130 ── the amber \"Update\" tag on a machine that runs an old version.\"\"\"\n    if not out_of_date(ver, minimum):\n        return \"\"\n    return f'<span class=\"tag t-warn\" title=\"latest is v{e(minimum)}\">Update · v{e(ver)}</span>'\n\n",
   "\ndef update_tag(ver: Optional[str], minimum: Optional[str], key: str = \"\") -> str:\n    \"\"\"── FLEET_OUTDATED_WIDE_20261130 ── the amber \"Update\" tag on a machine that runs an old version.\n    ── REMOTE_UPDATE_20261216 ── (TD-255) \"Update available · v<Min App Ver>\", a link to the machine's Support → Actions.\"\"\"\n    if not out_of_date(ver, minimum):\n        return \"\"\n    tag = (f'<span class=\"tag t-warn\" title=\"runs v{e(ver)}; Min App Ver (License Admin) is v{e(minimum)}\">'\n           f'Update available · v{e(minimum)}</span>')\n    return f'<a href=\"/machine/{e(key)}/support?tab=actions\">{tag}</a>' if key else tag\n\n",
   1
  ],
  [
   "            tags += f'<span class=\"tag {\"t-bad\" if st_cls == \"bad\" else \"t-warn\"}\">{st_txt}</span>'\n        tags += update_tag(d.get(\"app_version\"), min_version)   # ── FLEET_OUTDATED_WIDE_20261130 ──\n        kite = kite_chip(m[\"broker\"], now) if (isinstance(m[\"broker\"], dict) and not m[\"broker\"].get(\"trade_ready\")) else \"\"\n        if m[\"n_un\"]:\n            tags += (f'<a href=\"/alerts?{urlencode({\"device\": key, \"unacked\": \"1\", \"days\": \"7\"})}\">'\n                     f'<span class=\"tag t-bad\">{m[\"n_un\"]} alert{\"\" if m[\"n_un\"] == 1 else \"s\"}</span></a>')\n        k_ok = isinstance(m[\"broker\"], dict) and m[\"broker\"].get(\"trade_ready\")\n        sub = (f'{\"updated \" + ago(m[\"s\"].get(\"ts\"), now) if m[\"s\"] else \"no report yet\"}'\n               + (\" · Kite ✓\" if k_ok else \"\")\n",
   "            tags += f'<span class=\"tag {\"t-bad\" if st_cls == \"bad\" else \"t-warn\"}\">{st_txt}</span>'\n        tags += update_tag(d.get(\"app_version\"), min_version, key)   # ── FLEET_OUTDATED_WIDE_20261130 / REMOTE_UPDATE_20261216 ──\n        kite = kite_chip(m[\"broker\"], now) if (isinstance(m[\"broker\"], dict) and not m[\"broker\"].get(\"trade_ready\")) else \"\"\n        if m[\"n_un\"]:\n            tags += (f'<a href=\"/alerts?{urlencode({\"device\": key, \"unacked\": \"1\", \"days\": \"7\"})}\">'\n                     f'<span class=\"tag t-bad\">{m[\"n_un\"]} alert{\"\" if m[\"n_un\"] == 1 else \"s\"}</span></a>')\n        k_ok = isinstance(m[\"broker\"], dict) and m[\"broker\"].get(\"trade_ready\")\n        sub = (f'v{e(d.get(\"app_version\") or \"?\")} · '   # ── REMOTE_UPDATE_20261216 ── each machine's version\n               + f'{\"updated \" + ago(m[\"s\"].get(\"ts\"), now) if m[\"s\"] else \"no report yet\"}'\n               + (\" · Kite ✓\" if k_ok else \"\")\n",
   1
  ],
  [
   "    head = (f'<div class=\"mhead\"><div><a class=\"back\" href=\"/\">← Fleet</a><h1><span class=\"dot d-{st_cls}\"></span>{e(d[\"label\"])}'\n            f'<span class=\"badge b-{st_cls}\">{st_txt}</span>{kite_chip(broker, now)}{update_tag(d.get(\"app_version\"), min_version)}'\n            + (f'<a href=\"/alerts?{urlencode({\"device\": key, \"unacked\": \"1\", \"days\": \"7\"})}\"><span class=\"tag t-bad\">{n_un} unacknowledged</span></a>' if n_un else \"\")\n",
   "    head = (f'<div class=\"mhead\"><div><a class=\"back\" href=\"/\">← Fleet</a><h1><span class=\"dot d-{st_cls}\"></span>{e(d[\"label\"])}'\n            f'<span class=\"badge b-{st_cls}\">{st_txt}</span>{kite_chip(broker, now)}{update_tag(d.get(\"app_version\"), min_version, d[\"key\"])}'\n            + (f'<a href=\"/alerts?{urlencode({\"device\": key, \"unacked\": \"1\", \"days\": \"7\"})}\"><span class=\"tag t-bad\">{n_un} unacknowledged</span></a>' if n_un else \"\")\n",
   1
  ],
  [
   "                f' · open LIVE legs: {e(d.get(\"open_live_legs\"))} · {e(d.get(\"supervised\"))}</div></div>')\n    if k == \"settings\":\n        return f'<div class=\"rbox\">{head}{_pre(d)}</div>'\n    return f'<div class=\"rbox\">{head}{_pre(d)}</div>'\n\n",
   "                f' · open LIVE legs: {e(d.get(\"open_live_legs\"))} · {e(d.get(\"supervised\"))}</div></div>')\n    if k in (\"update\", \"rollback\"):   # ── REMOTE_UPDATE_20261216 ──\n        verb = \"update\" if k == \"update\" else \"roll-back\"\n        return (f'<div class=\"rbox\">{head}<div class=\"warnbox ok\">✓ {verb} v{e(d.get(\"from_version\"))} → <b>v{e(d.get(\"to_version\"))}</b>'\n                f' asked · the updater starts in {e(d.get(\"starts_in_s\"))} s, then the app restarts (a few minutes); the version'\n                f' on the Fleet page changes when it is back · open LIVE legs: {e(d.get(\"open_live_legs\"))}</div></div>')\n    if k == \"settings\":\n        return f'<div class=\"rbox\">{head}{_pre(d)}</div>'\n    return f'<div class=\"rbox\">{head}{_pre(d)}</div>'\n\n\ndef _update_box(d, csrf: str, act: str, min_version: Optional[str], is_vps) -> str:\n    \"\"\"── REMOTE_UPDATE_20261216 ── (TD-255) Support → Actions: update a VPS to Min App Ver, or roll it back (the app checks again).\"\"\"\n    ver = d.get(\"app_version\")\n    if is_vps is False:\n        return ('<div class=\"box\"><h4>UPDATE THE APP</h4><div class=\"pad\"><p class=\"muted small\">This machine runs the desktop app '\n                f'(v{e(ver or \"?\")}): it updates from its own Update banner when Min App Ver asks for it.</p></div></div>')\n    behind = out_of_date(ver, min_version)\n    state = (f'runs <b>v{e(ver or \"?\")}</b> · Min App Ver <b>v{e(min_version or \"?\")}</b>'\n             + (' · <span class=\"tag t-warn\">update available</span>' if behind else \" · up to date\"))\n    tick = ('<label class=\"chk\"><input type=\"checkbox\" name=\"confirm\" value=\"1\"> also in market hours / with LIVE positions open'\n            '</label>')\n    upd = (f'<form class=\"filters keep\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"update\">{tick}'\n           f'<button class=\"p\">Update to v{e(min_version)} and restart</button></form>' if behind else \"\")\n    back = (f'<form class=\"filters keep\" method=\"post\" action=\"{act}\">{csrf}<input type=\"hidden\" name=\"kind\" value=\"rollback\">{tick}'\n            '<button class=\"danger\">Roll back to the previous version</button></form>')\n    return (f'<div class=\"box\"><h4>UPDATE THE APP <span class=\"muted\">VPS</span></h4><div class=\"pad\"><p>{state}</p>{upd}{back}'\n            '<p class=\"muted small\">The server downloads the release, checks its signature, installs it beside the running '\n            'one, restarts and checks health; it goes back by itself if the new version does not come up. The version offered '\n            'is Min App Ver (License Admin). Refused in market hours (Mon–Fri 09:00–15:35 IST) or with a LIVE leg open unless '\n            'ticked.' + (\"\" if is_vps else \" This app does not say whether it is a VPS: a desktop app refuses.\")\n            + '</p></div></div>')\n\n",
   1
  ],
  [
   "                 partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None, refreshing=False, pick=None,\n                 link_code: str = \"\", tg_links=()) -> str:\n    key = d[\"key\"]\n",
   "                 partial: bool = False, error: str = \"\", new_token: str = \"\", devs=(), sreq=None, setres=None, refreshing=False, pick=None,\n                 link_code: str = \"\", tg_links=(), min_version: Optional[str] = None, is_vps=None) -> str:   # ── REMOTE_UPDATE_20261216 ──\n    key = d[\"key\"]\n",
   1
  ],
  [
   "        form += _tg_box(key, csrf, tg_links)   # ── TG_COMMANDS_20261215 ──\n        results = _results_box(reqs, now, \"No restart or change yet.\")\n",
   "        form += _tg_box(key, csrf, tg_links)   # ── TG_COMMANDS_20261215 ──\n        form = _update_box(d, csrf, act, min_version, is_vps) + form   # ── REMOTE_UPDATE_20261216 ──\n        results = _results_box(reqs, now, \"No restart or change yet.\")\n",
   1
  ]
 ],
 "monitor_server/server.py": [
  [
   "    \"MONSRV_LATEST_URLS\",\n    \"https://github.com/anbu101/scalp-releases/releases/latest/download/latest-darwin-aarch64.json\"\n    \" http://127.0.0.1:9100/min_version\").split() if u]\n_latest_cache = {\"at\": 0.0, \"v\": None, \"ok\": False}\n",
   "    \"MONSRV_LATEST_URLS\",\n    \"http://127.0.0.1:9100/min_version\").split() if u]\n# ── REMOTE_UPDATE_20261216 ── (TD-255) the version a machine should run is the licence server's Min App Ver only (what License Admin\n# sets, and what the apps are offered); a release on GitHub alone no longer marks the fleet out of date.\n_latest_cache = {\"at\": 0.0, \"v\": None, \"ok\": False}\n",
   1
  ],
  [
   "        tab = \"health\"\n    kinds = {\"health\": [\"health\"], \"logs\": [\"logs\"], \"actions\": [\"set\", \"restart\"]}.get(tab)\n    reqs = support.listing(d[\"key\"], kinds, limit=8) if kinds else []\n",
   "        tab = \"health\"\n    kinds = {\"health\": [\"health\"], \"logs\": [\"logs\"], \"actions\": [\"set\", \"restart\", \"update\", \"rollback\"]}.get(tab)   # ── REMOTE_UPDATE_20261216 ──\n    reqs = support.listing(d[\"key\"], kinds, limit=8) if kinds else []\n",
   1
  ],
  [
   "                              tg_links=(tg_commands.links_for(u[\"username\"]) if (tab == \"actions\" and is_admin) else []),\n                              pick=pick or (request.query_params.get(\"s\") or \"\").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 / SUPPORT_SAVE_ERR_20261215 ──\n",
   "                              tg_links=(tg_commands.links_for(u[\"username\"]) if (tab == \"actions\" and is_admin) else []),\n                              min_version=(_min_version(now) if tab == \"actions\" else None),   # ── REMOTE_UPDATE_20261216 ──\n                              is_vps=((snap.get(\"data\") or {}).get(\"vps\") if isinstance(snap.get(\"data\"), dict) else None),\n                              pick=pick or (request.query_params.get(\"s\") or \"\").strip().upper() or None)   # ── SUPPORT_RAIL_20261215 / SUPPORT_SAVE_ERR_20261215 ──\n",
   1
  ],
  [
   "    if kind == \"restart\":\n        return {\"confirm\": f.get(\"confirm\")}\n",
   "    if kind == \"restart\":\n        return {\"confirm\": f.get(\"confirm\")}\n    if kind in (\"update\", \"rollback\"):   # ── REMOTE_UPDATE_20261216 ── the version is the app's call (Min App Ver), never the form's\n        return {\"confirm\": f.get(\"confirm\")}\n",
   1
  ],
  [
   "        return JSONResponse({\"ok\": False, \"error\": \"bad json\"}, status_code=400)\n    if who[\"scope\"] == \"read\" and str(body.get(\"kind\") or \"\") in (\"set\", \"restart\", \"kill\"):   # ── DEBUG_LINK_20261215 ──\n        return JSONResponse({\"ok\": False, \"error\": READ_ONLY}, status_code=403)\n",
   "        return JSONResponse({\"ok\": False, \"error\": \"bad json\"}, status_code=400)\n    if who[\"scope\"] == \"read\" and str(body.get(\"kind\") or \"\") in (\"set\", \"restart\", \"kill\", \"update\", \"rollback\"):   # ── DEBUG_LINK_20261215 / REMOTE_UPDATE_20261216 ──\n        return JSONResponse({\"ok\": False, \"error\": READ_ONLY}, status_code=403)\n",
   1
  ]
 ],
 "monitor_server/support.py": [
  [
   "\nKINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\")   # ── TG_COMMANDS_20261215 ── kill = /exitall (Telegram)\nMAX_AGE_S = 600\n",
   "\nKINDS = (\"logs\", \"settings\", \"health\", \"set\", \"restart\", \"kill\",   # ── TG_COMMANDS_20261215 ── kill = /exitall (Telegram)\n         \"update\", \"rollback\")                                  # ── REMOTE_UPDATE_20261216 ── (TD-255) VPS only\nMAX_AGE_S = 600\n",
   1
  ],
  [
   "TOKEN_PREFIX = \"sst_\"\nTAB_OF = {\"logs\": \"logs\", \"settings\": \"settings\", \"health\": \"health\", \"set\": \"actions\", \"restart\": \"actions\"}\n\n",
   "TOKEN_PREFIX = \"sst_\"\nTAB_OF = {\"logs\": \"logs\", \"settings\": \"settings\", \"health\": \"health\", \"set\": \"actions\", \"restart\": \"actions\",\n          \"update\": \"actions\", \"rollback\": \"actions\"}   # ── REMOTE_UPDATE_20261216 ──\n\n",
   1
  ],
  [
   "        return out\n    if kind == \"kill\":   # ── TG_COMMANDS_20261215 ──\n",
   "        return out\n    if kind in (\"update\", \"rollback\"):   # ── REMOTE_UPDATE_20261216 ── confirm = also in market hours / with LIVE legs open\n        if a.get(\"confirm\") in (True, 1, \"1\", \"on\", \"true\"):\n            out[\"confirm\"] = True\n        v = str(a.get(\"version\") or \"\").strip().lstrip(\"vV\")\n        if kind == \"update\" and v:\n            if not re.match(r\"^\\d+(\\.\\d+){1,3}$\", v):\n                raise ValueError(\"version looks wrong\")\n            out[\"version\"] = v\n        return out\n    if kind == \"kill\":   # ── TG_COMMANDS_20261215 ──\n",
   1
  ],
  [
   "        return \"restart\" + (\" (confirmed with LIVE legs open)\" if args.get(\"confirm\") else \"\")\n    if kind == \"logs\":\n",
   "        return \"restart\" + (\" (confirmed with LIVE legs open)\" if args.get(\"confirm\") else \"\")\n    if kind == \"update\":   # ── REMOTE_UPDATE_20261216 ──\n        return \"update to \" + (f\"v{args['version']}\" if args.get(\"version\") else \"Min App Ver\") + (\" (confirmed)\" if args.get(\"confirm\") else \"\")\n    if kind == \"rollback\":\n        return \"roll back to the previous version\" + (\" (confirmed)\" if args.get(\"confirm\") else \"\")\n    if kind == \"logs\":\n",
   1
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "n_in = len(store.devices())\ncheck(\"TC-MONSRV-0093 a machine on an older app version than the latest release shows an amber 'Update · v…' tag on the \"\n      \"fleet (desktop and phone rows) and on its own page, and 'Machines online' counts how many are out of date; a \"\n      \"machine on the latest shows none; when the latest cannot be read nothing is marked; the latest is the higher of \"\n      \"the release manifest and the licence server's min_version, read at most every 10 min, keeping the last good one\",\n      both == \"12.0.34\" and cached == \"12.0.34\" and fresh == \"12.0.35\" and only_min == \"12.0.33\" and kept == \"12.0.33\"\n      and unknown is None\n      and old_fleet.count(f\"Update · v{lv}\") >= 2 and f\"Update · v{lv}\" in old_mach and \"out of date\" in old_fleet\n      and f\"{n_in} out of date\" in old_fleet\n      and \"Update · v\" not in cur_fleet + cur_mach and \"out of date\" not in cur_fleet\n      and \"Update · v\" not in none_fleet and \"out of date\" not in none_fleet\n      and cmp93 == [True, False, False, True, True, False, False, False, False],\n",
   "n_in = len(store.devices())\ncheck(\"TC-MONSRV-0093 a machine on an older app version than the latest release shows an amber 'Update available · v<latest>' tag on the \"\n      \"fleet (desktop and phone rows) and on its own page, and 'Machines online' counts how many are out of date; a \"\n      \"machine on the latest shows none; when the latest cannot be read nothing is marked; the latest is the higher of \"\n      \"the release manifest and the licence server's min_version, read at most every 10 min, keeping the last good one\",\n      both == \"12.0.34\" and cached == \"12.0.34\" and fresh == \"12.0.35\" and only_min == \"12.0.33\" and kept == \"12.0.33\"\n      and unknown is None\n      and old_fleet.count(\"Update available · v999.0.0\") >= 2 and \"Update available · v999.0.0\" in old_mach   # ── REMOTE_UPDATE_20261216 ──\n      and \"out of date\" in old_fleet\n      and f\"{n_in} out of date\" in old_fleet\n      and \"Update available\" not in cur_fleet + cur_mach and \"out of date\" not in cur_fleet\n      and \"Update available\" not in none_fleet and \"out of date\" not in none_fleet\n      and cmp93 == [True, False, False, True, True, False, False, False, False],\n",
   1
  ],
  [
   "\nuv.should_exit = True\n",
   "\n# ── REMOTE_UPDATE_20261216 (TD-255) update / roll back a VPS from Support → Actions; each machine's version on the fleet ──\nlv141 = store.device(\"KEY-RAVI\")[\"app_version\"]\n_mv141 = server._min_version\nserver._min_version = lambda now=None: \"999.0.0\"\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [], \"totals\": {}, \"legs\": [], \"vps\": True}, time.time())\nfl141 = admin.get(\"/\").text\nact142 = admin.get(\"/machine/KEY-RAVI/support?tab=actions\").text\nu142 = admin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"update\", \"confirm\": \"1\", \"version\": \"1.2.3\"})\nrows142 = SUP.listing(\"KEY-RAVI\", [\"update\"], limit=5)\nb142 = admin.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": sup_csrf, \"kind\": \"rollback\"})\nrowsb142 = SUP.listing(\"KEY-RAVI\", [\"rollback\"], limit=5)\nvw142 = viewer.post(\"/machine/KEY-RAVI/support/ask\", data={\"csrf\": v_csrf, \"kind\": \"update\"})\nro142 = SUP.new_token(\"anbu\", \"cloud\", scope=\"read\")\napi142 = api.post(\"/api/v1/support/KEY-RAVI/ask\", json={\"kind\": \"update\", \"args\": {}},\n                  headers={\"Authorization\": f\"Bearer {ro142}\"})\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [], \"totals\": {}, \"legs\": [], \"vps\": False}, time.time())\ndesk142 = admin.get(\"/machine/KEY-RAVI/support?tab=actions\").text\nstore.store_snapshot(\"KEY-RAVI\", {\"rows\": [], \"totals\": {}, \"legs\": [], \"vps\": True}, time.time())\nserver._min_version = lambda now=None: lv141\ncur142 = admin.get(\"/machine/KEY-RAVI/support?tab=actions\").text\nserver._min_version = _mv141\ncheck(\"TC-MONSRV-0141 the fleet shows each machine's app version in its row, and a machine below Min App Ver an amber \"\n      \"'Update available · v<Min App Ver>' tag that opens its Support → Actions\",\n      f\"v{lv141} · \" in fl141 and \"Update available · v999.0.0\" in fl141\n      and '/machine/KEY-RAVI/support?tab=actions\"><span class=\"tag t-warn\"' in fl141, fl141[:300])\ncheck(\"TC-MONSRV-0142 Support → Actions on a VPS: 'UPDATE THE APP' with the running version and Min App Ver, 'Update to \"\n      \"v<Min App Ver> and restart' only when behind, 'Roll back'; a request carries only the confirm tick (the version is the \"\n      \"app's Min App Ver, never the form's); viewers and read-only tokens are refused; a desktop app shows a note, no buttons\",\n      \"UPDATE THE APP\" in act142 and \"Update to v999.0.0 and restart\" in act142 and \"Roll back to the previous version\" in act142\n      and u142.status_code == 303 and u142.headers[\"location\"].endswith(\"tab=actions\")\n      and rows142 and rows142[0][\"args\"] == {\"confirm\": True} and rows142[0][\"summary\"] == \"update to Min App Ver (confirmed)\"\n      and b142.status_code == 303 and rowsb142 and rowsb142[0][\"args\"] == {}\n      and rowsb142[0][\"summary\"] == \"roll back to the previous version\"\n      and vw142.status_code == 403 and api142.status_code == 403\n      and \"desktop app\" in desk142 and \"Update to v\" not in desk142 and \"Roll back to the previous\" not in desk142\n      and \"up to date\" in cur142 and \"Update to v\" not in cur142 and \"Roll back to the previous version\" in cur142,\n      (u142.status_code, rows142[:1], rowsb142[:1], vw142.status_code, api142.status_code))\nans143 = {\"id\": rows142[0][\"id\"], \"ok\": True, \"ts\": time.time(), \"kind\": \"update\",\n          \"data\": {\"requested\": True, \"action\": \"update\", \"from_version\": \"12.0.78\", \"to_version\": \"12.0.79\",\n                   \"starts_in_s\": 8, \"open_live_legs\": 0}}\ningest2(\"KEY-RAVI\", \"HW-RAVI\", support_results=[ans143])\npg143 = admin.get(\"/machine/KEY-RAVI/support?tab=actions\").text\ncheck(\"TC-MONSRV-0143 the machine's answer to an update shows on Support → Actions: 'update v12.0.78 → v12.0.79 asked', \"\n      \"when the updater starts, and that the Fleet page shows the new version when it is back\",\n      \"update v12.0.78 → <b>v12.0.79</b> asked\" in pg143 and \"the updater starts in 8 s\" in pg143, pg143[-2000:])\n\nuv.should_exit = True\n",
   1
  ]
 ],
 "monitor_server/test_tg_commands.py": [
  [
   "# monitor_server/test_tg_commands.py — ── TG_COMMANDS_20261215 ── (TD-236) TC-TGCMD-0001..0014\n# Telegram commands in the admins' group: /link, /status, /pause, /resume, /exitall with a confirm button, sent to\n",
   "# monitor_server/test_tg_commands.py — ── TG_COMMANDS_20261215 ── (TD-236) TC-TGCMD-0001..0014\n# ── REMOTE_UPDATE_20261216 ── (TD-255) TC-TGCMD-0015..0018 /update, /rollback, /restart\n# Telegram commands in the admins' group: /link, /status, /pause, /resume, /exitall with a confirm button, sent to\n",
   1
  ],
  [
   "ok = (r14 == \"status\" and \"Ravi VPS\" in said()[0] and r14b == \"refused: not linked\" and r14h == \"help\"\n      and \"/exitall\" in said()[-1] and names == [\"status\", \"pause\", \"resume\", \"exitall\", \"link\", \"help\"])\ncheck(\"TC-TGCMD-0014\", ok, \"in a private chat with the bot a linked admin's commands work and others are refused; \"\n      \"/help lists every command; the poller registers the commands for Telegram's '/' menu\", (r14, r14b, r14h, names))\n\nuv.should_exit = True\nn_ok = sum(RESULTS)\n",
   "ok = (r14 == \"status\" and \"Ravi VPS\" in said()[0] and r14b == \"refused: not linked\" and r14h == \"help\"\n      and \"/exitall\" in said()[-1] and names == [\"status\", \"pause\", \"resume\", \"exitall\", \"update\", \"rollback\", \"restart\", \"link\", \"help\"])   # ── REMOTE_UPDATE_20261216 ──\ncheck(\"TC-TGCMD-0014\", ok, \"in a private chat with the bot a linked admin's commands work and others are refused; \"\n      \"/help lists every command; the poller registers the commands for Telegram's '/' menu\", (r14, r14b, r14h, names))\n\nuv.should_exit = True\n# ── REMOTE_UPDATE_20261216 (TD-255) /update, /rollback, /restart ─────────────────────────────────\nKEY15 = \"SCLP-RAVI-AAAA-BBBB\"\n\n\ndef ask_yes(text):\n    CALLS.clear()\n    SPAWNED.clear()\n    T.handle_update(msg(text), CFG, spawn=spawn)\n    q = [p for m, p in CALLS if m == \"sendMessage\"][-1]\n    r = T.handle_update(press(q[\"reply_markup\"][\"inline_keyboard\"][0][0][\"callback_data\"]), CFG, spawn=spawn)\n    return q, r\n\n\nq15, y15 = ask_yes(\"/update vps\")\nr15 = support.listing(KEY15, [\"update\"], limit=5)\nq15f, y15f = ask_yes(\"/update ravi vps force\")\nr15f = support.listing(KEY15, [\"update\"], limit=5)\nok = (\"🔄\" in q15[\"text\"] and \"update <b>Ravi VPS</b>?\" in q15[\"text\"] and \"Min App Ver\" in q15[\"text\"]\n      and \"Refused in market hours\" in q15[\"text\"] and y15 == \"sent update\" and r15 and r15[0][\"args\"] == {}\n      and \"<b>force</b>\" in q15f[\"text\"] and y15f == \"sent update\" and r15f[0][\"args\"] == {\"confirm\": True}\n      and q15[\"reply_markup\"][\"inline_keyboard\"][0][0][\"text\"] == \"✅ Yes, update\")\ncheck(\"TC-TGCMD-0015\", ok, \"/update <machine> asks first (runs vX, installs Min App Ver, refused in market hours / with LIVE \"\n      \"legs unless 'force'); Yes queues an 'update' request; '/update <machine> force' sends confirm: true\",\n      (q15[\"text\"], y15, r15[:1], q15f[\"text\"], r15f[:1]))\n\nq16, y16 = ask_yes(\"/rollback vps\")\nq16r, y16r = ask_yes(\"/restart vps force\")\nrb16 = support.listing(KEY15, [\"rollback\"], limit=5)\nrs16 = support.listing(KEY15, [\"restart\"], limit=5)\nok = (y16 == \"sent rollback\" and rb16 and rb16[0][\"args\"] == {} and \"✅ Yes, roll back\" in json.dumps(q16, ensure_ascii=False)\n      and y16r == \"sent restart\" and rs16 and rs16[0][\"args\"] == {\"confirm\": True} and \"🔁\" in q16r[\"text\"])\ncheck(\"TC-TGCMD-0016\", ok, \"/rollback <machine> queues 'rollback'; /restart <machine> force queues 'restart' with confirm\",\n      (y16, rb16[:1], y16r, rs16[:1]))\n\nP = {\"cmd\": \"update\", \"label\": \"Ravi VPS\", \"key\": KEY15}\nt_ok = T.result_text(P, {\"status\": \"done\", \"result\": {\"ok\": True, \"data\": {\"from_version\": \"12.0.78\", \"to_version\": \"12.0.79\",\n                                                                          \"open_live_legs\": 0}}})\nt_mh = T.result_text(P, {\"status\": \"done\", \"result\": {\"ok\": False, \"error\": \"refused: market hours (09:00–15:35 IST) — update \"\n                                                                           \"restarts the app; send confirm: true to do it anyway\"}})\nt_old = T.result_text(P, {\"status\": \"done\", \"result\": {\"ok\": False, \"error\": \"unknown kind\"}})\nok = (\"updating v12.0.78 → <b>v12.0.79</b>\" in t_ok and \"I'll say when it is back\" in t_ok\n      and \"market hours\" in t_mh and \"<code>/update Ravi VPS force</code>\" in t_mh\n      and \"too old for /update\" in t_old)\ncheck(\"TC-TGCMD-0017\", ok, \"the answer: 'updating v12.0.78 → v12.0.79'; a market-hours refusal says to add force; an app \"\n      \"without remote updates is called too old\", (t_ok, t_mh, t_old))\n\nask_yes(\"/update vps force\")\nf, a = SPAWNED[0]\nrid18 = a[4]\nsupport.store_results(KEY15, [{\"id\": rid18, \"ok\": True, \"kind\": \"update\", \"ts\": time.time(),\n                               \"data\": {\"from_version\": \"12.0.78\", \"to_version\": \"12.0.79\", \"open_live_legs\": 0}}])\nclk = [time.time()]\nwith store.conn() as c:\n    c.execute(\"UPDATE devices SET app_version='12.0.79', last_seen=? WHERE key=?\", (clk[0] + 60, KEY15))\nCALLS.clear()\nf(*a, sleep=lambda s: clk.__setitem__(0, clk[0] + s), clock=lambda: clk[0])\nback = said()[:]\nask_yes(\"/update vps force\")\nf, a = SPAWNED[0]\nsupport.store_results(KEY15, [{\"id\": a[4], \"ok\": True, \"kind\": \"update\", \"ts\": time.time(),\n                               \"data\": {\"from_version\": \"12.0.79\", \"to_version\": \"12.0.80\", \"open_live_legs\": 0}}])\nCALLS.clear()\nclk[0] = time.time()\nf(*a, sleep=lambda s: clk.__setitem__(0, clk[0] + s), clock=lambda: clk[0])\nstuck = said()[:]\nok = (len(back) == 2 and \"updating\" in back[0] and \"is back on <b>v12.0.79</b>\" in back[1]\n      and len(stuck) == 2 and \"still reports v12.0.79\" in stuck[1] and \"wanted v12.0.80\" in stuck[1])\ncheck(\"TC-TGCMD-0018\", ok, \"after /update the bot watches the machine's reports: 'is back on v12.0.79' when it reports the \"\n      \"new version, else 'still reports vX after 20 min' with where to look\", (back, stuck))\n\n\nn_ok = sum(RESULTS)\n",
   1
  ]
 ],
 "monitor_server/tg_commands.py": [
  [
   "                        the strategy's own safe order, cancel its GTTs, verify flat, then switch it to PAPER\n  /link CODE            tie your Telegram account to your portal admin (code from Support → Actions) — ONLY in a\n",
   "                        the strategy's own safe order, cancel its GTTs, verify flat, then switch it to PAPER\n  /update <machine>     ── REMOTE_UPDATE_20261216 ── (TD-255) a VPS installs Min App Ver and restarts (refused in market hours\n                        or with LIVE legs open; add \"force\" to do it anyway); I say when it is back on the new version\n  /rollback <machine>   a VPS goes back to the version it ran before (same guards)\n  /restart <machine>    the app restarts (refused with LIVE legs open unless \"force\")\n  /link CODE            tie your Telegram account to your portal admin (code from Support → Actions) — ONLY in a\n",
   1
  ],
  [
   "KILL_AGE_S = 120             # an exit-all request expires after 2 minutes\nACTIONS = {\"pause\": \"pause new entries on\", \"resume\": \"resume new entries on\", \"exitall\": \"EXIT ALL live positions on\"}\nHELP = (\"<b>Fleet commands</b>\\n\"\n        \"/status — every machine\\n/status <i>machine</i> — its strategies\\n\"\n        \"/pause <i>machine</i> — no new entries (open positions keep their exits)\\n\"\n        \"/resume <i>machine</i> — new entries again\\n\"\n        \"/exitall <i>machine</i> — KILL every LIVE strategy: close all, verify flat, switch to PAPER\\n\"\n        \"/help — this list\\n\"\n",
   "KILL_AGE_S = 120             # an exit-all request expires after 2 minutes\nACTIONS = {\"pause\": \"pause new entries on\", \"resume\": \"resume new entries on\", \"exitall\": \"EXIT ALL live positions on\",\n           \"update\": \"update\", \"rollback\": \"roll back\", \"restart\": \"restart\"}   # ── REMOTE_UPDATE_20261216 ──\nUPDATE_WATCH_S = 20 * 60     # ── REMOTE_UPDATE_20261216 ── how long to wait for the machine to report the new version\nFORCE_WORDS = (\"force\", \"now\")\nHELP = (\"<b>Fleet commands</b>\\n\"\n        \"/status — every machine\\n/status <i>machine</i> — its strategies\\n\"\n        \"/pause <i>machine</i> — no new entries (open positions keep their exits)\\n\"\n        \"/resume <i>machine</i> — new entries again\\n\"\n        \"/exitall <i>machine</i> — KILL every LIVE strategy: close all, verify flat, switch to PAPER\\n\"\n        \"/update <i>machine</i> — a VPS installs Min App Ver and restarts (add <i>force</i> in market hours / with LIVE legs)\\n\"\n        \"/rollback <i>machine</i> — a VPS goes back to the version before\\n\"\n        \"/restart <i>machine</i> — restart the app (add <i>force</i> with LIVE legs open)\\n\"\n        \"/help — this list\\n\"\n",
   1
  ],
  [
   "            {\"command\": \"exitall\", \"description\": \"/exitall <machine> - KILL every LIVE strategy\"},\n            {\"command\": \"link\", \"description\": \"/link CODE - link your portal admin (private chat only)\"},\n",
   "            {\"command\": \"exitall\", \"description\": \"/exitall <machine> - KILL every LIVE strategy\"},\n            {\"command\": \"update\", \"description\": \"/update <machine> - VPS: install Min App Ver\"},   # ── REMOTE_UPDATE_20261216 ──\n            {\"command\": \"rollback\", \"description\": \"/rollback <machine> - VPS: previous version\"},\n            {\"command\": \"restart\", \"description\": \"/restart <machine> - restart the app\"},\n            {\"command\": \"link\", \"description\": \"/link CODE - link your portal admin (private chat only)\"},\n",
   1
  ],
  [
   "            return f\"link {'ok' if who else 'refused'}\"\n        if cmd not in (\"status\", \"pause\", \"resume\", \"exitall\", \"help\", \"start\"):\n            return None\n",
   "            return f\"link {'ok' if who else 'refused'}\"\n        if cmd not in (\"status\", \"pause\", \"resume\", \"exitall\", \"help\", \"start\", \"update\", \"rollback\", \"restart\"):   # ── REMOTE_UPDATE_20261216 ──\n            return None\n",
   1
  ],
  [
   "            return \"status\"\n        d, cands = find_machine(arg)\n",
   "            return \"status\"\n        force = False\n        if cmd in (\"update\", \"rollback\", \"restart\") and arg.split() and arg.split()[-1].lower() in FORCE_WORDS:   # ── REMOTE_UPDATE_20261216 ──\n            force, arg = True, \" \".join(arg.split()[:-1])\n        d, cands = find_machine(arg)\n",
   1
  ],
  [
   "                               \"tg\": str(frm.get(\"id\")) if who else None,   # None: any linked admin may answer\n                               \"who\": who, \"chat\": chat, \"exp\": now + CONFIRM_S, \"mid\": mid}\n        warn = (\"\\nEvery LIVE strategy on it is KILLed: all its positions closed at market, GTTs cancelled, \"\n                \"checked flat, then switched to PAPER.\" if cmd == \"exitall\" else\n                \"\\nOpen positions keep their stops and exits.\" if cmd == \"pause\" else \"\")\n        _say(token, chat, f\"{'🛑' if cmd == 'exitall' else '⏸' if cmd == 'pause' else '▶️'} \"\n             + (f\"<b>{_esc(who)}</b>: \" if who else \"\") + f\"{ACTIONS[cmd]} <b>{_esc(d.get('label'))}</b>?{warn}\\n\"\n             + (f\"Only you can answer, within {CONFIRM_S} s.\" if who else\n                f\"A linked portal admin answers, within {CONFIRM_S} s.\"), mid,\n             buttons=[[{\"text\": \"✅ Yes, \" + (\"exit all\" if cmd == \"exitall\" else cmd), \"callback_data\": f\"tgc:{nonce}:y\"},\n                       {\"text\": \"Cancel\", \"callback_data\": f\"tgc:{nonce}:n\"}]])\n",
   "                               \"tg\": str(frm.get(\"id\")) if who else None,   # None: any linked admin may answer\n                               \"who\": who, \"chat\": chat, \"exp\": now + CONFIRM_S, \"mid\": mid,\n                               \"force\": force, \"from_version\": d.get(\"app_version\")}   # ── REMOTE_UPDATE_20261216 ──\n        warn = (\"\\nEvery LIVE strategy on it is KILLed: all its positions closed at market, GTTs cancelled, \"\n                \"checked flat, then switched to PAPER.\" if cmd == \"exitall\" else\n                \"\\nOpen positions keep their stops and exits.\" if cmd == \"pause\" else \"\")\n        if cmd in (\"update\", \"rollback\", \"restart\"):   # ── REMOTE_UPDATE_20261216 ──\n            warn = (f\"\\nIt runs v{_esc(d.get('app_version') or '?')}. \"\n                    + (\"It installs the version License Admin's Min App Ver names, then restarts (a few minutes). \"\n                       if cmd == \"update\" else \"It goes back to the version it ran before, then restarts. \"\n                       if cmd == \"rollback\" else \"The app and its strategies restart. \")\n                    + (\"<b>force</b>: also in market hours / with LIVE legs open.\" if force else\n                       \"Refused in market hours or with LIVE legs open (add <i>force</i> to override).\"\n                       if cmd != \"restart\" else \"Refused with LIVE legs open (add <i>force</i> to override).\"))\n        _say(token, chat, f\"{'🛑' if cmd == 'exitall' else '⏸' if cmd == 'pause' else '🔄' if cmd in ('update', 'rollback') else '🔁' if cmd == 'restart' else '▶️'} \"\n             + (f\"<b>{_esc(who)}</b>: \" if who else \"\") + f\"{ACTIONS[cmd]} <b>{_esc(d.get('label'))}</b>?{warn}\\n\"\n             + (f\"Only you can answer, within {CONFIRM_S} s.\" if who else\n                f\"A linked portal admin answers, within {CONFIRM_S} s.\"), mid,\n             buttons=[[{\"text\": \"✅ Yes, \" + (\"exit all\" if cmd == \"exitall\" else \"roll back\" if cmd == \"rollback\" else cmd),\n                        \"callback_data\": f\"tgc:{nonce}:y\"},\n                       {\"text\": \"Cancel\", \"callback_data\": f\"tgc:{nonce}:n\"}]])\n",
   1
  ],
  [
   "    kind, args = ((\"kill\", {\"confirm\": True}) if p[\"cmd\"] == \"exitall\" else\n                  (\"set\", {\"path\": \"global.trade_on\", \"value\": p[\"cmd\"] == \"resume\"}))\n",
   "    kind, args = ((\"kill\", {\"confirm\": True}) if p[\"cmd\"] == \"exitall\" else\n                  (p[\"cmd\"], {\"confirm\": bool(p.get(\"force\"))}) if p[\"cmd\"] in (\"update\", \"rollback\", \"restart\") else   # ── REMOTE_UPDATE_20261216 ──\n                  (\"set\", {\"path\": \"global.trade_on\", \"value\": p[\"cmd\"] == \"resume\"}))\n",
   1
  ],
  [
   "            err = \"this machine's app is too old for /exitall (needs the release after v12.0.72)\"\n        return f\"✗ <b>{lab}</b> refused: {_esc(err[:300])}\"\n    d = res.get(\"data\") or {}\n    if p[\"cmd\"] in (\"pause\", \"resume\"):\n",
   "            err = \"this machine's app is too old for /exitall (needs the release after v12.0.72)\"\n        if \"unknown kind\" in err and p[\"cmd\"] in (\"update\", \"rollback\"):   # ── REMOTE_UPDATE_20261216 ──\n            err = f\"this machine's app is too old for /{p['cmd']} (needs the release after v12.0.78) — update it once by hand\"\n        tip = (f\"\\nSend <code>/{p['cmd']} {_esc(p['label'])} force</code> to do it anyway.\"\n               if \"confirm: true\" in err and p[\"cmd\"] in (\"update\", \"rollback\", \"restart\") else \"\")\n        return f\"✗ <b>{lab}</b> refused: {_esc(err[:300])}{tip}\"\n    d = res.get(\"data\") or {}\n    if p[\"cmd\"] in (\"update\", \"rollback\"):   # ── REMOTE_UPDATE_20261216 ──\n        return (f\"🔄 <b>{lab}</b>: {'updating' if p['cmd'] == 'update' else 'rolling back'} v{_esc(d.get('from_version'))} → \"\n                f\"<b>v{_esc(d.get('to_version'))}</b> ({int(d.get('open_live_legs') or 0)} LIVE legs open). \"\n                \"I'll say when it is back.\")\n    if p[\"cmd\"] == \"restart\":\n        return f\"🔁 <b>{lab}</b>: restarting ({int(d.get('open_live_legs') or 0)} LIVE legs open).\"\n    if p[\"cmd\"] in (\"pause\", \"resume\"):\n",
   1
  ],
  [
   "    _say(token, chat, result_text(p, r), mid)\n    if p[\"cmd\"] != \"exitall\" or not r or not (r.get(\"result\") or {}).get(\"ok\") \\\n",
   "    _say(token, chat, result_text(p, r), mid)\n    if p[\"cmd\"] in (\"update\", \"rollback\") and r and (r.get(\"result\") or {}).get(\"ok\"):   # ── REMOTE_UPDATE_20261216 ──\n        _watch_version(token, chat, mid, p, str(((r[\"result\"].get(\"data\") or {}).get(\"to_version\")) or \"\"), sleep, clock)\n        return\n    if p[\"cmd\"] != \"exitall\" or not r or not (r.get(\"result\") or {}).get(\"ok\") \\\n",
   1
  ],
  [
   "         f\"{FLAT_WATCH_S // 60} min — check the app and Kite now.\", mid)\n\n",
   "         f\"{FLAT_WATCH_S // 60} min — check the app and Kite now.\", mid)\n\n\ndef _watch_version(token: str, chat: str, mid: Any, p: Dict[str, Any], want: str,\n                   sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time) -> None:\n    \"\"\"── REMOTE_UPDATE_20261216 ── after /update or /rollback: wait for the machine to report the version it went to.\"\"\"\n    t0 = clock()\n    ver = None\n    while clock() - t0 < UPDATE_WATCH_S:\n        sleep(10)\n        d = store.device(p[\"key\"]) or {}\n        ver = d.get(\"app_version\")\n        if want and ver == want and float(d.get(\"last_seen\") or 0) > t0:\n            _say(token, chat, f\"✅ <b>{_esc(p['label'])}</b> is back on <b>v{_esc(want)}</b>.\", mid)\n            return\n    _say(token, chat, f\"⚠️ <b>{_esc(p['label'])}</b> still reports v{_esc(ver or '?')} after {UPDATE_WATCH_S // 60} min \"\n         f\"(wanted v{_esc(want)}). Check Support → Health on the portal (vps_update) or <code>scalp-update status</code>.\", mid)\n\n",
   1
  ]
 ],
 "vps/scalp_vps_update.py": [
  [
   "        return 0\n    v = req.get(\"version\") or None\n",
   "        return 0\n    # ── REMOTE_UPDATE_20261216 ── (TD-255) {\"action\": \"rollback\"} from the Fleet portal / Telegram\n    if str(req.get(\"action\") or \"update\") == \"rollback\":\n        log(f\"roll-back requested by {req.get('by') or 'the app'} (at {req.get('requested_at')})\")\n        try:\n            rollback(restart=True)\n            return 0\n        except UpdateError as e:\n            status(\"failed\", f\"Roll-back failed: {e}\")\n            log(f\"roll-back failed: {e}\")\n            return 1\n    v = req.get(\"version\") or None\n",
   1
  ]
 ],
 "vps/test_vps_update.py": [
  [
   "# ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) TC-VPS-0023…0032 installer --ts-authkey / --hostname / --license-key\n# The VPS updater (vps/scalp_vps_update.py): signature check, install beside the\n",
   "# ── VPS_ONBOARD_FLAGS_20261215 ── (TD-230) TC-VPS-0023…0032 installer --ts-authkey / --hostname / --license-key\n# ── REMOTE_UPDATE_20261216 ── (TD-255) TC-VPS-0033 a roll-back request (serve-request)\n# The VPS updater (vps/scalp_vps_update.py): signature check, install beside the\n",
   1
  ],
  [
   "\n# ── 0015: manifest pointing outside the releases repo ───────────────\n",
   "\n# ── 0033: REMOTE_UPDATE_20261216 (TD-255) a roll-back request from the portal ──\nreq = U.data_dir() / \"update-request.json\"\nreq.write_text(json.dumps({\"action\": \"rollback\", \"requested_at\": \"now\", \"by\": \"anbu\"}))\nrc1 = U.main([\"serve-request\"])\nthere = (U.current_version(), req.exists(), st().get(\"state\"))\nreq.write_text(json.dumps({\"action\": \"rollback\", \"requested_at\": \"now\", \"by\": \"anbu\"}))\nrc2 = U.main([\"serve-request\"])\ncheck(\"TC-VPS-0033 serve-request with {\\\"action\\\": \\\"rollback\\\"} goes back to the previous version (twice = back again), \"\n      \"removes the request and reports done\",\n      rc1 == 0 and there == (\"1.0.6\", False, \"done\") and rc2 == 0 and U.current_version() == \"1.0.2\"\n      and U.read_json(U.state_path(), {}).get(\"previous\") == \"1.0.6\", (rc1, there, rc2, U.current_version()))\n\n# ── 0015: manifest pointing outside the releases repo ───────────────\n",
   1
  ]
 ]
}

NEW_FILES = {}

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
