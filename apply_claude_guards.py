#!/usr/bin/env python3
# apply_claude_guards.py — fence CLAUDE_GUARDS_20261218 (parent: PUSH_ANYTIME_20261118 in CLAUDE.md)
# 18 Dec 2026 (TD-288): hard limits for Claude Code sessions in this repo, as settings rather than prompts.
#   NEW .claude/settings.json (tracked, so every clone and worktree gets it):
#     deny  Read/Edit of the broker keys, the licence and the Telegram config under ~/.scalp-app (DEF-113),
#           and any .env in the repo
#     deny  commands that throw away uncommitted work (reset --hard, clean, checkout --, restore, stash drop/clear),
#           force pushes, and deleting tags or releases (DEF-185), each also in the "rtk …" form the rtk hook writes
#     deny  Claude editing .claude/settings.json / settings.local.json itself
#     ask   deploy-scalp.command, deploy-monitor.command, scalp-update install, rm under ~/.scalp-app
#           (ask still prompts in auto mode; you approve it when you asked for the deploy)
#   CLAUDE.md gets one plain sentence saying where the limits are and why.
#   .claude/settings.local.json (yours, not tracked): broad allow rules that skip the auto-mode check are taken out:
#     python3:*, curl:*, ssh:*, nmap:*, nc:*, fdisk:*, diskutil eject:*, brew install:*, pip3 install:*,
#     the Windows-ISO open and the microsoft.com fetch. Read-only ones stay. Skipped if the file isn't there.
# No app code changes, no release. Takes effect in the next Claude Code session started at the repo root.
# Run: python3 apply_claude_guards.py   Undo: --rollback   Flags: --repo PATH, --force
import json, os, signal, subprocess, sys
FENCE = "CLAUDE_GUARDS_20261218"
PARENTS = {"CLAUDE.md": "PUSH_ANYTIME_20261118"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_claude_guards.py [--rollback] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")

# ── the rules ────────────────────────────────────────────────────────────────
SECRETS = ["~/.scalp-app/zerodha/**", "~/.scalp-app/angelone/**", "~/.scalp-app/license/**",
           "~/.scalp-app/telegram_config.json"]
GIT_DENY = ["git reset --hard*", "git reset * --hard*", "git clean *", "git checkout -- *", "git restore *",
            "git stash drop*", "git stash clear*",
            "git push --force*", "git push -f*", "git push * --force*", "git push * -f*",
            "git tag -d *", "git tag --delete *", "git push * --delete *", "git push * -d *", "git push * :*",
            "gh release delete *", "gh repo delete *", "gh repo edit *"]
ASK = ["*deploy-scalp.command*", "*deploy-monitor.command*", "*scalp-update install*", "rm *.scalp-app*"]
def bash(pats):   # the rtk PreToolUse hook rewrites many commands to "rtk <cmd>": cover both spellings
    out = []
    for p in pats:
        out.append(f"Bash({p})")
        if not p.startswith("*"): out.append(f"Bash(rtk {p})")
    return out
SETTINGS = {
    "permissions": {
        "deny": ([f"Read({s})" for s in SECRETS] + [f"Edit({s})" for s in SECRETS]
                 + ["Read(.env)", "Read(.env.*)",
                    "Edit(/.claude/settings.json)", "Edit(/.claude/settings.local.json)"]
                 + bash(GIT_DENY)),
        "ask": bash(ASK),
    }
}
NEW = {".claude/settings.json": json.dumps(SETTINGS, indent=2) + "\n"}
EDITS = {"CLAUDE.md": [(
    "- Push and release any time (PUSH_ANYTIME_20261118); installing an update in market hours is the user's call — the app's update banner warns first.\n",
    "- Push and release any time (PUSH_ANYTIME_20261118); installing an update in market hours is the user's call — the app's update banner warns first.\n"
    "- Hard limits live in `.claude/settings.json` (CLAUDE_GUARDS_20261218), because a prompt can be lost and a setting can't: "
    "the broker keys and licence under `~/.scalp-app` are never read or edited (DEF-113), commands that throw away "
    "uncommitted work or delete tags and releases are refused (DEF-185), and a deploy, a VPS install or an `rm` under "
    "`~/.scalp-app` asks first. That file changes only through an apply script.\n")]}
LOCAL = ".claude/settings.local.json"
REMOVE = ["Bash(python3:*)", "Bash(curl:*)", "Bash(ssh:*)", "Bash(nmap:*)", "Bash(nc:*)", "Bash(fdisk:*)",
          "Bash(diskutil eject:*)", "Bash(brew install:*)", "Bash(pip3 install:*)",
          'Bash(open "https://www.microsoft.com/en-us/software-download/windows10ISO")',
          "WebFetch(domain:www.microsoft.com)"]

def P(rel): return os.path.join(repo, rel)
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    g = P("scripts/gen_repo_map.py")
    if os.path.exists(g):
        r = subprocess.run([sys.executable, g], cwd=repo, capture_output=True, text=True)
        if r.returncode: print("  !! scripts/gen_repo_map.py failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
def load_local():
    try: return json.loads(rd(P(LOCAL)))
    except FileNotFoundError: return None
    except ValueError: die(f"{LOCAL} is not valid JSON - fix it first (nothing was changed)")

# ── rollback ─────────────────────────────────────────────────────────────────
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        p = P(rel)
        if os.path.exists(p) and applied(rd(p), rel):
            back = rd(p)
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
        if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for rel, body in NEW.items():
        p = P(rel)
        if not os.path.exists(p): continue
        if rd(p) != body: print("  changed since apply, left as is:", rel); continue
        os.remove(p); n += 1
    bak = P(LOCAL) + ".bak-" + FENCE
    if os.path.exists(bak):          # put back only the allow rules this script took out; later changes stay
        was = json.loads(rd(bak)).get("permissions", {}).get("allow", [])
        cur = load_local() or {}
        allow = cur.setdefault("permissions", {}).setdefault("allow", [])
        back = [r for r in REMOVE if r in was and r not in allow]
        allow.extend(back)
        wr(P(LOCAL), json.dumps(cur, indent=2) + "\n"); os.remove(bak); n += 1
        print(f"  {LOCAL}: {len(back)} allow rule(s) put back")
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)

# ── plan ─────────────────────────────────────────────────────────────────────
for _pf, _fence in PARENTS.items():
    if not os.path.exists(P(_pf)): die(f"{_pf} missing")
    if _fence not in rd(P(_pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    cur = rd(P(rel))
    if applied(cur, rel): print("  already applied:", rel); continue
    if FENCE in cur: die(f"{rel} carries {FENCE} but not this change: half applied or edited; --rollback first")
    new = cur
    for old, nw in EDITS[rel]:
        if new.count(old) != 1: die(f"{rel}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
        new = new.replace(old, nw)
    plan.append((P(rel), cur, new))
for rel, body in NEW.items():
    p = P(rel)
    if os.path.exists(p) and rd(p) == body: print("  already applied:", rel); continue
    if os.path.exists(p): die(f"{rel} exists with other content - merge by hand or move it away first")
    plan.append((p, None, body))
local = load_local()
local_new = None
if local is None:
    print(f"  {LOCAL} not here - nothing to prune")
else:
    allow = local.get("permissions", {}).get("allow", [])
    gone = [r for r in allow if r in REMOVE]
    if gone:
        local_new = json.loads(json.dumps(local))
        local_new["permissions"]["allow"] = [r for r in allow if r not in REMOVE]
        plan.append((P(LOCAL), rd(P(LOCAL)), json.dumps(local_new, indent=2) + "\n"))
    else:
        print(f"  already applied: {LOCAL} (none of the broad allow rules left)")
if not plan: print("ok already applied"); sys.exit(0)
tracked = [os.path.relpath(p, repo) for p, _, _ in plan if not p.endswith(LOCAL)]
st = subprocess.run(["git", "status", "--porcelain", "--"] + tracked, cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)

# ── write, all or nothing ────────────────────────────────────────────────────
def _term(*_): raise KeyboardInterrupt
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
try:
    for p, cur, new in plan:
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
    json.loads(rd(P(".claude/settings.json")))                      # both settings files must still parse
    if local_new is not None: json.loads(rd(P(LOCAL)))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
print(f"ok {FENCE} applied. Commit .claude/settings.json and CLAUDE.md. "
      "Start a new Claude Code session from the repo root and check the rules show under /permissions. No app release.")
