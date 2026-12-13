#!/usr/bin/env python3
# =====================================================================
#  apply_mut_exec_gaps.py  —  fence MUT_EXEC_GAPS_20261212
#  (on top of ZERODHA_RELAY_CONTRACT_20261126; main c268e5b0 / v12.0.64)
#
#  TD-199 / DEF-158: the weekly mutation run of Sat 12 Dec found lines of
#  zerodha_executor.py that no test checks. 14 new tests in the executor's
#  relay contract suite (TC-EXEC-0304…0309) now catch all 19 of them:
#     - modify_order with no relay re-pegs through Kite with the same params
#     - a GTT goes out on a live price under Rs 1; Kite is asked twice, not more
#     - a relay GTT cancel never waits past the relay timeout
#     - the relay's modify answer, a relays list beating an old single url,
#       a missing fill price is 0, a 1-unit TP GTT is a lot error, the direct
#       TP GTT id, and the LTP retry / store-fallback rules
#  Test-only: no app code changes, no trading effect.
#
#   backend/app/execution/test_zerodha_relay_contract.py   (+ the build copy)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_mut_exec_gaps.py
#  Undo:                  python3 apply_mut_exec_gaps.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "MUT_EXEC_GAPS_20261212"
ITEMS = json.loads(r'''[{"path": "backend/app/execution/test_zerodha_relay_contract.py", "orig": "2b18cbb1faea27e0ab4d73bfb7274958cd1d616b7ebf4cd37b159f756813c149", "new": "76715776bb8ec91ca7b8d8b3c5476378f04a05b1e88b15e37549d5bf2b524c56", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/execution/test_zerodha_relay_contract.py"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isdir(os.path.join(alt, "backend", "app")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ── parent fence: the executor relay contract suite (ZERODHA_RELAY_CONTRACT_20261126, TD-075)
if "--rollback" not in args:
    for _rel in ("backend/app/execution/test_zerodha_relay_contract.py",):
        _pf = os.path.join(repo, *_rel.split("/"))
        if not os.path.exists(_pf) or "ZERODHA_RELAY_CONTRACT_20261126" not in open(_pf, encoding="utf-8").read():
            die(f"{_rel} lacks ZERODHA_RELAY_CONTRACT_20261126 — pull main first")

def targets():
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a) and os.path.isdir(os.path.join(repo, b)):
                out.append((it, os.path.join(repo, b + it["path"][len(a):]), True))
    return out


# ── rollback mode ─────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p):
            continue
        if not os.path.exists(p + ".bak-" + FENCE) and it["orig"] is not None:
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first.")
    n = 0
    for it, p, _ in targets():
        bak = p + ".bak-" + FENCE
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
        elif it["orig"] is None and os.path.exists(p):
            with open(p, "rb") as f:
                if sha(f.read()) == it["new"]:
                    os.remove(p)
                    n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ──────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False
for it, p, build in targets():
    if not build and os.path.exists(p) and it["orig"] is not None:
        with open(p, "rb") as f:
            if FENCE.encode() in f.read():
                _applied = True
for it, p, build in targets():
    cur = open(p, "rb").read() if os.path.exists(p) else None
    cs = sha(cur) if cur is not None else None
    rel = os.path.relpath(p, repo)
    if cs == it["new"]:
        done += 1
        continue
    if cs == it["orig"]:
        plan.append((it, p, cur, build))
        continue
    if build:
        skipped.append(rel)              # a stale build copy — the build re-syncs it
        continue
    if cur is None:
        die(f"{rel} is missing")
    if _applied:
        later.append(rel)
        continue
    if it["orig"] is None:
        die(f"{rel} already exists and is not this script's version — move it away first")
    die(f"{rel} differs from main c268e5b0 and from this patch — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty)
                + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ─────────
tmp = tempfile.mkdtemp(prefix="mut_exec_gaps_")
blobs = {}
for it in ITEMS:
    b = zlib.decompress(base64.b64decode(it["blob"]))
    if sha(b) != it["new"]:
        die(f"payload for {it['path']} is corrupt")
    blobs[it["path"]] = b
    if it["path"].endswith(".py"):
        f = os.path.join(tmp, it["path"].replace("/", "_"))
        open(f, "wb").write(b)
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            die(f"payload {it['path']} does not compile: {e}")
say(f"payloads verified and compiled ({len(ITEMS)} files)")

# ── 4. write, all or nothing ──────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            if old is None:
                os.remove(p)
            else:
                open(p, "wb").write(old)
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        if cur is not None:
            open(p + ".bak-" + FENCE, "wb").write(cur)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        t = p + ".tmp-" + FENCE
        open(t, "wb").write(blobs[it["path"]])
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")

# ── 5. tests (throw-away HOME: a suite never sees ~/.scalp-app) ─────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="mut_exec_home_")
    failed, envmiss = [], []
    for t in TESTS:
        if not os.path.exists(os.path.join(backend, t)):
            continue
        for _py in dict.fromkeys([py, sys.executable]):
            try:
                r = subprocess.run([_py, t], cwd=backend, env=env, capture_output=True, text=True, timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
            if not ("ModuleNotFoundError" in outp and "No module named 'app" not in outp):
                break
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    shutil.rmtree(env["HOME"], ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)). Test-only change: no rebuild or restart needed.")
say("  test_zerodha_relay_contract.py: 14 new tests (TC-EXEC-0304…0309) for the zerodha_executor")
say("  lines the 12 Dec mutation run found untested (TD-199 / DEF-158).")
say("  Undo: python3 apply_mut_exec_gaps.py --rollback")
