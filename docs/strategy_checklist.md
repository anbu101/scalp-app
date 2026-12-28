# Strategy Add / Remove Checklist

Living document for Scalp Terminal. Written 2026-08-03 after the TSG_V1
integration, which surfaced every item on this list the hard way — including
three that only broke on *other people's machines* (license allowlist) or
*one minute before EOD* (paper sweep). Update this file whenever a new
integration point is created.

**The Golden Rule:** the most recently added strategy IS the checklist.
Before adding `NEW_V1`, run:

```bash
grep -rln "TSG_V1" backend frontend license_server \
  --include="*.py" --include="*.js" --include="*.jsx" --include="*.html" \
  | grep -v node_modules
```

Every file in that output needs a decision for `NEW_V1`: add, or consciously
skip with a reason. After integrating, run the **gap sweep** (bottom of this
file) — it must come back empty.

---

**The screen side is a mandate (UI_STANDARD_20261225):** `docs/UI_STANDARD.md`, section 5. A new strategy gets its names,
its own colour, its adapter in the one strategy panel (`frontend/src/components/panel/models.js`) and a state route under
`@for_licence`. It gets no panel file of its own. The commit hook `ui-standard` refuses a strategy that lacks one of them.

---

## Part 1 — Design decisions BEFORE any code

Lock these as a numbered D-sheet (D1..Dn / LD1..LDn) in conversation before
writing a line. Contradictions are surfaced, not silently resolved.

| Decision | Options seen in the codebase |
|---|---|
| **Trade storage** | Generic `paper_trades` (TSG — everything downstream is free) vs private table (TMA `tma_trades`, SCALP_V3 — requires unions in `paper_trades_routes`, `trade_history_routes`, `telegram_summary_data`, plus a migration) |
| **Exit machinery** | Per-leg GTT SL/TP (SCALP/BB/TMA — needs a GTTMonitor, abort-before-flatten kill) vs basket-level engine exits at 1m closes (TSG — no GTT layer at all, simplest kill) |
| **Launch style** | StrategyRuntimeManager slots vs **standalone async runtime** in `api_server` (IC/PST/TMA/TSG — `slots: []`, own engine thread) |
| **Overnight** | Intraday-only vs carry (IC ONE_NIGHT_MAX). Any strategy that owns its own EOD (even intraday, e.g. TSG's 15:26 vs the generic 15:25 sweep) needs the squareoff exemption — see 2.10 |
| **Backtest parity contract** | What live evaluates and when (e.g. TSG LD2: decisions only at 1m closes) + a written divergence ledger (entry fill, exit slippage, data inputs) |
| **Kill doctrine** | Adapter registered with `app/execution/kill_switch.py`; verified-flat before mode flip; LIVE-only gating |

House rules that apply to every strategy: pure decision core + tests before
any wrapper (`*_live_core.py` pattern); paper validation gates live; no
live-path deploys on trading days; BB_V1 never touched without explicit
confirmation; fenced `── NEW_V1 BEGIN/END ──` comment markers around every
edit for grep-ability and clean revert.

---

## Part 2 — Backend integration points

| # | File | What to add |
|---|---|---|
| 2.1 | `backend/app/strategy/strategy_registry.py` | `STRATEGIES["NEW_V1"]` entry (enabled, broker, timeframe, slots). **This gates the runtime launch — miss it and the strategy silently never starts** (the TSG invisible-panel bug). Include the removal recipe in the comment block. |
| 2.2 | `backend/app/config/strategy_loader.py` | Full default config. Miss it → mode reads OFF everywhere. Defaults ship the *validated* backtest parameters. |
| 2.3 | `backend/app/engine/new_v1/` | Package: `__init__.py` (zero-byte, **load-bearing** — PyInstaller drops the package without it), `new_live_core.py` + `test_new_live_core.py` (pure, no app imports), `new_manager.py`, `new_engine.py`, `new_runtime.py`. Verify every imported API against the real source — **the contract, not just the signature**. Arity drifts (`insert_paper_trade` is keyword-only; executor methods are `place_sell_entry/place_buy/place_buy_exit/place_market_sell/get_order_fill`) but so do the *semantics*: read the BODY of any borrowed lookup/store primitive for its key alignment, units and fallback, and never hardcode a path or constant a donor already resolves through a helper (`canonical_db_path()`). See Part 2b. |
| 2.4 | `backend/app/api/new_v1_state_routes.py` | Panel state GET + square_off POST. Isolated try/except; must return a sane payload when the runtime never launched. |
| 2.5 | `backend/app/jobs/new_live_eod.py` | Scheduled EOD backstop. |
| 2.6 | `backend/app/api_server.py` | Router import + `include_router`; deferred-launch guard in the slot loop; standalone launch behind `STRATEGIES` flag **and** `license_state.license_allows_strategy`; scheduler cron with a **UNIQUE job id** — a cloned id with `replace_existing=True` silently replaces the donor strategy's job (caught in review for TSG). |
| 2.7 | `backend/app/execution/kill_switch.py` | Add to `KILL_STRATEGIES`; runtime registers the adapter via `register_adapter` at boot. |
| 2.8 | `backend/app/api/telegram_api.py` | Strategy filter list (~line 107). |
| 2.9 | `backend/app/api/telegram_summary_data.py` | **Mode-split rule (2026-09-03).** PAPER surfaces read `paper_trades` generically — nothing needed. But every LIVE surface (`_live_rows` here, `_query_today_live_summary` + `_query_open_live_positions` in `telegram_api.py`, and `_query_trades` in `trade_history_routes.py`) reads `trades` + private tables and is BLIND to `paper_trades` `trade_mode='LIVE'` rows. All four now carry a generic fenced `paper-table LIVE union` — a new paper_trades-LIVE strategy needs NO edit, but a strategy adding a FIFTH live surface must copy that union, never a per-strategy merge. Private table → dedicated card block, both modes. |
| 2.10 | `backend/app/db/paper_trade_squareoff.py` | If the strategy owns its own EOD lifecycle (carry, or an exit time ≥ the generic 15:25 sweep), add to `OVERNIGHT_EXEMPT_STRATEGIES` with a dated rationale. Otherwise the sweep force-closes its paper rows and corrupts paper-vs-backtest parity. |
| 2.11 | `backend/app/db/migrations/runner.py` | Only if a private table exists. |
| 2.12 | `backend/app/api/paper_trades_routes.py`, `trade_history_routes.py`, `db/trades_repo.py` | **Nothing** for `paper_trades` strategies on the PAPER side (verify the generic SELECT has no whitelist). The LIVE side of `trade_history_routes._query_trades` reads `trades` + private tables only — `paper_trades` LIVE rows flow through the generic `paper-table LIVE union` (`_query_brk_live` pattern, 2026-09-03: the day-1 live trade was invisible on Analytics). Never mark this file no-edit without checking BOTH modes. Private table → isolated union blocks, and the live union is NOT deferrable if the strategy ships with LIVE enabled. |
| 2.13 | `backend/app/backtest/report/report_engine.py` | Short-code map entry (`"NEW_V1": "NEW"`). |
| 2.14 | `license_server/` | **Nothing to type since 28 Dec 2026 (LICENSE_STRATEGY_LIST_20261228, TD-391).** `strategy_list.json` and `strategy_defaults.json` are made from `DEFAULT_STRATEGY_CONFIGS` by the commit hook `strategy-list-refresh`; every release publishes the list and the licence server reads it from there. For admins only so far? Add the id to `ADMIN_ONLY` in `gen_strategy_defaults.py`: it still shows in License Admin, marked. The settings template of a new strategy comes with the next licence deploy. How it was before: `ALL_STRATEGIES` list. **Miss it and every friend on a named-strategy license silently never launches the strategy — an ADMIN `*` license masks this on the dev machine.** Deploys with the license server, not the app. **AND regenerate the config-editor templates (2026-09-04, bit FOUR strategies: TMA_V2/VET/BRK/ORB were absent from the strategy-config dropdown):** `PYTHONPATH=backend python3 license_server/gen_strategy_defaults.py`, then redeploy the droplet (the deploy script ships strategy_defaults.json). The dropdown is the JSON's keys, NOT ALL_STRATEGIES — the UI now shows a stale-defaults warning when they diverge. |

### Backtest side (if the strategy has a backtest — it should, first)
`backend/app/backtest/new/` runner + tests + `__init__.py` · dispatch in
`api/backtest_routes.py` · `backtest/queue_worker.py`.

### Part 2b — Shared primitives: contracts, not signatures

Every strategy borrows these. Each has a contract that a signature check
does NOT reveal. Read the body, then copy the donor's *call*, not its name.

| Primitive | The contract that bit us |
|---|---|
| **DB path** — `canonical_db_path()` (`app.engine.pst.pst_common`) | The app's sqlite is wherever this says. A repo with a hardcoded `~/.scalp-app/<x>.db` default writes to a STRAY FILE: the manager trades, the migration creates an empty table in the real DB, every display union finds nothing and skips silently. "No entries" for two days (VET, 2026-09-01). Rule: private repos default to `canonical_db_path()`; the `expanduser` fallback exists for standalone tests only. |
| **ChainStore.last_close_at_or_before(sym, ts, lookback_min)** | Candles are keyed at MINUTE-START epochs; the probe steps in exact 60 s increments *from the ts you pass*. An unaligned wall-clock ts (`int(time.time())` = 12:00:**01**) misses every key → `None` → exit priced at entry ("gross 0" on every trade, VET 2026-09-01). Rule: `ts - ts % 60` before any probe. Third arg is **minutes**, not seconds. |
| **CandleBuilder / on_minute_cb(completed_ts, spot_candle, chain)** | `completed_ts` is the START of the just-completed minute and is already aligned — use it for decision-time lookups. `spot_candle` may be `None` (no spot tick that minute); guard it. |
| **day_cycle.wait_for_teardown()** | Takes NO tag argument (`wait_for_arm_window(tag, last_run_day)` does). A copied call with a tag raises at the first teardown and the loop never re-arms (caught pre-ship, VET). |
| **fetch_warmup_sessions(kite, instruments_df=, days=)** | `days` = trading SESSIONS (looks back 21 calendar days, returns the last N). Returns fewer if fewer exist — the engine must refuse, not degrade. Rows are dicts keyed `ts/open/high/low/close`, `ts` = bar START. |
| **telegram notify_* payloads** | The formatters read `strategy_id` — a payload sent with `strategy` renders "Strategy: Unknown" and breaks per-strategy filtering/attribution (BRK, 2026-09-03). Rule: diff your payload dict against a DONOR'S ACTUAL CALL (`grep -A3 notify_trade_entry engine/tsg/tsg_manager.py`), never compose keys from memory. A manager test must assert `strategy_id` on every notify payload. |
| **Executor reads: `get_open_positions_or_none()` / `get_gtt_status(id)` / `get_gtts_or_none()`** | These are the ONLY reconcile primitives — `get_positions()` does not exist (BRK called it for 2h, AttributeError swallowed by a fail-closed except, 2026-09-03). The `_or_none` variants return `None` on a failed read vs a real list on success (2026-07-13 HA scar); `None` must mean "do nothing risky", never "assume flat" and never "assume holding → sell". Preflight the EXIT contract too, and re-verify it on any RESUMED live position. |
| **cancel_gtt_verified(gtt_id)** | "Cancelled ✓" is also what you get for a GTT that already FIRED (a triggered GTT is no longer armed, so the verify passes). A close path that sells on cancel-success sold 464 times into a flat book and was one IP-whitelist away from a naked short (BRK, 2026-09-03). Rule: `get_gtt_status` FIRST — "triggered" → the broker already exited, close the row, place NOTHING; and NEVER `place_market_sell` without a positive `get_open_positions_or_none` read showing the holding exists, regardless of the cancel result. Close failures back off (5s·n, cap 60s), never retry at engine-tick cadence. |
| **resample_spot(rows, tf, session_start_epoch)** | Buckets from `session_start_epoch + k·tf`. Live MUST pass 09:15 IST of the trading day, or every 5m bar shifts and every signal changes with no error anywhere. |
| **paper_trade_squareoff.OVERNIGHT_EXEMPT_STRATEGIES** | Single source of truth reused by `eod_safety.py`. Exempt UNCONDITIONALLY when a lifecycle switch is a user setting — a config-reading exemption goes stale the day the user flips it. |

When you add a strategy and discover a new one of these, add the row here
before you fix the bug.

---

## Part 3 — Frontend integration points

| # | File | What to add |
|---|---|---|
| 3.1 | `frontend/src/strategies/new_v1/NEWV1Panel.jsx` | Dashboard panel. Two-tap arm/confirm for destructive actions — **`window.confirm`/`alert` are silently blocked in Tauri's webview.** |
| 3.2 | `frontend/src/components/StrategyHost.jsx` | Import, `ACTIVE_STRATEGY_IDS`, META (name + accent), `renderPanel` case. **MAX_PANELS must stay derived** (`ACTIVE_STRATEGY_IDS.length`) — if anyone has re-hardcoded it, the slice silently drops the newest strategy (bit PST_HEDGE at cap 9 and BRK_V1 at cap 14). |
| 3.3 | `frontend/src/api.js` | `getNEWV1State` (with offline fallback object) + action helpers. |
| 3.4 | `frontend/src/strategies/registry.js` | Entry with capabilities flags. |
| 3.5 | `frontend/src/pages/Settings.jsx` | The big one, 9 grafts: DEFAULT config const (mirrors 2.2) · state hooks · `loadX/updateX/saveX` · load call in the boot `useEffect` · loading gate condition · RAIL entry · `detailProps` entry · META name/sub · full `case "NEW_V1"` settings form. Merge nested/array config defensively so partial saved configs never render undefined inputs. |
| 3.6 | `frontend/src/pages/PaperTrades.jsx` | Name maps (both `NEW_V1` and `NEW V1` spellings) + CE/PE side list if legs carry option type. |
| 3.7 | `frontend/src/pages/Analytics.jsx` | STRATEGY card (id, label, color, desc). |
| 3.8 | `frontend/src/pages/Connections.jsx` | Color map + filter option. |
| 3.9 | `frontend/src/components/AppSettingsSection.jsx` | `STRATEGIES` array (sound-by-strategy/mode matrix). Missed for IC, TMA **and** TSG — the gap sweep didn't catch it because the file names no strategy that the sweep's donor set included at the time. |
| 3.10 | Backtest pages (if applicable) | `Backtest.jsx` panel/form/chips · `RunComparison.jsx` param rows + `EXIT_REASON_KEYS` · `BacktestQueue.jsx` tokens · `SweepBuilder.jsx` axes. |

Stale-closure discipline: any new state read by `buildConfig` lands in its
dep array **in the same commit**; anchor dep-array edits on a neighboring
unique line, never a bare closing bracket.

---

## Part 4 — Build & release plumbing

1. `desktop/build-scalp.sh`: new module dotted names into **Gate-2**
   `REQUIRED_MODULES` and **Gate-3** `REQUIRED` (both lists). A module a
   gate doesn't know about can be silently dropped by PyInstaller and ship
   anyway — this exact failure shipped twice before the gates existed.
2. `.github/workflows/build-release.yml`: same names into the CI REQUIRED
   lists (macOS + Windows) and the Windows marker-verify directory list.
3. Dual-tree: every backend edit lands in `backend/app/...` **and**
   `desktop/src-tauri/backend/app/...`; `diff -r` to prove parity. Frontend
   syncs via the build script.
4. Full `npm run tauri build` — the running app is a frozen bundle; source
   edits are invisible until rebuilt. Launch from `target/release`.

---

## Part 5 — Verification gauntlet (all must pass before build)

```bash
# 1. Reference-count sanity — every touched file:
for f in <touched files>; do printf "%-55s %s\n" "$f" "$(grep -c NEW_V1 $f)"; done

# 2. Compile + syntax:
python3 -m compileall -q backend/app          # both trees
npx esbuild <each .jsx/.js> --loader:.jsx=jsx --outfile=/dev/null

# 3. Pure-core tests (backtest + live) green.
#
# 3b. REAL-IMPORT smoke (2026-09-03, MANDATORY): in a clean subprocess,
#     LAZY IMPORTS EVADE THIS SMOKE (2026-09-05: two nonexistent paths
#     and a wrong return contract hid inside method-level try/except
#     imports -> a silent zero-trade day). Strategy modules import
#     their app dependencies at MODULE level so Gate-2 and this smoke
#     can actually see them; a fallback that must stay lazy needs its
#     own explicit test.
#     `sys.path.insert(0,'backend'); import app.engine.<new>.<manager>` and
#     assert no import fallback engaged (repo fns not None, degraded-flag
#     empty). Test-suite stubs satisfy imports BY NAME — a manager importing
#     the NONEXISTENT app.db.database passed 24 stubbed tests, then traded
#     LIVE with persistence silently disabled (no row, no log, invisible
#     after restart). Rules the incident wrote: import fallbacks are split
#     PER CONCERN and record why they engaged; audit logging never shares a
#     fallback with anything else; a manager whose persistence layer is
#     degraded REFUSES to trade (critical alert), never trades from memory.

# 4. Integration smoke: drive the real manager with stubbed config/chain/
#    quotes through entry → MID-DAY RESTART → each exit path → flat.
#    The restart leg is mandatory: it caught TSG's unpersisted chain meta
#    (IV checks silently dead after resume).
#    Drive EXIT pricing with an UNALIGNED wall-clock ts (e.g. T+1s) against
#    the REAL ChainStore, not a stub: the stub returned a price, the store
#    returned None (VET, 2026-09-01). Assert the exit price != entry price.
#    For GTT-protected live strategies the exit legs are mandatory
#    (2026-09-03): (a) gtt_status "triggered" → row closed, NO cancel, NO
#    sell; (b) cancel returns True but broker flat → NO sell; (c) broker
#    state unreadable → no orders, retry with backoff; (d) immediate retry
#    inside the backoff window is a quiet no-op.

# 5. GAP SWEEP — must print nothing:
for f in $(grep -rl "TSG_V1\|TMA_V1\|IC_V1" backend frontend license_server \
    --include="*.py" --include="*.js" --include="*.jsx" --include="*.html" \
    | grep -v node_modules | grep -v "/tsg/\|/tma/\|/ic_v1/\|/pst/\|test_\|e2e_"); do
  grep -q "NEW_V1" "$f" || echo "GAP: $f"
done

# 6. FIRST-PAPER-DAY ACCEPTANCE (after the first session, before trusting
#    anything) — "it trades" is not "it works":
DB=$(cd backend && python3 -c "from app.engine.pst.pst_common import canonical_db_path as c; print(c())")
sqlite3 "$DB" "select count(*), sum(exit_price = entry_price) from new_trades"
#    → rows > 0 in the CANONICAL db (a count of 0 with OPEN lines in the log
#      means a stray DB file); exit==entry count must be 0 or explained.
grep -c "no quote\|gross 0" ~/.scalp-app/logs/$(date +%F).log     # must be 0
#    → then confirm the rows RENDER on the PaperTrades page. Verified-in-log
#      but invisible-in-UI is the checklist's oldest failure shape.
```

Post-build acceptance: `[NEW][RUNTIME] up` in `~/.scalp-app/logs/backend.log`
(the backend takes 40–45 s to LISTEN) · Settings rail entry showing PAPER ·
dashboard panel rendering · first paper action at the scheduled time.
Then the promotion gate: **paper validation (≥ 2 expiry cycles for
options strategies) with paper-vs-backtest parity on overlapping days**
before `trade_execution_mode` ever reads LIVE.

---

## Part 6 — Removing a strategy

Mirror image, informed by the SCALP_V2/V4 removals:

1. **Flatten first.** Confirm no open live/paper positions and no GTTs;
   set mode OFF; wait a session.
2. Delete in reverse dependency order: frontend panel + all Part-3 list
   entries → api_server registration (router, launch block, cron) →
   routes/jobs files → engine package → registry + loader entries →
   kill_switch list → telegram list → squareoff exemption → report code →
   `admin_ui.html`.
3. The fenced markers make this mechanical:
   `grep -rn "── NEW_V1 BEGIN" ` finds every block; delete marker-to-marker.
4. Build gates + CI: remove the module names (Gate 2/3 fail on *missing*
   modules, not extras — but stale entries rot).
5. Data: decide explicitly — keep historical `paper_trades`/backtest rows
   (harmless; name maps in PaperTrades.jsx can stay for display) or purge.
   Private tables: `DROP` via a migration, never by hand on one machine.
6. Licenses: `strategy_list.json` follows the app by itself; redeploy the licence server to drop it there. Existing tokens carrying the id
   are harmless (the gate just never matches).
7. Run the gap sweep **inverted**: `grep -rn "NEW_V1"` across the repo must
   return only this checklist's history section, if anything.

---

## Part 7 — Scar tissue (why specific items exist)

- **2.1/2.2 both missing** → runtime never launches AND mode reads OFF: the
  strategy is invisible with zero errors anywhere (TSG, 2026-08-02).
- **2.14** → works on the dev machine (ADMIN `*`), dead on every licensed
  machine (TSG, 2026-08-03).
- **2.10** → generic 15:25 sweep vs strategy-owned 15:26 EOD: double-closed
  rows + 1-minute systematic parity corruption (TSG, 2026-08-03).
- **Unique cron ids** → cloned `replace_existing=True` id evicted the donor
  strategy's EOD job (caught pre-ship, TSG 2026-08-02).
- **Restart-path smoke** → unpersisted chain meta = IV breaker silently dead
  after any backend restart (TSG, 2026-08-02).
- **Gate lists** → PyInstaller silently drops syntactically-broken or
  unreferenced modules; the bundle ships and fails at runtime (TSG backtest
  runner, twice, 2026-07-31).
- **Zero-byte `__init__.py` untracked** → module present on disk, absent
  from every frozen bundle (corpus sanitizer, 2026-08-02).
- **AppSettingsSection sound matrix** → IC, TMA and TSG all missing from
  the per-strategy sound toggles: the gap sweep only finds files that
  mention a donor strategy, so a list that predates ALL donors evades it.
  When adding a strategy, also grep for a *sibling* id you expect beside
  yours (e.g. `grep -rln SCALP_V5 frontend/src`) and diff the two result
  sets (2026-08-03).
- **Nonexistent import + blanket fallback = silent live corruption** → a
  manager imported `app.db.database` (doesn't exist) inside one
  try/except-ImportError with audit logging and the DB layer; the fallback
  set the logger to print() and the repo to None. It placed a real order
  and a real GTT with zero persistence and zero log lines — the position
  vanished from the app on restart and escaped EOD management (BRK,
  2026-09-03). Fix class: split fallbacks per concern + degraded-reason
  flag + persistence-down refuses to trade + real-import smoke (Part 4·3b).
- **LIVE surfaces are a separate leak class from PAPER surfaces** → four
  sites (history route, telegram open-positions, summary card, summary
  text) each read `trades` + private tables and were independently blind
  to `paper_trades` `trade_mode='LIVE'` rows; the summary's PAPER query
  meanwhile counted live rows as paper (TSG live legs mis-sectioned for
  weeks). One wrong "no-edit" sweep verdict propagated to all four. Rule:
  every sweep verdict on a display/notify surface must state WHICH MODE it
  was checked for; the generic `paper-table LIVE union` fence is the fix
  pattern (2026-09-03).
- **Selling on cancel-success** → `cancel_gtt_verified` returns True for a
  GTT that already fired; the close path sold into a flat book every 2s,
  464 attempts, blocked only by the broker's IP whitelist — one config
  away from a naked short call. Reconcile-first + unconditional flat-gate
  + backoff are now Part 2b contract rows (2026-09-03).
- **Payload keys composed from memory** → `strategy` vs `strategy_id` cost
  a morning of "Strategy: Unknown" alerts. Copy a donor's call and assert
  the key in tests (2026-09-03).
- **Manual DB recovery rows must satisfy display filters** → a hand-written
  row without `net_pnl` failed the summary card's `net_pnl IS NOT NULL`
  gate and vanished from the EOD report even after every union fix. Any
  manual INSERT/UPDATE must set `net_pnl`, `pnl_value`, `exit_time`
  (2026-09-03).
- **Numeric caps/budgets evade grep sweeps** → StrategyHost's
  `MAX_PANELS = 14` silently `.slice()`-dropped BRK_V1 the moment
  `ACTIVE_STRATEGY_IDS` grew to 15 — a RECURRENCE (PST_HEDGE at cap 9),
  because the first fix bumped the literal to exactly the list size, zero
  headroom. The gap sweep matches STRINGS; a number that disagrees with a
  list is invisible to it. Two rules: (1) whenever you extend a list, read
  the ±5 surrounding lines for caps, budgets, slices, or fixed-size
  assumptions bound to it; (2) where the bound's input IS the list, derive
  it (`LIST.length`) so the class dies instead of the instance
  (2026-09-02).
- **Hardcoded DB path** → private repo defaulted to `~/.scalp-app/scalp.db`
  while the app lives at `canonical_db_path()`: two days of paper trades in
  a stray file, every display union silently empty, user reports "no
  entries" (VET, 2026-09-01). The donor already had the helper; the
  signature-level API check never looks at a default argument.
- **Signature verified, contract not** → `last_close_at_or_before` arity was
  checked and correct; its minute-aligned probe was not read. Every exit
  priced at entry, every trade "gross 0" (VET, 2026-09-01). Part 2b exists
  because of this: a borrowed primitive's BODY is part of its API.

## VET_V1 integration notes (2026-08-29)

VET_V1 is now the NEWEST DONOR — clone from it, not TSG/TMA_V2, for the next
spot-signal strategy. What it added to the doctrine:

- **Parity by construction, tested by construction**: the live signal engine
  re-runs the backtest's own `resample_spot` + `vet_states` over the growing
  day prefix; the test drives 1m candles one at a time and asserts every
  emitted 5m bar equals the whole-day backtest computation. Copy
  `test_vet_live_signal_engine.py` section 2 verbatim for any new strategy.
- **PrefixGuard**: runtime freeze on any restated bar (fail closed). Lives in
  `vet_live_core.py`, strategy-agnostic — lift it, don't rewrite it.
- **Wing-before-short is a LIVE-ONLY invariant** a backtest cannot see: buy
  the hedge first, sell second; failed short → wing sold back; exits close
  the short first. Asserted by order-recording stub executor in
  `test_vet_manager.py` section 2/3 — copy that pattern for any multi-leg
  entry.
- **Live wings are REAL or the entry is skipped** (`wing_mode
  real_fallback`). If the backtest used synthetic pricing, record the
  divergence in the strategy_loader comment (the "divergence ledger") and
  expect fewer live entries — do not paper over it.
- **Dynamic-mode exemption**: when a lifecycle switch (eod_square) is a USER
  setting, exempt from generic sweeps UNCONDITIONALLY and push the
  mode-awareness into the strategy's own EOD job — an exemption that reads
  config goes stale the day the user flips it mid-week.
- **Widen shared mappers instead of forking them**: `_load_tma_paper` went
  `SELECT *` + direction `in ("SELL","SHORT")` and now serves three tables.
  One mapper, three unions, zero copies.
- **Sweep addition**: `grep VET_V1` is now part of the gap-sweep donor set in
  section 6 (files that name TMA_V2 but not VET_V1 are suspect for the next
  integration, and vice versa).

Apply-script order for reference (all idempotent):
wiring1 (registry/loader/exemption) → engine files + routes + job +
migration → wiring2 (api_server/kill/telegram/license) → display_unions →
settings_panel → dashboard.
