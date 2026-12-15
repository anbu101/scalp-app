# monitor_server/test_support_token_page.py — ── SUPPORT_TOKEN_STAYS_20261215 ── (DEF-177) TC-LOGAG-0012
# A new personal admin token is shown once on machine → Support → Actions. The page used
# to live-refresh within seconds and redraw itself without the token, so it could not be
# copied. The page that shows a new token must not live-refresh; the normal Actions page
# still does. Real FastAPI app under uvicorn, throw-away databases.
#   python3 monitor_server/test_support_token_page.py
import os
import re
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="tokpage_"))
(TMP / "secrets").mkdir()
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
sys.path.insert(0, str(HERE))
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.execute("INSERT INTO licenses VALUES ('KEY-RAVI', 'Ravi VPS', 'STANDARD', 'HW-RAVI', 0)")

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import auth       # noqa: E402
import relay      # noqa: E402
import server     # noqa: E402
import support    # noqa: E402

relay._ensure_worker = lambda: None
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{PORT}"
httpx.post(BASE + "/api/v1/ingest", json={"key": "KEY-RAVI", "machine_id": "HW-RAVI", "app_version": "12.0.72",
                                          "epoch": "E1", "events": []})
sec = auth.add_user("anbu", "admin-pass-12345", "admin")
sess = auth.login("anbu", "admin-pass-12345", auth.totp_at(sec, int(time.time() // 30)), "127.0.0.1")
web = httpx.Client(base_url=BASE, timeout=10, follow_redirects=False)
web.cookies.set(auth.COOKIE, sess["token"])
csrf = auth.session(sess["token"])["csrf"]

plain = web.get("/machine/KEY-RAVI/support?tab=actions").text
made = web.post("/machine/KEY-RAVI/support/token", data={"csrf": csrf, "action": "new", "label": "nightly"})
tok = re.search(r"(sst_[A-Za-z0-9_-]{20,})", made.text)
ok = (made.status_code == 200 and tok is not None and support.check_token(tok.group(1)) is not None
      and "<main data-live" not in made.text and "<main>" in made.text and "<main data-live" in plain)
print(("  PASS" if ok else "  FAIL") + "  TC-LOGAG-0012 the page that shows a new support token once does not live-refresh "
      "(the token stays until you leave the page); the normal Actions page still refreshes"
      + ("" if ok else f"  [{made.status_code} tok={bool(tok)} live_in_made={'<main data-live' in made.text} live_in_plain={'<main data-live' in plain}]"))
uv.should_exit = True
print(f"\n{int(ok)} passed, {int(not ok)} failed")
sys.exit(0 if ok else 1)
