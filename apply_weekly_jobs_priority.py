#!/usr/bin/env python3
# =====================================================================
#  apply_weekly_jobs_priority.py  —  fence WEEKLY_JOBS_PRIORITY_20261206
#
#  DEF-129 / TD-148 : the Friday Master Test Suite timed out on two heavy suites.
#  DEF-132 / TD-151 : the Saturday mutation run scored 1 of 5 modules.
#
#  Both launch jobs ran as launchd ProcessType "Background", which keeps them on
#  the slow efficiency cores of an Apple-silicon Mac (suites run 6-7x slower; the
#  same suite is ~10 s at normal priority). Mutation's per-suite limit was
#  max(60 s, 10 x preflight), so test_instance_guard.py (4.5-5 s preflight) was
#  killed at 60 s in mutmut's stats pass and mutmut stopped.
#
#   scripts/regression/schedule.py     ProcessType Background -> Standard (Nice 5 + LowPriorityIO kept)
#   scripts/mutation/weekly.py         same
#   scripts/mutation/mut_shim_suites.py  per-suite floor 60 s -> 180 s (both calls + comment)
#   scripts/mutation/mutmut_run.py     sweep_age_s uses the same floor
#   scripts/mutation/test_weekly.py    TC-MUT-0021 expects Standard
#
#  Run ONLY this script:   cd ~/dev/scalp-app && python3 apply_weekly_jobs_priority.py
#  Options: --repo PATH  --allow-dirty  --rollback
#  After it: re-install both launch jobs (the installed plists still say Background):
#     python3 scripts/regression/schedule.py install
#     python3 scripts/mutation/weekly.py install
#     (use the same --day/--time/--out/--work as before; --print shows the plist first)
# =====================================================================
import os, shutil, subprocess, sys, tempfile

FENCE = "WEEKLY_JOBS_PRIORITY_20261206"

EDITS = [
    ("scripts/regression/schedule.py",
     '        "ProcessType": "Background",\n',
     '        "ProcessType": "Standard",     # WEEKLY_JOBS_PRIORITY_20261206: Background = efficiency cores, 6-7x slower (DEF-129)\n'),
    ("scripts/mutation/weekly.py",
     '        "ProcessType": "Background",\n',
     '        "ProcessType": "Standard",     # WEEKLY_JOBS_PRIORITY_20261206: Background = efficiency cores, 6-7x slower (DEF-132)\n'),
    ("scripts/mutation/test_weekly.py",
     '"at background priority, logging to <out>/launchd.log"',
     '"at normal CPU priority (Nice 5, not Background), logging to <out>/launchd.log"'),
    ("scripts/mutation/test_weekly.py",
     'pl["ProcessType"] == "Background"',
     'pl["ProcessType"] == "Standard" and pl["Nice"] == 5 and pl["LowPriorityIO"] is True'),
    ("scripts/mutation/mut_shim_suites.py",
     "# and is killed after max(60 s, 10 × its clean run time)",
     "# and is killed after max(180 s, 10 × its clean run time) [WEEKLY_JOBS_PRIORITY_20261206: was 60 s]"),
    ("scripts/mutation/mut_shim_suites.py",
     "    rc = run_suite(rel, kind, limit_s=max(60.0, 10.0 * secs))\n    if rc",
     "    rc = run_suite(rel, kind, limit_s=max(180.0, 10.0 * secs))\n    if rc"),
    ("scripts/mutation/mut_shim_suites.py",
     "        rc = run_suite(rel, kind, limit_s=max(60.0, 10.0 * secs))\n    assert",
     "        rc = run_suite(rel, kind, limit_s=max(180.0, 10.0 * secs))\n    assert"),
    ("scripts/mutation/mutmut_run.py",
     "(max(60, 10 x its preflight time))",
     "(max(180, 10 x its preflight time))"),
    ("scripts/mutation/mutmut_run.py",
     "[max(60.0, 10.0 * x) + 120.0 for x in secs]",
     "[max(180.0, 10.0 * x) + 120.0 for x in secs]"),
]


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isfile(os.path.join(repo, "scripts/regression/schedule.py")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isfile(os.path.join(alt, "scripts/regression/schedule.py")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")
files = sorted({e[0] for e in EDITS})
GEN = "scripts/regression/MASTER_SUITE.md"      # generated: lists TC-MUT-0021's wording
P = lambda rel: os.path.join(repo, rel)

if "--rollback" in args:
    n = 0
    for rel in files + [GEN]:
        b = P(rel) + ".bak-" + FENCE
        if os.path.exists(b):
            shutil.copy2(b, P(rel))
            os.remove(b)
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

text = {rel: open(P(rel), encoding="utf-8").read() for rel in files}
if all(os.path.exists(P(rel) + ".bak-" + FENCE) for rel in files):
    say("✓ already applied — nothing to do")
    sys.exit(0)

new = dict(text)
for rel, old, rep in EDITS:
    if new[rel].count(old) != 1:
        die(f"{rel}: expected text not found exactly once (changed since 9fc4f311?):\n    {old.strip()[:90]}")
    new[rel] = new[rel].replace(old, rep)

if "--allow-dirty" not in args:
    try:
        st = subprocess.run(["git", "status", "--porcelain", "--", *files], cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        if any(l[:2].strip() and not l.startswith("??") for l in st.splitlines()):
            die("uncommitted changes on a target file (re-run with --allow-dirty to override):\n" + st)
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

for rel in files:
    shutil.copy2(P(rel), P(rel) + ".bak-" + FENCE)
    with open(P(rel), "w", encoding="utf-8", newline="\n") as f:
        f.write(new[rel])
if os.path.exists(P(GEN)):
    shutil.copy2(P(GEN), P(GEN) + ".bak-" + FENCE)
    env = dict(os.environ)
    env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")      # DEF-113: nothing here ever sees the real HOME (CL-22)
    r = subprocess.run([sys.executable, P("scripts/regression/master_suite.py"), "refresh"], cwd=repo,
                       capture_output=True, text=True, timeout=300, env=env)
    say("  " + ((r.stdout + r.stderr).strip().splitlines() or ["MASTER_SUITE.md refreshed"])[-1])
say(f"\n✓ {FENCE} applied ({len(files)} files + MASTER_SUITE.md).")
say("  Next: re-install both launch jobs so the plists in ~/Library/LaunchAgents pick it up:")
say("    python3 scripts/regression/schedule.py install")
say("    python3 scripts/mutation/weekly.py install")
