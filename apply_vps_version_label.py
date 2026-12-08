#!/usr/bin/env python3
# =====================================================================
#  apply_vps_version_label.py  —  fence VPS_VERSION_LABEL_20261208   (on main 21c350c4)
#  DEF-144 — the status bar's version was missing on a VPS
#
#  The label asked only the desktop shell (Tauri getVersion). A VPS's UI is opened in a browser,
#  where there is no Tauri, so the call failed and the label was hidden. It now falls back to the
#  backend's /system/version (current_version, from the build stamp). Desktop unchanged.
#
#   frontend/src/utils/appVersion.js         resolveAppVersion(tauriGetVersion, systemVersion) (new)
#   frontend/src/components/StatusBar.jsx    uses it
#   tests: vps/test_vps_version_label.py     TC-VPS-0032…0035 (esbuild + node)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_vps_version_label.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "VPS_VERSION_LABEL_20261208"
ITEMS = json.loads(r'''[{"path": "frontend/src/utils/appVersion.js", "orig": null, "new": "10f0ded77bb8ca41243df1220876174b0e872a3d60e9efd383dee7e87d8aa7ed", "exec": false, "blob": "eNp9ktGK00AUhu/7FD+9WBOoyW5ZRBSRFasUFpXt2kvLNDk1Y9OZMGeSWGTBKx9AfMJ9Es8kTRfLIgRCzvznO//5J2mKjbPGk8lTdllae11yqqpqSY61Nck3HqUp7v/8lAfLT4vVcnazmH/8sLq+ejO7Xk3Pp88upufPB0X0dvbu6cXlZRy6bgtC03PAhW0NtIGXInvla8ZauQTzvpQTb72tIKOhPTR31VtVOx1QXFBZPmEEyICMfDhNMms2YtOauIMpVKWSOWtnWyYXMI4Cz9gHXKTCLhO0hWXC53k4txUZymEFL0KJIVMlxROw7aysVbaVlIJS8VaE2rAnlXe4lPfysUsHa/e/fiOrnSPjV4faBE7UIe1dz6t1mYckdlWcBMgN+dqZfu+B02pf2NrLUqU0a/MV42Y8gXUwdVmKfTIwpMOOUIZbaUtG9L2yTnp4bzJsapP5gHLEtmzo6ni1fXzvyS8Hg/0Sh88YP0aAd/vuDUjM7NHgFVSr5IZOuqP4ZSfTG0RNLNPCMlh4J6alkDiSa8koSr806QTjcSe/Q6Z8ViBaxYcpkoOxPmSrczr9MULHI5746OmfBQZHD8YZZ2fg5ORietXBcIPX/zONF13wj3s/II6C0d3oL3sKIAE="}, {"path": "frontend/src/components/StatusBar.jsx", "orig": "d4c94e06ee84e632f0dc06700451fe17a00a10ec853356acca4eeef2e6541242", "new": "8191635aee633b852364d61d31df7561929f0a60c57819edc798378448f454a0", "exec": false, "blob": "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"}, {"path": "vps/test_vps_version_label.py", "orig": null, "new": "a3d770ef36889a49e8a1bc758765353290ab17a63e6d54c8fcc54dcfab38bb16", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["root", "vps/test_vps_version_label.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"frontend/src/components/StatusBar.jsx": ["THEME_KOLAM_P2_20260906"]}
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
tmp = tempfile.mkdtemp(prefix="vps_version_label_")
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
say("  Next: commit; the VPS shows its version once it runs the next release.")
say("  Undo: python3 apply_vps_version_label.py --rollback")
