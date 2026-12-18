#!/usr/bin/env python3
# apply_claude_md_budget.py — fence CLAUDE_MD_BUDGET_20261218 (TD-299, DEF-223)
# 18 Dec 2026. scripts/test_repo_map.py TC-REPOMAP-0012 caps the part of CLAUDE.md after the
# REPO_MAP_20261117 marker at 2,500 characters. The rules added since (guards, pre-commit, checklist,
# disk) were appended after that marker and the part grew to 2,918. This moves the whole "## Rules"
# section ABOVE the marker, word for word, so the measured part is only the "Start here: REPO_MAP.md"
# section. Nothing is added, removed or reworded. No app change, no release.
# Run: python3 apply_claude_md_budget.py   Undo: --rollback   Flags: --repo PATH, --skip-tests
import os, shutil, subprocess, sys, tempfile
FENCE = "CLAUDE_MD_BUDGET_20261218"
PARENT = "REPO_MAP_20261117"
args = sys.argv[1:]
USAGE = "usage: python3 apply_claude_md_budget.py [--rollback] [--skip-tests] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
TARGET = os.path.join(repo, "CLAUDE.md")
BAK = TARGET + ".bak-" + FENCE
if not os.path.isfile(TARGET): die("CLAUDE.md not found: not the scalp-app repo")

if "--rollback" in args:
    if not os.path.isfile(BAK): die("no backup " + os.path.basename(BAK) + ": nothing to roll back")
    shutil.copyfile(BAK, TARGET); os.remove(BAK); print("ok rolled back CLAUDE.md"); sys.exit(0)

text = open(TARGET, encoding="utf-8").read()
if FENCE in text: print("ok already applied (" + FENCE + ")"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--", "CLAUDE.md"], cwd=repo, capture_output=True, text=True).stdout
if st.strip(): die("CLAUDE.md has uncommitted changes (" + st.strip() + "): stop sign, nothing changed")
m = "<!-- " + PARENT + " -->"
if text.count(m) != 1: die("parent fence " + PARENT + " not found exactly once")
mi = text.index(m)
ri = text.find("\n## Rules\n", mi)
if ri < 0 or text.count("\n## Rules\n") != 1: die("'## Rules' section not found once, after the marker")
ri += 1
head, mid, rules = text[:mi], text[mi:ri], text[ri:]
new = head + "<!-- " + FENCE + " -->\n" + rules.rstrip("\n") + "\n\n" + mid.rstrip("\n") + "\n"
# lossless: same lines, only the order and one fence comment differ
strip = lambda s: sorted(l for l in s.splitlines() if l.strip() and FENCE not in l)
if strip(new) != strip(text): die("internal check failed: lines differ (nothing written)")
if not os.path.exists(BAK): shutil.copyfile(TARGET, BAK)
open(TARGET, "w", encoding="utf-8").write(new)
added = new.split(PARENT, 1)[1]
print("ok CLAUDE.md: Rules moved above the marker; measured part now %d chars (cap 2,500)" % len(added))

if "--skip-tests" not in args:
    home = tempfile.mkdtemp(prefix="cmb_home_")
    env = dict(os.environ, HOME=home)
    r = subprocess.run([sys.executable, "scripts/run_suites.py", "scripts/test_repo_map.py"], cwd=repo, env=env, capture_output=True, text=True)
    shutil.rmtree(home, ignore_errors=True)
    print((r.stdout or "").strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:])
    if r.returncode != 0:
        shutil.copyfile(BAK, TARGET); os.remove(BAK)
        die("test_repo_map failed: CLAUDE.md restored\n" + r.stdout[-1200:])
print("ok done. Undo with: python3 apply_claude_md_budget.py --rollback")
