# license_server/test_vps_logs.py
# ── VPS_LOG_UPLOAD_20261215 ── (TD-234) TC-VLOG-0001…0011
# After its nightly backup a VPS sends its day logs (PAPER activity included,
# token-shaped strings hidden) to POST /logs/upload; the droplet keeps 14 days per
# licence. End to end: the VPS side (vps/scalp_vps_backup.py) posts to the real
# licence server code on a local uvicorn. Temp HOME, temp DB and data dir,
# Telegram stubbed.
#   python3 license_server/test_vps_logs.py      (from the repo root)
import gzip
import hashlib
import json
import os
import platform
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ROOT = Path(tempfile.mkdtemp(prefix="vlog_root_"))
LIC = Path(tempfile.mkdtemp(prefix="vlog_lic_"))
os.environ.update(HOME=str(ROOT), SCALP_VPS_ROOT=str(ROOT), SCALP_BACKUP_RETRY_S="0",
                  SCALP_MACHINE_ID_FILE=str(ROOT / "machine-id"),
                  LICSRV_SECRETS_DIR=str(LIC / "secrets"), LICSRV_DB=str(LIC / "licenses.db"),
                  LICSRV_DATA_DIR=str(LIC / "data"))
for k in ("SCALP_LOG_UPLOAD", "SCALP_BACKUP_OFFSITE", "SCALP_BACKUP_SERVER"):
    os.environ.pop(k, None)
(LIC / "secrets").mkdir()
(LIC / "secrets" / "admin_secret.txt").write_text("test-admin-secret")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402
from cryptography.hazmat.primitives import serialization                          # noqa: E402
(LIC / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
sys.path.insert(0, str(REPO / "vps"))
sys.path.insert(1, str(HERE))
import scalp_vps_backup as B   # noqa: E402

OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


NOW = time.time()
DAY = lambda k: time.strftime("%Y-%m-%d", time.localtime(NOW - k * 86400))   # noqa: E731
APP = ROOT / ".scalp-app"
(APP / "logs" / "cas_observe").mkdir(parents=True)
(APP / "license").mkdir(parents=True)
(APP / "data").mkdir(parents=True)
sqlite3.connect(str(APP / "data" / "app.db")).execute("CREATE TABLE t (x)").connection.commit()
TG = "1234567890:AAH" + "x" * 32
SECRET_LINES = (
    f"[09:15:01] [TG] send failed https://api.telegram.org/bot{TG}/sendMessage\n"
    "[09:15:02] [KITE] login ok access_token=abcdEFGH1234abcdEFGH1234 user=AB1234\n"
    "[09:15:03] [KITE] request_token=Zx9Zx9Zx9Zx9Zx9Zx9Zx9Zx9 redirected\n"
    '[09:15:04] [CFG] {"api_key": "kiteapikey99", "api_secret": "s3cr3tvalue77"}\n'
    "[09:15:05] [HTTP] Authorization: token kiteapikey99:abcdEFGH1234abcdEFGH1234\n"
    "[09:15:06] [LIC] heartbeat SCLP-ABCD-EFGH-JKLM-NPQR ok\n"
)
KEEP_LINES = ("[09:16:00] [BB][WATCHDOG] Re-subscribed FUT token=15071234\n"
              "[09:17:00] [VET][PAPER][ENTRY] SELL NIFTY 24500 PE @ 82.40 lots=1\n")
LOGS = {DAY(0): SECRET_LINES + KEEP_LINES, DAY(1): "[10:00:00] [IC4][PAPER][EXIT] target hit +1200\n",
        DAY(2): "[11:00:00] [APS][OK] job\n", DAY(5): "[11:00:00] old day\n"}
for d, body in LOGS.items():
    (APP / "logs" / f"{d}.log").write_text(body)
(APP / "logs" / "backend.log").write_text("backend\n")
(APP / "logs" / "cas_observe" / f"{DAY(0)}.log").write_text("cas\n")
(ROOT / "machine-id").write_text("0123456789abcdef0123456789abcdef\n")
MID = hashlib.sha256(f"scalp-mid-v2|{platform.system()}|0123456789abcdef0123456789abcdef".encode()).hexdigest()

# ── the licence server, real code, on a local port ───────────────────
import notify                    # noqa: E402
notify.start_expiry_watcher = lambda fn: None
notify.send = lambda text: None
import liveness_watch           # noqa: E402
liveness_watch.start_watcher = lambda: None
import vps_backups as VB         # noqa: E402
VB.start_watcher = lambda send: None
import vps_logs as VL            # noqa: E402
import db                        # noqa: E402
import httpx                     # noqa: E402
import uvicorn                   # noqa: E402
import server                    # noqa: E402

KEY = db.create_license("Ravi VPS", "STANDARD", days=30)["key"]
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
BASE = f"http://127.0.0.1:{port}"
HTTPS = {"X-Forwarded-Proto": "https"}
CALLS = []
MODE = {"down": 0}


def via_local_server(url, path, headers):
    """B.post, but to the local server as Caddy would forward it (HTTPS)."""
    CALLS.append((url, dict(headers)))
    if MODE["down"]:
        raise OSError("connection refused")
    route = url[len("https://licence.test"):]
    r = httpx.post(BASE + route, content=path.read_bytes(),
                   headers={**headers, "Content-Type": "application/gzip", **HTTPS}, timeout=30)
    if r.status_code != 200:
        raise B.BackupError(f"HTTP {r.status_code}: {r.json().get('error') or r.json().get('message')}")
    return r.json()


B.post = via_local_server
B.OFFSITE_URL = "https://licence.test"
SLOT = VB.slot_of(KEY)


def stored(day):
    p = VL.STORE / SLOT / f"{day}.log.gz"
    return gzip.decompress(p.read_bytes()).decode() if p.exists() else None


def status():
    return json.loads((B.vps_dir() / "backup-status.json").read_text())


def log_calls():
    return [h for u, h in CALLS if u.endswith("/logs/upload")]


# ── 0001 the nightly run sends the day logs ──────────────────────────
rc = B.main(["run"])
st = status()
lc = log_calls()
check("TC-VLOG-0001 the nightly backup run also sends the app's day logs of the last 3 days (today, yesterday, "
      "the day before) to <server>/logs/upload over HTTPS with the licence key, this machine's id and the day; "
      "not older days, backend.log or logs in sub-folders; recorded under 'logs' in backup-status.json",
      rc == 0 and sorted(h["X-Scalp-Day"] for h in lc) == sorted([DAY(0), DAY(1), DAY(2)])
      and all(h["X-Scalp-Key"] == KEY and h["X-Scalp-Machine"] == MID for h in lc)
      and stored(DAY(1)) == LOGS[DAY(1)] and stored(DAY(2)) == LOGS[DAY(2)] and stored(DAY(5)) is None
      and st.get("state") == "ok" and st.get("offsite", {}).get("state") == "ok"
      and st.get("logs", {}).get("state") == "ok" and sorted(st["logs"]["sent"]) == sorted([DAY(0), DAY(1), DAY(2)])
      and not list(B.backups_dir().glob(".tmp-log-*")),
      (rc, [h.get("X-Scalp-Day") for h in lc], st.get("logs")))

# ── 0002 secrets hidden, trading lines kept ──────────────────────────
t0 = stored(DAY(0)) or ""
check("TC-VLOG-0002 before a log leaves the server, token-shaped values are replaced by <hidden> (Telegram bot "
      "token, Kite access / request token, API key and secret, Authorization header, licence key); trading lines "
      "and instrument tokens stay as they are; the count is recorded",
      t0 and TG not in t0 and "abcdEFGH1234abcdEFGH1234" not in t0 and "Zx9Zx9Zx9Zx9" not in t0
      and "kiteapikey99" not in t0 and "s3cr3tvalue77" not in t0 and "SCLP-ABCD" not in t0
      and "access_token=<hidden>" in t0 and '"api_secret": "<hidden>"' in t0 and "Authorization: <hidden>" in t0
      and "<licence>" in t0 and KEEP_LINES in t0 and st["logs"].get("hidden", 0) >= 6, (t0, st.get("logs")))

# ── 0003 only what changed is sent again ─────────────────────────────
CALLS.clear()
r_same = B.upload_logs()
n_same = len(log_calls())
with open(APP / "logs" / f"{DAY(0)}.log", "a") as f:
    f.write("[15:29:00] [VET][PAPER][EXIT] time exit\n")
CALLS.clear()
r_grow = B.upload_logs()
grown = log_calls()
check("TC-VLOG-0003 a second run with nothing new sends nothing; when today's log has grown (the app writes until "
      "midnight), only today is sent again and the droplet's copy is replaced",
      n_same == 0 and r_same["state"] == "ok" and r_same["sent"] == []
      and [h["X-Scalp-Day"] for h in grown] == [DAY(0)] and (stored(DAY(0)) or "").endswith("time exit\n"),
      (n_same, r_same, [h["X-Scalp-Day"] for h in grown]))


# ── 0004 who may send ────────────────────────────────────────────────
def raw_up(headers, body, https=True):
    h = {"Content-Type": "application/gzip", **headers, **(HTTPS if https else {})}
    return httpx.post(BASE + "/logs/upload", content=body, headers=h, timeout=30)


GZ = gzip.compress(b"[12:00:00] hello\n")
GOOD = {"X-Scalp-Key": KEY, "X-Scalp-Machine": MID, "X-Scalp-Day": DAY(0)}
before = sorted(p.name for p in (VL.STORE / SLOT).iterdir())
key2 = db.create_license("Other", "STANDARD", days=30)["key"]
revoked = db.create_license("Gone", "STANDARD", days=30)["key"]
with sqlite3.connect(LIC / "licenses.db") as c:
    c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", ("f" * 64, key2))
    c.execute("UPDATE licenses SET machine_id = ?, revoked = 1 WHERE key = ?", (MID, revoked))
codes = [raw_up(GOOD, GZ, https=False).status_code,
         raw_up({**GOOD, "X-Scalp-Key": "SCLP-NOPE-NOPE-NOPE-NOPE"}, GZ).status_code,
         raw_up({**GOOD, "X-Scalp-Key": key2}, GZ).status_code,
         raw_up({**GOOD, "X-Scalp-Key": revoked}, GZ).status_code,
         raw_up({k: v for k, v in GOOD.items() if k != "X-Scalp-Key"}, GZ).status_code]
check("TC-VLOG-0004 plain HTTP (the old :9100) is 404: a log never crosses in clear; an unknown key, a key bound "
      "to another machine, a revoked licence or no key: 403; nothing is stored",
      codes == [404, 403, 403, 403, 403] and sorted(p.name for p in (VL.STORE / SLOT).iterdir()) == before, codes)

# ── 0005 what is accepted ────────────────────────────────────────────
bad = [raw_up({**GOOD, "X-Scalp-Day": "yesterday"}, GZ).status_code,
       raw_up({**GOOD, "X-Scalp-Day": "2026-02-30"}, GZ).status_code,
       raw_up({**GOOD, "X-Scalp-Day": DAY(20)}, GZ).status_code,
       raw_up({**GOOD, "X-Scalp-Day": DAY(-3)}, GZ).status_code,
       raw_up({**GOOD, "X-Scalp-Day": "../../secrets"}, GZ).status_code,
       raw_up(GOOD, b"not gzip at all").status_code,
       raw_up(GOOD, gzip.compress(b"\x00\x01\x02binary")).status_code,
       raw_up(GOOD, gzip.compress(b"")).status_code]
check("TC-VLOG-0005 refused with 400: a day that is not YYYY-MM-DD or not a date, older than 14 days, in the "
      "future, a path; a body that is not gzip, not text, or empty; nothing is stored and nothing is left half-written",
      bad == [400] * 8 and sorted(p.name for p in (VL.STORE / SLOT).iterdir()) == before
      and not list((VL.STORE / ".incoming").glob("up-*")), bad)

# ── 0006 size caps ───────────────────────────────────────────────────
try:
    VL.precheck(VL.MAX_BYTES + 1)
    cap = None
except VB.Refused as e:
    cap = e.code
old_raw = VL.MAX_RAW
VL.MAX_RAW = 1 << 20
bomb = raw_up(GOOD, gzip.compress(b"A" * (3 << 20))).status_code
VL.MAX_RAW = old_raw
old_res = VL.RESERVE
VL.RESERVE = VL.free_bytes() + 1
low = raw_up(GOOD, GZ).status_code
VL.RESERVE = old_res
check("TC-VLOG-0006 a gzipped log over 24 MB is refused (413) before it is read; one that unpacks past the cap "
      "(a gzip bomb) is refused (413); when the disk would keep less than 3 GB free it is refused (507)",
      cap == 413 and bomb == 413 and low == 507, (cap, bomb, low))

# ── 0007 14 days kept ────────────────────────────────────────────────
src = Path(tempfile.mkdtemp(prefix="vlog_src_"))
for k in (13, 14, 30):
    p = src / f"{k}.gz"
    p.write_bytes(GZ)
    d = time.strftime("%Y-%m-%d", time.localtime(NOW - k * 86400))
    (VL.STORE / SLOT / f"{d}.log.gz").write_bytes(GZ)          # as if stored back then
later = VL.store(KEY, MID, "Ravi VPS", DAY(0), src / "13.gz", now=NOW)
kept = sorted(p.name[:10] for p in (VL.STORE / SLOT).glob("*.log.gz"))
check("TC-VLOG-0007 the droplet keeps 14 days per licence: each upload removes day logs older than that "
      "(every machine), and the list in meta.json follows",
      later["ok"] and DAY(13) in kept and DAY(14) not in kept and DAY(30) not in kept
      and set(VL.read_meta(SLOT)["days"]) <= set(kept), kept)

# ── 0008 a failure never costs the backup ────────────────────────────
n_local = len(B.archives())
with open(APP / "logs" / f"{DAY(0)}.log", "a") as f:
    f.write("[15:30:00] more\n")
MODE["down"] = 1
CALLS.clear()
rc_down = B.main(["run"])
st_down = status()
MODE["down"] = 0
CALLS.clear()
r_retry = B.upload_logs()
os.environ["SCALP_LOG_UPLOAD"] = "0"
CALLS.clear()
r_off = B.upload_logs()
n_off = len(log_calls())
os.environ.pop("SCALP_LOG_UPLOAD")
check("TC-VLOG-0008 droplet unreachable: the backup still succeeds and is kept, the logs are recorded as failed "
      "and sent at the next run; SCALP_LOG_UPLOAD=0 (or SCALP_BACKUP_OFFSITE=0) turns the upload off",
      rc_down == 0 and len(B.archives()) == n_local + 1 and st_down.get("state") == "ok"
      and st_down.get("logs", {}).get("state") == "failed" and r_retry["sent"] == [DAY(0)]
      and r_off["state"] == "off" and n_off == 0, (rc_down, st_down.get("logs"), r_retry, r_off))

# ── 0009 admin ───────────────────────────────────────────────────────
A = {"X-Admin-Secret": "test-admin-secret", **HTTPS}
lst = httpx.get(BASE + "/admin/vps_logs", headers=A)
lst_no = httpx.get(BASE + "/admin/vps_logs", headers=HTTPS).status_code
lst_http = httpx.get(BASE + "/admin/vps_logs", headers={"X-Admin-Secret": "test-admin-secret"}).status_code
row = [r for r in lst.json().get("machines", []) if r["id"] == SLOT] if lst.status_code == 200 else []
dl = httpx.get(BASE + f"/admin/vps_logs/{SLOT}/{DAY(1)}", headers=A)
dl_no = httpx.get(BASE + f"/admin/vps_logs/{SLOT}/{DAY(1)}", headers=HTTPS).status_code
dl_bad = [httpx.get(BASE + p, headers=A).status_code for p in
          (f"/admin/vps_logs/{SLOT}/latest", f"/admin/vps_logs/{SLOT}/{DAY(9)}",
           "/admin/vps_logs/..%2F..%2Fsecrets/2026-12-01", "/admin/vps_logs/0123456789abcdef/" + DAY(1))]
check("TC-VLOG-0009 admin: the list (label, days, size; no licence keys) and the download need the admin secret "
      "over HTTPS; the download is the stored day; any other name, day or id is 404",
      lst.status_code == 200 and row and row[0]["label"] == "Ravi VPS" and DAY(1) in row[0]["days"]
      and KEY not in lst.text and lst_no == 403 and lst_http == 404 and dl.status_code == 200
      and gzip.decompress(dl.content).decode() == LOGS[DAY(1)] and dl_no == 403 and dl_bad == [404] * 4,
      (lst.status_code, lst.text[:200], dl.status_code, dl_no, dl_bad))

# ── 0010 deploy + Caddy ──────────────────────────────────────────────
dep = (HERE / "deploy-license-server.command").read_text()
cf = (REPO / "monitor_server" / "Caddyfile").read_text()
lic_block = cf[cf.index("139-59-8-202.sslip.io:8443"):]
check("TC-VLOG-0010 the deploy checks and copies vps_logs.py; Caddy on :8443 allows 32 MB on /logs/upload, "
      "1 GB on /backup/upload and keeps 1 MB for everything else",
      dep.count("vps_logs.py") >= 2 and "@log_upload path /logs/upload" in lic_block
      and "@not_backup_upload not path /backup/upload /logs/upload" in lic_block
      and "request_body @log_upload {\n\t\tmax_size 32MB" in lic_block
      and "request_body @backup_upload {\n\t\tmax_size 1GB" in lic_block
      and "request_body @not_backup_upload {\n\t\tmax_size 1MB" in lic_block)

# ── 0011 the user is told ────────────────────────────────────────────
import onboard                   # noqa: E402
vps_st = {"key": KEY, "label": "Ravi", "facts": {}, "vps": {"hostname": "scalp-ravi", "ip": "203.0.113.7",
                                                            "strategies": {"VET_V1": {"mode": "PAPER", "lots": 1}}}}
ws = onboard.welcome_sheet(vps_st, {"label": "Ravi", "entitlements": {}})
ws_plain = onboard.welcome_sheet({"key": KEY, "label": "Ravi", "facts": {}, "vps": None},
                                 {"label": "Ravi", "entitlements": {"strategies": ["VET_V1"]}})
check("TC-VLOG-0011 the welcome sheet of a VPS user says that the server sends its daily app log (PAPER trades "
      "included) to the support server, kept 14 days; a user without a VPS is not told (nothing is sent)",
      "PAPER trades included" in ws["text"] and "14 days" in ws["text"] and "PAPER trades included" in ws["html"]
      and "PAPER trades" not in ws_plain["text"] and "PAPER trades" not in ws_plain["html"], ws["text"])

uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
