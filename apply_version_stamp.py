#!/usr/bin/env python3
# =====================================================================
#  apply_version_stamp.py  —  fence VERSION_STAMP_20261208   (on main 5094134c, v12.0.52)
#  DEF-142 — /status and the log's BOOT_BANNER said version "unknown" (desktop and VPS)
#
#  app.utils.version wrote ~/.scalp-app/VERSION from SCALP_VERSION or a tauri.conf.json beside
#  the source tree. A bundle and a VPS source run have neither, so it wrote "unknown". It now
#  reads the build stamp first (version_stamp.txt, via version_check._read_current_version,
#  the reader DEF-139 fixed); SCALP_VERSION still wins, tauri.conf.json stays the fallback.
#
#   backend/app/utils/version.py               build stamp before tauri.conf.json
#   backend/app/api/test_vps_update_routes.py  TC-VPS-0111…0112
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_version_stamp.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "VERSION_STAMP_20261208"
ITEMS = json.loads(r'''[{"path": "backend/app/utils/version.py", "orig": "7612f904e71ffbf13a3659a0fd62ee8ac9e97faaaeec3f6dd3a07d39d53f6125", "new": "9fcb363bf5385e3d34c0eefe103f022a0276393a83f387adda261a39a418bbdf", "exec": false, "blob": "eNqVVttu4zYQffdXDJSHlVCb2XiLovXCBbZpFgiQTYN1sH1IDYGWKJuxTAokpdgIUvQj+oX9kg4p6mZnsW0QJKE5M5w5c+ZMMiV3UFCzyfkK+K6QysAdHkeZvUipYYbvWHPTnEf+/KilaP6WejT6cvV5cf3bbfzx+uYK5i4Q2cgdCyM4h4DohObFhBZFYI/eOBiNRinLIFaMprGhpeJxxZTmUqDb5GfQRs1GgF9BELjfvzBtJizL7KvWCWQGZsMAA4P3BJe+C0YSKTJiMyXO+3LDkq0GKoCJCiqqIONKGwh5BvfWAbh4ZInRIAWLxjaygK2QTwIfy6nhFXOA6TrcZ2ZKJTS8KYUzegMYR0iz4WINXEMmS5GSQf5ncEHgqn58bM1t8vXTOT0w1SbADVADuqD4toPdemPWcYXgSk3WzOApDBaXH27u4gbPyJlhWGdZQ2e/lMu0/nTkE/nn77/wG5q+Le4/fLqLp2+nP1xM3/7Y3Ia/Xn2cXHw/jVyiq5LnKTaF7goIPdyxOxKzN2N4UtxgWrA6+DdSVuTyMHHNx2bsdlSk2P/LaxtPyXK9cXERbddNrN+99+4nbMyepQRuGUcDBRTfFmnOEF48+Ohf7hagZakS9C4FbKg+bjusmOYpchiT0xLOMVdTWgKkdT1SGlhRIfAFTXkKge9kUHfNqEOHoaMV8ozkPGFCM9IAkFhWNWNSUzkplWLCNGRuYzisXAtftQuj1hJ76I27DHqd9Hc1K/YJKwxcuV8YpXMoqNZNu6cEbqTcIinVCUotuY30fbZYpwhNsmWuYx5mo1jNxAQh5FYSNNby0D5opz6M44znLI4jopiWeYUSQApq69QP75Z2/FOmt0bWUqBVMnH5uNNRZsH4v4eeLr8dgCRPaS1I/zeFpftpwStwRnv1d2gP2OJ7WBC259roMBpeOQzxCUTPyVMuaarDgtRCyPYmjKIThzOvFNV0hp0qJjmrWA6BJ0/wHruEem3D8rUGgVIJ2EjkdlBgI+maBSchLRVdqagnYRspAqyz+7jxHsPzS3RkeRIRi65Oa+1Rt2ovv05cD4/homQ1gb1zO6B+c1jFYc34OHLUi+MWJWW4OX63lvDnebeJzr30WWXAonqbB7uLD7p5tuOATcn7G6YWhwXN3MBguBwVDLAZ6mAHU5myeA+oCrRwSiOkmGTU0Hy4CgZ06W9Pz2iy26ZchZ7e83tVsjE4NsVy644d+M3qm7++Slu7nIujiXUZ2drm0K3o8eA6C7rwz/7PlxMbLrD0HFUjxr2Fhs3/C6Q0CXYMB5VrifOzo8jtvvvydRDqzrpRCP5AQX6UXIQu/wi+A/tR9A31O8PtgelCzkwLkI1qt/MKYdo2zTrSS0esISGQUSlPzKxZr7jkh9meTrkn7PMJ0sEMFecrULdzNeuYfmTRxxnNLNE7i5d6WBB7anvw0oqWBc7q1iDpntgQXeTcOHj7RWCpwTywjvZqOJ/bsVMPe1F7h2g6houhJNhUHrYE/5HjRRgt0aFqDoPBtnb/ArfwKYQ="}, {"path": "backend/app/api/test_vps_update_routes.py", "orig": "5ffda9c702af3cf941a220f2cd9b93898d76284b54db477d1003c822e8bfb2f1", "new": "2fc123efce87634e9d2cb45817ab9dc0ac2409dd9e59bb5f8066cae144b936d5", "exec": false, "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/api/test_vps_update_routes.py"], ["backend", "app/license/test_license_https.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"backend/app/api/test_vps_update_routes.py": ["VPS_UPDATER_20261208"]}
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
tmp = tempfile.mkdtemp(prefix="version_stamp_")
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
say("  Next: commit. It ships with the next release.")
say("  Undo: python3 apply_version_stamp.py --rollback")
