#!/usr/bin/env python3
# =====================================================================
#  apply_tma2_test_window.py  —  fence TMA2_TEST_WINDOW_20261212
#  (on top of TMA2_DEFAULTS_TR_20261211; main 1e66f4a0 / v12.0.63)
#
#  DEF-154: two checks in test_live_replay.py failed on a clean main:
#     "TMA_V2: after 15:00 the entry window is reported closed"
#     "entry meter: entry window closed → blocked, ≤ 10"
#  Both watched TMA_V2 at a fixed 15:05. Since v12.0.62 (TD-192) the TMA_V2
#  entry window ends at 15:10, so at 15:05 it is still open. The app is right,
#  the test was stale. The checks now read session_end from the TMA_V2 config
#  and watch 2 minutes after it (15:12 today), and their names say so:
#     "TMA_V2: after the entry end (15:10) the entry window is reported closed"
#     "entry meter: entry window closed (after 15:10) → blocked, ≤ 10"
#  Test-only: no app code changes, no trading effect.
#
#   backend/app/backtest/replay/test_live_replay.py   the two checks (+ the build copy)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_tma2_test_window.py
#  Undo:                  python3 apply_tma2_test_window.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "TMA2_TEST_WINDOW_20261212"
ITEMS = json.loads(r'''[{"path": "backend/app/backtest/replay/test_live_replay.py", "orig": "322982c0ffefb6fa22bd15e3d45ac216d18a14343219e0f10f42b73a759ecc0a", "new": "9188429f89a5254183c5c0817cece7388b00f14a0cbf9ea553e92a63fab02f80", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/backtest/replay/test_live_replay.py"]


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

# ── parent fence: the TMA_V2 defaults (TMA2_DEFAULTS_TR_20261211, TD-192, v12.0.62),
#    which moved the entry end to 15:10 and so broke the fixed 15:05 checks
if "--rollback" not in args:
    for _rel in ("backend/app/config/strategy_loader.py",):
        _pf = os.path.join(repo, *_rel.split("/"))
        if not os.path.exists(_pf) or "TMA2_DEFAULTS_TR_20261211" not in open(_pf, encoding="utf-8").read():
            die(f"{_rel} lacks TMA2_DEFAULTS_TR_20261211 — pull main first")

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
    die(f"{rel} differs from main 1e66f4a0 and from this patch — local edits? "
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
tmp = tempfile.mkdtemp(prefix="tma2_test_window_")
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
    env["HOME"] = tempfile.mkdtemp(prefix="tma2_tw_home_")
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
say("  test_live_replay.py now watches TMA_V2 2 min after its configured entry end (15:10 -> 15:12)")
say("  instead of a fixed 15:05, so both 'entry window closed' checks pass again (DEF-154).")
say("  Undo: python3 apply_tma2_test_window.py --rollback")
