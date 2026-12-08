#!/usr/bin/env python3
# =====================================================================
#  apply_update_pin.py  —  fence UPDATE_PIN_20261208   (on main d8cbe482, v12.0.54)
#  TD-173 — the update banner installs the Min App Ver release, not the newest published one
#
#  Min App Ver already decided WHO sees the banner; now it also decides WHAT it installs. The
#  desktop updater and the VPS updater ask the licence server GET /update/<target>/<arch>/<current>:
#  below Min App Ver → that release's own update (its manifest, release signature); else 204.
#
#   license_server/update_pin.py                  the answer (cached GitHub manifest of v<Min App Ver>)
#   license_server/server.py                      GET /update/{target}/{arch}/{current_version}
#   license_server/deploy-license-server.command  ships update_pin.py
#   desktop/src-tauri/tauri.conf.json             updater endpoint → the licence server
#   backend/app/api/vps_update_routes.py          offered version from the licence server; install
#                                                 without a version = the offered one
#   RUNBOOK.md                                    "Releasing to users (Min App Ver)"
#   tests: TC-PIN-0001…0009 (server), TC-PIN-0101…0104 (app)
#
#  ORDER: deploy the licence server BEFORE the next release (a desktop on the new build asks
#  /update/...; an old server answers 404 = no update).
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_update_pin.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "UPDATE_PIN_20261208"
ITEMS = json.loads(r'''[{"path": "license_server/update_pin.py", "orig": null, "new": "03cfc39f3a70e4ba528a94ed07b7dd9292cfe5be420002d79650153892a360ef", "exec": false, "blob": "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"}, {"path": "license_server/test_update_pin.py", "orig": null, "new": "35318af97da7574ac136220d77c92d14c35be9288152c0e386a01c8579f90288", "exec": false, "blob": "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"}, {"path": "license_server/server.py", "orig": "8c4fb21c5f0513365e796ed6ec4a98fddb5fa69dad514c89cb80b2ee36b66cdb", "new": "fa53f6fb4239745290d372e7a88c3c13b594600fb789ef0e1d6bd609d403c9d7", "exec": false, "blob": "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"}, {"path": "license_server/deploy-license-server.command", "orig": "c22e6b460f3df33958bb7d4e5a6f7675fbc478823da78a7f02c1f620885987bb", "new": "9c40a2ecec793e3648b2193e84299b26a96365ccef761595c02a10b37efde7e0", "exec": true, "blob": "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"}, {"path": "desktop/src-tauri/tauri.conf.json", "orig": "f100d7f167b50f8bf144a03f2a51f1fca447c5071253f16645f7430f62b679e2", "new": "5262bdee1fd1e2ba829e2899f0b3bc2ac4342f6ef210f573d4bca4801c45afa8", "exec": false, "blob": "eNp1VNtu4jAQfecrULSPkJBw2bZPW4SgbEUrLoGlVbVyHDexcGzLdmgKyr+vnZAA3d2HRPE5M+O5nMmx0Wxa3ySMUQKsu6YVK8XlneOUiK1AKrANOHcgo+84cjyrZTy4YGEK1RNIkPFaQkB4yeyRkJhRg7qe3bH7vRLHIaIKv2MkDAVZYsuTk2GDFJNQE0d90Md3wahCNBxhqYx5dXZKO22UV340JOjsCKDCe3NWIkWtElNAREhJDb5auhKr1bSoxNJ6O/EYFum+Fh/S6XpZ17M5jYxhCbneTaaff4I/vOwaN28bQyr/glh9pUCSpQKiMqkAwJ0uzth/KbSy/8A0ZB+yrlNDEAnTTggUWsVpEnCBqekVTQlpVUYhjpBU9yRiAqs4Ma2UMfD6A6s2UTjRJiDhviCGPzMfOLu4UAME0CgFUTFxRNv+0jpxee1TNPbKCVMdnRAkHhjbGc6ynVM5Tmwgm8q4DtSo3qf5cpJGOsJ5wCkPdcXishO6XZzp4otmni+ulOx2b9v92/ZN2+t4tpQEcxuzu5ter+uUwZzjsZRInutPIGBcfMBUCC3Z3ydB53mV5FtdLU+DHfo0NYWbfgfS9SGcrHfTydM+2LgkoPPBdOLyICEHsAnT6cPQ3SYZ334Oxcuv3WA6ig4L38/m/mK08KfZ7OBnz6vZo0/C1Xq8XvoP08Oc/nRfuvHkeTQcLDy+RQlfgtFitvHXY7BbgJl7392un3ozb72ZjYcETaQ7340XKzqWcBw9Xk7zq4TOw5mxsBgqB1Ka9fnfNMz21JM4B6yafiWVABVySgCmdRKF3BT58suoEwxVrBnX7XQu4BjhKDbC/u5dwnqD8AEE5HrXS9GjvWKMyBNzVUy1UBLp8WL1ebVRkp/2p3Ehap2XiieEBYCszM/wHDVv5I0/1MZ42A=="}, {"path": "backend/app/api/vps_update_routes.py", "orig": "4c321f55ca108bedd31fdb2172cf7bb3e443f90bc6b2294f1411f4a6bb4f41fc", "new": "7998b4d655850d8d73dc4b1427139f2b42217de6b56942ce04dd10c9ff4c9712", "exec": false, "blob": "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"}, {"path": "backend/app/api/test_update_pin_app.py", "orig": null, "new": "9e797f2686e49c393778a59dce2e6c681e37f2b4aa74a0f44925cac09a321b82", "exec": false, "blob": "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"}, {"path": "RUNBOOK.md", "orig": "7582c9b55827e372b45adf09e72e43a706e422ea3bed121410edc555f5211069", "new": "c1267245d1016c19fea51ef07d82904b0a28930eb6f284d91a86c83ab64dbd04", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["root", "license_server/test_update_pin.py"], ["root", "license_server/test_engine_lease.py"], ["backend", "app/api/test_update_pin_app.py"], ["backend", "app/api/test_vps_update_routes.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"license_server/server.py": ["ENGINE_LEASE_20261208"], "license_server/deploy-license-server.command": ["ENGINE_LEASE_20261208"], "backend/app/api/vps_update_routes.py": ["VPS_UPDATER_20261208"]}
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
tmp = tempfile.mkdtemp(prefix="update_pin_")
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
say("  Next: commit, then deploy the licence server (cd license_server && ./deploy-license-server.command)\n"
    "  BEFORE the next release; the desktop and VPS side ship with that release.")
say("  Undo: python3 apply_update_pin.py --rollback")
