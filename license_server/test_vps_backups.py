# license_server/test_vps_backups.py
# ── VPS_OFFSITE_BACKUP_20261208 ── (TD-175) TC-VBK-0001…0010
# A VPS uploads a slim nightly backup to POST /backup/upload (HTTPS only, its
# licence key + bound machine); the droplet keeps the latest and a weekly copy,
# refuses broker credentials, and alerts the admin after 36 h without one.
# Hermetic: temp DB and data dir, a real uvicorn on 127.0.0.1, Telegram stubbed.
#   python3 license_server/test_vps_backups.py      (from the repo root)
import io, json, os, shutil, socket, sqlite3, sys, tarfile, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_vbk_"))
os.environ.update(LICSRV_SECRETS_DIR=str(TMP / "secrets"), LICSRV_DB=str(TMP / "licenses.db"),
                  LICSRV_DATA_DIR=str(TMP / "data"))
(TMP / "secrets").mkdir()
(TMP / "secrets" / "admin_secret.txt").write_text("test-admin-secret")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402
from cryptography.hazmat.primitives import serialization                          # noqa: E402
(TMP / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
sys.path.insert(0, str(HERE))
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


SENT = []
import notify                    # noqa: E402
notify.start_expiry_watcher = lambda fn: None
notify.send = lambda text: SENT.append(text)
import liveness_watch           # noqa: E402
liveness_watch.start_watcher = lambda: None
import vps_backups as VB         # noqa: E402
VB.start_watcher = lambda send: None
import db                        # noqa: E402
import httpx                     # noqa: E402
import uvicorn                   # noqa: E402
import server                    # noqa: E402

VPS_ID, OTHER_ID = "2" * 64, "3" * 64


def licence(machine_id, label):
    k = db.create_license(label, "STANDARD", days=30)["key"]
    with sqlite3.connect(TMP / "licenses.db") as c:
        c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (machine_id, k))
    return k


def archive(files: dict, extra=None) -> bytes:
    """A .tar.gz with .scalp-app/<name> members."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        d = tarfile.TarInfo(".scalp-app"); d.type = tarfile.DIRTYPE; d.mode = 0o755
        t.addfile(d)
        for name, body in files.items():
            b = body.encode()
            ti = tarfile.TarInfo(name if name.startswith(("/", "..", "x/")) else f".scalp-app/{name}")
            ti.size = len(b); ti.mode = 0o644
            t.addfile(ti, io.BytesIO(b))
        for ti in extra or []:
            t.addfile(ti)
    return buf.getvalue()


GOOD = archive({"data/app.db": "SQLite format 3\x00" + "x" * 5000, "strategies/VET_V1.json": "{}",
                "app_settings.json": "{}"})

s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(100):
    if uv.started:
        break
    time.sleep(0.05)
c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30)
HTTPS = {"X-Forwarded-Proto": "https"}
ADMIN = {**HTTPS, "X-Admin-Secret": "test-admin-secret"}


def up(key, machine, body, https=True, extra=None):
    h = {"X-Scalp-Key": key, "X-Scalp-Machine": machine, "Content-Type": "application/gzip",
         **(HTTPS if https else {}), **(extra or {})}
    return c.post("/backup/upload", content=body, headers=h)


def slot_dir(key):
    return VB.STORE / VB.slot_of(key)


K = licence(VPS_ID, "Dhivakar VPS")

# ── 0001 / 0002 ───────────────────────────────────────────────────────
r = up(K, VPS_ID, GOOD)
d = slot_dir(K)
meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
check("TC-VBK-0001 a VPS uploads its slim backup over HTTPS with its licence key and bound machine: kept as "
      "latest and (first time) weekly, owner-only, labelled with the licence's name",
      r.status_code == 200 and r.json().get("ok") and (d / "latest.tar.gz").read_bytes() == GOOD
      and (d / "weekly.tar.gz").read_bytes() == GOOD and meta.get("label") == "Dhivakar VPS"
      and oct(d.stat().st_mode & 0o777) == "0o700" and oct((d / "latest.tar.gz").stat().st_mode & 0o777) == "0o600",
      (r.status_code, r.text, meta))

plain = up(K, VPS_ID, GOOD, https=False)
check("TC-VBK-0002 the same upload over plain HTTP (the old :9100) is refused (404): user data never crosses in clear",
      plain.status_code == 404, plain.status_code)

# ── 0003 auth ─────────────────────────────────────────────────────────
before = (d / "latest.tar.gz").stat().st_mtime_ns
other = archive({"strategies/X.json": "{\"other\": 1}"})
codes = [up("SCLP-NOPE-NOPE-NOPE", VPS_ID, other).status_code, up(K, OTHER_ID, other).status_code,
         up("", "", other).status_code]
KR = licence(VPS_ID, "revoked one")
db.set_revoked(KR, True)
codes.append(up(KR, VPS_ID, other).status_code)
check("TC-VBK-0003 an unknown key, the right key from another machine, no key, or a revoked licence: 403, "
      "nothing stored",
      codes == [403, 403, 403, 403] and (d / "latest.tar.gz").stat().st_mtime_ns == before
      and not slot_dir(KR).exists(), codes)

# ── 0004 / 0005 contents ──────────────────────────────────────────────
creds = [up(K, VPS_ID, archive({"zerodha/credentials.json": "{\"api_secret\": \"s\"}"})).status_code,
         up(K, VPS_ID, archive({"angelone/bindings.json": "{}"})).status_code,
         up(K, VPS_ID, archive({"relay_config.json": "{}"})).status_code,
         up(K, VPS_ID, archive({"telegram_config.json": "{}"})).status_code]
check("TC-VBK-0004 an archive holding broker credentials (zerodha/, angelone/, relay_config.json, "
      "telegram_config.json) is refused (400) and not kept, not even half-written",
      creds == [400] * 4 and (d / "latest.tar.gz").read_bytes() == GOOD
      and not list((VB.STORE / ".incoming").glob("up-*")), creds)

# ── BACKUPS_20261224 ── (DEF-255) TC-BKUP-0003…0006: a login file INSIDE an allowed folder. A VPS on an older
# version still sends one when it has it; refusing the archive would stop its backups, so the file is taken out,
# the rest is kept, and the admin is told.
KO = licence("5" * 64, "Old VPS")
do = slot_dir(KO)


def members(path):
    with tarfile.open(path) as t:
        return {m.name: t.extractfile(m).read() for m in t if m.isfile()}


SENT.clear()
clean = archive({"data/app.db": "db", "state/TSG_V2_session.json": "{}", "state/futures_token_registry.json": "{}",
                 "license/license_key.txt": "K", "license/token.jwt": "j", "exports/picks/2026-12-23.jsonl": "{}"})
r = up(KO, "5" * 64, clean)
check("TC-BKUP-0003 an older VPS whose backup holds no login file is stored exactly as sent (the licence and the "
      "strategies' session files included), with no alert",
      r.status_code == 200 and (do / "latest.tar.gz").read_bytes() == clean and not SENT and "removed" not in r.json(),
      (r.status_code, r.text, SENT))
DIRTY = {"data/app.db": "db-of-tonight", "state/PE_1.json": "{}", "state/fleet_view_session.json": "PORTAL-TOKEN",
         "state/dhan_creds.json": "DHAN-TOKEN", "config/tvx_v1.json": "READ-TOKEN", "config/telegram_config.json": "BOT",
         "state/x/Zerodha/credentials.json": "KITE", "exports/relay_config.json.bak-1": "SSH"}
r = up(KO, "5" * 64, archive(DIRTY))
kept = members(do / "latest.tar.gz")
left = [p for p in do.rglob("*") if p.is_file() and p.name not in ("latest.tar.gz", "weekly.tar.gz", "meta.json")]
check("TC-BKUP-0004 an older VPS whose backup does hold login files inside allowed folders: its backup is kept "
      "(200, tonight's trades), every login file is taken out first, at any depth and in any case",
      r.status_code == 200 and set(kept) == {".scalp-app/data/app.db", ".scalp-app/state/PE_1.json"}
      and kept[".scalp-app/data/app.db"] == b"db-of-tonight" and r.json().get("files") == 2 and not left
      and oct((do / "latest.tar.gz").stat().st_mode & 0o777) == "0o600"
      and not list((VB.STORE / ".incoming").glob("up-*")), (r.status_code, r.text, sorted(kept), left))
n1 = len(SENT)
up(KO, "5" * 64, archive(DIRTY))
n2 = len(SENT)
lst_removed = [b for b in VB.snapshot()["backups"] if b["id"] == VB.slot_of(KO)][0].get("removed")
up(KO, "5" * 64, clean)
after_clean = [b for b in VB.snapshot()["backups"] if b["id"] == VB.slot_of(KO)][0].get("removed")
up(KO, "5" * 64, archive(DIRTY))
check("TC-BKUP-0005 the admin gets one Telegram message naming the machine and the files (never their content), not "
      "one every night; the admin list shows it until a clean backup arrives, after which it can alert again",
      n1 == 1 and n2 == 1 and "Old VPS" in SENT[0] and "state/fleet_view_session.json" in SENT[0]
      and "TOKEN" not in SENT[0] and lst_removed and "state/dhan_creds.json" in lst_removed and not after_clean
      and len(SENT) == 2, (n1, n2, SENT, lst_removed, after_clean))
only = up(KO, "5" * 64, archive({"state/dhan_creds.json": "x"})).status_code
check("TC-BKUP-0006 a backup made only of login files is refused (400) and the last good copy stays",
      only == 400 and ".scalp-app/data/app.db" in members(do / "latest.tar.gz"), only)
SENT.clear()
shutil.rmtree(do)                                          # out of the way of the overdue scan below

link = tarfile.TarInfo(".scalp-app/data/evil"); link.type = tarfile.SYMTYPE; link.linkname = "/etc/passwd"
bad = [up(K, VPS_ID, archive({"x/outside.txt": "1"})).status_code,
       up(K, VPS_ID, archive({}, extra=[link])).status_code,
       up(K, VPS_ID, b"not a tar at all").status_code,
       up(K, VPS_ID, archive({})).status_code]
check("TC-VBK-0005 a path outside .scalp-app/, a link, something that is not a .tar.gz, or an empty archive: 400",
      bad == [400] * 4 and (d / "latest.tar.gz").read_bytes() == GOOD, bad)

# ── 0006 weekly rotation (store() with a clock) ───────────────────────
K2 = licence("4" * 64, "rotation")


def put(body, now):
    p, f = VB.incoming_file()
    with f:
        f.write(body)
    return VB.store(K2, "4" * 64, "", p, now=now)


T0 = 1_800_000_000.0
day1, day2, day9 = archive({"VERSION": "1"}), archive({"VERSION": "2"}), archive({"VERSION": "9"})
put(day1, T0)
put(day2, T0 + 86400)
d2 = slot_dir(K2)
mid_week = ((d2 / "latest.tar.gz").read_bytes() == day2, (d2 / "weekly.tar.gz").read_bytes() == day1,
            (d2 / "latest.tar.gz").stat().st_ino != (d2 / "weekly.tar.gz").stat().st_ino)
put(day9, T0 + 8 * 86400)
after = ((d2 / "latest.tar.gz").read_bytes() == day9, (d2 / "weekly.tar.gz").read_bytes() == day9,
         (d2 / "latest.tar.gz").stat().st_ino == (d2 / "weekly.tar.gz").stat().st_ino)
check("TC-VBK-0006 two copies per licence: each upload replaces latest; weekly stays (day 1) until it is 7 days "
      "old, then becomes the newest (a hard link: no extra space)",
      mid_week == (True, True, True) and after == (True, True, True)
      and sorted(p.name for p in d2.iterdir()) == ["latest.tar.gz", "meta.json", "weekly.tar.gz"], (mid_week, after))

# ── 0007 size and disk ────────────────────────────────────────────────
try:
    VB.precheck(VB.MAX_BYTES + 1)
    big = 200
except VB.Refused as e:
    big = e.code
real = VB.RESERVE
VB.RESERVE = 1 << 60
full = up(K, VPS_ID, GOOD).status_code
VB.RESERVE = real
check("TC-VBK-0007 a backup over the size cap is refused (413) before it is read; when the disk would keep less "
      "than 3 GB free the upload is refused (507) and the previous copy stays",
      big == 413 and full == 507 and (d / "latest.tar.gz").read_bytes() == GOOD, (big, full))

# ── 0008 overdue alert ────────────────────────────────────────────────
SENT.clear()
last = json.loads((d / "meta.json").read_text())["latest_at"]
quiet = VB.scan_once(notify.send, now=last + 35 * 3600)
first = VB.scan_once(notify.send, now=last + 37 * 3600)
again = VB.scan_once(notify.send, now=last + 40 * 3600)
n_alerts = len(SENT)
r = up(K, VPS_ID, GOOD)
check("TC-VBK-0008 a VPS that has not backed up for 36 h raises one admin alert (not before, not repeated); "
      "its next upload sends a 'resumed' note and clears it",
      quiet == [] and first == [VB.slot_of(K)] and again == [] and n_alerts == 1 and "overdue" in SENT[0]
      and "Dhivakar VPS" in SENT[0] and r.status_code == 200 and len(SENT) == 2 and "resumed" in SENT[1]
      and "alerted_at" not in json.loads((d / "meta.json").read_text()), SENT)

# ── 0009 admin ────────────────────────────────────────────────────────
lst_no = c.get("/admin/vps_backups", headers=HTTPS).status_code
lst = c.get("/admin/vps_backups", headers=ADMIN)
row = [b for b in lst.json().get("backups", []) if b["id"] == VB.slot_of(K)]
dl = c.get(f"/admin/vps_backups/{VB.slot_of(K)}/latest", headers=ADMIN)
dl_no = c.get(f"/admin/vps_backups/{VB.slot_of(K)}/latest", headers=HTTPS).status_code
dl_bad = [c.get(u, headers=ADMIN).status_code for u in
          (f"/admin/vps_backups/{VB.slot_of(K)}/monthly", "/admin/vps_backups/..%2F..%2Fsecrets/latest",
           "/admin/vps_backups/0123456789abcdef/latest")]
check("TC-VBK-0009 admin: the list (no licence keys in it) and the download need the admin secret over HTTPS; "
      "the download is the stored file; any other name or id is 404",
      lst_no == 403 and lst.status_code == 200 and row and row[0]["label"] == "Dhivakar VPS"
      and K not in lst.text and "free_bytes" in lst.json() and dl.status_code == 200 and dl.content == GOOD
      and dl_no == 403 and dl_bad == [404, 404, 404], (lst_no, lst.text[:200], dl.status_code, dl_no, dl_bad))

# ── 0010 deploy + Caddy ───────────────────────────────────────────────
dep = (HERE / "deploy-license-server.command").read_text()
cf = (HERE.parent / "monitor_server" / "Caddyfile").read_text()
lic_block = cf[cf.index("139-59-8-202.sslip.io:8443"):]
check("TC-VBK-0010 the deploy checks and copies vps_backups.py; Caddy on :8443 allows 1 GB only on "
      "/backup/upload and keeps 1 MB for everything else",
      dep.count("vps_backups.py") >= 2 and "@backup_upload path /backup/upload" in lic_block
      and "@not_backup_upload not path /backup/upload" in lic_block
      and "request_body @backup_upload {\n\t\tmax_size 1GB" in lic_block
      and "request_body @not_backup_upload {\n\t\tmax_size 1MB" in lic_block
      and "request_body {" not in lic_block)

uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
