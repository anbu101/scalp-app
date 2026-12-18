#!/usr/bin/env python3
# apply_review_md.py — fence REVIEW_MD_20261218 (parent: CLAUDE_GUARDS_NOASK_20261218 in CLAUDE.md)
# 18 Dec 2026 (TD-292): REVIEW.md at the repo root tells /code-review (and Code Review on GitHub) what matters here:
# what Important means for a trading app, a file:line for every behaviour claim, the checks drawn from past
# incidents that need judgment (the checklist's [ack] items and the worst DEFs), what not to report (what
# pre-commit and the checklist already catch, build copies, generated files), and at most five Nits.
# One new file; nothing else changes. No app release.
# Run: python3 apply_review_md.py   Undo: --rollback   Flags: --repo PATH, --force
import hashlib, os, subprocess, sys
FENCE = "REVIEW_MD_20261218"
PARENTS = {"CLAUDE.md": "CLAUDE_GUARDS_NOASK_20261218"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_review_md.py [--rollback] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
BODY = '<!-- REVIEW_MD_20261218 (TD-292). Read by /code-review and Code Review from the default branch. -->\n# Review instructions\n\nScalp Terminal trades real money: strategies place NIFTY option orders on users\' own broker\naccounts (Zerodha first), unattended, during market hours (IST).\n\n## What Important means here\n\nA finding is Important when it can do any of these on a LIVE account:\n\n- place an order nobody meant, place it twice, or fail to place one a strategy needs (an exit above all)\n- leave a position open that the app no longer watches, or close one the app still thinks is open\n- let one strategy trade against another\'s position on the same account\n- make the backtest disagree with what LIVE does, because the backtests decide what ships as a default\n- read, print, log or overwrite a broker key, token or licence file\n- show an admin-only page or figure to a standard licence\n\nEverything else is Normal at most. Style, naming and refactoring are Nit.\n\n## Evidence\n\n- A claim about behaviour needs a `file:line` in this repo, not an inference from a name.\n- If a bug is one case of a pattern, say so and list the other places, so all of them get fixed.\n\n## Always check\n\n- An unreadable broker answer is never read as "no positions" or "no orders". Broker reads go through\n  `backend/app/execution/broker_truth.py`, where None means unreadable (DEF-003, DEF-005).\n- Every close carries its order id and is never dropped silently (DEF-032, DEF-034).\n- An opening order asks the account-wide guard first, so a strategy cannot buy or sell a contract another\n  strategy holds on the same account (DEF-194).\n- Strategy code reaches the executor only through its public names, never `executor._x` or its\n  `broker_manager` (DEF-207).\n- A change to a strategy\'s entry, exit, stop, target or strike logic under `backend/app/engine/` has the same\n  change in that strategy\'s backtest runner (REPO_MAP.md names it), or says why not.\n- A strategy never imports another strategy\'s package; any strategy can be licensed alone.\n- Time comparisons use one unit on both sides (minute of day vs epoch, seconds vs ms, IST vs UTC), and a test\n  uses a real clock value, not a toy integer.\n- A CRITICAL alert fires only once the condition is confirmed, not on the first look (DEF-030, DEF-036).\n- A LIVE/PAPER mode change in Settings takes effect without a restart (DEF-102).\n- Tests and apply scripts never touch the real `~/.scalp-app`: they run with a throw-away HOME (DEF-094, DEF-113).\n- A release or deploy script never deletes a tag or a release it has not proved its own (DEF-185).\n\n## Do not report\n\n- What pre-commit and the reliability checklist already check: ruff errors, dual-tree parity, backup files,\n  REPO_MAP.md / MASTER_SUITE.md freshness, and the checklist\'s `[auto]` items.\n- Generated or copied files: `desktop/src-tauri/backend/` and `desktop/src-tauri/frontend/` (build copies of\n  `backend/` and `frontend/`), `REPO_MAP.md`, `scripts/regression/MASTER_SUITE.md`, `*.bak-*`, lockfiles, `backend/venv/`,\n  `.claude/skills/` (vendored).\n- That a change ships as one `apply_*.py` or that a file carries a dated fence: both are the house rule.\n- Research and Bible-builder scripts outside `backend/`, `frontend/`, `license_server/` and `monitor_server/`:\n  report only if near-certain and severe.\n\n## Cap the nits\n\nReport at most five Nits per review.\n'
SHA = "60746c12d73e8df2deacabe008ba7320d53a15f0e756cf1d37bc2ba4f16c1960"
if hashlib.sha256(BODY.encode()).hexdigest() != SHA: die("payload checksum mismatch: the script was altered")
REL = "REVIEW.md"
p = os.path.join(repo, REL)
def rd(x): return open(x, encoding="utf-8").read()
def repo_map():
    g = os.path.join(repo, "scripts", "gen_repo_map.py")
    if os.path.exists(g):
        r = subprocess.run([sys.executable, g], cwd=repo, capture_output=True, text=True)
        if r.returncode: print("  !! scripts/gen_repo_map.py failed - pre-commit will refresh it")
if "--rollback" in args:
    if not os.path.exists(p): print("rolled back 0 file(s)"); sys.exit(0)
    if rd(p) != BODY: die(f"{REL} changed since apply, left as is")
    os.remove(p); repo_map(); print("rolled back 1 file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
if os.path.exists(p):
    if rd(p) == BODY: print("ok already applied"); sys.exit(0)
    die(f"{REL} exists with other content - merge by hand or move it away first")
st = subprocess.run(["git", "status", "--porcelain", "--", REL], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
try:
    open(p, "w", encoding="utf-8").write(BODY)
    print("  wrote", REL)
except BaseException as e:
    if os.path.exists(p): os.remove(p)
    die(f"write failed {e!r} - restored")
repo_map()
print(f"ok {FENCE} applied. Commit REVIEW.md. /code-review reads it from the default branch, so it counts once it is on main. No app release.")
