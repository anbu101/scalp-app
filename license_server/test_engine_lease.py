# license_server/test_engine_lease.py
# ── ENGINE_LEASE_20261208 ── (TD-172) one LIVE engine per broker account:
# the first machine to claim holds it, a second is refused until the holder
# releases it or falls silent for 3 minutes. Hermetic: temp DB and data dir.
#   cd license_server && python3 test_engine_lease.py
import os, sqlite3, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_lease_"))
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


import notify                    # noqa: E402
notify.start_expiry_watcher = lambda fn: None
notify.send = lambda text: None
import liveness_watch           # noqa: E402
liveness_watch.start_watcher = lambda: None
import db                        # noqa: E402
import server                    # noqa: E402
import engine_lease as EL        # noqa: E402
from fastapi import HTTPException            # noqa: E402
from pydantic import ValidationError         # noqa: E402

MAC, VPS = "1" * 64, "2" * 64
ACC = "a" * 32                   # one Zerodha account
OTHER_ACC = "b" * 32


def licence(machine_id, label):
    k = db.create_license(label, "STANDARD", days=30)["key"]
    with sqlite3.connect(TMP / "licenses.db") as c:
        c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (machine_id, k))
    return k


def lease(key, machine_id, account=ACC, action="claim", label=""):
    return server.engine_lease_route(server.EngineLeaseRequest(
        key=key, machine_id=machine_id, account=account, action=action, label=label))


K_MAC = licence(MAC, "Dhivakar Mac")
K_VPS = licence(VPS, "Dhivakar VPS")

r1 = lease(K_MAC, MAC, label="mac")
r2 = lease(K_MAC, MAC, label="mac")
check("TC-LEASE-0101 the first LIVE engine to claim an account holds it; its own next claim is granted again",
      r1.get("granted") is True and r2.get("granted") is True and r1.get("ttl") == 180, (r1, r2))

r = lease(K_VPS, VPS, label="vps")
check("TC-LEASE-0102 a second machine (its own licence key) claiming the same account is refused, "
      "and told who holds it",
      r.get("ok") is True and r.get("granted") is False and r.get("holder") == "mac", r)

r = lease(K_VPS, VPS, account=OTHER_ACC, label="vps")
check("TC-LEASE-0103 a different account is not affected", r.get("granted") is True, r)

st = EL._load()
st[ACC]["seen"] -= 181
EL._save(st)
r = lease(K_VPS, VPS, label="vps")
r_old = lease(K_MAC, MAC, label="mac")
check("TC-LEASE-0104 a holder silent for over 3 minutes (app closed, laptop asleep) is taken over; "
      "the old holder is then refused",
      r.get("granted") is True and r_old.get("granted") is False and r_old.get("holder") == "vps", (r, r_old))

r_wrong = lease(K_MAC, MAC, action="release")
still = lease(K_MAC, MAC)
r_rel = lease(K_VPS, VPS, action="release")
r_mac = lease(K_MAC, MAC, label="mac")
check("TC-LEASE-0105 only the holder can release; after its release another machine gets it at once",
      r_wrong.get("released") is False and still.get("granted") is False
      and r_rel.get("released") is True and r_mac.get("granted") is True, (r_wrong, still, r_rel, r_mac))

lic = db.get_license(K_VPS)
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("UPDATE licenses SET revoked = 1 WHERE key = ?", (K_VPS,))
r_rev = lease(K_VPS, VPS)
with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("UPDATE licenses SET revoked = 0 WHERE key = ?", (K_VPS,))
r_mm = lease(K_VPS, "3" * 64)
r_unk = lease("ZZZZ-ZZZZ-ZZZZ", VPS)
check("TC-LEASE-0106 a revoked or unknown licence, or a machine the licence is not bound to, gets the usual "
      "denial and never touches a lease",
      r_rev.get("status") == "revoked" and r_mm.get("status") == "machine_mismatch"
      and r_unk.get("status") == "unknown_key" and EL._load()[ACC]["key"] == K_MAC, (r_rev, r_mm, r_unk))

bad = []
for acc, act in (("A" * 32, "claim"), ("g" * 32, "claim"), (ACC, "steal")):
    try:
        lease(K_MAC, MAC, account=acc, action=act)
        bad.append((acc, act))
    except HTTPException as e:
        if e.status_code != 400:
            bad.append((acc, act, e.status_code))
try:
    server.EngineLeaseRequest(key=K_MAC, machine_id=MAC, account="a" * 31)
    bad.append("short")
except ValidationError:
    pass
check("TC-LEASE-0107 the account must be 32 lowercase hex characters (a hash, never a client id) and the "
      "action claim or release; anything else is 400 / 422", not bad, bad)

snap = EL.snapshot()
before = dict(EL._load())
import importlib                 # noqa: E402
importlib.reload(EL)
check("TC-LEASE-0108 leases survive a server restart (engine_leases.json), and the admin list shows "
      "holder label and age with the key shortened",
      EL._load() == before and snap[ACC[:8]]["label"] == "mac" and snap[ACC[:8]]["active"] is True
      and K_MAC not in str(snap), snap)

try:
    server.admin_engine_leases(x_admin_secret="wrong")
    denied = False
except HTTPException as e:
    denied = e.status_code == 403
check("TC-LEASE-0109 /admin/engine_leases needs the admin secret",
      denied and ACC[:8] in server.admin_engine_leases(x_admin_secret="test-admin-secret"))

src = (HERE / "deploy-license-server.command").read_text()
check("TC-LEASE-0110 deploy-license-server.command checks and copies engine_lease.py",
      src.count("engine_lease.py") >= 2)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
