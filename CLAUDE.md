# Scalp Terminal — notes for Claude

## QA Register (keep it current, every time)

The QA Register is the Sheets artifact "Scalp Terminal — QA Register":
https://claude.ai/artifact/MADnNBvTA3C74Y34wPH55i (tabs: Test Cases, Defects, To-Do).

In the same piece of work, without being asked, update it whenever you:

- **add or change a test**: one row per test case on **Test Cases**, in plain English
  with the expected result. IDs are `TC-<AREA>-<NNNN>`. A new case takes the next number
  in its area, and existing IDs never change.
- **find or fix a defect**: one row on **Defects** with columns Defect ID (`DEF-NNN`),
  description, date/time found, app version where it occurred, machine
  (Anbu / Dhivakar / Others), fixed date, fixed-in version, Test Case IDs added,
  Test Case IDs tested.
- **plan or make a change, a feature or a fix**: a row on **To-Do** (`TD-NNN`), with its
  status moved along as the work goes.

The project doc `claude/qa-register-extract-tests.py` lists every test case found in the
code. Use it to check the Test Cases tab against the code.

If the Sheet cannot be reached in a session (no Claude Docs connector), say so in that
session, and list the rows that still need adding.

<!-- CLAUDE_MD_BUDGET_20261218 -->
## UI standard (mandatory)

Every new or changed screen follows `docs/UI_STANDARD.md`: app, phone, car, Fleet Monitor website, iPhone widget, and
every new strategy (UI_STANDARD_20261225, Anbu's mandate of 25 Dec 2026). Read it before any UI work. Use the shared parts
in `frontend/src/components/kit/`, look at the page at 1440, 1100 and 390 px as admin and as standard user, and never go
around the `ui-standard` commit hook (no `SKIP=`, no `--no-verify`): a line that needs an exception says why (`ui-ok: <reason>`).

## Rules

- Every change ships as ONE self-contained, idempotent `apply_<name>.py`: dated fence `NAME_YYYYMMDD`, `.bak-<FENCE>` backups, `--rollback`. Deliver the script alone ("run only the script").
- Dual tree: edit `backend/` and `frontend/`; the script also writes the `desktop/src-tauri/` build copies when they exist.
- `git status` on every target before patching (an `M` is a stop sign); assert the parent fence.
- Read the latest `main`, never a file rebuilt from memory.
- Push and release any time (PUSH_ANYTIME_20261118); installing an update in market hours is the user's call — the app's update banner warns first.
- Hard limits live in `.claude/settings.json` (CLAUDE_GUARDS_20261218), because a prompt can be lost and a setting can't: the broker keys and licence under `~/.scalp-app` are never read or edited (DEF-113), commands that throw away uncommitted work or delete tags and releases are refused (DEF-185), and an `rm` under `~/.scalp-app` asks first. Applying a script, committing, pushing and releasing need only Anbu's request or yes in the conversation, not a prompt per command, so no ask rule covers them (CLAUDE_GUARDS_NOASK_20261218). That file changes only through an apply script.

<!-- PRECOMMIT_20261117 -->
- Commits run pre-commit (ruff errors, dual-tree parity, no backup files, REPO_MAP refresh); nothing runs on push.

<!-- RELIABILITY_GATE_20261118 -->
- Commit-msg hook `reliability-checklist`: runs only the checklist items (scripts/checklist/items.py, read from HEAD) that the staged diff triggers, and stamps `Checklist: …` on the commit. Mode in scripts/checklist/MODE (`observe` = never blocks). `--list`, `--report`, `--worktree`, `--range A..B`.
- Claude: before delivering an apply script, apply it on a clean clone and run `python3 scripts/hooks/reliability_checklist.py --worktree`; fix every `fail`, and name each `needs-ack` item and why it is fine in the delivery note.
- A missed bug becomes an item: trigger readable from a diff + check + incidents, with a test in scripts/test_reliability_checklist.py.

<!-- DISK_HYGIENE_20261212 -->
- Disk: a test run removes its own temp files (`backend/app/__init__.py` guard; `run_suites.py` points TMPDIR at its throw-away HOME and sweeps stale leftovers first). `python3 scripts/disk_cleanup.py` lists what the project left on the disk; `--yes` removes it, `--build` also the regenerable build output. Every suite still gets its temp folders from `tempfile` (never a fixed path), so the guard covers it.

<!-- REPO_MAP_20261117 -->
## Start here: REPO_MAP.md

Open `REPO_MAP.md` first. Per strategy (by codename) it names the engine, backtest runner, defaults / Settings / Backtest-form line ranges, panel and test suites, plus the dual tree, shared modules and fences. After adding or moving files run `python3 scripts/gen_repo_map.py` (`--check` says if it is stale). Tests: `python3 scripts/run_suites.py PATH` (failures + summary only).
