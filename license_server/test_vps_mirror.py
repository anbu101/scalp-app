# license_server/test_vps_mirror.py
# ── TRUST_MIRROR_20261217 ── (TD-276) TC-TRUST-0053…0060
# An admin licence, from its own machine, reads a filtered copy of a VPS's latest
# backup: only after the owner's consent is switched on, allow-listed members only,
# 6 pulls a day, every call in the audit log.
# Hermetic: temp DB and data dir, a real uvicorn on 127.0.0.1, Telegram stubbed.
#   python3 license_server/test_vps_mirror.py      (from the repo root)
import io, json, os, socket, sqlite3, sys, tarfile, tempfile, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_mir_"))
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
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:400]}]")


import notify                    # noqa: E402
notify.start_expiry_watcher = lambda fn: None
notify.send = lambda text: None
import liveness_watch           # noqa: E402
liveness_watch.start_watcher = lambda: None
import vps_backups as VB         # noqa: E402
VB.start_watcher = lambda send: None
import vps_mirror as VM          # noqa: E402
import db                        # noqa: E402
import httpx                     # noqa: E402
import uvicorn                   # noqa: E402
import server                    # noqa: E402

VPS_ID, MAC_ID, STD_ID, OTHER_ID = "2" * 64, "4" * 64, "5" * 64, "6" * 64


def licence(machine_id, label, tier="STANDARD"):
    k = db.create_license(label, tier, days=30)["key"]
    with sqlite3.connect(TMP / "licenses.db") as c:
        c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (machine_id, k))
    return k


def archive(files: dict, extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        d = tarfile.TarInfo(".scalp-app"); d.type = tarfile.DIRTYPE; d.mode = 0o755
        t.addfile(d)
        for name, body in files.items():
            b = body.encode()
            ti = tarfile.TarInfo(f".scalp-app/{name}"); ti.size = len(b); ti.mode = 0o644
            t.addfile(ti, io.BytesIO(b))
    return buf.getvalue()


FILES = {"data/app.db": "SQLite format 3\x00trades", "slippage/slippage.db": "stamps",
         "slippage/raw/2026-12-17.json": "{\"orders\": []}", "exports/trust_config.json": "{\"sessions\": []}",
         "recon/recon.db": "recon", "trade_intents/kill.json": "{}", "VERSION": "app=12.0.90",
         "license/license_key.txt": "SCLP-SECRET", "license/token.json": "{}", "config/x.json": "{}",
         "strategies/VET_V1.json": "{}", "state/session.json": "{}", "app_settings.json": "{}",
         "global_config.json": "{}", "strategy_config.json": "{}", "VERSION.bak/x": "no", "trust.db": "top-level db"}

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

K_VPS = licence(VPS_ID, "Dhivakar VPS")
K_OTHER = licence(OTHER_ID, "Another VPS")
K_MAC = licence(MAC_ID, "Anbu Mac", "ADMIN")
K_STD = licence(STD_ID, "A standard user")
SLOT, SLOT2 = VB.slot_of(K_VPS), VB.slot_of(K_OTHER)
for k, m in ((K_VPS, VPS_ID), (K_OTHER, OTHER_ID)):
    r = c.post("/backup/upload", content=archive(FILES), headers={"X-Scalp-Key": k, "X-Scalp-Machine": m,
                                                                    "Content-Type": "application/gzip", **HTTPS})
    assert r.status_code == 200, r.text
ORIGINAL = (VB.STORE / SLOT / "latest.tar.gz").read_bytes()


def me(key=None, machine=None, https=True):
    return {"X-Scalp-Key": K_MAC if key is None else key, "X-Scalp-Machine": MAC_ID if machine is None else machine,
            **(HTTPS if https else {})}


def members(body: bytes) -> list:
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as t:
        return sorted(m.name for m in t if m.isfile())


# ── BACKUPS_20261224 ── (DEF-255) TC-BKUP-0007
check("TC-BKUP-0007 the read-only mirror never carries a login file either, also from a backup stored before the fix "
      "(a copied Kite or relay file under data/ or exports/); ordinary files still pass",
      not VM.allowed(".scalp-app/data/zerodha/credentials.json") and not VM.allowed(".scalp-app/exports/relay_config.json.bak-1")
      and VM.allowed(".scalp-app/data/app.db") and VM.allowed(".scalp-app/exports/trust_config.json"))

# ── 0053 consent is off by default ────────────────────────────────────
r = c.get("/mirror/list", headers=me())
p = c.get("/mirror/latest", params={"id": SLOT}, headers=me())
check("TC-TRUST-0053 before the owner's consent is switched on, an admin sees no backup and a pull is 404",
      r.status_code == 200 and r.json()["sources"] == [] and p.status_code == 404, (r.text, p.status_code))

# ── 0054 the admin switches consent on, per backup ────────────────────
bad = [c.post(f"/admin/vps_backups/{SLOT}/mirror", json={"allow": True}, headers=HTTPS).status_code,
       c.post(f"/admin/vps_backups/{SLOT}/mirror", json={"allow": True}, headers={"X-Admin-Secret": "test-admin-secret"}).status_code,
       c.post("/admin/vps_backups/0000000000000000/mirror", json={"allow": True}, headers=ADMIN).status_code,
       c.post(f"/admin/vps_backups/{SLOT}/mirror", json={"allow": "yes please"}, headers=ADMIN).status_code]
on = c.post(f"/admin/vps_backups/{SLOT}/mirror", json={"allow": True}, headers=ADMIN)
r = c.get("/mirror/list", headers=me())
rows = c.get("/admin/vps_backups", headers=ADMIN).json()["backups"]
check("TC-TRUST-0054 consent needs the admin secret over HTTPS and a real backup; once on, only that backup is offered",
      bad[0] in (401, 403) and bad[1] == 404 and bad[2] == 404 and bad[3] == 422 and on.status_code == 200
      and [x["id"] for x in r.json()["sources"]] == [SLOT] and r.json()["sources"][0]["label"] == "Dhivakar VPS"
      and {x["id"]: x.get("mirror") for x in rows} == {SLOT: True, SLOT2: False}, (bad, on.text, r.text, rows))

# ── 0055 who may read ─────────────────────────────────────────────────
KR = licence("7" * 64, "revoked admin", "ADMIN")
db.set_revoked(KR, True)
codes = [c.get("/mirror/latest", params={"id": SLOT}, headers=me(key=K_STD, machine=STD_ID)).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(machine=OTHER_ID)).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(key="SCLP-NOPE-NOPE-NOPE")).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(key="", machine="")).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(key=KR, machine="7" * 64)).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(key=K_VPS, machine=VPS_ID)).status_code,
         c.get("/mirror/list", headers=me(key=K_STD, machine=STD_ID)).status_code]
plain = [c.get("/mirror/list", headers=me(https=False)).status_code,
         c.get("/mirror/latest", params={"id": SLOT}, headers=me(https=False)).status_code]
check("TC-TRUST-0055 a standard licence, an admin key from another machine, an unknown / missing / revoked key, and the "
      "VPS's own standard licence are refused (403); plain HTTP is 404",
      codes == [403] * 7 and plain == [404, 404], (codes, plain))

# ── 0056 the filtered copy ────────────────────────────────────────────
r = c.get("/mirror/latest", params={"id": SLOT}, headers=me())
got = members(r.content) if r.status_code == 200 else []
check("TC-TRUST-0056 the pull carries data/, slippage/, exports/, recon/, trade_intents/ and VERSION only: never "
      "license/, config/, strategies/, state/ or a settings file",
      got == [".scalp-app/VERSION", ".scalp-app/data/app.db", ".scalp-app/exports/trust_config.json",
              ".scalp-app/recon/recon.db", ".scalp-app/slippage/raw/2026-12-17.json", ".scalp-app/slippage/slippage.db",
              ".scalp-app/trade_intents/kill.json"], (r.status_code, got))
with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as t:
    body = t.extractfile(".scalp-app/data/app.db").read()
check("TC-TRUST-0056 file contents are byte-exact and the stored backup is unchanged",
      body == FILES["data/app.db"].encode() and (VB.STORE / SLOT / "latest.tar.gz").read_bytes() == ORIGINAL
      and b"SCLP-SECRET" not in r.content and float(r.headers.get("x-mirror-latest-at") or 0) > 0)
r2 = c.get("/mirror/latest", params={"id": SLOT2}, headers=me())
r3 = c.get("/mirror/latest", params={"id": "../" + SLOT}, headers=me())
check("TC-TRUST-0056 a backup without consent, or a made-up id, is 404 for the same admin",
      r2.status_code == 404 and r3.status_code == 404, (r2.status_code, r3.status_code))

# ── 0057 six pulls a day ──────────────────────────────────────────────
codes = [c.get("/mirror/latest", params={"id": SLOT}, headers=me()).status_code for _ in range(6)]
check("TC-TRUST-0057 six file pulls a day per calling licence, then 429; a refused or not-found call does not count; "
      "the list stays open", codes == [200] * 5 + [429] and c.get("/mirror/list", headers=me()).status_code == 200, codes)
day = VM._day(time.time())
(VM._dir() / "pulls.json").write_text(json.dumps({"2020-01-01": {VB.slot_of(K_MAC): 6}}))
check("TC-TRUST-0057 the count starts again the next day",
      c.get("/mirror/latest", params={"id": SLOT}, headers=me()).status_code == 200
      and list(json.loads((VM._dir() / "pulls.json").read_text())) == [day])

# ── 0058 a new upload is what the next pull carries ───────────────────
built = sorted(p.name for p in VM._dir().glob(f"{SLOT}-*.tar.gz"))
time.sleep(1.1)
r = c.post("/backup/upload", content=archive({**FILES, "data/app.db": "SQLite format 3\x00NEWER"}),
           headers={"X-Scalp-Key": K_VPS, "X-Scalp-Machine": VPS_ID, "Content-Type": "application/gzip", **HTTPS})
r = c.get("/mirror/latest", params={"id": SLOT}, headers=me())
with tarfile.open(fileobj=io.BytesIO(r.content), mode="r:gz") as t:
    body = t.extractfile(".scalp-app/data/app.db").read()
now_built = sorted(p.name for p in VM._dir().glob(f"{SLOT}-*.tar.gz"))
check("TC-TRUST-0058 after the VPS uploads again the pull carries the new backup, consent stays on, and one built "
      "copy is kept", body.endswith(b"NEWER") and VM.is_allowed(SLOT) and len(built) == 1 and len(now_built) == 1
      and built != now_built, (built, now_built))

# ── 0059 consent withdrawn ────────────────────────────────────────────
off = c.post(f"/admin/vps_backups/{SLOT}/mirror", json={"allow": False}, headers=ADMIN)
check("TC-TRUST-0059 consent switched off: the backup is no longer offered or served, and the built copy is removed",
      off.status_code == 200 and c.get("/mirror/list", headers=me()).json()["sources"] == []
      and c.get("/mirror/latest", params={"id": SLOT}, headers=me()).status_code == 404
      and not list(VM._dir().glob(f"{SLOT}-*.tar.gz")))

# ── 0060 the audit log ────────────────────────────────────────────────
a = c.get("/admin/mirror_audit", headers=ADMIN)
rows = a.json()["audit"] if a.status_code == 200 else []
text = json.dumps(rows)
check("TC-TRUST-0060 every list and pull is in the audit log with who, which backup and the result; never a licence key",
      c.get("/admin/mirror_audit", headers=HTTPS).status_code in (401, 403)
      and any(x["action"] == "pull" and x["result"] == "ok" and x["target"] == SLOT and x["bytes"] > 0
              and x["label"] == "Anbu Mac" for x in rows)
      and any(x["result"] == "refused" for x in rows) and any(x["result"] == "limit" for x in rows)
      and any(x["result"] == "not offered" for x in rows) and any(x["action"] == "list" for x in rows)
      and K_MAC not in text and K_STD not in text and K_VPS not in text
      and oct((VM._dir() / "audit.log").stat().st_mode & 0o777) == "0o600", rows[-6:])

uv.should_exit = True
import shutil                    # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
for x in FAILS:
    print("  FAILED:", x)
sys.exit(1 if FAILS else 0)
