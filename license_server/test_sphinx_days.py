# license_server/test_sphinx_days.py
# ── SNX_HANDOUT_20261230 ── (TD-427) TC-SPHH-0001…0008
# The admin's Mac brings Sphinx's option history, a machine whose licence may run Sphinx fetches it.
# Hermetic: temp DB and data dir, a real uvicorn on 127.0.0.1, Telegram stubbed.
#   python3 license_server/test_sphinx_days.py      (from the repo root)
import base64, gzip, json, os, random, socket, sqlite3, sys, tempfile, threading, time
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_snx_"))
os.environ.update(LICSRV_SECRETS_DIR=str(TMP / "secrets"), LICSRV_DB=str(TMP / "licenses.db"), LICSRV_DATA_DIR=str(TMP / "data"))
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
import db                        # noqa: E402
import server                    # noqa: E402
import sphinx_days as SD         # noqa: E402
import httpx                     # noqa: E402
import uvicorn                   # noqa: E402

with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0)); PORT = _s.getsockname()[1]
_srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="error"))
threading.Thread(target=_srv.run, daemon=True).start()
for _ in range(100):
    if _srv.started: break
    time.sleep(0.05)
plain = httpx.Client(base_url=f"http://127.0.0.1:{PORT}")
web = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", headers={"X-Forwarded-Proto": "https"})   # as Caddy passes it on
TODAY = datetime.now(SD.IST).date()


def licence(machine, label, tier, strategies=None):
    k = db.create_license(label, tier, days=30, entitlements_override={"strategies": strategies} if strategies else None)["key"]
    with sqlite3.connect(TMP / "licenses.db") as c:
        c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (machine, k))
    return {"X-Scalp-Key": k, "X-Scalp-Machine": machine}


def part(ix="S", rules=2, n=3, size=SD.LINE_BYTES, first=1, src="history", exp=3):
    rows = [[(TODAY - timedelta(days=i)).isoformat(), (TODAY - timedelta(days=i - exp)).isoformat(), src, base64.b64encode(bytes([i % 200]) * size).decode()] for i in range(first, first + n)]
    return gzip.compress(json.dumps({"rules": rules, "ix": ix, "rows": rows}).encode())


ADMIN = licence("4" * 64, "Admin", "ADMIN")
USER = licence("5" * 64, "User", "STANDARD", ["SNX_V1", "TMA_V2"])
NOSNX = licence("6" * 64, "Other", "STANDARD", ["TMA_V2"])

b = part()
r = web.post("/sphinx/days", content=b, headers=ADMIN)
check("TC-SPHH-0001 the admin's machine brings one index, and the list names its days", r.status_code == 200 and r.json()["ix"] == "S" and len(r.json()["days"]) == 3, r.text)
got = [web.post("/sphinx/days", content=b, headers=h).status_code for h in (USER, NOSNX, {**ADMIN, "X-Scalp-Machine": "9" * 64}, {})]
check("TC-SPHH-0002 nobody else can: a user, an admin key on another machine, no key", got == [403] * 4, got)
m = web.get("/sphinx/days?rules=2", headers=USER)
g = web.get("/sphinx/lines?rules=2&ix=S", headers=USER)
check("TC-SPHH-0003 a user with Sphinx reads the list and the very same bytes", m.status_code == 200 and list(m.json()["parts"]) == ["S"] and g.status_code == 200
      and g.content == b and m.json()["parts"]["S"]["sha256"] == g.headers["X-Sphinx-Sha256"], (m.text[:200], g.status_code))
bad = [web.get(u, headers=h).status_code for u in ("/sphinx/days?rules=2", "/sphinx/lines?rules=2&ix=S") for h in (NOSNX, {**USER, "X-Scalp-Machine": "9" * 64}, {})]
db.set_revoked(USER["X-Scalp-Key"], True)
rev = web.get("/sphinx/lines?rules=2&ix=S", headers=USER).status_code
db.set_revoked(USER["X-Scalp-Key"], False)
check("TC-SPHH-0004 without Sphinx in the licence, on another machine, without a key or with a revoked one: refused", bad == [403] * 6 and rev == 403, (bad, rev))
none = [web.get(u, headers=USER).status_code for u in ("/sphinx/days?rules=3", "/sphinx/lines?rules=3&ix=S", "/sphinx/lines?rules=2&ix=N", "/sphinx/lines?rules=2&ix=../x")]
check("TC-SPHH-0005 another version of the rules, an index that is not there, a made-up one: 'no days', never other numbers", none == [404] * 4, none)
before = SD.part(2, "S")[0]
junk = [b"x", gzip.compress(b"[]"), part(size=100), part(rules="2"), part(ix="X"), part(first=-3), part(first=200), part(src="made"), part(exp=-1), part(n=101), b[:-30],
        gzip.compress(b"0" * (SD.MAX_UNPACKED + 5)), b"1" * (SD.MAX_BYTES + 1)]
codes = [web.post("/sphinx/days", content=x, headers=ADMIN).status_code for x in junk]
check("TC-SPHH-0006 a damaged, too large or odd part is refused and the good one stays", set(codes) == {400, 413} and SD.part(2, "S")[0] == before, codes)
check("TC-SPHH-0007 nothing of it goes over the plain address", [plain.get("/sphinx/days?rules=2", headers=USER).status_code, plain.post("/sphinx/days", content=b, headers=ADMIN).status_code] == [404, 404])
for n in (3, 4, 5):
    for ix in SD.INDEXES:
        SD.store(part(ix=ix, rules=n))
worst = gzip.compress(json.dumps({"rules": 2, "ix": "S", "rows": [["2026-01-01", "2026-01-01", "live", base64.b64encode(random.randbytes(SD.LINE_BYTES)).decode()]] * 60}).encode())
SD._used.clear()
lim = [web.get("/sphinx/lines?rules=5&ix=S", headers=USER).status_code for _ in range(SD.PER_DAY + 1)]
check("TC-SPHH-0008 the newest three rules are kept; 60 days of noise still fit in 1 MB; the count per day has an end", SD.meta_of(2) is None and SD.meta_of(3) is not None
      and not (SD.STORE / "rules_2_S.json.gz").exists() and len(worst) < SD.MAX_BYTES and lim[-2:] == [200, 429], (len(worst), lim[-3:]))
print(f"\n{OK[0]} passed, {len(FAILS)} failed"); sys.exit(1 if FAILS else 0)
