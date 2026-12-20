#!/usr/bin/env python3
# =====================================================================
#  apply_mut_open_guard.py  —  fence MUT_OPEN_GUARD_20261220
#  (on top of OPEN_GUARD_20261217; main 56efe614 / v12.0.104)
#
#  TD-306 / DEF-227: the weekly mutation run of Sat 19 Dec found lines of the
#  open-order guard (broker_truth.py, TD-266) that no test checks. New tests in
#  backend/app/execution/test_open_guard.py (TC-EXEC-0331…0339) now catch 90 of the
#  93 changes tried in open_claim / open_claim_legs / open_claim_map / open_pick /
#  _cand_sym / open_refused (the other 3 change nothing: a default mode written
#  "off" for "OFF" before .upper(), an unreachable "XXOFFXX" mode that is not live
#  either way, and a placeholder in a dedupe key):
#     - own and ttl reach the ledger from every wrapper; the claim lasts 150 s
#     - _cand_sym reads dicts, objects and tuples; open_pick's 'every strike blocked'
#       text, skip log, try limit and 'no strike left'
#     - a ledger failure reads as UNKNOWN naming the error
#     - open_refused: alert text, severity, fields, audit line, IST day, once a day,
#       page fields, the 5 s / 120 s blind-spell rules and the two size limits
#  Test-only: no app code changes, no trading effect. Not covered yet: the LiveLedger
#  edge cases (block / _view / holders / claim_many / _db_holders / own_net_qty /
#  flat_proven / _exit_order_seen), the exit-once files and GttKillList.retry (TD-306 stays open).
#
#   backend/app/execution/test_open_guard.py   (+ the build copy)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_mut_open_guard.py
#  Undo:                  python3 apply_mut_open_guard.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "MUT_OPEN_GUARD_20261220"
ITEMS = json.loads(r'''[{"path": "backend/app/execution/test_open_guard.py", "orig": "56cb390ee1b5547d69918fb8539598ba8820e484cb84942e1283a5d5cdc06601", "new": "b9baa9e9eae4967f2546861ffbe241c145afc7d8fddb40f672a681cba2c838de", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/execution/test_open_guard.py"]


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

# ── parent fence: the open-order guard suite (OPEN_GUARD_20261217, TD-266)
if "--rollback" not in args:
    for _rel in ("backend/app/execution/test_open_guard.py",):
        _pf = os.path.join(repo, *_rel.split("/"))
        if not os.path.exists(_pf) or "OPEN_GUARD_20261217" not in open(_pf, encoding="utf-8").read():
            die(f"{_rel} lacks OPEN_GUARD_20261217 — pull main first")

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
    die(f"{rel} differs from main 56efe614 and from this patch — local edits? "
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
tmp = tempfile.mkdtemp(prefix="mut_open_guard_")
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
    env["HOME"] = tempfile.mkdtemp(prefix="mut_open_home_")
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
say("  test_open_guard.py: new tests TC-EXEC-0331…0339 for the open-order guard lines")
say("  the 19 Dec mutation run found untested (TD-306 / DEF-227).")
say("  Undo: python3 apply_mut_open_guard.py --rollback")
