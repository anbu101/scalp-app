#!/usr/bin/env python3
# =====================================================================
#  apply_vps_ssh_fallback.py  —  fence VPS_SSH_FALLBACK_20261208   (on main 0ee909f9, v12.0.52)
#  DEF-141 — VPS installer: a failed SSH config check could turn password login back on
#
#  install-scalp-vps.sh writes /etc/ssh/sshd_config.d/00-scalp-hardening.conf (key-only SSH)
#  and runs `sshd -t`. On failure it DELETED the file, even one that was there before; then
#  Ubuntu's 50-cloud-init.conf "PasswordAuthentication yes" wins again. Now it puts the previous
#  file back (or removes only the one it just wrote), and the SSH block is testable.
#
#   vps/install-scalp-vps.sh    restore the previous hardening file on failure; SCALP_SSHD_DIR /
#                               SCALP_SSH_KEY_FILES let the test run the block in a temp folder
#   vps/test_vps_update.py      TC-VPS-0016…0019 (stub sshd / systemctl)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_vps_ssh_fallback.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "VPS_SSH_FALLBACK_20261208"
ITEMS = json.loads(r'''[{"path": "vps/install-scalp-vps.sh", "orig": "1e45847a1ee7c1cbe381dd7c1462c3372dad23f7b473f1c2d2dd013faa569170", "new": "91950bfcbc9cde2b807ebd16cdf546153690e851b656f0d895e547b5165a1283", "exec": true, "blob": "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"}, {"path": "vps/test_vps_update.py", "orig": "9c3925250eaec16597c814096f115607cee04434d312a23537ff5f954f9a3747", "new": "a8478d75152ffeb0249f7d155c6a6f00fc2498ef08994e9e43b48d63789f66c9", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["root", "vps/test_vps_update.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"vps/install-scalp-vps.sh": ["VPS_UPDATER_20261208"],
           "vps/test_vps_update.py": ["VPS_UPDATER_20261208"]}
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
tmp = tempfile.mkdtemp(prefix="vps_ssh_fallback_")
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
say("  Next: commit. The installer is published with each release (it ships in the next one).")
say("  Undo: python3 apply_vps_ssh_fallback.py --rollback")
