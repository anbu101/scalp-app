#!/usr/bin/env python3
# =====================================================================
#  apply_weekly_resume.py  —  fence WEEKLY_RESUME_20261220
#  (main 56efe614)
#
#  TD-307 / DEF-226: the weekly mutation run that a closed lid and a restart killed
#  on Sat 19 Dec (four modules never ran, no snapshot was written).
#
#  launchd now runs `weekly.py tick` at the weekly time, at login and every 30 minutes.
#  tick starts the week's run when it is due, ONE MODULE AT A TIME (first go --fresh,
#  later goes resume mutmut's saved results), progress in <out>/pending.json, so a run
#  stopped by a restart, a crash or a sleeping Mac carries on from the module it was in.
#  Never in market hours (Mon-Fri 08:45-15:45): a module pauses at the open and resumes
#  after the close. Every week ends in a snapshot: complete, or INCOMPLETE once a module
#  failed 3 times or the next week's run is due. On battery the start banner says to plug
#  in (a closed lid on battery sleeps the Mac whatever caffeinate says; the run then waits).
#  `weekly.py status` shows an unfinished run. `weekly.py run` (one whole run now) is unchanged.
#  New checks TC-MUT-0023...0029 in scripts/mutation/test_weekly.py; TC-MUT-0021 updated.
#  After the tests, the installed launchd job of THIS checkout is re-installed (same day,
#  time and folders) so it runs tick; this week's slot (Sat 19 Dec) counts as done, so
#  the first run is Sat 26 Dec 10:00. --no-install skips that; --rollback puts the old job back.
#
#     scripts/mutation/weekly.py
#     scripts/mutation/test_weekly.py
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_weekly_resume.py
#  Undo:                  python3 apply_weekly_resume.py --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "WEEKLY_RESUME_20261220"
ITEMS = json.loads(r'''[{"path": "scripts/mutation/weekly.py", "orig": "3f78de735911de7357e1a05664af1803688888d570021cd09fafdaaea662bcd2", "new": "b05500be86f5d9c6d68f30509d29d0a012471d3cea26e13a32c3f32a29a33a36", "blob": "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"}, {"path": "scripts/mutation/test_weekly.py", "orig": "b44c8787fe515e6d02d2befa8c7bd0c24a5b63dc7f6b299f29697a3f1ffac546", "new": "860c7b4b2c4804fbf7a6e3ab0d6394c37cc5989a7e6253151e1317f19ca74bed", "blob": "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"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["scripts/mutation/test_weekly.py", "scripts/mutation/test_mutmut_run.py"]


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
    for _rel, _pfence in [["scripts/mutation/weekly.py", "WEEKLY_JOBS_PRIORITY_20261206"]]:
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
    # ── WEEKLY_RESUME_20261220: re-install the launchd job so it runs `tick` (only the job of THIS repo)
    def _reinstall(_why):
        import plistlib
        _pl = os.path.expanduser("~/Library/LaunchAgents/com.scalp.weekly-mutation.plist")
        if sys.platform != "darwin" or not os.path.exists(_pl) or "--no-install" in args:
            say("  launchd job not installed here — nothing to re-install")
            return
        with open(_pl, "rb") as _f:
            _old = plistlib.load(_f)
        if os.path.realpath(_old.get("WorkingDirectory", "")) != os.path.realpath(repo):
            say("  the installed launchd job belongs to another checkout — left alone")
            return
        _c, _pa = _old.get("StartCalendarInterval", {}), _old.get("ProgramArguments", [])
        _days = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
        _cmd = [_pa[2] if len(_pa) > 2 else sys.executable, os.path.join(repo, "scripts", "mutation", "weekly.py"),
                "install", "--day", _days[_c.get("Weekday", 6)],
                "--time", f"{_c.get('Hour', 10):02d}:{_c.get('Minute', 0):02d}"]
        for _k in ("--work", "--out"):
            if _k in _pa:
                _cmd += [_k, _pa[_pa.index(_k) + 1]]
        _r = subprocess.run(_cmd, cwd=repo, capture_output=True, text=True, timeout=120)
        say(f"  launchd job re-installed ({_why}):" if _r.returncode == 0 else "  !! re-install failed:")
        for _l in ((_r.stdout or "") + (_r.stderr or "")).strip().splitlines():
            say("    " + _l)
    _reinstall("old job back")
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
tmp = tempfile.mkdtemp(prefix="weekly_resume_")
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
    env["HOME"] = tempfile.mkdtemp(prefix="weekly_resume_home_")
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
# ── WEEKLY_RESUME_20261220: re-install the launchd job so it runs `tick` (only the job of THIS repo)
def _reinstall(_why):
    import plistlib
    _pl = os.path.expanduser("~/Library/LaunchAgents/com.scalp.weekly-mutation.plist")
    if sys.platform != "darwin" or not os.path.exists(_pl) or "--no-install" in args:
        say("  launchd job not installed here — nothing to re-install")
        return
    with open(_pl, "rb") as _f:
        _old = plistlib.load(_f)
    if os.path.realpath(_old.get("WorkingDirectory", "")) != os.path.realpath(repo):
        say("  the installed launchd job belongs to another checkout — left alone")
        return
    _c, _pa = _old.get("StartCalendarInterval", {}), _old.get("ProgramArguments", [])
    _days = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
    _cmd = [_pa[2] if len(_pa) > 2 else sys.executable, os.path.join(repo, "scripts", "mutation", "weekly.py"),
            "install", "--day", _days[_c.get("Weekday", 6)],
            "--time", f"{_c.get('Hour', 10):02d}:{_c.get('Minute', 0):02d}"]
    for _k in ("--work", "--out"):
        if _k in _pa:
            _cmd += [_k, _pa[_pa.index(_k) + 1]]
    _r = subprocess.run(_cmd, cwd=repo, capture_output=True, text=True, timeout=120)
    say(f"  launchd job re-installed ({_why}):" if _r.returncode == 0 else "  !! re-install failed:")
    for _l in ((_r.stdout or "") + (_r.stderr or "")).strip().splitlines():
        say("    " + _l)

_reinstall("runs tick now")
say(f"\n✓ {FENCE} applied ({len(written)} file(s)). Tooling only: no app change, no rebuild or restart.")
say("  weekly.py: resumable weekly run (tick), never in market hours (TD-307)")
say("  test_weekly.py: TC-MUT-0023...0029")
say("  Undo: python3 apply_weekly_resume.py --rollback")
