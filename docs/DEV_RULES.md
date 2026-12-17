# Development Rules & Invariants

## Executor router contract (2026-10-26)

Strategies receive an `ExecutionRouter`, not the broker executor. The router forwards explicitly, with no `__getattr__`. Any new executor method a strategy calls must get a forward in `backend/app/execution/execution_router.py`. `backend/app/execution/test_execution_router_contract.py` fails the build otherwise; run it before every release. History: TSG 2026-08-25; TMA_V2 2026-10-26 (see `INCIDENT_2026-10-26_TMA_EXIT.md`).

Public names only (EXEC_PUBLIC_ONLY_20261217). Since ACCT_SWITCH_20261030 a strategy holds the `StrategyExecutor` facade over that router, and the facade refuses every name that starts with `_`. So strategy code never reaches `executor._…` (directly or through `getattr` / `hasattr`) or `executor.broker_manager` (the router has none). The contract test refuses both even when the router has the name, and the commit gate's CL-28 fails a commit that adds one. Known gaps still in the code: BB's GTTMonitor `executor._kite()` (TD-270, DEF-211), and the `executor.broker_manager` LTP fallbacks of BB and `risk_mtm_guard` (TD-271, DEF-212). Every `KNOWN_GAPS` entry names the To-Do that tracks its fix (TC-EXEC-0330): a gap parked with no TD waits unseen, as HA_V1's did from 26 Oct. History: HA_V1 2026-12-17 (DEF-207: no Harbor LIVE order ever reached the broker).

## Live exit orders are never abandoned (2026-10-26)

Every live exit order is driven to a confirmed outcome with `app/execution/exit_order_driver.drive_exit_order`: re-peg, cancel on timeout, confirm. A leg that cannot be closed is retried, never booked at a model price. Hedges are sold only after the short is confirmed flat.
