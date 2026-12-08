#!/usr/bin/env python3
# =====================================================================
#  apply_admin_save_btn.py  —  fence ADMIN_SAVE_BTN_20261208   (on main 1655edcc, v12.0.50)
#  DEF-137 — License Admin: no Save button on Edit after creating a licence
#  DEF-138 — licence deploy gate failed: strategy_defaults.json stale for VET_V1
#
#  After a licence is created the form hides its Create button (only the new
#  key shows). Opening Edit on any licence afterwards, without reloading the
#  page, kept that button hidden: no Save, so strategy changes (unticking
#  SCALP_V1 on Dhivakar's VPS licence) could not be saved and seemed to "come
#  back". openCreate() and openEdit() now show the button again.
#
#   license_server/admin_ui.html                 openCreate / openEdit show the Create/Save button
#   license_server/strategy_defaults.json        DEF-138: VET flip-guard defaults (v12.0.48) were missing,
#                                                so the deploy's strategy-sync gate failed; regenerated
#   license_server/test_admin_form_buttons.py    NEW  TC-LICADM-0006…0009 (page functions run in node)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_admin_save_btn.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "ADMIN_SAVE_BTN_20261208"
ITEMS = json.loads(r'''[{"path": "license_server/admin_ui.html", "orig": "e61738a5a2baa975fe096d2443ae5e943787f8d967f49d73327065b5b38a7d13", "new": "6fd9b9b0e4480dcbf1bca8a316f03dd06558738120670e8d6c3e60cea72a097e", "exec": false, "blob": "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"}, {"path": "license_server/strategy_defaults.json", "orig": "23dddc536b5df6093f75ee13cc1bf1b2b581c028b11166b803b7b1638888713c", "new": "0118e6e7d55a2c2cabda83d3e33ce3cb349d5a81cedded085092bfc3f28e772c", "exec": false, "blob": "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"}, {"path": "license_server/test_admin_form_buttons.py", "orig": null, "new": "427fcc54a10f782f262d300769fa4541841b7d22988b3cea117e7c962d154d4f", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["root", "license_server/test_admin_form_buttons.py"], ["root", "license_server/test_admin_https_only.py"],
         ["root", "license_server/test_portal_users.py"], ["root", "license_server/test_strategy_sync.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"license_server/admin_ui.html": ["FLEET_ADMIN_IN_LICENSE_20261130"]}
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
tmp = tempfile.mkdtemp(prefix="admin_save_btn_")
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
say("  Server only: deploy the licence server (./license_server/deploy-license-server.command). No app release.")
say("  Undo: python3 apply_admin_save_btn.py --rollback")
