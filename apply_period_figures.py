#!/usr/bin/env python3
# PERIOD_FIGURES_20261230 - Backtest results, tabs Daily / Weekly / Monthly / Yearly: the line with the green
# and red count also shows Max profit, Max loss (best and worst day, week, month or year of that tab) and
# Average monthly (net of all months with trades / those months; a trade counts in the month it was bought).
# Run: python3 apply_period_figures.py   Undo: --rollback   Flags: --repo PATH, --force
import os, subprocess, sys

FENCE = "PERIOD_FIGURES_20261230"
args = sys.argv[1:]
USAGE = "usage: python3 apply_period_figures.py [--rollback] [--force] [--repo PATH]"
repo = os.path.dirname(os.path.abspath(__file__))
if "--repo" in args:
    i = args.index("--repo")
    if i + 1 >= len(args): print(USAGE); sys.exit(2)
    repo = os.path.abspath(args[i + 1]); del args[i:i + 2]
if set(args) - {"--rollback", "--force"}: print(USAGE); sys.exit(2)
def die(m): print("x " + m); sys.exit(1)

EDITS = [
    ('function PeriodGrid({ data, unit = "periods" }) {\n',
     'function PeriodGrid({ data, months, unit = "periods" }) {\n'),
    ('  const reds = data.length - greens;\n  return (\n',
     '  const reds = data.length - greens;\n'
     '  // ── PERIOD_FIGURES_20261230 ── best and worst tile of this tab; the average is per month on every tab\n'
     '  const best = Math.max(...data.map((d) => d.pnl)), worst = Math.min(...data.map((d) => d.pnl));\n'
     '  const avgMonth = months?.length ? months.reduce((a, m) => a + m.pnl, 0) / months.length : null;\n'
     '  const figure = (label, v) => (\n'
     '    <span style={{ whiteSpace: "nowrap" }}>{label} <span style={{ fontWeight: 700 }}>{v == null ? "—" : <Money v={v} />}</span></span>\n'
     '  );\n'
     '  return (\n'),
    ('    <div style={{ fontSize: 12, marginBottom: 12, color: colors.text.secondary }}>\n'
     '      <span style={{ fontWeight: 700, color: colors.profit }}>{greens}/{data.length}</span> are green {unit}\n',
     '    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: 24, rowGap: 6, fontSize: 12, marginBottom: 12, color: colors.text.secondary }}>\n'
     '      <span>\n'
     '      <span style={{ fontWeight: 700, color: colors.profit }}>{greens}/{data.length}</span> are green {unit}\n'),
    ('      <span style={{ color: colors.text.muted }}> · {((100 * greens) / data.length).toFixed(0)}% green</span>\n'
     '    </div>\n',
     '      <span style={{ color: colors.text.muted }}> · {((100 * greens) / data.length).toFixed(0)}% green</span>\n'
     '      </span>\n'
     '      {figure("Max profit", best > 0 ? best : null)}\n'
     '      {figure("Max loss", worst < 0 ? worst : null)}\n'
     '      {figure("Average monthly", avgMonth)}\n'
     '    </div>\n'),
    ('<PeriodGrid data={metrics ? metrics[resultTab] : []} unit=',
     '<PeriodGrid data={metrics ? metrics[resultTab] : []} months={metrics?.monthly} unit='),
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
    if "UI_ONE_LOOK_20261225" not in s: die(f"parent fence UI_ONE_LOOK_20261225 missing in {os.path.relpath(p, repo)}")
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
