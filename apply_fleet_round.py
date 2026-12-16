#!/usr/bin/env python3
# =====================================================================
#  apply_fleet_round.py  —  fence FLEET_ROUND_20261216   (DEF-191, TD-262)
#  (on top of main cf4a1ee9: FLEET_IN_APP_20261216 in frontend/src/pages/Fleet.jsx)
#
#  Anbu 16 Dec: "Yes, fix rounding" — the app's Fleet page printed rupee amounts that end in
#  exactly .50 one rupee away from the Fleet Monitor website about half the time: the website
#  (monitor_server/pages.py inr) uses Python's round(), which sends a .50 to the even rupee
#  (6,090.50 → +₹6,090; −4,791.50 → −₹4,792); the page used Math.round, which sends every .50
#  up (+₹6,091; −₹4,791). With a 0.05 tick × 130 quantity, .50 amounts are common.
#
#   frontend/src/pages/Fleet.jsx          inr(): Python's round-half-to-even
#   frontend/scripts/test_fleet_page.mjs  TC-FLEETAPP-0014: the page's inr() against the website's own
#                                         pages.inr on ~4,800 amounts (runs python3), plus the .50 cases
#  (and the desktop/src-tauri/ build copies)
#
#  Then: commit and release the app (frontend only; the Fleet Monitor is unchanged).
#  Run ONLY this script:
#      cd ~/dev/scalp-app && python3 apply_fleet_round.py
#  Undo:  python3 apply_fleet_round.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "FLEET_ROUND_20261216"
ITEMS = json.loads(r"""[{"path": "frontend/src/pages/Fleet.jsx", "orig": "583ce18beac94f98f04540675c2d027d71f7700560d4b17daf8dbda84b245c6a", "new": "e1ce6918d1c8ded99bbe9caaa8cb4d99af95c6bd1a0f1a5e3df4612dab60c47d", "blob": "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"}, {"path": "frontend/scripts/test_fleet_page.mjs", "orig": "50c224808155de3b7b4c79e1c1cc9a0edb057a5e005dd1ecd9e5d82beb7ca9b6", "new": "c2d11da8225d671d9936cb0de92e4ddc5b49b7ce4e3732d64fb5e3ba862c51ec", "blob": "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"}]""")
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
# (cwd under the repo, runner, script) — every suite gets a throw-away HOME
TESTS = [("", "node", "frontend/scripts/test_fleet_page.mjs"),
         ("", "node", "frontend/scripts/test_standard_view.mjs")]
PARENTS = {"frontend/src/pages/Fleet.jsx": "FLEET_IN_APP_20261216",
           "frontend/scripts/test_fleet_page.mjs": "FLEET_IN_APP_20261216"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def say(m):
    print(m, flush=True)


def die(m, changed=False):
    say(f"\n✗ ABORTED — {m}" + ("" if changed else "\n  Nothing was changed."))
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if "--repo" in args and not os.path.isdir(os.path.join(repo, "backend", "app")):
    die(f"{repo} is not the scalp-app repo (no backend/app)")
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isdir(os.path.join(alt, "backend", "app")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)


def run_py(argv, cwd, env, timeout=1800):
    """Run with the backend's Python; fall back to this Python when a package is missing there."""
    outp, r = "", None
    for _py in dict.fromkeys([py, sys.executable] + [x for x in ("/usr/local/bin/python3", "/opt/homebrew/bin/python3") if os.path.exists(x)]):
        try:
            r = subprocess.run([_py] + argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
            outp = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        if not ("ModuleNotFoundError" in outp and "No module named 'app" not in outp):
            break
    return r, outp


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

# ── parent fences ─────────────────────────────────────────────────────
for _rel, _f in PARENTS.items():
    _pf = os.path.join(repo, *_rel.split("/"))
    _txt = open(_pf, encoding="utf-8").read() if os.path.exists(_pf) else ""
    if _f not in _txt and FENCE not in _txt:          # a file already carrying this fence is fine
        die(f"{_rel} lacks {_f} — pull main first")

# ── 1. state of every target ──────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False
for it, p, build in targets():
    if not build and os.path.exists(p) and it["path"].endswith((".py", ".jsx")):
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
    die(f"{rel} differs from main cf4a1ee9 and from this patch — local edits? "
        f"(commit/stash them or pull main, then re-run)")
code_done = not plan
if code_done:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on.")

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


# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout if rels else ""
        dirty = [ln for ln in st.splitlines() if ln[:2].strip() and not ln.startswith("??")]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty)
                + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ─────────
tmp = tempfile.mkdtemp(prefix="fleet_in_app_")
blobs = {}
for it in ITEMS:
    b = zlib.decompress(base64.b64decode(it["blob"]))
    if sha(b) != it["new"]:
        shutil.rmtree(tmp, ignore_errors=True)
        die(f"payload for {it['path']} is corrupt")
    blobs[it["path"]] = b
    if it["path"].endswith(".py"):
        f = os.path.join(tmp, it["path"].replace("/", "_"))
        open(f, "wb").write(b)
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            shutil.rmtree(tmp, ignore_errors=True)
            die(f"payload {it['path']} does not compile: {e}")
shutil.rmtree(tmp, ignore_errors=True)
say(f"payloads verified and compiled ({len(ITEMS)} files)")

# ── 4. write, all or nothing ──────────────────────────────────────────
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

# ── 5. the frontend still bundles (esbuild, when node_modules is there) ──
esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(esb):
    out_js = os.path.join(tempfile.mkdtemp(prefix="fleet_in_app_esb_"), "app.js")
    r = subprocess.run([esb, "src/App.jsx", "--bundle", "--loader:.js=jsx", "--loader:.jsx=jsx", f"--outfile={out_js}",
                        "--log-level=error", "--external:*.css", "--external:*.png", "--external:*.svg",
                        "--external:*.woff2"], cwd=os.path.join(repo, "frontend"), capture_output=True, text=True, timeout=300)
    shutil.rmtree(os.path.dirname(out_js), ignore_errors=True)
    if r.returncode != 0:
        restore()
        die("the frontend does not bundle:\n" + (r.stdout + r.stderr)[-3000:] + "\n  every file restored")
    say("  ✓ frontend bundles (esbuild src/App.jsx)")
else:
    say("  (frontend/node_modules missing — bundle check skipped; the app build checks it)")

# ── 6. tests (throw-away HOME: a suite never sees ~/.scalp-app) ─────────
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    home = tempfile.mkdtemp(prefix="apply_home_")
    failed, envmiss = [], []
    for sub, kind, script in TESTS:
        cwd = os.path.join(repo, sub) if sub else repo
        env = dict(os.environ, SCALP_TEST_MODE="1", HOME=home, USERPROFILE=home, TMPDIR=home,
                   PYTHONPATH=backend if sub == "backend" else cwd)
        if kind == "node":
            if not shutil.which("node"):
                envmiss.append(script)
                say(f"  ? {script}  could not run here: node not found")
                continue
            try:
                r = subprocess.run(["node", script], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
        else:
            r, outp = run_py([script], cwd, env)
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {sub + '/' if sub else ''}{script}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(script)
            say(f"  ? {script}  could not run here: {last}")
        else:
            failed.append(script)
            say(f"  ✗ {script}\n" + "\n".join("      " + ln for ln in outp.strip().splitlines()[-25:]))
    shutil.rmtree(home, ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites could not run with this Python / without node; run them by hand")
say(f"✓ code applied ({len(written)} file(s))")

say(f"\n✓ {FENCE} done. Next: commit and release the app (the Fleet Monitor is unchanged).")
say("  Undo: python3 apply_fleet_round.py --rollback")
