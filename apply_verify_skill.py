#!/usr/bin/env python3
# apply_verify_skill.py — fence VERIFY_SKILL_20261218 (parent: CLAUDE_GUARDS_NOASK_20261218 in CLAUDE.md)
# 18 Dec 2026 (TD-293): a project skill at .claude/skills/verify/SKILL.md that says how to check a change here
# by really running it: which suites for which folders (through scripts/run_suites.py, throw-away HOME), the
# frontend build and the UI suites (never while the app is running), an apply script on a scratch clone, and
# how to show a check can fail. It also names what must never be done: start the backend from source with the
# real HOME, send anything but a GET to :47321, run a test with the real HOME.
# Claude Code runs a project skill named "verify" before each commit that is not docs or tests only, and it
# replaces the built-in /verify. One new file; nothing else changes. No app release.
# Run: python3 apply_verify_skill.py   Undo: --rollback   Flags: --repo PATH, --force
import hashlib, os, sys
FENCE = "VERIFY_SKILL_20261218"
PARENTS = {"CLAUDE.md": "CLAUDE_GUARDS_NOASK_20261218"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_verify_skill.py [--rollback] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
BODY = '---\nname: verify\ndescription: Check a change to Scalp Terminal by really running the part that changed - the suites through scripts/run_suites.py, the built frontend against the fake-data UI server, an apply script on a scratch clone. Use before a commit, before delivering an apply script, and when asked to verify, check or confirm that a change works.\n---\n\n# verify — check a change by running it\n\n<!-- fence: VERIFY_SKILL_20261218 (TD-293) -->\n\nScale the check to the change. A docs-only change needs nothing run. Most code changes are\nchecked in under a minute with the commands below. Timings are from Anbu\'s Mac, 18 Dec 2026.\n\n## Never, because these reach real money or real keys\n\n- **Never start the backend from source** (`python backend/main.py`, `uvicorn app.api_server…`)\n  with the real HOME. It opens `~/.scalp-app`, the real broker session and the scheduler, and can\n  start LIVE engines.\n- **Never send anything but a GET to `:47321`.** On this Mac that port is the installed app\'s\n  backend, often trading LIVE. It also runs the last release, not the source, so it cannot show\n  an uncommitted change anyway.\n- **Never run a test with the real HOME.** Run every suite through `scripts/run_suites.py`, which\n  gives each one a throw-away HOME (DEF-094 and DEF-113 replaced the Zerodha key).\n- **The frontend always calls `<host>:47321`** (`frontend/src/api/base.js`). So the dev server\n  (`frontend-dev` in `.claude/launch.json`, port 3000) and any preview of the built frontend show\n  the real app\'s data. Look only; click nothing that saves.\n\n## What to run, by what changed\n\n| Changed | Run | Time |\n| --- | --- | --- |\n| `backend/app/engine/`, `execution/`, exit / reconciliation / store code | the `test_*.py` beside the file, then the fleet trio: `python3 scripts/run_suites.py E/test_fleet_adversarial.py E/test_fleet_live.py E/test_safety_layers.py` | 11 s |\n| a strategy\'s entry, exit, stop, target or strike logic | the row above, plus that strategy\'s backtest suites (REPO_MAP.md names both folders) and `python3 scripts/run_suites.py backend/app/parity` | 33 s |\n| a backtest runner or a default | `python3 scripts/run_suites.py B/<strategy>`; a study figure counts only once the app\'s own runner reproduces it in a clean clone | about 1 min |\n| `api/`, `jobs/`, `risk/`, `trust/`, `license/`, other backend folders | `python3 scripts/run_suites.py backend/app/<folder>` | |\n| anything a release will carry | `python3 scripts/run_suites.py backend/app/execution/test_execution_router_contract.py` | 1 s |\n| `frontend/src/` | `cd frontend && CI=false npm run build`, then the UI steps below | 14 s |\n| `monitor_server/`, `license_server/` | `python3 scripts/run_suites.py monitor_server` (or `license_server`) | 14 s, 8 s |\n| `scripts/hooks/`, `scripts/checklist/` | `python3 scripts/run_suites.py scripts/test_precommit_hooks.py scripts/test_reliability_checklist.py` | 24 s |\n| an `apply_*.py` | the scratch-clone steps below | |\n\n`run_suites.py` prints failures and one summary line, such as\n`3 passed, 0 failed, 0 not runnable here — 3 suites`. "Not runnable here" means a package is\nmissing on this machine (on Anbu\'s Mac, `backend/app/parity/test_parity.py` lacks `jwt`). It is\nnot a pass: say which suites did not run.\n\n## UI changes\n\n1. Is the app running? `lsof -nP -iTCP:47321 -sTCP:LISTEN`\n2. **App running:** stop after the build. The UI suites serve on 47321 and refuse to start\n   (`UITEST_PORT_GUARD`); on 20 Nov, before that guard, they took over the live app\'s window in\n   market hours. Report "built, not exercised in a browser: the app is running". Do not quit the\n   app yourself, and do not ask Anbu to quit it between 09:15 and 15:30 IST on a trading day.\n3. **App closed:** run the suite for the page, from `frontend/`:\n   `CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" PYTHONPATH=../backend python3 uitest/test_ui_<name>.py`\n   (`frontend/uitest/README.md` lists them). The suites serve `frontend/build`, so build first;\n   `desktop/build-scalp.sh` does not update that folder.\n4. A layout change (a size, grid or position value) is checked in a real browser at two widths,\n   with a screenshot (checklist CL-09). `uitest/shot_calm.py <folder>` takes the Dashboard scenes.\n\n## An apply script\n\nRun it only on a scratch clone, never to see what a flag does: some older `apply_*.py` apply on\nany unknown flag, `--help` included.\n\n```\nS=<scratchpad>/clone && git clone -q "$(git rev-parse --show-toplevel)" $S && cp apply_<name>.py $S/ && cd $S\npython3 apply_<name>.py --bogus     # must change nothing and exit 2\npython3 apply_<name>.py             # applies, runs its suites\npython3 apply_<name>.py             # second run: "already applied"\ngit add -A && python3 scripts/hooks/reliability_checklist.py --worktree\ngit reset -q && python3 apply_<name>.py --rollback && git status --porcelain   # only the script left\n```\n\nFix every checklist `fail`. Name each `needs-ack` item and why it is fine in the delivery note.\n\n## Show that the check can fail\n\nA check that cannot fail proves nothing. For a fix, show the new test failing without the change\n(roll back in the scratch clone, run the suite, apply, run it again) and quote both summary\nlines. For a guard or a limit, feed it one input it must refuse.\n\n## Report\n\n- The commands run and their summary lines, word for word.\n- What was not verified and why (app running, no data in the window, a package missing).\n- New or changed tests go on the QA Register\'s Test Cases tab in the same piece of work (CLAUDE.md).\n'
SHA = "bc891f9343b00379ee7e8710925d459221f759641da51c8b98673a88502da461"
if hashlib.sha256(BODY.encode()).hexdigest() != SHA: die("payload checksum mismatch: the script was altered")
REL = ".claude/skills/verify/SKILL.md"
p = os.path.join(repo, REL)
def rd(x): return open(x, encoding="utf-8").read()
if "--rollback" in args:
    if not os.path.exists(p): print("rolled back 0 file(s)"); sys.exit(0)
    if rd(p) != BODY: die(f"{REL} changed since apply, left as is")
    os.remove(p)
    if not os.listdir(os.path.dirname(p)): os.rmdir(os.path.dirname(p))
    print("rolled back 1 file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
if os.path.exists(p):
    if rd(p) == BODY: print("ok already applied"); sys.exit(0)
    die(f"{REL} exists with other content - merge by hand or move it away first")
# The one target is a new file: the lines above stop if it already exists with other content, so there is no
# tracked file whose uncommitted edits (git status) could be overwritten. No test suite is run.
made = not os.path.isdir(os.path.dirname(p))
try:
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(BODY)
    print("  wrote", REL)
except BaseException as e:
    if os.path.exists(p): os.remove(p)
    if made and os.path.isdir(os.path.dirname(p)) and not os.listdir(os.path.dirname(p)): os.rmdir(os.path.dirname(p))
    die(f"write failed {e!r} - restored")
print(f"ok {FENCE} applied. Commit .claude/skills/verify/SKILL.md. New Claude Code sessions list the skill as verify. No app release.")
