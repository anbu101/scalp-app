---
name: verify
description: Check a change to Scalp Terminal by really running the part that changed - the suites through scripts/run_suites.py, the built frontend against the fake-data UI server, an apply script on a scratch clone. Use before a commit, before delivering an apply script, and when asked to verify, check or confirm that a change works.
---

# verify — check a change by running it

<!-- fence: VERIFY_SKILL_20261218 (TD-293) -->

Scale the check to the change. A docs-only change needs nothing run. Most code changes are
checked in under a minute with the commands below. Timings are from Anbu's Mac, 18 Dec 2026.

## Never, because these reach real money or real keys

- **Never start the backend from source** (`python backend/main.py`, `uvicorn app.api_server…`)
  with the real HOME. It opens `~/.scalp-app`, the real broker session and the scheduler, and can
  start LIVE engines.
- **Never send anything but a GET to `:47321`.** On this Mac that port is the installed app's
  backend, often trading LIVE. It also runs the last release, not the source, so it cannot show
  an uncommitted change anyway.
- **Never run a test with the real HOME.** Run every suite through `scripts/run_suites.py`, which
  gives each one a throw-away HOME (DEF-094 and DEF-113 replaced the Zerodha key).
- **The frontend always calls `<host>:47321`** (`frontend/src/api/base.js`). So the dev server
  (`frontend-dev` in `.claude/launch.json`, port 3000) and any preview of the built frontend show
  the real app's data. Look only; click nothing that saves.

## What to run, by what changed

| Changed | Run | Time |
| --- | --- | --- |
| `backend/app/engine/`, `execution/`, exit / reconciliation / store code | the `test_*.py` beside the file, then the fleet trio: `python3 scripts/run_suites.py E/test_fleet_adversarial.py E/test_fleet_live.py E/test_safety_layers.py` | 11 s |
| a strategy's entry, exit, stop, target or strike logic | the row above, plus that strategy's backtest suites (REPO_MAP.md names both folders) and `python3 scripts/run_suites.py backend/app/parity` | 33 s |
| a backtest runner or a default | `python3 scripts/run_suites.py B/<strategy>`; a study figure counts only once the app's own runner reproduces it in a clean clone | about 1 min |
| `api/`, `jobs/`, `risk/`, `trust/`, `license/`, other backend folders | `python3 scripts/run_suites.py backend/app/<folder>` | |
| anything a release will carry | `python3 scripts/run_suites.py backend/app/execution/test_execution_router_contract.py` | 1 s |
| `frontend/src/` | `cd frontend && CI=false npm run build`, then the UI steps below | 14 s |
| `monitor_server/`, `license_server/` | `python3 scripts/run_suites.py monitor_server` (or `license_server`) | 14 s, 8 s |
| `scripts/hooks/`, `scripts/checklist/` | `python3 scripts/run_suites.py scripts/test_precommit_hooks.py scripts/test_reliability_checklist.py` | 24 s |
| an `apply_*.py` | the scratch-clone steps below | |

`run_suites.py` prints failures and one summary line, such as
`3 passed, 0 failed, 0 not runnable here — 3 suites`. "Not runnable here" means a package is
missing on this machine (on Anbu's Mac, `backend/app/parity/test_parity.py` lacks `jwt`). It is
not a pass: say which suites did not run.

## UI changes

1. Is the app running? `lsof -nP -iTCP:47321 -sTCP:LISTEN`
2. **App running:** stop after the build. The UI suites serve on 47321 and refuse to start
   (`UITEST_PORT_GUARD`); on 20 Nov, before that guard, they took over the live app's window in
   market hours. Report "built, not exercised in a browser: the app is running". Do not quit the
   app yourself, and do not ask Anbu to quit it between 09:15 and 15:30 IST on a trading day.
3. **App closed:** run the suite for the page, from `frontend/`:
   `CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" PYTHONPATH=../backend python3 uitest/test_ui_<name>.py`
   (`frontend/uitest/README.md` lists them). The suites serve `frontend/build`, so build first;
   `desktop/build-scalp.sh` does not update that folder.
4. A layout change (a size, grid or position value) is checked in a real browser at two widths,
   with a screenshot (checklist CL-09). `uitest/shot_calm.py <folder>` takes the Dashboard scenes.

## An apply script

Run it only on a scratch clone, never to see what a flag does: some older `apply_*.py` apply on
any unknown flag, `--help` included.

```
S=<scratchpad>/clone && git clone -q "$(git rev-parse --show-toplevel)" $S && cp apply_<name>.py $S/ && cd $S
python3 apply_<name>.py --bogus     # must change nothing and exit 2
python3 apply_<name>.py             # applies, runs its suites
python3 apply_<name>.py             # second run: "already applied"
git add -A && python3 scripts/hooks/reliability_checklist.py --worktree
git reset -q && python3 apply_<name>.py --rollback && git status --porcelain   # only the script left
```

Fix every checklist `fail`. Name each `needs-ack` item and why it is fine in the delivery note.

## Show that the check can fail

A check that cannot fail proves nothing. For a fix, show the new test failing without the change
(roll back in the scratch clone, run the suite, apply, run it again) and quote both summary
lines. For a guard or a limit, feed it one input it must refuse.

## Report

- The commands run and their summary lines, word for word.
- What was not verified and why (app running, no data in the window, a package missing).
- New or changed tests go on the QA Register's Test Cases tab in the same piece of work (CLAUDE.md).
