#!/usr/bin/env python3
# =====================================================================
#  apply_kite_change_now.py  —  fence KITE_CHANGE_NOW_20261130   (on main e25a0345)   TD-141
#  Anbu 30 Nov: logged in to Dhivakar's Kite at ~07:53, the Fleet Monitor
#  still said "Kite: NOT logged in" 3-5 min later (it changed at 07:58).
#  Before 09:10 the app sends a snapshot every 5 min. Now the shipper asks
#  every 5 s tick whether this machine can trade on Kite (local only: the
#  broker watch's answer or the trade-ready flag, never a token check with
#  Kite) and, when that differs from what the portal last got, sends the
#  snapshot at once (header-chip cache cleared). A login / logout /
#  trading-off shows on the portal within ~5 s.
#
#   backend/app/monitor/shipper.py          ready_now check in step(); ready_sent
#   backend/app/monitor/snapshot.py         trade_ready_now()
#   backend/app/monitor/test_monitor_ship.py  TC-MON-0034
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_kite_change_now.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "KITE_CHANGE_NOW_20261130"
ITEMS = json.loads(r'''[{"path": "backend/app/monitor/shipper.py", "orig": "d9f7397275b0542c8e3f661f59a1951aeeba85d874f60b5c8df73bce4ad8b452", "new": "19f1885746b833440637655e9090cbe10b911db61b135263a2ee2f4647c8dcc4", "exec": false, "blob": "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"}, {"path": "backend/app/monitor/snapshot.py", "orig": "2eb450e22816fe2ad34a404bfc7eff0ea497777d4183bd2e1e02dbc53e3f6a13", "new": "f2b096e6ff34d6bd048aab4bb53d6c15ba08beb085270d379ca28a25b93d0e8a", "exec": false, "blob": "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"}, {"path": "backend/app/monitor/test_monitor_ship.py", "orig": "9a3bbf223044d0ae771240475e56d2800bdfbf91d5e978d53076431fcece9160", "new": "91f71c1e9ad67d465742c6d84cdeb771cd741996c21a04352eee8c15e6e86bdb", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/monitor/test_monitor_ship.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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

# ── parent fences: the code this patches ─────────────────────────────
PARENTS = {"backend/app/monitor/shipper.py": ["FLEET_OPEN_CADENCE_20261127"],
           "backend/app/monitor/snapshot.py": ["KITE_STATUS_ANYTIME_20261130"]}
if "--rollback" not in args:
    for _rel, _fs in PARENTS.items():
        _pf = os.path.join(repo, _rel)
        _txt = open(_pf, encoding="utf-8").read() if os.path.exists(_pf) else ""
        _miss = [f for f in _fs if f not in _txt]
        if _miss:
            die(f"{_rel} lacks {', '.join(_miss)} — pull the latest main first")


def refresh_master():
    """MASTER_SUITE.md and REPO_MAP.md follow the suites on disk (a new uitest file)."""
    for gen, a_, name in (("scripts/regression/master_suite.py", ["refresh"], "MASTER_SUITE.md"),
                          ("scripts/gen_repo_map.py", [], "REPO_MAP.md")):
        g = os.path.join(repo, gen)
        if not os.path.exists(g):
            continue
        r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True, timeout=300)
        msg = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        say("  " + (msg[-1] if msg else f"{name} refreshed") if r.returncode == 0
            else f"  !! {name} refresh failed — pre-commit will refresh it")


def targets():
    """(item, absolute path, is_build_copy)"""
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a):
                p = os.path.join(repo, b + it["path"][len(a):])
                if os.path.isdir(os.path.join(repo, b)):        # the build tree exists: new folders too
                    out.append((it, p, True))
    return out


# ── rollback mode ────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p) or not os.path.exists(p + ".bak-" + FENCE):
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first. Nothing was changed.")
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
    refresh_master()
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ─────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False                         # this script's marker is in the tree → it was applied
for it, p, build in targets():
    if not build and os.path.exists(p):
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
        later.append(rel)                # applied, then changed by a later fix
        continue
    die(f"{rel} differs from GitHub main and from the patched version — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on. Nothing was changed.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        # a planned file was just proven byte-identical to its expected base (sha == orig): only other drift stops us.
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty) + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ───────
tmp = tempfile.mkdtemp(prefix="kite_change_now_")
blobs = {}
for it in ITEMS:
    if it["new"] is None:                # a deletion: nothing to decode
        continue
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

# ── 4. write, all or nothing ─────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            bak = p + ".bak-" + FENCE
            if old is None:
                os.remove(p)
            elif os.path.exists(bak):
                shutil.copy2(bak, p)                 # bytes + mode back (also for a deleted file)
            else:
                open(p, "wb").write(old)
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        _mode = os.stat(p).st_mode if cur is not None else None
        if cur is not None:
            shutil.copy2(p, p + ".bak-" + FENCE)            # keeps the mode for --rollback
        if it["new"] is None:                # a deletion: backed up above, then removed
            os.remove(p)
            written.append((p, cur))
            say(f"  deleted {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
            continue
        t = p + ".tmp-" + FENCE
        os.makedirs(os.path.dirname(p), exist_ok=True)   # a new file may need a new folder
        open(t, "wb").write(blobs[it["path"]])
        if _mode is not None:
            os.chmod(t, _mode)
        os.replace(t, p)
        if it.get("exec"):
            os.chmod(p, 0o755)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")
refresh_master()

# ── 5. tests ─────────────────────────────────────────────────────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")   # DEF-113: tests never get the real HOME (CL-22)
    failed, envmiss = [], []
    for where, t in TESTS:
        cwd = backend if where == "backend" else repo
        if not os.path.exists(os.path.join(cwd, t)):
            continue
        try:
            r = subprocess.run([py, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
            outp = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        # the project venv can lag requirements.txt (PyJWT): retry such a suite with this Python
        if (r is not None and r.returncode != 0 and "ModuleNotFoundError" in outp
                and "No module named 'app" not in outp and os.path.abspath(sys.executable) != os.path.abspath(py)):
            try:
                r = subprocess.run([sys.executable, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    if failed:
        restore()
        refresh_master()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for it in ITEMS:
        if it["new"] is not None and it["path"].startswith("frontend/src/") and it["path"].endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, it["path"]), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(it["path"] + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        refresh_master()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)).")
say("  App change: release it (./deploy-scalp.command); each machine gets it when it installs the update.")
say("  Undo: python3 apply_kite_change_now.py --rollback")
