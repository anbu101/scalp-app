#!/usr/bin/env python3
# =====================================================================
#  apply_parity_recheck.py  —  fence PARITY_RECHECK_20261202   (on main 1de83ef6)   DEF-126/127/128, TD-145
#  IC_V2 parity on Dhivakar's Mac, 16 Nov–1 Dec 2026 (stored: backtest -5,137 vs
#  live -24,014). Three faults in the parity tool, not in trading:
#   DEF-126 a replay spanning days used the FIRST day's config for every day
#           (16 Nov replayed with 13 Nov's 3 lots; it opened on 1)
#   DEF-127 stored results were never re-run after a trade row was corrected:
#           16 Nov kept '1 missed' (phantom BROKER_EXIT Sat 05:00) although
#           the leg really closed 16 Nov 09:16 @ 19.3, +15,132
#   DEF-128 a session whose final pull landed after 16:10 was never compared
#           (23 Nov: final pull 25 Nov 07:32)
#
#   backend/app/parity/parity_core.py
#      run_day: each later day of a replay gets its own opening config, one
#        replay per distinct config, each leg from the config of its entry day
#      app_legs: a past day is read as of its END (a later-closed leg is open)
#      results carry app_fp (leg_fp of the legs compared)
#      parity_daily_job: + catch_up (earlier sessions, final pull, no result)
#        + recheck (stored results whose legs changed) over LOOKBACK_DAYS=10,
#        at most 12 re-runs a call, one 'earlier days' Telegram line block
#   tests: backend/app/parity/test_parity_recheck.py   TC-PAR-0147…0172
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_parity_recheck.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "PARITY_RECHECK_20261202"
ITEMS = json.loads(r'''[{"path": "backend/app/parity/parity_core.py", "orig": "c8542f140320d7f66d471e89bb4a089e86f8fc3f35df7fef8e37cd5c400b5007", "new": "367be555f409913cdc560bcca140f3aed5d3a0dfef61b69189014463609d06c2", "blob": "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"}, {"path": "backend/app/parity/test_parity_recheck.py", "orig": null, "new": "c6a8f3f0acb247f6c694df95fac76ae1a3cbd37e8cb752795d846496e809ac4b", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/parity/test_parity_recheck.py"], ["backend", "app/parity/test_parity.py"], ["backend", "app/parity/test_parity_cfg_fallback.py"], ["backend", "app/parity/test_parity_polish.py"], ["backend", "app/parity/test_parity_open_pair.py"], ["backend", "app/parity/test_parity_stale_leg.py"], ["backend", "app/parity/test_parity_tg_route.py"], ["backend", "app/parity/test_parity_vet_expiry.py"], ["backend", "app/parity/test_vet_feed_parity.py"], ["backend", "app/slippage/test_slip_view.py"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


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
PARENTS = {"backend/app/parity/parity_core.py": ["PARITY_STALE_20261107", "VET_FEED_PARITY_20261109", "PARITY_DAILY_20261030"]}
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
tmp = tempfile.mkdtemp(prefix="parity_recheck_")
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
            r = subprocess.run(["node" if t.endswith(".mjs") else py, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
            outp = (r.stdout or "") + (r.stderr or "")
        except FileNotFoundError:
            r, outp = None, "ModuleNotFoundError: node is not installed"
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
say("  App change (backend, parity tool): commit, then release so the machines get it.")
say("  Undo: python3 apply_parity_recheck.py --rollback")
