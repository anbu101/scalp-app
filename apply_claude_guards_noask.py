#!/usr/bin/env python3
# apply_claude_guards_noask.py — fence CLAUDE_GUARDS_NOASK_20261218 (parent: CLAUDE_GUARDS_20261218)
# 18 Dec 2026 (TD-291): an "ask" rule prompts in auto mode even after Anbu has said yes in the conversation,
# so a release asked for in chat still stopped on deploy-scalp.command. Anbu (18 Dec): applying scripts,
# committing, pushing and releasing need only his yes in the conversation, not a prompt for each command.
#   .claude/settings.json: the ask rules for deploy-scalp.command, deploy-monitor.command and scalp-update install
#     go. Auto mode still checks those commands and lets them run when Anbu asked for them or said yes.
#     The ask rule for rm under ~/.scalp-app stays (it isn't part of applying, committing or releasing).
#     Every deny rule stays.
#   CLAUDE.md: the guards sentence says the same.
# Run: python3 apply_claude_guards_noask.py   Undo: --rollback   Flags: --repo PATH, --force
import json, os, signal, subprocess, sys
FENCE = "CLAUDE_GUARDS_NOASK_20261218"
PARENTS = {"CLAUDE.md": "CLAUDE_GUARDS_20261218"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_claude_guards_noask.py [--rollback] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
EDITS = {
    ".claude/settings.json": [(
        '    "ask": [\n'
        '      "Bash(*deploy-scalp.command*)",\n'
        '      "Bash(*deploy-monitor.command*)",\n'
        '      "Bash(*scalp-update install*)",\n'
        '      "Bash(rm *.scalp-app*)",\n',
        '    "ask": [\n'
        '      "Bash(rm *.scalp-app*)",\n')],
    "CLAUDE.md": [(
        "and a deploy, a VPS install or an `rm` under `~/.scalp-app` asks first. That file changes only through an apply script.\n",
        "and an `rm` under `~/.scalp-app` asks first. Applying a script, committing, pushing and releasing need only "
        "Anbu's request or yes in the conversation, not a prompt per command, so no ask rule covers them "
        "(CLAUDE_GUARDS_NOASK_20261218). That file changes only through an apply script.\n")],
}
def P(rel): return os.path.join(repo, rel)
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def applied(cur, rel): return all(nw in cur and (old not in cur) for old, nw in EDITS[rel])
def repo_map():
    g = P("scripts/gen_repo_map.py")
    if os.path.exists(g):
        r = subprocess.run([sys.executable, g], cwd=repo, capture_output=True, text=True)
        if r.returncode: print("  !! scripts/gen_repo_map.py failed - pre-commit will refresh it")
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        p = P(rel)
        if os.path.exists(p) and applied(rd(p), rel):
            back = rd(p)
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old, 1)
            wr(p, back); n += 1
        if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    json.loads(rd(P(".claude/settings.json")))
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(P(_pf)): die(f"{_pf} missing")
    if _fence not in rd(P(_pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    if not os.path.exists(P(rel)): die(f"{rel} missing")
    cur = rd(P(rel))
    if applied(cur, rel): print("  already applied:", rel); continue
    new = cur
    for old, nw in EDITS[rel]:
        if new.count(old) != 1: die(f"{rel}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
        new = new.replace(old, nw)
    plan.append((P(rel), cur, new))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan],
                    cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt
signal.signal(signal.SIGTERM, _term)
done = []
try:
    for p, cur, new in plan:
        wr(p + ".bak-" + FENCE, cur); done.append((p, cur)); wr(p, new)
        print("  patched", os.path.relpath(p, repo))
    json.loads(rd(P(".claude/settings.json")))
except BaseException as e:
    for p, cur in reversed(done):
        wr(p, cur)
        if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    die(f"write failed {e!r} - restored")
repo_map()
print(f"ok {FENCE} applied. Commit .claude/settings.json and CLAUDE.md. Takes effect at once in open sessions. No app release.")
