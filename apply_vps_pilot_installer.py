#!/usr/bin/env python3
# =====================================================================
#  apply_vps_pilot_installer.py  —  fence VPS_PILOT_INSTALLER_20261208   (on main 5094134c)
#  TD-135 / TD-171 — docs: the pilot VPS moved onto the installer (8 Dec 15:32 IST)
#
#   docs/VPS_MODE.md   status line, done/not-done table, section 2a "Moved onto the installer"
#                      (what ran, the new layout, what was checked, rollback, DEF-142)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_vps_pilot_installer.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "VPS_PILOT_INSTALLER_20261208"
ITEMS = json.loads(r'''[{"path": "docs/VPS_MODE.md", "orig": "03891c087825a38a37d3d1c516da61c8e393ee86b80fbb617707df85c32aac6d", "new": "9ac7852b14a821ba898c039784bee8925fb98c9c35676f06f78be58cada829a5", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = []   # docs only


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
PARENTS = {"docs/VPS_MODE.md": ["ENGINE_LEASE_20261208"]}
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
tmp = tempfile.mkdtemp(prefix="vps_pilot_installer_")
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
say("  Next: commit (docs only).")
say("  Undo: python3 apply_vps_pilot_installer.py --rollback")
