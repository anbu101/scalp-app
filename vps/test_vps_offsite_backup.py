# vps/test_vps_offsite_backup.py
# ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) TC-VPS-0036…0041
# After its nightly backup a VPS uploads a SLIM copy (allow-list, never broker
# credentials) to the licence droplet. Here the upload goes to the real licence
# server code (license_server/server.py) on a local uvicorn, with temp HOME,
# temp licence DB and Telegram stubbed.
#   python3 vps/test_vps_offsite_backup.py      (from the repo root)
import hashlib
import io
import json
import os
import platform
import socket
import sqlite3
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ROOT = Path(tempfile.mkdtemp(prefix="vpsoff_root_"))
LIC = Path(tempfile.mkdtemp(prefix="vpsoff_lic_"))
os.environ.update(HOME=str(ROOT), SCALP_VPS_ROOT=str(ROOT), SCALP_BACKUP_RETRY_S="0",
                  SCALP_MACHINE_ID_FILE=str(ROOT / "machine-id"),
                  LICSRV_SECRETS_DIR=str(LIC / "secrets"), LICSRV_DB=str(LIC / "licenses.db"),
                  LICSRV_DATA_DIR=str(LIC / "data"))
(LIC / "secrets").mkdir()
(LIC / "secrets" / "admin_secret.txt").write_text("test-admin-secret")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402
from cryptography.hazmat.primitives import serialization                          # noqa: E402
(LIC / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(REPO / "license_server"))
import scalp_vps_backup as B   # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


# ── a VPS's data folder, credentials included ────────────────────────
APP = ROOT / ".scalp-app"
FILES = {
    "data/app.db": None, "data/app.db.bak-OLD_20261022": "old", "data/app.db.backup": "old",
    "strategies/VET_V1.json": "{}", "state/PE_1.json": "{}", "state/instruments_history/2026-12-01.csv": "x",
    "state/monitor_outbox.db": None, "config/tvx_v1.json": "{}", "recon/recon.db": None,
    "slippage/slippage.db": None, "license/license_key.txt": "SCLP-TEST-VPS1-0001",
    "license/token.jwt": "jwt", "trade_intents/i.json": "{}", "exports/e.csv": "a",
    "app_settings.json": "{}", "global_config.json": "{}", "strategy_config.json": "{}", "VERSION": "v",
    "scalp.db": None,
    "zerodha/credentials.json": '{"api_key": "k", "api_secret": "SECRET"}',
    "zerodha/access_token.json": '{"access_token": "TOKEN"}', "angelone/bindings.json": "{}",
    "relay_config.json": '{"secret": "R"}', "telegram_config.json": '{"bot_token": "T"}',
    "telegram_chat_history.json": "[]", "logs/2026-12-08.log": "log", "tma2_capture/c.json": "{}",
    "vet_capture/v.json": "{}", "patch_backups/p.tar": "p", "vps/update.log": "u",
    "newthing/secret.json": "{}", "backtest/recorder/NIFTY.db": None,
    # ── BACKUPS_20261224 ── (DEF-255) login files that sit INSIDE an allowed folder
    "state/dhan_creds.json": '{"client_id": "1", "access_token": "DHAN-TOKEN"}',
    "state/fleet_view_session.json": '{"token": "PORTAL-TOKEN"}', "state/ai_settings.json": '{"base_url": "x"}',
    "state/old/zerodha/credentials.json": '{"api_secret": "SECRET"}', "config/telegram_config.json": '{"bot_token": "T"}',
    "exports/relay_config copy.json": '{"ssh_key": "SECRET"}', "state/tmpab12.tmp": '{"access_token": "DHAN-TOKEN"}',
    # strategy state whose names only look like a login: these must go along
    "state/TSG_V2_session.json": "{}", "state/futures_token_registry.json": "{}",
    # a desktop's own backups, when its folder was moved to this server
    "backups/scalp-backup-2026-12-23.tar.gz": "x" * 10, "server_backups/server-1/licenses.db": "x",
}
for name, body in FILES.items():
    p = APP / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if body is None:
        sqlite3.connect(str(p)).execute("CREATE TABLE t (x)").connection.commit()
    else:
        p.write_text(body)
(ROOT / "machine-id").write_text("0123456789abcdef0123456789abcdef\n")
MID = hashlib.sha256(f"scalp-mid-v2|{platform.system()}|0123456789abcdef0123456789abcdef".encode()).hexdigest()

# ── the licence server, real code, on a local port ───────────────────
import notify                    # noqa: E402
notify.start_expiry_watcher = lambda fn: None
SENT = []
notify.send = lambda text: SENT.append(text)
import liveness_watch           # noqa: E402
liveness_watch.start_watcher = lambda: None
import vps_backups as VB         # noqa: E402
VB.start_watcher = lambda send: None
import db                        # noqa: E402
import httpx                     # noqa: E402
import uvicorn                   # noqa: E402
import server                    # noqa: E402

KEY = db.create_license("Test VPS", "STANDARD", days=30)["key"]
with sqlite3.connect(LIC / "licenses.db") as c:
    c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (MID, KEY))
(APP / "license" / "license_key.txt").write_text(KEY)

s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)

CALLS = []
MODE = {"down": 0}


def via_local_server(url, path, headers):
    """B.post, but to the local server as Caddy would forward it (HTTPS)."""
    CALLS.append((url, dict(headers)))
    if MODE["down"]:
        MODE["down"] -= 1
        raise OSError("connection refused")
    r = httpx.post(f"http://127.0.0.1:{port}/backup/upload", content=path.read_bytes(),
                   headers={**headers, "Content-Type": "application/gzip", "X-Forwarded-Proto": "https"}, timeout=30)
    if r.status_code != 200:
        raise B.BackupError(f"HTTP {r.status_code}: {r.json().get('error') or r.json().get('message')}")
    return r.json()


B.post = via_local_server
B.OFFSITE_URL = "https://licence.test"


def stored_names():
    p = VB.STORE / VB.slot_of(KEY) / "latest.tar.gz"
    if not p.exists():
        return []
    with tarfile.open(p) as t:
        return [m.name for m in t if m.isfile()]


def status():
    return json.loads((B.vps_dir() / "backup-status.json").read_text())


# ── 0036 the allow-list ──────────────────────────────────────────────
rc = B.main(["run"])
names = stored_names()
want = {".scalp-app/" + n for n in ("data/app.db", "strategies/VET_V1.json", "state/PE_1.json",
                                    "state/monitor_outbox.db", "recon/recon.db",
                                    "state/TSG_V2_session.json", "state/futures_token_registry.json",   # BACKUPS_20261224
                                    "slippage/slippage.db", "license/license_key.txt", "license/token.jwt",
                                    "trade_intents/i.json", "exports/e.csv", "app_settings.json",
                                    "global_config.json", "strategy_config.json", "VERSION", "scalp.db")}
blob = b""
p = VB.STORE / VB.slot_of(KEY) / "latest.tar.gz"
if p.exists():
    with tarfile.open(p) as t:
        for m in t:
            if m.isfile():
                blob += t.extractfile(m).read()
check("TC-VPS-0036 the droplet copy holds only the allow-list (trades database, positions, strategy and app "
      "settings, licence) and never broker credentials, logs, captures, instrument history, old .bak copies or "
      "an unknown new folder",
      rc == 0 and set(names) == want and b"SECRET" not in blob and b"TOKEN" not in blob
      and b'"bot_token"' not in blob, sorted(set(names) ^ want))

# ── BACKUPS_20261224 ── (DEF-255) TC-BKUP-0001 / 0002 ────────────────
nested = [n for n in FILES if n.startswith(("state/dhan", "state/fleet", "state/ai_", "state/old/", "config/tele",
                                            "config/tvx", "exports/relay", "state/tmpab12"))]
check("TC-BKUP-0001 a login file inside an allowed folder (Dhan token, Fleet Monitor session, AI settings, the old TV "
      "Alerts token, a copied Kite, relay or Telegram file, a half-written temp file) stays on the VPS; the strategies' "
      "own session files and the token list still go along",
      len(nested) == 8 and not [n for n in nested if ".scalp-app/" + n in names]
      and {".scalp-app/state/TSG_V2_session.json", ".scalp-app/state/futures_token_registry.json"} <= set(names),
      [n for n in nested if ".scalp-app/" + n in names])
with tarfile.open(B.archives()[0]) as t:
    local = {m.name for m in t if m.isfile()}
check("TC-BKUP-0002 the VPS's own local backup still holds everything needed on that server (Kite login, Dhan login), "
      "but not a desktop's backup folders that came along when its data was moved there",
      {".scalp-app/zerodha/credentials.json", ".scalp-app/state/dhan_creds.json"} <= local
      and not [n for n in local if "/backups/" in n or "/server_backups/" in n],
      [n for n in local if "/backups/" in n or "/server_backups/" in n])

# ── 0037 who it says it is ───────────────────────────────────────────
hdr = CALLS[-1][1] if CALLS else {}
app_src = (REPO / "backend" / "app" / "license" / "machine_id.py").read_text()
check("TC-VPS-0037 the upload carries the licence key and this machine's id, computed exactly as the app's "
      "licence binding does (sha256 'scalp-mid-v2|<OS>|/etc/machine-id'), to <server>/backup/upload over HTTPS",
      hdr.get("X-Scalp-Key") == KEY and hdr.get("X-Scalp-Machine") == MID and B.machine_id() == MID
      and CALLS[-1][0] == "https://licence.test/backup/upload"
      and 'f"scalp-mid-v2|{platform.system()}|{u}"' in app_src
      and B.OFFSITE_URL.startswith("https://")
      and os.environ.get("SCALP_BACKUP_SERVER") is None
      and "https://139-59-8-202.sslip.io:8443" in (HERE / "scalp_vps_backup.py").read_text(), hdr)

st = status()
check("TC-VPS-0038 a good run records the local backup and the off-server copy (ok, size, files) in "
      "backup-status.json",
      st.get("state") == "ok" and st.get("offsite", {}).get("state") == "ok"
      and st["offsite"].get("files") == len(want), st)

# ── 0039 failures never cost the local backup ────────────────────────
n_local = len(B.archives())
CALLS.clear()
MODE["down"] = 99
rc_down = B.main(["run"])
st_down = status()
tries_down = len(CALLS)
MODE["down"] = 0
mid_real = MID
(ROOT / "machine-id").write_text("ffffffffffffffffffffffffffffffff\n")      # another machine
CALLS.clear()
rc_ref = B.main(["run"])
st_ref = status()
tries_ref = len(CALLS)
(ROOT / "machine-id").write_text("0123456789abcdef0123456789abcdef\n")
check("TC-VPS-0039 droplet unreachable: the local backup is kept, the run succeeds, the copy is tried 3 times and "
      "recorded as failed; refused (another machine, 403): tried once, recorded; nothing half-sent left behind",
      rc_down == 0 and len(B.archives()) == n_local + 2 and st_down["offsite"]["state"] == "failed"
      and tries_down == 3 and rc_ref == 0 and st_ref["offsite"]["state"] == "failed"
      and "403" in st_ref["offsite"]["message"] and tries_ref == 1
      and not list(B.backups_dir().glob(".tmp-*")), (rc_down, st_down.get("offsite"), tries_down, st_ref.get("offsite"), tries_ref))

# ── 0040 skipped / off / not HTTPS ───────────────────────────────────
CALLS.clear()
kf = APP / "license" / "license_key.txt"
kf.rename(kf.with_suffix(".away"))
skipped = B.upload_offsite(B.archives()[0])
kf.with_suffix(".away").rename(kf)
os.environ["SCALP_BACKUP_OFFSITE"] = "0"
off = B.upload_offsite(B.archives()[0])
del os.environ["SCALP_BACKUP_OFFSITE"]
B.OFFSITE_URL = "http://139.59.8.202:9100"
plain = B.upload_offsite(B.archives()[0])
B.OFFSITE_URL = "https://licence.test"
check("TC-VPS-0040 no licence key on the server → skipped; SCALP_BACKUP_OFFSITE=0 → off; a plain-HTTP backup "
      "address → refused without sending anything",
      skipped["state"] == "skipped" and off["state"] == "off" and plain["state"] == "failed"
      and "HTTPS" in plain["message"] and CALLS == [], (skipped, off, plain, CALLS))

# ── 0041 `scalp-backup upload` ───────────────────────────────────────
CALLS.clear()
rc_up = B.main(["upload"])
for a in B.archives():
    a.unlink()
rc_none = B.main(["upload"])
check("TC-VPS-0041 `scalp-backup upload` sends the newest local backup's slim copy again (exit 0); with no local "
      "backup it says so (exit 1)",
      rc_up == 0 and len(CALLS) == 1 and rc_none == 1, (rc_up, rc_none, CALLS))

uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
