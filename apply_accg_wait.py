#!/usr/bin/env python3
# ─────────────────────────────────────────────────────────────────────────
#  apply_accg_wait.py  —  fence ACCG_WAIT_20270101
#
#  TC-ACCG-0254 ("exit all from Telegram") failed now and then. A test only:
#  nothing of the app changes.  (TD-450, DEF-454)
#
#  Why: the test waits for the log line with Icefield's result, but took any
#  later line with "KILL IC_V4" for it. The line "exit all requested ...: KILL
#  IC_V4, TMA_V2, VET_V1" has those words too. When another strategy's result was
#  logged before that line, the test stopped waiting too early.
#
#  Now it waits for the result line itself, and its time limits leave room for
#  a busy Mac (they were 5 and 8 seconds).
#
#  Run from the repo root:   python3 apply_accg_wait.py
#  Undo:                     python3 apply_accg_wait.py --rollback
#  Idempotent. Backups: <file>.bak-ACCG_WAIT_20270101
# ─────────────────────────────────────────────────────────────────────────
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "ACCG_WAIT_20270101"
BAK = ".bak-" + FENCE
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
MANIFEST = "scripts/regression/MASTER_SUITE.md"
MASTER = "scripts/regression/master_suite.py"
SUPPORT = "backend/app/monitor/test_monitor_support.py"

PARENTS = [(SUPPORT, "ACCOUNT_GUARD_20261224"), (MASTER, "WEEKLY_TESTS_20270101")]

EDITS = [
    (SUPPORT, """KS.kill = lambda sid: (_gate.wait(5) if sid == "IC_V4" else None, _kc.append(sid),
""", """KS.kill = lambda sid: (_gate.wait(60) if sid == "IC_V4" else None, _kc.append(sid),
"""),
    (SUPPORT, """while len(_kc) < 2 and time.time() - t0 < 5:
""", """while len(_kc) < 2 and time.time() - t0 < 30:
"""),
    (SUPPORT, """while not any("KILL IC_V4" in m for m in _said[1:]) and time.time() - t0 < 8:
""", """t0 = time.time()
# ── ACCG_WAIT_20270101 ── (DEF-454) Icefield's own result: the line "exit all requested ...: KILL IC_V4, ..." may come after another one's result
while not any("KILL IC_V4 (exit all" in m for m in _said) and time.time() - t0 < 30:
"""),
]
FILES = list(dict.fromkeys(rel for rel, _, _ in EDITS))
SUITES = [SUPPORT]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
unknown = [a for i, a in enumerate(args) if a not in ("--rollback", "--repo") and not (i and args[i - 1] == "--repo")]
if unknown:
    die(f"unknown argument(s): {' '.join(unknown)}")
if "--repo" in args and args[-1] == "--repo":
    die("--repo needs a folder")
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, *MASTER.split("/"))):
    die(f"{repo} is not the scalp-app repo; run this from the repo root")
say(f"repo: {repo}\nfence: {FENCE}")


def P(rel):
    return os.path.join(repo, *rel.split("/"))


def read(rel):
    with open(P(rel), encoding="utf-8", newline="") as f:
        return f.read()


def copies(rel):
    """The desktop build copy of a file, when there is one."""
    return [b + rel[len(a):] for a, b in BUILD.items() if rel.startswith(a) and os.path.isfile(P(b + rel[len(a):]))]


ALL = FILES + [c for r in FILES for c in copies(r)] + [MANIFEST]


def rollback():
    n = 0
    for rel in ALL:
        if os.path.exists(P(rel) + BAK):
            shutil.copy2(P(rel) + BAK, P(rel))
            os.remove(P(rel) + BAK)
            n += 1
            say(f"  restored {rel}")
    return n


if "--rollback" in args:
    say(f"rolled back {rollback()} file(s)")
    sys.exit(0)

for rel, fence in PARENTS:
    if not os.path.isfile(P(rel)) or fence not in read(rel):
        die(f"{rel} lacks {fence} — pull main first")
done = [FENCE in read(r) for r in FILES]
if all(done):
    say("already applied — nothing to do")
    sys.exit(0)
if any(done):
    die("applied in part — run with --rollback first")
st = subprocess.run(["git", "status", "--porcelain", "--"] + FILES + [MANIFEST], cwd=repo, capture_output=True, text=True)
if st.returncode or st.stdout.strip():
    die("target(s) modified, or git status failed:\n" + st.stdout + st.stderr)
texts = {r: read(r) for r in FILES}
for r in FILES:
    for c in copies(r):
        if read(c) != texts[r]:
            die(f"the build copy {c} is not the same as {r}")
for rel, old, new in EDITS:
    if texts[rel].count(old) != 1:
        die(f"{rel}: anchor found {texts[rel].count(old)} times, not once: {old[:70]!r}")
    texts[rel] = texts[rel].replace(old, new)


def suite(rel):
    """One suite in its throw-away HOME."""
    home = tempfile.mkdtemp(prefix="apply_accg_wait_home_")
    try:
        env = dict(os.environ, HOME=home, TMPDIR=os.path.join(home, "tmp"))
        os.makedirs(env["TMPDIR"])
        r = subprocess.run([sys.executable, "scripts/run_suites.py", rel], cwd=repo, env=env, capture_output=True, text=True)
        return rel, r.returncode, (r.stdout + r.stderr).strip().splitlines()
    finally:
        shutil.rmtree(home, ignore_errors=True)


ok = False
try:
    for rel in ALL:
        shutil.copy2(P(rel), P(rel) + BAK)
    for rel in FILES:
        for r in [rel] + copies(rel):
            with open(P(r), "w", encoding="utf-8", newline="") as f:
                f.write(texts[rel])
            say(f"  patched {r}")
    r = subprocess.run([sys.executable, MASTER, "refresh"], cwd=repo, capture_output=True, text=True)
    say("  " + (r.stdout + r.stderr).strip())
    ok = r.returncode == 0
    if ok:
        for rel, rc, out in map(suite, SUITES):
            good = rc == 0 and any("1 passed, 0 failed, 0 not runnable" in x for x in out)
            ok = ok and good
            say(f"  {'ok    ' if good else 'FAILED'} {rel}" + ("" if good else "\n      " + "\n      ".join(out[-25:])))
finally:
    if not ok:
        say("✗ not applied — rolling back")
        rollback()
if not ok:
    sys.exit(1)
say(f"\n✓ done. Delete the {BAK} files before committing (pre-commit forbids them).")
