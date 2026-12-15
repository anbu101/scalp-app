#!/usr/bin/env python3
"""VPS_LOG_UPLOAD_20261215 — TD-234, onboarding piece 7 of 9: nightly day-log upload to the licence droplet.

Decided by Anbu on 15 Dec 2026: upload nightly. After its 16:30 backup each VPS sends the app's day logs
(PAPER activity included) of the last 3 days that changed, gzipped, token-shaped values replaced by <hidden>,
to POST /logs/upload (HTTPS only, licence key + bound machine). The droplet keeps 14 days per licence
(license_server/vps_logs.py; admin list and download). Caddy allows 32 MB on that path. The welcome sheet tells
a VPS user. Feeds the log-watching agent (TD-235).
Files: vps/scalp_vps_backup.py, license_server/{server.py, vps_logs.py (new), onboard.py, deploy-license-server.command},
monitor_server/Caddyfile, docs/VPS_MODE.md 10d. Tests license_server/test_vps_logs.py (TC-VLOG-0001..0011).
Ships to a VPS with the next app release; the droplet side needs the licence server and Caddyfile deployed.
Usage: python3 apply_vps_log_upload.py [--repo PATH] [--skip-tests] | --rollback
"""
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = 'VPS_LOG_UPLOAD_20261215'
PARENT = 'VPS_OFFSITE_BACKUP_20261208'
PARENT_FILE = 'vps/scalp_vps_backup.py'
TESTS = [
 [
  "license_server",
  [
   "python3",
   "test_vps_logs.py"
  ]
 ],
 [
  "license_server",
  [
   "python3",
   "test_vps_backups.py"
  ]
 ],
 [
  "license_server",
  [
   "python3",
   "test_onboard.py"
  ]
 ],
 [
  "license_server",
  [
   "python3",
   "test_admin_https_only.py"
  ]
 ],
 [
  ".",
  [
   "python3",
   "vps/test_vps_offsite_backup.py"
  ]
 ],
 [
  ".",
  [
   "python3",
   "vps/test_vps_pin_backup.py"
  ]
 ]
]          # (cwd, [cmd...]) run with a throw-away HOME
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}

SPANS = {}

EDITS = {
 "vps/scalp_vps_backup.py": [
  [
   "#                           ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) slim copy uploaded to the licence droplet\n",
   "#                           ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) slim copy uploaded to the licence droplet\n#                           ── VPS_LOG_UPLOAD_20261215 ── (TD-234) day logs sent to the licence droplet\n",
   1
  ],
  [
   "SCALP_BACKUP_OFFSITE=0 turns it off.\n",
   "SCALP_BACKUP_OFFSITE=0 turns it off.\n\nDay logs (VPS_LOG_UPLOAD_20261215, TD-234): after the copy, the app's day logs\n(logs/YYYY-MM-DD.log, PAPER activity included) of the last 3 days that changed\nsince they were last sent go to the droplet (POST /logs/upload, gzip), token-shaped\nvalues replaced by <hidden> first. The droplet keeps 14 days. Recorded as \"logs\"\nin backup-status.json; SCALP_LOG_UPLOAD=0 turns it off.\n",
   1
  ],
  [
   "  scalp-backup upload   upload the slim copy of the newest local backup again\n",
   "  scalp-backup upload   upload the slim copy of the newest local backup again\n  scalp-backup logs     send the day logs that changed since they were last sent\n",
   1
  ],
  [
   "import fcntl\nimport hashlib\n",
   "import fcntl\nimport gzip   # VPS_LOG_UPLOAD_20261215\nimport hashlib\n",
   1
  ],
  [
   "import os\nimport shutil\n",
   "import os\nimport re   # VPS_LOG_UPLOAD_20261215\nimport shutil\n",
   1
  ],
  [
   "    write_status(st)\n\n\ndef main(argv=None) -> int:",
   "    write_status(st)\n\n\n# ── VPS_LOG_UPLOAD_20261215: the day logs for the droplet (TD-234) ──\n# Each run sends the app's day logs (logs/YYYY-MM-DD.log, PAPER activity included)\n# of the last LOG_LOOKBACK days whose size changed since they were last sent: the\n# 16:30 run sends today so far, the next run the rest of it. Token-shaped strings\n# are replaced by <hidden> first. The droplet keeps 14 days per licence.\nLOG_LOOKBACK = 3\nLOG_DAY_RE = re.compile(r\"^(\\d{4}-\\d{2}-\\d{2})\\.log$\")\n_HIDE = [\n    (re.compile(r\"(?<!\\d)\\d{6,12}:[A-Za-z0-9_-]{30,}\"), \"<hidden>\"),                    # Telegram bot token (also inside .../bot<token>/)\n    (re.compile(r\"\\bSCLP(?:-[A-Z0-9]{4}){3,}\\b\"), \"<licence>\"),                          # licence key\n    (re.compile(r\"(?i)\\b(authorization|x-scalp-key|x-admin-secret)(\\\"?\\s*[:=]\\s*\\\"?)[^\\\"\\r\\n,}]+\"), r\"\\1\\2<hidden>\"),\n    (re.compile(r\"(?i)\\b(access_token|request_token|refresh_token|public_token|enctoken|api_secret|api_key|\"\n                r\"bot_token|password|passwd|totp|secret|license_key)(\\\"?'?\\s*[:=]\\s*[\\\"']?)[^\\s\\\"',&}\\]]{4,}\"),\n     r\"\\1\\2<hidden>\"),\n]\n\n\ndef scrub(line: str) -> tuple[str, int]:\n    n = 0\n    for rx, rep in _HIDE:\n        line, k = rx.subn(rep, line)\n        n += k\n    return line, n\n\n\ndef _log_sent_path() -> Path:\n    return vps_dir() / \"log-upload.json\"\n\n\ndef upload_logs(now: float | None = None) -> dict:\n    \"\"\"Send the changed day logs to the droplet. Returns the 'logs' status; never raises.\"\"\"\n    now = time.time() if now is None else now\n    at = time.strftime(\"%Y-%m-%dT%H:%M:%S%z\")\n    if os.environ.get(\"SCALP_LOG_UPLOAD\", \"1\") == \"0\" or os.environ.get(\"SCALP_BACKUP_OFFSITE\", \"1\") == \"0\":\n        return {\"state\": \"off\", \"at\": at}\n    try:\n        key = (app_dir() / \"license\" / \"license_key.txt\").read_text().strip()\n    except OSError:\n        key = \"\"\n    mid = machine_id()\n    if not key or not mid:\n        return {\"state\": \"skipped\", \"message\": \"no licence key or machine id\", \"at\": at}\n    if not OFFSITE_URL.startswith(\"https://\"):\n        return {\"state\": \"failed\", \"message\": \"the server must be HTTPS\", \"at\": at}\n    try:\n        sent_before = json.loads(_log_sent_path().read_text())\n    except Exception:\n        sent_before = {}\n    today = time.strftime(\"%Y-%m-%d\", time.localtime(now))\n    oldest = time.strftime(\"%Y-%m-%d\", time.localtime(now - (LOG_LOOKBACK - 1) * 86400))\n    todo = []\n    for p in sorted((app_dir() / \"logs\").glob(\"*.log\")):\n        m = LOG_DAY_RE.match(p.name)\n        if m and oldest <= m.group(1) <= today and p.is_file():\n            size = p.stat().st_size\n            if size and sent_before.get(m.group(1)) != size:\n                todo.append((m.group(1), p, size))\n    sent, failed, hidden = [], {}, 0\n    for day, p, size in todo:\n        tmp = backups_dir() / f\".tmp-log-{day}.gz\"\n        try:\n            backups_dir().mkdir(parents=True, exist_ok=True)\n            n_hidden = 0\n            with open(p, \"r\", encoding=\"utf-8\", errors=\"replace\") as src, \\\n                    gzip.open(tmp, \"wt\", encoding=\"utf-8\", compresslevel=6) as dst:\n                read = 0\n                for line in src:\n                    read += len(line.encode(\"utf-8\", \"replace\"))\n                    line, k = scrub(line)\n                    n_hidden += k\n                    dst.write(line)\n                    if read >= size:\n                        break                          # the app may still be writing: stop at the size seen\n            os.chmod(tmp, 0o600)\n            err = \"\"\n            for i in range(2):\n                try:\n                    post(OFFSITE_URL + \"/logs/upload\", tmp,\n                         {\"X-Scalp-Key\": key, \"X-Scalp-Machine\": mid, \"X-Scalp-Day\": day})\n                    err = \"\"\n                    break\n                except Exception as e:\n                    err = f\"{type(e).__name__}: {e}\"[:200]\n                    if isinstance(e, BackupError) and str(e).startswith((\"HTTP 400\", \"HTTP 403\", \"HTTP 413\")):\n                        break\n                    if i == 0:\n                        time.sleep(OFFSITE_RETRY_S)\n            if err:\n                failed[day] = err\n                log(f\"day log {day} not sent: {err}\")\n            else:\n                sent.append(day)\n                sent_before[day] = size\n                hidden += n_hidden\n        except Exception as e:\n            failed[day] = f\"{type(e).__name__}: {e}\"[:200]\n            log(f\"day log {day} not sent: {failed[day]}\")\n        finally:\n            tmp.unlink(missing_ok=True)\n    try:\n        vps_dir().mkdir(parents=True, exist_ok=True)\n        keep = {d: s for d, s in sent_before.items() if d >= oldest}\n        _log_sent_path().write_text(json.dumps(keep, indent=1, sort_keys=True))\n    except OSError:\n        pass\n    if sent:\n        log(f\"day logs sent: {', '.join(sent)}\" + (f\" ({hidden} secret-looking values hidden)\" if hidden else \"\"))\n    state = \"failed\" if failed and not sent else (\"partial\" if failed else \"ok\")\n    out = {\"state\": state, \"sent\": sent, \"at\": at}\n    if failed:\n        out[\"failed\"] = failed\n    if hidden:\n        out[\"hidden\"] = hidden\n    return out\n\n\ndef _record_logs(res: dict) -> None:\n    try:\n        st = json.loads((vps_dir() / \"backup-status.json\").read_text())\n    except Exception:\n        st = {}\n    st[\"logs\"] = res\n    write_status(st)\n\n\ndef main(argv=None) -> int:",
   1
  ],
  [
   "    sub.add_parser(\"upload\")\n",
   "    sub.add_parser(\"upload\")\n    sub.add_parser(\"logs\")       # VPS_LOG_UPLOAD_20261215\n",
   1
  ],
  [
   "                _record_offsite(upload_offsite(final))   # VPS_OFFSITE_BACKUP_20261208\n",
   "                _record_offsite(upload_offsite(final))   # VPS_OFFSITE_BACKUP_20261208\n                _record_logs(upload_logs())              # VPS_LOG_UPLOAD_20261215\n",
   1
  ],
  [
   "    if a.cmd == \"list\":\n",
   "    if a.cmd == \"logs\":                                   # VPS_LOG_UPLOAD_20261215\n        res = upload_logs()\n        _record_logs(res)\n        print(json.dumps(res))\n        return 0 if res[\"state\"] in (\"ok\", \"off\") else 1\n    if a.cmd == \"list\":\n",
   1
  ]
 ],
 "license_server/server.py": [
  [
   "                              GET /admin/vps_backups, GET /admin/vps_backups/{id}/{latest|weekly})\n",
   "                              GET /admin/vps_backups, GET /admin/vps_backups/{id}/{latest|weekly})\n  POST /logs/upload           a VPS's day log (gzip, secrets hidden on the VPS), HTTPS only; kept 14 days\n                              (── VPS_LOG_UPLOAD_20261215 ── TD-234; vps_logs.py,\n                              GET /admin/vps_logs, GET /admin/vps_logs/{id}/{YYYY-MM-DD})\n",
   1
  ],
  [
   "import vps_backups      # ── VPS_OFFSITE_BACKUP_20261208 ──\n",
   "import vps_backups      # ── VPS_OFFSITE_BACKUP_20261208 ──\nimport vps_logs         # ── VPS_LOG_UPLOAD_20261215 ──\n",
   1
  ],
  [
   "    return not path.startswith((\"/admin\", \"/backup\")) or scheme == \"https\"\n",
   "    return not path.startswith((\"/admin\", \"/backup\", \"/logs\")) or scheme == \"https\"   # ── VPS_LOG_UPLOAD_20261215 ── day logs too\n",
   1
  ],
  [
   "    return FileResponse(p, media_type=\"application/gzip\", filename=f\"scalp-vps-{slot}-{which}.tar.gz\")\n",
   "    return FileResponse(p, media_type=\"application/gzip\", filename=f\"scalp-vps-{slot}-{which}.tar.gz\")\n\n\n# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) a VPS's day log (vps_logs.py), kept 14 days.\n# Body: the gzipped log. Headers: X-Scalp-Key, X-Scalp-Machine (the machine the licence\n# is bound to), X-Scalp-Day (YYYY-MM-DD), X-Scalp-Label. HTTPS only; Caddy allows 32 MB here.\n@app.post(\"/logs/upload\")\nasync def logs_upload(request: Request, x_scalp_key: str = Header(default=\"\"),\n                      x_scalp_machine: str = Header(default=\"\"), x_scalp_day: str = Header(default=\"\"),\n                      x_scalp_label: str = Header(default=\"\"), content_length: int = Header(default=0)):\n    lic = db.get_license(x_scalp_key.strip().upper()) if x_scalp_key else None\n    denial = _validate_common(lic)\n    if denial:\n        return JSONResponse(status_code=403, content=denial)\n    if not lic[\"machine_id\"] or lic[\"machine_id\"] != x_scalp_machine.strip():\n        return JSONResponse(status_code=403, content=_denied(\"machine_mismatch\", \"License is bound to a different machine\"))\n    try:\n        vps_logs.check_day(x_scalp_day)\n        vps_logs.precheck(content_length)\n    except vps_backups.Refused as e:\n        return JSONResponse(status_code=e.code, content={\"ok\": False, \"error\": str(e)})\n    path, f = vps_logs.incoming_file()\n    got = 0\n    try:\n        with f:\n            async for chunk in request.stream():\n                got += len(chunk)\n                if got > min(content_length, vps_logs.MAX_BYTES):\n                    raise vps_backups.Refused(413, \"more data than Content-Length\")\n                f.write(chunk)\n        if got != content_length:\n            raise vps_backups.Refused(400, f\"upload incomplete ({got} of {content_length} bytes)\")\n        return await asyncio.to_thread(vps_logs.store, lic[\"key\"], lic[\"machine_id\"],\n                                       (x_scalp_label or lic[\"label\"] or \"\")[:64], x_scalp_day, path)\n    except vps_backups.Refused as e:\n        path.unlink(missing_ok=True)\n        return JSONResponse(status_code=e.code, content={\"ok\": False, \"error\": str(e)})\n    except Exception:\n        path.unlink(missing_ok=True)\n        raise\n\n\n@app.get(\"/admin/vps_logs\")\ndef admin_vps_logs(x_admin_secret: str = Header(default=\"\")):\n    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):\n        raise HTTPException(403, \"forbidden\")\n    return vps_logs.snapshot()\n\n\n@app.get(\"/admin/vps_logs/{slot}/{day}\")\ndef admin_vps_log_file(slot: str, day: str, x_admin_secret: str = Header(default=\"\")):\n    if not hmac.compare_digest(x_admin_secret, ADMIN_SECRET):\n        raise HTTPException(403, \"forbidden\")\n    p = vps_logs.file_for(slot, day)\n    if p is None:\n        raise HTTPException(404, \"no such log\")\n    return FileResponse(p, media_type=\"application/gzip\", filename=f\"scalp-vps-{slot}-{day}.log.gz\")\n",
   1
  ]
 ],
 "license_server/onboard.py": [
  [
   "                  \"- Your server has a static IP; the app on it trades from there, not from your laptop.\", \"\"]\n",
   "                  \"- Your server has a static IP; the app on it trades from there, not from your laptop.\",\n                  # ── VPS_LOG_UPLOAD_20261215 ── (TD-234) the user is told their day log leaves the server\n                  \"- Each night your server sends that day's app log (PAPER trades included) to the Scalp Terminal\",\n                  \"  support server, where it is kept 14 days, so a problem can be spotted early.\", \"\"]\n",
   1
  ],
  [
   "                 f\"<tr><th>Static IP</th><td><code>{esc(ip)}</code> — the app trades from the server, not from your laptop</td></tr></table>\"\n",
   "                 f\"<tr><th>Static IP</th><td><code>{esc(ip)}</code> — the app trades from the server, not from your laptop</td></tr>\"\n                 # ── VPS_LOG_UPLOAD_20261215 ──\n                 \"<tr><th>Daily log</th><td>Each night your server sends that day's app log (PAPER trades included) to the \"\n                 \"Scalp Terminal support server, where it is kept 14 days, so a problem can be spotted early</td></tr></table>\"\n",
   1
  ]
 ],
 "monitor_server/Caddyfile": [
  [
   "139-59-8-202.sslip.io:8443 {\n",
   "# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) a VPS's gzipped day log may be up to 32 MB on /logs/upload.\n139-59-8-202.sslip.io:8443 {\n",
   1
  ],
  [
   "\t@backup_upload path /backup/upload\n\t@not_backup_upload not path /backup/upload\n",
   "\t@backup_upload path /backup/upload\n\t@log_upload path /logs/upload\n\t@not_backup_upload not path /backup/upload /logs/upload\n",
   1
  ],
  [
   "\trequest_body @backup_upload {\n\t\tmax_size 1GB\n\t}\n",
   "\trequest_body @backup_upload {\n\t\tmax_size 1GB\n\t}\n\trequest_body @log_upload {\n\t\tmax_size 32MB\n\t}\n",
   1
  ]
 ],
 "license_server/deploy-license-server.command": [
  [
   "vps_backups.py server_meta.py",
   "vps_backups.py vps_logs.py server_meta.py",
   2
  ],
  [
   "# ── VPS_ONBOARD_20261215 ── onboard.py (TD-231: \"+ New user\" sets a new user's VPS up from this droplet)\n",
   "# ── VPS_ONBOARD_20261215 ── onboard.py (TD-231: \"+ New user\" sets a new user's VPS up from this droplet)\n# ── VPS_LOG_UPLOAD_20261215 ── vps_logs.py (TD-234: each VPS's day logs, kept 14 days)\n",
   1
  ]
 ],
 "docs/VPS_MODE.md": [
  [
   "- Tests `license_server/test_vps_backups.py` (TC-VBK-0001…0010), `vps/test_vps_offsite_backup.py`\n  (TC-VPS-0036…0041).\n",
   "- Tests `license_server/test_vps_backups.py` (TC-VBK-0001…0010), `vps/test_vps_offsite_backup.py`\n  (TC-VPS-0036…0041).\n\n### 10d. Day logs on the licence droplet (VPS_LOG_UPLOAD_20261215, TD-234)\n\n<!-- ── VPS_LOG_UPLOAD_20261215 ── -->\n- Decided by Anbu on 15 Dec 2026: every VPS sends its **day logs** (`~/.scalp-app/logs/YYYY-MM-DD.log`,\n  PAPER activity included) to the licence droplet each night; the welcome sheet tells the user. They feed\n  the log-watching agent (TD-235). Desktop installs send nothing.\n- **When:** at the end of each nightly backup run (16:30 IST), after the off-server copy. The day logs of\n  the last 3 days whose size changed since they were last sent: the 16:30 run sends today so far, the next\n  run the rest of it. Not `backend.log`, not the sub-folders (`cas_observe/`, `vet_spreads/`).\n- **Secrets stay on the VPS:** before sending, token-shaped values are replaced by `<hidden>` (Telegram bot\n  token, Kite access / request token, API key and secret, `Authorization` header, passwords, TOTP) and the\n  licence key by `<licence>`. Instrument tokens and trading lines are kept.\n- **Size:** a busy market day is ~11 MB of log, ~0.7 MB gzipped; 10 users × 14 days ≈ 100 MB.\n- **Upload:** `POST https://139-59-8-202.sslip.io:8443/logs/upload`, gzip body, headers `X-Scalp-Key`,\n  `X-Scalp-Machine` (the machine the licence is bound to), `X-Scalp-Day`. HTTPS only (the plain port\n  answers 404); Caddy allows 32 MB on that path. A day that is older than 14 days, in the future, not\n  gzip, not text, or unpacks past 400 MB is refused.\n- **The droplet keeps 14 days per licence** in `/opt/scalp-license/data/vps_logs/<id>/<day>.log.gz` (the\n  same `<id>` as the backups); each upload removes older days on every machine.\n- **On the VPS:** recorded under `logs` in `backup-status.json` (sent days, failures, how many values were\n  hidden); a failure never touches the backup and the day is sent at the next run. `sudo scalp-backup logs`\n  sends now. `SCALP_LOG_UPLOAD=0` (or `SCALP_BACKUP_OFFSITE=0`) turns it off.\n- **Admin** (on the droplet):\n  ```bash\n  S=$(cat /opt/scalp-license/secrets/admin_secret.txt)\n  curl -s -H \"X-Admin-Secret: $S\" https://139-59-8-202.sslip.io:8443/admin/vps_logs\n  curl -s -H \"X-Admin-Secret: $S\" https://139-59-8-202.sslip.io:8443/admin/vps_logs/<id>/<YYYY-MM-DD> | gunzip | less\n  ```\n- **Deploy order:** licence server and the Caddyfile before a VPS runs a release that sends; until then\n  the upload fails (recorded) and the backups carry on.\n- Tests `license_server/test_vps_logs.py` (TC-VLOG-0001…0011).\n",
   1
  ]
 ]
}

NEW_FILES = {
 "license_server/vps_logs.py": "# license_server/vps_logs.py\n#\n# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) each VPS's day logs, kept 14 days on this droplet.\n# ============================================================================\n# After its nightly backup (vps/scalp_vps_backup.py, 16:30 IST) a VPS sends the\n# app's day logs (~/.scalp-app/logs/YYYY-MM-DD.log, PAPER activity included;\n# decided by Anbu on 15 Dec 2026, and the welcome sheet tells the user) here:\n# POST /logs/upload over HTTPS, gzip body, with its licence key, the machine the\n# licence is bound to, and the day (X-Scalp-Day). A day is sent again while it\n# keeps growing (the app writes to it until midnight), so the copy here is\n# replaced. The VPS strips token-shaped strings before sending.\n#\n# Kept per licence: <day>.log.gz for the last KEEP_DAYS days (older ones are\n# removed on every upload). A busy market day is ~11 MB of log, ~0.7 MB gzipped:\n# 10 users x 14 days is about 100 MB. These feed the log-watching agent (TD-235).\n#\n# Layout: DATA_DIR/vps_logs/<sha256(key)[:16]>/<YYYY-MM-DD>.log.gz + meta.json\n# (the same id as vps_backups.py, so a machine's backups and logs line up).\n# ============================================================================\n\nfrom __future__ import annotations\n\nimport datetime as _dt\nimport gzip\nimport json\nimport os\nimport re\nimport shutil\nimport tempfile\nimport threading\nimport time\nfrom pathlib import Path\n\nfrom vps_backups import Refused, slot_of, SLOT_RE\n\nDATA_DIR = Path(os.environ.get(\"LICSRV_DATA_DIR\", Path(__file__).resolve().parent / \"data\"))\nSTORE = DATA_DIR / \"vps_logs\"\nMAX_BYTES = 24 * 1024 * 1024           # gzipped; Caddy allows 32 MB on /logs/upload\nMAX_RAW = 400 * 1024 * 1024            # unpacked: a gzip bomb stops here\nRESERVE = 3 * 1024 ** 3                # free disk left after an upload (shared with the backups)\nKEEP_DAYS = 14\nDAY_RE = re.compile(r\"^\\d{4}-\\d{2}-\\d{2}$\")\nIST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))\n\n_lock = threading.Lock()\n\n\ndef _today(now: float) -> _dt.date:\n    return _dt.datetime.fromtimestamp(now, IST).date()\n\n\ndef check_day(day: str, now: float | None = None) -> str:\n    \"\"\"The day a log is for: YYYY-MM-DD, a real date, within the kept window, not in the future.\"\"\"\n    now = time.time() if now is None else now\n    day = (day or \"\").strip()\n    if not DAY_RE.match(day):\n        raise Refused(400, \"X-Scalp-Day must be YYYY-MM-DD\")\n    try:\n        d = _dt.date.fromisoformat(day)\n    except ValueError:\n        raise Refused(400, \"X-Scalp-Day is not a date\")\n    t = _today(now)\n    if d > t + _dt.timedelta(days=1):\n        raise Refused(400, \"that day is in the future\")\n    if d < t - _dt.timedelta(days=KEEP_DAYS - 1):\n        raise Refused(400, f\"only the last {KEEP_DAYS} days are kept\")\n    return day\n\n\ndef free_bytes() -> int:\n    STORE.mkdir(parents=True, exist_ok=True)\n    return shutil.disk_usage(STORE).free\n\n\ndef precheck(content_length: int) -> None:\n    if content_length <= 0:\n        raise Refused(411, \"Content-Length required\")\n    if content_length > MAX_BYTES:\n        raise Refused(413, f\"log larger than {MAX_BYTES >> 20} MB gzipped\")\n    if free_bytes() - content_length < RESERVE:\n        raise Refused(507, \"the server is low on disk space\")\n\n\ndef incoming_file():\n    d = STORE / \".incoming\"\n    d.mkdir(parents=True, exist_ok=True)\n    fd, tmp = tempfile.mkstemp(prefix=\"up-\", suffix=\".log.gz\", dir=str(d))\n    return Path(tmp), os.fdopen(fd, \"wb\")\n\n\ndef validate(path: Path) -> int:\n    \"\"\"A readable gzip whose content is text and not larger than MAX_RAW. Returns the unpacked size.\"\"\"\n    raw = 0\n    try:\n        with gzip.open(path, \"rb\") as g:\n            first = True\n            while True:\n                b = g.read(1 << 20)\n                if not b:\n                    break\n                if first and b\"\\x00\" in b[:4096]:\n                    raise Refused(400, \"not a text log\")\n                first = False\n                raw += len(b)\n                if raw > MAX_RAW:\n                    raise Refused(413, f\"log larger than {MAX_RAW >> 20} MB unpacked\")\n    except Refused:\n        raise\n    except Exception as e:\n        raise Refused(400, f\"not a readable .gz ({type(e).__name__})\")\n    if raw == 0:\n        raise Refused(400, \"empty log\")\n    return raw\n\n\ndef _meta_path(slot: str) -> Path:\n    return STORE / slot / \"meta.json\"\n\n\ndef read_meta(slot: str) -> dict:\n    try:\n        return json.loads(_meta_path(slot).read_text())\n    except Exception:\n        return {}\n\n\ndef _write_meta(slot: str, meta: dict) -> None:\n    p = _meta_path(slot)\n    fd, tmp = tempfile.mkstemp(prefix=\"meta.\", dir=str(p.parent))\n    with os.fdopen(fd, \"w\") as f:\n        json.dump(meta, f, indent=2)\n    os.replace(tmp, p)\n\n\ndef prune(now: float | None = None) -> list[str]:\n    \"\"\"Remove day logs older than KEEP_DAYS on every machine. Returns '<id>/<day>' removed.\"\"\"\n    now = time.time() if now is None else now\n    oldest = (_today(now) - _dt.timedelta(days=KEEP_DAYS - 1)).isoformat()\n    gone = []\n    if not STORE.is_dir():\n        return gone\n    for d in STORE.iterdir():\n        if not SLOT_RE.match(d.name):\n            continue\n        for f in d.glob(\"*.log.gz\"):\n            day = f.name[:-len(\".log.gz\")]\n            if DAY_RE.match(day) and day < oldest:\n                f.unlink(missing_ok=True)\n                gone.append(f\"{d.name}/{day}\")\n        m = read_meta(d.name)\n        if m.get(\"days\"):\n            m[\"days\"] = {k: v for k, v in m[\"days\"].items() if k >= oldest}\n            _write_meta(d.name, m)\n    for p in (STORE / \".incoming\").glob(\"up-*\") if (STORE / \".incoming\").is_dir() else []:\n        if now - p.stat().st_mtime > 6 * 3600:          # an upload that never finished\n            p.unlink(missing_ok=True)\n    return gone\n\n\ndef store(key: str, machine_id: str, label: str, day: str, upload: Path, now: float | None = None) -> dict:\n    \"\"\"Validate `upload` and keep it as that licence's log for `day`. Removes `upload` on refusal.\"\"\"\n    now = time.time() if now is None else now\n    try:\n        day = check_day(day, now)\n        raw = validate(upload)\n    except Refused:\n        upload.unlink(missing_ok=True)\n        raise\n    slot = slot_of(key)\n    d = STORE / slot\n    with _lock:\n        d.mkdir(parents=True, exist_ok=True)\n        os.chmod(d, 0o700)\n        os.chmod(upload, 0o600)\n        dest = d / f\"{day}.log.gz\"\n        os.replace(upload, dest)\n        size = dest.stat().st_size\n        meta = read_meta(slot)\n        days = meta.get(\"days\") or {}\n        days[day] = {\"size\": size, \"raw\": raw, \"at\": now}\n        meta.update(label=label or meta.get(\"label\") or \"\", machine_id=machine_id, last_at=now, days=days)\n        _write_meta(slot, meta)\n        prune(now)\n    return {\"ok\": True, \"day\": day, \"stored\": size, \"raw\": raw, \"keep_days\": KEEP_DAYS}\n\n\ndef snapshot(now: float | None = None) -> dict:\n    now = time.time() if now is None else now\n    rows = []\n    if STORE.is_dir():\n        for d in sorted(STORE.iterdir()):\n            if not SLOT_RE.match(d.name):\n                continue\n            m = read_meta(d.name)\n            days = sorted(f.name[:-len(\".log.gz\")] for f in d.glob(\"*.log.gz\"))\n            if not days:\n                continue\n            rows.append({\"id\": d.name, \"label\": m.get(\"label\", \"\"), \"machine\": (m.get(\"machine_id\") or \"\")[:10],\n                         \"days\": days, \"last_at\": m.get(\"last_at\"),\n                         \"bytes\": sum(f.stat().st_size for f in d.glob(\"*.log.gz\"))})\n    used = sum(f.stat().st_size for f in STORE.rglob(\"*.log.gz\")) if STORE.is_dir() else 0\n    return {\"machines\": rows, \"keep_days\": KEEP_DAYS, \"used_bytes\": used, \"free_bytes\": free_bytes()}\n\n\ndef file_for(slot: str, day: str) -> Path | None:\n    if not SLOT_RE.match(slot or \"\") or not DAY_RE.match(day or \"\"):\n        return None\n    p = STORE / slot / f\"{day}.log.gz\"\n    return p if p.is_file() else None\n",
 "license_server/test_vps_logs.py": "# license_server/test_vps_logs.py\n# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) TC-VLOG-0001…0011\n# After its nightly backup a VPS sends its day logs (PAPER activity included,\n# token-shaped strings hidden) to POST /logs/upload; the droplet keeps 14 days per\n# licence. End to end: the VPS side (vps/scalp_vps_backup.py) posts to the real\n# licence server code on a local uvicorn. Temp HOME, temp DB and data dir,\n# Telegram stubbed.\n#   python3 license_server/test_vps_logs.py      (from the repo root)\nimport gzip\nimport hashlib\nimport json\nimport os\nimport platform\nimport socket\nimport sqlite3\nimport sys\nimport tempfile\nimport threading\nimport time\nfrom pathlib import Path\n\nHERE = Path(__file__).resolve().parent\nREPO = HERE.parent\nROOT = Path(tempfile.mkdtemp(prefix=\"vlog_root_\"))\nLIC = Path(tempfile.mkdtemp(prefix=\"vlog_lic_\"))\nos.environ.update(HOME=str(ROOT), SCALP_VPS_ROOT=str(ROOT), SCALP_BACKUP_RETRY_S=\"0\",\n                  SCALP_MACHINE_ID_FILE=str(ROOT / \"machine-id\"),\n                  LICSRV_SECRETS_DIR=str(LIC / \"secrets\"), LICSRV_DB=str(LIC / \"licenses.db\"),\n                  LICSRV_DATA_DIR=str(LIC / \"data\"))\nfor k in (\"SCALP_LOG_UPLOAD\", \"SCALP_BACKUP_OFFSITE\", \"SCALP_BACKUP_SERVER\"):\n    os.environ.pop(k, None)\n(LIC / \"secrets\").mkdir()\n(LIC / \"secrets\" / \"admin_secret.txt\").write_text(\"test-admin-secret\")\nfrom cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402\nfrom cryptography.hazmat.primitives import serialization                          # noqa: E402\n(LIC / \"secrets\" / \"private_key.pem\").write_bytes(Ed25519PrivateKey.generate().private_bytes(\n    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))\nsys.path.insert(0, str(REPO / \"vps\"))\nsys.path.insert(1, str(HERE))\nimport scalp_vps_backup as B   # noqa: E402\n\nOK, FAILS = [0], []\n\n\ndef check(n, c, d=\"\"):\n    if c:\n        OK[0] += 1\n        print(f\"  PASS  {n}\")\n    else:\n        FAILS.append(n)\n        print(f\"  FAIL  {n}  [{str(d)[:400]}]\")\n\n\nNOW = time.time()\nDAY = lambda k: time.strftime(\"%Y-%m-%d\", time.localtime(NOW - k * 86400))   # noqa: E731\nAPP = ROOT / \".scalp-app\"\n(APP / \"logs\" / \"cas_observe\").mkdir(parents=True)\n(APP / \"license\").mkdir(parents=True)\n(APP / \"data\").mkdir(parents=True)\nsqlite3.connect(str(APP / \"data\" / \"app.db\")).execute(\"CREATE TABLE t (x)\").connection.commit()\nTG = \"1234567890:AAH\" + \"x\" * 32\nSECRET_LINES = (\n    f\"[09:15:01] [TG] send failed https://api.telegram.org/bot{TG}/sendMessage\\n\"\n    \"[09:15:02] [KITE] login ok access_token=abcdEFGH1234abcdEFGH1234 user=AB1234\\n\"\n    \"[09:15:03] [KITE] request_token=Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9 redirected\\n\"\n    '[09:15:04] [CFG] {\"api_key\": \"kiteapikey99\", \"api_secret\": \"s3cr3tvalue77\"}\\n'\n    \"[09:15:05] [HTTP] Authorization: token kiteapikey99:abcdEFGH1234abcdEFGH1234\\n\"\n    \"[09:15:06] [LIC] heartbeat SCLP-ABCD-EFGH-JKLM-NPQR ok\\n\"\n)\nKEEP_LINES = (\"[09:16:00] [BB][WATCHDOG] Re-subscribed FUT token=15071234\\n\"\n              \"[09:17:00] [VET][PAPER][ENTRY] SELL NIFTY 24500 PE @ 82.40 lots=1\\n\")\nLOGS = {DAY(0): SECRET_LINES + KEEP_LINES, DAY(1): \"[10:00:00] [IC4][PAPER][EXIT] target hit +1200\\n\",\n        DAY(2): \"[11:00:00] [APS][OK] job\\n\", DAY(5): \"[11:00:00] old day\\n\"}\nfor d, body in LOGS.items():\n    (APP / \"logs\" / f\"{d}.log\").write_text(body)\n(APP / \"logs\" / \"backend.log\").write_text(\"backend\\n\")\n(APP / \"logs\" / \"cas_observe\" / f\"{DAY(0)}.log\").write_text(\"cas\\n\")\n(ROOT / \"machine-id\").write_text(\"0123456789abcdef0123456789abcdef\\n\")\nMID = hashlib.sha256(f\"scalp-mid-v2|{platform.system()}|0123456789abcdef0123456789abcdef\".encode()).hexdigest()\n\n# ── the licence server, real code, on a local port ───────────────────\nimport notify                    # noqa: E402\nnotify.start_expiry_watcher = lambda fn: None\nnotify.send = lambda text: None\nimport liveness_watch           # noqa: E402\nliveness_watch.start_watcher = lambda: None\nimport vps_backups as VB         # noqa: E402\nVB.start_watcher = lambda send: None\nimport vps_logs as VL            # noqa: E402\nimport db                        # noqa: E402\nimport httpx                     # noqa: E402\nimport uvicorn                   # noqa: E402\nimport server                    # noqa: E402\n\nKEY = db.create_license(\"Ravi VPS\", \"STANDARD\", days=30)[\"key\"]\nwith sqlite3.connect(LIC / \"licenses.db\") as c:\n    c.execute(\"UPDATE licenses SET machine_id = ? WHERE key = ?\", (MID, KEY))\n(APP / \"license\" / \"license_key.txt\").write_text(KEY)\n\ns = socket.socket(); s.bind((\"127.0.0.1\", 0)); port = s.getsockname()[1]; s.close()\nuv = uvicorn.Server(uvicorn.Config(server.app, host=\"127.0.0.1\", port=port, log_level=\"warning\"))\nthreading.Thread(target=uv.run, daemon=True).start()\nfor _ in range(100):\n    if uv.started:\n        break\n    time.sleep(0.05)\nBASE = f\"http://127.0.0.1:{port}\"\nHTTPS = {\"X-Forwarded-Proto\": \"https\"}\nCALLS = []\nMODE = {\"down\": 0}\n\n\ndef via_local_server(url, path, headers):\n    \"\"\"B.post, but to the local server as Caddy would forward it (HTTPS).\"\"\"\n    CALLS.append((url, dict(headers)))\n    if MODE[\"down\"]:\n        raise OSError(\"connection refused\")\n    route = url[len(\"https://licence.test\"):]\n    r = httpx.post(BASE + route, content=path.read_bytes(),\n                   headers={**headers, \"Content-Type\": \"application/gzip\", **HTTPS}, timeout=30)\n    if r.status_code != 200:\n        raise B.BackupError(f\"HTTP {r.status_code}: {r.json().get('error') or r.json().get('message')}\")\n    return r.json()\n\n\nB.post = via_local_server\nB.OFFSITE_URL = \"https://licence.test\"\nSLOT = VB.slot_of(KEY)\n\n\ndef stored(day):\n    p = VL.STORE / SLOT / f\"{day}.log.gz\"\n    return gzip.decompress(p.read_bytes()).decode() if p.exists() else None\n\n\ndef status():\n    return json.loads((B.vps_dir() / \"backup-status.json\").read_text())\n\n\ndef log_calls():\n    return [h for u, h in CALLS if u.endswith(\"/logs/upload\")]\n\n\n# ── 0001 the nightly run sends the day logs ──────────────────────────\nrc = B.main([\"run\"])\nst = status()\nlc = log_calls()\ncheck(\"TC-VLOG-0001 the nightly backup run also sends the app's day logs of the last 3 days (today, yesterday, \"\n      \"the day before) to <server>/logs/upload over HTTPS with the licence key, this machine's id and the day; \"\n      \"not older days, backend.log or logs in sub-folders; recorded under 'logs' in backup-status.json\",\n      rc == 0 and sorted(h[\"X-Scalp-Day\"] for h in lc) == sorted([DAY(0), DAY(1), DAY(2)])\n      and all(h[\"X-Scalp-Key\"] == KEY and h[\"X-Scalp-Machine\"] == MID for h in lc)\n      and stored(DAY(1)) == LOGS[DAY(1)] and stored(DAY(2)) == LOGS[DAY(2)] and stored(DAY(5)) is None\n      and st.get(\"state\") == \"ok\" and st.get(\"offsite\", {}).get(\"state\") == \"ok\"\n      and st.get(\"logs\", {}).get(\"state\") == \"ok\" and sorted(st[\"logs\"][\"sent\"]) == sorted([DAY(0), DAY(1), DAY(2)])\n      and not list(B.backups_dir().glob(\".tmp-log-*\")),\n      (rc, [h.get(\"X-Scalp-Day\") for h in lc], st.get(\"logs\")))\n\n# ── 0002 secrets hidden, trading lines kept ──────────────────────────\nt0 = stored(DAY(0)) or \"\"\ncheck(\"TC-VLOG-0002 before a log leaves the server, token-shaped values are replaced by <hidden> (Telegram bot \"\n      \"token, Kite access / request token, API key and secret, Authorization header, licence key); trading lines \"\n      \"and instrument tokens stay as they are; the count is recorded\",\n      t0 and TG not in t0 and \"abcdEFGH1234abcdEFGH1234\" not in t0 and \"Zx9Zx9Zx9Zx9\" not in t0\n      and \"kiteapikey99\" not in t0 and \"s3cr3tvalue77\" not in t0 and \"SCLP-ABCD\" not in t0\n      and \"access_token=<hidden>\" in t0 and '\"api_secret\": \"<hidden>\"' in t0 and \"Authorization: <hidden>\" in t0\n      and \"<licence>\" in t0 and KEEP_LINES in t0 and st[\"logs\"].get(\"hidden\", 0) >= 6, (t0, st.get(\"logs\")))\n\n# ── 0003 only what changed is sent again ─────────────────────────────\nCALLS.clear()\nr_same = B.upload_logs()\nn_same = len(log_calls())\nwith open(APP / \"logs\" / f\"{DAY(0)}.log\", \"a\") as f:\n    f.write(\"[15:29:00] [VET][PAPER][EXIT] time exit\\n\")\nCALLS.clear()\nr_grow = B.upload_logs()\ngrown = log_calls()\ncheck(\"TC-VLOG-0003 a second run with nothing new sends nothing; when today's log has grown (the app writes until \"\n      \"midnight), only today is sent again and the droplet's copy is replaced\",\n      n_same == 0 and r_same[\"state\"] == \"ok\" and r_same[\"sent\"] == []\n      and [h[\"X-Scalp-Day\"] for h in grown] == [DAY(0)] and (stored(DAY(0)) or \"\").endswith(\"time exit\\n\"),\n      (n_same, r_same, [h[\"X-Scalp-Day\"] for h in grown]))\n\n\n# ── 0004 who may send ────────────────────────────────────────────────\ndef raw_up(headers, body, https=True):\n    h = {\"Content-Type\": \"application/gzip\", **headers, **(HTTPS if https else {})}\n    return httpx.post(BASE + \"/logs/upload\", content=body, headers=h, timeout=30)\n\n\nGZ = gzip.compress(b\"[12:00:00] hello\\n\")\nGOOD = {\"X-Scalp-Key\": KEY, \"X-Scalp-Machine\": MID, \"X-Scalp-Day\": DAY(0)}\nbefore = sorted(p.name for p in (VL.STORE / SLOT).iterdir())\nkey2 = db.create_license(\"Other\", \"STANDARD\", days=30)[\"key\"]\nrevoked = db.create_license(\"Gone\", \"STANDARD\", days=30)[\"key\"]\nwith sqlite3.connect(LIC / \"licenses.db\") as c:\n    c.execute(\"UPDATE licenses SET machine_id = ? WHERE key = ?\", (\"f\" * 64, key2))\n    c.execute(\"UPDATE licenses SET machine_id = ?, revoked = 1 WHERE key = ?\", (MID, revoked))\ncodes = [raw_up(GOOD, GZ, https=False).status_code,\n         raw_up({**GOOD, \"X-Scalp-Key\": \"SCLP-NOPE-NOPE-NOPE-NOPE\"}, GZ).status_code,\n         raw_up({**GOOD, \"X-Scalp-Key\": key2}, GZ).status_code,\n         raw_up({**GOOD, \"X-Scalp-Key\": revoked}, GZ).status_code,\n         raw_up({k: v for k, v in GOOD.items() if k != \"X-Scalp-Key\"}, GZ).status_code]\ncheck(\"TC-VLOG-0004 plain HTTP (the old :9100) is 404: a log never crosses in clear; an unknown key, a key bound \"\n      \"to another machine, a revoked licence or no key: 403; nothing is stored\",\n      codes == [404, 403, 403, 403, 403] and sorted(p.name for p in (VL.STORE / SLOT).iterdir()) == before, codes)\n\n# ── 0005 what is accepted ────────────────────────────────────────────\nbad = [raw_up({**GOOD, \"X-Scalp-Day\": \"yesterday\"}, GZ).status_code,\n       raw_up({**GOOD, \"X-Scalp-Day\": \"2026-02-30\"}, GZ).status_code,\n       raw_up({**GOOD, \"X-Scalp-Day\": DAY(20)}, GZ).status_code,\n       raw_up({**GOOD, \"X-Scalp-Day\": DAY(-3)}, GZ).status_code,\n       raw_up({**GOOD, \"X-Scalp-Day\": \"../../secrets\"}, GZ).status_code,\n       raw_up(GOOD, b\"not gzip at all\").status_code,\n       raw_up(GOOD, gzip.compress(b\"\\x00\\x01\\x02binary\")).status_code,\n       raw_up(GOOD, gzip.compress(b\"\")).status_code]\ncheck(\"TC-VLOG-0005 refused with 400: a day that is not YYYY-MM-DD or not a date, older than 14 days, in the \"\n      \"future, a path; a body that is not gzip, not text, or empty; nothing is stored and nothing is left half-written\",\n      bad == [400] * 8 and sorted(p.name for p in (VL.STORE / SLOT).iterdir()) == before\n      and not list((VL.STORE / \".incoming\").glob(\"up-*\")), bad)\n\n# ── 0006 size caps ───────────────────────────────────────────────────\ntry:\n    VL.precheck(VL.MAX_BYTES + 1)\n    cap = None\nexcept VB.Refused as e:\n    cap = e.code\nold_raw = VL.MAX_RAW\nVL.MAX_RAW = 1 << 20\nbomb = raw_up(GOOD, gzip.compress(b\"A\" * (3 << 20))).status_code\nVL.MAX_RAW = old_raw\nold_res = VL.RESERVE\nVL.RESERVE = VL.free_bytes() + 1\nlow = raw_up(GOOD, GZ).status_code\nVL.RESERVE = old_res\ncheck(\"TC-VLOG-0006 a gzipped log over 24 MB is refused (413) before it is read; one that unpacks past the cap \"\n      \"(a gzip bomb) is refused (413); when the disk would keep less than 3 GB free it is refused (507)\",\n      cap == 413 and bomb == 413 and low == 507, (cap, bomb, low))\n\n# ── 0007 14 days kept ────────────────────────────────────────────────\nsrc = Path(tempfile.mkdtemp(prefix=\"vlog_src_\"))\nfor k in (13, 14, 30):\n    p = src / f\"{k}.gz\"\n    p.write_bytes(GZ)\n    d = time.strftime(\"%Y-%m-%d\", time.localtime(NOW - k * 86400))\n    (VL.STORE / SLOT / f\"{d}.log.gz\").write_bytes(GZ)          # as if stored back then\nlater = VL.store(KEY, MID, \"Ravi VPS\", DAY(0), src / \"13.gz\", now=NOW)\nkept = sorted(p.name[:10] for p in (VL.STORE / SLOT).glob(\"*.log.gz\"))\ncheck(\"TC-VLOG-0007 the droplet keeps 14 days per licence: each upload removes day logs older than that \"\n      \"(every machine), and the list in meta.json follows\",\n      later[\"ok\"] and DAY(13) in kept and DAY(14) not in kept and DAY(30) not in kept\n      and set(VL.read_meta(SLOT)[\"days\"]) <= set(kept), kept)\n\n# ── 0008 a failure never costs the backup ────────────────────────────\nn_local = len(B.archives())\nwith open(APP / \"logs\" / f\"{DAY(0)}.log\", \"a\") as f:\n    f.write(\"[15:30:00] more\\n\")\nMODE[\"down\"] = 1\nCALLS.clear()\nrc_down = B.main([\"run\"])\nst_down = status()\nMODE[\"down\"] = 0\nCALLS.clear()\nr_retry = B.upload_logs()\nos.environ[\"SCALP_LOG_UPLOAD\"] = \"0\"\nCALLS.clear()\nr_off = B.upload_logs()\nn_off = len(log_calls())\nos.environ.pop(\"SCALP_LOG_UPLOAD\")\ncheck(\"TC-VLOG-0008 droplet unreachable: the backup still succeeds and is kept, the logs are recorded as failed \"\n      \"and sent at the next run; SCALP_LOG_UPLOAD=0 (or SCALP_BACKUP_OFFSITE=0) turns the upload off\",\n      rc_down == 0 and len(B.archives()) == n_local + 1 and st_down.get(\"state\") == \"ok\"\n      and st_down.get(\"logs\", {}).get(\"state\") == \"failed\" and r_retry[\"sent\"] == [DAY(0)]\n      and r_off[\"state\"] == \"off\" and n_off == 0, (rc_down, st_down.get(\"logs\"), r_retry, r_off))\n\n# ── 0009 admin ───────────────────────────────────────────────────────\nA = {\"X-Admin-Secret\": \"test-admin-secret\", **HTTPS}\nlst = httpx.get(BASE + \"/admin/vps_logs\", headers=A)\nlst_no = httpx.get(BASE + \"/admin/vps_logs\", headers=HTTPS).status_code\nlst_http = httpx.get(BASE + \"/admin/vps_logs\", headers={\"X-Admin-Secret\": \"test-admin-secret\"}).status_code\nrow = [r for r in lst.json().get(\"machines\", []) if r[\"id\"] == SLOT] if lst.status_code == 200 else []\ndl = httpx.get(BASE + f\"/admin/vps_logs/{SLOT}/{DAY(1)}\", headers=A)\ndl_no = httpx.get(BASE + f\"/admin/vps_logs/{SLOT}/{DAY(1)}\", headers=HTTPS).status_code\ndl_bad = [httpx.get(BASE + p, headers=A).status_code for p in\n          (f\"/admin/vps_logs/{SLOT}/latest\", f\"/admin/vps_logs/{SLOT}/{DAY(9)}\",\n           \"/admin/vps_logs/..%2F..%2Fsecrets/2026-12-01\", \"/admin/vps_logs/0123456789abcdef/\" + DAY(1))]\ncheck(\"TC-VLOG-0009 admin: the list (label, days, size; no licence keys) and the download need the admin secret \"\n      \"over HTTPS; the download is the stored day; any other name, day or id is 404\",\n      lst.status_code == 200 and row and row[0][\"label\"] == \"Ravi VPS\" and DAY(1) in row[0][\"days\"]\n      and KEY not in lst.text and lst_no == 403 and lst_http == 404 and dl.status_code == 200\n      and gzip.decompress(dl.content).decode() == LOGS[DAY(1)] and dl_no == 403 and dl_bad == [404] * 4,\n      (lst.status_code, lst.text[:200], dl.status_code, dl_no, dl_bad))\n\n# ── 0010 deploy + Caddy ──────────────────────────────────────────────\ndep = (HERE / \"deploy-license-server.command\").read_text()\ncf = (REPO / \"monitor_server\" / \"Caddyfile\").read_text()\nlic_block = cf[cf.index(\"139-59-8-202.sslip.io:8443\"):]\ncheck(\"TC-VLOG-0010 the deploy checks and copies vps_logs.py; Caddy on :8443 allows 32 MB on /logs/upload, \"\n      \"1 GB on /backup/upload and keeps 1 MB for everything else\",\n      dep.count(\"vps_logs.py\") >= 2 and \"@log_upload path /logs/upload\" in lic_block\n      and \"@not_backup_upload not path /backup/upload /logs/upload\" in lic_block\n      and \"request_body @log_upload {\\n\\t\\tmax_size 32MB\" in lic_block\n      and \"request_body @backup_upload {\\n\\t\\tmax_size 1GB\" in lic_block\n      and \"request_body @not_backup_upload {\\n\\t\\tmax_size 1MB\" in lic_block)\n\n# ── 0011 the user is told ────────────────────────────────────────────\nimport onboard                   # noqa: E402\nvps_st = {\"key\": KEY, \"label\": \"Ravi\", \"facts\": {}, \"vps\": {\"hostname\": \"scalp-ravi\", \"ip\": \"203.0.113.7\",\n                                                            \"strategies\": {\"VET_V1\": {\"mode\": \"PAPER\", \"lots\": 1}}}}\nws = onboard.welcome_sheet(vps_st, {\"label\": \"Ravi\", \"entitlements\": {}})\nws_plain = onboard.welcome_sheet({\"key\": KEY, \"label\": \"Ravi\", \"facts\": {}, \"vps\": None},\n                                 {\"label\": \"Ravi\", \"entitlements\": {\"strategies\": [\"VET_V1\"]}})\ncheck(\"TC-VLOG-0011 the welcome sheet of a VPS user says that the server sends its daily app log (PAPER trades \"\n      \"included) to the support server, kept 14 days; a user without a VPS is not told (nothing is sent)\",\n      \"PAPER trades included\" in ws[\"text\"] and \"14 days\" in ws[\"text\"] and \"PAPER trades included\" in ws[\"html\"]\n      and \"PAPER trades\" not in ws_plain[\"text\"] and \"PAPER trades\" not in ws_plain[\"html\"], ws[\"text\"])\n\nuv.should_exit = True\nprint(f\"\\n{OK[0]} passed, {len(FAILS)} failed\")\nsys.exit(1 if FAILS else 0)\n"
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
