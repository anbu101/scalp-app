#!/usr/bin/env python3
# =====================================================================
#  apply_mut_kill_kicker.py  —  fence KILL_KICKER_20261220
#  (main 56efe614)
#
#  TD-308 / DEF-228 / DEF-229: the Timberwolf (TMA_V2) weekend kicker in the KILL path.
#
#  DEF-229 (bug, fixed here): after KILL, kill() waits for the strategy to read flat and
#  then flips it to PAPER. TMA_V2's flat check (_VERIFIERS['TMA_V2']) read only the
#  spread group, not the weekend kicker's long. A KILL whose kicker sell had not filled
#  therefore read flat within the settle wait and flipped TMA_V2 to PAPER with the
#  kicker still held in Kite. Now the check counts group + kicker (new _v_tma2), so the
#  mode stays LIVE, CRITICAL is sent, and the watch flips to PAPER once both are gone.
#
#  DEF-228 (test gap): new tests in test_kill_switch_adapters.py:
#     TC-EXEC-0340  _kill_tma2 counts the kicker: closed / remaining / what to do, in order
#     TC-EXEC-0341  the TMA_V2 flat check counts the kicker
#     TC-EXEC-0342  KILL with the kicker's sell unfilled: not flat, mode stays LIVE,
#                   the watch flips to PAPER once the kicker is gone too
#     TC-EXEC-0343  IC_V4 with a LIVE group open under a non-LIVE mode is killable
#    + the contract check now also requires TMA2TradeManager to set self.kick.
#    The 19 Dec mutation run's kill_switch survivors: 20 of 29 now killed; the other 9
#    change nothing observable (int(x // 60) vs int(x / 60) in texts, 'unverified'
#    for remaining <= 0 where 0 never reaches that line, a watch-generation start
#    value, a default 'off' upper-cased).
#
#     backend/app/execution/kill_switch.py               (+ the build copy)
#     backend/app/execution/test_kill_switch_adapters.py (+ the build copy)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_mut_kill_kicker.py
#  Undo:                  python3 apply_mut_kill_kicker.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "KILL_KICKER_20261220"
ITEMS = json.loads(r'''[{"path": "backend/app/execution/kill_switch.py", "orig": "7f3f6ffb1c76ee0ea62f561fad61f96ce3b0203132f33a6cc9cbdc1f608aa5d1", "new": "cb556ef30057a7f9e7b835c9562d1d8470032ff8a7ba1ff5cfdaece594f87431", "blob": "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"}, {"path": "backend/app/execution/test_kill_switch_adapters.py", "orig": "d423eac6df694c426b25d214b372313287f2d447b2c36a046b98c85fb3c26fcd", "new": "3d8f3fe04d7da1e6b5edaa2b765d9e06875076ae5ed5687c8a96a055a186b872", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["backend/app/execution/test_kill_switch_adapters.py", "backend/app/execution/test_kill_switch.py", "backend/app/trading/test_fleet_modes.py", "backend/app/execution/test_mutmut_safety.py"]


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

# ── parent fences
if "--rollback" not in args:
    for _rel, _pfence in [["backend/app/execution/kill_switch.py", "KILL_PAPER_FLIP_20261123"], ["backend/app/execution/test_kill_switch_adapters.py", "KILL_ADAPTER_TESTS_20261126"]]:
        _pf = os.path.join(repo, *_rel.split("/"))
        if not os.path.exists(_pf) or _pfence not in open(_pf, encoding="utf-8").read():
            die(f"{_rel} lacks {_pfence} — pull main (and apply the scripts before this one) first")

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
tmp = tempfile.mkdtemp(prefix="mut_kill_kicker_")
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
    env["HOME"] = tempfile.mkdtemp(prefix="mut_kill_kicker_home_")
    failed, envmiss = [], []
    _paths = [t for t in TESTS if os.path.exists(os.path.join(repo, t))]
    try:
        r = subprocess.run([sys.executable, os.path.join(repo, "scripts", "run_suites.py")] + _paths, cwd=repo,
                           env=env, capture_output=True, text=True, timeout=3600)
        outp = (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        r, outp = None, "timeout"
    for l in outp.strip().splitlines()[-40:]:
        say("    " + l)
    if r is None or r.returncode != 0:
        failed.append("run_suites")
    elif "not runnable here" in outp and not outp.strip().endswith("0 not runnable here — %d suites" % len(_paths))             and ", 0 not runnable" not in outp:
        envmiss.append("some suites")
    shutil.rmtree(env["HOME"], ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)). App code change (kill_switch.py): live after the next release and app restart.")
say("  kill_switch.py: TMA_V2's flat check counts the weekend kicker (DEF-229)")
say("  test_kill_switch_adapters.py: TC-EXEC-0340\u20260343")
say("  Undo: python3 apply_mut_kill_kicker.py --rollback")
