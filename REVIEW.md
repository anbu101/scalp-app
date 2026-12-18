<!-- REVIEW_MD_20261218 (TD-292). Read by /code-review and Code Review from the default branch. -->
# Review instructions

Scalp Terminal trades real money: strategies place NIFTY option orders on users' own broker
accounts (Zerodha first), unattended, during market hours (IST).

## What Important means here

A finding is Important when it can do any of these on a LIVE account:

- place an order nobody meant, place it twice, or fail to place one a strategy needs (an exit above all)
- leave a position open that the app no longer watches, or close one the app still thinks is open
- let one strategy trade against another's position on the same account
- make the backtest disagree with what LIVE does, because the backtests decide what ships as a default
- read, print, log or overwrite a broker key, token or licence file
- show an admin-only page or figure to a standard licence

Everything else is Normal at most. Style, naming and refactoring are Nit.

## Evidence

- A claim about behaviour needs a `file:line` in this repo, not an inference from a name.
- If a bug is one case of a pattern, say so and list the other places, so all of them get fixed.

## Always check

- An unreadable broker answer is never read as "no positions" or "no orders". Broker reads go through
  `backend/app/execution/broker_truth.py`, where None means unreadable (DEF-003, DEF-005).
- Every close carries its order id and is never dropped silently (DEF-032, DEF-034).
- An opening order asks the account-wide guard first, so a strategy cannot buy or sell a contract another
  strategy holds on the same account (DEF-194).
- Strategy code reaches the executor only through its public names, never `executor._x` or its
  `broker_manager` (DEF-207).
- A change to a strategy's entry, exit, stop, target or strike logic under `backend/app/engine/` has the same
  change in that strategy's backtest runner (REPO_MAP.md names it), or says why not.
- A strategy never imports another strategy's package; any strategy can be licensed alone.
- Time comparisons use one unit on both sides (minute of day vs epoch, seconds vs ms, IST vs UTC), and a test
  uses a real clock value, not a toy integer.
- A CRITICAL alert fires only once the condition is confirmed, not on the first look (DEF-030, DEF-036).
- A LIVE/PAPER mode change in Settings takes effect without a restart (DEF-102).
- Tests and apply scripts never touch the real `~/.scalp-app`: they run with a throw-away HOME (DEF-094, DEF-113).
- A release or deploy script never deletes a tag or a release it has not proved its own (DEF-185).

## Do not report

- What pre-commit and the reliability checklist already check: ruff errors, dual-tree parity, backup files,
  REPO_MAP.md / MASTER_SUITE.md freshness, and the checklist's `[auto]` items.
- Generated or copied files: `desktop/src-tauri/backend/` and `desktop/src-tauri/frontend/` (build copies of
  `backend/` and `frontend/`), `REPO_MAP.md`, `scripts/regression/MASTER_SUITE.md`, `*.bak-*`, lockfiles, `backend/venv/`,
  `.claude/skills/` (vendored).
- That a change ships as one `apply_*.py` or that a file carries a dated fence: both are the house rule.
- Research and Bible-builder scripts outside `backend/`, `frontend/`, `license_server/` and `monitor_server/`:
  report only if near-certain and severe.

## Cap the nits

Report at most five Nits per review.
