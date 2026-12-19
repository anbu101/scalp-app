# license_server/test_update_pin.py
# ── UPDATE_PIN_20261208 ── (TD-173) GET /update/<target>/<arch>/<current>:
# an app below Min App Ver gets the Min App Ver release's update, anything
# else 204; publishing a newer release changes nothing. Hermetic: temp DB,
# the GitHub manifest fetch is a stub.
#   cd license_server && python3 test_update_pin.py
import json, os, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_pin_"))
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
import server                    # noqa: E402
import server_meta               # noqa: E402
import update_pin as P           # noqa: E402

FETCHED = []
RELEASES = {}                    # url -> manifest; anything else raises


def manifest(version, plat, built=None):
    b = built or version
    return {"version": b, "notes": f"notes {b}", "pub_date": "2026-12-08T10:00:00Z",
            "platforms": {plat: {"url": f"https://example.test/v{b}/{plat}.tar.gz", "signature": f"SIG-{b}-{plat}"}}}


def url(v, t, a):
    return P.MANIFEST_URL.format(version=v, target=t, arch=a)


def fake_fetch(u):
    FETCHED.append(u)
    if u in RELEASES:
        return RELEASES[u]
    raise OSError("404 Not Found")


P.fetch = fake_fetch
for v in ("12.0.53", "12.0.54"):
    for t, a in (("darwin", "aarch64"), ("darwin", "x86_64"), ("windows", "x86_64"), ("linux", "x86_64")):
        RELEASES[url(v, t, a)] = manifest(v, f"{t}-{a}")
LATEST = "https://github.com/anbu101/scalp-releases/releases/latest/download/"


def fresh():
    P._cache.clear(); FETCHED.clear()


fresh()
code, body = P.answer("darwin", "aarch64", "12.0.52", "12.0.53", now=1000)
check("TC-PIN-0001 an app below Min App Ver (12.0.52 < 12.0.53) gets the Min App Ver release's update in "
      "Tauri's flat format (version, url, signature, notes, pub_date), read from that release's own manifest",
      code == 200 and body["version"] == "12.0.53" and body["signature"] == "SIG-12.0.53-darwin-aarch64"
      and body["url"].endswith("/v12.0.53/darwin-aarch64.tar.gz")
      and FETCHED == [url("12.0.53", "darwin", "aarch64")], (code, body, FETCHED))

fresh()
res = [P.answer("windows", "x86_64", "12.0.52", "12.0.53", now=1000)[1]["version"]]
check("TC-PIN-0002 a newer release being published (12.0.54) changes nothing: the answer stays 12.0.53 and "
      "GitHub's 'latest' is never asked",
      res == ["12.0.53"] and not any(LATEST in u or "/latest/" in u for u in FETCHED), (res, FETCHED))

fresh()
same = P.answer("linux", "x86_64", "12.0.53", "12.0.53", now=1000)
above = P.answer("linux", "x86_64", "12.0.54", "12.0.53", now=1000)
unset = P.answer("linux", "x86_64", "12.0.40", None, now=1000)
check("TC-PIN-0003 at or above Min App Ver, or with no Min App Ver set: 204 (no update), and nothing is fetched",
      same == (204, None) and above == (204, None) and unset == (204, None) and not FETCHED,
      (same, above, unset, FETCHED))

fresh()
RELEASES[url("12.0.55", "darwin", "x86_64")] = manifest("12.0.55", "darwin-x86_64", built="12.0.54")
older_ok = P.answer("darwin", "x86_64", "12.0.53", "12.0.55", now=1000)
older_no = P.answer("darwin", "x86_64", "12.0.54", "12.0.55", now=1000)
check("TC-PIN-0004 a platform the Min App Ver release did not build (manifest copied forward, 12.0.54): "
      "offered to an app older than that, 204 to an app already on it",
      older_ok[0] == 200 and older_ok[1]["version"] == "12.0.54" and older_no == (204, None), (older_ok, older_no))

bad = [P.answer(t, a, c, "12.0.53", now=1000)[0] for t, a, c in
       (("android", "x86_64", "12.0.1"), ("darwin", "armv7", "12.0.1"), ("darwin", "aarch64", "abc"),
        ("darwin", "aarch64", "12.0.1;rm"))]
check("TC-PIN-0005 an unknown target or arch, or a current version that is not a version: 400", bad == [400] * 4, bad)

fresh()
e1 = P.answer("darwin", "aarch64", "12.0.52", "12.0.60", now=1000)
n1 = len(FETCHED)
e2 = P.answer("darwin", "aarch64", "12.0.52", "12.0.60", now=1030)
n2 = len(FETCHED)
P.answer("darwin", "aarch64", "12.0.52", "12.0.60", now=1000 + P.CACHE_ERR_S + 1)
n3 = len(FETCHED)
P.answer("darwin", "aarch64", "12.0.52", "12.0.53", now=2000)
P.answer("darwin", "aarch64", "12.0.52", "12.0.53", now=2000 + P.CACHE_OK_S - 1)
n4 = len(FETCHED)
check("TC-PIN-0006 Min App Ver naming a release that does not exist: 503 (the app retries); a failure is cached "
      "60 s, a good manifest 10 minutes",
      e1[0] == 503 and e2[0] == 503 and n1 == 1 and n2 == 1 and n3 == 2 and n4 == 3, (e1, n1, n2, n3, n4))

fresh()
RELEASES[url("12.0.56", "linux", "x86_64")] = {"version": "12.0.56", "platforms": {"darwin-aarch64": {"url": "u", "signature": "s"}}}
miss = P.answer("linux", "x86_64", "12.0.52", "12.0.56", now=1000)
check("TC-PIN-0007 a release manifest without this platform's entry (url + signature): 503, never a half answer",
      miss[0] == 503, miss)

# the route, with the real Min App Ver store
fresh()
server_meta.set_min_version("12.0.53")
r200 = server.update_pin_route("darwin", "aarch64", "12.0.52")
r204 = server.update_pin_route("darwin", "aarch64", "12.0.53")
r400 = server.update_pin_route("plan9", "aarch64", "12.0.52")
server_meta.set_min_version("12.0.54")
r200b = server.update_pin_route("darwin", "aarch64", "12.0.53")
check("TC-PIN-0008 GET /update/... reads Min App Ver from the admin setting: 200 with JSON below it, an empty 204 "
      "at it, 400 for a bad target; raising Min App Ver to 12.0.54 moves the answer to 12.0.54",
      r200.status_code == 200 and json.loads(r200.body)["version"] == "12.0.53"
      and r204.status_code == 204 and not r204.body and r400.status_code == 400
      and json.loads(r200b.body)["version"] == "12.0.54",
      (r200.status_code, r204.status_code, r400.status_code))

# ── MIN_VER_GUARD_20261219 ── (DEF-224) Min App Ver is X.Y.Z and names a published release, or it is not saved
from fastapi import HTTPException   # noqa: E402


def set_mv(v):
    try:
        return server.admin_set_min_version(server.SetMinVersionRequest(min_version=v),
                                            x_admin_secret="test-admin-secret")["min_version"]
    except HTTPException as e:
        return (e.status_code, str(e.detail))


fresh()
server_meta.set_min_version("12.0.53")
bad = [set_mv(v) for v in ("12.100", "12.0", "12.0.x", "12.0.53.1", "12.0.60")]
kept = server_meta.get_min_version()
ok54, off = set_mv("v12.0.54"), set_mv("0.0.0")
check("TC-PIN-0010 License Admin's Min App Ver takes only three numbers (12.100, 12.0, 12.0.x, 12.0.53.1 refused) "
      "naming a published release (12.0.60, not on GitHub, refused) and changes nothing when it refuses; a published "
      "one (v12.0.54, the v dropped) is saved, and 0.0.0 (nudge off) needs no release",
      [b[0] if isinstance(b, tuple) else b for b in bad] == [400] * 5 and "not a version" in bad[0][1]
      and "not published" in bad[4][1] and kept == "12.0.53" and ok54 == "12.0.54" and off == "0.0.0",
      (bad, kept, ok54, off))

src = (HERE / "deploy-license-server.command").read_text()
check("TC-PIN-0009 deploy-license-server.command checks and copies update_pin.py", src.count("update_pin.py") >= 2)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
