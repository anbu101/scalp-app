#!/usr/bin/env python3
# PERIOD_AVERAGE_20261230 - Backtest results: the average beside Max profit and Max loss is the tab's own:
# Average daily / weekly / monthly / yearly = the sum of the tab's tiles / the number of tiles.
# (PERIOD_FIGURES_20261230 showed the monthly average on all four tabs.)
# Run: python3 apply_period_average.py   Undo: --rollback   Flags: --repo PATH, --force
import os, subprocess, sys

FENCE = "PERIOD_AVERAGE_20261230"
args = sys.argv[1:]
USAGE = "usage: python3 apply_period_average.py [--rollback] [--force] [--repo PATH]"
repo = os.path.dirname(os.path.abspath(__file__))
if "--repo" in args:
    i = args.index("--repo")
    if i + 1 >= len(args): print(USAGE); sys.exit(2)
    repo = os.path.abspath(args[i + 1]); del args[i:i + 2]
if set(args) - {"--rollback", "--force"}: print(USAGE); sys.exit(2)
def die(m): print("x " + m); sys.exit(1)

EDITS = [
    ('function PeriodGrid({ data, months, unit = "periods" }) {\n',
     'function PeriodGrid({ data, unit = "periods" }) {\n'),
    ('  // ── PERIOD_FIGURES_20261230 ── best and worst tile of this tab; the average is per month on every tab\n',
     '  // ── PERIOD_FIGURES_20261230 ── best and worst tile of this tab\n'
     '  // ── PERIOD_AVERAGE_20261230 ── and the average of its own tiles: daily on Daily, weekly on Weekly, …\n'),
    ('  const avgMonth = months?.length ? months.reduce((a, m) => a + m.pnl, 0) / months.length : null;\n',
     '  const average = data.reduce((a, d) => a + d.pnl, 0) / data.length;\n'
     '  const per = { days: "daily", weeks: "weekly", months: "monthly", years: "yearly" }[unit];\n'),
    ('      {figure("Average monthly", avgMonth)}\n',
     '      {figure(`Average ${per}`, average)}\n'),
    ('<PeriodGrid data={metrics ? metrics[resultTab] : []} months={metrics?.monthly} unit=',
     '<PeriodGrid data={metrics ? metrics[resultTab] : []} unit='),
]
REL = "frontend/src/pages/Backtest.jsx"
targets = [p for p in (os.path.join(repo, REL), os.path.join(repo, "desktop/src-tauri", REL)) if os.path.exists(p)]
if os.path.join(repo, REL) not in targets: die(f"{REL} missing")
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def applied(s): return all(new in s for _, new in EDITS)
def repo_map():
    g = os.path.join(repo, "scripts", "gen_repo_map.py")
    if os.path.exists(g) and subprocess.run([sys.executable, g], cwd=repo, capture_output=True).returncode:
        print("  !! gen_repo_map.py failed - pre-commit will refresh it")

if "--rollback" in args:
    n = 0
    for p in targets:
        s = rd(p)
        if not applied(s): continue
        for old, new in reversed(EDITS): s = s.replace(new, old)   # only what was put in; later edits stay
        wr(p, s); n += 1
        if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)

plan = []
for p in targets:
    s = rd(p)
    if applied(s): continue
    if FENCE in s: die(f"{os.path.relpath(p, repo)} is half applied or edited; --rollback first")
    if "PERIOD_FIGURES_20261230" not in s: die(f"parent fence PERIOD_FIGURES_20261230 missing in {os.path.relpath(p, repo)}")
    new = s
    for old, nw in EDITS:
        if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
        new = new.replace(old, nw)
    plan.append((p, s, new))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
for p, s, new in plan:   # all checks passed above, so no file is left half done
    wr(p + ".bak-" + FENCE, s); wr(p, new)
    print("  patched", os.path.relpath(p, repo))
repo_map()
print(f"ok {FENCE} applied. Commit the changed files and this script.")
