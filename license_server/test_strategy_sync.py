# license_server/test_strategy_sync.py
# ── LICENSE_STRATEGY_LIST_20261228 ── (TD-391, DEF-351) TC-LICSYNC-0001…0013 (0004 retired: "admins only" no longer hides)
# License Admin knows every strategy of the app, without anybody typing it in or deploying the licence server:
# the list is made from the app, the commit hook keeps it current, a release publishes it, the server reads it there.
#   python3 license_server/test_strategy_sync.py      (from the repo root)
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
tmp = Path(tempfile.mkdtemp(prefix="licsync_"))
os.environ["LICSRV_DB"] = str(tmp / "licenses.db")
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "backend"))
import check_strategy_sync as C       # noqa: E402
import gen_strategy_defaults as G     # noqa: E402
import strategy_catalog as S          # noqa: E402
from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS   # noqa: E402

FAILS, OK = [], [0]


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:500]}]")


def run(**kw):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = C.main(**kw)
    return rc, buf.getvalue()


def no_net(url):
    raise OSError("no network in tests")


S.fetch = no_net
APP = set(DEFAULT_STRATEGY_CONFIGS)

rc, out = run()
check("TC-LICSYNC-0001 the deploy gate passes on this tree (no SKIP_STRATEGY_SYNC needed)",
      rc == 0 and "in sync" in out and "templates current" in out, out)

tmpl = json.loads((HERE / "strategy_defaults.json").read_text())
fresh = json.loads(json.dumps(G.build()[1]))
check("TC-LICSYNC-0002 the template equals the app's defaults = what Anbu runs: IC_V2 hedge_close_when_flat true, "
      "VET_V1 hedge_max_premium 4",
      tmpl == fresh and tmpl["IC_V2"].get("hedge_close_when_flat") is True and float(tmpl["VET_V1"]["hedge_max_premium"]) == 4.0,
      set(tmpl) ^ set(fresh))
check("TC-LICSYNC-0003 Tripwire (LVB_V1) is gone: not an app strategy, not admin-only, no template, not on the list",
      "LVB_V1" not in APP and "LVB_V1" not in G.ADMIN_ONLY and "LVB_V1" not in tmpl and "LVB_V1" not in S.strategies())

for p, text in G.render().items():
    (tmp / p.name).write_text(text)
lp, dp = tmp / "strategy_list.json", tmp / "strategy_defaults.json"
want = [(lp, G.render()[G.LIST_OUT]), (dp, G.render()[G.OUT])]
rc_ok, _ = run(files=want)
lp.write_text("\n".join(x for x in lp.read_text().splitlines() if '"VET_V1"' not in x))
rc3, out3 = run(files=want)
dp.write_text(dp.read_text().replace('"hedge_max_premium": 4', '"hedge_max_premium": 3', 1))
rc4, out4 = run(files=want)
caught = [bool(C.TYPED.search(x)) for x in ('const ALL_STRATEGIES = ["SCALP_V1"]', "KNOWN_STRATEGY_IDS = {", "LOTS_PATHS: Dict[str, List[str]] = {")]
check("TC-LICSYNC-0005 real drift is still caught: a strategy missing from the list, a stale template value, a list typed into "
      "the server or the page again",
      rc_ok == 0 and rc3 == 1 and "strategy_list.json" in out3 and rc4 == 1 and "strategy_defaults.json" in out4 and all(caught),
      (rc_ok, out3, out4, caught))

cat = S.strategies()
check("TC-LICSYNC-0006 the server's list is every strategy of the app, each with its codename; Beacon (BB_V3) and Sphinx (SNX_V1) "
      "are on it, marked for admins only",
      set(cat) == APP and all(r["code"] for r in cat.values()) and {s for s in cat if cat[s]["admin_only"]} == G.ADMIN_ONLY
      and {"BB_V3", "SNX_V1"} <= set(cat) and cat["BB_V3"]["code"] == "Beacon", APP ^ set(cat))

# ── the commit hook, on a small copy of the repo: a strategy is added to the app and nothing else is touched ──
r2 = tmp / "repo"
for rel in ("backend/app/__init__.py", "backend/app/config/strategy_loader.py", "backend/app/config/lots_whitelist.py", "backend/app/config/strategy_display.py",
            "license_server/gen_strategy_defaults.py", "license_server/strategy_list.json", "license_server/strategy_defaults.json",
            "scripts/hooks/strategy_list_refresh.py"):
    (r2 / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / rel, r2 / rel)
subprocess.run(["git", "init", "-q", str(r2)], check=True)


def hook():
    r = subprocess.run([sys.executable, "-S", "scripts/hooks/strategy_list_refresh.py"], cwd=r2, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


h0 = hook()
ld = r2 / "backend/app/config/strategy_loader.py"
src = ld.read_text()
ld.write_text(src.replace('    "BB_V3": {', '    "NEW_V1": {"trade_execution_mode": "PAPER", "lots": 1, "x": 5},\n    "BB_V3": {', 1))
h1 = hook()
ids = [r["id"] for r in json.loads((r2 / "license_server/strategy_list.json").read_text())["strategies"]]
h2 = hook()
check("TC-LICSYNC-0007 a new strategy in the app stops the commit once, and the hook has written it to License Admin's list and "
      "templates by itself, with no package installed; staged, the commit goes through",
      h0[0] == 0 and h1[0] == 1 and "git add license_server/strategy_list.json" in h1[1] and "NEW_V1" in ids
      and json.loads((r2 / "license_server/strategy_defaults.json").read_text())["NEW_V1"]["x"] == 5 and h2[0] == 0, (h0, h1, ids, h2))
ld.write_text("raise RuntimeError('broken')\n")
h3 = hook()
check("TC-LICSYNC-0008 when the list cannot be made from the app the commit stops and says why",
      h3[0] == 1 and "could not be made" in h3[1] and "broken" in h3[1], h3)

# ── the server reads the newest release's list ────────────────────────
rel_list = G.build(configs={**{k: {} for k in ("VET_V1", "TMA_V2")}, "NEW_V1": {}})[0]
rel_list["strategies"][-1].update(code="Newton", lots=["lots"])
raw, asked = json.dumps(rel_list).encode(), []


def fake(url):
    asked.append(url)
    return raw


S.fetch = fake
S.refresh(now=1000.0)
got = S.strategies()
S.refresh(now=1500.0)
n_before = len(asked)
S.refresh(now=1601.0)
check("TC-LICSYNC-0009 a strategy that is only in the newest app release is on the server's list without a licence deploy, the "
      "deployed ones stay, and GitHub is asked once in 10 minutes",
      set(got) == APP | {"NEW_V1"} and got["NEW_V1"]["code"] == "Newton" and S.lots_paths()["NEW_V1"] == ["lots"]
      and n_before == 1 and len(asked) == 2 and asked[0].endswith("/releases/latest/download/strategy_list.json"), (sorted(got), asked))

S.fetch = no_net
S.refresh(now=2300.0)
e1, kept = S.error(), "NEW_V1" in S.strategies()
S.refresh(now=2330.0)
S.fetch = fake
S.refresh(now=2350.0)
e2 = S.error()
S.refresh(now=2361.0)
check("TC-LICSYNC-0010 GitHub out of reach: the last list stays (it is on disk), the reason is reported, and it is tried again "
      "after a minute",
      kept and "no network" in e1 and e2 and S.error() == "" and S.release_copy().exists(), (e1, kept, e2, S.error()))

bad, n = {}, 3000.0
for name, b in {"empty": b'{"strategies": []}', "html": b"<html>", "id": b'{"strategies": [{"id": "<b>"}]}',
                "lots": b'{"strategies": [{"id": "A_V1", "lots": ["../x"]}]}', "big": b" " * (S.MAX_BYTES + 1)}.items():
    S.fetch = lambda url, b=b: b
    n += 700
    S.refresh(now=n)
    bad[name] = bool(S.error()) and "NEW_V1" in S.strategies() and set(S.strategies()) == APP | {"NEW_V1"}
check("TC-LICSYNC-0011 a list that is empty, damaged, too large, or with a bad id or lots field is not used; the last good one stays",
      all(bad.values()), bad)

# ── the server itself ─────────────────────────────────────────────────
try:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    (tmp / "secrets").mkdir()
    (tmp / "secrets" / "private_key.pem").write_bytes(Ed25519PrivateKey.generate().private_bytes(
        ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    (tmp / "secrets" / "admin_secret.txt").write_text("test-secret")
    os.environ["LICSRV_SECRETS_DIR"] = str(tmp / "secrets")
    import server
    have = True
except Exception as e:
    have = False
    print(f"  SKIP  TC-LICSYNC-0012 (server.py not importable here: {type(e).__name__}: {e})")
if have:
    S.fetch = no_net
    S._state["next"] = 0.0
    try:
        server.admin_strategies("wrong")
        refused = False
    except server.HTTPException as e:
        refused = e.status_code == 401
    d = server.admin_strategies(server.ADMIN_SECRET)
    try:
        server._validate_config_overrides({"BB_V3": {"x": 1}, "NEW_V1": {}})
        saved = True
    except server.HTTPException as e:
        saved = e.detail
    try:
        server._validate_config_overrides({"NOPE_V1": {}})
        unknown = False
    except server.HTTPException as e:
        unknown = e.status_code == 400 and "NOPE_V1" in e.detail
    check("TC-LICSYNC-0012 License Admin's list needs the admin secret, has every strategy and says when the release could not be "
          "read; an override for Beacon or a release's new strategy saves, one for an unknown id is refused",
          refused and {"BB_V3", "SNX_V1", "NEW_V1"} <= {r["id"] for r in d["strategies"]} and "no network" in d["release_error"]
          and saved is True and unknown, (refused, d["release_error"], saved, unknown))

dep = (HERE / "deploy-license-server.command").read_text()
wf = (REPO / ".github/workflows/build-release.yml").read_text()
job = wf[wf.index("  publish-manifests-copyforward:"):]
pc = (REPO / ".pre-commit-config.yaml").read_text()
check("TC-LICSYNC-0013 the ways to the server are in place: the deploy checks for and copies strategy_catalog.py and "
      "strategy_list.json; a release makes and uploads the list before it goes live, never fails on it, and carries the last one "
      "forward; the commit hook is on",
      dep.count("strategy_catalog.py strategy_list.json") == 2
      and 0 < job.index("gen_strategy_defaults.py") < job.index("license_server/strategy_list.json -R") < job.index("Copy forward missing") < job.index("--draft=false")
      and job.count("continue-on-error: true") == 2 and re.search(r'MANIFESTS="[^"]*strategy_list\.json"', job) is not None
      and "scripts/hooks/strategy_list_refresh.py" in pc)

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED'}  ({OK[0]}/{OK[0] + len(FAILS)})")
sys.exit(1 if FAILS else 0)
