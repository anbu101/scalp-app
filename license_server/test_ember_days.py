# license_server/test_ember_days.py
# ── EMBER_F_20270101 ── (TD-438) TC-EMF-0350…0367
# Ember's option history as the second kind of the hand-out in sphinx_days.py: the same doors under /ember, its own days, its own
# rules numbers, its own count. Sphinx's days, limits, files and answers stay as they are.
# Hermetic: temp DB and data dir, a real uvicorn on 127.0.0.1, Telegram stubbed; the app's own code (ember_share.py, sphinx_share.py)
# is the client of the last five.
#   python3 license_server/test_ember_days.py      (from the repo root)
import base64, gzip, json, math, os, random, shutil, socket, sqlite3, struct, sys, tempfile, threading, time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="licsrv_emf_"))
os.environ.update(HOME=str(TMP), LICSRV_SECRETS_DIR=str(TMP / "secrets"), LICSRV_DB=str(TMP / "licenses.db"), LICSRV_DATA_DIR=str(TMP / "data"))
(TMP / "secrets").mkdir()
(TMP / "secrets" / "admin_secret.txt").write_text("test-admin-secret")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey   # noqa: E402
from cryptography.hazmat.primitives import serialization                          # noqa: E402
(TMP / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
sys.path[:0] = [str(HERE)]
sys.path.append(str(HERE.parent / "backend"))
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:500]}]")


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
PARTS = ("N1", "N2", "S1", "S2")       # 1 = the older 30 days of an index, 2 = the newest 30
DAY = 7 * 375 * 8                      # seven lines of 375 numbers
SNX_DAY = 4 * 375 * 8


def licence(machine, label, tier, strategies=None):
    k = db.create_license(label, tier, days=30, entitlements_override={"strategies": strategies} if strategies else None)["key"]
    with sqlite3.connect(TMP / "licenses.db") as c:
        c.execute("UPDATE licenses SET machine_id = ? WHERE key = ?", (machine, k))
    return {"X-Scalp-Key": k, "X-Scalp-Machine": machine}


def rows_of(n=3, size=DAY, first=1, src="history", exp=3, raw=None):
    """n days, the newest `first` days ago; the numbers of a day: a small one, or raw."""
    return [[(TODAY - timedelta(days=i)).isoformat(), (TODAY - timedelta(days=i - exp)).isoformat(), src,
             base64.b64encode(raw if raw is not None else struct.pack("<d", 0.01 * i) * (size // 8)).decode()] for i in range(first, first + n)]


def part(ix="N2", rules=1, **kw):
    return gzip.compress(json.dumps({"rules": rules, "ix": ix, "rows": rows_of(**kw)}).encode(), mtime=0)


def snx(ix="S", rules=2, **kw):
    return part(ix, rules, size=SNX_DAY, **kw)


ADMIN = licence("4" * 64, "Admin", "ADMIN")
USER = licence("5" * 64, "User", "STANDARD", ["EMC_V1", "TMA_V2"])
SNX = licence("6" * 64, "Sphinx only", "STANDARD", ["SNX_V1"])
BOTH = licence("7" * 64, "Both", "STANDARD", ["SNX_V1", "EMC_V1"])


def main():
    # ---- Sphinx's days are there first, as on the server of today
    r = web.post("/sphinx/days", content=snx(), headers=ADMIN)
    before = [web.get(u, headers=h) for h in (BOTH, USER) for u in ("/sphinx/days?rules=2", "/sphinx/lines?rules=2&ix=S", "/sphinx/lines?rules=2&ix=N")]
    before = [(x.status_code, x.content, x.headers.get("X-Sphinx-Sha256")) for x in before]

    # ---- the doors
    sent = {p: part(p, first=31 if p[1] == "1" else 1, n=30) for p in PARTS}
    r = [web.post("/ember/days", content=sent[p], headers=ADMIN) for p in PARTS]
    m = web.get("/ember/days?rules=1", headers=USER)
    got = m.json().get("parts") or {}
    check("TC-EMF-0350 the admin's machine brings the four parts (two an index), and the list names each with its 30 days", [x.status_code for x in r] == [200] * 4
          and m.status_code == 200 and sorted(got) == list(PARTS) and all(len(v["days"]) == 30 for v in got.values()) and got["N1"]["days"][-1] < got["N2"]["days"][0], (m.status_code, m.text[:200]))
    g = {p: web.get(f"/ember/lines?rules=1&ix={p}", headers=USER) for p in PARTS}
    star = web.get("/ember/lines?rules=1&ix=S1", headers=ADMIN)
    check("TC-EMF-0351 a licence with Ember reads the very same bytes, with their sum; so does a licence for every strategy",
          all(x.status_code == 200 and x.content == sent[p] and x.headers.get("X-Ember-Sha256") == (got.get(p) or {}).get("sha256") for p, x in g.items())
          and star.content == sent["S1"], [x.status_code for x in g.values()])
    urls = ("/ember/days?rules=1", "/ember/lines?rules=1&ix=N2")
    bad = [web.get(u, headers=h) for u in urls for h in (SNX, {**USER, "X-Scalp-Machine": "9" * 64}, {})]
    db.set_revoked(USER["X-Scalp-Key"], True)
    rev = [web.get(u, headers=USER).status_code for u in urls]
    db.set_revoked(USER["X-Scalp-Key"], False)
    put = [web.post("/ember/days", content=sent["N2"], headers=h).status_code for h in (USER, BOTH, {**ADMIN, "X-Scalp-Machine": "9" * 64}, {})]
    check("TC-EMF-0352 refused: a licence without Ember (Sphinx alone does not do), another machine, no key, a revoked one; and nobody but the admin brings days",
          [x.status_code for x in bad] == [403] * 6 and "with Ember" in bad[0].text and rev == [403] * 2 and put == [403] * 4, (bad[0].text, rev, put))
    none = [web.get(u, headers=USER).status_code for u in ("/ember/days?rules=2", "/ember/lines?rules=2&ix=N2", "/ember/lines?rules=1&ix=N", "/ember/lines?rules=1&ix=B2", "/ember/lines?rules=1&ix=../x")]
    check("TC-EMF-0353 another number of the reading rules, a part that does not exist, a made-up one: 'no days', never other numbers", none == [404] * 5, none)

    # ---- what is taken
    good = part()
    twice = rows_of(n=1) * 2
    junk = {"no gzip": b"x", "no part": gzip.compress(b"[]"), "too short": part(size=800), "Sphinx's size": part(size=SNX_DAY), "one line more": part(size=8 * 375 * 8), "rules in quotes": part(rules="1"),
            "no rules": part(rules=0), "index alone": part("N"), "BankNifty": part("B2"), "a third part": part("N3"), "tomorrow": part(first=-1), "too old": part(first=151), "made-up source": part(src="made"),
            "ended before the day": part(exp=-1), "ends in a year": part(exp=61), "101 days": part(n=101, size=8), "no day": gzip.compress(json.dumps({"rules": 1, "ix": "N2", "rows": []}).encode()),
            "a day twice": gzip.compress(json.dumps({"rules": 1, "ix": "N2", "rows": twice}).encode()), "cut off": good[:-30], "a byte turned": good[:200] + bytes([good[200] ^ 255]) + good[201:],
            "brackets in brackets": gzip.compress(b"[" * 200_000 + b"]" * 200_000),
            "unpacks too large": gzip.compress(b"0" * (SD.MAX_UNPACKED + 5)), "over 1 MB": b"1" * (SD.MAX_BYTES + 1)}
    codes = {k: web.post("/ember/days", content=x, headers=ADMIN).status_code for k, x in junk.items()}
    check("TC-EMF-0354 a damaged, too large or odd part is refused (size, name, rules, a day in the future, one long gone, twice the same, 200,000 brackets in each other) and the good one stays",
          codes == {k: 413 if k in ("unpacks too large", "over 1 MB") else 400 for k in junk} and web.get("/ember/lines?rules=1&ix=N2", headers=USER).content == sent["N2"], {k: v for k, v in codes.items() if v not in (400, 413)})
    one = lambda x: struct.pack(f"<{DAY // 8}d", *([0.5] * (DAY // 8 - 1) + [x]))
    codes = [web.post("/ember/days", content=part(raw=one(x)), headers=ADMIN).status_code for x in (math.inf, -math.inf, math.nan)]
    check("TC-EMF-0355 the numbers themselves are looked at: one infinite number and the part is refused; an unknown one (NaN) is a reading like any other", codes == [400, 400, 200], codes)
    web.post("/ember/days", content=sent["N2"], headers=ADMIN)

    # ---- side by side with Sphinx's
    cross = [web.post("/sphinx/days", content=x, headers=ADMIN).status_code for x in (sent["N2"], part("S", 2), part("S1", 2, size=SNX_DAY))]
    cross += [web.post("/ember/days", content=x, headers=ADMIN).status_code for x in (snx(), snx("N2", 1))]
    cross += [web.get("/sphinx/lines?rules=1&ix=N2", headers=BOTH).status_code, web.get("/sphinx/days?rules=1", headers=BOTH).status_code, web.get("/ember/lines?rules=2&ix=S", headers=BOTH).status_code]
    check("TC-EMF-0356 neither door takes or gives the other's days", cross == [400] * 5 + [404] * 3, cross)
    after = [web.get(u, headers=h) for h in (BOTH, USER) for u in ("/sphinx/days?rules=2", "/sphinx/lines?rules=2&ix=S", "/sphinx/lines?rules=2&ix=N")]
    after = [(x.status_code, x.content, x.headers.get("X-Sphinx-Sha256")) for x in after]
    check("TC-EMF-0357 with Ember's days there, every answer about Sphinx's is byte for byte the one of before", after == before and [x[0] for x in after] == [200, 200, 404, 403, 403, 403], [x[0] for x in after])
    for n in (2, 3, 4):
        web.post("/ember/days", content=part("N2", n), headers=ADMIN)
    e = [web.get(f"/ember/days?rules={n}", headers=USER).status_code for n in (1, 2, 3, 4)]
    s = web.get("/sphinx/days?rules=2", headers=BOTH).status_code
    left = sorted(p.name for p in (TMP / "data" / "ember_days").iterdir())
    for n in (3, 4, 5):
        web.post("/sphinx/days", content=snx(rules=n), headers=ADMIN)
    s2 = [web.get(f"/sphinx/days?rules={n}", headers=BOTH).status_code for n in (2, 3, 4, 5)]
    e2 = [web.get(f"/ember/days?rules={n}", headers=USER).status_code for n in (1, 2, 3, 4)]
    check("TC-EMF-0358 each keeps its own newest three rules numbers: a fourth of Ember pushes out Ember's oldest (all its parts) and nothing of Sphinx's, and the other way round",
          e == e2 == [404, 200, 200, 200] and s == 200 and s2 == [404, 200, 200, 200] and not [x for x in left if x.startswith("rules_1")] and len(left) == 6, (e, e2, s, s2, left))
    SD._used.clear()
    get = lambda door, h, n: [web.get(f"/{door}/lines?rules=4&ix={'N2' if door == 'ember' else 'S'}", headers=h).status_code for _ in range(n)]
    a, b = get("ember", BOTH, SD.PER_DAY + 1), get("sphinx", BOTH, SD.PER_DAY + 1)
    c, d = get("ember", USER, 1), web.get("/ember/days?rules=4", headers=BOTH).status_code
    up = [web.post("/ember/days", content=part("N2", 4, n=1), headers=ADMIN).status_code for _ in range(SD.PER_DAY + 1)]
    up2 = web.post("/sphinx/days", content=snx(rules=5), headers=ADMIN).status_code
    room = SD.PER_DAY >= 4 * 5                               # four parts, and five times over
    check("TC-EMF-0359 40 parts a day down and 40 up for each licence, Ember's counted apart from Sphinx's: one used up leaves the other, and the list, open",
          a == [200] * SD.PER_DAY + [429] and b == [200] * SD.PER_DAY + [429] and c == [200] and d == 200 and up == [200] * SD.PER_DAY + [429] and up2 == 200 and room, (a[-2:], b[-2:], c, d, up[-2:], up2))
    SD._used.clear()
    noise = lambda n: len(gzip.compress(json.dumps({"rules": 1, "ix": "N2", "rows": [["2026-01-01", "2026-01-01", "live", base64.b64encode(random.randbytes(DAY)).decode()]] * 1
                                                    + [["2026-01-01", "2026-01-01", "live", base64.b64encode(random.randbytes(DAY)).decode()] for _ in range(n - 1)]}).encode()))
    check("TC-EMF-0360 why two parts an index: 30 days of pure noise stay far under the 1 MB a request may have, 60 do not", noise(30) < 700_000 and noise(60) > SD.MAX_BYTES, (noise(30), noise(60)))
    f = TMP / "data" / "ember_days" / "rules_4_N2.json.gz"
    whole = f.read_bytes() if f.exists() else b""
    f.write_bytes(whole[:-1] + b"?") if whole else None
    hurt = web.get("/ember/lines?rules=4&ix=N2", headers=USER).status_code
    f.write_bytes(whole) if whole else None
    check("TC-EMF-0361 a part that was damaged on the server's disk is not handed out", hurt == 404 and web.get("/ember/lines?rules=4&ix=N2", headers=USER).status_code == 200, hurt)
    p = [plain.get("/ember/days?rules=4", headers=USER).status_code, plain.get("/ember/lines?rules=4&ix=N2", headers=USER).status_code, plain.post("/ember/days", content=good, headers=ADMIN).status_code]
    check("TC-EMF-0362 nothing of it goes over the plain address", p == [404] * 3 and not server._admin_allowed("/ember/days", "http") and server._admin_allowed("/ember/days", "https"), p)
    sh = (HERE / "deploy-license-server.command").read_text()
    lists = [x for x in sh.splitlines() if x.startswith(("for f in server.py", "scp $SSH_OPTS -q server.py"))]
    check("TC-EMF-0363 the deploy takes the file along that holds both", len(lists) == 2 and all(" sphinx_days.py " in x for x in lists), len(lists))
    both_ends()


def both_ends():
    """The app's own code against this server, over HTTP."""
    import numpy as np
    from app.engine.emc import ember_lines as EL
    from app.engine.emc import ember_share as ES
    from app.engine.snx_v1 import sphinx_core as score
    from app.engine.snx_v1 import sphinx_lines as SL
    from app.engine.snx_v1 import sphinx_share as SS
    from app.trust import trust_mirror as TM
    who = {}
    TM._base, TM._creds = lambda: f"http://127.0.0.1:{PORT}", lambda: {**who, "X-Forwarded-Proto": "https"}
    for x in ("sphinx_days", "ember_days"):
        shutil.rmtree(TMP / "data" / x, ignore_errors=True)
    SD._used.clear()
    r = np.random.default_rng(1)
    days = [d for d in (TODAY - timedelta(days=i) for i in range(100, 0, -1)) if d.weekday() < 5][-62:]
    mac, new = EL.LinesStore(TMP / "mac.db"), EL.LinesStore(TMP / "new.db")
    smac, snew = SL.LinesStore(TMP / "smac.db"), SL.LinesStore(TMP / "snew.db")
    for d in days:
        for ix in "NS":
            a = r.normal(0, 0.2, (7, 375)); a[4:6] = np.round(1e7 * np.abs(a[4:6])); a[6] /= 100; a[0:4, :3] = np.nan
            mac.put(ix, d, a, expiry=(d + timedelta(days=4)).isoformat(), src=EL.HISTORY)
        for ix in score.INDEXES:
            smac.put(ix, d, {k: r.normal(0, 0.1, 375) for k in SL.KEEP}, expiry=(d + timedelta(days=4)).isoformat(), src=SL.HISTORY)
    who.update(ADMIN)
    up = [ES.share(mac, days[-1]), ES.share(mac, days[-1])]
    who.clear(); who.update(USER)
    down = [ES.fetch(new, days[-1]), ES.fetch(new, days[-1])]
    same = all(np.array_equal(new.get(ix, d)["lines"], mac.get(ix, d)["lines"], equal_nan=True) and new.get(ix, d)["expiry"] == mac.get(ix, d)["expiry"] for ix in "NS" for d in days[-60:]) if new.days("N") else False
    n = {k[1]: v for k, v in SD._used.items()}
    check("TC-EMF-0364 both ends over HTTP: the Mac hands out 60 days of each index, a new machine has them all, number for number, after one call of four parts; asked again, nothing travels",
          up == [{"sent": {"N": 60, "S": 60}, "why": None}, {"sent": {}, "why": None}] and down == [{"got": {"N": 60, "S": 60}, "why": None}, {"got": {}, "why": None}] and same and sorted(n.values()) == [4, 4], (up, down, same, n))
    who.clear(); who.update(ADMIN)
    up = SS.share(smac, days[-1])
    who.clear(); who.update(SNX)
    down, no = SS.fetch(snew, days[-1]), ES.fetch(EL.LinesStore(TMP / "no.db"), days[-1])
    check("TC-EMF-0365 today's app, which knows Sphinx's days only, goes on with this server as before; its licence without Ember gets none of Ember's",
          up == {"sent": {"S": 60, "N": 60, "B": 60}, "why": None} and down == {"got": {"S": 60, "N": 60, "B": 60}, "why": None} and no == {"got": {}, "why": "the licence server answered 403"}, (up, down, no))
    routes = list(server.app.router.routes)
    server.app.router.routes[:] = [x for x in routes if not getattr(x, "path", "").startswith("/ember")]        # the server as it is deployed today
    who.clear(); who.update(ADMIN)
    old = ES.share(mac, days[-1]), ES.fetch(EL.LinesStore(TMP / "old.db"), days[-1]), SS.fetch(SL.LinesStore(TMP / "sold.db"), days[-1])
    server.app.router.routes[:] = routes
    check("TC-EMF-0366 the new app against the server of before: a machine gets nothing and no fault, the Mac's log says that the server does not know Ember's days yet; Sphinx's days go on",
          len(routes) > len([x for x in routes if not getattr(x, "path", "").startswith("/ember")]) and old[0]["sent"] == {} and "does not know Ember's days yet" in old[0]["why"]
          and old[1] == {"got": {}, "why": None} and old[2]["got"] == {"S": 60, "N": 60, "B": 60}, old)
    EL.RULES += 1
    who.clear(); who.update(USER)
    r1 = ES.fetch(EL.LinesStore(TMP / "r.db"), days[-1])
    who.clear(); who.update(ADMIN)
    r2 = ES.share(mac, days[-1])
    EL.RULES -= 1
    who.clear(); who.update(USER)
    r3 = ES.fetch(EL.LinesStore(TMP / "r3.db"), days[-1])
    check("TC-EMF-0367 an app with other reading rules gets nothing until a Mac with the same rules hands out; the days of the rules before stay beside them",
          r1 == {"got": {}, "why": None} and r2["sent"] == {"N": 60, "S": 60} and r3["got"] == {"N": 60, "S": 60}, (r1, r2, r3))


try:
    main()
except Exception as e:
    check("the suite came to its end", False, repr(e))
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed"); sys.exit(1 if FAILS else 0)
